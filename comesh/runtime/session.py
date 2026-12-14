"""同步通信会话：A 发起请求，P 协调，配置中的各阶段使用同一转发逻辑。"""

import hashlib
import struct
import time
import uuid
from collections.abc import Callable

from ..communicate_layer.protocol import MAX_PAYLOAD, Frame, ProtocolError
from ..communicate_layer.topology import stage_chain
from ..communicate_layer.transport import Network

MAX_ROUNDS = 10000


def probe_routes(stages: tuple[str, ...]) -> dict[str, list[str]]:
    """改变阶段数量只改变路由，不改变阶段节点的实现。"""
    return {"forward": ["A", "P", *stages, "P", "A"],
            "reverse": ["A", "P", *reversed(stages), "P", "A"]}


def _session(frame: Frame) -> tuple[str, int, int]:
    run_id = frame.header["run_id"]
    rounds, size = frame.header.get("rounds"), frame.header.get("payload_bytes")
    if run_id == "startup":
        raise ProtocolError("A session cannot use the reserved startup run_id.")
    if type(rounds) is not int or not 1 <= rounds <= MAX_ROUNDS:
        raise ProtocolError(f"Session rounds must be in 1..{MAX_ROUNDS}.")
    if type(size) is not int or not 4 <= size <= MAX_PAYLOAD or size % 4:
        raise ProtocolError("payload_bytes must be a positive FP32 size, at most 8 MiB.")
    return run_id, rounds, size


def _trace(frame: Frame, expected: list[str]) -> None:
    if frame.header.get("trace") != expected:
        raise ProtocolError(f"Unexpected route: expected {expected}, got {frame.header.get('trace')}.")


def control_ring(net: Network, kind: str, run_id: str | None, step: int,
                 *, read_setup: Callable[[Frame], dict] | None = None, **metadata) -> Frame:
    """控制消息绕整个阶段链返回 P，才证明所有阶段都处理了这条消息。"""
    ring = ["P", *stage_chain(net.links), "P"]
    timeout = net.remaining_startup() if kind == "NETWORK_READY" else net.io_timeout
    if net.role == "P":
        if run_id is None:
            raise ValueError("P must specify a run ID for control messages.")
        net.channels[ring[1]].send(kind, run_id, step, trace=["P"], **metadata)
        frame = net.channels[ring[-2]].receive(kind, run_id, step, timeout=timeout)
        _trace(frame, ring[:-1])
        for key, value in metadata.items():
            if frame.header.get(key) != value:
                raise ProtocolError(f"Control ring changed {key}.")
    else:
        index = ring.index(net.role)
        frame = net.channels[ring[index - 1]].receive(kind, run_id, step, timeout=timeout)
        _trace(frame, ring[:index])
        if read_setup is not None:
            metadata = read_setup(frame)
        net.channels[ring[index + 1]].send(
            kind, frame.header["run_id"], step, trace=[*frame.header["trace"], net.role], **metadata)
    net.log.emit("control_complete", message_type=kind, run_id=frame.header["run_id"], step_id=step)
    return frame


def _check_probe(frame: Frame, direction: str, trace: list[str], size: int) -> None:
    _trace(frame, trace)
    if frame.header.get("direction") != direction:
        raise ProtocolError("Probe direction does not match the current phase.")
    if (len(frame.payload) != size or frame.header.get("dtype") != "f32le"
            or frame.header.get("shape") != [1, size // 4]):
        raise ProtocolError("Probe size or tensor metadata changed in transit.")
    if hashlib.sha256(frame.payload).hexdigest() != frame.header.get("sha256"):
        raise ProtocolError("Probe SHA-256 mismatch.")


def _relay(net: Network, source: str, target: str, run_id: str, step: int,
           direction: str, trace: list[str], size: int, *, result: bool = False) -> None:
    frame = net.channels[source].receive("PROBE", run_id, step)
    _check_probe(frame, direction, trace, size)
    net.channels[target].send(
        "PROBE_RESULT" if result else "PROBE", run_id, step, frame.payload,
        direction=direction, trace=[*trace, net.role], sha256=frame.header["sha256"],
        dtype="f32le", shape=frame.header["shape"])
    net.log.emit("probe_relayed", run_id=run_id, step_id=step, direction=direction,
                 source=source, target=target, payload_bytes=size)


def _payload(size: int, step: int, direction: str) -> bytes:
    # 仅生成通信验收载荷，不计算模型。不同步骤/方向的数据不同，便于识别旧包。
    sign = 1 if direction == "forward" else -1
    block = struct.pack("<8f", *(sign * (step + i / 8) for i in range(8)))
    return (block * ((size + len(block) - 1) // len(block)))[:size]


def _run_a(net: Network, rounds: int, size: int) -> dict:
    channel = net.channels["P"]
    channel.receive("READY", "startup", 0, timeout=net.remaining_startup())
    run_id = uuid.uuid4().hex
    channel.send("START", run_id, 0, rounds=rounds, payload_bytes=size)
    if _session(channel.receive("STARTED", run_id, 0)) != (run_id, rounds, size):
        raise ProtocolError("STARTED changed the session configuration.")
    for step in range(1, rounds + 1):
        for direction, route in probe_routes(stage_chain(net.links)).items():
            payload = _payload(size, step, direction)
            digest = hashlib.sha256(payload).hexdigest()
            start = time.perf_counter()
            channel.send("PROBE", run_id, step, payload, direction=direction,
                         trace=["A"], sha256=digest, dtype="f32le", shape=[1, size // 4])
            frame = channel.receive("PROBE_RESULT", run_id, step)
            _check_probe(frame, direction, route[:-1], size)
            # A 比较原始数据，不能仅相信返回消息自带的摘要。
            if frame.payload != payload or frame.header["sha256"] != digest:
                raise ProtocolError("Returned probe differs from the original bytes.")
            net.log.emit("probe_verified", run_id=run_id, step_id=step, direction=direction,
                         trace=route, payload_bytes=size, sha256=digest,
                         duration_ms=round((time.perf_counter() - start) * 1000, 3))
    channel.send("STOP", run_id, rounds + 1)
    channel.receive("STOPPED", run_id, rounds + 1)
    return {"run_id": run_id, "rounds": rounds, "payload_bytes": size,
            "verified_roundtrips": 2 * rounds}


def _run_p(net: Network) -> dict:
    control_ring(net, "NETWORK_READY", "startup", 0)
    net.channels["A"].send("READY", "startup", 0)
    run_id, rounds, size = _session(net.channels["A"].receive("START", None, 0))
    control_ring(net, "START", run_id, 0, rounds=rounds, payload_bytes=size)
    net.channels["A"].send("STARTED", run_id, 0, rounds=rounds, payload_bytes=size)
    for step in range(1, rounds + 1):
        for direction, route in probe_routes(stage_chain(net.links)).items():
            _relay(net, "A", route[2], run_id, step, direction, ["A"], size)
            _relay(net, route[-3], "A", run_id, step, direction, route[:-2], size, result=True)
    net.channels["A"].receive("STOP", run_id, rounds + 1)
    control_ring(net, "STOP", run_id, rounds + 1)
    net.channels["A"].send("STOPPED", run_id, rounds + 1)
    return {"run_id": run_id, "rounds": rounds, "payload_bytes": size}


def _probe_setup(frame: Frame) -> dict:
    _, rounds, size = _session(frame)
    return {"rounds": rounds, "payload_bytes": size}


def _run_worker(net: Network) -> dict:
    control_ring(net, "NETWORK_READY", "startup", 0)
    run_id, rounds, size = _session(control_ring(net, "START", None, 0, read_setup=_probe_setup))
    for step in range(1, rounds + 1):
        for direction, route in probe_routes(stage_chain(net.links)).items():
            index = route.index(net.role)
            _relay(net, route[index - 1], route[index + 1], run_id, step,
                   direction, route[:index], size)
    control_ring(net, "STOP", run_id, rounds + 1)
    return {"run_id": run_id, "rounds": rounds, "payload_bytes": size}


def run_session(net: Network, rounds: int, size: int) -> dict:
    """A/P 职责独立；各阶段都运行相同 worker 状态机。"""
    if net.role == "A":
        return _run_a(net, rounds, size)
    if net.role == "P":
        return _run_p(net)
    return _run_worker(net)

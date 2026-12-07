"""自定义帧：4 字节大端 JSON 头长度 + UTF-8 JSON 头 + 二进制载荷。

沿用开工包的格式和接口。TCP 没有消息边界，前缀、
JSON 和载荷都必须读满；长度先验证再读取，不能直接把一次 recv 当一帧。
"""

import json
import socket
import struct
import time
from dataclasses import dataclass
from typing import Any

from .topology import ROLES

VERSION = 1
MAX_HEADER = 4 * 1024
MAX_PAYLOAD = 8 * 1024 * 1024
HEADER_LENGTH = struct.Struct("!I")


class ProtocolError(ValueError):
    """格式错误或业务消息与当前连接、状态不一致。"""


@dataclass(frozen=True)
class Frame:
    header: dict[str, Any]
    payload: bytes
    wire_bytes: int


def _read_exact(sock: socket.socket, size: int, deadline: float | None) -> bytes:
    data = bytearray()
    while len(data) < size:
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Frame receive deadline exceeded.")
            # 每次短读都使用同一个绝对期限，避免对端逐字节发送无限续期。
            sock.settimeout(remaining)
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise EOFError(f"Socket closed after receiving {len(data)} of {size} bytes.")
        data.extend(chunk)
    return bytes(data)


def _validate_header(header: Any) -> None:
    if not isinstance(header, dict):
        raise ProtocolError("The JSON header must be an object.")
    if type(header.get("version")) is not int or header["version"] != VERSION:
        raise ProtocolError("Unsupported protocol version.")
    for field in ("type", "src", "dst", "run_id"):
        if not isinstance(header.get(field), str) or not header[field]:
            raise ProtocolError(f"Invalid {field}.")
    if header["src"] not in ROLES or header["dst"] not in ROLES:
        raise ProtocolError("Unknown node role.")
    if type(header.get("step_id")) is not int or header["step_id"] < 0:
        raise ProtocolError("Expected a non-negative integer step_id.")
    size = header.get("payload_len")
    if type(size) is not int or not 0 <= size <= MAX_PAYLOAD:
        raise ProtocolError("Payload length is invalid or exceeds the limit.")
    # 首版仅约定二维 FP32 小端张量。链路探测也使用此格式，后续可接模型。
    if size or "dtype" in header or "shape" in header:
        shape = header.get("shape")
        if (header.get("dtype") != "f32le" or not isinstance(shape, list)
                or len(shape) != 2
                or any(type(dim) is not int or not 0 < dim <= MAX_PAYLOAD // 4 for dim in shape)):
            raise ProtocolError("Tensor payloads require f32le and a positive [rows, cols] shape.")
        if shape[0] * shape[1] * 4 != size:
            raise ProtocolError("Tensor shape does not match payload_len.")


def encode_frame(header: dict[str, Any], payload: bytes = b"") -> bytes:
    if not isinstance(payload, bytes):
        raise ProtocolError("Payload must be bytes.")
    header = {**header, "payload_len": len(payload)}
    _validate_header(header)
    try:
        raw = json.dumps(header, ensure_ascii=False, allow_nan=False,
                         separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise ProtocolError("Header cannot be encoded as UTF-8 JSON.") from exc
    if len(raw) > MAX_HEADER:
        raise ProtocolError("JSON header exceeds the length limit.")
    return HEADER_LENGTH.pack(len(raw)) + raw + payload


def send_frame(sock: socket.socket, header: dict[str, Any], payload: bytes = b"") -> int:
    data = encode_frame(header, payload)
    sock.sendall(data)  # send() 可能只写入部分数据，sendall() 才保证完整提交。
    return len(data)


def _reject_constant(token: str) -> Any:
    raise ProtocolError(f"Non-finite JSON number: {token}.")


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError(f"Duplicate JSON field: {key}.")
        result[key] = value
    return result


def recv_frame(sock: socket.socket, *, deadline: float | None = None) -> Frame:
    """读一帧；deadline 是本机 monotonic 时间，不在节点之间传递。"""
    old_timeout = sock.gettimeout() if deadline is not None else None
    try:
        (size,) = HEADER_LENGTH.unpack(_read_exact(sock, HEADER_LENGTH.size, deadline))
        if not 0 < size <= MAX_HEADER:
            raise ProtocolError("JSON header length is invalid or exceeds the limit.")
        raw = _read_exact(sock, size, deadline)
        try:
            header = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant,
                                object_pairs_hook=_unique_object)
        except (UnicodeError, ValueError, RecursionError) as exc:
            raise ProtocolError(f"Invalid UTF-8 JSON header: {exc}") from exc
        _validate_header(header)
        payload = _read_exact(sock, header["payload_len"], deadline)
        return Frame(header, payload, HEADER_LENGTH.size + size + len(payload))
    finally:
        if deadline is not None:
            try:
                sock.settimeout(old_timeout)
            except OSError:
                pass  # 取消启动时另一线程可能已关闭 socket，不覆盖原始错误。

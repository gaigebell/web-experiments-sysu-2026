"""测试使用临时配置和动态端口，不依赖实验网或固定端口。"""

import json
import socket
from contextlib import ExitStack, contextmanager
from pathlib import Path

from comesh.communicate_layer.topology import CONFIG_PATH


@contextmanager
def tcp_pair():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(2)
        with socket.create_connection(listener.getsockname(), timeout=2) as sender:
            receiver, _ = listener.accept()
            with receiver:
                receiver.settimeout(2)
                yield sender, receiver


def message(kind="HELLO", **overrides):
    return {"version": 1, "type": kind, "src": "B", "dst": "C",
            "run_id": "test", "step_id": 0, **overrides}


def make_config(directory: Path, stages=("B", "C")) -> Path:
    data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    data["stages"] = list(stages)
    for name, addresses in data["profiles"].items():
        data["profiles"][name] = {role: addresses[role] for role in ("A", "P")}
        for index, role in enumerate(stages):
            data["profiles"][name][role] = "127.0.0.1" if name == "loopback" else f"192.168.20.{11 + index}"
    ring = ["P", *stages, "P"]
    pairs = [("A", "P"), *zip(ring, ring[1:])]
    data["links"] = []
    with ExitStack() as stack:
        for source, target in pairs:
            sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
            sock.bind(("127.0.0.1", 0))
            data["links"].append({"source": source, "target": target, "port": sock.getsockname()[1]})
        path = directory / "profiles.json"
        path.write_text(json.dumps(data), encoding="utf-8")
    return path


class MemoryLog:
    def __init__(self):
        self.events = []

    def emit(self, event, **fields):
        self.events.append({"event": event, **fields})

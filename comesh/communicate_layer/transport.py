"""阻塞 TCP 长连接、角色握手和有限期启动。

只在建链时并发拨号/接收，业务阶段每条连接由单一执行流使用。
所有监听口先绑定，再同时处理入站和出站，避免阶段链首尾相连时互等。
"""

import socket
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from .protocol import Frame, ProtocolError, VERSION, recv_frame, send_frame
from .topology import Link
from ..observability.tracing import EventLog

TENSOR_MESSAGES = frozenset({"PROBE", "PROBE_RESULT", "TRAIN_BATCH", "TEST_INPUT",
                             "ACTIVATION", "GRADIENT", "PREDICTION"})


class Channel:
    """一个相邻角色对应一条全双工连接；此类不负责训练或自动重放。"""

    def __init__(self, sock: socket.socket, role: str, peer: str,
                 io_timeout: float, log: EventLog):
        self.sock, self.role, self.peer = sock, role, peer
        self.io_timeout, self.log = io_timeout, log
        self.sent_frames = self.received_frames = 0
        self.sent_bytes = self.received_bytes = 0

    def send(self, kind: str, run_id: str, step_id: int,
             payload: bytes = b"", **metadata: Any) -> None:
        # 固定字段最后写入，调用者不能借 metadata 覆盖连接身份。
        header = {**metadata, "version": VERSION, "type": kind, "src": self.role,
                  "dst": self.peer, "run_id": run_id, "step_id": step_id}
        size = send_frame(self.sock, header, payload)
        self.sent_frames += 1
        self.sent_bytes += size
        if getattr(self.log, "trace_frames", True):
            self.log.emit("frame_sent", peer=self.peer, message_type=kind, run_id=run_id,
                          step_id=step_id, payload_bytes=len(payload), wire_bytes=size)

    def receive(self, kind: str, run_id: str | None, step_id: int,
                *, timeout: float | None = None) -> Frame:
        budget = self.io_timeout if timeout is None else timeout
        frame = recv_frame(self.sock, deadline=time.monotonic() + budget)
        expected = {"type": kind, "src": self.peer, "dst": self.role, "step_id": step_id}
        if run_id is not None:
            expected["run_id"] = run_id
        for field, value in expected.items():
            if frame.header[field] != value:
                raise ProtocolError(f"{self.role} <- {self.peer}: expected {field}={value!r}, "
                                    f"got {frame.header[field]!r}.")
        if kind not in TENSOR_MESSAGES and frame.payload:
            raise ProtocolError(f"Control message {kind} must not carry a payload.")
        self.received_frames += 1
        self.received_bytes += frame.wire_bytes
        if getattr(self.log, "trace_frames", True):
            self.log.emit("frame_received", peer=self.peer, message_type=kind,
                          run_id=frame.header["run_id"], step_id=step_id,
                          payload_bytes=len(frame.payload), wire_bytes=frame.wire_bytes)
        return frame

    def stats(self) -> dict[str, int]:
        return {"sent_frames": self.sent_frames, "received_frames": self.received_frames,
                "sent_wire_bytes": self.sent_bytes, "received_wire_bytes": self.received_bytes}


class Network:
    def __init__(self, role: str, nodes: dict[str, str], links: list[Link],
                 startup_timeout: float, io_timeout: float, log: EventLog):
        self.role, self.nodes, self.links = role, nodes, links
        self.startup_timeout, self.io_timeout, self.log = startup_timeout, io_timeout, log
        self.channels: dict[str, Channel] = {}
        self.cancel = threading.Event()
        self.lock = threading.Lock()
        self.sockets: list[socket.socket] = []
        self.deadline = 0.0

    def remaining_startup(self) -> float:
        remaining = self.deadline - time.monotonic()
        if self.cancel.is_set():
            raise ConnectionAbortedError("Network startup was cancelled.")
        if remaining <= 0:
            raise TimeoutError(f"{self.role}: network startup deadline exceeded.")
        return remaining

    def _own(self, sock: socket.socket) -> socket.socket:
        with self.lock:
            if self.cancel.is_set():
                sock.close()
                raise ConnectionAbortedError("Network is closing.")
            self.sockets.append(sock)
        return sock

    def _discard(self, sock: socket.socket) -> None:
        with self.lock:
            if sock in self.sockets:
                self.sockets.remove(sock)
        sock.close()

    def _listener(self, link: Link) -> socket.socket:
        sock = self._own(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        # Windows 独占端口，避免两个实验进程被 SO_REUSEADDR 意外绑到同一端点。
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.nodes[self.role], link.port))
        sock.listen(1)
        sock.settimeout(0.2)
        self.log.emit("listening", peer=link.source, address=list(sock.getsockname()))
        return sock

    def _channel(self, sock: socket.socket, peer: str) -> Channel:
        sock.settimeout(self.io_timeout)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return Channel(sock, self.role, peer, self.io_timeout, self.log)

    def _link_up(self, channel: Channel, link: Link, direction: str, hello_id: str) -> Channel:
        self.log.emit("link_up", peer=channel.peer, direction=direction,
                      link=f"{link.source}->{link.target}", hello_id=hello_id,
                      local=list(channel.sock.getsockname()), remote=list(channel.sock.getpeername()))
        return channel

    def _accept(self, link: Link, listener: socket.socket) -> Channel:
        while True:
            self.remaining_startup()
            try:
                sock, address = listener.accept()
            except socket.timeout:
                continue
            self._own(sock)
            # LAN 主动连接也绑定实验 IP，因此这里可核对源地址是否符合配置。
            if address[0] != self.nodes[link.source]:
                raise ProtocolError(f"Unexpected peer IP on {link.port}: {address[0]}.")
            channel = self._channel(sock, link.source)
            try:
                hello = channel.receive("HELLO", "startup", 0,
                                        timeout=min(self.io_timeout, self.remaining_startup()))
                hello_id = hello.header.get("hello_id")
                if not isinstance(hello_id, str) or len(hello_id) != 32:
                    raise ProtocolError("HELLO requires a 32-character hello_id.")
                channel.send("HELLO_ACK", "startup", 0, hello_id=hello_id)
            except (EOFError, TimeoutError, ConnectionError) as exc:
                # Windows 上，早于监听启动的 connect 可能在拨号方超时后才被 accept。
                # 这时尚无完整握手、没有业务状态，可在启动期限内丢弃并继续接收。
                # 格式/身份错误不在此重试；完成建链后的业务断连也绝不自动重连。
                self._discard(sock)
                self.log.emit("handshake_retry", peer=link.source, error=str(exc))
                continue
            return self._link_up(channel, link, "accepted", hello_id)

    def _connect(self, link: Link) -> Channel:
        attempts = 0
        while True:
            remaining = self.remaining_startup()
            sock = self._own(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
            # 源地址不能交由系统随意选网卡；地址未配置时直接报告 bind 错误。
            sock.bind((self.nodes[self.role], 0))
            sock.settimeout(min(0.5, remaining))
            attempts += 1
            try:
                sock.connect((self.nodes[link.target], link.port))
            except OSError as exc:
                self._discard(sock)
                self.log.emit("connect_retry", peer=link.target, port=link.port,
                              attempt=attempts, error=str(exc))
                self.cancel.wait(min(0.2, self.remaining_startup()))
                continue
            break
        channel = self._channel(sock, link.target)
        hello_id = uuid.uuid4().hex
        channel.send("HELLO", "startup", 0, hello_id=hello_id)
        ack = channel.receive("HELLO_ACK", "startup", 0, timeout=self.remaining_startup())
        if ack.header.get("hello_id") != hello_id:
            raise ProtocolError("HELLO_ACK does not match this connection.")
        return self._link_up(channel, link, "connected", hello_id)

    def __enter__(self) -> "Network":
        self.deadline = time.monotonic() + self.startup_timeout
        try:
            incoming = [(link, self._listener(link)) for link in self.links
                        if link.target == self.role]
            outgoing = [link for link in self.links if link.source == self.role]
            with ThreadPoolExecutor(max_workers=len(incoming) + len(outgoing)) as pool:
                futures = [pool.submit(self._accept, link, listener) for link, listener in incoming]
                futures += [pool.submit(self._connect, link) for link in outgoing]
                try:
                    for future in as_completed(futures):
                        channel = future.result()
                        self.channels[channel.peer] = channel
                except BaseException:
                    # 先关 socket 唤醒其余任务，再等待线程池退出。
                    self.close()
                    raise
            for _, listener in incoming:
                self._discard(listener)  # 会话只接收配置中的连接，不再接受新连接。
            return self
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        self.cancel.set()
        with self.lock:
            sockets, self.sockets = self.sockets, []
        for sock in sockets:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()

    def __exit__(self, *_exc) -> None:
        self.close()

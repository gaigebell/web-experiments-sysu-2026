"""五节点训练会话的批次顺序和 FP32 张量格式。"""

import math
import re
from collections.abc import Iterator
from dataclasses import asdict, dataclass, fields

import numpy as np
import torch

from ..communicate_layer.protocol import MAX_PAYLOAD, Frame, ProtocolError
from ..communicate_layer.transport import Channel


@dataclass(frozen=True)
class Batch:
    step: int
    epoch: int
    offset: int
    rows: int
    last: bool

    @property
    def training(self) -> bool:
        return self.epoch > 0


@dataclass(frozen=True)
class TrainingPlan:
    epochs: int
    batch_size: int
    width: int
    lr: float
    train_rows: int
    test_rows: int

    def __post_init__(self) -> None:
        for name, limit in (("epochs", 10_000), ("batch_size", 65_536), ("width", 1024),
                            ("train_rows", 1_000_000), ("test_rows", 1_000_000)):
            value = getattr(self, name)
            if type(value) is not int or not 1 <= value <= limit:
                raise ProtocolError(f"{name} must be an integer in 1..{limit}.")
        if type(self.lr) not in (int, float) or not 0 < self.lr <= 1:
            raise ProtocolError("lr must be in (0, 1].")
        if self.batch_size * max(4, self.width) * 4 > MAX_PAYLOAD:
            raise ProtocolError("The batch size and width exceed the 8 MiB tensor limit.")

    @classmethod
    def from_frame(cls, frame: Frame) -> "TrainingPlan":
        if re.fullmatch(r"[0-9a-f]{32}", frame.header["run_id"]) is None:
            raise ProtocolError("A training run ID must be a lowercase UUID in hex format.")
        try:
            return cls(**{field.name: frame.header[field.name] for field in fields(cls)})
        except KeyError as exc:
            raise ProtocolError(f"Missing training parameter: {exc.args[0]}.") from exc

    @classmethod
    def setup_fields(cls, frame: Frame) -> dict:
        return asdict(cls.from_frame(frame))

    @property
    def stop_step(self) -> int:
        return (self.epochs * math.ceil(self.train_rows / self.batch_size)
                + math.ceil(self.test_rows / self.batch_size) + 1)

    def batches(self) -> Iterator[Batch]:
        step = 1
        for epoch in (*range(1, self.epochs + 1), 0):
            count = self.train_rows if epoch else self.test_rows
            for offset in range(0, count, self.batch_size):
                rows = min(self.batch_size, count - offset)
                yield Batch(step, epoch, offset, rows, offset + rows == count)
                step += 1


def send_tensor(channel: Channel, kind: str, run_id: str, step: int, value: torch.Tensor) -> None:
    array = np.asarray(value.detach().numpy(), dtype="<f4")
    channel.send(kind, run_id, step, array.tobytes(), dtype="f32le", shape=list(array.shape))


def receive_tensor(channel: Channel, kind: str, run_id: str, step: int,
                   rows: int, cols: int) -> torch.Tensor:
    frame = channel.receive(kind, run_id, step)
    if frame.header.get("shape") != [rows, cols]:
        raise ProtocolError(f"{kind} at step {step} must have shape [{rows}, {cols}].")
    # 网络缓冲区为只读 bytes，复制成可写、原生字节序的 CPU float32。
    array = np.frombuffer(frame.payload, dtype="<f4").astype(np.float32, copy=True)
    value = torch.from_numpy(array.reshape(rows, cols))
    if not torch.isfinite(value).all():
        raise ProtocolError(f"{kind} at step {step} contains non-finite values.")
    return value

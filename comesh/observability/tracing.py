"""每行一个 JSON 事件；默认只写终端，显式给定路径时才持久保存。"""

import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path


class EventLog:
    def __init__(self, role: str, path: Path | None = None, *, trace_frames: bool = True):
        self.role = role
        self.trace_frames = trace_frames
        self.started = time.monotonic()
        self.lock = threading.Lock()
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        self.file = path.open("a", encoding="utf-8") if path is not None else None

    def emit(self, event: str, **fields) -> None:
        record = {"time_utc": datetime.now(timezone.utc).isoformat(),
                  "elapsed_ms": round((time.monotonic() - self.started) * 1000, 3),
                  "role": self.role, "event": event, **fields}
        # 建链线程共享日志器；锁保证不会把两条事件写到同一行。
        with self.lock:
            line = json.dumps(record, ensure_ascii=True, allow_nan=False)
            print(line, flush=True)
            if self.file is not None:
                self.file.write(line + "\n")
                self.file.flush()

    def close(self) -> None:
        if self.file is not None:
            self.file.close()

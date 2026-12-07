"""根据配置启动独立 TCP 进程；默认在临时目录运行并自动删除日志。"""

import json
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from ..communicate_layer.topology import CONFIG_PATH, load_profile, stage_chain
from .session import probe_routes

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class DemoSettings:
    config: Path = CONFIG_PATH
    port_offset: int = 0
    rounds: int = 3
    payload_bytes: int = 65536
    startup_timeout: float = 15
    io_timeout: float = 10
    timeout: float = 60


def _events(path: Path) -> list[dict]:
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def _run_group(settings: DemoSettings, output: Path) -> dict:
    nodes, links = load_profile("loopback", settings.config, settings.port_offset)
    stages = stage_chain(links)
    roles = ["A", "P", *stages]
    processes: dict[str, subprocess.Popen] = {}
    started, error = time.monotonic(), None
    with ExitStack() as stack:
        try:
            # 只启动配置启用的角色。默认 A/P/B/C，不创建 D 或合并 A/P。
            for role in roles:
                log = stack.enter_context((output / f"{role}.jsonl").open("w", encoding="utf-8"))
                command = [sys.executable, "-B", "-u", "-m", "main.node", "--role", role,
                           "--profile", "loopback", "--config", str(settings.config.resolve()),
                           "--port-offset", str(settings.port_offset), "--rounds", str(settings.rounds),
                           "--payload-bytes", str(settings.payload_bytes),
                           "--startup-timeout", str(settings.startup_timeout),
                           "--io-timeout", str(settings.io_timeout)]
                processes[role] = subprocess.Popen(
                    command, cwd=PROJECT_ROOT, stdin=subprocess.DEVNULL, stdout=log,
                    stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            deadline = started + settings.timeout
            while True:
                codes = {role: process.poll() for role, process in processes.items()}
                failed = {role: code for role, code in codes.items() if code not in (None, 0)}
                if failed:
                    raise RuntimeError(f"Node failure: {failed}")
                if all(code == 0 for code in codes.values()):
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError("Whole demo deadline exceeded.")
                time.sleep(0.05)
        except (OSError, RuntimeError, TimeoutError, KeyboardInterrupt) as exc:
            error = f"{type(exc).__name__}: {exc}"
        finally:
            # 仅清理自己创建的子进程，不按名称终止其他 Python 程序。
            for process in processes.values():
                if process.poll() is None:
                    process.terminate()
            for process in processes.values():
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)

    events = {role: _events(output / f"{role}.jsonl") for role in processes}
    passes = [event for records in events.values() for event in records if event.get("event") == "node_pass"]
    connected = [event for records in events.values() for event in records
                 if event.get("event") == "link_up" and event.get("direction") == "connected"]
    probes = [event for event in events.get("A", []) if event.get("event") == "probe_verified"]
    expected = {(step, direction) for step in range(1, settings.rounds + 1)
                for direction in ("forward", "reverse")}
    observed = {(event["step_id"], event["direction"]) for event in probes}
    routes = probe_routes(stages)
    valid_routes = all(event.get("trace") == routes.get(event.get("direction")) for event in probes)
    expected_links = {f"{link.source}->{link.target}" for link in links}
    if error is None and not (
        len(passes) == len(nodes) and {event["role"] for event in passes} == set(nodes)
        and len({event["run_id"] for event in passes}) == 1
        and len(connected) == len(links) and {event["link"] for event in connected} == expected_links
        and len(probes) == 2 * settings.rounds and observed == expected and valid_routes
    ):
        error = "Incomplete node, session, connection or probe evidence."
    # 默认日志会被删除，所以终端摘要保留各节点错误，便于定位失败。
    node_errors = {role: [event["error"] for event in records if event.get("event") == "node_error"]
                   for role, records in events.items()}
    return {"status": "passed" if error is None else "failed", "error": error,
            "node_errors": {role: errors for role, errors in node_errors.items() if errors},
            "run_id": passes[0]["run_id"] if passes else None, "roles": roles, "stages": list(stages),
            "connections": len(connected), "rounds": settings.rounds,
            "payload_bytes": settings.payload_bytes, "verified_roundtrips": len(probes),
            "exit_codes": {role: process.returncode for role, process in processes.items()},
            "elapsed_ms": round((time.monotonic() - started) * 1000, 3)}


def run_local_demo(settings: DemoSettings, output_dir: Path | None = None) -> dict:
    """只有显式指定 output_dir 才保留证据；默认成功/失败都会清理临时文件。"""
    load_profile("loopback", settings.config, settings.port_offset)
    if output_dir is None:
        with tempfile.TemporaryDirectory(prefix="comesh-") as directory:
            summary = _run_group(settings, Path(directory))
        return {**summary, "logs_retained": False, "logs_dir": None}
    output = output_dir.resolve()
    output.mkdir(parents=True, exist_ok=False)
    summary = {**_run_group(settings, output), "logs_retained": True, "logs_dir": str(output)}
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary

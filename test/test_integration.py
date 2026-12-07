"""独立进程验收、阶段扩展、产物清理和真实故障测试。"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path

from comesh.communicate_layer.protocol import recv_frame, send_frame
from comesh.communicate_layer.topology import load_profile
from _support import make_config, message

ROOT = Path(__file__).resolve().parent.parent


class IntegrationTests(unittest.TestCase):
    def _demo(self, *, stages=("B", "C"), retain=True, timeout="20"):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            config = make_config(work, stages)
            command = [sys.executable, "-B", "-m", "main.local_demo", "--config", str(config),
                       "--rounds", "3", "--payload-bytes", "65536", "--timeout", timeout,
                       "--startup-timeout", "6", "--io-timeout", "3"]
            if retain:
                command += ["--output-dir", str(work / "logs")]
            environment = {**os.environ, "TEMP": str(work), "TMP": str(work), "TMPDIR": str(work)}
            result = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True,
                                    text=True, encoding="utf-8", timeout=25)
            summary = json.loads(result.stdout)
            if timeout == "0.001":
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertEqual(summary["status"], "failed")
            else:
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(summary["status"], "passed")
                self.assertEqual(summary["connections"], len(stages) + 2)
                self.assertEqual(summary["verified_roundtrips"], 6)
                self.assertEqual(summary["exit_codes"], dict.fromkeys(["A", "P", *stages], 0))
            self.assertEqual(summary["logs_retained"], retain)
            if retain:
                stored = json.loads((work / "logs/summary.json").read_text(encoding="utf-8"))
                self.assertEqual(stored, summary)
                for role in ("A", "P", *stages):
                    records = [json.loads(line) for line in (work / f"logs/{role}.jsonl").read_text().splitlines()]
                    links = [event for event in records if event["event"] == "link_up"]
                    self.assertEqual(len(links), 1 if role == "A" else 3 if role == "P" else 2)
                    self.assertEqual(records[-1]["event"], "node_pass")
            else:
                self.assertIsNone(summary["logs_dir"])
                self.assertEqual(list(work.glob("comesh-*")), [])

    def test_four_processes_reuse_four_connections(self):
        self._demo()

    def test_d_can_be_added_by_configuration_only(self):
        self._demo(stages=("B", "C", "D"))

    def test_default_demo_removes_temporary_logs(self):
        self._demo(retain=False)

    def test_failed_demo_also_removes_temporary_logs(self):
        self._demo(retain=False, timeout="0.001")

    def test_missing_peers_exit_nonzero_with_a_deadline(self):
        with tempfile.TemporaryDirectory() as directory:
            config = make_config(Path(directory))
            result = subprocess.run(
                [sys.executable, "-B", "-m", "main.node", "--role", "P", "--config", str(config),
                 "--startup-timeout", "0.6", "--io-timeout", "0.5"], cwd=ROOT,
                capture_output=True, text=True, encoding="utf-8", timeout=6)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn('"event": "node_error"', result.stdout)
            self.assertIn("TimeoutError", result.stdout)

    def _broken_session(self, *, corrupt_payload: bool):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            work = Path(directory)
            config = make_config(work)
            nodes, links = load_profile("loopback", config)
            processes = {}
            try:
                for role in "PBC":
                    log = stack.enter_context((work / f"{role}.jsonl").open("w", encoding="utf-8"))
                    processes[role] = subprocess.Popen(
                        [sys.executable, "-B", "-u", "-m", "main.node", "--role", role,
                         "--config", str(config), "--startup-timeout", "6", "--io-timeout", "2"],
                        cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                endpoint = (nodes["P"], links[0].port)
                deadline = time.monotonic() + 5
                while True:
                    try:
                        client = socket.create_connection(endpoint, timeout=0.3)
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise
                        time.sleep(0.05)
                with client:
                    client.settimeout(5)
                    send_frame(client, message(src="A", dst="P", run_id="startup", hello_id="a" * 32))
                    self.assertEqual(recv_frame(client).header["type"], "HELLO_ACK")
                    self.assertEqual(recv_frame(client).header["type"], "READY")
                    if corrupt_payload:
                        send_frame(client, message("START", src="A", dst="P", rounds=1, payload_bytes=4))
                        self.assertEqual(recv_frame(client).header["type"], "STARTED")
                        send_frame(client, message("PROBE", src="A", dst="P", step_id=1,
                                                  direction="forward", trace=["A"], sha256="0" * 64,
                                                  dtype="f32le", shape=[1, 1]), b"abcd")
                    # 否则 READY 后断开 A，检查其余真实进程都失败退出。
                for role, process in processes.items():
                    self.assertEqual(process.wait(timeout=6), 1, role)
                p_log = (work / "P.jsonl").read_text(encoding="utf-8")
                self.assertIn("SHA-256 mismatch" if corrupt_payload else "EOFError", p_log)
                for role in processes:
                    content = (work / f"{role}.jsonl").read_text(encoding="utf-8")
                    self.assertIn('"event": "node_error"', content)
                    self.assertNotIn('"event": "node_pass"', content)
            finally:
                for process in processes.values():
                    if process.poll() is None:
                        process.kill()
                    process.wait(timeout=3)

    def test_disconnect_after_ready_fails_the_session(self):
        self._broken_session(corrupt_payload=False)

    def test_corrupted_payload_fails_the_session(self):
        self._broken_session(corrupt_payload=True)

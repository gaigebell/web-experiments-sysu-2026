"""以五个真实进程比较分布式训练和单进程链式反传。"""

import csv
import importlib.util
import json
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path

from _support import make_config

ROOT = Path(__file__).resolve().parents[1]
ROLES = ("P", "B", "C", "D", "A")


@unittest.skipUnless(all(importlib.util.find_spec(name) for name in ("torch", "numpy")),
                     "Install the optional training dependencies for the five-process test.")
class FiveNodeTrainingTests(unittest.TestCase):
    def test_one_update_matches_monolithic_autograd_and_returns_all_test_rows(self):
        import torch

        from sine_mlp.generate_data import load_dataset
        from sine_mlp.layer_1 import Layer1
        from sine_mlp.layer_2 import Layer2
        from sine_mlp.layer_3 import Layer3

        with tempfile.TemporaryDirectory(prefix="comesh-train-") as directory:
            work = Path(directory)
            config = make_config(work, stages=("B", "C", "D"))
            (work / "train.csv").write_text("omega,t,phi,y\n1,1,0,0.84\n1,2,0,0.91\n", encoding="utf-8")
            (work / "test.csv").write_text(
                "omega,t,phi,y\n1,0,0,0\n1,1,0,0.84\n1,3,0,0.14\n", encoding="utf-8")
            self._run_nodes(work, config)

            report_path, = work.glob("*/A_report.json")
            report = json.loads(report_path.read_text(encoding="utf-8"))
            for role in ROLES:
                records = (work / f"{role}.jsonl").read_text(encoding="utf-8").splitlines()
                result = json.loads(records[-1])
                self.assertEqual(result["event"], "node_pass")
                self.assertEqual(result["run_id"], report["run_id"])
                self.assertEqual(result["completed_steps"], 3)
            self.assertEqual(report["test"]["test_batches"], 2)

            stages = []
            for index, layer_class in enumerate((Layer1, Layer2, Layer3)):
                torch.manual_seed(2026 + index)
                stages.append(layer_class(8))
            model = torch.nn.Sequential(*stages)
            optimizer = torch.optim.Adam(model.parameters(), lr=0.003)
            inputs, labels = load_dataset(work / "train.csv")
            loss = torch.nn.functional.mse_loss(model(inputs), labels)
            loss.backward()
            optimizer.step()
            self.assertAlmostEqual(report["epoch_metrics"][0]["train_mse"], loss.item(), places=6)

            for index, (role, layer) in enumerate(zip("BCD", stages), start=1):
                checkpoint = report_path.parent / f"{role}_layer_{index}.pt"
                received = torch.load(checkpoint, map_location="cpu", weights_only=True)
                torch.testing.assert_close(received, layer.state_dict())
            with (report_path.parent / "A_predictions.csv").open(encoding="utf-8", newline="") as file:
                predictions = torch.tensor([float(row["y_hat"]) for row in csv.DictReader(file)])
            test_inputs, test_labels = load_dataset(work / "test.csv")
            expected = model(test_inputs).detach().squeeze(1)
            torch.testing.assert_close(predictions, expected)
            mse = (expected - test_labels.squeeze(1)).square().mean().item()
            self.assertAlmostEqual(report["test"]["mse"], mse, places=6)

    def _run_nodes(self, work: Path, config: Path) -> None:
        processes: dict[str, subprocess.Popen] = {}
        with ExitStack() as logs:
            try:
                for role in ROLES:
                    log = logs.enter_context((work / f"{role}.jsonl").open("wb"))
                    command = [sys.executable, "-B", "-m", "main.train", "--profile", "loopback",
                               "--role", role, "--config", str(config), "--output-dir", str(work),
                               "--startup-timeout", "60", "--io-timeout", "30"]
                    if role == "A":
                        command += ["--epochs", "1", "--batch-size", "2", "--width", "8",
                                    "--data-dir", str(work)]
                    processes[role] = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
                deadline = time.monotonic() + 120
                for process in processes.values():
                    process.wait(timeout=max(0, deadline - time.monotonic()))
            finally:
                for process in processes.values():
                    if process.poll() is None:
                        process.kill()
                    process.wait()
        for role, process in processes.items():
            log = (work / f"{role}.jsonl").read_text(encoding="utf-8")
            self.assertEqual(process.returncode, 0, f"{role} failed:\n{log}")

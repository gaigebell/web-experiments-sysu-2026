"""实验一 A/P/B/C/D 的同步分布式训练与测试。"""

import csv
import json
import math
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

import torch

from sine_mlp.generate_data import load_dataset
from sine_mlp.layer_1 import Layer1
from sine_mlp.layer_2 import Layer2
from sine_mlp.layer_3 import Layer3

from ..communicate_layer.protocol import ProtocolError
from ..communicate_layer.transport import Network
from .session import control_ring
from .training_protocol import TrainingPlan, receive_tensor, send_tensor

STAGES = ("B", "C", "D")
LAYER_CLASSES = (Layer1, Layer2, Layer3)


@dataclass(frozen=True)
class ClientData:
    plan: TrainingPlan
    train_x: torch.Tensor
    train_y: torch.Tensor
    test_x: torch.Tensor
    test_y: torch.Tensor

    @classmethod
    def load(cls, data_dir: Path, *, epochs: int, batch_size: int, width: int, lr: float) -> "ClientData":
        train_x, train_y = load_dataset(data_dir / "train.csv")
        test_x, test_y = load_dataset(data_dir / "test.csv")
        plan = TrainingPlan(epochs, batch_size, width, lr, len(train_x), len(test_x))
        return cls(plan, train_x, train_y, test_x, test_y)


def _p95_ms(timings: list[float]) -> float:
    return round(sorted(timings)[math.ceil(0.95 * len(timings)) - 1], 3)


def _write_results(path: Path, data: ClientData, predictions: torch.Tensor, report: dict) -> None:
    path.mkdir(parents=True, exist_ok=True)
    with (path / "A_predictions.csv").open("x", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(("omega", "t", "phi", "y", "y_hat", "residual"))
        writer.writerows(torch.cat((data.test_x, data.test_y, predictions,
                                    predictions - data.test_y), dim=1).tolist())
    with (path / "A_report.json").open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, allow_nan=False, indent=2)
        file.write("\n")


def _run_a(net: Network, data: ClientData, output: Path) -> dict:
    plan = data.plan
    net.log.emit("training_data_ready", **asdict(plan))
    peer = net.channels["P"]
    peer.receive("READY", "startup", 0, timeout=net.remaining_startup())
    run_id = uuid.uuid4().hex
    peer.send("START", run_id, 0, **asdict(plan))
    if TrainingPlan.from_frame(peer.receive("STARTED", run_id, 0)) != plan:
        raise ProtocolError("P changed the training plan.")

    shuffler = torch.Generator(device="cpu").manual_seed(303)
    indices = torch.empty(0, dtype=torch.long)
    epoch_start = train_squared_error = 0.0
    train_timings: list[float] = []
    history: list[dict] = []
    test_timings: list[float] = []
    predictions = torch.empty_like(data.test_y)
    for batch in plan.batches():
        end = batch.offset + batch.rows
        if batch.training:
            if batch.offset == 0:
                epoch_start = time.perf_counter()
                indices = torch.randperm(plan.train_rows, generator=shuffler)
                train_squared_error = 0.0
                train_timings.clear()
            selection = indices[batch.offset:end]
            payload = torch.cat((data.train_x[selection], data.train_y[selection]), dim=1)
            started = time.perf_counter()
            send_tensor(peer, "TRAIN_BATCH", run_id, batch.step, payload)
            mse = peer.receive("BATCH_DONE", run_id, batch.step).header.get("mse")
            if isinstance(mse, bool) or not isinstance(mse, (int, float)) or not 0 <= mse < math.inf:
                raise ProtocolError(f"Invalid training MSE at step {batch.step}.")
            train_squared_error += mse * batch.rows
            train_timings.append((time.perf_counter() - started) * 1000)
            if batch.last:
                elapsed = time.perf_counter() - epoch_start
                epoch_report = {"epoch": batch.epoch, "train_mse": train_squared_error / plan.train_rows,
                                "epoch_ms": round(elapsed * 1000, 3), "batch_rtt_p95_ms": _p95_ms(train_timings),
                                "samples_per_sec": round(plan.train_rows / elapsed, 3)}
                history.append(epoch_report)
                net.log.emit("train_epoch", run_id=run_id, **epoch_report)
        else:
            started = time.perf_counter()
            send_tensor(peer, "TEST_INPUT", run_id, batch.step, data.test_x[batch.offset:end])
            prediction = receive_tensor(peer, "PREDICTION", run_id, batch.step, batch.rows, 1)
            test_timings.append((time.perf_counter() - started) * 1000)
            predictions[batch.offset:end] = prediction

    residuals = predictions.double() - data.test_y.double()
    squared_error = residuals.square().sum().item()
    label_variation = (data.test_y.double() - data.test_y.double().mean()).square().sum().item()
    summary = {"test_batches": len(test_timings), "mse": squared_error / plan.test_rows,
               "rmse": math.sqrt(squared_error / plan.test_rows), "mae": residuals.abs().mean().item(),
               "r2": 1 - squared_error / label_variation if label_variation else None,
               "batch_rtt_p95_ms": _p95_ms(test_timings)}
    report = {"run_id": run_id, "plan": asdict(plan), "epoch_metrics": history, "test": summary}
    result_path = output / run_id
    _write_results(result_path, data, predictions, report)
    peer.send("STOP", run_id, plan.stop_step)
    peer.receive("STOPPED", run_id, plan.stop_step)
    net.log.emit("test_summary", run_id=run_id, **summary)
    return {"run_id": run_id, "completed_steps": plan.stop_step - 1, "result_dir": str(result_path)}


def _run_p(net: Network) -> dict:
    client, first, last = (net.channels[role] for role in ("A", "B", "D"))
    client.send("READY", "startup", 0)
    setup = client.receive("START", None, 0)
    run_id = setup.header["run_id"]
    plan = TrainingPlan.from_frame(setup)
    control_ring(net, "START", run_id, 0, **asdict(plan))
    client.send("STARTED", run_id, 0, **asdict(plan))

    forward_seconds = backward_seconds = 0.0
    for batch in plan.batches():
        kind, columns = ("TRAIN_BATCH", 4) if batch.training else ("TEST_INPUT", 3)
        received = receive_tensor(client, kind, run_id, batch.step, batch.rows, columns)
        started = time.perf_counter()
        send_tensor(first, "ACTIVATION", run_id, batch.step, received[:, :3])
        prediction = receive_tensor(last, "ACTIVATION", run_id, batch.step, batch.rows, 1)
        if batch.training:
            forward_seconds += time.perf_counter() - started
            residual = prediction - received[:, 3:]
            mse = residual.square().mean().item()
            if not math.isfinite(mse):
                raise ProtocolError(f"Non-finite training loss at step {batch.step}.")
            # MSE 对预测的梯度。标签留在 P，计算节点只收特征、激活或梯度。
            gradient = residual * (2.0 / batch.rows)
            started = time.perf_counter()
            send_tensor(last, "GRADIENT", run_id, batch.step, gradient)
            first.receive("STEP_DONE", run_id, batch.step)
            backward_seconds += time.perf_counter() - started
            client.send("BATCH_DONE", run_id, batch.step, mse=mse)
            if batch.last:
                net.log.emit("train_epoch_timing", run_id=run_id, epoch=batch.epoch,
                             forward_total_ms=round(forward_seconds * 1000, 3),
                             backward_total_ms=round(backward_seconds * 1000, 3))
                forward_seconds = backward_seconds = 0.0
        else:
            send_tensor(client, "PREDICTION", run_id, batch.step, prediction)

    client.receive("STOP", run_id, plan.stop_step)
    control_ring(net, "STOP", run_id, plan.stop_step)
    client.send("STOPPED", run_id, plan.stop_step)
    return {"run_id": run_id, "completed_steps": plan.stop_step - 1}


def _run_layer(net: Network, output: Path) -> dict:
    setup = control_ring(net, "START", None, 0, read_setup=TrainingPlan.setup_fields)
    run_id = setup.header["run_id"]
    plan = TrainingPlan.from_frame(setup)
    ring = ("P", *STAGES, "P")
    index = STAGES.index(net.role)
    previous, following = net.channels[ring[index]], net.channels[ring[index + 2]]
    torch.manual_seed(2026 + index)
    layer = LAYER_CLASSES[index](plan.width)
    optimizer = layer.make_optimizer(plan.lr)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, plan.epochs, eta_min=min(plan.lr, 0.0002))
    in_cols = 3 if net.role == "B" else plan.width
    out_cols = 1 if net.role == "D" else plan.width
    forward_seconds = backward_seconds = 0.0
    for batch in plan.batches():
        value = receive_tensor(previous, "ACTIVATION", run_id, batch.step, batch.rows, in_cols)
        if batch.training:
            started = time.perf_counter()
            optimizer.zero_grad(set_to_none=True)
            activation, context = layer.forward_train(value)
            forward_seconds += time.perf_counter() - started
            send_tensor(following, "ACTIVATION", run_id, batch.step, activation)
            gradient = receive_tensor(following, "GRADIENT", run_id, batch.step, batch.rows, out_cols)
            started = time.perf_counter()
            upstream = layer.backward(context, gradient)
            optimizer.step()
            if batch.last:
                scheduler.step()
            backward_seconds += time.perf_counter() - started
            if net.role == "B":
                previous.send("STEP_DONE", run_id, batch.step)
            else:
                send_tensor(previous, "GRADIENT", run_id, batch.step, upstream)
            if batch.last:
                net.log.emit("layer_epoch_timing", run_id=run_id, epoch=batch.epoch,
                             forward_compute_ms=round(forward_seconds * 1000, 3),
                             backward_compute_ms=round(backward_seconds * 1000, 3))
                forward_seconds = backward_seconds = 0.0
        else:
            send_tensor(following, "ACTIVATION", run_id, batch.step, layer.predict(value))

    result_path = output / run_id
    result_path.mkdir(parents=True, exist_ok=True)
    checkpoint = result_path / f"{net.role}_layer_{index + 1}.pt"
    with checkpoint.open("xb") as file:
        torch.save(layer.state_dict(), file)
    control_ring(net, "STOP", run_id, plan.stop_step)
    return {"run_id": run_id, "completed_steps": plan.stop_step - 1, "checkpoint": str(checkpoint)}


def run_training(net: Network, output: Path, client_data: ClientData | None = None) -> dict:
    if net.role == "A":
        if client_data is None:
            raise ValueError("A must load the training and test datasets.")
        return _run_a(net, client_data, output)
    control_ring(net, "NETWORK_READY", "startup", 0)
    if net.role == "P":
        return _run_p(net)
    return _run_layer(net, output)

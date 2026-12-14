"""实验一：在当前 PC 上启动 A、P、B、C 或 D 的训练角色。"""

import argparse
import tempfile
from pathlib import Path

from comesh.communicate_layer.topology import TRAINING_CONFIG_PATH, load_profile, stage_chain
from comesh.communicate_layer.transport import Network
from comesh.observability.tracing import EventLog

from ._arguments import positive_seconds

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", choices=("A", "P", "B", "C", "D"), required=True)
    parser.add_argument("--profile", choices=("loopback", "lan"), default="lan")
    parser.add_argument("--config", type=Path, default=TRAINING_CONFIG_PATH)
    parser.add_argument("--port-offset", type=int, default=0)
    parser.add_argument("--startup-timeout", type=positive_seconds, default=180)
    parser.add_argument("--io-timeout", type=positive_seconds, default=60)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "sine_mlp" / "data", help="A only")
    parser.add_argument("--epochs", type=int, default=200, help="A only")
    parser.add_argument("--width", type=int, default=64, help="A only")
    parser.add_argument("--batch-size", type=int, default=512, help="A only")
    parser.add_argument("--lr", type=float, default=0.003, help="A only")
    parser.add_argument("--threads", type=int, default=1, help="PyTorch CPU threads on this PC")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "results",
                        help="Directory for reports and model weights; excluded from Git.")
    parser.add_argument("--log-file", type=Path)
    parser.add_argument("--trace-frames", action="store_true", help="Record individual TCP frame events")
    args = parser.parse_args()
    if args.threads < 1:
        parser.error("--threads must be positive")

    try:
        log = EventLog(args.role, args.log_file, trace_frames=args.trace_frames)
    except OSError as exc:
        parser.error(str(exc))
    try:
        import torch

        from comesh.runtime.training import STAGES, ClientData, run_training

        nodes, links = load_profile(args.profile, args.config, args.port_offset)
        if stage_chain(links) != STAGES:
            raise ValueError("Training requires the configured chain P -> B -> C -> D -> P.")
        output = args.output_dir.resolve()
        if args.role != "P":
            output.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=output):
                pass
        torch.set_num_threads(args.threads)
        client_data = None
        if args.role == "A":
            client_data = ClientData.load(args.data_dir, epochs=args.epochs, batch_size=args.batch_size,
                                          width=args.width, lr=args.lr)
        log.emit("node_start", profile=args.profile, address=nodes[args.role],
                 torch_version=torch.__version__, cpu_threads=args.threads)
        with Network(args.role, nodes, links, args.startup_timeout, args.io_timeout, log) as network:
            report = run_training(network, output, client_data)
            peers = {name: channel.stats() for name, channel in network.channels.items()}
        log.emit("node_pass", **report, connections=len(peers), peers=peers)
        return 0
    except ImportError as exc:
        log.emit("node_error", error_type=type(exc).__name__,
                 error=f"{exc}. Install requirements-training.txt in the selected Python environment.")
        return 1
    except (OSError, EOFError, ValueError, RuntimeError, KeyboardInterrupt) as exc:
        log.emit("node_error", error_type=type(exc).__name__, error=str(exc))
        return 1
    finally:
        log.close()


if __name__ == "__main__":
    raise SystemExit(main())

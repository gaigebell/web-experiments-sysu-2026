"""运行单个独立节点；当前部署 A/P/B/C，新增阶段通过配置启用。"""

import argparse
from pathlib import Path

from comesh.communicate_layer.topology import CONFIG_PATH, ROLES, load_profile
from comesh.communicate_layer.transport import Network
from comesh.observability.tracing import EventLog
from comesh.runtime.session import run_session
from ._arguments import positive_seconds, validate_probe


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", choices=sorted(ROLES), required=True)
    parser.add_argument("--profile", choices=("loopback", "lan"), default="loopback")
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument("--port-offset", type=int, default=0)
    parser.add_argument("--startup-timeout", type=positive_seconds, default=30)
    parser.add_argument("--io-timeout", type=positive_seconds, default=15)
    parser.add_argument("--rounds", type=int, default=3, help="Used by A only.")
    parser.add_argument("--payload-bytes", type=int, default=65536, help="Used by A only.")
    parser.add_argument("--log-file", type=Path, help="Optional; otherwise stdout only.")
    args = parser.parse_args()
    validate_probe(parser, args.rounds, args.payload_bytes)
    log = EventLog(args.role, args.log_file)
    try:
        nodes, links = load_profile(args.profile, args.config, args.port_offset)
        if args.role not in nodes:
            raise ValueError(f"Role {args.role} is not enabled in this configuration.")
        log.emit("node_start", profile=args.profile, address=nodes[args.role])
        with Network(args.role, nodes, links, args.startup_timeout, args.io_timeout, log) as net:
            report = run_session(net, args.rounds, args.payload_bytes)
            peers = {peer: channel.stats() for peer, channel in net.channels.items()}
        log.emit("node_pass", **report, connections=len(peers), peers=peers)
        return 0
    except (OSError, EOFError, ValueError, KeyboardInterrupt) as exc:
        log.emit("node_error", error_type=type(exc).__name__, error=str(exc))
        return 1
    finally:
        log.close()


if __name__ == "__main__":
    raise SystemExit(main())

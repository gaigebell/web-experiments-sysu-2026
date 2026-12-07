"""CoMesh 本地通信验收；默认启动四个进程，结束自动清理临时日志。"""

import argparse
import json
from pathlib import Path

from comesh.communicate_layer.topology import CONFIG_PATH
from comesh.runtime.local_cluster import DemoSettings, run_local_demo
from ._arguments import positive_seconds, validate_probe


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument("--port-offset", type=int, default=0)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--payload-bytes", type=int, default=65536)
    parser.add_argument("--startup-timeout", type=positive_seconds, default=15)
    parser.add_argument("--io-timeout", type=positive_seconds, default=10)
    parser.add_argument("--timeout", type=positive_seconds, default=60)
    parser.add_argument("--output-dir", type=Path, help="Explicitly retain logs; must be a new directory.")
    args = parser.parse_args()
    validate_probe(parser, args.rounds, args.payload_bytes)
    settings = DemoSettings(config=args.config, port_offset=args.port_offset, rounds=args.rounds,
                            payload_bytes=args.payload_bytes, startup_timeout=args.startup_timeout,
                            io_timeout=args.io_timeout, timeout=args.timeout)
    try:
        summary = run_local_demo(settings, args.output_dir)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(summary, indent=2), flush=True)
    return 0 if summary["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())

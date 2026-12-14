"""检查解释器、虚拟环境、源码/配置指纹，以及可选的 LAN 本地地址绑定。"""

import argparse
import hashlib
import json
import platform
import socket
import sys
from pathlib import Path

from comesh.communicate_layer.topology import CONFIG_PATH, ROLES, load_profile, stage_chain

ROOT = Path(__file__).resolve().parent.parent


def _source_fingerprint() -> str:
    digest = hashlib.sha256()
    for path in sorted([*ROOT.glob("comesh/**/*.py"), *ROOT.glob("main/**/*.py"),
                        *ROOT.glob("sine_mlp/*.py")]):
        digest.update(path.relative_to(ROOT).as_posix().encode("utf-8"))
        # 不同复制工具可能转换 CRLF/LF，统一换行后再比较源代码。
        digest.update(path.read_text(encoding="utf-8").replace("\r\n", "\n").encode("utf-8"))
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("loopback", "lan"), default="loopback")
    parser.add_argument("--role", choices=sorted(ROLES))
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument("--require-venv", action="store_true")
    args = parser.parse_args()
    in_venv = sys.prefix != sys.base_prefix
    errors = []
    if sys.version_info < (3, 10):
        errors.append("Python 3.10 or newer is required; Python 3.13 is recommended.")
    if args.require_venv and not in_venv:
        errors.append("Use .venv/Scripts/python.exe to run this check.")
    report = {"python": platform.python_version(), "executable": sys.executable,
              "platform": platform.platform(), "architecture": platform.machine(),
              "is_venv": in_venv, "third_party_dependencies": [],
              "source_sha256": _source_fingerprint()}
    try:
        nodes, links = load_profile(args.profile, args.config)
        report.update({"configured_roles": list(nodes), "stages": list(stage_chain(links)),
                       "config_sha256": hashlib.sha256(json.dumps(
                           {"nodes": nodes, "links": [vars(link) for link in links]},
                           sort_keys=True).encode()).hexdigest()})
        if args.role is not None:
            if args.role not in nodes:
                raise ValueError(f"Role {args.role} is not enabled in this configuration.")
            # 只绑定临时端口核对 IP 是否属于本机，不占用业务监听口、不改网卡。
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.bind((nodes[args.role], 0))
            report["local_address_bind"] = {"role": args.role, "address": nodes[args.role], "status": "passed"}
    except (OSError, ValueError) as exc:
        errors.append(str(exc))
    report.update({"status": "passed" if not errors else "failed", "errors": errors})
    print(json.dumps(report, indent=2), flush=True)
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())

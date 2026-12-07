"""只预览 CoMesh 的节点、阶段顺序和链路，不修改网络配置。"""

import argparse
from pathlib import Path

from comesh.communicate_layer.topology import CONFIG_PATH, load_profile, stage_chain


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("loopback", "lan"), required=True)
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument("--port-offset", type=int, default=0)
    args = parser.parse_args()
    try:
        nodes, links = load_profile(args.profile, args.config, args.port_offset)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print("Stages: " + " -> ".join(stage_chain(links)))
    for link in links:
        print(f"{link.source} ({nodes[link.source]}) -> "
              f"{link.target} ({nodes[link.target]}:{link.port})")


if __name__ == "__main__":
    main()

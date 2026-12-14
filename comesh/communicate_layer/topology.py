"""配置 A/P 与有序阶段链；当前 B/C，后续可通过配置增加 D/E/F/G。"""

import ipaddress
import json
from dataclasses import dataclass
from pathlib import Path

WORKER_ROLES = tuple("BCDEFG")
ROLES = frozenset({"A", "P", *WORKER_ROLES})
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "profiles.json"
TRAINING_CONFIG_PATH = CONFIG_PATH.with_name("training_profiles.json")


@dataclass(frozen=True)
class Link:
    source: str
    target: str
    port: int


def stage_chain(links: list[Link]) -> tuple[str, ...]:
    """沿 P 的出站链路追踪阶段顺序；不依赖 B/C 的硬编码位置。"""
    successors = {link.source: link.target for link in links if link.source != "A"}
    stages = []
    current = successors.get("P")
    while current != "P":
        if current not in WORKER_ROLES or current in stages:
            raise ValueError("Stage links must form one non-empty P -> stages -> P ring.")
        stages.append(current)
        current = successors.get(current)
    if len(stages) < 2:
        raise ValueError("At least two distinct stages are required.")
    return tuple(stages)


def load_profile(
    profile: str, path: Path = CONFIG_PATH, port_offset: int = 0
) -> tuple[dict[str, str], list[Link]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    try:
        nodes = data["profiles"][profile]
        stages = data["stages"]
        links = [Link(**entry) for entry in data["links"]]
    except (KeyError, TypeError) as exc:
        raise ValueError(f"Invalid profile, stages or link table: {profile}") from exc
    if (not isinstance(stages, list) or len(stages) < 2
            or any(not isinstance(role, str) or role not in WORKER_ROLES for role in stages)
            or len(stages) != len(set(stages))):
        raise ValueError("stages must contain at least two distinct roles from B/C/D/E/F/G.")
    if not isinstance(nodes, dict) or set(nodes) != {"A", "P", *stages}:
        raise ValueError("The profile must contain exactly A, P, and the configured stages.")
    for host in nodes.values():
        if not isinstance(host, str):
            raise ValueError("Each node address must be an IPv4 string.")
        address = ipaddress.IPv4Address(host)
        if address.is_unspecified or address.is_multicast:
            raise ValueError(f"Expected a host IPv4 address, got {host}.")
    chain = ["P", *stages, "P"]
    expected = {("A", "P"), *zip(chain, chain[1:])}
    if (any(not isinstance(link.source, str) or not isinstance(link.target, str) for link in links)
            or len(links) != len(expected)
            or {(link.source, link.target) for link in links} != expected):
        raise ValueError("Links must match A -> P and P -> configured stages -> P.")
    if type(port_offset) is not int:
        raise ValueError("Port offset must be an integer.")
    if any(type(link.port) is not int or not 1 <= link.port <= 65535 for link in links):
        raise ValueError("TCP ports must be integers between 1 and 65535.")
    links = [Link(link.source, link.target, link.port + port_offset) for link in links]
    if any(not 1 <= link.port <= 65535 for link in links):
        raise ValueError("Port offset produces a port outside 1..65535.")
    if len({(nodes[link.target], link.port) for link in links}) != len(links):
        raise ValueError("Two links cannot share a listener address and port.")
    return nodes, links

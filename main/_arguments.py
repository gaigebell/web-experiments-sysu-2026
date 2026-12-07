"""命令行入口共用的参数校验。"""

import argparse
import math

from comesh.communicate_layer.protocol import MAX_PAYLOAD
from comesh.runtime.session import MAX_ROUNDS


def positive_seconds(value: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("Expected finite positive seconds.")
    return number


def validate_probe(parser: argparse.ArgumentParser, rounds: int, size: int) -> None:
    if not 1 <= rounds <= MAX_ROUNDS:
        parser.error(f"--rounds must be in 1..{MAX_ROUNDS}")
    if not 4 <= size <= MAX_PAYLOAD or size % 4:
        parser.error("--payload-bytes must be a multiple of 4 in 4..8388608")

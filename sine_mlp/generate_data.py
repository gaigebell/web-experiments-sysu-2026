"""生成拟合 sin(omega * t + phi) 所用的训练集和测试集。"""

import argparse
import math
from pathlib import Path

import numpy as np
import torch


# 三列输入按 omega、t、phi 排列，omega * t 和 phi 都以弧度计。
LOWER = (0.5, 0.0, -math.pi)
UPPER = (2.5, 2.0 * math.pi, math.pi)
TRAIN_SIZE = 32_768
TEST_SIZE = 4_096
DATA_DIR = Path(__file__).resolve().parent / "data"


def target(inputs: torch.Tensor) -> torch.Tensor:
    """输入形状为 [批大小, 3]，返回形状为 [批大小, 1] 的标签。"""
    omega, time, phi = inputs.unbind(dim=-1)
    return torch.sin(omega * time + phi).unsqueeze(-1)


def generate_dataset(size: int, seed: int, csv_path: Path) -> None:
    """在指定区间独立均匀采样，并按 omega,t,phi,y 四列写入 CSV。"""
    generator = torch.Generator(device="cpu").manual_seed(seed)
    lower = torch.tensor(LOWER, dtype=torch.float32, device="cpu")
    upper = torch.tensor(UPPER, dtype=torch.float32, device="cpu")
    inputs = lower + (upper - lower) * torch.rand(
        size, 3, generator=generator, dtype=torch.float32, device="cpu"
    )
    np.savetxt(
        csv_path,
        torch.cat((inputs, target(inputs)), dim=1).numpy(),
        delimiter=",",
        header="omega,t,phi,y",
        comments="",
        fmt="%.9g",
    )


def load_dataset(csv_path: Path) -> tuple[torch.Tensor, torch.Tensor]:
    """从生成的 CSV 读出 CPU float32 的输入 [N, 3] 和标签 [N, 1]。"""
    with csv_path.open(encoding="utf-8") as dataset:
        if dataset.readline().strip() != "omega,t,phi,y":
            raise ValueError(f"CSV 表头应为 omega,t,phi,y：{csv_path}")
        values = np.loadtxt(dataset, delimiter=",", dtype=np.float32, ndmin=2)
    if not len(values) or values.shape[1] != 4 or not np.isfinite(values).all():
        raise ValueError(f"数据须为非空的四列有限数值：{csv_path}")
    return torch.from_numpy(values[:, :3]), torch.from_numpy(values[:, 3:])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DATA_DIR)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    generate_dataset(TRAIN_SIZE, 101, args.output_dir / "train.csv")
    generate_dataset(TEST_SIZE, 202, args.output_dir / "test.csv")
    print(f"已写入 {TRAIN_SIZE:,} 条训练数据和 {TEST_SIZE:,} 条测试数据：{args.output_dir}")


if __name__ == "__main__":
    main()

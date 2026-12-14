"""第 1 层（B）。接口由 LayerStage 提供，构造后可在本机独立调用。"""

import torch
from torch import nn

from .generate_data import LOWER, UPPER
from .layer_stage import DEFAULT_WIDTH, LayerStage


class Layer1(LayerStage):
    """读取原始 [N, 3] 输入，归一化后经线性层和 ReLU 得到 [N, width]。

    forward_train(x) 返回 h1 和本地上下文；backward(ctx, dh1) 返回 dx。
    make_optimizer(lr) 创建本层优化器；predict(x) 仅计算 h1。
    """

    def __init__(self, width: int = DEFAULT_WIDTH):
        super().__init__()
        lower = torch.tensor(LOWER, dtype=torch.float32, device="cpu")
        upper = torch.tensor(UPPER, dtype=torch.float32, device="cpu")
        self.register_buffer("input_center", (upper + lower) / 2)
        self.register_buffer("input_half_range", (upper - lower) / 2)
        self.linear = nn.Linear(3, width, device="cpu", dtype=torch.float32)

    def forward(self, inputs: torch.Tensor) -> torch.Tensor:
        # 固定区间映射到 [-1, 1]，始终作用于原始输入列 omega、t、phi。
        scaled = (inputs - self.input_center) / self.input_half_range
        return torch.relu(self.linear(scaled))

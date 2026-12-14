"""第 2 层（C）。接口由 LayerStage 提供，构造后可在本机独立调用。"""

import torch
from torch import nn

from .layer_stage import DEFAULT_WIDTH, LayerStage


class Layer2(LayerStage):
    """读取 [N, width] 的 h1，经线性层和 ReLU 得到同维度的 h2。

    forward_train(h1) 返回 h2 和本地上下文；backward(ctx, dh2) 返回 dh1。
    make_optimizer(lr) 创建本层优化器；predict(h1) 仅计算 h2。
    """

    def __init__(self, width: int = DEFAULT_WIDTH):
        super().__init__()
        self.linear = nn.Linear(width, width, device="cpu", dtype=torch.float32)

    def forward(self, inputs: torch.Tensor) -> torch.Tensor:
        return torch.relu(self.linear(inputs))

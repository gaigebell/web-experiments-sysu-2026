"""第 3 层（D）。接口由 LayerStage 提供，构造后可在本机独立调用。"""

import torch
from torch import nn

from .layer_stage import DEFAULT_WIDTH, LayerStage


class Layer3(LayerStage):
    """读取 [N, width] 的 h2，经线性层输出 [N, 1] 的预测值。

    forward_train(h2) 返回预测值和本地上下文；backward(ctx, dy_hat) 返回 dh2。
    make_optimizer(lr) 创建本层优化器；predict(h2) 仅计算预测值。
    """

    def __init__(self, width: int = DEFAULT_WIDTH):
        super().__init__()
        self.linear = nn.Linear(width, 1, device="cpu", dtype=torch.float32)

    def forward(self, inputs: torch.Tensor) -> torch.Tensor:
        return self.linear(inputs)

"""三个 CPU 网络层共用的训练、梯度和优化器接口。"""

from dataclasses import dataclass, field

import torch
from torch import nn


DEFAULT_WIDTH = 64


@dataclass(eq=False)
class ForwardContext:
    """一次训练前向的本地计算图，仅由执行该次前向的层持有和使用。"""

    _stage: "LayerStage" = field(repr=False)
    _graph: tuple[torch.Tensor, torch.Tensor] | None = field(repr=False)


class LayerStage(nn.Module):
    """各层独立持有参数，通过普通 CPU 张量交换前向结果和反向梯度。"""

    def forward_train(self, inputs: torch.Tensor) -> tuple[torch.Tensor, ForwardContext]:
        """训练前向。返回可传给下一层的输出和当前层应保留的反传上下文。"""
        if inputs.device.type != "cpu" or inputs.dtype != torch.float32:
            raise ValueError("训练输入应为 CPU float32 张量")
        self.train()
        with torch.enable_grad():
            # 切断上一层的计算图，仍跟踪本层对输入的梯度。
            local_input = inputs.detach().requires_grad_(True)
            local_output = self(local_input)
        return local_output.detach(), ForwardContext(self, (local_input, local_output))

    def backward(self, context: ForwardContext, output_grad: torch.Tensor) -> torch.Tensor:
        """传入 dL/d输出，累积本层参数梯度，并返回可传给上一层的 dL/d输入。"""
        if context._stage is not self or context._graph is None:
            raise ValueError("反传上下文须来自当前层，且每个上下文只能使用一次")
        local_input, local_output = context._graph
        if output_grad.shape != local_output.shape:
            raise ValueError(f"输出梯度形状应为 {tuple(local_output.shape)}")
        if output_grad.device.type != "cpu" or output_grad.dtype != torch.float32:
            raise ValueError("输出梯度应为 CPU float32 张量")

        local_output.backward(output_grad.detach())
        # 本层的反向已完成，释放上下文对前向图和输入的引用。
        context._graph = None
        return local_input.grad.detach()

    def make_optimizer(self, lr: float = 0.003) -> torch.optim.Adam:
        """创建只管理本层参数的 Adam，调用方负责清梯度与更新参数。"""
        return torch.optim.Adam(self.parameters(), lr=lr)

    @torch.no_grad()
    def predict(self, inputs: torch.Tensor) -> torch.Tensor:
        """推理前向，适用于测试或部署，无须保留反传上下文。"""
        if inputs.device.type != "cpu" or inputs.dtype != torch.float32:
            raise ValueError("推理输入应为 CPU float32 张量")
        self.eval()
        return self(inputs)

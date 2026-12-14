# CoMesh（协算网）

计算机网络课程的分布式协同计算项目，包含 **A/P/B/C 四节点通信验收**和 **A/P/B/C/D 五角色分布式训练**。目前四台 Windows 仍分别承担 A、P、B、C，暂不启用 D，不合并角色。

训练功能迁自 `jiwang-offline-win64-py310`。A 读取数据和发起测试，P 计算损失，B/C/D 各持有正弦 MLP 的一层。完整训练须增加第五台 PC 作为 D，不能仅删除配置中的 D 来改成四机训练。接线、环境和验收见 [五机训练手册](docs/five_pc_training.md)。

## 目录

```text
comesh/
├─ communicate_layer/       # 帧协议、拓扑、TCP 长连接及握手
├─ runtime/                 # 会话状态机、本地进程编排
├─ observability/           # 结构化日志
└─ config/                  # 五机训练与四机探测的地址、端口、阶段顺序
main/                       # 五机训练、通信探测及环境检查入口
sine_mlp/                   # 三层 CPU 网络与原始训练、测试 CSV
test/                      # 单元测试与真实 TCP 集成测试
scripts/setup_windows.ps1   # 创建并检查本机 .venv
install-offline.cmd         # 从本地 wheelhouse 安装 .venv-training
run-node.cmd                # 启动本机的五角色训练节点
requirements.txt            # 单独运行通信探测的依赖（仅标准库）
requirements-training.txt   # 五机训练所用的 PyTorch 和 NumPy
requirements-offline.txt    # Windows x64 / Python 3.10 离线依赖及哈希
docs/                       # 架构说明、五机训练与四机探测手册
experiment-2/               # 原有 C/UDP 实验
```

## 四节点通信探测

安装 Python 3.13（64 位）后，在仓库根目录运行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup_windows.ps1
.\.venv\Scripts\python.exe -B -m main.check_environment --require-venv
.\.venv\Scripts\python.exe -B -m main.topology --profile lan
.\.venv\Scripts\python.exe -B -m main.local_demo
.\.venv\Scripts\python.exe -B -m unittest discover -s test -v
```

已有 Python 但需要明确解释器时，给安装脚本加 `-BasePython 'C:\实际Python目录\python.exe'`。后续始终调用项目解释器，无需激活环境，不会与 Conda/系统 Python 混用。

默认验收启动 A/P/B/C 四个真实进程，复用四条连接，执行 3 轮、6 次双向校验。成功时 `status=passed`、`connections=4`、`verified_roundtrips=6`，四个退出码均为 0。

## 五角色训练

训练另建 `.venv-training`，保留通信验收的 `.venv`。离线安装要求提前装好 Windows 64 位 Python 3.10；Python 安装程序和大体积 wheel 文件不随 Git 仓库提交。已有离线包时可直接引用其中的依赖目录：

```powershell
.\install-offline.cmd 'C:\实际Python310目录\python.exe' 'D:\离线包\wheelhouse'
```

也可以按 [五机训练手册](docs/five_pc_training.md) 联网安装。离线说明见 [README-OFFLINE.md](README-OFFLINE.md)。普通的 `scripts/setup_windows.ps1` 仅配置通信环境，不安装训练依赖。

配置好五台的 IP、路由和防火墙后，分别运行 `run-node.cmd P`、`run-node.cmd B`、`run-node.cmd C`、`run-node.cmd D`，最后在 A 运行 `run-node.cmd A smoke` 试跑一轮。四台机器阶段继续使用 `main.node` 通信入口。

## 日志策略

本地验收默认使用临时目录，成功或失败都会清理，不创建 artifacts。单节点默认只输出终端。仅显式指定参数才保留日志：

```powershell
.\.venv\Scripts\python.exe -B -m main.local_demo --output-dir .\logs\review-01
```

输出目录必须不存在，避免覆盖已有证据。查看完后可删除该次目录。

训练会保留实际验收结果：报告和模型权重在 `results/<run_id>/`，启动脚本的日志在 `logs/`。这些目录均不进入 Git；确认结果后按需清理。测试使用临时目录并自动清理。

安装环境、依赖、四机命令及验证目标见 [Windows 四机部署手册](docs/windows_deployment.md)；协议和阶段扩展方法见 [通信层设计](docs/communication.md)。

# CoMesh（协算网）

计算机网络课程的分布式协同计算项目。当前部署 **A、P、B、C 四个独立节点**：本机作为 A，另外三台 Windows 分别作为 P、B、C。A/P 职责分开，暂不启用 D。

当前里程碑为 TCP 通信验收，尚未接入模型训练。各阶段共用同一执行器，后续通过配置增加 D/E/F/G。

## 目录

```text
comesh/
├─ communicate_layer/       # 帧协议、拓扑、TCP 长连接及握手
├─ runtime/                 # 会话状态机、本地进程编排
├─ observability/           # 结构化日志
└─ config/profiles.json     # 地址、端口和阶段顺序
main/                       # 所有程序入口
test/                      # 单元测试与真实 TCP 集成测试
scripts/setup_windows.ps1   # 创建并检查本机 .venv
requirements.txt            # 当前无第三方依赖
docs/                      # 架构说明、四机部署与验收手册
experiment-2/               # 原有 C/UDP 实验
```

## 首次运行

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

## 日志策略

本地验收默认使用临时目录，成功或失败都会清理，不创建 artifacts。单节点默认只输出终端。仅显式指定参数才保留日志：

```powershell
.\.venv\Scripts\python.exe -B -m main.local_demo --output-dir .\logs\review-01
```

输出目录必须不存在，避免覆盖已有证据。查看完后可删除该次目录。

安装环境、依赖、四机命令及验证目标见 [Windows 四机部署手册](docs/windows_deployment.md)；协议和阶段扩展方法见 [通信层设计](docs/communication.md)。

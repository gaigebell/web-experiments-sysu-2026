# CoMesh Windows 离线训练安装

本仓库已迁入 `jiwang-offline-win64-py310/project/` 的训练源码、训练与测试 CSV，并把启动脚本适配到仓库根目录。完整训练需要 A、P、B、C、D 五台独立 PC；四台阶段继续按 [四机手册](docs/windows_deployment.md) 验收通信。

离线依赖适用于 **Windows x64、64 位 Python 3.10.x**，包含 CPU 版 PyTorch 2.6.0、NumPy 2.2.6 及间接依赖。`requirements-offline.txt` 锁定全部版本和 SHA-256。Python 安装程序和约 218 MiB 的 `wheelhouse/` 不随 Git 仓库提交；请保留并使用原离线包里的 `wheelhouse`，或复制到各 PC 的本地目录。

## 每台 PC 安装一次

1. 下载或更新本仓库，提前安装 Windows 64 位 Python 3.10。复制完整的 `wheelhouse` 到本机。
2. 在仓库根目录运行下列命令，替换为本机的实际绝对路径：

   ```powershell
   .\install-offline.cmd 'C:\实际Python310目录\python.exe' 'D:\离线包\wheelhouse'
   ```

3. 看到 `Offline installation succeeded` 后即可使用。安装程序创建独立的 `.venv-training`，不修改现有的 `.venv`，不联网下载依赖。

若把 `wheelhouse/` 放在仓库根目录，并且系统的 Python 启动器或 `python` 能找到 64 位 Python 3.10，也可双击 `install-offline.cmd`。脚本会检查解释器版本、离线包哈希、依赖一致性以及 CPU 张量计算。已有但不完整或版本不符的 `.venv-training` 会报错，需要先人工检查或改名，不会自动删除。

本项目原有的 `scripts/setup_windows.ps1` 只安装通信环境，不能代替训练安装。若现场可以联网，也可使用 [五机手册](docs/five_pc_training.md) 中的联网安装方式。

在已有终端中可用 `python -c "import sys,struct; print(sys.version); print(struct.calcsize('P')*8)"` 检查解释器版本和位数。离线安装应显示 `3.10.x` 和 `64`。如导入 PyTorch 报缺少 MSVC 运行时 DLL，请根据报错安装适配该 Windows 的 [Microsoft x64 Visual C++ 运行库](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)，再重试。

## 现场启动

先按实际地址设置 `comesh/config/training_profiles.json` 的 `lan` 部分。五台使用同一份源码与配置。接线、路由、防火墙和验收目标见 [五机手册](docs/five_pc_training.md)；安装和启动脚本不会修改网卡或网络设备。

双击 `run-node.cmd`，在每台机上选自己的角色。先启动 P、B、C、D，再启动 A，首次在 A 选择 **S** 试跑一轮。命令行等价用法如下，每台只执行本机那一条。

```powershell
.\run-node.cmd P
.\run-node.cmd B
.\run-node.cmd C
.\run-node.cmd D
.\run-node.cmd A smoke
```

五台输出相同 `run_id` 的 `node_pass` 后，重新启动 P、B、C、D，并在 A 上运行 `run-node.cmd A full` 做 200 轮正式训练。日志在各机器的 `logs\角色.jsonl`，预测报告和模型权重在 `results\<run_id>\`。这些目录不进入 Git，确认结果后可按需清理。

也可在仓库根目录直接调用入口；需要定制参数时使用这种方式：

```powershell
.\.venv-training\Scripts\python.exe -B -m main.train --role P --profile lan
```

CPU 版 PyTorch 安装源见 [PyTorch 官方版本说明](https://pytorch.org/get-started/previous-versions/#v260)，NumPy 和通用依赖来自 [PyPI](https://pypi.org/)。

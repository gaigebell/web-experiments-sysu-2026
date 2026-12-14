# 实验一 · 五台 Windows PC 训练与测试

把同一份仓库复制到五台 PC，在各自的仓库根目录打开 PowerShell，分别启动 A、P、B、C、D。CPU 网络和两份 CSV 来自 `sine_mlp.7z`。默认使用 32,768 条训练样本和 4,096 条独立测试样本，隐藏层宽度 64，批大小 512，训练 200 轮。

目前只有四台 PC 时，保持 A/P/B/C 职责独立，按 [四机通信手册](windows_deployment.md) 验收通信。本文训练入口固定要求 B/C/D 三个计算阶段，需要增加 D 后再运行。

## 1. 接线、IP 和端口

以下地址沿用课程仓库的子网，给 D 分配了 `192.168.20.13`。若现场已有地址，按实际分配调整本节各值和 `comesh/config/training_profiles.json` 的 `lan` 地址。五台使用同一份配置。

| PC | 角色 | 示例实验 IP/前缀 | 示例网关 | 物理连接 |
| --- | --- | --- | --- | --- |
| A | 读取 CSV、发起训练及测试 | `192.168.10.10/24` | `192.168.10.1` | 路由器 A 侧接口 |
| P | 协调、计算 MSE 及预测梯度 | `192.168.20.10/24` | `192.168.20.1` | 交换机 |
| B | 第 1 层 `3 → 64`、归一化与 ReLU | `192.168.20.11/24` | `192.168.20.1` | 交换机 |
| C | 第 2 层 `64 → 64` 与 ReLU | `192.168.20.12/24` | `192.168.20.1` | 交换机 |
| D | 第 3 层 `64 → 1`、线性输出 | `192.168.20.13/24` | `192.168.20.1` | 交换机 |

路由器示例两个接口分别为 `192.168.10.1/24`、`192.168.20.1/24`，后者接交换机。P/B/C/D 接同一实验 VLAN。A 与计算子网之间使用双向路由并保留源地址，因为接收节点会核对对端的实验 IP。

| 拨号方 | 接收方 | TCP 端口 | 入站允许的源 IP |
| --- | --- | --- | --- |
| A | P | `5000` | `192.168.10.10` |
| P | B | `5001` | `192.168.20.10` |
| B | C | `5002` | `192.168.20.11` |
| C | D | `5003` | `192.168.20.12` |
| D | P | `5004` | `192.168.20.13` |

请在各接收机防火墙上按表允许对应源地址。A 无需入站规则。每条 TCP 连接双向复用，梯度使用原连接返回。

以 D 为例，在 D 的管理员 PowerShell 运行下列命令。P 按表添加两条规则，B、C 各添加一条。现场改过 IP 或端口时，同步替换参数。[Microsoft 入站规则命令说明](https://learn.microsoft.com/en-us/powershell/module/netsecurity/new-netfirewallrule)

```powershell
New-NetFirewallRule -DisplayName 'CoMesh-Sine-D-5003' -Direction Inbound -Action Allow -Protocol TCP -LocalAddress 192.168.20.13 -LocalPort 5003 -RemoteAddress 192.168.20.12
```

## 2. 五台安装同一环境

训练统一使用 Windows 64 位 Python 3.10，并创建独立的 `.venv-training`，不覆盖通信探测使用的 `.venv`。以下为联网安装方式。先安装 Python 3.10；已有支持这些依赖的环境也可用，只需把后文的 `$comeshPython` 指向该环境的 `python.exe`。

```powershell
py -3.10-64 -m venv .venv-training
$comeshPython = (Resolve-Path .\.venv-training\Scripts\python.exe).Path
& $comeshPython -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.6.0
& $comeshPython -m pip install -r .\requirements-training.txt
& $comeshPython -m pip check
& $comeshPython -c "import numpy, torch; print(numpy.__version__, torch.__version__)"
```

如果没有 `py` 启动器，可用实际 Python 3.10 的完整路径执行 `-m venv .venv-training`。CPU 安装源来自 [PyTorch 官方版本说明](https://pytorch.org/get-started/previous-versions/#v260)。五台使用相同的 Python 架构、版本和依赖。

离线时使用 [离线安装说明](../README-OFFLINE.md) 中的 `install-offline.cmd`，指定原离线包的 `wheelhouse`。离线安装要求 Python 3.10，不会使用或改写 Python 3.13 的通信环境。Git 仓库不包含 Python 安装程序或 wheel 文件，必须提前在各机准备；安装成功后同样设置 `$comeshPython = (Resolve-Path .\.venv-training\Scripts\python.exe).Path`。原有 `scripts/setup_windows.ps1` 不安装训练依赖。

开跑前核对角色 IP。各 PC 将下例的 D 换成本机角色，检查 `local_address_bind.status` 是否为 `passed`，五台的源码和 LAN 配置指纹应一致。

```powershell
& $comeshPython -B -m main.topology --profile lan --config .\comesh\config\training_profiles.json
& $comeshPython -B -m main.check_environment --profile lan --config .\comesh\config\training_profiles.json --role D
```

## 3. 先跑一轮，再跑正式训练

在 **P、B、C、D** 各自执行相应的一行。启动完四台后，在默认 180 秒建链期限内启动 A。若换了 PowerShell 窗口，先重新设置 `$comeshPython`。

```powershell
# P 机
& $comeshPython -B -m main.train --role P --profile lan --log-file .\logs\trial-P.jsonl
# B 机
& $comeshPython -B -m main.train --role B --profile lan --log-file .\logs\trial-B.jsonl
# C 机
& $comeshPython -B -m main.train --role C --profile lan --log-file .\logs\trial-C.jsonl
# D 机
& $comeshPython -B -m main.train --role D --profile lan --log-file .\logs\trial-D.jsonl
```

```powershell
# A 机
& $comeshPython -B -m main.train --role A --profile lan --epochs 1 --log-file .\logs\trial-A.jsonl
```

试跑成功时，五台各有一条相同 `run_id` 的 `node_pass`，各自的 `$LASTEXITCODE` 为 0，`completed_steps=72`（64 个训练批、8 个测试批）。每个角色运行结束后会退出。正式运行时重启四台服务端，把日志文件名中的 `trial` 换成 `full`，A 省略 `--epochs 1`。默认共 12,808 个批次，末尾包含 8 个测试批。

只有 A 设置 `--epochs`、`--batch-size`、`--width`、`--lr` 或 `--data-dir`，其他角色会从会话配置收到训练参数。五台可各自设置 `--threads`，默认使用 1 个 PyTorch CPU 线程。使用自定义配置时五条命令都加上相同的 `--config 路径`，使用端口偏移时五台的 `--port-offset` 也须一致。

## 4. 验收输出与排查

默认结果目录为各自机器上的 `results/<run_id>/`，也可用 `--output-dir` 指定。A 生成 `A_report.json` 和含真实值、预测值与残差的 `A_predictions.csv`。B/C/D 分别保存 `B_layer_1.pt`、`C_layer_2.pt`、`D_layer_3.pt`。P 的损失协调开销和连接统计保留在其日志里。按共同的 `run_id` 收集这五台的结果。`results/` 和 `logs/` 不进入 Git，确认结果后按需清理；集成测试产生的临时结果会自动清理。

| 情况 | 检查 |
| --- | --- |
| IP 绑定报错，如 Windows 10049 | 检查实验网卡地址和前缀是否与本机角色匹配 |
| 建链超时 | 检查五台是否都已启动、IP/端口是否一致、A 到 P 的双向路由，以及表中对应的入站防火墙规则 |
| 握手后卡住或报 EOF | 从五台日志中找最早的 `node_error`，定位角色后修正原因，再重启五个进程 |
| 正式运行耗时偏长 | 根据现场设置较大的 `--io-timeout`，比较 A 的应用往返时间、P 的阶段链时间与 B/C/D 的本地计算时间 |

### 训练过程与性能记录

1. A 把 `[omega,t,phi,y]` 交给 P。P 留下标签，转发特征。B/C/D 依次计算激活，D 把预测发回 P。
2. P 计算 MSE 和 `2*(y_hat-y)/N`，其中 N 是当前批大小。D/C/B 顺序接收梯度，完成各自的反传和 Adam 更新。B 确认后 P 才让 A 进入下一批。
3. 训练完成后，A 分批发出测试特征并在 A 计算 MSE、RMSE、MAE 和 R²。测试只执行前向调用。
4. `A_report.json` 记录每轮训练误差、吞吐量和批次往返时间 P95。P 的 `train_epoch_timing` 包含阶段链传送和计算，B/C/D 的 `layer_epoch_timing` 记录本地计算。各节点同时在 `node_pass` 给出消息数和应用帧字节数。
5. 做性能对照时，用相同的数据、批大小和轮数，在实验网分别记录空载及指定网络条件下的结果。A 的 RTT 包含模型计算、协议处理、网络传输和调度。需要分析 TCP 重传时，在实验网采集网卡或交换机数据，再与应用日志对照。

本机可以运行 `& $comeshPython -B -m unittest discover -s test -p test_training_integration.py -v`。该测试用五个回环 TCP 进程比较单机 PyTorch 的模型更新和测试预测。现场验收仍按上面的五台 PC 流程执行。

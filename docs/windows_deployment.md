# CoMesh：Windows 四机部署与验证

本文用于单独验证四节点 TCP 探测。A/P/B/C/D 的训练部署见 [五机训练手册](five_pc_training.md)。

## 1. 设备分工和接线

四台 Windows 包含本机。本机 A、另外三台 P/B/C 各运行一个独立角色，不使用虚拟机，暂不加入 D。

| 机器 | 角色 | 实验 IPv4/掩码 | 网关 | 接线 |
|---|---|---|---|---|
| 本机 | A | 192.168.10.10/24 | 192.168.10.1 | AR6140 的 A 侧接口 |
| 新机 1 | P | 192.168.20.10/24 | 192.168.20.1 | S5720 实验 VLAN |
| 新机 2 | B | 192.168.20.11/24 | 192.168.20.1 | S5720 同一 VLAN |
| 新机 3 | C | 192.168.20.12/24 | 192.168.20.1 | S5720 同一 VLAN |

AR6140 两侧分别使用 192.168.10.1/24、192.168.20.1/24，S5720 上联计算子网侧。/24 即 255.255.255.0。实际接口编号、网卡名称和 VLAN 按现场记录配置，程序不会修改这些设置。

原题完整阶段链包括 D，当前先验收两阶段链的通信基础。以后增加 D，A/P/B 职责不变，C 的后继从 P 改为 D。

## 2. 每台新机安装 Python

建议四台统一使用同一个 **Python 3.13 的 64 位补丁版本**；本项目最低 3.10。本机当前实测 3.13.2，其他版本仍需在现场运行检查。

从 [Python 官方 Windows 下载页](https://www.python.org/downloads/windows/) 下载完整的 **Windows installer (64-bit)**，不要选 embeddable package。安装时保留 pip 和启动器等默认组件，完成后重新打开 PowerShell。

也可用 WinGet 安装，再打开新终端验证：

```powershell
winget install --exact --id Python.Python.3.13 --source winget --architecture x64
py -3.13 --version
```

包标识见 [微软官方 WinGet 清单](https://github.com/microsoft/winget-pkgs/tree/master/manifests/p/Python/Python/3/13)。没有 WinGet 时使用官方安装器；已有 Conda 不必卸载，后续显式指定解释器。

实验网不能联网时，在 A 下载同一安装器，用 U 盘连同源码复制过去；当前不需要额外 wheel 包。

## 3. 创建独立环境和检查依赖

把相同源码复制到每台机器，例如 `D:\CoMesh`。必须包含 comesh、main、test、scripts 和 requirements.txt；可排除 .git、.venv、__pycache__、logs、旧 artifacts。

**不要复制 A 的 .venv。** 虚拟环境通常不能直接迁移，每台机器分别创建。[Python venv 文档](https://docs.python.org/3/library/venv.html)

在每台的仓库根目录执行：

```powershell
Set-Location -LiteralPath 'D:\CoMesh'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup_windows.ps1
```

脚本创建本地 .venv、检查依赖并运行预检，不安装全局包、不修改 PATH、网卡、防火墙或系统执行策略。命令中的执行策略参数只作用于此次 PowerShell 进程。已有正确环境会复用。

Python 不在默认位置或要使用 Conda 解释器时：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup_windows.ps1 -BasePython 'C:\实际Python目录\python.exe'
```

等价的手动步骤为：

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --disable-pip-version-check --no-index -r .\requirements.txt
.\.venv\Scripts\python.exe -B -m main.check_environment --require-venv
```

**当前 requirements.txt 无第三方依赖，通信只使用标准库。** 不需要 torch、numpy、pytest、pyzmq、grpcio，不需要 pip install .，也不需要为本阶段升级 pip。--no-index 保证依赖检查不访问包索引。训练依赖另见 `requirements-training.txt` 和 [五机手册](five_pc_training.md)，安装在独立的 `.venv-training` 中；本节的通信环境不代表已经支持训练。

后续直接调用 .venv 的 python.exe，无需运行 Activate.ps1，也避免选错系统/Conda 解释器。[PyPA 环境安装指南](https://packaging.python.org/en/latest/guides/installing-using-pip-and-virtual-environments/)

## 4. T0：每台机器通过本地软件验收

四台分别运行：

```powershell
.\.venv\Scripts\python.exe -B -m main.check_environment --require-venv
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -B -m unittest discover -s test -v
.\.venv\Scripts\python.exe -B -m main.local_demo
```

通过标准：

- 环境 status=passed、is_venv=true，解释器路径属于本仓库 .venv。
- 四台 Python 补丁版本一致，source_sha256 一致；同一 profile 下 config_sha256 一致。
- pip check 无损坏依赖，23 项通信测试通过；未安装训练依赖时，额外的训练集成测试应显示跳过。
- 本地摘要 roles=[A,P,B,C]、connections=4、verified_roundtrips=6，四个退出码均为 0。
- logs_retained=false、logs_dir=null；默认不遗留 artifacts。

这一步仅证明软件能运行，不能代替实体网络验收。

## 5. T1：网卡、设备和角色地址检查

按第 1 节配置实验地址后，每台查看：

```powershell
Get-NetAdapter
Get-NetIPConfiguration
.\.venv\Scripts\python.exe -B -m main.topology --profile lan
```

再运行自己的角色检查，例如 B：

```powershell
.\.venv\Scripts\python.exe -B -m main.check_environment --require-venv --profile lan --role B
```

A/P/C 换成对应角色。检查仅尝试绑定实验 IP 的临时端口，不改网卡、不占用业务端口。WinError 10049 通常需要核对该 IP 是否配置在本机，不能改成 0.0.0.0 掩盖问题。

连通性目标：A 能访问 192.168.10.1，P/B/C 能访问 192.168.20.1，P/B/C 在 VLAN 内互通，A 与 P 双向可达。A 可执行 `tracert -d 192.168.20.10` 核对路由路径。若 ICMP 被策略屏蔽，还应结合设备路由、ARP 和实际 TCP 握手判断。

## 6. 实验 TCP 入站规则

管理员按下表放行，限制到实验地址及项目解释器；软件不会自动改防火墙。

| 接收机 | 监听端口 | 允许源 |
|---|---|---|
| P | 5000 | A：192.168.10.10 |
| P | 5004 | C：192.168.20.12 |
| B | 5001 | P：192.168.20.10 |
| C | 5002 | B：192.168.20.11 |

A 没有业务监听端口，返回数据沿已建立连接传输。

下面命令**分别在对应机器的管理员 PowerShell、仓库根目录中执行**，本次本地测试没有执行这些系统操作：

```powershell
# 每台先取得该机项目解释器路径。
$comeshPython = (Resolve-Path -LiteralPath '.\.venv\Scripts\python.exe').Path

# 仅 P 机执行这两条。
New-NetFirewallRule -DisplayName 'CoMesh-P-5000' -Direction Inbound -Action Allow -Protocol TCP -LocalAddress 192.168.20.10 -LocalPort 5000 -RemoteAddress 192.168.10.10 -Program $comeshPython
New-NetFirewallRule -DisplayName 'CoMesh-P-5004' -Direction Inbound -Action Allow -Protocol TCP -LocalAddress 192.168.20.10 -LocalPort 5004 -RemoteAddress 192.168.20.12 -Program $comeshPython

# 仅 B 机执行。
New-NetFirewallRule -DisplayName 'CoMesh-B-5001' -Direction Inbound -Action Allow -Protocol TCP -LocalAddress 192.168.20.11 -LocalPort 5001 -RemoteAddress 192.168.20.10 -Program $comeshPython

# 仅 C 机执行。
New-NetFirewallRule -DisplayName 'CoMesh-C-5002' -Direction Inbound -Action Allow -Protocol TCP -LocalAddress 192.168.20.12 -LocalPort 5002 -RemoteAddress 192.168.20.11 -Program $comeshPython
```

命令参数见 [微软 New-NetFirewallRule 文档](https://learn.microsoft.com/en-us/powershell/module/netsecurity/new-netfirewallrule)。若改地址或 .venv 位置，同步检查规则，不要关闭整机防火墙。

## 7. T2：四台独立机器完成闭环

分别在对应机器运行。建议先启动 P/B/C，再在 120 秒内运行本机 A；所有节点配置相同，默认只写终端。

```powershell
# P 机
.\.venv\Scripts\python.exe -B -m main.node --role P --profile lan --startup-timeout 120 --io-timeout 60

# B 机
.\.venv\Scripts\python.exe -B -m main.node --role B --profile lan --startup-timeout 120 --io-timeout 60

# C 机
.\.venv\Scripts\python.exe -B -m main.node --role C --profile lan --startup-timeout 120 --io-timeout 60

# 本机 A
.\.venv\Scripts\python.exe -B -m main.node --role A --profile lan --startup-timeout 120 --io-timeout 60 --rounds 10 --payload-bytes 65536
```

通过标准：

- 只有 A→P:5000、P→B:5001、B→C:5002、C→P:5004 四条连接，D 不参与。
- 每条链路两端有 link_up，实际 IP 正确；P 有 3 个对端，A 有 1 个，B/C 各有 2 个。
- 控制环 P→B→C→P 完成后 A 才收到 READY。
- A 完成 20 次 probe_verified，路径分别为 A→P→B→C→P→A 和 A→P→C→B→P→A。
- 四个节点有相同 run_id 的 node_pass，命令结束后 `$LASTEXITCODE` 为 0。

main.local_demo 不会远程启动其他机器，不能代替这一项。

## 8. T3：稳定性、大载荷与故障

每组测试重启四个节点，分开改变一个条件：

| 项目 | 操作 | 通过标准 |
|---|---|---|
| 连接复用 | A 用 --rounds 1000 --payload-bytes 65536 | 2000 次校验；仍只有原四条连接，无中途重连 |
| 大载荷 | A 用 --rounds 3 --payload-bytes 8388608 | 6 次 8 MiB 校验成功，全部正常退出 |
| 缺失节点 | 不启动 C，其余 --startup-timeout 15 | 有限等待后失败退出，不报告整组成功 |
| 运行期断连 | 四机用 --io-timeout 5；A 多轮运行时关闭 C 进程 | 其余因 EOF/超时退出，不自动重连，不伪造成功 |
| 故障恢复 | 完整重启四节点，重做 T2 | 新 run_id，再次成功，无遗留进程阻碍运行 |

这里是建议验收配置，不代表已经在实体网络测过吞吐。A 的 duration_ms 为整个应用路径的往返时间，先记录基线分布，再决定性能阈值。

## 9. 留存、清理与已完成验证

通常查看终端即可。需要课程证据时，四台分别显式加 `--log-file .\logs\lan-run-01\角色.jsonl`，例如 A 使用 A.jsonl；收集同一 run_id 的记录，审查后仅保留必要证据。

本地保留证据使用 `main.local_demo --output-dir .\logs\review-01`，目录必须不存在。默认验收和测试的临时文件会清理，成功和失败均如此。先前生成的四个 artifacts 运行目录已经删除。

已在本机新建 .venv、Python 3.13.2 中实际验证：安装脚本离线依赖检查、23 项测试、四进程闭环、配置恢复 D，以及默认日志清理。尚需另外三台 Windows 逐项执行 T0–T3；实体网卡、防火墙、AR6140 路由和 S5720 VLAN 不属于本地测试的已验证结果。

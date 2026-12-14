# CoMesh 通信层设计

本文描述初期的四节点通信探测。实验一的完整配置和运行流程见 [五机训练手册](five_pc_training.md)。

## 1. 当前部署

当前为 A、P、B、C 四台独立 Windows：A 发起请求，P 协调，B/C 是有序阶段节点。不合并 A/P，不创建虚拟机，暂不部署 D。

本阶段只做通信探测，不产生预测、loss、梯度或权重更新。原题完整拓扑中的 D 留待后续增加。B/C/D/E/F/G 等价的是阶段执行框架，模型片段、参数和链上的位置仍需配置。

## 2. 分层目录与审查顺序

| 目录/文件 | 责任 |
|---|---|
| `comesh/communicate_layer/topology.py` | 地址、端口、阶段顺序与链路校验 |
| `comesh/communicate_layer/protocol.py` | 帧编码、完整读取、长度与类型校验 |
| `comesh/communicate_layer/transport.py` | Channel、TCP 建链、握手、超时与资源释放 |
| `comesh/runtime/session.py` | A/P/通用阶段节点的同步状态机 |
| `comesh/runtime/local_cluster.py` | 按配置启动进程、汇总证据、清理临时日志 |
| `comesh/observability/tracing.py` | 线程安全的逐行 JSON 日志 |
| `comesh/config/profiles.json` | loopback/LAN 地址及启用的阶段 |
| `main/` | node、local_demo、topology、check_environment 四个入口及公共参数 |
| `test/` | 协议、连接、真实进程集成测试和测试辅助代码 |

依赖方向为 `main → runtime → communicate_layer`；传输与运行控制共用 observability。协议层不依赖入口或模型。开工包的地址表和帧格式已迁入本仓库，正式运行不依赖外部目录。

## 3. 地址和四条连接

| 角色 | LAN IPv4 | 监听端口 | 主动连接 |
|---|---|---|---|
| A | 192.168.10.10 | 无 | P:5000 |
| P | 192.168.20.10 | 5000、5004 | B:5001 |
| B | 192.168.20.11 | 5001 | C:5002 |
| C | 192.168.20.12 | 5002 | P:5004 |

统一配置 `comesh/config/profiles.json`，当前 `stages=["B","C"]`。所有节点使用相同配置，`--profile` 选择地址表，`--config` 指定其他配置副本，`--port-offset` 必须全组一致。

```text
控制环：P → B → C → P
正向探测：A → P → B → C → P → A
反向探测：A → P → C → B → P → A
```

每条 TCP 连接双向传输，全部轮次复用，不另开反向连接。LAN 监听及拨号绑定实验 IP，核对源地址和逻辑角色。loopback 共用 127.0.0.1，通过端口区分。

A 经 AR6140 到 S5720，P/B/C 各接交换机同一实验子网。当前总探测时间含 A↔P 的路由器路径；后续测量训练链时应单独观察 P/B/C 的通信。

## 4. 自定义帧与校验

```text
4 字节无符号大端 JSON 头长度
对应长度的 UTF-8 JSON 头
payload_len 指定长度的二进制载荷
```

公共头为 `version/type/src/dst/run_id/step_id/payload_len`。版本 1，头最多 4096 字节，载荷最多 8 MiB。非空载荷为二维 FP32 小端格式：`dtype=f32le`、`shape=[rows,cols]`，且 `rows*cols*4 == payload_len`。探测形状为 `[1,payload_bytes/4]`，不需要 NumPy/PyTorch。

先校验长度再读负载，拒绝非法 UTF-8、重复 JSON 键、错误版本、非法角色/步号和不匹配的张量形状。TCP 没有消息边界，前缀、头和载荷都循环读满，发送用 sendall；整帧接收使用同一个绝对期限，少量字节不会不断延长超时。

Channel 核对对端、目标、消息类型、运行号和步号。会话再核对方向、路径、尺寸及摘要。每一跳验证 SHA-256、路径和步骤后再转发，A 另外逐字节比较原始载荷。数据随方向和轮次改变，避免旧包冒充。

## 5. 会话流程

1. 全部监听口先绑定，再并发处理拨号与接收，避免环形互等。
2. HELLO/HELLO_ACK 核对角色和连接编号；握手用 `run_id=startup, step_id=0`。
3. P 的 NETWORK_READY 走完阶段链后才向 A 发 READY。
4. A 发 START 指定运行号、轮数与大小，P 让配置绕控制环确认后回复 STARTED。
5. 各轮严格先正向、后反向；所有阶段使用同一 worker 状态机。
6. STOP 绕控制环确认后 P 回复 STOPPED，各进程关闭连接并退出。

启动期限内重试未完成握手的连接，包括 Windows 上已放弃但稍后才 accept 的空连接。角色/协议错误直接失败。业务阶段断连、超时、乱序、错误会话和坏摘要均 node_error、非零退出，不自动重连或重放。

## 6. 验收与日志

```powershell
.\.venv\Scripts\python.exe -B -m main.local_demo
.\.venv\Scripts\python.exe -B -m unittest discover -s test -v
```

默认四进程、四连接、3 轮共 6 次双向探测。检查节点运行号、链路和探测证据后才报告成功。默认临时日志在成功/失败后均清理，终端摘要保留节点错误。仅 `--output-dir` 或单节点 `--log-file` 才持久保存日志。

`time_utc` 为 UTC 墙钟，`elapsed_ms/duration_ms` 为本机单调计时。A 的耗时含整条路径的编码、摘要、中继和调度，不能当成单条物理链路的单向时延。

本机新建 .venv、Python 3.13.2 下已通过 23 项测试，包括四进程复用连接、配置恢复 D 和默认日志清理；实体网络按部署手册验证。

## 7. 以后增加 D/E/F/G

增加 D 只需：

1. stages 改成 `["B","C","D"]`。
2. 两份 profile 均加入 D，loopback 用 127.0.0.1，LAN 示例 192.168.20.13。
3. 保留 A→P:5000、P→B:5001、B→C:5002，将 C→P 替换为 C→D:5003、D→P:5004。
4. 全组分发相同配置，新机器执行 `python -m main.node --role D --profile lan`。

E/F/G 同样延长链，末节点回 P:5004。建议 B/C/D/E/F/G 分别监听 5001/5002/5003/5005/5006/5007，5004 留给 P，避免 loopback 端口冲突。配置支持 2–6 个阶段节点；进程数量与探测路径自动推导，不复制节点实现。

自动测试已覆盖只改配置恢复 D；模型片段与张量边界留到计算层验收。四机安装、启动和验证目标见 [Windows 部署手册](windows_deployment.md)。API 参考：[Python Socket 编程说明](https://docs.python.org/3/howto/sockets.html)。

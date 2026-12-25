# Tiny1-B Python SDK 接口说明

包名：`tiny1b-sdk`，导入名：`tiny1b`。核心采集与解码只依赖 `numpy>=1.24`，无需 Qt、厂商 DLL 或 WSL。**导入 `tiny1b` 不会打开摄像头或改动驱动。**

## 安装

```powershell
pip install -e .
python -c "import tiny1b; print(tiny1b.__version__)"
```

## 1. 基础 UVC 采集（`Camera`）

需要系统 `PATH` 中有支持 DirectShow 的 `ffmpeg`，使用 Windows 自带 `usbvideo.sys` 驱动：

```python
from itertools import islice
from tiny1b import Camera, Recorder

with Camera(timeout=15) as camera, Recorder(folder="records") as writer:
    for frame in islice(camera, 350):
        writer.write(frame)
        if not frame.fresh:
            continue
        cold, hot = frame.extrema()
        print(frame.at(128, 96), hot.celsius, hot.x, hot.y)
```

- 每个 `Camera` 实例只用于一次会话，进入 `with` 时按 `0BDA:3901` 与 `MI_00` 唯一定位，退出时自动释放进程与互斥锁。
- 其他线程可调用 `camera.stop()` 请求停止。
- 单次阻塞读超时抛 `TimeoutError`，流意外中断抛 `OSError`。

运行随附示例：

```powershell
python -m examples.measure --raw .\tests\fixtures\tiny1b_256x384_yuyv422_5frames.raw
python -m examples.measure --live --frames 350 --record .\capture
```

## 2. 帧格式与常用 API

每帧固定为 **196608 字节**（`256×384` 小端 `uint16`）：前 192 行为模组图像平面，后 192 行为测温平面。

| 接口 | 说明 |
| --- | --- |
| `decode_frame(data, timestamp_ns, previous=None)` | 解码单帧字节流。传入单调时间戳与上一帧后可识别重复和间断 |
| `frame.data` | 原始 196608 B 双平面 `bytes` |
| `frame.yuy2` | 前半帧，只读视图 `(192, 256, 2)` uint8 |
| `frame.raw` | 后半帧，只读矩阵 `(192, 256)` `<u2` |
| `frame.celsius` | `raw / 16 - 273.15` 计算得到的 float32 数组 |
| `frame.at(x, y)` | 左上角原点，`x ∈ [0, 255]`、`y ∈ [0, 191]` |
| `frame.extrema()` | 返回 `(最低点, 最高点)`，元素为 `Point(x, y, celsius)` |
| `frame.timestamp_ns` / `delta_s` | 主机单调时钟（纳秒）及距上一帧间隔（秒） |
| `frame.status` / `fresh` | `NORMAL`、`GAP` 为更新帧；`FLAT`、`REPEAT`、`TEMP_REPEAT` 时 `fresh=False`（`at()` / `extrema()` 会抛 `ValueError`） |

> 间隔超过 100 ms 且内容更新时标为 `GAP`。注意 `fresh` 只说明数值有变化，快门动作、启流预热和切档后的头几帧可能仍在收敛中。

## 3. 录制与回放（`.t1b` 与 `.raw`）

### 无损压缩格式 `.t1b`（推荐）

`T1B1` 按 25 帧分块做时域差分、字节重排和 zlib 压缩，支持 `temp_only=True`（默认，仅存测温矩阵，体积更小）或双平面保存。即使录制中途异常中断，读取时也能向前扫描恢复所有已完成的分块。

```python
from tiny1b import CompressedRecorder, CompressedSequence

with CompressedRecorder(folder="capture", temp_only=True) as rec:
    rec.write(frame)

seq = CompressedSequence("capture/example.t1b")
print(len(seq), seq.timed)
for frame in seq:
    if frame.fresh:
        print(frame.timestamp_ns, frame.at(128, 96))
```

### 原始格式 `.raw`

`Recorder` / `Sequence` 读写未压缩的 `196608 B/帧` 文件，并附带同名两列 CSV（`frame,arrival_ns`）。缺少 CSV 时回放按名义 25 fps 估算时间，`seq.timed` 为 `False`。

## 4. 控制与双后端会话（`tiny1b.experimental`）

`ControlSession` 在单条 USB 连接上同时交付视频帧和执行 EP0 控制指令：

```python
from tiny1b.experimental import Command, ControlSession, detect_backend

print("detected:", detect_backend())  # 'libusbk' 或 'uvc'

session = ControlSession(backend="libusbk")  # 免 UAC，需先绑定 libusbK 驱动

def on_event(event, payload):
    print(event, payload)

def on_frame(frame):
    if frame.fresh:
        session.stop()

session.run(on_frame, on_event)
```

`backend` 支持：
- `'libusbk'`：首选，免 UAC、不开网络端口、全控制能力。
- `'usbipd'`：备用，需要本机 `usbipd-win`、显式 `temporary_share=True`、管理员弹窗和可信网络。
- `'auto'`：检测到 `libusbK` 自动走原生直连，否则回退 `usbipd`（需传 `temporary_share=True`）。

### 常用控制指令

`ready` 后调用 `session.request(cmd)` 将指令入队（返回 `True` 仅代表已入队，实际执行在帧边界完成）：

| 指令 | 作用 |
| --- | --- |
| `Command.READ` | 重新读取机芯快门与增益参数 |
| `Command.SHUTTER` | 发送一次手动快门校正 |
| `Command.PAUSE_AUTO` | 在已验证高增益配置下暂停自动校正约 60 秒 |
| `Command.RESUME` | 提前恢复自动校正并双读校验 |
| `Command.AUTO_ON` / `AUTO_OFF` | 开启/关闭自动校正 |
| `Intervals(min_s, max_s)` | 修改快门最小/最大间隔（退出时尝试恢复） |
| `VTempThreshold(raw)` | 修改温漂阈值 `vtemp_thd`（1–100，退出时尝试恢复） |
| `Command.INSPECT` | 只读查询机芯温度 `VTemp`、环境参数和过热保护参数 |
| `Command.BACKUP_TABLES` | 只读导出出厂 `KT` / `NUC_T` 表（无写回接口） |
| `Command.HIGH` / `LOW` | 停流切档（仅建议诊断用，见[硬件笔记](HARDWARE_NOTES.md)） |

## 5. 独立命令行工具（`tools/`）

- `python -m tools.capture_cli --seconds 15`：UVC 原始双平面录制
- `python -m tools.inspect_tiny1b --temporary-share`：通过 `usbipd` 只读查询机芯信息并落盘报告
- `python -m tools.gain_settling --fixed-target-gain-and-shutter`：固定视场切档与校正统计实验
- `python -m tools.gain_report <log> <out.png>`：离线绘制切档温度曲线

## 6. 配合 AI Agent 构建自动化工作流（可选）

如果你习惯使用 Coding Agent 编写脚本，可以直接让它阅读本文档和 [LIBUSBK_GUIDE.md](LIBUSBK_GUIDE.md)，基于 `tiny1b` SDK 快速搭出你的自动化测温工作流（本仓库不内置强约束的 Agent 配置文件，如何使用由你自行决定）。

### 常见场景

- 定时采集某个 ROI 区域最高温/平均温并写入 CSV 或数据库
- 监控 PCB 上电瞬间的温升曲线，超温时自动保存 `.t1b` 原始片段与报警通知
- 批量离线遍历 `.t1b` / `.raw` 录像，统计温升速率或热点漂移
- 在 `libusbK` 模式下结合 `Command.SHUTTER` / `Command.PAUSE_AUTO` 完成短时无中断测温记录

### 给 Agent 的安全约束

1. **不在 import 时打开相机**：设备句柄只能在显式的 `with Camera()` 或 `ControlSession.run()` 内获取；同一时刻只允许一个进程独占 USB。
2. **永久禁止发送 `wIndex = 0x0682`**（`tpd_nuc_t_param_get`）：在 `0409` 固件上会触发 USB STALL (`-32`) 并锁死桥片，只能物理拔插恢复。
3. **禁止发送任何不可逆标定/复位指令**（`tpd_cal_*`、`tpd_new_recal`、`tpd_single_point_*`、`rmvc_*`、`dpc_*`、`tpd_temp_param_reset`、`reset_all`），出厂表没有安全的写回恢复路径。
4. **始终从原始矩阵测温**：取 `frame.raw` / `frame.celsius`（`raw / 16 - 273.15 °C`，不要照搬 Tiny1-C / P2 Pro 的 `raw / 64`），并跳过 `not frame.fresh` 的预热平坦帧与快门重复帧。
5. **遵守 `libusbK` 唤醒顺序**：冷启动未开流前部分寄存器返回 `0`，必须先启流并等待非平坦帧后再读取参数或备份出厂表。

### 明确未测试范围（请勿假定可用）

- **平台与型号**：仅在 **Windows 10/11 x64** + 单颗 **Tiny1-B（`0BDA:3901`，`bcdDevice 0409`）** 上实测；**未**在 Linux/macOS、其他固件版本，以及 Tiny1-C / Tiny2-C / P2 Pro 等型号上验证。
- **测温精度与量程**：未经标准黑体标定，绝对测温精度未经可溯源热源核验；低增益档（`gain=0`）在室温下存在非恒定偏移（约 +7.25 °C），且**未实测**高温段（>150 °C）精度与量程边界。
- **写回与复位命令**：出厂 `KT`/`NUC_T` 表写回、坏点校正、参数复位等指令均**未实测**，SDK 刻意不提供写入接口。
- **长期与多机场景**：多台相机并行连接、数小时以上的无人值守连续运行以及热插拔自动恢复均**未系统测试**。

### 可直接复用的提示词模板

> 请先阅读 `docs/SDK.md`（尤其是第 6 节的安全约束与未测试范围）和 `docs/LIBUSBK_GUIDE.md`。请基于 `tiny1b` SDK 帮我写一个脚本：读取每一帧并过滤 `not frame.fresh`，计算 `(80, 60)–(160, 140)` 矩形区域的最高温与平均温，每秒写入一次 CSV，退出时确保释放相机句柄。请先用 `tests/fixtures/tiny1b_256x384_yuyv422_5frames.raw` 做离线验证，不要默认打开实体相机，也不要假定未测试项可用。


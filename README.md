# Tiny1-B Easy Use — 艾睿 Tiny1-B 简易热成像上位机与轻量 SDK

简体中文 | [English](README_EN.md)

面向 InfiRay Tiny1-B 红外测温模组（USB `0BDA:3901`，`bcdDevice 0409`）的**开箱即用 Windows 上位机**与**轻量 Python SDK**。无需厂商 DLL、无需 WSL，默认启动离线运行，不会擅自接管摄像头。

![Tiny1-B 实时测量界面](docs/assets/measurement.png)

## 特点

- **双后端自动识别**：安装开源 `libusbK` 驱动后，一条 USB 连接即可免 UAC 同时完成 `256×384` 无损拉流与机芯参数读写；未装专用驱动时自动回退系统 `usbvideo.sys`（DirectShow）与可选 `usbipd-win`。
- **纯 NumPy 多帧亚像素融合**：利用轻微手持抖动做四相位亚像素配准融合与时域降噪，并接 Keys 双三次 4× 显示放大；无神经网络、无额外权重依赖。**所有测温读数始终取自原始 `256×192` 矩阵**，不受显示增强影响。
- **无损 `.t1b` 压缩录制**：按 25 帧分块做时域差分 + 字节重排 + zlib，支持异常断电后向前扫描恢复已完成分块，也可同步录制 MP4 与温度曲线 CSV。
- **实用的板级分析工具**：最多 5 个测点（`P1–P5`）、5 个可拖动缩放的矩形选区（`A1–A5`）、3 条温度剖面线（`L1–L3`）、实时温度直方图交互色标、`ΔT` 参考帧差分、8–14 μm 普朗克发射率修正、等温线、超温/低温报警、旋转/镜像及 `°C / °F / K` 切换。
- **安全克制的设备控制**：严格区分「确认读回」与「待提交修改」；自动恢复修改过的快门工作参数；永久拉黑会导致 `0409` 桥片锁死的 `0x0682` 指令，锁定所有不可逆出厂标定写入命令。

| 趋势与线剖面 | 设备控制 |
| --- | --- |
| ![温度趋势与剖面](docs/assets/trend.png) | ![设备控制界面](docs/assets/device.png) |

## 环境准备与安装

### 1. 获取并运行工作台（二选一）

#### 方式 A（推荐普通用户）：免安装 Windows 绿色版 `.exe`

无需安装 Python 或 Qt：

1. 前往 [GitHub Releases](https://github.com/expecer/tiny1b-easy-use/releases) 下载最新的 **`Tiny1B-EasyUse-v*-win64.zip`**（已内置 Python 与 PyQt6 运行库）。
2. 解压到任意可写目录（不要放在 `C:\Program Files` 等只读目录，以便保存 `logs/` 与 `capture/`）。
3. 双击 **`Tiny1B-EasyUse.exe`** 启动（默认离线加载示例帧，不会擅自打开摄像头）。

#### 方式 B（开发者 / SDK 用户）：Python 安装

需要 **Windows 10/11** 与 **[Python 3.10+](https://www.python.org/downloads/)**。**不需要去 Qt 官网手动安装 Qt**——安装 `[gui]` 组时 `pip` 会自动装好 `PyQt6`（自带完整 Qt6 运行库）。

```powershell
# 从源码克隆并安装桌面工作台（含 SDK 与 PyQt6 GUI 依赖）
git clone https://github.com/expecer/tiny1b-easy-use.git
cd tiny1b-easy-use
pip install -e ".[gui]"

# 启动工作台（默认离线加载示例帧，不会打开摄像头）
python -m workbench
```

也可以直接双击根目录的 `Tiny1B.cmd` 启动（优先使用 `.venv-qt`，其次 `.venv`）。

若从 Release 下载了 `.whl` 安装包：

```powershell
# 安装完整桌面工作台（自动拉取 PyQt6）
pip install "tiny1b_sdk-0.1.1-py3-none-any.whl[gui]"
tiny1b-workbench

# 仅需纯 Python SDK（无 GUI，仅依赖 NumPy）
pip install tiny1b_sdk-0.1.1-py3-none-any.whl
```

在源码目录仅安装 SDK：`pip install -e .`。

### 2. 安装开源 USB 驱动：`libusbK`（强烈推荐）

Tiny1-B 的厂商 EP0 控制指令使用 Interface 级请求并在 `wIndex` 中传递命令字节，Windows 自带的 WinUSB 会改写 `wIndex` 低字节，因此请安装开源的 **[libusbK](https://github.com/mcuee/libusbk)**（用开源工具 **[Zadig](https://zadig.akeo.ie/)** / [pbatard/libwdi](https://github.com/pbatard/libwdi) 一键替换）：

1. 插入 Tiny1-B，打开 Zadig → `Options` → 勾选 `List All Devices`。
2. 选中 **`USB Camera (Composite Parent)`**，确认 USB ID 为 **`0BDA 3901`**。
3. 目标驱动选择 **`libusbK`**（不要选 WinUSB），点击 **Replace Driver**。
4. 重新插拔一次相机，打开工作台即可免 UAC 直连拉流 + 控制全部参数。

> 不想换驱动？保留微软自带 `usbvideo.sys` 也能直接预览、测温与录制；仅在临时读取快门/增益参数时需安装可选工具 [usbipd-win](https://github.com/dorssel/usbipd-win)。随时卸载恢复方法见 [docs/LIBUSBK_GUIDE.md](docs/LIBUSBK_GUIDE.md)。

### 3. 安装 FFmpeg（MP4 录制/导出及 UVC 模式必需）

安装 `libusbK` 后，实时预览与 `.t1b` 无损录制不依赖 FFmpeg；如需录制/导出 **MP4 视频**，或使用 **Windows UVC（DirectShow）回退模式**，请安装开源的 **[FFmpeg](https://ffmpeg.org/download.html)**（Windows 构建参考 [Gyan.dev FFmpeg Builds](https://www.gyan.dev/ffmpeg/builds/)）并确保 `ffmpeg` 位于系统 `PATH`：

```powershell
# Windows 推荐一行安装
winget install Gyan.FFmpeg
```

## SDK 最小示例

```python
from itertools import islice
from tiny1b import Camera, CompressedRecorder, CompressedSequence

# 1. 使用 Windows UVC 采集并无损压缩录制为 .t1b
with Camera(timeout=15) as cam, CompressedRecorder(folder="capture") as rec:
    for frame in islice(cam, 250):
        rec.write(frame)
        if not frame.fresh:
            continue
        cold, hot = frame.extrema()
        print(f"center={frame.at(128, 96):.2f}°C  hot={hot.celsius:.2f}°C @ ({hot.x},{hot.y})")

# 2. 离线回放 .t1b 或原始 .raw 文件
seq = CompressedSequence("capture/example.t1b")
for frame in seq:
    if frame.fresh:
        print(frame.timestamp_ns, frame.at(128, 96))
```

如需单连接同时拉流与控制机芯（快门、间隔、温漂阈值、机芯温度、出厂表只读备份），请见 [docs/SDK.md](docs/SDK.md) 与 `examples/measure.py`。

## 配合 AI Agent 自动化二次开发（可选）

本仓库已经将 Tiny1-B 的帧结构解析、双后端拉流与已验证的 USB 控制命令封装成干净的本地 SDK，并在 **[docs/SDK.md](docs/SDK.md)** 第 6 节整理了即用提示词模板、硬件安全约束以及明确标注的未测试范围。你可以自行决定是否配合 AI Agent 基于 `tiny1b` 快速搭建自动化测温工作流（例如：ROI 超温报警、PCB 上电温升记录、批量离线分析 `.t1b` 录像等）。

## 目录结构

```text
tiny1b/          核心 Python SDK（仅依赖 NumPy；含 UVC / libusbK / usbipd 与 .t1b 格式）
workbench/       银灰桌面热分析工作台（PyQt6 / PySide6 + pyqtgraph）
tools/           独立的采集、只读检查与增益诊断 CLI
examples/        SDK 离线回放与实机采集示例
packaging/       PyInstaller Windows 便携包打包配置
tests/           离线单元测试（含 5 帧脱敏测试样本，无需连接相机）
docs/            SDK 手册、工作台说明、libusbK 驱动指南与硬件实测笔记
```

## 运行测试

全部测试均在离线环境运行，不需要连接实体相机或管理员权限：

```powershell
python -m unittest discover -s tests -p "test_*.py" -v
```

## 文档

- [SDK 接口、控制命令与 Agent 使用指南](docs/SDK.md)
- [工作台使用说明](docs/WORKBENCH.md)
- [libusbK 驱动安装与寄存器清单](docs/LIBUSBK_GUIDE.md)
- [Tiny1-B 硬件实测笔记](docs/HARDWARE_NOTES.md)
- [更新日志](CHANGELOG.md)

## 参考与致谢

本项目在协议调研与架构设计过程中参考了以下公开社区资料与开源项目（本仓库代码为独立实现，按 MIT 协议开源）：

- [losehu/Tiny1B-PAGE](https://github.com/losehu/Tiny1B-PAGE) — Tiny1-B UVC 控制命令与出厂表读取线索
- [Collabora 公开技术分享](https://embedded-recipes.org/2023/wp-content/uploads/2023/10/Running-FOSS-on-a-Thermal-Camera-Sebastian-Reichel-compressed.pdf) — Tiny1-B / P2 Pro USB 协议差异分析
- [LeoDJ/P2Pro-Viewer](https://github.com/LeoDJ/P2Pro-Viewer) — 热成像采集与控制分层架构思路
- 核心工具与依赖：[libusbK](https://github.com/mcuee/libusbk)、[Zadig / libwdi](https://github.com/pbatard/libwdi)、[FFmpeg](https://ffmpeg.org/)、[usbipd-win](https://github.com/dorssel/usbipd-win)、[NumPy](https://numpy.org/)、[PyQt6](https://www.riverbankcomputing.com/software/pyqt/)、[PyQtGraph](https://www.pyqtgraph.org/)

问题反馈与交流欢迎提交 [GitHub Issues](https://github.com/expecer/tiny1b-easy-use/issues)。

## 声明

本项目基于机芯原生输出温度（`raw / 16 − 273.15 °C`）与出厂校准表，未经过计量机构黑体标定，**仅供学习、研发调试与一般性参考**，不得用于医疗诊断、安全预警、消防检测或其他关乎人身与财产安全的场景。

## 许可证

采用 [MIT License](LICENSE) 开源。

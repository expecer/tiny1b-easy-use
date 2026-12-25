# Changelog

## v0.1.0 (2026-12-25)

首个开源发布版本，包含独立的 `tiny1b` Python SDK 与银灰桌面热分析工作台（`workbench`）。

### SDK (`tiny1b`)
- Windows `libusbK` 原生单连接后端（免 UAC 同时拉流与 EP0 控制）。
- Windows UVC（FFmpeg DirectShow）无驱动采集回退与 `usbipd-win` 临时共享备用后端。
- 无损分块压缩格式 `.t1b`（`CompressedRecorder` / `CompressedSequence`，支持异常断流恢复）与未压缩 `.raw` 回放。
- 已验证快门自动开关、间隔、隐藏温漂阈值 `vtemp_thd`（可逆写入 + 退出恢复）、实时 `VTemp`、环境参数、过热保护及出厂 `KT`/`NUC_T` 表只读备份。
- 永久屏蔽会锁死 `0409` 桥片的 `0x0682` 指令，锁定高危不可逆标定写入。

### 工作台 (`workbench`)
- 银灰仪器风格界面，支持 PyQt6 / PySide6 与 Windows 自定义无边框窗口。
- 纯 NumPy 多帧亚像素融合与 Keys 双三次 4× 显示增强（完全移除 AI/ONNX 依赖）。
- 5 测点、5 可调整选区、3 温度剖面线、实时直方图交互色标、`ΔT` 差分、8–14 μm 普朗克发射率修正、等温线、阈值报警、旋转/镜像、单位切换。
- 支持 `.t1b` / `.mp4` / 双路 / `.raw` 录制与温度曲线、帧矩阵 CSV、带标记 MP4 导出。

### 开源基建
- 采用 MIT 协议，提供中英双语 README、精简后的技术文档与 GitHub Actions 离线测试/发布工作流。

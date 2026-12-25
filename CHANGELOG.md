# Changelog

## v0.1.2 (2026-12-25)

### 修复
- 修复 `pyproject.toml` 中 `classifiers` 误落入 `[project.urls]` 分节导致的安装包构建失败问题。
- 强化 GitHub Actions `ci.yml` 与 `release.yml` 的 PowerShell 错误传递（`$PSNativeCommandUseErrorActionPreference = $true`），合并安装命令避免失败被后续命令掩盖，并使用隔离构建 `python -m build`。

## v0.1.1 (2026-12-25)

### 新增与改进
- 新增 PyInstaller 打包配置（`packaging/launcher.py`、`packaging/tiny1b.spec`），每次推送 `v*` 标签自动在 GitHub Release 发布免安装 Windows 64 位绿色便携包（`Tiny1B-EasyUse-v*-win64.zip`，内置 Python 与 PyQt6，解压双击即用）。
- 适配冻结态（`.exe`）运行路径：可写 `logs/`、`capture/`、`captures/` 落在可执行文件同级目录，内置 5 帧示例数据自动加载，MP4 导出改为通过自身 `--export-report` 子进程调用。
- 新增 `--smoke-test` 离线自检参数并在 Release 工作流中自动验证打包产物。
- 更新中英双语 README，补充免安装 `.exe` 与 Python 安装两种使用方式说明。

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

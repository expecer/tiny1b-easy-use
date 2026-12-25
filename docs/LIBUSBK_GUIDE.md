# libusbK 驱动安装与寄存器清单

适用设备：InfiRay Tiny1-B，`VID:PID = 0BDA:3901`（实测 `bcdDevice 0409`，Windows 10/11 x64）。

## 为什么选 `libusbK` 而不是 `WinUSB`

Tiny1-B 的厂商 EP0 控制请求使用 `bmRequestType = 0xC1 / 0x41`（Interface recipient），并把命令高/低字节塞进 `wIndex`。Windows 自带的 `WinUSB` 会把接口请求的 `wIndex` 低字节强制改写为接口号，导致控制指令失效；而 **`libusbK`** 会原样透传 `wIndex`，因此可以同时跑 Bulk 拉流和全部 EP0 控制请求。

## 安装步骤

1. 下载官方开源工具 [Zadig](https://zadig.akeo.ie/)（源码见 [pbatard/libwdi](https://github.com/pbatard/libwdi)）。
2. 插入 Tiny1-B，打开 Zadig → 菜单 `Options` → 勾选 `List All Devices`。
3. 在下拉列表中选中 **`USB Camera (Composite Parent)`**，务必确认 USB ID 为 **`0BDA 3901`**（不要误选笔记本内置摄像头）。
4. 右侧目标驱动选择开源的 **`libusbK`**（实测 `v3.1.0.0`，项目主页 [mcuee/libusbk](https://github.com/mcuee/libusbk)），点击 **Replace Driver**。
5. 重新插拔一次相机，打开工作台即可看到默认按钮变为免 UAC 原生直连。

> 替换只影响 `0BDA:3901` 这一颗设备，其他摄像头和 USB 外设不受影响。

## 还原为系统默认 UVC 驱动

1. 打开 Windows「设备管理器」，展开 `libusbK USB Devices`。
2. 右键 `USB Camera (Composite Parent)` →「卸载设备」。
3. 勾选「尝试删除此设备的驱动程序」并确认。
4. 重新插拔相机，系统会自动恢复为微软自带 `usbvideo.sys`。工作台支持双后端自动识别，无需修改代码。

## 两个容易踩坑的固件特性

1. **DSP 先启流唤醒**：冷启动未开视频流时，读取 `shutter`、`vtemp`、`env`、`overheat` 都会返回 `0`（仅 `gain_flag` 为 `1`）。先启动 `256×384 YUY2` Bulk `0x81` 流并等到非平坦帧后，所有寄存器与出厂表才会返回真实值。`live_frames_libusbk` 已严格按「启流唤醒 → 读参 → 退出前恢复参数 → 停流」执行。
2. **永久拉黑 `0x0682`**：`tpd_nuc_t_param_get`（`wIndex = 0x0682`）在 `0409` 固件上会返回 USB STALL (`-32`)，并把 USB 桥片锁死掉线（只能物理拔插恢复）。SDK 代码已永久禁用该指令。

## 已验证的 EP0 寄存器清单

| 分类 | 命令（`wIndex` / `wValue`） | 长度 | 流唤醒后典型默认值 | 支持情况 |
| --- | --- | ---: | --- | --- |
| 拉流 | UVC `VS_PROBE/COMMIT` + Bulk `0x81` | 196608 B/帧 | `256×384 YUY2`，~23 fps | 默认启用 |
| 快门自动开关读 | `0x038A / 0x0100` | 1 B | `1`（开启） | 已验证 |
| 温漂阈值读（隐藏位） | `0x038A / 0x0101` | 1 B | `2` | 已验证 |
| 最短间隔读 | `0x038A / 0x0102` | 1 B | `4` | 已验证 |
| 最长间隔读 | `0x038A / 0x0103` | 1 B | `90` | 已验证 |
| 手动快门校正 | `0x0345 / 0x0000` | 0 B | — | 已验证 |
| 快门参数写 | `0x03C4 / 0x0100–0x0103` | 1 B | — | 双读校验 + 退出恢复 |
| 增益读 / 切高 / 切低 | `0x018A/0x0100`、`0x0142`、`0x0143` | 1 B | `1`（高增益） | 仅诊断工具开放切档 |
| 实时机芯温度 `VTemp` | `0x0181 / 0x0200` | 2 B | ~`8439–8475` (raw) | 只读监测 |
| 环境参数 `EMS/TAU/Ta/Tu` | `0x068F`: `0x0100/0x0101/0x0202/0x0203` | 1/1/2/2 B | `128, 128, 300K, 300K` | 只读展示 |
| 过热保护参数 | `0x0A8C`: `0x0103/0x0200/0x0401/0x0202` | 1/2/4/2 B | `1 / 15500 / 500 / 10` | 只读展示 |
| 出厂 `KT` 表 | `0xC220`（≤32 B/次） | 2400 B | 非零 1200 个 `u16` | 只读一键备份 |
| 出厂 `NUC_T` 表 | `0xC320`（≤32 B/次） | 16384 B | 非零 8192 个 `u16` | 只读一键备份 |
| 黑名单 | `0x0682` | — | STALL 锁死桥片 | **永久禁用** |
| 不可逆标定命令 | `tpd_cal_*`、`rmvc_*`、`dpc_*`、`reset_all` 等 | — | 无写回恢复接口 | **界面锁定** |

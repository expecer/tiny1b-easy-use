# Tiny1-B Easy Use — Easy-to-Use Thermal Viewer & Lightweight Python SDK

[简体中文](README.md) | English

An easy-to-use Windows thermal viewer and lightweight Python SDK for the InfiRay Tiny1-B LWIR module (USB `0BDA:3901`, `bcdDevice 0409`). No vendor DLLs, no WSL required, and offline by default — importing or launching never claims the camera automatically.

![Tiny1-B live measurement workspace](docs/assets/measurement.png)

## Highlights

- **Automatic dual backend**: With the open-source `libusbK` driver installed, a single zero-UAC USB connection handles both lossless `256×384` streaming and sensor parameter read/write. Without it, the app falls back to Windows `usbvideo.sys` (DirectShow) plus optional `usbipd-win` control.
- **Pure-NumPy multi-frame subpixel fusion**: Aligns subtle hand jitter across four subpixel phase bins with temporal denoising, followed by Keys bicubic 4× display scaling — no neural networks or model weights required. **All measurements always read directly from the raw `256×192` matrix**, never from upsampled display pixels.
- **Lossless `.t1b` compressed recording**: Stores 25-frame chunks using temporal delta encoding, byte shuffling, and zlib. Truncated recordings remain recoverable up to the last completed chunk. Also supports MP4 video and temperature curve CSV recording.
- **Practical PCB & bench analysis**: Up to 5 spots (`P1–P5`), 5 draggable/resizable ROIs (`A1–A5`), 3 line profiles (`L1–L3`), live histogram colorbar, `ΔT` reference subtraction, 8–14 μm Planck emissivity correction, isotherms, threshold alarms, rotation/mirroring, and `°C / °F / K` switching.
- **Conservative hardware control**: Separates confirmed device readbacks from pending UI edits, restores working shutter settings on clean disconnect, permanently blocks `wIndex=0x0682` (which locks up the `0409` bridge), and keeps irreversible factory calibration writes locked out.

| Trend & Line Profile | Device Control |
| --- | --- |
| ![Temperature trend and line profile](docs/assets/trend.png) | ![Device control view](docs/assets/device.png) |

## Setup & Installation

### 1. Get & Run the App (Choose Either)

#### Option A (Recommended for Most Users): Portable Windows `.exe`

No Python or Qt installation required:

1. Download the latest **`Tiny1B-EasyUse-v*-win64.zip`** from [GitHub Releases](https://github.com/expecer/tiny1b-easy-use/releases) (bundles Python and PyQt6).
2. Extract it to any writable folder (avoid read-only locations like `C:\Program Files` so `logs/` and `capture/` can be saved beside the executable).
3. Double-click **`Tiny1B-EasyUse.exe`** to launch offline with sample frames.

#### Option B (Developers / SDK Users): Python Install

Requires **Windows 10/11** and **[Python 3.10+](https://www.python.org/downloads/)**. **No separate Qt installation is needed** — installing the `[gui]` extra pulls in `PyQt6` with bundled Qt6 runtime libraries automatically.

```powershell
git clone https://github.com/expecer/tiny1b-easy-use.git
cd tiny1b-easy-use

# Install SDK + desktop workbench (automatically installs PyQt6)
pip install -e ".[gui]"

# Launch offline (loads sample frames without opening the camera)
python -m workbench
```

You can also double-click `Tiny1B.cmd` (uses `.venv-qt` first, then `.venv`).

Or install directly from the Release `.whl`:

```powershell
# Full desktop workbench (auto-installs PyQt6)
pip install "tiny1b_sdk-0.1.1-py3-none-any.whl[gui]"
tiny1b-workbench

# SDK only (no GUI, NumPy only)
pip install tiny1b_sdk-0.1.1-py3-none-any.whl
```

From source for the SDK alone: `pip install -e .`.

### 2. Open-Source USB Driver: `libusbK` (Recommended)

Tiny1-B vendor EP0 requests use interface-recipient commands with command bytes encoded in `wIndex`. Windows `WinUSB` overwrites the low byte of `wIndex`, so install the open-source **[libusbK](https://github.com/mcuee/libusbk)** driver using **[Zadig](https://zadig.akeo.ie/)** ([pbatard/libwdi](https://github.com/pbatard/libwdi)):

1. Plug in the Tiny1-B, launch Zadig → `Options` → enable `List All Devices`.
2. Select **`USB Camera (Composite Parent)`** and verify USB ID **`0BDA 3901`**.
3. Pick **`libusbK`** as the target driver (not WinUSB) and click **Replace Driver**.
4. Replug the camera. Clicking **Connect** now gives you zero-UAC streaming and full control on a single handle.

> Prefer keeping stock Windows `usbvideo.sys`? Live preview, thermometry, and recording work without replacing drivers; only shutter/gain inspection needs the optional [usbipd-win](https://github.com/dorssel/usbipd-win) helper. See [docs/LIBUSBK_GUIDE.md](docs/LIBUSBK_GUIDE.md) for revert instructions.

### 3. FFmpeg (For MP4 Recording/Export & UVC Fallback)

With `libusbK`, live viewing and lossless `.t1b` recording do not need FFmpeg. To record/export **MP4 videos** or use the **Windows UVC (DirectShow) fallback**, install **[FFmpeg](https://ffmpeg.org/download.html)** (Windows builds at [Gyan.dev](https://www.gyan.dev/ffmpeg/builds/)) and make sure `ffmpeg` is on `PATH`:

```powershell
winget install Gyan.FFmpeg
```

## Minimal SDK Example

```python
from itertools import islice
from tiny1b import Camera, CompressedRecorder, CompressedSequence

# 1. Capture via Windows UVC and record losslessly to .t1b
with Camera(timeout=15) as cam, CompressedRecorder(folder="capture") as rec:
    for frame in islice(cam, 250):
        rec.write(frame)
        if not frame.fresh:
            continue
        cold, hot = frame.extrema()
        print(f"center={frame.at(128, 96):.2f}°C  hot={hot.celsius:.2f}°C @ ({hot.x},{hot.y})")

# 2. Replay .t1b or raw .raw offline
seq = CompressedSequence("capture/example.t1b")
for frame in seq:
    if frame.fresh:
        print(frame.timestamp_ns, frame.at(128, 96))
```

For single-connection streaming with live shutter control, temperature drift threshold, internal `VTemp` readout, and read-only factory table backup, see [docs/SDK.md](docs/SDK.md) and `examples/measure.py`.

## Built for AI Agent Workflows (Optional)

Because Tiny1-B's USB commands and frame decoding are encapsulated in the local `tiny1b` SDK, Section 6 of **[docs/SDK.md](docs/SDK.md)** provides an optional prompt template, hardware safety constraints, and an explicit list of untested areas so you can safely build custom automation workflows (ROI alerts, PCB power-up logging, batch `.t1b` analysis, and more) with whichever agent or tooling you prefer.

## Project Layout

```text
tiny1b/          Core Python SDK (NumPy only; UVC, libusbK, usbipd, and .t1b codec)
workbench/       Silver desktop thermal viewer (PyQt6 / PySide6 + pyqtgraph)
tools/           Standalone CLI utilities for capture, inspection, and gain checks
examples/        Offline replay and live capture examples
packaging/       PyInstaller Windows portable build config
tests/           Offline unit tests with a 5-frame sample fixture (no camera needed)
docs/            SDK reference, workbench guide, libusbK guide, and hardware notes
```

## Running Tests

All unit tests run completely offline without a physical camera or elevation:

```powershell
python -m unittest discover -s tests -p "test_*.py" -v
```

## Documentation

- [SDK Reference, Controls & Agent Guide](docs/SDK.md)
- [Workbench User Guide](docs/WORKBENCH.md)
- [libusbK Driver Guide & Register Map](docs/LIBUSBK_GUIDE.md)
- [Tiny1-B Hardware Notes](docs/HARDWARE_NOTES.md)
- [Changelog](CHANGELOG.md)

## References & Acknowledgments

Protocol research and software architecture drew inspiration from the following public resources and open-source projects (all code in this repository is independently written under the MIT License):

- [losehu/Tiny1B-PAGE](https://github.com/losehu/Tiny1B-PAGE) — Tiny1-B UVC command and factory table read clues
- [Collabora Thermal Camera Talk](https://embedded-recipes.org/2023/wp-content/uploads/2023/10/Running-FOSS-on-a-Thermal-Camera-Sebastian-Reichel-compressed.pdf) — Tiny1-B / P2 Pro USB protocol differences
- [LeoDJ/P2Pro-Viewer](https://github.com/LeoDJ/P2Pro-Viewer) — Capture/control layering ideas
- Open-source tools & libraries: [libusbK](https://github.com/mcuee/libusbk), [Zadig / libwdi](https://github.com/pbatard/libwdi), [FFmpeg](https://ffmpeg.org/), [usbipd-win](https://github.com/dorssel/usbipd-win), [NumPy](https://numpy.org/), [PyQt6](https://www.riverbankcomputing.com/software/pyqt/), [PyQtGraph](https://www.pyqtgraph.org/)

Feedback and bug reports are welcome via [GitHub Issues](https://github.com/expecer/tiny1b-easy-use/issues).

## Disclaimer

Temperature values are decoded directly from the module's native output (`raw / 16 − 273.15 °C`) using factory calibration tables. This software is **not** a calibrated metrology instrument and is provided for hobby, research, and engineering debug use only. Do not use it for medical, safety, or fire-detection decisions.

## License

Released under the [MIT License](LICENSE).

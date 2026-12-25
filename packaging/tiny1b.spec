# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Tiny1-B Easy Use (Windows x64 portable onedir build)."""
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent

datas = [
    (str(ROOT / 'tiny1b' / 'windows_readback.ps1'), 'tiny1b'),
    (str(ROOT / 'tests' / 'fixtures' / 'tiny1b_256x384_yuyv422_5frames.raw'), 'tests/fixtures'),
]

hiddenimports = [
    'PyQt6.QtSvg',
    'PyQt6.sip',
    'pyqtgraph',
    'numpy',
    'colorama',
    'workbench.report',
    'tiny1b.libusbk_stream',
    'tiny1b.native_stream',
    'tiny1b.windows_readback',
    'tiny1b.windows_xu',
]

excludes = [
    'PySide6',
    'shiboken6',
    'tkinter',
    'matplotlib',
    'scipy',
    'PIL',
    'onnxruntime',
    'PyQt6.QtWebEngineCore',
    'PyQt6.QtWebEngineWidgets',
    'PyQt6.QtQml',
    'PyQt6.QtQuick',
    'PyQt6.Qt3DCore',
    'PyQt6.QtMultimedia',
]

a = Analysis(
    [str(ROOT / 'packaging' / 'launcher.py')],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Tiny1B-EasyUse',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='Tiny1B-EasyUse',
)

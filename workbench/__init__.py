"""Tiny1-B silver desktop workbench package.

Importing this package never opens the USB camera. Launch via::

    python -m workbench
"""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent


def app_dir() -> Path:
    """Return executable directory when frozen (PyInstaller/Nuitka), else project root."""
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return ROOT


def default_capture_dir(root: Path | None = None) -> Path:
    """Default recording directory next to the executable or project root."""
    base = Path(root) if root is not None else app_dir()
    return base / 'capture'


def __getattr__(name: str):
    # Lazy re-exports avoid importing Qt when only pure-NumPy submodules are used.
    if name in ('Window', 'main'):
        from . import app
        return getattr(app, name)
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


__all__ = ['ROOT', 'app_dir', 'default_capture_dir', 'Window', 'main']

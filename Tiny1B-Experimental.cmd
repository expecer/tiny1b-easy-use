@echo off
cd /d "%~dp0"
set "QT_PY=.venv-qt\Scripts\pythonw.exe"
if not exist "%QT_PY%" set "QT_PY=.venv\Scripts\pythonw.exe"
start "" "%QT_PY%" -m workbench --experimental-usb

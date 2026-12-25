"""Passive device diagnostics. No camera access or driver installation."""
import os
import subprocess
from datetime import datetime
import xml.etree.ElementTree as ET
from pathlib import Path
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parent
PNP = 'Microsoft-Windows-Kernel-PnP/'
TARGET = r'USB\VID_0BDA&PID_3901'


@contextmanager
def exclusive():
    """Share a process-lifetime lock between this project's UVC and SDK clients."""
    if os.name != 'nt':
        yield
        return
    import ctypes as c
    from ctypes import wintypes as wt
    lib = c.WinDLL('kernel32', use_last_error=True)
    create = lib.CreateMutexW
    create.restype = wt.HANDLE
    create.argtypes = (wt.LPVOID,wt.BOOL,wt.LPCWSTR)
    lib.CloseHandle.argtypes = (wt.HANDLE,)
    handle = create(None,False,r'Local\Tiny1B_0BDA_3901_stream_or_control')
    error = c.get_last_error()
    if not handle:
        raise c.WinError(error)
    try:
        if error == 183:
            raise RuntimeError('本项目已有采集或 SDK 任务，请先断开另一窗口。')
        yield
    finally:
        lib.CloseHandle(handle)


def events(seconds=3600):
    found=[]
    for channel,ids in [('Device Management',[1010]),('Driver Watchdog',[902,903])]:
        condition=' or '.join(f'EventID={i}' for i in ids)
        q=f'*[System[({condition}) and TimeCreated[timediff(@SystemTime) <= {int(1000*seconds)}]]]'
        try:
            proc=subprocess.run(['wevtutil.exe','qe',PNP+channel,'/rd:true','/f:xml',
                                '/c:80','/q:'+q],capture_output=True,timeout=2,
                                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if proc.returncode:
                continue
            xml=ET.fromstring(b'<events>'+proc.stdout+b'</events>')
            for ev in xml:
                fields={node.get('Name'):node.text for node in ev.findall('.//{*}Data')}
                if not any((v or '').upper().startswith(TARGET) for v in fields.values()):
                    continue
                stamp=ev.find('.//{*}TimeCreated').get('SystemTime')
                when=datetime.fromisoformat(stamp.replace('Z','+00:00')).astimezone()
                found.append((when,int(ev.findtext('.//{*}EventID')),fields))
        except (OSError,ValueError,ET.ParseError,subprocess.TimeoutExpired):
            continue
    return sorted(found,key=lambda row:row[0])


def error_reason(stderr, count, detached=False):
    if detached:
        return 'Windows 记录到 Tiny1-B 从 USB 总线掉线。请检查接头、线材和供电，等待系统重新识别后再连接。'
    message=stderr.lower()
    if '0x80070020' in message or 'device or resource busy' in message:
        return '系统报告设备忙或共享冲突。请关闭其他采集窗口。'
    if '0x80070005' in message or 'access is denied' in message:
        return '系统拒绝访问。请检查 Windows 摄像头权限。'
    if 'could not find video device' in message:
        return 'DirectShow 未找到目标接口，请等待 Windows 重新识别设备。'
    if not count and 'could not renderstream to connect pins' in message:
        return ('Windows 能枚举相机，但 DirectShow 无法建立视频流。'
                '请退出其他采集程序，如仍无首帧，重新插紧 Tiny1-B 的 USB 后再连接。')
    if not count:
        return '未收到首帧。请检查设备状态、视频格式和其他采集程序。'
    return '采集过程中视频流意外结束。尚无证据确认设备被占用。'

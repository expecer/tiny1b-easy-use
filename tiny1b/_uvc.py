"""DirectShow transport, Tiny1-B only."""
import re
import subprocess as sp
import time
from .frames import FRAME
FLAGS = getattr(sp, 'CREATE_NO_WINDOW', 0)


def device():
    result = sp.run(['ffmpeg', '-hide_banner', '-list_devices', 'true', '-f', 'dshow',
                     '-i', 'dummy'], capture_output=True, timeout=10, creationflags=FLAGS)
    names = re.findall(r'Alternative name "([^"]+)"', result.stderr.decode(errors='replace'))
    names = [s for s in names if 'vid_0bda&pid_3901&mi_00#' in s.lower()]
    if not names:
        raise RuntimeError('DirectShow 暂未识别 Tiny1-B。刚插入时请等待设备初始化完成后再连接。')
    if len(names) != 1:
        raise RuntimeError(f'检测到 {len(names)} 台 Tiny1-B，请只连接一台。')
    return names[0]


def open_stream(stderr=None):
    return sp.Popen(['ffmpeg', '-nostdin', '-loglevel', 'error', '-f', 'dshow',
                     '-rtbufsize', '8M',
                     '-video_size', '256x384', '-framerate', '25', '-pixel_format', 'yuyv422',
                     '-i', 'video=' + device(), '-map', '0:v:0', '-c:v', 'copy',
                     '-f', 'rawvideo', 'pipe:1'], stdout=sp.PIPE, stderr=stderr, creationflags=FLAGS)


def frames(proc):
    try:
        while len(data := proc.stdout.read(FRAME)) == FRAME:
            yield time.perf_counter_ns(), data
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=5)
        proc.stdout.close()



"""Project CLI for the SDK capture layer."""
from pathlib import Path
import sys
from threading import Timer
from tiny1b.diagnostics import exclusive
from tiny1b._uvc import device, open_stream, frames, FLAGS
from tiny1b.frames import FRAME, Recorder

ROOT = Path(__file__).resolve().parent.parent


def app_dir() -> Path:
    """Return executable directory when frozen (PyInstaller/Nuitka), else project root."""
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return ROOT


def default_capture_dir() -> Path:
    """Default user recording folder next to the executable/project."""
    return app_dir() / 'capture'


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--seconds', type=float, default=15)
    args = parser.parse_args()
    proc = open_stream()
    timer = Timer(args.seconds + 10, proc.kill)
    timer.start()
    rec = Recorder('laptop',folder=ROOT/'captures')
    print(rec.path.name, flush=True)
    try:
        for t, data in frames(proc):
            if not rec.count:
                start = t
            rec.add(t, data)
            if t - start >= args.seconds * 1e9:
                break
    finally:
        timer.cancel()
        rec.close()
    if not rec.count:
        raise SystemExit('No frames')
    print(rec.count, (t - start) / 1e9)


if __name__ == '__main__':
    with exclusive():
        main()


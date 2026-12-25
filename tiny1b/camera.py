"""DirectShow UVC capture via FFmpeg stdout pipe.

Only entering the ``Camera`` context opens the device. A watchdog thread
enforces per-frame blocking-read timeouts without counting device enumeration
or user callback processing time.
"""
from contextlib import ExitStack
import tempfile
import threading
import time

from . import _uvc
from .diagnostics import exclusive, error_reason
from .frames import decode_frame


class Camera:
    """Single consumer. The capturing thread owns the context. stop() is thread-safe."""
    def __init__(self, *, stderr=None, timeout=15.0):
        if not 0 < timeout < 86400:
            raise ValueError('Expected a positive timeout in seconds')
        self._timeout=timeout
        self._log=stderr
        self._stop=threading.Event()
        self._reading=threading.Condition()
        self._deadline=None
        self._expired=False
        self._proc=None
        self._previous=None
        self._stack=None
        self._used=False

    def __enter__(self):
        if self._used:
            raise RuntimeError('Create a new Camera for each session')
        self._used=True
        with ExitStack() as stack:
            stack.enter_context(exclusive())
            if self._log is None:
                self._log=stack.enter_context(tempfile.TemporaryFile())
            self._proc=_uvc.open_stream(stderr=self._log)
            stack.callback(self._shutdown)
            self._watch=threading.Thread(target=self._watchdog,daemon=True)
            self._watch.start()
            self._stack=stack.pop_all()
        return self

    def _watchdog(self):
        with self._reading:
            while not self._stop.is_set():
                if self._deadline is None:
                    self._reading.wait()
                else:
                    left=self._deadline-time.monotonic()
                    if left<=0:
                        self._expired=True
                        self._terminate()
                        return
                    self._reading.wait(left)

    def _terminate(self):
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()

    def stop(self):
        self._stop.set()
        with self._reading:
            self._reading.notify_all()
        self._terminate()

    def _shutdown(self):
        self.stop()
        if getattr(self,'_watch',None) and self._watch.is_alive():
            self._watch.join()
        try:
            self._proc.wait(timeout=5)
        finally:
            self._proc.stdout.close()

    def __exit__(self,*exc):
        stack,self._stack=self._stack,None
        stack.close()

    @property
    def returncode(self):
        return None if self._proc is None else self._proc.poll()

    def __iter__(self):
        return self

    def __next__(self):
        if self._stack is None:
            raise RuntimeError('Open Camera with a with statement')
        if self._stop.is_set():
            raise StopIteration
        with self._reading:
            self._deadline=time.monotonic()+self._timeout
            self._reading.notify_all()
        try:
            data=self._proc.stdout.read(_uvc.FRAME)
            now=time.perf_counter_ns()
        finally:
            with self._reading:
                self._deadline=None
                self._reading.notify_all()
        if self._expired:
            raise TimeoutError('Tiny1-B video read timed out')
        if self._stop.is_set():
            raise StopIteration
        if len(data)!=_uvc.FRAME:
            try:
                self._log.seek(0)
                msg=self._log.read().decode(errors='replace')
            except (OSError,AttributeError):
                msg=''
            raise OSError(error_reason(msg,int(self._previous is not None)))
        self._previous=decode_frame(data,now,self._previous)
        return self._previous

"""Opt-in dual-backend streaming + control session for Tiny1-B.

Supports:
- ``backend='libusbk'``: zero-UAC native direct connection (preferred).
- ``backend='usbipd'``: temporary local USB/IP sharing (requires explicit
  ``temporary_share=True``, administrator UAC prompt, and a trusted network).
- ``backend='auto'``: selects libusbK when bound, otherwise falls back to usbipd.

Never open two concurrent sessions against the same physical camera.
"""
from contextlib import closing
from enum import Enum
from queue import Queue, Empty, Full
from threading import Event

from . import native_stream as transport
from .frames import decode_frame
from .settings import Intervals, VTempThreshold


class Command(str,Enum):
    READ='read'
    SHUTTER='shutter'
    PAUSE_AUTO='pause_auto'
    RESUME='resume'
    AUTO_ON='auto_on'
    AUTO_OFF='auto_off'
    HIGH='high'
    LOW='low'
    INSPECT='inspect'
    BACKUP_TABLES='backup_tables'


def detect_backend():
    """Return 'libusbk' if Tiny1-B is attached to libusbK, else 'uvc'."""
    from .libusbk_stream import is_libusbk_available
    return 'libusbk' if is_libusbk_available() else 'uvc'


def _consent(temporary_share):
    if temporary_share is not True:
        raise PermissionError('Explicit temporary_share=True required for USB/IP sharing')


def read_profile(*, temporary_share=False):
    """Exclusive short session. Requires usbipd, UAC and a trusted network."""
    _consent(temporary_share)
    with transport.temporary_binding() as bus:
        with transport.open_native(bus) as device:
            return device.checked_profile()


class ControlSession:
    """Single-use blocking loop. Callbacks run on the capture thread and must return quickly."""
    def __init__(self, *, temporary_share=False, backend='usbipd'):
        if backend not in ('usbipd', 'libusbk', 'auto'):
            raise ValueError(f'Unknown backend: {backend}')
        if backend == 'usbipd':
            _consent(temporary_share)
            resolved = 'usbipd'
        elif backend == 'libusbk':
            resolved = 'libusbk'
        else:
            resolved = 'libusbk' if detect_backend() == 'libusbk' else 'usbipd'
            if resolved == 'usbipd':
                _consent(temporary_share)
        self.backend=resolved
        self._stop=Event()
        self._commands=Queue(maxsize=1)
        self._used=False
        self._state='idle'
        self._profile={}

    def request(self,command):
        """Queue one command between frames. Return False if busy or not ready."""
        if not isinstance(command,(Intervals,VTempThreshold)):
            command=Command(command)
        required='paused' if command==Command.RESUME else 'ready'
        if self._stop.is_set() or self._state!=required:
            return False
        if command==Command.PAUSE_AUTO and self._profile!=transport.TESTED_PROFILE:
            return False
        if ((command in (Command.HIGH,Command.LOW) or isinstance(command,(Intervals,VTempThreshold)))
                and not self._profile.get('auto_raw')):
            return False
        try:
            self._commands.put_nowait(command if isinstance(command,(Intervals,VTempThreshold)) else command.value)
            return True
        except Full:
            return False

    def _next(self):
        try:
            result=self._commands.get_nowait()
            self._state='pending'
            return result
        except Empty:
            return None

    def stop(self):
        self._stop.set()

    def run(self,on_frame,on_event=None):
        if self._used:
            raise RuntimeError('Create a new ControlSession for each run')
        self._used=True
        if self._stop.is_set():
            return
        def notify(event,values):
            if event in ('ready','opening','restored','paused','switching','restarting') and 'gain_raw' in values:
                self._profile={k:values[k] for k in ('gain_raw','auto_raw','minimum_raw','maximum_raw')}
            if event not in ('telemetry','samples','tables'):
                self._state=event
            if on_event is not None:
                on_event(event,dict(values))
        previous=None
        try:
            if self.backend=='libusbk':
                from .libusbk_stream import live_frames_libusbk
                with closing(live_frames_libusbk(self._next,notify,self._stop.is_set)) as stream:
                    for stamp,data in stream:
                        previous=decode_frame(data,stamp,previous)
                        on_frame(previous)
                        if self._stop.is_set():
                            break
                notify('closed',{})
            else:
                with transport.temporary_binding() as bus:
                    with closing(transport.live_frames(bus,self._next,notify,self._stop.is_set)) as stream:
                        for stamp,data in stream:
                            previous=decode_frame(data,stamp,previous)
                            on_frame(previous)
                            if self._stop.is_set():
                                break
                    notify('cleanup',{})
                notify('unshared',{})
        finally:
            self._stop.set()
            self._state='closed'


def run_gain_check(*, temporary_share=False, allow_gain_cycle=False):
    """Fixed-view high/low/high diagnostic only. Blocks for about three minutes."""
    from ._gain import run
    import time
    _consent(temporary_share)
    if allow_gain_cycle is not True:
        raise PermissionError('Explicit allow_gain_cycle=True required')
    start=time.monotonic()
    events=[]
    def record(event,**fields):
        events.append(dict(t=round(time.monotonic()-start,3),event=event,**fields))
    with transport.temporary_binding() as bus:
        with transport.open_native(bus,actions=True) as dev:
            run(dev,record)
    record('unshared')
    return events

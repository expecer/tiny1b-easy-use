"""Tiny1-B Python SDK (0BDA:3901).

Importing this package never opens the camera or touches USB drivers.
Use ``Camera`` for Windows UVC capture, ``ControlSession`` (in
``tiny1b.experimental``) for native libusbK / USB/IP streaming + control,
and ``CompressedRecorder`` / ``CompressedSequence`` for lossless ``.t1b`` files.
"""
from .camera import Camera
from .compressed import CompressedRecorder, CompressedSequence
from .frames import (Frame, FrameState, Point, Recorder, Sequence, decode_frame,
                     FRAME as FRAME_BYTES, H as HEIGHT, W as WIDTH)

__version__ = '0.1.0'
__all__ = ['Camera','CompressedRecorder','CompressedSequence','Frame','FrameState','Point',
           'Recorder','Sequence','decode_frame','FRAME_BYTES','HEIGHT','WIDTH']

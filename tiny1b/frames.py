"""Raw Tiny1-B measurement planes and timestamped capture files."""
from datetime import datetime
from dataclasses import dataclass, field
from enum import Enum
from operator import index
from pathlib import Path
import numpy as np

H, W = 192, 256
FRAME = H*W*4


def matrix(data):
    if len(data) != FRAME:
        raise ValueError('Expected a complete 196608-byte Tiny1-B frame')
    return np.frombuffer(data, '<u2', H*W, H*W*2).reshape(H,W)


def deg(raw):
    return raw.astype(np.float32) * (1/16) - 273.15


class Sequence:
    def __new__(cls, path):
        if Path(path).suffix.lower() == '.t1b':
            from .compressed import CompressedSequence
            return CompressedSequence(path)
        return super().__new__(cls)

    def __init__(self, path):
        self.path = Path(path)
        size = self.path.stat().st_size
        if not size or size % FRAME:
            raise ValueError('需要完整的 256×384 双平面 RAW 文件。')
        self.n = size // FRAME
        self.frames = np.memmap(self.path, mode='r', dtype='<u2', shape=(self.n,2,H,W))
        side = self.path.with_suffix('.csv')
        self.timed = side.exists()
        if self.timed:
            times = np.loadtxt(side, delimiter=',', skiprows=1, dtype=np.int64, ndmin=2)
            if (times.shape != (self.n,2) or np.any(times[:,1]<0)
                    or not np.array_equal(times[:,0],np.arange(self.n))
                    or np.any(np.diff(times[:,1])<0)):
                raise ValueError('时间戳和原始帧不匹配，检查同名 CSV 文件。')
            self.timestamps_ns = times[:,1]
        else:
            self.timestamps_ns = np.arange(self.n,dtype=np.int64)*40_000_000
        self.ts = (self.timestamps_ns-self.timestamps_ns[0])*1e-9

    def read(self, i):
        return self.frames[i].tobytes()

    def __len__(self):
        return self.n

    def __iter__(self):
        previous = None
        for i,t in enumerate(self.timestamps_ns):
            previous = decode_frame(self.read(i),int(t),previous)
            yield previous


class FrameState(str,Enum):
    NORMAL = '正常'
    GAP = '间断后'
    FLAT = '平坦帧'
    REPEAT = '重复帧'
    TEMP_REPEAT = '测温重复'


@dataclass(frozen=True,slots=True)
class Point:
    x: int
    y: int
    celsius: float


@dataclass(frozen=True,slots=True)
class Frame:
    """Host receive time and unmodified, immutable YUY2 + radiometric bytes."""
    timestamp_ns: int
    data: bytes = field(repr=False)
    status: FrameState
    delta_s: float

    @property
    def fresh(self):
        """New spatial measurements. This does not certify thermal stability."""
        return self.status in (FrameState.NORMAL,FrameState.GAP)

    @property
    def raw(self):
        return matrix(self.data)

    @property
    def yuy2(self):
        return np.frombuffer(self.data,np.uint8,H*W*2).reshape(H,W,2)

    @property
    def celsius(self):
        return deg(self.raw)

    def at(self,x,y):
        if not self.fresh:
            raise ValueError('No new measurement in this frame')
        x,y=index(x),index(y)
        if not (0<=x<W and 0<=y<H):
            raise IndexError('Point outside 256 x 192 sensor')
        return float(self.raw[y,x])/16-273.15

    def extrema(self):
        """Return (minimum, maximum), using first pixel in row order for ties."""
        raw=self.raw
        def point(i):
            y,x=divmod(int(i),W)
            return Point(x,y,self.at(x,y))
        return point(raw.argmin()),point(raw.argmax())


def decode_frame(data, timestamp_ns, previous=None):
    if not isinstance(data,(bytes,bytearray,memoryview)):
        raise TypeError('Expected a bytes-like frame')
    data=bytes(data)
    t=index(timestamp_ns)
    if t<0 or (previous is not None and t<previous.timestamp_ns):
        raise ValueError('Frame timestamps must be nonnegative and monotonic')
    dt=(t-previous.timestamp_ns)*1e-9 if previous is not None else 0.
    return Frame(t,data,FrameState(state(data,previous.data if previous else None,dt)),dt)


def state(data, prev, delta):
    a = matrix(data)
    if a.max() == a.min():
        return '平坦帧'
    if prev is not None and memoryview(data)[FRAME//2:] == memoryview(prev)[FRAME//2:]:
        return '重复帧' if data == prev else '测温重复'
    if delta > .10:
        return '间断后'
    return '正常'


class Recorder:
    def __init__(self, label='tiny1b', *, folder=None, stem=None):
        folder = Path(folder) if folder is not None else Path.cwd()/'captures'
        if not label or any(c in label for c in '/\\:'):
            raise ValueError('Expected a filename label')
        folder.mkdir(parents=True,exist_ok=True)
        name = stem if stem else (datetime.now().strftime('%Y%m%d_%H%M%S_%f_') + label)
        self.path = folder / f'{name}.raw'
        self.raw = self.path.open('xb')
        try:
            self.times = self.path.with_suffix('.csv').open('x', encoding='ascii')
            self.times.write('frame,arrival_ns\n')
        except BaseException:
            self.raw.close()
            if hasattr(self,'times'):
                self.times.close()
            raise
        self.count = 0
        self._last = -1

    @property
    def bytes_written(self):
        return self.count * FRAME

    def __enter__(self):
        return self

    def __exit__(self,*exc):
        self.close()

    def write(self,frame):
        self.add(frame.timestamp_ns,frame.data)

    def add(self, t, data):
        t=index(t)
        if t<0 or t<self._last:
            raise ValueError('Out-of-order recording')
        if len(data) != FRAME:
            raise ValueError('帧长度错误')
        self.raw.write(data)
        self.times.write(f'{self.count},{t}\n')
        self.count += 1
        self._last = t

    def close(self):
        try:
            self.raw.close()
        finally:
            self.times.close()



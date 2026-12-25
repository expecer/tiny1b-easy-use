"""Lossless chunk-compressed Tiny1-B thermal recording format (.t1b).

Binary layout (T1B1):
  Header (16B): magic b'T1B1', version u16(1), flags u16(1=temp_only, 0=dual_plane),
                width u16(256), height u16(192), chunk_frames u16(25), reserved u16(0)
  Chunks:       magic b'CHK1', count u16, reserved u16, payload_len u32,
                timestamps_ns (count * int64 LE), zlib(byte_shuffled(temporal_delta))
  Index table:  num_chunks * (offset u64, start_frame u32, count u16, pad u16)
  Trailer(16B): index_offset u64, total_frames u32, magic b'T1BF'

If a recording ends abruptly without the trailer, CompressedSequence recovers
every completed chunk by scanning forward from byte 16.
"""
from __future__ import annotations

from collections import OrderedDict
from datetime import datetime
from operator import index as op_index
from pathlib import Path
import struct
import zlib
import numpy as np

MAGIC = b'T1B1'
CHUNK_MAGIC = b'CHK1'
FOOTER_MAGIC = b'T1BF'
VERSION = 1
FLAG_TEMP_ONLY = 1
DEFAULT_CHUNK_FRAMES = 25

HEADER_FMT = '<4sHHHHHH'
HEADER_SIZE = struct.calcsize(HEADER_FMT)
CHUNK_FMT = '<4sHHI'
CHUNK_SIZE = struct.calcsize(CHUNK_FMT)
INDEX_FMT = '<QIHh'
INDEX_SIZE = struct.calcsize(INDEX_FMT)
TRAILER_FMT = '<QI4s'
TRAILER_SIZE = struct.calcsize(TRAILER_FMT)

H, W = 192, 256
FRAME = H * W * 4
TEMP_BYTES = H * W * 2


def _encode_chunk(frames_list: list[bytes], temp_only: bool) -> bytes:
    k = len(frames_list)
    if temp_only:
        blk = np.empty((k, H, W), dtype='<u2')
        for i, data in enumerate(frames_list):
            blk[i] = np.frombuffer(data, dtype='<u2', count=H * W, offset=TEMP_BYTES).reshape(H, W)
        diff = np.empty_like(blk)
        diff[0] = blk[0]
        if k > 1:
            diff[1:] = blk[1:] - blk[:-1]
        b8 = diff.view(np.uint8).reshape(k, TEMP_BYTES)
    else:
        b8_src = np.frombuffer(b''.join(frames_list), dtype=np.uint8).reshape(k, FRAME)
        b8 = np.empty_like(b8_src)
        b8[0] = b8_src[0]
        if k > 1:
            b8[1:] = b8_src[1:] - b8_src[:-1]
    shuffled = np.concatenate([b8[:, 0::2], b8[:, 1::2]], axis=1)
    return zlib.compress(shuffled.tobytes(), 1)


def _decode_chunk(payload: bytes, count: int, temp_only: bool) -> np.ndarray:
    raw = zlib.decompress(payload)
    row_bytes = TEMP_BYTES if temp_only else FRAME
    half = row_bytes // 2
    shuf = np.frombuffer(raw, dtype=np.uint8).reshape(count, row_bytes)
    diff_b8 = np.empty((count, row_bytes), dtype=np.uint8)
    diff_b8[:, 0::2] = shuf[:, :half]
    diff_b8[:, 1::2] = shuf[:, half:]
    if temp_only:
        diff = diff_b8.view('<u2').reshape(count, H, W)
        out = np.cumsum(diff, axis=0, dtype=np.uint64).astype('<u2') if count > 1 else diff.copy()
        return out
    out = np.cumsum(diff_b8, axis=0, dtype=np.uint64).astype(np.uint8) if count > 1 else diff_b8.copy()
    return out


class CompressedRecorder:
    """Lossless chunk-compressed recorder compatible with Recorder."""

    def __init__(
        self,
        label: str = 'tiny1b',
        *,
        folder=None,
        temp_only: bool = True,
        chunk_frames: int = DEFAULT_CHUNK_FRAMES,
        stem: str | None = None,
    ):
        folder = Path(folder) if folder is not None else Path.cwd() / 'capture'
        if not label or any(c in label for c in '/\\:'):
            raise ValueError('Expected a filename label')
        folder.mkdir(parents=True, exist_ok=True)
        name = stem if stem else (datetime.now().strftime('%Y%m%d_%H%M%S_%f_') + label)
        self.path = folder / f'{name}.t1b'
        self.temp_only = bool(temp_only)
        self.chunk_frames = max(1, int(chunk_frames))
        self.flags = FLAG_TEMP_ONLY if self.temp_only else 0
        self._fp = self.path.open('xb')
        header = struct.pack(HEADER_FMT, MAGIC, VERSION, self.flags, W, H, self.chunk_frames, 0)
        self._fp.write(header)
        self._offset = len(header)
        self._buf_frames: list[bytes] = []
        self._buf_ts: list[int] = []
        self._index: list[tuple[int, int, int]] = []
        self.count = 0
        self._last = -1
        self._closed = False

    @property
    def bytes_written(self) -> int:
        return self._offset

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def write(self, frame):
        self.add(frame.timestamp_ns, frame.data)

    def add(self, t, data):
        if self._closed:
            raise ValueError('Recorder already closed')
        t = op_index(t)
        if t < 0 or t < self._last:
            raise ValueError('Out-of-order recording')
        if len(data) != FRAME:
            raise ValueError('帧长度错误')
        self._buf_frames.append(bytes(data))
        self._buf_ts.append(t)
        self.count += 1
        self._last = t
        if len(self._buf_frames) >= self.chunk_frames:
            self._flush_chunk()

    def _flush_chunk(self):
        if not self._buf_frames:
            return
        k = len(self._buf_frames)
        start_frame = self.count - k
        payload = _encode_chunk(self._buf_frames, self.temp_only)
        ts_bytes = struct.pack(f'<{k}q', *self._buf_ts)
        chk_hdr = struct.pack(CHUNK_FMT, CHUNK_MAGIC, k, 0, len(payload))
        chk_off = self._offset
        self._fp.write(chk_hdr)
        self._fp.write(ts_bytes)
        self._fp.write(payload)
        self._fp.flush()
        self._offset += len(chk_hdr) + len(ts_bytes) + len(payload)
        self._index.append((chk_off, start_frame, k))
        self._buf_frames.clear()
        self._buf_ts.clear()

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self._flush_chunk()
            idx_off = self._offset
            for chk_off, start_frame, k in self._index:
                self._fp.write(struct.pack(INDEX_FMT, chk_off, start_frame, k, 0))
            self._fp.write(struct.pack(TRAILER_FMT, idx_off, self.count, FOOTER_MAGIC))
            self._offset = idx_off + len(self._index) * INDEX_SIZE + TRAILER_SIZE
        finally:
            self._fp.close()


class CompressedSequence:
    """Reader for lossless .t1b files with O(1) random seek and crash recovery."""

    def __init__(self, path):
        from .frames import decode_frame

        self._decode_frame = decode_frame
        self.path = Path(path)
        self._fp = self.path.open('rb')
        self.timed = True
        self._cache: OrderedDict[int, tuple[int, np.ndarray]] = OrderedDict()
        self._zeros_top = bytes(TEMP_BYTES)
        try:
            size = self.path.stat().st_size
            if size < HEADER_SIZE:
                raise ValueError('无效的 .t1b 文件：文件头不完整。')
            magic, version, flags, width, height, chunk_frames, _ = struct.unpack(
                HEADER_FMT, self._fp.read(HEADER_SIZE)
            )
            if magic != MAGIC or version != VERSION or (width, height) != (W, H):
                raise ValueError('不支持的 .t1b 格式或分辨率。')
            self.temp_only = bool(flags & FLAG_TEMP_ONLY)
            self.chunk_frames = chunk_frames
            self._chunks: list[tuple[int, int, int, int]] = []  # (offset, start, count, payload_len)
            ts_list: list[int] = []

            loaded_index = False
            if size >= HEADER_SIZE + TRAILER_SIZE:
                self._fp.seek(size - TRAILER_SIZE)
                idx_off, total_frames, fmagic = struct.unpack(TRAILER_FMT, self._fp.read(TRAILER_SIZE))
                if fmagic == FOOTER_MAGIC and HEADER_SIZE <= idx_off <= size - TRAILER_SIZE:
                    idx_bytes = (size - TRAILER_SIZE) - idx_off
                    if idx_bytes % INDEX_SIZE == 0:
                        self._fp.seek(idx_off)
                        n_chunks = idx_bytes // INDEX_SIZE
                        raw_idx = [struct.unpack(INDEX_FMT, self._fp.read(INDEX_SIZE)) for _ in range(n_chunks)]
                        for chk_off, start_frame, count, _ in raw_idx:
                            self._fp.seek(chk_off)
                            hdr_raw = self._fp.read(CHUNK_SIZE)
                            cmagic, ccount, _, plen = struct.unpack(CHUNK_FMT, hdr_raw)
                            if cmagic != CHUNK_MAGIC or ccount != count:
                                raise ValueError('索引与数据块不一致')
                            ts_raw = self._fp.read(count * 8)
                            ts_list.extend(struct.unpack(f'<{count}q', ts_raw))
                            self._chunks.append((chk_off + CHUNK_SIZE + count * 8, start_frame, count, plen))
                        loaded_index = (len(ts_list) == total_frames)

            if not loaded_index:
                # Crash recovery: scan chunks sequentially from header end.
                self._chunks.clear()
                ts_list.clear()
                pos = HEADER_SIZE
                frame_cur = 0
                while pos + CHUNK_SIZE <= size:
                    self._fp.seek(pos)
                    hdr_raw = self._fp.read(CHUNK_SIZE)
                    if len(hdr_raw) < CHUNK_SIZE:
                        break
                    cmagic, count, _, plen = struct.unpack(CHUNK_FMT, hdr_raw)
                    if cmagic != CHUNK_MAGIC or count <= 0:
                        break
                    data_end = pos + CHUNK_SIZE + count * 8 + plen
                    if data_end > size:
                        break
                    ts_raw = self._fp.read(count * 8)
                    ts_list.extend(struct.unpack(f'<{count}q', ts_raw))
                    self._chunks.append((pos + CHUNK_SIZE + count * 8, frame_cur, count, plen))
                    frame_cur += count
                    pos = data_end

            if not ts_list:
                raise ValueError('.t1b 文件中没有可读取的帧。')

            self.n = len(ts_list)
            self._starts = np.array([c[1] for c in self._chunks], dtype=np.int64)
            self.timestamps_ns = np.array(ts_list, dtype=np.int64)
            self.ts = (self.timestamps_ns - self.timestamps_ns[0]) * 1e-9
        except BaseException:
            self.close()
            raise

    def _load_chunk(self, ci: int) -> tuple[int, np.ndarray]:
        cached = self._cache.get(ci)
        if cached is not None:
            self._cache.move_to_end(ci)
            return cached
        payload_off, start, count, plen = self._chunks[ci]
        self._fp.seek(payload_off)
        payload = self._fp.read(plen)
        arr = _decode_chunk(payload, count, self.temp_only)
        entry = (start, arr)
        self._cache[ci] = entry
        if len(self._cache) > 2:
            self._cache.popitem(last=False)
        return entry

    def read(self, i: int) -> bytes:
        if i < 0 or i >= self.n:
            raise IndexError(i)
        ci = int(np.searchsorted(self._starts, i, side='right')) - 1
        start, arr = self._load_chunk(ci)
        local = i - start
        if self.temp_only:
            return self._zeros_top + arr[local].tobytes()
        return arr[local].tobytes()

    def __len__(self):
        return self.n

    def __iter__(self):
        previous = None
        for i in range(self.n):
            previous = self._decode_frame(self.read(i), int(self.timestamps_ns[i]), previous)
            yield previous

    def close(self):
        if self._fp is not None:
            try:
                self._fp.close()
            finally:
                self._fp = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

"""Direct MP4 streaming recorder (FFmpeg async queue) and live temperature curve CSV recorder."""
from __future__ import annotations

import csv
from pathlib import Path
import queue
import subprocess
import sys
import threading

import numpy as np
from .analysis import display_dims, fmt_temp, sensor_rect_to_view, sensor_to_view_pt, to_unit
from .qt_binding import C, QColor, QFont, QImage, QLinearGradient, QPainter, QPen, QRect, Qt

FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0


class Mp4Recorder:
    """Async FFmpeg H.264 writer accepting RGB24 frames paced by real timestamps."""

    def __init__(self, path: str | Path, size: tuple[int, int] = (1024, 768), fps: int = 25):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.size = (int(size[0]), int(size[1]))
        self.fps = max(1, int(fps))
        self.error: str | None = None
        self.frame_bytes = self.size[0] * self.size[1] * 3
        self.dropped = 0
        self.written = 0
        self._start_t: float | None = None
        self._q: queue.Queue = queue.Queue(maxsize=32)
        self._stop_token = object()
        try:
            self._proc = subprocess.Popen(
                [
                    'ffmpeg', '-v', 'error', '-y',
                    '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                    '-s', f'{self.size[0]}x{self.size[1]}',
                    '-r', str(self.fps),
                    '-i', 'pipe:0',
                    '-an', '-c:v', 'libx264', '-threads', '2',
                    '-preset', 'veryfast', '-crf', '18',
                    '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
                    str(self.path),
                ],
                stdin=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=FLAGS,
            )
        except OSError as exc:
            self._proc = None
            self.error = f'无法启动 FFmpeg：{exc}'
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    @property
    def bytes_written(self) -> int:
        try:
            return self.path.stat().st_size if self.path.exists() else 0
        except OSError:
            return 0

    def push(self, t_s: float, rgb_bytes: bytes):
        if self._proc is None or self.error is not None:
            return
        if len(rgb_bytes) != self.frame_bytes:
            return
        if self._start_t is None:
            self._start_t = float(t_s)
        rel = max(0.0, float(t_s) - self._start_t)
        try:
            self._q.put_nowait((rel, rgb_bytes))
        except queue.Full:
            self.dropped += 1

    def _run(self):
        latest: bytes | None = None
        stdin = self._proc.stdin
        try:
            while True:
                item = self._q.get()
                if item is self._stop_token:
                    break
                rel, data = item
                latest = data
                target_frames = max(self.written + 1, int(round(rel * self.fps)) + 1)
                # Guard against huge timestamp jumps causing excessive frame repeats.
                repeats = min(self.fps * 2, target_frames - self.written)
                for _ in range(max(1, repeats)):
                    stdin.write(latest)
                    self.written += 1
        except (BrokenPipeError, OSError, ValueError) as exc:
            self.error = str(exc)
        finally:
            try:
                if stdin:
                    stdin.close()
            except OSError:
                pass
            if self._proc is not None:
                rc = self._proc.wait()
                if rc and not self.error:
                    try:
                        err_txt = self._proc.stderr.read().decode(errors='replace').strip()
                    except Exception:
                        err_txt = ''
                    self.error = err_txt or f'FFmpeg 退出码 {rc}'

    def close(self):
        if self._proc is None:
            return
        try:
            self._q.put(self._stop_token, timeout=2.0)
        except queue.Full:
            pass
        if hasattr(self, '_thread'):
            self._thread.join(timeout=8.0)
        self._proc = None


class CurveRecorder:
    """Writes per-frame temperature measurements to a UTF-8 CSV file."""

    def __init__(
        self,
        path: str | Path,
        *,
        unit: str = '°C',
        spot_keys: tuple[str, ...] = ('P1', 'P2'),
        roi_ids: tuple[str, ...] = (),
    ):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.unit = unit
        self.spot_keys = tuple(spot_keys)
        self.roi_ids = tuple(roi_ids)
        self._fp = self.path.open('x', encoding='utf-8-sig', newline='')
        self._writer = csv.writer(self._fp)
        header = ['time_s', f'H_{unit}', f'L_{unit}']
        header.extend(f'{k}_{unit}' for k in self.spot_keys)
        for rid in self.roi_ids:
            header.extend([f'{rid}_max_{unit}', f'{rid}_mean_{unit}', f'{rid}_min_{unit}'])
        self._writer.writerow(header)
        self._fp.flush()
        self.count = 0
        self._start_t: float | None = None

    @property
    def bytes_written(self) -> int:
        try:
            return self.path.stat().st_size if self.path.exists() else 0
        except OSError:
            return 0

    def write_row(self, t_s: float, h_c: float, l_c: float, spots_c: dict[str, float], rois_c: dict[str, dict]):
        if self._start_t is None:
            self._start_t = float(t_s)
        rel = max(0.0, float(t_s) - self._start_t)
        row = [f'{rel:.3f}', f'{to_unit(h_c, self.unit):.2f}', f'{to_unit(l_c, self.unit):.2f}']
        for k in self.spot_keys:
            v = spots_c.get(k)
            row.append(f'{to_unit(v, self.unit):.2f}' if v is not None else '')
        for rid in self.roi_ids:
            st = rois_c.get(rid)
            if st:
                row.extend([
                    f"{to_unit(st['max'], self.unit):.2f}",
                    f"{to_unit(st['mean'], self.unit):.2f}",
                    f"{to_unit(st['min'], self.unit):.2f}",
                ])
            else:
                row.extend(['', '', ''])
        self._writer.writerow(row)
        self.count += 1
        if self.count % 25 == 0:
            self._fp.flush()

    def close(self):
        if self._fp is not None:
            try:
                self._fp.flush()
                self._fp.close()
            finally:
                self._fp = None


def render_record_frame(
    img_qt: QImage,
    size: tuple[int, int],
    *,
    overlay: bool = False,
    palette_lut: np.ndarray | None = None,
    bounds: tuple[float, float] = (20.0, 42.0),
    unit: str = '°C',
    marks: list | tuple = (),
    rois: list | tuple = (),
    lines: list | tuple = (),
    show_tag_values: bool = False,
    rot: int = 0,
    flip_h: bool = False,
    flip_v: bool = False,
    elapsed_s: float = 0.0,
) -> bytes:
    """Render an RGB24 frame byte buffer of exact dimensions `size` for Mp4Recorder."""
    tw, th = int(size[0]), int(size[1])
    if not overlay or tw < 512:
        out = img_qt.scaled(
            tw, th,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.FastTransformation if (img_qt.width() == tw and img_qt.height() == th)
            else Qt.TransformationMode.SmoothTransformation,
        ).convertToFormat(QImage.Format.Format_RGB888)
    else:
        out = QImage(tw, th, QImage.Format.Format_RGB888)
        out.fill(QColor('#151720'))
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        dw, dh = display_dims(rot)
        content_h = th - 46
        gutter = 92
        avail_w = tw - gutter
        if dw >= dh:
            ih = min(content_h, avail_w * 3 // 4)
            iw = ih * 4 // 3
        else:
            iw = min(avail_w, content_h * 3 // 4)
            ih = iw * 4 // 3
        ox = (avail_w - iw) // 2
        oy = (content_h - ih) // 2
        p.drawImage(QRect(ox, oy, iw, ih), img_qt)

        if palette_lut is not None and len(palette_lut) >= 2:
            sx, sy, sw, sh = tw - gutter + 10, 28, 18, content_h - 44
            grad = QLinearGradient(sx, sy + sh, sx, sy)
            stops = palette_lut[::max(1, len(palette_lut) // 8)]
            for si, scol in enumerate(stops):
                grad.setColorAt(si / max(1, len(stops) - 1), QColor(int(scol[0]), int(scol[1]), int(scol[2])))
            p.setPen(QPen(QColor('#a0a0ad'), 1))
            p.setBrush(grad)
            p.drawRect(sx, sy, sw, sh)
            cf = QFont('Segoe UI')
            cf.setPixelSize(15)
            p.setFont(cf)
            p.setPen(Qt.GlobalColor.white)
            p.drawText(sx, sy - 8, unit)
            p.drawText(sx + 24, sy + 13, f'{to_unit(bounds[1], unit):.1f}')
            p.drawText(sx + 24, sy + sh, f'{to_unit(bounds[0], unit):.1f}')

        def _map(sx_p, sy_p):
            vx, vy = sensor_to_view_pt(sx_p + 0.5, sy_p + 0.5, rot, flip_h, flip_v)
            return ox + vx * iw / dw, oy + vy * ih / dh

        for ritem in rois:
            vx0, vy0, vx1, vy1 = sensor_rect_to_view(*ritem['rect'], rot, flip_h, flip_v)
            rr = C.QRectF(ox + vx0 * iw / dw, oy + vy0 * ih / dh, (vx1 - vx0) * iw / dw, (vy1 - vy0) * ih / dh)
            p.setPen(QPen(QColor(ritem.get('color', '#52e5d4')), 2, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(rr)

        for litem in lines:
            ax, ay = _map(litem['coords'][0], litem['coords'][1])
            bx, by = _map(litem['coords'][2], litem['coords'][3])
            p.setPen(QPen(QColor(litem.get('color', '#ffd452')), 2))
            p.drawLine(C.QPointF(ax, ay), C.QPointF(bx, by))

        tf = QFont('Segoe UI')
        tf.setPixelSize(14)
        p.setFont(tf)
        for mk, (mx, my), mv, mc in marks:
            wx, wy = _map(mx, my)
            p.setPen(QPen(QColor(mc), 2))
            p.drawLine(int(wx - 7), int(wy), int(wx + 7), int(wy))
            p.drawLine(int(wx), int(wy - 7), int(wx), int(wy + 7))
            txt = f"{mk} {fmt_temp(mv, unit)}" if show_tag_values else mk
            p.fillRect(int(wx + 9), int(wy - 20), max(28, len(txt) * 9 + 8), 20, QColor(17, 14, 22, 210))
            p.setPen(Qt.GlobalColor.white)
            p.drawText(int(wx + 13), int(wy - 5), txt)

        p.fillRect(0, content_h, tw, th - content_h, QColor(10, 20, 32, 230))
        bf = QFont('Microsoft YaHei UI')
        bf.setPixelSize(18)
        p.setFont(bf)
        p.setPen(Qt.GlobalColor.white)
        lo_d, hi_d = to_unit(bounds[0], unit), to_unit(bounds[1], unit)
        p.drawText(18, content_h + 30, f'Tiny1-B   {elapsed_s:06.2f} s   ·   {lo_d:.1f}–{hi_d:.1f} {unit}')
        p.end()

    # Copy tightly packed RGB24 rows (QImage lines may be 4-byte padded).
    row_bytes = tw * 3
    bpl = out.bytesPerLine()
    ptr = out.constBits()
    if hasattr(ptr, 'setsize'):
        ptr.setsize(out.sizeInBytes())
    raw = bytes(ptr)
    if bpl == row_bytes:
        return raw
    arr = np.frombuffer(raw, dtype=np.uint8).reshape(th, bpl)[:, :row_bytes]
    return np.ascontiguousarray(arr).tobytes()

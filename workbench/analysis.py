"""Pure-NumPy thermal analysis, unit conversion, emissivity, geometry, and export helpers."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np
from tiny1b.frames import H, W

UNITS: tuple[str, ...] = ('°C', '°F', 'K')

SPOT_COLORS: tuple[str, ...] = ('#ffffff', '#39f2da', '#ffb347', '#c78dff', '#ff7aa2')
ROI_COLORS: tuple[str, ...] = ('#52e5d4', '#ff8cc6', '#a8f060', '#ffb84d', '#7ea8ff')
LINE_COLORS: tuple[str, ...] = ('#ffd452', '#64d2ff', '#ff8282')

EMISSIVITY_PRESETS: tuple[tuple[str, float], ...] = (
    ('默认 / 原始', 1.00),
    ('哑光黑胶带', 0.95),
    ('IC 塑封', 0.90),
    ('PCB 阻焊漆', 0.85),
    ('陶瓷器件', 0.80),
    ('氧化铝散热片', 0.45),
    ('焊锡 / 焊点', 0.30),
    ('裸铜 / 镀金', 0.15),
)


# --- Temperature units ---

def to_unit(c, unit: str = '°C'):
    if unit == '°F':
        return c * 1.8 + 32.0
    if unit == 'K':
        return c + 273.15
    return c


def from_unit(v, unit: str = '°C'):
    if unit == '°F':
        return (v - 32.0) / 1.8
    if unit == 'K':
        return v - 273.15
    return v


def delta_to_unit(dc, unit: str = '°C'):
    if unit == '°F':
        return dc * 1.8
    return dc


def fmt_temp(c: float, unit: str = '°C', decimals: int = 1) -> str:
    return f'{float(to_unit(c, unit)):.{decimals}f}'


def fmt_delta(dc: float, unit: str = '°C', decimals: int = 1) -> str:
    return f'{float(delta_to_unit(dc, unit)):+.{decimals}f} {unit}'


# --- PC-side lossless 8-14 um LWIR Planck blackbody radiance LUT ---

class EmissivityModel:
    """Invert apparent temperature using the 8-14 um Planck band integral.

    Computes a cached lookup table via composite Simpson's rule over the LWIR
    window (with second radiation constant c2 = hc/k = 14387.77 um*K) so
    emissivity/reflected-temperature correction stays lossless on the PC side
    without altering raw sensor frames.
    """
    T_MIN = -80.0
    T_MAX = 1600.0
    STEP = 0.05
    _temps: np.ndarray | None = None
    _radiance: np.ndarray | None = None

    @classmethod
    def _ensure_table(cls) -> tuple[np.ndarray, np.ndarray]:
        if cls._temps is not None and cls._radiance is not None:
            return cls._temps, cls._radiance
        n = int(round((cls.T_MAX - cls.T_MIN) / cls.STEP)) + 1
        temps = np.linspace(cls.T_MIN, cls.T_MAX, n, dtype=np.float64)
        t_k = temps + 273.15
        c2 = 14387.77  # hc/k in um*K
        steps = 120
        lam = np.linspace(8.0, 14.0, steps + 1, dtype=np.float64)
        h_step = (14.0 - 8.0) / steps
        weights = np.ones(steps + 1, dtype=np.float64)
        weights[1:-1:2] = 4.0
        weights[2:-2:2] = 2.0
        lam5 = lam ** 5

        # Build LUT in chunks to stay light on memory.
        rad = np.empty(n, dtype=np.float64)
        chunk = 2048
        for start in range(0, n, chunk):
            stop = min(n, start + chunk)
            tk = t_k[start:stop, None]
            vals = 1.0 / (lam5[None, :] * np.expm1(c2 / (lam[None, :] * tk)))
            rad[start:stop] = (vals @ weights) * (h_step / 3.0 * 1e4)

        cls._temps = temps.astype(np.float32)
        cls._radiance = rad.astype(np.float32)
        return cls._temps, cls._radiance

    @classmethod
    def radiance(cls, temp_c):
        temps, rad = cls._ensure_table()
        return np.interp(np.clip(temp_c, cls.T_MIN, cls.T_MAX), temps, rad)

    @classmethod
    def temperature(cls, l_val):
        temps, rad = cls._ensure_table()
        return np.interp(l_val, rad, temps)

    @classmethod
    def convert_array(
        cls,
        temp_c: np.ndarray,
        eps_from: float = 1.0,
        eps_to: float = 1.0,
        refl_c: float = 25.0,
    ) -> np.ndarray:
        if abs(eps_from - eps_to) < 1e-4:
            return temp_c
        e0 = max(0.01, min(1.0, float(eps_from)))
        e1 = max(0.01, min(1.0, float(eps_to)))
        lr = float(cls.radiance(float(refl_c)))
        seen = e0 * cls.radiance(temp_c) + (1.0 - e0) * lr
        target_l = (seen - (1.0 - e1) * lr) / e1
        return cls.temperature(target_l).astype(temp_c.dtype if temp_c.dtype == np.float32 else np.float32)

    @classmethod
    def convert_scalar(
        cls,
        temp_c: float,
        eps_from: float = 1.0,
        eps_to: float = 1.0,
        refl_c: float = 25.0,
    ) -> float:
        if abs(eps_from - eps_to) < 1e-4:
            return float(temp_c)
        e0 = max(0.01, min(1.0, float(eps_from)))
        e1 = max(0.01, min(1.0, float(eps_to)))
        lr = float(cls.radiance(float(refl_c)))
        seen = e0 * float(cls.radiance(float(temp_c))) + (1.0 - e0) * lr
        return float(cls.temperature((seen - (1.0 - e1) * lr) / e1))


# --- Geometry transforms (clockwise rotation + optional H/V flips) ---

def _norm_rot(rot: int) -> int:
    return int(rot) % 360 // 90 * 90


def display_dims(rot: int = 0) -> tuple[int, int]:
    r = _norm_rot(rot)
    return (W, H) if r in (0, 180) else (H, W)


def transform_2d(arr: np.ndarray, rot: int = 0, flip_h: bool = False, flip_v: bool = False) -> np.ndarray:
    r = _norm_rot(rot)
    out = np.rot90(arr, k=-(r // 90)) if r else arr
    if flip_h:
        out = np.fliplr(out)
    if flip_v:
        out = np.flipud(out)
    return np.ascontiguousarray(out)


def transform_rgb(rgb: np.ndarray, rot: int = 0, flip_h: bool = False, flip_v: bool = False) -> np.ndarray:
    r = _norm_rot(rot)
    out = np.rot90(rgb, k=-(r // 90), axes=(0, 1)) if r else rgb
    if flip_h:
        out = np.fliplr(out)
    if flip_v:
        out = np.flipud(out)
    return np.ascontiguousarray(out)


def sensor_to_view_pt(
    sx: float,
    sy: float,
    rot: int = 0,
    flip_h: bool = False,
    flip_v: bool = False,
) -> tuple[float, float]:
    """Map continuous sensor point [0..W]x[0..H] to view point [0..dw]x[0..dh]."""
    r = _norm_rot(rot)
    if r == 0:
        vx, vy = float(sx), float(sy)
        dw, dh = W, H
    elif r == 90:
        vx, vy = float(H - sy), float(sx)
        dw, dh = H, W
    elif r == 180:
        vx, vy = float(W - sx), float(H - sy)
        dw, dh = W, H
    else:  # 270
        vx, vy = float(sy), float(W - sx)
        dw, dh = H, W
    if flip_h:
        vx = dw - vx
    if flip_v:
        vy = dh - vy
    return vx, vy


def view_to_sensor_pt(
    vx: float,
    vy: float,
    rot: int = 0,
    flip_h: bool = False,
    flip_v: bool = False,
) -> tuple[float, float]:
    """Exact inverse of sensor_to_view_pt."""
    r = _norm_rot(rot)
    dw, dh = display_dims(r)
    x, y = float(vx), float(vy)
    if flip_v:
        y = dh - y
    if flip_h:
        x = dw - x
    if r == 0:
        return x, y
    if r == 90:
        return y, H - x
    if r == 180:
        return W - x, H - y
    return W - y, x


def sensor_to_view_px(
    x: int,
    y: int,
    rot: int = 0,
    flip_h: bool = False,
    flip_v: bool = False,
) -> tuple[int, int]:
    dw, dh = display_dims(rot)
    vx, vy = sensor_to_view_pt(x + 0.5, y + 0.5, rot, flip_h, flip_v)
    return max(0, min(dw - 1, int(vx))), max(0, min(dh - 1, int(vy)))


def view_to_sensor_px(
    vx: int,
    vy: int,
    rot: int = 0,
    flip_h: bool = False,
    flip_v: bool = False,
) -> tuple[int, int]:
    sx, sy = view_to_sensor_pt(vx + 0.5, vy + 0.5, rot, flip_h, flip_v)
    return max(0, min(W - 1, int(sx))), max(0, min(H - 1, int(sy)))


def sensor_rect_to_view(
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    rot: int = 0,
    flip_h: bool = False,
    flip_v: bool = False,
) -> tuple[float, float, float, float]:
    ax, ay = sensor_to_view_pt(x0, y0, rot, flip_h, flip_v)
    bx, by = sensor_to_view_pt(x1, y1, rot, flip_h, flip_v)
    return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)


def view_rect_to_sensor(
    vx0: float,
    vy0: float,
    vx1: float,
    vy1: float,
    rot: int = 0,
    flip_h: bool = False,
    flip_v: bool = False,
) -> tuple[int, int, int, int]:
    ax, ay = view_to_sensor_pt(vx0, vy0, rot, flip_h, flip_v)
    bx, by = view_to_sensor_pt(vx1, vy1, rot, flip_h, flip_v)
    sx0 = max(0, min(W - 1, int(round(min(ax, bx)))))
    sy0 = max(0, min(H - 1, int(round(min(ay, by)))))
    sx1 = max(sx0 + 1, min(W, int(round(max(ax, bx)))))
    sy1 = max(sy0 + 1, min(H, int(round(max(ay, by)))))
    return sx0, sy0, sx1, sy1


# --- ROI, Line Profile, Histogram, Isotherm, Heating Rate ---

def roi_stats(a: np.ndarray, rect: tuple[int, int, int, int]) -> dict:
    h, w = a.shape
    x0 = max(0, min(w - 1, int(rect[0])))
    y0 = max(0, min(h - 1, int(rect[1])))
    x1 = max(x0 + 1, min(w, int(rect[2])))
    y1 = max(y0 + 1, min(h, int(rect[3])))
    sub = a[y0:y1, x0:x1]
    max_i = int(np.argmax(sub))
    min_i = int(np.argmin(sub))
    rw = x1 - x0
    my, mx = divmod(max_i, rw)
    ny, nx = divmod(min_i, rw)
    vmax = float(sub.max())
    vmin = float(sub.min())
    return {
        'max': vmax,
        'mean': float(sub.mean()),
        'min': vmin,
        'span': vmax - vmin,
        'max_xy': (x0 + mx, y0 + my),
        'min_xy': (x0 + nx, y0 + ny),
        'w': rw,
        'h': y1 - y0,
    }


def sample_line(
    a: np.ndarray,
    line: tuple[float, float, float, float],
) -> tuple[np.ndarray, np.ndarray, dict]:
    """Bilinear profile every 0.5 px along sensor-space (x0, y0) -> (x1, y1)."""
    h, w = a.shape
    ax, ay, bx, by = map(float, line)
    length = math.hypot(bx - ax, by - ay)
    n = max(2, int(math.ceil(length * 2.0)) + 1)
    t = np.linspace(0.0, 1.0, n, dtype=np.float64)
    xs = np.clip(ax + (bx - ax) * t, 0.0, w - 1.0)
    ys = np.clip(ay + (by - ay) * t, 0.0, h - 1.0)

    x0 = np.clip(np.floor(xs).astype(int), 0, max(0, w - 2))
    y0 = np.clip(np.floor(ys).astype(int), 0, max(0, h - 2))
    x1 = np.minimum(x0 + 1, w - 1)
    y1 = np.minimum(y0 + 1, h - 1)
    fx = np.clip(xs - x0, 0.0, 1.0)
    fy = np.clip(ys - y0, 0.0, 1.0)

    top = a[y0, x0] * (1.0 - fx) + a[y0, x1] * fx
    bot = a[y1, x0] * (1.0 - fx) + a[y1, x1] * fx
    temps = (top * (1.0 - fy) + bot * fy).astype(np.float64)
    dists = t * length
    vmax = float(temps.max())
    vmin = float(temps.min())
    return dists, temps, {
        'max': vmax,
        'min': vmin,
        'mean': float(temps.mean()),
        'span': vmax - vmin,
        'length_px': length,
        'max_d': float(dists[int(np.argmax(temps))]),
        'min_d': float(dists[int(np.argmin(temps))]),
    }


def auto_bounds(a: np.ndarray, mode: str = 'minmax') -> tuple[float, float]:
    if mode == 'percentile':
        lo = round(float(np.percentile(a, 2.0)), 1)
        hi = round(float(np.percentile(a, 98.0)), 1)
        if hi - lo < 0.5:
            mid = 0.5 * (lo + hi)
            lo, hi = round(mid - 0.5, 1), round(mid + 0.5, 1)
        return lo, hi
    lo = float(np.floor(a.min()))
    hi = float(np.ceil(a.max()))
    if hi <= lo:
        hi = lo + 1.0
    return lo, hi


def temp_histogram(a: np.ndarray, lo: float, hi: float, bins: int = 64) -> np.ndarray:
    if hi <= lo:
        return np.zeros(bins, dtype=np.int64)
    counts, _ = np.histogram(a, bins=bins, range=(float(lo), float(hi)))
    return counts


def isotherm_mask(
    a: np.ndarray,
    mode: str,
    lo_t: float,
    hi_t: float,
) -> np.ndarray | None:
    if mode == 'above':
        return a >= lo_t
    if mode == 'below':
        return a <= lo_t
    if mode == 'band':
        low, high = (lo_t, hi_t) if lo_t <= hi_t else (hi_t, lo_t)
        return (a >= low) & (a <= high)
    return None


def apply_isotherm_rgb(
    rgb: np.ndarray,
    mask: np.ndarray | None,
    color: tuple[int, int, int] = (0, 235, 220),
    alpha: float = 0.65,
) -> np.ndarray:
    if mask is None:
        return rgb
    rh, rw = rgb.shape[:2]
    mh, mw = mask.shape[:2]
    if (rh, rw) != (mh, mw):
        iy = np.clip((np.arange(rh) * mh) // rh, 0, mh - 1)
        ix = np.clip((np.arange(rw) * mw) // rw, 0, mw - 1)
        m = mask[np.ix_(iy, ix)]
    else:
        m = mask
    if not np.any(m):
        return rgb
    out = rgb.copy()
    c = np.array(color, dtype=np.float32)
    out[m] = np.clip(out[m].astype(np.float32) * (1.0 - alpha) + c * alpha, 0, 255).astype(np.uint8)
    return out


def heating_rate(
    times: Sequence[float],
    values: Sequence[float],
    window_s: float = 15.0,
) -> float | None:
    if len(times) < 2 or len(times) != len(values):
        return None
    t = np.asarray(times, dtype=np.float64)
    v = np.asarray(values, dtype=np.float64)
    valid = np.isfinite(t) & np.isfinite(v)
    if np.count_nonzero(valid) < 2:
        return None
    t = t[valid]
    v = v[valid]
    t_end = float(t[-1])
    if window_s and window_s > 0:
        keep = t >= t_end - float(window_s)
        t = t[keep]
        v = v[keep]
    if t.size < 2 or (float(t[-1]) - float(t[0])) < 1.0:
        return None
    tm = t.mean()
    dt = t - tm
    denom = float(np.dot(dt, dt))
    if denom <= 1e-9:
        return None
    slope_per_s = float(np.dot(dt, v - v.mean())) / denom
    return slope_per_s * 60.0


def export_frame_csv(a: np.ndarray, path: str | Path, unit: str = '°C') -> Path:
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    data = to_unit(a, unit)
    np.savetxt(dest, data, delimiter=',', fmt='%.2f', encoding='utf-8')
    return dest

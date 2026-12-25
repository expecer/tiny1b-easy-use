"""Display-only palettes, interpolation, and multi-frame subpixel fusion.

Important: enhancement only affects rendered RGB images. All temperature
measurements always read directly from the raw 256×192 sensor matrix.
"""
from __future__ import annotations

from collections import deque
import numpy as np

from tiny1b.frames import FRAME, H, W, Sequence, deg, matrix, state

PALETTES = {
    '铁红': ['09091f', '24134e', '591879', '982277', 'd13759', 'f55c32', 'ff9822', 'ffcf35', 'ffed85', 'fffef1'],
    '熔岩': ['060923', '153480', '863485', 'eb5141', 'ffb42f', 'fffbd7'],
    '白热': ['000000', 'ffffff'],
    '黑热': ['ffffff', '000000'],
    '彩虹': ['131150', '174bcc', '01b3de', '0fc981', 'ecd33d', 'f77915', 'bc0e30'],
}

ENHANCE_MODES = ('自适应', '双三次', '双线性', '原始')


def palette(name: str) -> np.ndarray:
    """Build a 256×3 uint8 RGB lookup table for a named false-color palette."""
    stops = np.array([list(bytes.fromhex(c)) for c in PALETTES[name]])
    return np.stack(
        [np.interp(np.arange(256), np.linspace(0, 255, len(stops)), s) for s in stops.T],
        axis=1,
    ).astype('uint8')


def resize(a: np.ndarray, factor: int, cubic: bool = False) -> np.ndarray:
    """Separable 2D upsampling with pixel-center alignment and clamped edges.

    Uses bilinear weights by default, or Keys Catmull-Rom bicubic (a=-0.5)
    when ``cubic=True``.
    """
    for _ in range(2):
        x = (np.arange(a.shape[1] * factor, dtype='f') + 0.5) / factor - 0.5
        i = np.floor(x).astype(int)
        f = x - i.astype('f')
        weights = (1 - f, f)
        if cubic:
            weights = (
                -0.5 * f * (1 - f) ** 2,
                1 - 2.5 * f ** 2 + 1.5 * f ** 3,
                0.5 * f + 2 * f ** 2 - 1.5 * f ** 3,
                -0.5 * f ** 2 * (1 - f),
            )
        a = sum(
            np.take(a, (i + j).clip(0, a.shape[1] - 1), axis=1) * w
            for j, w in enumerate(weights, start=-int(cubic))
        ).T.copy()
    return a


def translate(a: np.ndarray, dx: float, dy: float) -> np.ndarray:
    """Bilinearly sample array ``a`` shifted by subpixel offset ``(dx, dy)``."""
    ix, iy = int(np.floor(dx)), int(np.floor(dy))
    fx, fy = float(dx - ix), float(dy - iy)
    h, w = a.shape
    px, py = abs(ix) + 1, abs(iy) + 1
    b = np.pad(a, ((py, py), (px, px)), mode='edge')
    x, y = ix + px, iy + py
    u = b[y:y + h + 1, x:x + w] * (1 - fx) + b[y:y + h + 1, x + 1:x + w + 1] * fx
    return u[:-1] * (1 - fy) + u[1:] * fy


def motion(ref: np.ndarray, old: np.ndarray):
    """Robust IRLS Lucas-Kanade translation estimator for tiny hand jitter.

    Returns ``(dx, dy, aligned_old)`` when the shift is within ±2.5 px and
    residuals are consistent; returns ``None`` for weak texture, fast pans,
    or large scene changes so bad frames never ghost the fused display.
    """
    dx = dy = 0.0
    for step in (2, 1, 1):
        warped = translate(old, dx, dy) if dx or dy else old
        avg = (ref + warped) * 0.5
        s = np.s_[3:-3:step, 3:-3:step]
        gx = (avg[3:-3:step, 4:-2:step] - avg[3:-3:step, 2:-4:step]) * 0.5
        gy = (avg[4:-2:step, 3:-3:step] - avg[2:-4:step, 3:-3:step]) * 0.5
        residual = (ref - warped)[s]
        # Cauchy weight down-weights moving hot targets and dead-pixel spikes.
        weight = 1 / (1 + (residual / (0.85 * step)) ** 2)
        a, b, c = (float((v * weight).sum()) for v in (gx * gx, gx * gy, gy * gy))
        det = a * c - b * b
        if det < 1e-5 or det / (a + c) < 1:
            return None
        e, f = (float((v * weight * residual).sum()) for v in (gx, gy))
        dx += (c * e - b * f) / det
        dy += (a * f - b * e) / det
        if max(abs(dx), abs(dy)) > 2.5:
            return None
    aligned = translate(old, dx, dy)
    if np.mean(np.abs((ref - aligned)[3:-3, 3:-3]) > 0.6) > 0.18:
        return None
    return dx, dy, aligned


def fuse(ref: np.ndarray, history):
    """Accumulate up to four subpixel phase bins across recent frames.

    Returns ``(fused_array, used_count, is_subpixel_2x)``. When subpixel
    jitter spans >0.12 px, outputs a 2× reconstructed grid anchored on the
    current frame; otherwise averages temporally to suppress sensor noise.
    """
    accum = np.zeros((2, 2, *ref.shape), 'f')
    weights = np.zeros_like(accum)
    used, spread = 0, 0.0
    for old in reversed(history):
        m = motion(ref, old)
        if m is None:
            break
        dx, dy, aligned = m
        used += 1
        spread = max(spread, abs(dx - round(dx)), abs(dy - round(dy)))
        # Exponential decay in frame age + quartic rejection on residual mismatch.
        trust = (0.84 ** used) / (1 + ((ref - aligned) / 0.42) ** 4)
        trust[:3] = trust[-3:] = 0
        trust[:, :3] = trust[:, -3:] = 0
        for j, v in enumerate((-0.25, 0.25)):
            for i, u in enumerate((-0.25, 0.25)):
                sx, sy = round(dx + u), round(dy + v)
                wt = trust * max(0, 1 - abs(dx + u - sx) * 2) * max(0, 1 - abs(dy + v - sy) * 2)
                obs = np.roll(old, (-sy, -sx), axis=(0, 1))
                accum[j, i] += wt * obs
                weights[j, i] += wt
    if not used:
        return ref, 0, False
    if spread < 0.12:
        return (ref + accum.sum((0, 1))) / (1 + weights.sum((0, 1))), used, False
    # Seed the 2× canvas with bilinear upsampling, then blend measured phase bins.
    base = resize(ref, 2)
    for j in range(2):
        for i in range(2):
            v = base[j::2, i::2]
            v[:] = (v + accum[j, i]) / (1 + weights[j, i])
    return base, used, True


class Enhance:
    """Stateful display enhancer with pure-NumPy multi-frame subpixel fusion."""

    def __init__(self):
        self.history = deque(maxlen=3)

    def render(self, a: np.ndarray, lo: float, hi: float, mode: str):
        """Render temperature array ``a`` to uint8 grayscale index with status text."""
        span = max(float(hi - lo), 1e-6)
        x = np.clip((a - lo) / span, 0, 1)
        msg = mode
        if mode == '自适应':
            b, n, subpixel = fuse(a, self.history)
            if subpixel:
                norm_2x = np.clip((b - lo) / span, 0, 1)
                out = resize(norm_2x, 2, cubic=True)
                msg = f'亚像素融合 · {n + 1} 帧'
            else:
                norm = np.clip((b - lo) / span, 0, 1)
                out = resize(norm, 4, cubic=True)
                msg = f'时域降噪 · {n + 1} 帧' if n else '单帧双三次'
        elif mode == '双三次':
            out = resize(x, 4, cubic=True)
        elif mode == '双线性':
            out = resize(x, 4)
        else:
            out = x
        return np.clip(out * 255 + 0.5, 0, 255).astype('uint8'), msg

"""Unit tests for pure-NumPy thermal analysis engine."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import numpy as np

from workbench.analysis import (
    EmissivityModel,
    apply_isotherm_rgb,
    auto_bounds,
    delta_to_unit,
    display_dims,
    export_frame_csv,
    from_unit,
    heating_rate,
    isotherm_mask,
    roi_stats,
    sample_line,
    sensor_rect_to_view,
    sensor_to_view_pt,
    sensor_to_view_px,
    temp_histogram,
    to_unit,
    transform_2d,
    transform_rgb,
    view_rect_to_sensor,
    view_to_sensor_pt,
    view_to_sensor_px,
)
from tiny1b.frames import H, W


class TestAnalysis(unittest.TestCase):
    def test_units(self):
        self.assertAlmostEqual(to_unit(0.0, '°F'), 32.0)
        self.assertAlmostEqual(to_unit(100.0, '°F'), 212.0)
        self.assertAlmostEqual(from_unit(212.0, '°F'), 100.0)
        self.assertAlmostEqual(to_unit(0.0, 'K'), 273.15)
        self.assertAlmostEqual(from_unit(300.0, 'K'), 26.85, places=2)
        self.assertAlmostEqual(delta_to_unit(10.0, '°F'), 18.0)
        self.assertAlmostEqual(delta_to_unit(10.0, 'K'), 10.0)

    def test_emissivity_model(self):
        arr = np.array([[25.0, 50.0], [80.0, 120.0]], dtype=np.float32)
        # Identity fast path
        same = EmissivityModel.convert_array(arr, 1.0, 1.0, 25.0)
        self.assertIs(same, arr)
        # Hot object with lower emissivity must read higher corrected temp
        corr = EmissivityModel.convert_array(arr, 1.0, 0.85, 25.0)
        self.assertGreater(float(corr[1, 1]), float(arr[1, 1]))
        # Round-trip accuracy within 0.05 C
        back = EmissivityModel.convert_array(corr, 0.85, 1.0, 25.0)
        np.testing.assert_allclose(back, arr, atol=0.05)
        # Scalar matches array
        s_val = EmissivityModel.convert_scalar(80.0, 1.0, 0.85, 25.0)
        self.assertAlmostEqual(s_val, float(corr[1, 0]), places=3)

    def test_geometry_roundtrip(self):
        rng = np.arange(H * W, dtype=np.float32).reshape(H, W)
        rgb = np.stack([rng % 256, (rng // 256) % 256, np.zeros_like(rng)], axis=2).astype(np.uint8)
        for rot in (0, 90, 180, 270):
            dw, dh = display_dims(rot)
            for fh in (False, True):
                for fv in (False, True):
                    ta = transform_2d(rng, rot, fh, fv)
                    tr = transform_rgb(rgb, rot, fh, fv)
                    self.assertEqual(ta.shape, (dh, dw))
                    self.assertEqual(tr.shape, (dh, dw, 3))
                    for sx, sy in ((0, 0), (W - 1, 0), (0, H - 1), (W - 1, H - 1), (128, 96)):
                        vx, vy = sensor_to_view_pt(sx + 0.5, sy + 0.5, rot, fh, fv)
                        bx, by = view_to_sensor_pt(vx, vy, rot, fh, fv)
                        self.assertAlmostEqual(bx, sx + 0.5, places=5)
                        self.assertAlmostEqual(by, sy + 0.5, places=5)
                        vpx, vpy = sensor_to_view_px(sx, sy, rot, fh, fv)
                        self.assertEqual(view_to_sensor_px(vpx, vpy, rot, fh, fv), (sx, sy))
                        self.assertEqual(float(ta[vpy, vpx]), float(rng[sy, sx]))
                    vr = sensor_rect_to_view(20, 30, 100, 120, rot, fh, fv)
                    sr = view_rect_to_sensor(*vr, rot, fh, fv)
                    self.assertEqual(sr, (20, 30, 100, 120))

    def test_roi_and_line_profile(self):
        y, x = np.mgrid[:H, :W].astype(np.float32)
        a = x * 0.5 + y * 0.25
        st = roi_stats(a, (10, 20, 30, 40))
        self.assertEqual((st['w'], st['h']), (20, 20))
        self.assertAlmostEqual(st['min'], float(a[20, 10]))
        self.assertAlmostEqual(st['max'], float(a[39, 29]))
        dists, temps, lst = sample_line(a, (10, 10, 50, 10))
        self.assertEqual(len(dists), len(temps))
        self.assertAlmostEqual(lst['length_px'], 40.0)
        self.assertAlmostEqual(lst['min'], 7.5)
        self.assertAlmostEqual(lst['max'], 27.5)
        self.assertAlmostEqual(lst['mean'], 17.5, places=2)

    def test_bounds_hist_isotherm_rate_csv(self):
        a = np.full((H, W), 25.0, dtype=np.float32)
        a[0, 0] = 200.0  # single hot solder outlier
        self.assertEqual(auto_bounds(a, 'minmax'), (25.0, 200.0))
        lo_p, hi_p = auto_bounds(a, 'percentile')
        self.assertLess(hi_p, 30.0)
        self.assertGreaterEqual(hi_p - lo_p, 0.5)
        h = temp_histogram(a, 20.0, 210.0, bins=32)
        self.assertEqual(int(h.sum()), H * W)
        mask = isotherm_mask(a, 'above', 100.0, 150.0)
        self.assertEqual(int(mask.sum()), 1)
        rgb = np.zeros((H * 2, W * 2, 3), dtype=np.uint8)
        out = apply_isotherm_rgb(rgb, mask, color=(0, 200, 200), alpha=1.0)
        self.assertEqual(tuple(out[0, 0]), (0, 200, 200))
        # Heating rate: +0.5 C/s = +30 C/min
        ts = [float(i) for i in range(10)]
        vs = [25.0 + 0.5 * t for t in ts]
        self.assertAlmostEqual(heating_rate(ts, vs, 15.0), 30.0, places=3)
        self.assertIsNone(heating_rate([0.0], [25.0]))
        with TemporaryDirectory() as tmp:
            p = export_frame_csv(a, Path(tmp) / 'frame.csv', '°C')
            loaded = np.loadtxt(p, delimiter=',')
            self.assertEqual(loaded.shape, (H, W))
            self.assertAlmostEqual(float(loaded[0, 0]), 200.0, places=2)


if __name__ == '__main__':
    unittest.main()

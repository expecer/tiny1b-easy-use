"""Offline tests. No camera required."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from workbench.app import Window, Q, fonts, CSS, Qt
from workbench.thermal import Sequence, H, W, state, deg, motion, translate, fuse, Enhance
from workbench.qt_binding import QTest, G

FIXTURE = Path(__file__).resolve().parent / 'fixtures' / 'tiny1b_256x384_yuyv422_5frames.raw'

class TestWorkbench(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = Q.QApplication.instance() or Q.QApplication(['check','-platform','offscreen'])
        fonts()
        cls.app.setStyle('Fusion')
        cls.app.setStyleSheet(CSS)
        cls.s = Sequence(FIXTURE)

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._root_patch = patch('workbench.app.ROOT', Path(self._tmp.name))
        self._root_patch.start()

    def tearDown(self):
        self._root_patch.stop()
        self._tmp.cleanup()

    def test_measurement(self):
        a=self.s.frames[0,1]
        self.assertEqual((a.min(),np.median(a),a.max()),(4701,4741,5053))
        self.assertEqual(self.s.n,5)
        self.assertEqual(state(self.s.read(2),self.s.read(2),.04),'重复帧')
        self.assertEqual(state(self.s.read(3),self.s.read(2),.5),'间断后')

    def test_silver_workflow(self):
        w=Window()
        w.show()
        try:
            w.load(self.s.path)
            self.app.processEvents()
            self.assertFalse(w.trend.isVisible())
            self.assertEqual(w.values['span'].text(),f'{np.ptp(w.a):.1f}')
            before=w.points.copy()
            w.toolKeys['P2'].click()
            QTest.mouseClick(w.view,Qt.MouseButton.LeftButton,pos=w.view.target.topLeft())
            self.assertEqual(w.points['P2'],(0,0))
            w.undoBtn.click()
            self.assertEqual(w.points,before)
            w.trendBtn.click()
            w.rangeBtn.click()
            self.app.processEvents()
            self.assertTrue(w.trend.isVisible())
            self.assertTrue(w.rangeBox.isVisible())
            w.deviceTab.click()
            self.app.processEvents()
            self.assertTrue(w.fields['自动校正'].isVisible())
            self.assertFalse(hasattr(w,'preview'))
            self.assertFalse(w.shutterBtn.isEnabled())
            self.assertFalse(w.deviceAuto.isEnabled())
            self.assertIsNone(w.camera)
            w.measureTab.click()
            self.assertTrue(w.trend.isVisible())
            self.assertEqual(w.idx,0)
        finally:
            w.close()

    def test_aspect_and_zoom(self):
        w=Window()
        w.show()
        try:
            w.load(self.s.path)
            for width,height in [(1280,720),(1920,1030),(3840,2160)]:
                w.resize(width,height)
                self.app.processEvents()
                w.view.repaint()
                r=w.view.target
                self.assertEqual(r.width()*3,r.height()*4)
                self.assertLessEqual(w.width(),width)
            w.view.zoom=2.
            w.view.left=64
            w.view.top=48
            w.chooseTool('P1')
            QTest.mouseClick(w.view,Qt.MouseButton.LeftButton,pos=w.view.target.topLeft())
            self.assertEqual(w.points['P1'],(64,48))
            w.fitBtn.click()
            self.assertEqual((w.view.zoom,w.view.top,w.view.left),(1.,0.,0.))
        finally:
            w.close()

    def test_shift(self):
        y,x=np.mgrid[:H,:W]
        a=(30+2*np.sin(x/5)+3*np.cos(y/8)).astype('f')
        b=translate(a,-.5,.5)
        np.testing.assert_allclose(motion(a,b)[:2],[.5,-.5],atol=.03)
        out,n,shift=fuse(a,[b])
        self.assertEqual((out.shape,n,shift),((384,512),1,True))
        self.assertIsNone(motion(a,a+10))

    def test_playback(self):
        w=Window()
        w.show()
        self.app.processEvents()
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'freeze.raw'
            p.write_bytes(self.s.read(0)*10+self.s.read(1))
            w.load(p)
            w.seek(8)
            self.assertTrue(w.warning)
            self.assertTrue(np.isnan(w.samples[-1][1]))
            w.seek(10)
            self.assertFalse(w.warning)
            self.assertFalse(w.enh.history)
            w.load(self.s.path)
        self.app.processEvents()
        for i in range(w.mode.count()):
            w.mode.setCurrentIndex(i)
            self.assertNotIn('不可用',w.info.text())
            np.testing.assert_array_equal(w.a,deg(self.s.frames[0,1]))
            self.assertEqual(w.values['H'].text(),'42.7')
        QTest.mouseClick(w.view,Qt.MouseButton.LeftButton,pos=w.view.target.center())
        self.assertLess(abs(w.points['P1'][0]-128),2)
        w.tool='A1'
        QTest.mousePress(w.view,Qt.MouseButton.LeftButton,pos=w.view.target.center())
        QTest.mouseMove(w.view,w.view.target.bottomRight())
        QTest.mouseRelease(w.view,Qt.MouseButton.LeftButton,pos=w.view.target.bottomRight())
        self.assertEqual(w.roi[-2:],(256,192))
        w.close()

    def test_custom_chrome_and_caption_buttons(self):
        w=Window()
        w.show()
        try:
            self.app.processEvents()
            flags=w.windowFlags()
            for hint_name in ('ExpandedClientAreaHint','NoTitleBarBackgroundHint'):
                if hasattr(Qt.WindowType,hint_name):
                    self.assertFalse(bool(flags & getattr(Qt.WindowType,hint_name)))
            for kind in ('minimize','maximize','restore','close'):
                w.maxBtn.setKind(kind)
                w.maxBtn.setScale(1.2)
                w.maxBtn.setWinHover(True)
                w.maxBtn.setWinPressed(True)
                pm=w.maxBtn.grab()
                self.assertFalse(pm.isNull())
                w.maxBtn.setWinPressed(False)
                w.maxBtn.setWinHover(False)
            w.showMaximized()
            self.app.processEvents()
            w.syncWindowButtons()
            self.assertEqual(w.maxBtn.kind,'restore')
            self.assertEqual(w.maxBtn.toolTip(),'向下还原')
            w.showNormal()
            self.app.processEvents()
            w.syncWindowButtons()
            self.assertEqual(w.maxBtn.kind,'maximize')
            self.assertEqual(w.maxBtn.toolTip(),'最大化')
        finally:
            w.close()

    def test_stage2_controls_and_flicker_free(self):
        from workbench.silver import SilverComboBox, SilverDoubleSpinBox, SilverSpinBox
        with tempfile.TemporaryDirectory() as tmp, patch('workbench.app.ROOT', Path(tmp)):
            w = Window()
            w.show()
            try:
                w.load(self.s.path)
                self.app.processEvents()
                # Default enhancement mode stays adaptive multi-frame fusion (no AI/ONNX)
                self.assertEqual(w.mode.currentData(), '自适应')
                self.assertEqual(w.mode.findData('AI 4×'), -1)
                enh = Enhance()
                rendered, enh_msg = enh.render(w.a, 20.0, 40.0, '自适应')
                self.assertEqual(rendered.shape, (768, 1024))
                self.assertEqual(rendered.dtype, np.uint8)
                self.assertTrue(enh_msg)
                # Custom Silver spinboxes and comboboxes everywhere
                for sp in (w.minimum, w.maximum, w.vtempThd):
                    self.assertIsInstance(sp, SilverSpinBox)
                    self.assertFalse(sp.grab().isNull())
                for sp in (w.lo, w.hi, w.emisSpin, w.reflSpin, w.isoLo, w.isoHi, w.alarmThresh):
                    self.assertIsInstance(sp, SilverDoubleSpinBox)
                    self.assertFalse(sp.grab().isNull())
                for cb in (w.pal, w.mode, w.speedBox, w.unitBox, w.autoMode, w.emisPreset, w.isoMode, w.alarmTarget, w.alarmCond, w.trendWindow, w.gainChoice):
                    self.assertIsInstance(cb, SilverComboBox)
                    self.assertFalse(cb.grab().isNull())

                # Device Control expand/collapse keeps viewport width strictly identical
                w.deviceTab.click()
                self.app.processEvents()
                vw_before = w.controlScroll.viewport().width()
                w.experiment.click()
                self.app.processEvents()
                self.assertTrue(w.lab.isVisible())
                self.assertEqual(w.controlScroll.viewport().width(), vw_before)
                w.experiment.click()
                self.app.processEvents()
                self.assertFalse(w.lab.isVisible())
                self.assertEqual(w.controlScroll.viewport().width(), vw_before)

                # Multi-spot, multi-ROI, line profile
                w.measureTab.click()
                self.app.processEvents()
                k3 = w.addSpotAt((100, 100))
                self.assertEqual(k3, 'P3')
                self.assertIn('P3', w.points)
                w.removeSpot('P3')
                self.assertNotIn('P3', w.points)

                w.beginNewRoi((10, 10, 40, 40))
                w.beginNewRoi((60, 60, 90, 90))
                self.assertEqual(len(w.rois), 2)
                w.beginNewLine((20.0, 20.0, 80.0, 80.0))
                w.measure()
                w.openProfileDock()
                self.assertEqual(w.analysisStack.currentIndex(), 1)
                self.assertEqual(len(w.profileCurves), 1)

                # Unit conversion
                c_val = float(w.values['H'].text())
                w.unitBox.setCurrentIndex(w.unitBox.findData('°F'))
                self.assertAlmostEqual(float(w.values['H'].text()), c_val * 1.8 + 32.0, delta=0.2)
                w.unitBox.setCurrentIndex(w.unitBox.findData('K'))
                self.assertAlmostEqual(float(w.values['H'].text()), c_val + 273.15, delta=0.2)
                w.unitBox.setCurrentIndex(w.unitBox.findData('°C'))

                # Lossless emissivity correction
                raw_copy = w.rawTemp.copy()
                w.emisSpin.setValue(0.85)
                self.assertFalse(np.allclose(w.a, raw_copy))
                np.testing.assert_array_equal(w.rawTemp, raw_copy)
                w.emisSpin.setValue(1.00)
                np.testing.assert_array_equal(w.a, raw_copy)

                # Reference frame delta-T mode
                w.setRefDelta(True)
                self.assertEqual(float(np.abs(w.a).max()), 0.0)
                w.setRefDelta(False)
                np.testing.assert_array_equal(w.a, raw_copy)

                # Geometry rotation click mapping
                w.rotateCW()
                self.assertEqual(w.rot, 90)
                self.app.processEvents()
                w.view.repaint()
                r = w.view.target
                self.assertEqual(r.width() * 4, r.height() * 3)
                w.resetGeometry()
                self.assertEqual(w.rot, 0)

                # Isotherm & Alarm
                w.isoMode.setCurrentIndex(w.isoMode.findData('above'))
                self.assertEqual(w.isoLabel.text(), '高温')
                w.alarmThresh.setValue(0.0)
                w.alarmEnable.setChecked(True)
                self.assertTrue(w.alarmActive)
                w.alarmEnable.setChecked(False)
                self.assertFalse(w.alarmActive)

                # Step frame, hottest frame & CSV export
                w.stepFrame(1)
                self.assertEqual(w.idx, 1)
                w.stepFrame(-1)
                self.assertEqual(w.idx, 0)
                w.jumpHottestFrame()
                self.assertIsNotNone(w._hottestIdx)
                w.exportFrameCsv()
                self.assertTrue(list((Path(tmp) / 'captures').glob('frame_*.csv')))
            finally:
                w.close()

    def test_main_smoke_test_and_report_cli(self):
        from workbench.app import main
        from workbench.report import cli as report_cli

        self.assertTrue(callable(report_cli))
        repo_root = Path(__file__).resolve().parent.parent
        with patch('workbench.app.ROOT', repo_root):
            self.assertEqual(main(['--smoke-test', '-platform', 'offscreen']), 0)


if __name__=='__main__':
    unittest.main()

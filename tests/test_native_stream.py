"""No hardware, UAC, network traffic or driver changes."""
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import struct
import sys
from unittest.mock import patch,Mock
import unittest

from workbench.qt_binding import QTest
from tiny1b.frames import FRAME
from tiny1b.native_stream import Assembler, NativeStream, check_video_layout
from workbench.app import Q, Window

PROFILE=dict(auto_raw=1,minimum_raw=4,maximum_raw=90,gain_raw=1)
VS=bytes.fromhex('09040100010e020000070581020002010e24010115018100030100000100'
                 '1b240401055955593200001000800000aa00389b71100100000000'
                 '2e2405040100018001000078000000580200000300801a060005801a060020a107002a2c0a0040420f0080841e00')
CONFIG=struct.pack('<BBH5B',9,2,len(VS)+9,2,1,4,192,1)+VS


class TestStream(unittest.TestCase):
    def test_workbench_uvc_sdk(self):
        import time
        app=Q.QApplication.instance() or Q.QApplication(['test','-platform','offscreen'])
        proc=Mock()
        proc.poll.return_value=None
        def read(n):
            time.sleep(.01)
            return bytes(n-2)+struct.pack('<H',4700)
        proc.stdout.read.side_effect=read
        with TemporaryDirectory() as tmp, patch('workbench.app.ROOT',Path(tmp)), \
             patch('workbench.ROOT',Path(tmp)), \
             patch('workbench.control_panel.detect_backend',return_value='uvc'), \
             patch('workbench.control_panel.is_libusbk_driver_configured',return_value=False), \
             patch('tiny1b.camera._uvc.open_stream',return_value=proc), \
             patch('tiny1b.native_stream.temporary_binding') as control:
            w=Window()
            try:
                w.connectBtn.click()
                for _ in range(100):
                    QTest.qWait(15)
                    if w.recordBtn.isEnabled():
                        break
                self.assertTrue(w.recordBtn.isEnabled())
                w.recordBtn.click()
                QTest.qWait(120)
                camera=w.camera
                w.deviceTab.click()
                QTest.qWait(60)
                self.assertTrue(w.recordBtn.isChecked())
                self.assertFalse(w.gainBtn.isEnabled())
                w.measureTab.click()
                self.assertIs(w.camera,camera)
                w.connectBtn.click()
                self.assertIsNone(w.camera)
                control.assert_not_called()
                proc.terminate.assert_called()
                path=next((Path(tmp)/'capture').glob('*.t1b'))
                from tiny1b import Sequence
                seq=Sequence(path)
                self.assertTrue(seq.timed)
                self.assertEqual(next(iter(seq)).raw[-1,-1],4700)
                del seq
            finally:
                w.close()
                app.processEvents()

    def test_format(self):
        check_video_layout(CONFIG)
        with self.assertRaises(ValueError):
            check_video_layout(CONFIG.replace(b'\x81\x02',b'\x81\x01'))

    def test_packet_integrity(self):
        a=Assembler()
        self.assertIsNone(a.feed(b'\x02\x00'+bytes(400)))
        self.assertEqual(a.feed(b'\x02\x02'+bytes(FRAME-400)),bytes(FRAME))
        self.assertIsNone(a.feed(b'\x02\x43'+bytes(FRAME)))
        self.assertIsNone(a.feed(b'\x02\x00'+bytes(35)))
        self.assertEqual(a.feed(b'\x02\x03'+bytes(FRAME)),bytes(FRAME))
        self.assertEqual(a.drops,2)

    def test_action_guard(self):
        d=NativeStream.__new__(NativeStream)
        d.actions=False
        d._exchange=Mock()
        with self.assertRaises(PermissionError):
            d.action('shutter')
        d.actions=True
        d.frame_count=20
        d.bcd='0409'
        d.profile=Mock(return_value=PROFILE)
        with self.assertRaises(PermissionError):
            d.action('save')
        d._exchange.assert_not_called()
        d.action('shutter')
        d._exchange.assert_called_once_with(0,0,False,bytes.fromhex('4120000045030000'),b'')
        d.capacity=32768
        d.error=False
        d.sock=Mock()
        d.stop_stream()
        d.stop_stream()
        self.assertEqual(d._exchange.call_count,2)
        self.assertEqual(d._exchange.call_args.args[3].hex(),'0201000081000000')

    def test_combined_ui(self):
        app=Q.QApplication.instance() or Q.QApplication(['test','-platform','offscreen'])
        d=Mock()
        state=PROFILE.copy()
        d.profile.side_effect=state.copy
        d.checked_profile.side_effect=state.copy
        d.set_shutter_field.side_effect=state.__setitem__
        d.action.return_value=PROFILE
        def frames():
            import time
            for i in range(300):
                time.sleep(.01)
                yield time.perf_counter_ns(),bytes(FRAME-2)+struct.pack('<H',4700+i)
        d.frames.side_effect=frames
        with TemporaryDirectory() as tmp, patch('workbench.app.ROOT',Path(tmp)), \
             patch('workbench.ROOT',Path(tmp)), \
             patch('workbench.control_panel.detect_backend',return_value='uvc'), \
             patch('workbench.control_panel.is_libusbk_driver_configured',return_value=False), \
             patch('tiny1b.native_stream.temporary_binding',return_value=nullcontext('1-1')), \
             patch('tiny1b.native_stream.open_native',return_value=nullcontext(d)) as connect, \
             patch.object(sys,'argv',['test','--experimental-usb']), \
             patch.object(Q.QMessageBox,'warning',return_value=Q.QMessageBox.StandardButton.Yes):
            w=Window()
            w.show()
            def wait(check):
                for _ in range(200):
                    if check():return
                    QTest.qWait(15)
                self.fail('Timed out waiting for UI')
            try:
                w.liveBtn.click()
                wait(lambda:w.shutterBtn.isEnabled() and w.camera is not None)
                w.shutterBtn.click()
                wait(lambda:d.action.called and w.shutterBtn.isEnabled())
                d.action.assert_called_once_with('shutter')
                w.probeBtn.click()
                wait(w.probeBtn.isEnabled)
                w.autoBtn.click()
                wait(lambda:w.autoPaused)
                self.assertTrue(w.shutterBtn.isEnabled())
                self.assertTrue(w.probeBtn.isEnabled())
                self.assertFalse(w.gainChoice.isEnabled())
                w.autoBtn.click()
                wait(w.shutterBtn.isEnabled)
                self.assertFalse(w.autoPaused)
                self.assertEqual(d.set_shutter_field.call_count,2)
                self.assertEqual(state,PROFILE)
                connect.assert_called_once()
                w.autoBtn.click()
                wait(lambda:w.autoPaused)
                w.close()
                wait(lambda:w.camera is None)
                self.assertEqual(state,PROFILE)
                self.assertTrue(w.connectBtn.isEnabled())
            finally:
                if w.camera:
                    w.camera.stop()
                w.close()
                app.processEvents()

    def test_vtemp_thd_and_libusbk_ui(self):
        from tiny1b.settings import VTempThreshold, WorkingSettings
        from tiny1b.experimental import ControlSession, Command
        import time

        with self.assertRaises(ValueError):
            VTempThreshold(0)
        with self.assertRaises(ValueError):
            VTempThreshold(101)

        # WorkingSettings restores vtemp_thd alongside profile.
        d = Mock()
        state = PROFILE.copy()
        vthd = {'v': 2}
        d.profile.side_effect = state.copy
        d.checked_profile.side_effect = state.copy
        d.read_vtemp_thd.side_effect = lambda: vthd['v']
        def set_field(name, val):
            if name == 'vtemp_thd_raw':
                vthd['v'] = val
            else:
                state[name] = val
        d.set_shutter_field.side_effect = set_field
        ws = WorkingSettings(d, state, initial_vtemp_thd=2)
        ws.vtemp_thd(5)
        self.assertEqual(vthd['v'], 5)
        ws.restore()
        self.assertEqual(vthd['v'], 2)

        # ControlSession libusbK mode requires no temporary_share and handles telemetry/tables.
        events = []
        tables_fake = dict(usb_revision='0409', kt=b'\x01\x00' * 16, nuct=b'\x02\x00' * 16)
        def fake_stream(take, notify, stop):
            notify('opening', dict(usb_revision='0409', transport='libusbK'))
            notify('ready', dict(PROFILE, vtemp_thd_raw=2, vtemp_raw=8450,
                                 env=dict(ems_raw=128, tau_raw=128, ta_k=300, tu_k=300),
                                 overheat=dict(enabled=1, threshold=15500, count=500, closed_time=10)))
            self.assertTrue(session.request(VTempThreshold(4)))
            self.assertEqual(take(), VTempThreshold(4))
            notify('telemetry', dict(vtemp_raw=8460))
            notify('ready', dict(PROFILE, vtemp_thd_raw=4))
            self.assertTrue(session.request(Command.BACKUP_TABLES))
            self.assertEqual(take(), 'backup_tables')
            notify('tables', tables_fake)
            yield time.perf_counter_ns(), bytes(FRAME-2) + struct.pack('<H', 4750)
        session = ControlSession(backend='libusbk')
        with patch('tiny1b.libusbk_stream.live_frames_libusbk', fake_stream):
            session.run(lambda frame: session.stop(), lambda e, v: events.append(e))
        self.assertIn('telemetry', events)
        self.assertIn('tables', events)
        self.assertIn('closed', events)

        def ui_stream(take, notify, stop):
            notify('opening', dict(usb_revision='0409', transport='libusbK'))
            notify('ready', dict(PROFILE, vtemp_thd_raw=2, vtemp_raw=8450,
                                 env=dict(ems_raw=128, tau_raw=128, ta_k=300, tu_k=300),
                                 overheat=dict(enabled=1, threshold=15500, count=500, closed_time=10)))
            notify('telemetry', dict(vtemp_raw=8460))
            notify('tables', tables_fake)
            while not stop():
                yield time.perf_counter_ns(), bytes(FRAME-2) + struct.pack('<H', 4750)
                time.sleep(0.01)

        app = Q.QApplication.instance() or Q.QApplication(['test','-platform','offscreen'])
        with TemporaryDirectory() as tmp, patch('workbench.app.ROOT', Path(tmp)), \
             patch('workbench.ROOT', Path(tmp)), \
             patch('workbench.control_panel.detect_backend', return_value='libusbk'), \
             patch('tiny1b.libusbk_stream.live_frames_libusbk', ui_stream):
            w = Window()
            try:
                self.assertEqual(w.liveBtn.text(), '原生直连')
                self.assertTrue(w.libusbkAction.isEnabled())
                w.connectBtn.click()
                for _ in range(100):
                    if w.vtempRaw == 8460 and '已备份' in w.statusBar().currentMessage():
                        break
                    QTest.qWait(15)
                self.assertEqual(w.vtempRaw, 8460)
                self.assertEqual(w.vtempThdRaw, 2)
                self.assertEqual(w.fields['机芯温度'].text(), '8460 (raw)')
                self.assertIn('ε=1.00', w.fields['环境参数'].text())
                backups = list((Path(tmp)/'logs').glob('calibration_backup_*'))
                self.assertEqual(len(backups), 1)
                self.assertTrue((backups[0]/'kt_table.bin').exists())
                self.assertTrue((backups[0]/'nuct_table.bin').exists())
                self.assertTrue((backups[0]/'manifest.json').exists())
                w.connectBtn.click()
                for _ in range(100):
                    if w.camera is None:
                        break
                    QTest.qWait(15)
                self.assertIsNone(w.camera)
            finally:
                if w.camera:
                    w.camera.stop()
                w.close()
                app.processEvents()

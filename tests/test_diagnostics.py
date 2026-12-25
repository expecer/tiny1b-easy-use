"""Offline checks for diagnostics, frame-state detection, and read-only control."""
import os
from pathlib import Path
import unittest
from unittest.mock import Mock

from tiny1b.diagnostics import error_reason, exclusive
from tiny1b.frames import Sequence, state
from tiny1b.tiny1b_control import ShutterState, Tiny1BControl

FIXTURE = Path(__file__).resolve().parent / 'fixtures' / 'tiny1b_256x384_yuyv422_5frames.raw'


class DiagnosticsTests(unittest.TestCase):
    def test_reason(self):
        self.assertIn('掉线', error_reason('I/O', 30, True))
        self.assertIn('无法建立', error_reason('Could not RenderStream to connect pins', 0))
        self.assertIn('共享冲突', error_reason('0x80070020', 0))
        self.assertIn('尚无证据', error_reason('I/O error', 200))

    @unittest.skipUnless(os.name == 'nt', 'Windows only')
    def test_exclusive(self):
        with exclusive():
            with self.assertRaises(RuntimeError), exclusive():
                self.fail()
        with exclusive():
            pass

    def test_repeat(self):
        sample = Sequence(FIXTURE).read(0)
        image_changed = bytearray(sample)
        image_changed[100] ^= 1
        self.assertEqual(state(image_changed, sample, 0.04), '测温重复')
        self.assertEqual(state(sample, sample, 0.04), '重复帧')
        self.assertEqual(state(bytes(len(sample)), sample, 0.04), '平坦帧')
        temp_changed = bytearray(sample)
        temp_changed[-1] ^= 1
        self.assertEqual(state(temp_changed, sample, 0.04), '正常')

    def setUp(self):
        self.ep = Mock(idVendor=0x0BDA, idProduct=0x3901)
        self.send = self.ep.ctrl_transfer

    def test_readonly(self):
        c = Tiny1BControl(self.ep)
        self.send.side_effect = [bytes([v]) for v in (1, 5, 30, 1)]
        self.assertEqual(c.read_shutter(), ShutterState(1, 5, 30))
        self.assertEqual(c.read_gain_raw(), 1)
        self.assertEqual(
            [call.args for call in self.send.call_args_list],
            [
                (0xC1, 0x19, 0x100, 0x38A, 1),
                (0xC1, 0x19, 0x102, 0x38A, 1),
                (0xC1, 0x19, 0x103, 0x38A, 1),
                (0xC1, 0x19, 0x100, 0x18A, 1),
            ],
        )

    def test_wrong_device_or_short_read(self):
        with self.assertRaises(ValueError):
            Tiny1BControl(Mock(idVendor=0x0BDA, idProduct=0x5840))
        self.send.return_value = b''
        with self.assertRaises(IOError):
            Tiny1BControl(self.ep).read_shutter()


if __name__ == '__main__':
    unittest.main()

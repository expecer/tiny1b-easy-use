"""Offline checks for the hardware probes. No physical device required."""
import ctypes as C
import unittest
from unittest.mock import Mock
from tiny1b.frames import FRAME
from tiny1b.tiny1b_control import Tiny1BControl, ShutterState
from tiny1b.timing import collect
from tools.usb_readback import Control, FIELDS, describe, get_byte


class ReadbackTests(unittest.TestCase):
    def test_vendor_getters_match_measured_profile(self):
        calls = []
        readings = iter((1, 4, 90, 1))

        def ioctl(fd, operation, ptr):
            self.assertEqual((fd, operation), (3, 0xc0185500))
            setup = C.cast(ptr, C.POINTER(Control)).contents
            calls.append((setup.request_type, setup.request, setup.value,
                          setup.index, setup.length, setup.timeout_ms))
            C.c_ubyte.from_address(setup.data).value = next(readings)
            return 1

        self.assertEqual([get_byte(3, name, ioctl) for name in FIELDS], [1, 4, 90, 1])
        self.assertEqual(calls, [(0xc1, 0x19, v, i, 1, 1000) for v, i in
                                 [(0x100,0x38a),(0x102,0x38a),(0x103,0x38a),(0x100,0x18a)]])
        endpoint = Mock(idVendor=0x0bda, idProduct=0x3901)
        endpoint.ctrl_transfer.side_effect = [bytes([n]) for n in (1, 4, 90, 1)]
        control = Tiny1BControl(endpoint)
        self.assertEqual(control.read_shutter(), ShutterState(1, 4, 90))
        self.assertEqual(control.read_gain_raw(), 1)
        self.assertEqual([(*c.args, c.kwargs['timeout']) for c in
                          endpoint.ctrl_transfer.call_args_list], calls)

    def test_unknown_field_or_short_transfer(self):
        transfer = Mock(return_value=0)
        with self.assertRaises(KeyError):
            get_byte(3, 'other', transfer)
        transfer.assert_not_called()
        with self.assertRaises(IOError):
            get_byte(3, 'auto_raw', transfer)

    def test_descriptor_guard(self):
        header = bytes.fromhex('12 01 00 02 ef 02 01 40 da 0b 01 39 09 04 01 02 03 01')
        vc = bytes.fromhex('09 04 00 00 01 0e 01 00 00')
        vs = bytes.fromhex('09 04 01 00 00 0e 02 00 00')
        self.assertEqual(describe(header+vc+vs)['interfaces'], [[0,14,1],[1,14,2]])
        for invalid in (header+vc, header+vc+vs+b'\x00', bytes(18)+vc+vs,
                        header.replace(b'\x01\x39', b'\x02\x39')+vc+vs):
            with self.assertRaises(ValueError):
                describe(invalid)


class StreamTests(unittest.TestCase):
    def test_distinguish_holds_from_arrival_gaps(self):
        flat = bytes(FRAME)
        a = flat[:-1]+b'\x01'
        b = b'\x01'+a[1:]
        seq = [flat, flat, a, a, a, a, b, b, b, b]
        result = collect(((i*40000000, data) for i,data in enumerate(seq)), 0, 1)
        self.assertFalse(result['complete'])
        self.assertEqual(result['counts'], dict(flat=2, changed=1, repeat=6, temp_same_only=1))
        self.assertEqual(result['max_arrival_gap_s'], 0.04)
        self.assertEqual(result['holds'][0]['duration_s'], 0.16)
        self.assertFalse(result['holds'][0]['truncated'])
        self.assertTrue(result['holds'][1]['truncated'])
        self.assertEqual(result['first_nonflat_s'], 0.08)
        with self.assertRaises(RuntimeError):
            collect([], 0, 1)

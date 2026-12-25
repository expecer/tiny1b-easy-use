import struct
import unittest
from unittest.mock import Mock, patch

from tiny1b.native_stream import NativeStream, timed_preview, TESTED_PROFILE as INITIAL


class StabilityTest(unittest.TestCase):
    def setUp(self):
        d = self.dev = NativeStream.__new__(NativeStream)
        d.sock = Mock()
        d.error = False
        d.actions = True
        d.seq = 41
        d.device = 123
        d.bcd = '0409'
        d.frame_count = 20
        d.capacity = 32768

    def test_restore_on_failure(self):
        d = self.dev
        d.checked_profile = Mock(side_effect=[INITIAL,dict(INITIAL,auto_raw=0),INITIAL])
        d._exchange = Mock()
        with self.assertRaises(TimeoutError), d.suspend_auto():
            raise TimeoutError()
        self.assertEqual([c.args[3].hex()+c.args[4].hex() for c in d._exchange.call_args_list],
                         ['41200001c403010000','41200001c403010001'])

    def test_dont_change_off(self):
        d = self.dev
        for change in (dict(auto_raw=0),dict(gain_raw=0),dict(maximum_raw=120)):
            d.checked_profile = Mock(return_value=dict(INITIAL,**change))
            with self.assertRaises(RuntimeError), d.suspend_auto():
                self.fail()
        d.sock.sendall.assert_not_called()

    @patch('tiny1b.native_stream.time.sleep')
    def test_lost_transport_does_not_claim_restore(self,_):
        d = self.dev
        d.checked_profile = Mock(side_effect=[INITIAL,dict(INITIAL,auto_raw=0)])
        d._exchange = Mock()
        with self.assertRaisesRegex(RuntimeError,'未确认自动快门恢复'), d.suspend_auto():
            d.error=True
            raise TimeoutError()
        self.assertEqual(d._exchange.call_count,1)

    @patch('tiny1b.native_stream.time.sleep')
    def test_failed_restore_readback(self,_):
        d = self.dev
        off = dict(INITIAL,auto_raw=0)
        d.checked_profile = Mock(side_effect=[INITIAL,off,off])
        d._exchange = Mock()
        with self.assertRaisesRegex(RuntimeError,'未确认自动快门恢复'), d.suspend_auto():
            pass
        self.assertEqual(d._exchange.call_count,2)

    @patch('tiny1b.native_stream.time.sleep')
    def test_timed_preview_restores_on_timeout_or_close(self,_):
        d = self.dev
        for early in (True, False):
            d.checked_profile = Mock(side_effect=[INITIAL,dict(INITIAL,auto_raw=0),INITIAL])
            d._exchange = Mock()
            signal = Mock()
            with patch('tiny1b.native_stream.time.monotonic',side_effect=[0,1,60]):
                stream = timed_preview(d,iter([(1,b'x'),(2,b'y'),(3,b'z')]),
                                       lambda:None,signal,lambda:False)
                self.assertEqual(next(stream),(1,b'x'))
                if early:
                    stream.close()
                else:
                    self.assertEqual(list(stream),[(2,b'y')])
            self.assertEqual(d._exchange.call_args.args[-1],b'\x01')
            self.assertEqual(d.checked_profile.call_count,3)

    def test_usb_timeout_versus_lost_tcp(self):
        d = self.dev
        d.sock.recv.return_value = struct.pack('!II12xiI20x',3,42,-62,0)
        with self.assertRaises(TimeoutError):
            d._exchange(1,32768,True)
        self.assertFalse(d.error)
        d.sock.recv.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            d._exchange(1,32768,True)
        self.assertTrue(d.error)

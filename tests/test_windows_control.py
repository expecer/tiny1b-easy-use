"""Offline Windows probe tests. All USB/IP traffic goes to an in-memory fake."""
import json
import struct
import unittest
from unittest.mock import patch

from tiny1b.windows_xu import XU, extensions, Windows
from tiny1b.windows_readback import Loopback, readback
from tiny1b.windows_readback import READONLY_PROBES, SAMPLES
from tiny1b.inspection import probe_readonly
from workbench.app import readback_summary

UNIT = bytes.fromhex('1b2406048ca72912b4479440b0cedb07386fb93802010202000600')
VC = bytes.fromhex('09 04 00 00 01 0e 01 00 00')
CONFIG = struct.pack('<BBH5B', 9, 2, 9+len(VC)+len(UNIT), 1, 1, 0, 0x80, 50)+VC+UNIT
DEV = bytes.fromhex('12 01 00 02 ef 02 01 40 da 0b 01 39 09 04 01 02 03 01')


class FakeSocket:
    def __init__(self, pid=0x3901):
        self.pid = pid
        self.closed = False
        self.reads = []
        self.buffer = b''

    def __enter__(self):
        return self

    def __exit__(self,*args):
        self.closed = True

    def recv(self, n):
        n = min(7,n)
        chunk, self.buffer = self.buffer[:n],self.buffer[n:]
        return chunk

    def settimeout(self, value):
        self.timeout = value

    def sendall(self, message):
        if len(message) == 40:
            assert message == struct.pack('!HHI32s',0x111,0x8003,0,b'1-1')
            self.buffer = struct.pack('!HHI256x32sIIIHH8x',0x111,3,0,b'1-1',1,2,3,0xbda,self.pid)
            return
        cmd,seq,dev,direction,ep,flags,length,start,packets,interval,setup = struct.unpack('!10I8s',message)
        assert (cmd,dev,direction,ep)==(1,65538,1,0)
        kind,request,value,index,size = struct.unpack('<BBHHH',setup)
        assert size == length
        if (kind,request)==(128,6):
            data = {256:DEV,512:CONFIG}[value][:size]
        else:
            self.reads.append(setup.hex())
            data = bytes([{'c11900018a030100':1,'c11902018a030100':4,
                           'c11903018a030100':90,'c11900018a010100':1}[setup.hex()]])
        self.buffer = struct.pack('!II12xiI20x',3,seq,0,len(data))+data


class WindowsControlTests(unittest.TestCase):
    def test_extension_mask(self):
        self.assertEqual(extensions(CONFIG),[dict(unit=4, guid=str(XU), controls=2,
                                                 selectors=[10,11], bitmap='0006')])
        with self.assertRaises(ValueError):
            extensions(CONFIG[:-1])
        with self.assertRaises(ValueError):
            Windows.property(None, None, 3, 10, 2, 4)

    def test_local_client(self):
        sock = FakeSocket()
        with patch('tiny1b.windows_readback.socket.create_connection',return_value=sock) as connect:
            report = readback('1-1')
        connect.assert_called_once_with(('127.0.0.1',3240),timeout=8)
        self.assertEqual(len(sock.reads),8)
        self.assertTrue(sock.closed)
        self.assertTrue(report['consistent_and_plausible'])
        output = json.dumps(report)
        suffix = '\r\nUSB/IP cleanup verified: not shared.\r\n'
        self.assertIn('90 秒',readback_summary(output+suffix))
        with self.assertRaises(ValueError):
            readback_summary(output)
        report['samples'][1]['minimum_raw'] = 5
        with self.assertRaises(ValueError):
            readback_summary(json.dumps(report)+suffix)

    def test_reject_wrong_target_and_writes(self):
        sock = FakeSocket(0x5840)
        with self.assertRaises(RuntimeError):
            Loopback(sock,'1-1')
        self.assertFalse(sock.reads)
        ep = Loopback(FakeSocket(),'1-1')
        with self.assertRaises(PermissionError):
            ep.ctrl_transfer(0x41,0x20,0,0x345,b'',1000)
        with self.assertRaises(PermissionError):
            ep.ctrl_transfer(0xc1,0x19,3,0x38a,1,1000)
        with self.assertRaises(PermissionError):
            ep.probe('unknown_probe')
        self.assertFalse(ep.sock.reads)

    def test_readonly_probes_and_short_read_drain(self):
        class ProbeSocket(FakeSocket):
            def __init__(self):
                super().__init__()
                self.replies = {}

            def sendall(self, message):
                if len(message) == 40:
                    super().sendall(message)
                    return
                cmd,seq,dev,direction,ep,flags,length,start,packets,interval,setup = struct.unpack('!10I8s',message)
                kind,request,value,index,size = struct.unpack('<BBHHH',setup)
                if (kind,request) == (128,6):
                    super().sendall(message)
                    return
                assert (kind,request) == (0xc1,0x19)
                self.reads.append((value,index,size))
                reply = self.replies.get((value,index,size))
                if reply is None:
                    data = bytes(range(size))
                    status = 0
                else:
                    status, data = reply
                self.buffer = struct.pack('!II12xiI20x',3,seq,status,len(data))+data

        sock = ProbeSocket()
        # Simulate a STALL returning partial bytes; _read must drain them.
        sock.replies[READONLY_PROBES['shutter_vtemp_thd_probe']] = (-32, b'\xaa')
        ep = Loopback(sock,'1-1')
        with self.assertRaises(IOError):
            ep.probe('shutter_vtemp_thd_probe')
        self.assertEqual(sock.buffer, b'')

        # Ensure probe_readonly checks profile, collects SAMPLES + READONLY_PROBES,
        # and keeps running when a speculative probe fails.
        sock2 = ProbeSocket()
        sock2.replies[READONLY_PROBES['shutter_vtemp_thd_probe']] = (-32, b'\x00')
        sock2.replies[(0x0100,0x038a,1)] = (0, b'\x01')
        sock2.replies[(0x0102,0x038a,1)] = (0, b'\x04')
        sock2.replies[(0x0103,0x038a,1)] = (0, b'\x5a')
        sock2.replies[(0x0100,0x018a,1)] = (0, b'\x01')
        sock2.replies[READONLY_PROBES['sensor_vtemp']] = (0, struct.pack('<H', 0x1234))
        ep2 = Loopback(sock2,'1-1')
        ep2.checked_profile = lambda: dict(auto_raw=1,minimum_raw=4,maximum_raw=90,gain_raw=1)
        report = {}
        probe_readonly(ep2, report)
        self.assertEqual(len(report['samples']), len(SAMPLES))
        self.assertEqual(len(report['probes']), len(READONLY_PROBES))
        self.assertEqual(report['probes']['sensor_vtemp']['u16_le'], 0x1234)
        self.assertIn('error', report['probes']['shutter_vtemp_thd_probe'])
        self.assertEqual(sock2.buffer, b'')
        # 0x0682 locks up the 0409 bridge and must never be present in READONLY_PROBES.
        for val, idx, length in READONLY_PROBES.values():
            self.assertNotEqual(idx, 0x0682)

        from tempfile import TemporaryDirectory
        from pathlib import Path
        from tiny1b.inspection import save_calibration_backup
        with TemporaryDirectory() as tmp:
            out_dir, manifest = save_calibration_backup(
                dict(usb_revision='0409', kt=b'\x01\x02\x00\x00', nuct=b'\x10\x20\x30\x40'), tmp
            )
            self.assertTrue((out_dir / 'kt_table.bin').exists())
            self.assertTrue((out_dir / 'nuct_table.bin').exists())
            self.assertFalse(manifest['restorable'])
            self.assertEqual(manifest['kt']['nonzero_u16'], 1)
            self.assertEqual(manifest['nuct']['nonzero_u16'], 2)

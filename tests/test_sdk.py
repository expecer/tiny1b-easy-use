"""SDK tests. No real USB, UAC or FFmpeg processes."""
import io
import tempfile
import threading
import unittest
from unittest.mock import patch,Mock
from contextlib import nullcontext

import numpy as np
import tiny1b as sdk
from tiny1b.experimental import ControlSession,Command,read_profile,run_gain_check
from tiny1b.native_stream import TESTED_PROFILE


def packet():
    plane=np.full((sdk.HEIGHT,sdk.WIDTH),4800,dtype='<u2')
    plane[3,7],plane[191,255]=4600,5200
    return bytes(plane.nbytes)+plane.tobytes()


class SDKTest(unittest.TestCase):
    def test_coordinates_and_buffers(self):
        b=bytearray(packet())
        f=sdk.decode_frame(b,100)
        b[-1]=0
        self.assertEqual(f.yuy2.shape,(192,256,2))
        self.assertEqual(f.raw.shape,(192,256))
        self.assertFalse(f.raw.flags.writeable)
        self.assertEqual(f.raw[191,255],5200)
        self.assertAlmostEqual(f.at(7,3),14.35)
        self.assertAlmostEqual(f.celsius[191,255],51.85,places=4)
        lo,hi=f.extrema()
        self.assertEqual((lo.x,lo.y,hi.x,hi.y),(7,3,255,191))
        with self.assertRaises(IndexError):
            f.at(-1,0)
        with self.assertRaises(ValueError):
            sdk.decode_frame(packet()[:-1],0)
        with self.assertRaises(ValueError):
            sdk.decode_frame(packet(),99,f)

    def test_flags(self):
        a=sdk.decode_frame(packet(),0)
        b=sdk.decode_frame(packet(),1,a)
        c=sdk.decode_frame(b'1'+packet()[1:],2,b)
        d=sdk.decode_frame(bytes(sdk.FRAME_BYTES),3,c)
        e=sdk.decode_frame(packet(),150000004,d)
        self.assertEqual([i.status.name for i in (a,b,c,d,e)],
                         ['NORMAL','REPEAT','TEMP_REPEAT','FLAT','GAP'])
        for i in (b,c,d):
            with self.assertRaises(ValueError):
                i.at(20,0)

    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            with sdk.Recorder(folder=tmp) as rec:
                rec.write(sdk.decode_frame(packet(),111))
                rec.write(sdk.decode_frame(packet(),12345678912345))
                with self.assertRaises(ValueError):
                    rec.add(1,packet())
            frames=list(sdk.Sequence(rec.path))
            self.assertEqual(frames[1].timestamp_ns,12345678912345)
            self.assertEqual(frames[0].data,packet())
            self.assertFalse(frames[1].fresh)
            rec.path.with_suffix('.csv').write_text('frame,arrival_ns\n0,20\n1,2\n')
            with self.assertRaises(ValueError):
                sdk.Sequence(rec.path)

    @patch('tiny1b.camera._uvc.open_stream')
    def test_camera(self,open_stream):
        proc=open_stream.return_value
        proc.stdout=io.BytesIO(packet()*2)
        proc.poll.return_value=None
        with sdk.Camera() as camera:
            self.assertTrue(next(camera).fresh)
            self.assertFalse(next(camera).fresh)
            with self.assertRaises(OSError):
                next(camera)
        proc.terminate.assert_called()
        self.assertTrue(proc.stdout.closed)

    @patch('tiny1b.camera._uvc.open_stream')
    def test_no_frame_timeout(self,open_stream):
        proc=open_stream.return_value
        signal=threading.Event()
        proc.stdout.read.side_effect=lambda n: signal.wait(2) and b''
        proc.poll.return_value=None
        proc.terminate.side_effect=signal.set
        with sdk.Camera(timeout=.05) as camera:
            with self.assertRaises(TimeoutError):
                next(camera)

    @patch('tiny1b.native_stream.temporary_binding')
    def test_opt_in(self,bind):
        for op in (read_profile,ControlSession,run_gain_check):
            with self.assertRaises(PermissionError):
                op()
        with self.assertRaises(PermissionError):
            run_gain_check(temporary_share=True)
        bind.assert_not_called()

    def test_control_loop(self):
        session=ControlSession(temporary_share=True)
        self.assertFalse(session.request(Command.SHUTTER))
        events=[]
        def frames(bus,take,notify,stop):
            notify('ready',TESTED_PROFILE)
            self.assertEqual(take(),'read')
            yield 1,packet()
            self.fail()
        def on_event(key,state):
            events.append(key)
            if key=='ready':
                self.assertTrue(session.request(Command.READ))
                self.assertFalse(session.request(Command.SHUTTER))
        with patch('tiny1b.native_stream.temporary_binding',return_value=nullcontext('1-1')), \
             patch('tiny1b.native_stream.live_frames',frames):
            session.run(lambda frame:session.stop(),on_event)
        self.assertEqual(events,['ready','cleanup','unshared'])
        with self.assertRaises(RuntimeError):
            session.run(print)

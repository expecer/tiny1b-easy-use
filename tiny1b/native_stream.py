"""Windows USB/IP fallback transport for Tiny1-B (0BDA:3901).

Uses a single local USB/IP owner (127.0.0.1:3240 via usbipd-win) for both
UVC bulk video streaming and bounded EP0 vendor commands. Also defines the
shared UVC descriptor check, packet ``Assembler``, and command allowlist
reused by ``tiny1b.libusbk_stream``.
"""
from dataclasses import asdict
import os
import subprocess
import re
from pathlib import Path
import socket
import struct
import time
from contextlib import contextmanager

from .frames import FRAME
from .tiny1b_control import Tiny1BControl
from .windows_readback import Loopback, receive
from .settings import Intervals, VTempThreshold, WorkingSettings

INTERVAL = 400000  # 100 ns units
ACTIONS = {'shutter': (0x345, b''), 'high': (0x142, b'\0'), 'low': (0x143, b'\0')}
TESTED_PROFILE = dict(auto_raw=1,minimum_raw=4,maximum_raw=90,gain_raw=1)


@contextmanager
def open_native(busid, *, actions=False):
    with socket.create_connection(('127.0.0.1',3240),timeout=8) as sock:
        dev=NativeStream(sock,busid,actions=actions)
        try:
            yield dev
        finally:
            dev.stop_stream()


def check_video_layout(config):
    p = 0
    vs = yuy2 = bulk = frame = False
    while p < len(config):
        n = config[p]
        if n < 2 or p+n > len(config):
            raise ValueError('Invalid descriptor length')
        d = config[p:p+n]
        if d[1] == 4:
            vs = d[2:4] == b'\x01\x00' and d[5:7] == b'\x0e\x02'
            yuy2 = False
        if vs and d[1] == 5 and d[2:6] == b'\x81\x02\x00\x02':
            bulk = True
        if vs and d[1:3] == b'\x24\x04':
            yuy2 = d[3] == 1 and d[5:9] == b'YUY2'
        if vs and yuy2 and d[1:4] == b'\x24\x05\x04' and n >= 30:
            frame = (struct.unpack_from('<HH', d, 5) == (256,384)
                     and struct.unpack_from('<I', d, 17)[0] == FRAME
                     and struct.unpack_from('<I', d, 21)[0] == INTERVAL)
        p += n
    if not (bulk and frame and config[5] == 1):
        raise ValueError('Expected Tiny1-B YUY2 256x384 bulk endpoint 81')


class Assembler:
    """Accept only complete, error-free UVC frames. No stitching across FID changes."""
    def __init__(self):
        self.buffer = bytearray()
        self.fid = None
        self.bad = False
        self.drops = 0

    def feed(self, packet):
        if not packet:
            return
        if len(packet) < 2 or not 2 <= packet[0] <= len(packet):
            self.bad = True
            return
        flags = packet[1]
        fid = flags & 1
        prior = None
        if self.fid != fid:
            if self.fid is not None:
                prior = self.finish()
            self.fid = fid
        if flags & 0x40 or len(self.buffer)+len(packet)-packet[0] > FRAME:
            self.bad = True
        if not self.bad:
            self.buffer.extend(packet[packet[0]:])
        if flags & 2:
            return self.finish() or prior
        return prior

    def finish(self):
        output = None
        if not self.bad and len(self.buffer) == FRAME:
            output = bytes(self.buffer)
        else:
            self.drops += 1
        self.buffer.clear()
        self.bad = False
        self.fid = None
        return output


class NativeStream(Loopback):
    """Serialize control requests at frame boundaries on the capture thread."""
    def __init__(self, sock, busid, *, actions=False):
        super().__init__(sock,busid)
        check_video_layout(self.configuration)
        self.actions = actions
        self.control = Tiny1BControl(self)
        self.assembler = Assembler()
        self.capacity = 0
        self.frame_count = 0
        self.error = False

    def _exchange(self, ep, size, incoming, setup=bytes(8), data=b''):
        if self.error:
            raise RuntimeError('Transport failed, session must end')
        self.seq += 1
        self.error = True
        self.sock.sendall(struct.pack('!10I8s',1,self.seq,self.device,int(incoming),ep,
                                      0,size,0,0xffffffff,0,setup)+data)
        cmd,seq,status,n = struct.unpack_from('!II12xiI',receive(self.sock,48))
        # A completed bulk timeout carries no data. The socket is still
        # aligned for EP0 cleanup. Never assume this for a socket timeout.
        if ep == 1 and incoming and (cmd,seq,status,n) == (3,self.seq,-62,0):
            self.error = False
            raise TimeoutError('Bulk IN completed with status=-62, no video data')
        if cmd != 3 or seq != self.seq or status or n > size or (not incoming and n != size):
            raise IOError(f'USB seq={seq}/{self.seq} ep={ep} setup={setup.hex()} status={status} length={n}/{size}')
        result = receive(self.sock,n) if incoming else b''
        self.error = False
        return result

    def _uvc(self, key, data=b''):
        # Fixed configuration and VS_PROBE / VS_COMMIT only. Never write calibration.
        if self.capacity:
            raise RuntimeError('Already streaming')
        if key == 'config':
            setup = bytes.fromhex('0009010000000000')
        elif key in ('probe', 'commit') and len(data) == 26:
            setup = struct.pack('<BBHHH',0x21,1,0x100 if key=='probe' else 0x200,1,26)
        elif key == 'current' and not data:
            setup = bytes.fromhex('a181000101001a00')
            return self._exchange(0,26,True,setup)
        else:
            raise ValueError('Invalid UVC negotiation')
        self._exchange(0,len(data),False,setup,data)

    def start(self):
        if self.capacity:
            raise RuntimeError('Stream already started')
        self.sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        self.sock.settimeout(5)
        self._uvc('config')
        self._uvc('probe',struct.pack('<HBBI18x',1,1,4,INTERVAL))
        probe = self._uvc('current')
        if len(probe)!=26 or struct.unpack_from('<BBI',probe,2)!=(1,4,INTERVAL):
            raise IOError('Unexpected negotiated format: '+probe.hex())
        frame, payload = struct.unpack_from('<II',probe,18)
        if frame != FRAME or not 512 <= payload <= 262144:
            raise IOError('Invalid frame/payload: '+probe.hex())
        self._uvc('commit',probe)
        self.assembler = Assembler()
        self.capacity = payload
        return probe.hex()

    def frames(self):
        if not self.capacity:
            raise RuntimeError('Stream not negotiated')
        self.sock.settimeout(8)
        count = 0
        deadline = time.monotonic()+10
        sample = []
        while True:
            packet = self._exchange(1,self.capacity,True)
            count += 1
            if len(sample)<4:
                sample.append((len(packet),packet[:2].hex()))
            frame = self.assembler.feed(packet)
            if frame:
                self.frame_count += 1
                yield time.perf_counter_ns(),frame
                self.sock.settimeout(9)
                deadline = time.monotonic()+10
            if time.monotonic()>deadline:
                raise IOError(f'No complete frame. packets={count} first headers={sample} dropped={self.assembler.drops}')

    def stop_stream(self):
        if self.capacity and not self.error:
            self.capacity=0
            self.sock.settimeout(3)
            # Match uvc_video_stop_streaming for a bulk IN endpoint.
            # USB standard CLEAR_FEATURE(ENDPOINT_HALT) for EP 0x81 only.
            self._exchange(0,0,False,bytes.fromhex('02 01 00 00 81 00 00 00'))

    def profile(self):
        if self.error:
            raise RuntimeError('Transport unavailable')
        self.error = True
        result = dict(asdict(self.control.read_shutter()),gain_raw=self.control.read_gain_raw())
        self.error = False
        if (result['auto_raw'] not in (0,1) or result['gain_raw'] not in (0,1)
                or not 0 < result['minimum_raw'] <= result['maximum_raw'] < 255):
            raise RuntimeError('Unknown sensor profile')
        return result

    def action(self, name):
        if not self.actions or not self.frame_count or self.bcd != '0409' or name not in ACTIONS:
            raise PermissionError('Only verified controls on the live target are allowed')
        profile = self.profile()
        if name != 'shutter' and profile['gain_raw'] == int(name=='high'):
            raise RuntimeError('Already at requested gain')
        if self.profile()!=profile:
            raise RuntimeError('Unstable control readback')
        index,payload = ACTIONS[name]
        setup = struct.pack('<BBHHH',0x41,0x20,0,index,len(payload))
        self._exchange(0,len(payload),False,setup,payload)
        return profile

    def checked_profile(self):
        state = self.profile()
        if state != self.profile():
            raise RuntimeError('Unstable control readback')
        return state

    def set_shutter_field(self, name, value):
        fields = {'auto_raw':0x0100, 'vtemp_thd_raw':0x0101, 'minimum_raw':0x0102, 'maximum_raw':0x0103}
        if (not self.actions or not self.frame_count or self.bcd != '0409'
                or name not in fields or type(value) is not int
                or not (value in (0,1) if name == 'auto_raw' else 1 <= value < 255)):
            raise PermissionError('Invalid working setting or target')
        setup = struct.pack('<BBHHH',0x41,0x20,fields[name],0x03c4,1)
        self._exchange(0,1,False,setup,bytes([value]))
        time.sleep(.1)

    def read_vtemp(self):
        """Read internal detector VTemp raw count (0x0181/0x0200, 2B)."""
        if self.error or self.bcd != '0409':
            raise RuntimeError('Transport unavailable')
        data = self._read(0xc1, 0x19, 0x0200, 0x0181, 2)
        return struct.unpack('<H', data)[0]

    def read_vtemp_thd(self):
        """Read auto-shutter VTemp drift threshold via hidden getter (0x038a/0x0101, 1B)."""
        if self.error or self.bcd != '0409':
            raise RuntimeError('Transport unavailable')
        data = self._read(0xc1, 0x19, 0x0101, 0x038a, 1)
        return data[0]

    def read_env(self):
        """Read module environment parameters (0x068f). Never sends 0x0682."""
        if self.error or self.bcd != '0409':
            raise RuntimeError('Transport unavailable')
        ems = self._read(0xc1, 0x19, 0x0100, 0x068f, 1)[0]
        tau = self._read(0xc1, 0x19, 0x0101, 0x068f, 1)[0]
        ta = struct.unpack('<H', self._read(0xc1, 0x19, 0x0202, 0x068f, 2))[0]
        tu = struct.unpack('<H', self._read(0xc1, 0x19, 0x0203, 0x068f, 2))[0]
        return dict(ems_raw=ems, tau_raw=tau, ta_k=ta, tu_k=tu)

    def read_overheat(self):
        """Read overheat protection parameters (0x0a8c)."""
        if self.error or self.bcd != '0409':
            raise RuntimeError('Transport unavailable')
        en = self._read(0xc1, 0x19, 0x0103, 0x0a8c, 1)[0]
        thd = struct.unpack('<H', self._read(0xc1, 0x19, 0x0200, 0x0a8c, 2))[0]
        cnt = struct.unpack('<I', self._read(0xc1, 0x19, 0x0401, 0x0a8c, 4))[0]
        close = struct.unpack('<H', self._read(0xc1, 0x19, 0x0202, 0x0a8c, 2))[0]
        return dict(enabled=en, threshold=thd, count=cnt, closed_time=close)

    def read_calibration_tables(self, *, kt_max=4096, nuct_max=32768):
        """Strictly read-only dump of factory KT (0xC220) and NUC_T (0xC320) tables."""
        if self.error or self.bcd != '0409':
            raise RuntimeError('Transport unavailable')

        def _dump(cmd_hi, limit):
            buf = bytearray()
            index = (cmd_hi << 8) | 32
            for addr in range(0, limit, 32):
                buf.extend(self._read(0xc1, 0x19, addr, index, 32))
            # Trim trailing zero padding to u16 alignment.
            end = len(buf)
            while end >= 2 and buf[end - 2] == 0 and buf[end - 1] == 0:
                end -= 2
            return bytes(buf[:end])

        return dict(
            usb_revision=self.bcd,
            kt=_dump(0xc2, kt_max),
            nuct=_dump(0xc3, nuct_max),
        )

    @contextmanager
    def suspend_auto(self):
        """One live session only. Do not change intervals or save settings."""
        if not self.actions or not self.frame_count or not self.capacity or self.bcd != '0409':
            raise PermissionError('A verified live stream is required')
        initial = self.checked_profile()
        if initial != TESTED_PROFILE:
            raise RuntimeError('机芯参数与已验证的高增益配置不同，未暂停自动校正')
        setup = struct.pack('<BBHHH',0x41,0x20,0x0100,0x03c4,1)
        try:
            self._exchange(0,1,False,setup,b'\x00')
            time.sleep(.1)
            off = self.checked_profile()
            if off != dict(initial,auto_raw=0):
                raise RuntimeError('Auto off not confirmed')
            yield off
        finally:
            try:
                if self.error:
                    raise IOError('Lost transport')
                self._exchange(0,1,False,setup,b'\x01')
                time.sleep(.1)
                if self.checked_profile() != initial:
                    raise IOError('Unexpected shutter profile')
            except Exception as exc:
                raise RuntimeError('未确认自动快门恢复，请复查机芯设置') from exc

ROOT = Path(__file__).resolve().parent
FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


@contextmanager
def temporary_binding():
    """The PowerShell supervisor owns the mutex, UAC request and cleanup."""
    ps = Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
    with subprocess.Popen([str(ps),'-NoProfile','-NonInteractive','-WindowStyle','Hidden',
                           '-File',str(ROOT/'windows_readback.ps1'),'-TemporaryShare','-Mode','session'],
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                          creationflags=FLAGS) as proc:
        ready = proc.stdout.readline().strip()
        if not re.fullmatch(rb'READY \d{1,5}-\d{1,5}',ready):
            msg=proc.communicate()[0]
            raise RuntimeError('未接管相机。请检查授权、设备占用和共享状态。 '+
                               (ready+msg).decode(errors='replace')[:280])
        primary_error = None
        try:
            yield ready.split()[1].decode('ascii')
        except Exception as exc:
            primary_error = str(exc)
            raise
        finally:
            output = proc.communicate(input=b'close\n')[0]
            if proc.returncode or b'USB/IP cleanup verified: not shared.' not in output:
                raise RuntimeError(((primary_error+'。') if primary_error else '')+
                                   '请检查 usbipd list 及相机是否重新识别，未确认设备恢复。 '+
                                   output.decode(errors='replace')[:250])


def timed_preview(dev, stream, get_command, notify, stopped):
    """Borrow the same iterator. Unwind before the socket is closed."""
    with dev.suspend_auto() as state:
        end = time.monotonic()+60
        remaining = 60
        notify('paused',dict(state,seconds=remaining))
        for stamp,data in stream:
            if stopped():
                return
            yield stamp,data
            if stopped() or get_command() == 'resume':
                break
            left = end-time.monotonic()
            if left <= 0:
                break
            seconds = int(left)+1
            if seconds != remaining:
                remaining = seconds
                notify('paused',dict(state,seconds=remaining))


def live_frames(busid, get_command, notify, stopped):
    """All control requests run between frames. No automatic re-import."""
    if stopped():
        return
    with open_native(busid, actions=True) as dev:
        profile=dev.profile()
        if profile != dev.profile():
            raise RuntimeError('两次读数不一致。')
        settings=WorkingSettings(dev,profile)
        try:
            dev.start()
            notify('opening',dict(profile,usb_revision=dev.bcd))
            yield from _capture(dev,settings,get_command,notify,stopped)
        finally:
            settings.restore()


def _safe_call(dev, name):
    fn = getattr(dev, name, None)
    if not callable(fn):
        return None
    try:
        val = fn()
        return val if isinstance(val, (int, dict)) else None
    except Exception:
        return None


def _ready_payload(dev, settings):
    data = settings.snapshot_dict() if hasattr(settings, 'snapshot_dict') else dict(settings.current)
    vtemp = _safe_call(dev, 'read_vtemp')
    if vtemp is not None:
        data['vtemp_raw'] = vtemp
    env = _safe_call(dev, 'read_env')
    if env is not None:
        data['env'] = env
    overheat = _safe_call(dev, 'read_overheat')
    if overheat is not None:
        data['overheat'] = overheat
    return data


def _capture(dev,settings,get_command,notify,stopped, *, on_settings=None):
    last_telemetry = 0.0
    while not stopped():
        previous=None
        stable=0
        ready=False
        changed_at=time.monotonic()
        stream = iter(dev.frames())
        for timestamp,data in stream:
            if stopped():
                return
            yield timestamp,data
            if stopped():
                return
            plane=memoryview(data)[FRAME//2:].cast('H')
            fresh=(previous is None or memoryview(data)[FRAME//2:] != memoryview(previous)[FRAME//2:]) and min(plane)!=max(plane)
            previous=data
            if fresh:
                stable+=1
                changed_at=time.monotonic()
                if stable>=12 and not ready:
                    if settings is None:
                        initial = dev.checked_profile()
                        vthd = _safe_call(dev, 'read_vtemp_thd')
                        if vthd is not None and vthd != _safe_call(dev, 'read_vtemp_thd'):
                            vthd = None
                        settings = WorkingSettings(dev, initial, initial_vtemp_thd=vthd)
                        if on_settings is not None:
                            on_settings(settings)
                    else:
                        settings.check()
                    notify('ready', _ready_payload(dev, settings))
                    last_telemetry = time.monotonic()
                    ready=True
            elif time.monotonic()-changed_at>12:
                raise RuntimeError('未得到持续更新的测温数据。')
            if not fresh or not ready:
                continue
            command=get_command()
            if command=='read':
                settings.check()
                notify('ready', _ready_payload(dev, settings))
                last_telemetry = time.monotonic()
            elif command=='inspect':
                from .inspection import snapshot, inspect_device
                report=snapshot()
                inspect_device(dev,report)
                settings.check()
                notify('samples',report)
                notify('ready', _ready_payload(dev, settings))
            elif command=='backup_tables':
                tables = dev.read_calibration_tables()
                tables['profile'] = settings.snapshot_dict()
                tables['env'] = _safe_call(dev, 'read_env')
                tables['vtemp_raw'] = _safe_call(dev, 'read_vtemp')
                settings.check()
                notify('tables', tables)
                notify('ready', _ready_payload(dev, settings))
            elif command in ('auto_on','auto_off'):
                settings.field('auto_raw',int(command=='auto_on'))
                notify('ready', _ready_payload(dev, settings))
            elif isinstance(command,Intervals):
                settings.intervals(command.minimum,command.maximum)
                notify('ready', _ready_payload(dev, settings))
            elif isinstance(command,VTempThreshold):
                settings.vtemp_thd(command.value)
                notify('ready', _ready_payload(dev, settings))
            elif command in ('high','low'):
                notify('switching',settings.current)
                settings.gain(int(command=='high'))
                notify('restarting',settings.current)
                break
            elif command=='shutter':
                prior=dev.action('shutter')
                notify('sent',prior)
                stable=0
                ready=False
            elif command=='pause_auto':
                yield from timed_preview(dev,stream,get_command,notify,stopped)
                if stopped():
                    return
                notify('restored',dev.checked_profile())
                previous=None
                changed_at=time.monotonic()
                stable=0
                ready=False
            elif command=='resume':
                # The timer may have expired just as the user clicked resume.
                notify('ready',dev.checked_profile())
            elif command:
                raise PermissionError('Unknown command')
            elif time.monotonic() - last_telemetry >= 2.5:
                vtemp = _safe_call(dev, 'read_vtemp')
                if vtemp is not None:
                    notify('telemetry', {'vtemp_raw': vtemp})
                last_telemetry = time.monotonic()
        else:
            return

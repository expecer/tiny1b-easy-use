"""Native Windows libusbK backend for Tiny1-B (0BDA:3901, bcdDevice 0409).

Provides zero-UAC, single-connection access to both UVC bulk streaming
(EP 0x81, 256×384 YUY2 dual-plane frames) and EP0 vendor control requests
(bmRequestType 0xC1/0x41 with command bytes encoded in wIndex).

Important firmware quirks:
- WinUSB overwrites the low byte of wIndex on interface-recipient requests,
  breaking Tiny1-B vendor commands; install libusbK instead (see docs/LIBUSBK_GUIDE.md).
- On cold boot before streaming starts, several registers read back 0.
  Always start video streaming and wait for a non-flat frame before reading
  parameters or dumping factory tables.
- Never send wIndex=0x0682 (tpd_nuc_t_param_get): it returns USB STALL (-32)
  and locks up the 0409 bridge until physically replugged.
"""
from contextlib import contextmanager
import ctypes as C
from dataclasses import asdict
import struct
import sys
import time

from .diagnostics import exclusive
from .frames import FRAME
from .native_stream import ACTIONS, Assembler, INTERVAL, TESTED_PROFILE, _capture, check_video_layout
from .tiny1b_control import Tiny1BControl
from .windows_readback import READONLY_PROBES, SAMPLES
from .windows_xu import XU, extensions

VID = 0x0BDA
PID = 0x3901
PIPE_TRANSFER_TIMEOUT = 0x03

if sys.platform == 'win32':
    class _KLST_DEV_COMMON_INFO(C.Structure):
        _fields_ = [
            ('Vid', C.c_int),
            ('Pid', C.c_int),
            ('MI', C.c_int),
            ('InstanceID', C.c_char * 256),
        ]

    class _KLST_DEVINFO(C.Structure):
        _fields_ = [
            ('Common', _KLST_DEV_COMMON_INFO),
            ('DriverID', C.c_int),
            ('DeviceInterfaceGUID', C.c_char * 256),
            ('DeviceID', C.c_char * 256),
            ('ClassGUID', C.c_char * 256),
            ('Mfg', C.c_char * 256),
            ('DeviceDesc', C.c_char * 256),
            ('Service', C.c_char * 256),
            ('SymbolicLink', C.c_char * 256),
            ('DevicePath', C.c_char * 256),
            ('LUsb0FilterIndex', C.c_int),
            ('Connected', C.c_int),
            ('SyncFlags', C.c_int),
            ('BusNumber', C.c_int),
            ('DeviceAddress', C.c_int),
            ('SerialNumber', C.c_char * 256),
        ]

    class _WINUSB_SETUP_PACKET(C.Structure):
        _pack_ = 1
        _fields_ = [
            ('RequestType', C.c_ubyte),
            ('Request', C.c_ubyte),
            ('Value', C.c_ushort),
            ('Index', C.c_ushort),
            ('Length', C.c_ushort),
        ]

_LIB = None


def _load_lib():
    global _LIB
    if sys.platform != 'win32':
        return None
    if _LIB is not None:
        return _LIB
    try:
        lib = C.WinDLL('libusbK.dll')
    except OSError:
        return None
    lib.LstK_Init.argtypes = [C.POINTER(C.c_void_p), C.c_uint]
    lib.LstK_Init.restype = C.c_int
    lib.LstK_Free.argtypes = [C.c_void_p]
    lib.LstK_FindByVidPid.argtypes = [
        C.c_void_p, C.c_int, C.c_int, C.POINTER(C.POINTER(_KLST_DEVINFO))
    ]
    lib.LstK_FindByVidPid.restype = C.c_int
    lib.UsbK_Init.argtypes = [C.POINTER(C.c_void_p), C.POINTER(_KLST_DEVINFO)]
    lib.UsbK_Init.restype = C.c_int
    lib.UsbK_Free.argtypes = [C.c_void_p]
    lib.UsbK_ControlTransfer.argtypes = [
        C.c_void_p, _WINUSB_SETUP_PACKET, C.c_void_p, C.c_uint, C.POINTER(C.c_uint), C.c_void_p
    ]
    lib.UsbK_ControlTransfer.restype = C.c_int
    lib.UsbK_ClaimInterface.argtypes = [C.c_void_p, C.c_ubyte, C.c_int]
    lib.UsbK_ClaimInterface.restype = C.c_int
    lib.UsbK_ReleaseInterface.argtypes = [C.c_void_p, C.c_ubyte, C.c_int]
    lib.UsbK_ReleaseInterface.restype = C.c_int
    lib.UsbK_SetPipePolicy.argtypes = [C.c_void_p, C.c_ubyte, C.c_uint, C.c_uint, C.c_void_p]
    lib.UsbK_SetPipePolicy.restype = C.c_int
    lib.UsbK_ReadPipe.argtypes = [
        C.c_void_p, C.c_ubyte, C.c_void_p, C.c_uint, C.POINTER(C.c_uint), C.c_void_p
    ]
    lib.UsbK_ReadPipe.restype = C.c_int
    if hasattr(lib, 'UsbK_SetConfiguration'):
        lib.UsbK_SetConfiguration.argtypes = [C.c_void_p, C.c_ubyte]
        lib.UsbK_SetConfiguration.restype = C.c_int
    if hasattr(lib, 'UsbK_AbortPipe'):
        lib.UsbK_AbortPipe.argtypes = [C.c_void_p, C.c_ubyte]
        lib.UsbK_AbortPipe.restype = C.c_int
    if hasattr(lib, 'UsbK_ResetPipe'):
        lib.UsbK_ResetPipe.argtypes = [C.c_void_p, C.c_ubyte]
        lib.UsbK_ResetPipe.restype = C.c_int
    _LIB = lib
    return lib


def is_libusbk_available():
    """Return True if libusbK.dll can see a connected 0BDA:3901 without opening it."""
    lib = _load_lib()
    if lib is None:
        return False
    lst = C.c_void_p()
    if not lib.LstK_Init(C.byref(lst), 0):
        return False
    try:
        info = C.POINTER(_KLST_DEVINFO)()
        return bool(lib.LstK_FindByVidPid(lst, VID, PID, C.byref(info)))
    finally:
        lib.LstK_Free(lst)


def is_libusbk_driver_configured():
    """Return True if Tiny1-B (0BDA:3901) is bound to libusbK even while briefly re-enumerating."""
    lib = _load_lib()
    if lib is None:
        return False
    # KLST_FLAG_INCLUDE_DISCONNECT = 1
    lst = C.c_void_p()
    if not lib.LstK_Init(C.byref(lst), 1):
        return False
    try:
        info = C.POINTER(_KLST_DEVINFO)()
        return bool(lib.LstK_FindByVidPid(lst, VID, PID, C.byref(info)))
    finally:
        lib.LstK_Free(lst)


class LibusbKStream:
    """Direct libusbK transport exposing the same interface as NativeStream."""
    idVendor = VID
    idProduct = PID

    def __init__(self, *, actions=False):
        lib = _load_lib()
        if lib is None:
            raise RuntimeError('未找到 libusbK.dll，请确认已为 Tiny1-B 安装 libusbK 驱动。')
        self._lib = lib
        self._lst = C.c_void_p()
        self._handle = C.c_void_p()
        self._claimed = False
        last_err = None
        for attempt in range(6):
            lst = C.c_void_p()
            if not lib.LstK_Init(C.byref(lst), 0):
                last_err = f'libusbK 初始化失败 (err={C.GetLastError()})'
            else:
                info = C.POINTER(_KLST_DEVINFO)()
                if not lib.LstK_FindByVidPid(lst, VID, PID, C.byref(info)):
                    lib.LstK_Free(lst)
                    last_err = 'libusbK 未找到 Tiny1-B (0BDA:3901)，请确认相机已插紧或等待初始化完成。'
                else:
                    handle = C.c_void_p()
                    if lib.UsbK_Init(C.byref(handle), info):
                        self._lst = lst
                        self._handle = handle
                        last_err = None
                        break
                    last_err = f'libusbK 打开设备失败 (err={C.GetLastError()})'
                    lib.LstK_Free(lst)
            if attempt < 5:
                time.sleep(0.35)
        if last_err is not None:
            self.close()
            raise RuntimeError(last_err)

        self.actions = actions
        self.error = False
        self.capacity = 0
        self.frame_count = 0
        self.assembler = Assembler()
        self.control = Tiny1BControl(self)
        try:
            desc = self._descriptor(1, 18)
            if desc[:2] != b'\x12\x01' or struct.unpack_from('<HH', desc, 8) != (VID, PID):
                raise RuntimeError('Unexpected USB identity')
            size = struct.unpack_from('<H', self._descriptor(2, 9), 2)[0]
            if not 9 <= size <= 4096:
                raise RuntimeError('Invalid configuration size')
            self.configuration = self._descriptor(2, size)
            units = extensions(self.configuration)
            if not any(x['guid'] == str(XU) and x['selectors'] == [10, 11] for x in units):
                raise RuntimeError('Unknown camera extension layout')
            check_video_layout(self.configuration)
            self.bcd = desc[12:14][::-1].hex()
        except BaseException:
            self.close()
            raise

    def close(self):
        try:
            self.stop_stream()
        except Exception:
            pass
        if self._handle:
            self._lib.UsbK_Free(self._handle)
            self._handle = C.c_void_p()
        if self._lst:
            self._lib.LstK_Free(self._lst)
            self._lst = C.c_void_p()

    def _ctrl(self, request_type, request, value, index, data_or_len):
        if self.error:
            raise RuntimeError('Transport failed, session must end')
        if isinstance(data_or_len, int):
            length = data_or_len
            buf = (C.c_ubyte * max(1, length))()
            incoming = True
        else:
            payload = bytes(data_or_len)
            length = len(payload)
            buf = (C.c_ubyte * max(1, length))(*payload)
            incoming = False
        pkt = _WINUSB_SETUP_PACKET(request_type, request, value, index, length)
        got = C.c_uint(0)
        ok = self._lib.UsbK_ControlTransfer(
            self._handle, pkt, buf if length else None, length, C.byref(got), None
        )
        if not ok:
            err = C.GetLastError()
            raise IOError(
                f'libusbK CTRL {request_type:02x} {request:02x} val={value:04x} idx={index:04x} len={length} err={err}'
            )
        if incoming:
            if got.value != length:
                raise IOError(f'Short USB IN read: {got.value}/{length} idx={index:04x} val={value:04x}')
            return bytes(buf[:got.value])
        return b''

    def _descriptor(self, kind, length):
        return self._ctrl(0x80, 0x06, kind << 8, 0, length)

    def _read(self, kind, request, value, index, length):
        if (kind, request) != (0xc1, 0x19) or index == 0x0682:
            raise PermissionError('Blocked or unsupported USB IN request')
        return self._ctrl(kind, request, value, index, length)

    def ctrl_transfer(self, request_type, request, value, index, data_or_length, timeout=1000):
        return self._read(request_type, request, value, index, data_or_length)

    def sample(self, name):
        if self.bcd != '0409' or name not in SAMPLES:
            raise PermissionError('Unknown device or sample')
        return self._read(0xc1, 0x19, *SAMPLES[name])

    def probe(self, name):
        if self.bcd != '0409' or name not in READONLY_PROBES:
            raise PermissionError('Unknown device or probe')
        return self._read(0xc1, 0x19, *READONLY_PROBES[name])

    def start(self):
        if self.capacity:
            raise RuntimeError('Stream already started')
        if hasattr(self._lib, 'UsbK_SetConfiguration'):
            try:
                self._lib.UsbK_SetConfiguration(self._handle, 1)
            except Exception:
                pass
        if not self._lib.UsbK_ClaimInterface(self._handle, 1, 0):
            raise IOError(f'ClaimInterface(1) failed err={C.GetLastError()}')
        self._claimed = True
        try:
            ep0_timeout = C.c_uint(3000)
            self._lib.UsbK_SetPipePolicy(
                self._handle, 0x00, PIPE_TRANSFER_TIMEOUT, C.sizeof(ep0_timeout), C.byref(ep0_timeout)
            )
            timeout = C.c_uint(5000)
            self._lib.UsbK_SetPipePolicy(
                self._handle, 0x81, PIPE_TRANSFER_TIMEOUT, C.sizeof(timeout), C.byref(timeout)
            )
            if hasattr(self._lib, 'UsbK_ResetPipe'):
                self._lib.UsbK_ResetPipe(self._handle, 0x81)
            for attempt in range(2):
                try:
                    self._ctrl(0x21, 0x01, 0x0100, 1, struct.pack('<HBBI18x', 1, 1, 4, INTERVAL))
                    probe = self._ctrl(0xA1, 0x81, 0x0100, 1, 26)
                    if len(probe) != 26 or struct.unpack_from('<BBI', probe, 2) != (1, 4, INTERVAL):
                        raise IOError('Unexpected negotiated format: ' + probe.hex())
                    frame, payload = struct.unpack_from('<II', probe, 18)
                    if frame != FRAME or not 512 <= payload <= 262144:
                        raise IOError('Invalid frame/payload: ' + probe.hex())
                    self._ctrl(0x21, 0x01, 0x0200, 1, probe)
                    break
                except IOError as exc:
                    if 'err=121' not in str(exc):
                        raise
                    if attempt == 0:
                        try:
                            self._ctrl(0x02, 0x01, 0x0000, 0x0081, b'')
                        except Exception:
                            pass
                        if hasattr(self._lib, 'UsbK_ResetPipe'):
                            self._lib.UsbK_ResetPipe(self._handle, 0x81)
                        time.sleep(0.25)
                        continue
                    raise IOError(
                        'Tiny1-B USB 通信超时 (err=121)，机芯 USB 桥片已挂起，请重新插拔相机等待 2 秒后再连接。'
                    ) from exc
        except BaseException:
            self._lib.UsbK_ReleaseInterface(self._handle, 1, 0)
            self._claimed = False
            raise
        self.assembler = Assembler()
        self.capacity = payload
        return probe.hex()

    def frames(self):
        if not self.capacity:
            raise RuntimeError('Stream not negotiated')
        buf = (C.c_ubyte * self.capacity)()
        got = C.c_uint(0)
        count = 0
        deadline = time.monotonic() + 10
        while True:
            ok = self._lib.UsbK_ReadPipe(self._handle, 0x81, buf, self.capacity, C.byref(got), None)
            if not ok:
                err = C.GetLastError()
                if err == 121:  # ERROR_SEM_TIMEOUT
                    raise TimeoutError('libusbK bulk IN timed out')
                raise IOError(f'libusbK ReadPipe failed err={err}')
            count += 1
            frame = self.assembler.feed(bytes(buf[:got.value]))
            if frame:
                self.frame_count += 1
                yield time.perf_counter_ns(), frame
                deadline = time.monotonic() + 10
            elif time.monotonic() > deadline:
                raise IOError(f'No complete frame. packets={count} dropped={self.assembler.drops}')

    def stop_stream(self):
        if self.capacity:
            self.capacity = 0
            if hasattr(self._lib, 'UsbK_AbortPipe'):
                try:
                    self._lib.UsbK_AbortPipe(self._handle, 0x81)
                except Exception:
                    pass
            try:
                self._ctrl(0x02, 0x01, 0x0000, 0x0081, b'')
            except Exception:
                pass
            if hasattr(self._lib, 'UsbK_ResetPipe'):
                try:
                    self._lib.UsbK_ResetPipe(self._handle, 0x81)
                except Exception:
                    pass
            time.sleep(0.05)
        if self._claimed:
            self._claimed = False
            try:
                self._lib.UsbK_ReleaseInterface(self._handle, 1, 0)
            except Exception:
                pass

    def profile(self):
        if self.error:
            raise RuntimeError('Transport unavailable')
        result = dict(asdict(self.control.read_shutter()), gain_raw=self.control.read_gain_raw())
        if (result['auto_raw'] not in (0, 1) or result['gain_raw'] not in (0, 1)
                or not 0 < result['minimum_raw'] <= result['maximum_raw'] < 255):
            raise RuntimeError('Unknown sensor profile')
        return result

    def checked_profile(self):
        state = self.profile()
        if state != self.profile():
            raise RuntimeError('Unstable control readback')
        return state

    def action(self, name):
        if not self.actions or not self.frame_count or self.bcd != '0409' or name not in ACTIONS:
            raise PermissionError('Only verified controls on the live target are allowed')
        profile = self.checked_profile()
        if name != 'shutter' and profile['gain_raw'] == int(name == 'high'):
            raise RuntimeError('Already at requested gain')
        index, payload = ACTIONS[name]
        self._ctrl(0x41, 0x20, 0, index, payload)
        return profile

    def set_shutter_field(self, name, value):
        fields = {'auto_raw': 0x0100, 'vtemp_thd_raw': 0x0101, 'minimum_raw': 0x0102, 'maximum_raw': 0x0103}
        if (not self.actions or not self.frame_count or self.bcd != '0409'
                or name not in fields or type(value) is not int
                or not (value in (0, 1) if name == 'auto_raw' else 1 <= value < 255)):
            raise PermissionError('Invalid working setting or target')
        self._ctrl(0x41, 0x20, fields[name], 0x03c4, bytes([value]))
        time.sleep(0.1)

    def read_vtemp(self):
        return struct.unpack('<H', self._read(0xc1, 0x19, 0x0200, 0x0181, 2))[0]

    def read_vtemp_thd(self):
        return self._read(0xc1, 0x19, 0x0101, 0x038a, 1)[0]

    def read_env(self):
        ems = self._read(0xc1, 0x19, 0x0100, 0x068f, 1)[0]
        tau = self._read(0xc1, 0x19, 0x0101, 0x068f, 1)[0]
        ta = struct.unpack('<H', self._read(0xc1, 0x19, 0x0202, 0x068f, 2))[0]
        tu = struct.unpack('<H', self._read(0xc1, 0x19, 0x0203, 0x068f, 2))[0]
        return dict(ems_raw=ems, tau_raw=tau, ta_k=ta, tu_k=tu)

    def read_overheat(self):
        en = self._read(0xc1, 0x19, 0x0103, 0x0a8c, 1)[0]
        thd = struct.unpack('<H', self._read(0xc1, 0x19, 0x0200, 0x0a8c, 2))[0]
        cnt = struct.unpack('<I', self._read(0xc1, 0x19, 0x0401, 0x0a8c, 4))[0]
        close = struct.unpack('<H', self._read(0xc1, 0x19, 0x0202, 0x0a8c, 2))[0]
        return dict(enabled=en, threshold=thd, count=cnt, closed_time=close)

    def read_calibration_tables(self, *, kt_max=4096, nuct_max=32768):
        """Strictly read-only dump of factory KT (0xC220) and NUC_T (0xC320) tables."""
        def _dump(cmd_hi, limit):
            buf = bytearray()
            index = (cmd_hi << 8) | 32
            for addr in range(0, limit, 32):
                buf.extend(self._read(0xc1, 0x19, addr, index, 32))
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
        if not self.actions or not self.frame_count or not self.capacity or self.bcd != '0409':
            raise PermissionError('A verified live stream is required')
        initial = self.checked_profile()
        if initial != TESTED_PROFILE:
            raise RuntimeError('机芯参数与已验证的高增益配置不同，未暂停自动校正')
        try:
            self._ctrl(0x41, 0x20, 0x0100, 0x03c4, b'\x00')
            time.sleep(0.1)
            off = self.checked_profile()
            if off != dict(initial, auto_raw=0):
                raise RuntimeError('Auto off not confirmed')
            yield off
        finally:
            try:
                self._ctrl(0x41, 0x20, 0x0100, 0x03c4, b'\x01')
                time.sleep(0.1)
                if self.checked_profile() != initial:
                    raise IOError('Unexpected shutter profile')
            except Exception as exc:
                raise RuntimeError('未确认自动快门恢复，请复查机芯设置') from exc


@contextmanager
def open_libusbk(*, actions=False):
    """Open an exclusive libusbK handle to the Tiny1-B device.

    Caller must serialize all EP0 and bulk operations on the returned object.
    """
    with exclusive():
        dev = LibusbKStream(actions=actions)
        try:
            yield dev
        finally:
            dev.close()


def live_frames_libusbk(get_command, notify, stopped):
    """Yield ``(timestamp_ns, raw_frame)`` while processing queued commands.

    Order of operations is intentional: start streaming first to wake the
    sensor DSP, read initial parameters/tables once frames are non-flat, and
    restore modified working settings before stopping the stream on exit.
    """
    """Wake Tiny1-B DSP via UVC stream first, then lazily read profile & controls."""
    if stopped():
        return
    holder = [None]

    def _on_settings(s):
        holder[0] = s

    with open_libusbk(actions=True) as dev:
        try:
            dev.start()
            notify('opening', dict(usb_revision=dev.bcd, transport='libusbK'))
            yield from _capture(dev, None, get_command, notify, stopped, on_settings=_on_settings)
        finally:
            # Restore BEFORE stopping the stream so the Tiny1-B DSP remains awake.
            if holder[0] is not None:
                holder[0].restore()

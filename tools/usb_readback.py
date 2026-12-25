"""Linux/WSL, Tiny1-B only. No driver detach, configuration changes or USB OUT.

Run after attaching a single idle device. Uses Linux usbfs as a cross-check
independent of the seller's SDK. Only the four known byte getters are exposed.
"""
import ctypes as C
import json
import os
from pathlib import Path
import struct
import sys
import time

TARGET = (0x0bda, 0x3901)
FIELDS = {
    'auto_raw': (0x0100, 0x038a),
    'minimum_raw': (0x0102, 0x038a),
    'maximum_raw': (0x0103, 0x038a),
    'gain_raw': (0x0100, 0x018a),
}


class Control(C.Structure):
    _fields_ = [('request_type', C.c_uint8), ('request', C.c_uint8),
                ('value', C.c_uint16), ('index', C.c_uint16), ('length', C.c_uint16),
                ('timeout_ms', C.c_uint32), ('data', C.c_void_p)]


def describe(blob):
    if len(blob) < 18 or blob[:2] != b'\x12\x01' or struct.unpack_from('<HH', blob, 8) != TARGET:
        raise ValueError('Device identity mismatch')
    p, vc = 18, False
    interfaces, extensions = [], []
    while p < len(blob):
        n = blob[p]
        if n < 2 or p + n > len(blob):
            raise ValueError('Malformed descriptor')
        d = blob[p:p+n]
        if d[1] == 4 and n >= 9:
            vc = d[5:7] == b'\x0e\x01'
            if d[3] == 0:
                interfaces.append([d[2], d[5], d[6]])
        if vc and d[1] == 0x24 and n >= 22 and d[2] == 6:
            extensions.append(dict(unit=d[3], guid_bytes=d[4:20].hex(), controls=d[20]))
        p += n
    if [0, 14, 1] not in interfaces or [1, 14, 2] not in interfaces:
        raise ValueError('Unexpected UVC interface layout')
    return dict(bcdDevice=blob[12:14][::-1].hex(), interfaces=interfaces, extensions=extensions)


def get_byte(fd, field, ioctl):
    value, index = FIELDS[field]
    response = C.c_uint8(255)
    request = Control(0xc1, 0x19, value, index, 1, 1000, C.addressof(response))
    # Linux x86_64 USBDEVFS_CONTROL = _IOWR('U', 0, struct usbdevfs_ctrltransfer).
    size = ioctl(fd, 0xc0185500, C.byref(request))
    if size < 0:
        code = C.get_errno()
        raise OSError(code, os.strerror(code))
    if size != 1:
        raise IOError(f'unexpected response length {size}')
    return response.value


def scan():
    for folder in Path('/sys/bus/usb/devices').glob('*'):
        try:
            ids = tuple(int((folder / k).read_text(), 16) for k in ('idVendor', 'idProduct'))
            if ids == TARGET:
                bus, dev = [int((folder / k).read_text()) for k in ('busnum','devnum')]
                yield folder, f'/dev/bus/usb/{bus:03d}/{dev:03d}'
        except FileNotFoundError:
            continue


def main():
    if sys.platform != 'linux' or os.uname().machine != 'x86_64' or C.sizeof(Control) != 24:
        raise RuntimeError('Requires Linux x86_64')
    for _ in range(25):
        matches = list(scan())
        if matches:
            break
        time.sleep(0.2)
    if len(matches) != 1:
        raise RuntimeError(f'Expected one Tiny1-B, found {len(matches)}')
    folder, path = matches[0]
    info = describe((folder / 'descriptors').read_bytes())
    print(json.dumps(info), flush=True)
    ioctl = C.CDLL(None, use_errno=True).ioctl
    ioctl.argtypes = [C.c_int, C.c_ulong, C.POINTER(Control)]
    ioctl.restype = C.c_int
    # usbfs requires an O_RDWR fd even for IN. Recheck identity on this fd.
    fd = os.open(path, os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        if os.major(os.fstat(fd).st_rdev) != 189 or describe(os.read(fd, 65535)) != info:
            raise RuntimeError('Device changed')
        samples = []
        for _ in range(2):
            values = {}
            for key in FIELDS:
                try:
                    values[key] = get_byte(fd, key, ioctl)
                except OSError as exc:
                    print(json.dumps(dict(partial=values, failed=key, error=str(exc))), flush=True)
                    return 2
            print(json.dumps(values), flush=True)
            samples.append(values)
            time.sleep(0.3)
        if samples[0] != samples[1] or values['auto_raw'] not in (0, 1) or (
            values['gain_raw'] not in (0, 1) or not 0 < values['minimum_raw'] <= values['maximum_raw'] < 255
        ):
            print('Inconsistent or unrecognised profile')
            return 3
        return 0
    finally:
        os.close(fd)


if __name__ == '__main__':
    sys.exit(main())

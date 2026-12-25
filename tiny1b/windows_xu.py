"""Native Windows read-only Tiny1-B USB descriptor and KS extension probe."""
from contextlib import contextmanager
import ctypes as C
from ctypes import wintypes as W
import json
import struct
from uuid import UUID
from .diagnostics import exclusive

CAPTURE = UUID('65e8773d-8f56-11d0-a3b9-00a0c9223196')
HUB = UUID('f18a0e88-c30c-11d0-8815-00a0c906bed8')
TOPOLOGY = UUID('720d4ac0-7533-11d0-a5d6-28db04c10000')
SPECIFIC = UUID('941c7ac0-c559-11d0-8a2b-00a0c9255ac1')
XU = UUID('1229a78c-47b4-4094-b0ce-db07386fb938')
GET, BASIC, NODE = 1, 0x200, 0x10000000
KS_PROPERTY = 0x2f0003
HUB_GET_DESCRIPTOR = 0x220410
DWORD, PTR = W.DWORD, C.c_void_p
ref = C.byref


def parse_xu(d):
    if len(d) < 24 or d[0] != len(d) or d[1:3] != b'\x24\x06':
        raise ValueError('Invalid extension descriptor')
    pos = 22 + d[21]
    if pos >= len(d) or len(d) != pos + 2 + d[pos]:
        raise ValueError('Invalid extension control mask')
    mask = d[pos+1:-1]
    selectors = [i+1 for i in range(len(mask)*8) if mask[i//8] & (1 << (i%8))]
    return dict(unit=d[3], guid=str(UUID(bytes_le=d[4:20])), controls=d[20],
                bitmap=mask.hex(), selectors=selectors)


def extensions(blob):
    if len(blob) < 9 or blob[1] != 2 or struct.unpack_from('<H', blob, 2)[0] != len(blob):
        raise ValueError('Incomplete configuration')
    result, p, vc = [], 0, False
    while p < len(blob):
        n = blob[p]
        if n < 2 or p+n > len(blob):
            raise ValueError('Invalid descriptor length')
        d = blob[p:p+n]
        if d[1] == 4:
            vc = d[5:7] == b'\x0e\x01'
        if vc and d[1:3] == b'\x24\x06':
            result.append(parse_xu(d))
        p += n
    return result


def checked(code):
    if code:
        raise RuntimeError(f'Config Manager error 0x{code:x}')


class Windows:
    def __init__(self):
        self.cm = C.WinDLL('cfgmgr32', use_last_error=True)
        self.k = C.WinDLL('kernel32', use_last_error=True)
        self.k.CreateFileW.argtypes = [W.LPCWSTR, DWORD, DWORD, PTR, DWORD, DWORD, W.HANDLE]
        self.k.CreateFileW.restype = W.HANDLE
        self.k.CloseHandle.argtypes = [W.HANDLE]
        self.k.DeviceIoControl.argtypes = [W.HANDLE, DWORD, PTR, DWORD, PTR, DWORD,
                                           C.POINTER(DWORD), PTR]
        self.cm.CM_Get_Device_Interface_ListW.argtypes = [PTR, W.LPCWSTR, W.LPWSTR, DWORD, DWORD]

    def paths(self, guid, instance=None):
        buf = C.create_unicode_buffer(65536)
        checked(self.cm.CM_Get_Device_Interface_ListW(guid.bytes_le, instance, buf, len(buf), 0))
        return [p for p in buf[:].split('\0') if p]

    def target(self):
        matches = [p for p in self.paths(CAPTURE)
                   if p.lower().startswith('\\\\?\\usb#vid_0bda&pid_3901&mi_00#')]
        if len(matches) != 1:
            raise RuntimeError(f'Expected one target, found {len(matches)}')
        return matches[0]

    def hub_port(self, path):
        instance = '\\'.join(path[4:].split('#')[:3])
        dev, parent, hub, port, size = DWORD(), DWORD(), DWORD(), DWORD(), DWORD(4)
        name = C.create_unicode_buffer(512)
        checked(self.cm.CM_Locate_DevNodeW(ref(dev), instance, 0))
        checked(self.cm.CM_Get_Parent(ref(parent), dev, 0))
        checked(self.cm.CM_Get_DevNode_Registry_PropertyW(parent, 0x1d, None, ref(port), ref(size), 0))
        checked(self.cm.CM_Get_Parent(ref(hub), parent, 0))
        checked(self.cm.CM_Get_Device_IDW(hub, name, len(name), 0))
        paths = self.paths(HUB, name.value)
        if len(paths) != 1 or not 0 < port.value <= 255:
            raise RuntimeError('Unexpected USB topology')
        return paths[0], port.value

    @contextmanager
    def handle(self, path, access):
        h = self.k.CreateFileW(path, access, 3, None, 3, 0, None)
        if h == PTR(-1).value:
            raise C.WinError(C.get_last_error())
        try:
            yield h
        finally:
            self.k.CloseHandle(h)

    def ioctl(self, h, op, request, length):
        buf, n = C.create_string_buffer(length), DWORD()
        if not self.k.DeviceIoControl(h, op, request, len(request), buf, length, ref(n), None):
            raise C.WinError(C.get_last_error())
        return buf.raw[:n.value]

    def descriptor(self, path):
        hub, port = self.hub_port(path)
        with self.handle(hub, 0x40000000) as h:
            def fetch(kind, size):
                req = struct.pack('<IBBHHH', port, 0x80, 6, kind << 8, 0, size)
                return self.ioctl(h, HUB_GET_DESCRIPTOR, req, size+12)[12:]
            device = fetch(1, 18)
            if len(device) != 18 or device[8:12] != b'\xda\x0b\x01\x39':
                raise RuntimeError('Device changed')
            head = fetch(2, 9)
            total = struct.unpack_from('<H', head, 2)[0]
            return extensions(fetch(2, total))

    def nodes(self, h):
        blob = self.ioctl(h, KS_PROPERTY, TOPOLOGY.bytes_le+struct.pack('<II', 1, GET), 4096)
        size, count = struct.unpack_from('<II', blob)
        if not 8+16*count <= size <= len(blob):
            raise ValueError('Invalid KSMULTIPLE_ITEM')
        return [UUID(bytes_le=blob[8+i*16:24+i*16]) for i in range(count)]

    def property(self, h, node, prop, operation, length):
        if operation not in (GET, BASIC):
            raise ValueError('Read only')
        req = XU.bytes_le + struct.pack('<IIII', prop, operation | NODE, node, 0)
        return self.ioctl(h, KS_PROPERTY, req, length)

    def probe(self):
        path = self.target()
        result = {'camera': '0bda:3901 MI_00'}
        try:
            result['usb'] = self.descriptor(path)
        except (OSError, RuntimeError, ValueError) as e:
            result['usb_error'] = str(e)
        with self.handle(path, 0xc0000000) as h:
            nodes = self.nodes(h)
            result['nodes'] = [str(n) for n in nodes]
            rows = result['ks'] = []
            for i, kind in enumerate(nodes):
                if kind != SPECIFIC:
                    continue
                row = {'node': i}
                rows.append(row)
                try:
                    info = self.property(h, i, 0, GET, 256)
                    row['info'] = info.hex()
                except OSError as e:
                    row['info_error'] = e.winerror
                ids = {1, 2}
                if 'info' in row:
                    body = bytes.fromhex(row['info'])
                    row['descriptor'] = parse_xu(bytes([len(body)+4, 0x24, 6, 0])+body)
                    row['descriptor'].pop('unit')
                    ids.update(row['descriptor']['selectors'])
                for x in result.get('usb', []):
                    if x['guid'] == str(XU):
                        ids.update(x['selectors'])
                for prop in sorted(ids):
                    entry = row[str(prop)] = {}
                    try:
                        flags = self.property(h, i, prop, BASIC, 4)
                        entry['flags'] = int.from_bytes(flags, 'little')
                    except OSError as e:
                        entry['support_error'] = e.winerror
                    if prop in (1, 2, 10, 11):
                        try:
                            entry['get_bytes'] = len(self.property(h, i, prop, GET, 256))
                        except OSError as e:
                            entry['get_error'] = e.winerror
        return result

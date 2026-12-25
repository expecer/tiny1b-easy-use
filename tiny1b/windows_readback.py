"""Read-only Tiny1-B EP0 client for local usbipd-win. No WSL or driver install.

Use only with a temporarily bound, idle target via windows_readback.ps1.
The socket owns the camera exclusively until closed. No configuration writes.
"""
import json
import re
import socket
import struct
import sys
from datetime import datetime
from .windows_xu import XU, extensions
from .tiny1b_control import Tiny1BControl

VERSION = 0x0111
READS = {(0x0100, 0x038a), (0x0102, 0x038a), (0x0103, 0x038a), (0x0100, 0x018a)}
# Seller libiruvc 0.5.4. Fixed IN requests only, never arbitrary addresses.
# short_data_rd encodes (cmd_hi << 8) | chunk_len in wIndex (max 32 bytes).
SAMPLES = {
    'kt_prefix': (0x0000, 0xc220, 32),
    'nuct_prefix': (0x0000, 0xc320, 32),
    'overheat_enabled': (0x0103, 0x0a8c, 1),
    'overheat_threshold': (0x0200, 0x0a8c, 2),
    'overheat_count': (0x0401, 0x0a8c, 4),
    'overheat_closed_time': (0x0202, 0x0a8c, 2),
}
# Additional strictly read-only (0xC1 0x19) SDK and speculative getter probes.
# NOTE: 0x0682 (tpd_nuc_t_param_get) locks up the 0409 USB bridge until replug — NEVER send it.
READONLY_PROBES = {
    'sensor_vtemp': (0x0200, 0x0181, 2),
    'env_ems': (0x0100, 0x068f, 1),
    'env_tau': (0x0101, 0x068f, 1),
    'env_ta': (0x0202, 0x068f, 2),
    'env_tu': (0x0203, 0x068f, 2),
    'kt_block1': (0x0020, 0xc220, 32),
    'kt_block_mid': (0x0100, 0xc220, 32),
    'nuct_block1': (0x0020, 0xc320, 32),
    'nuct_block_mid': (0x0400, 0xc320, 32),
    'shutter_vtemp_thd_probe': (0x0101, 0x038a, 1),
    'env_0201_probe': (0x0201, 0x068f, 2),
}


def receive(sock, n):
    data = bytearray()
    while len(data) < n:
        part = sock.recv(n-len(data))
        if not part:
            raise ConnectionError('Local USB/IP session ended early')
        data.extend(part)
    return bytes(data)


class Loopback:
    def __init__(self, sock, busid):
        if not re.fullmatch(r'[0-9]{1,5}-[0-9]{1,5}', busid):
            raise ValueError('Invalid bus ID')
        self.sock = sock
        self.seq = 0
        name = busid.encode('ascii')
        sock.sendall(struct.pack('!HHI32s', VERSION, 0x8003, 0, name))
        ver, reply, status = struct.unpack('!HHI', receive(sock, 8))
        if (ver, reply, status) != (VERSION, 3, 0):
            raise OSError(f'usbipd import failed: {ver:04x} {reply} {status}')
        device = receive(sock, 312)
        bus, dev, speed, vid, pid = struct.unpack_from('!IIIHH', device, 288)
        if (device[256:288].split(b'\0')[0] != name or (vid, pid) != (0x0bda, 0x3901)
                or bus > 65535 or dev > 65535):
            raise RuntimeError('Unexpected imported device')
        self.device = (bus << 16) | dev
        desc = self._descriptor(1, 18)
        if desc[:2] != b'\x12\x01' or struct.unpack_from('<HH', desc, 8) != (vid, pid):
            raise RuntimeError('Unexpected USB identity')
        size = struct.unpack_from('<H', self._descriptor(2, 9), 2)[0]
        if not 9 <= size <= 4096:
            raise RuntimeError('Invalid configuration size')
        self.configuration = self._descriptor(2, size)
        units = extensions(self.configuration)
        if not any(x['guid'] == str(XU) and x['selectors'] == [10,11] for x in units):
            raise RuntimeError('Unknown camera extension layout')
        self.idVendor, self.idProduct = vid, pid
        self.bcd = desc[12:14][::-1].hex()

    def _descriptor(self, kind, length):
        return self._read(0x80, 6, kind << 8, 0, length)

    def ctrl_transfer(self, request_type, request, value, index, data_or_length, timeout):
        if (request_type, request, data_or_length) != (0xc1, 0x19, 1) or (value, index) not in READS:
            raise PermissionError('Only the four verified Tiny1-B reads are allowed')
        self.sock.settimeout(timeout/1000)
        return self._read(request_type, request, value, index, data_or_length)

    def sample(self, name):
        if self.bcd != '0409' or name not in SAMPLES:
            raise PermissionError('Unknown device or sample')
        self.sock.settimeout(3)
        return self._read(0xc1, 0x19, *SAMPLES[name])

    def probe(self, name):
        if self.bcd != '0409' or name not in READONLY_PROBES:
            raise PermissionError('Unknown device or probe')
        self.sock.settimeout(3)
        return self._read(0xc1, 0x19, *READONLY_PROBES[name])

    def _read(self, kind, request, value, index, length):
        allowed_sample = ((kind, request) == (0xc1, 0x19)
                          and ((value, index, length) in SAMPLES.values()
                               or (value, index, length) in READONLY_PROBES.values())
                          and self.bcd == '0409')
        if not ((kind, request, length) == (0xc1, 0x19, 1) and (value, index) in READS
                or allowed_sample
                or (kind, request, index) == (0x80, 6, 0) and value in (256, 512)
                and 0 < length <= 4096):
            raise PermissionError('Unsupported USB transfer')
        self.seq += 1
        setup = struct.pack('<BBHHH', kind, request, value, index, length)
        # USB/IP v1.1.1, CMD_SUBMIT, IN endpoint 0. Setup itself is little endian.
        self.sock.sendall(struct.pack('!10I8s', 1, self.seq, self.device, 1, 0,
                                      0, length, 0, 0xffffffff, 0, setup))
        command, seq, status, actual = struct.unpack_from('!II12xiI', receive(self.sock, 48))
        # Drain any returned payload before raising so the TCP stream stays aligned.
        payload = receive(self.sock, actual) if (command == 3 and actual > 0) else b''
        if (command, seq) != (3, self.seq) or status or actual != length:
            raise IOError(f'USB IN {setup.hex()} reply={command}/{seq} status={status} bytes={actual}')
        return payload


def readback(busid):
    with socket.create_connection(('127.0.0.1', 3240), timeout=8) as sock:
        endpoint = Loopback(sock, busid)
        control = Tiny1BControl(endpoint)
        samples = [dict(vars(control.read_shutter()), gain_raw=control.read_gain_raw()) for _ in range(2)]
    data = samples[0]
    ok = (samples[1] == data and data['auto_raw'] in (0,1) and data['gain_raw'] in (0,1)
          and 0 < data['minimum_raw'] <= data['maximum_raw'] < 255)
    return dict(time=datetime.now().astimezone().isoformat(), busid=busid, bcdDevice=endpoint.bcd,
                samples=samples, consistent_and_plausible=ok)

"""Read-only, bounded observations. No calibration import or reset interface."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import struct

from .windows_readback import READONLY_PROBES, SAMPLES


def inspect_device(dev, report):
    if dev.bcd != '0409':
        raise RuntimeError('Unsupported USB revision')
    report.update(usb_revision=dev.bcd, profile=dev.checked_profile(), samples={})
    for name in SAMPLES:
        pair = report['samples'][name] = []
        for _ in range(2):
            pair.append(dev.sample(name).hex())
        if pair[0] != pair[1]:
            raise ValueError(f'Inconsistent reads: {name}')
    if dev.checked_profile() != report['profile']:
        raise ValueError('Session settings changed')


def _decode_scalar(data):
    if len(data) == 1:
        return dict(u8=data[0])
    if len(data) == 2:
        return dict(u16_le=struct.unpack('<H', data)[0], s16_le=struct.unpack('<h', data)[0])
    if len(data) == 4:
        return dict(u32_le=struct.unpack('<I', data)[0], s32_le=struct.unpack('<i', data)[0])
    return dict(nonzero_bytes=sum(bool(b) for b in data))


def probe_readonly(dev, report):
    """Run baseline inspection plus strictly read-only SDK and table probes."""
    inspect_device(dev, report)
    probes = report['probes'] = {}
    for name in READONLY_PROBES:
        try:
            r1 = dev.probe(name)
            r2 = dev.probe(name)
            entry = dict(reads=[r1.hex(), r2.hex()], equal=(r1 == r2))
            entry.update(_decode_scalar(r1))
            probes[name] = entry
        except IOError as exc:
            probes[name] = dict(error=str(exc))
    if dev.checked_profile() != report['profile']:
        raise ValueError('Session settings changed during read-only probes')


def snapshot(profile=None):
    return dict(time=datetime.now().astimezone().isoformat(), device='0bda:3901',
                profile=profile, calibration_backup=False, restorable=False)


def save_report(report, folder):
    folder = Path(folder)
    folder.mkdir(exist_ok=True, parents=True)
    path = folder / datetime.now().strftime('settings_%Y%m%d_%H%M%S_%f.json')
    with path.open('x', encoding='utf-8') as out:
        json.dump(report, out, ensure_ascii=False, indent=2)
    return path


def save_calibration_backup(tables, folder):
    """Persist read-only KT and NUC_T factory table dumps with SHA-256 manifest."""
    kt = bytes(tables['kt'])
    nuct = bytes(tables['nuct'])
    base = Path(folder)
    base.mkdir(exist_ok=True, parents=True)
    stamp = datetime.now().strftime('calibration_backup_%Y%m%d_%H%M%S_%f')
    out_dir = base / stamp
    out_dir.mkdir(exist_ok=False)
    kt_path = out_dir / 'kt_table.bin'
    nuct_path = out_dir / 'nuct_table.bin'
    kt_path.write_bytes(kt)
    nuct_path.write_bytes(nuct)

    def _stats(buf):
        words = struct.unpack(f'<{len(buf) // 2}H', buf[:len(buf) - len(buf) % 2]) if len(buf) >= 2 else ()
        nz = [i for i, v in enumerate(words) if v]
        return dict(
            bytes=len(buf),
            sha256=hashlib.sha256(buf).hexdigest(),
            u16_count=len(words),
            nonzero_u16=len(nz),
            first_nonzero=words[nz[0]] if nz else None,
            last_nonzero=words[nz[-1]] if nz else None,
        )

    manifest = dict(
        time=datetime.now().astimezone().isoformat(),
        device='0bda:3901',
        usb_revision=tables.get('usb_revision', '0409'),
        profile=tables.get('profile'),
        env=tables.get('env'),
        vtemp_raw=tables.get('vtemp_raw'),
        restorable=False,
        note='只读出厂表本地存档；官方 Tiny1-B 协议无写回 Flash 接口，无法直接还原覆盖后的标定。',
        kt=_stats(kt),
        nuct=_stats(nuct),
    )
    manifest_path = out_dir / 'manifest.json'
    with manifest_path.open('x', encoding='utf-8') as out:
        json.dump(manifest, out, ensure_ascii=False, indent=2)
    return out_dir, manifest

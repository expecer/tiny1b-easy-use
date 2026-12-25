"""One opt-in, read-only diagnostic. Does not negotiate video or write settings."""
import argparse
from pathlib import Path
from tiny1b.inspection import probe_readonly, snapshot, save_report
from tiny1b.native_stream import open_native, temporary_binding

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--temporary-share', action='store_true', required=True)
    parser.parse_args()
    report = snapshot()
    try:
        with temporary_binding() as bus:
            with open_native(bus) as dev:
                probe_readonly(dev, report)
        report['unshared'] = True
    except Exception as exc:
        report['error'] = str(exc)
        raise
    finally:
        print(save_report(report, Path(__file__).resolve().parent.parent/'logs'))
        print(report)

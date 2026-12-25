"""CLI for the SDK fixed-view test. Only temperature statistics are logged."""
import argparse
import json
from tiny1b.experimental import run_gain_check
from tiny1b._gain import check_return

if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fixed-target-gain-and-shutter',required=True,action='store_true')
    p.parse_args()
    for event in run_gain_check(temporary_share=True,allow_gain_cycle=True):
        print(json.dumps(event),flush=True)

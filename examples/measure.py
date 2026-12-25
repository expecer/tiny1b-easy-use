"""Use an installed tiny1b-sdk. Opening the camera requires an explicit --live."""
import argparse
from contextlib import nullcontext
from itertools import islice

from tiny1b import Camera, Sequence, Recorder


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--live',action='store_true')
    source.add_argument('--raw',metavar='FILE')
    parser.add_argument('--record',metavar='FOLDER')
    parser.add_argument('--frames',type=int,default=350)
    args=parser.parse_args()
    if args.frames<1:
        parser.error('Expected a positive frame count')
    src=Camera() if args.live else nullcontext(Sequence(args.raw))
    count=fresh=0
    with src as stream:
        with (Recorder(folder=args.record) if args.record else nullcontext()) as writer:
            for f in islice(stream,args.frames):
                count+=1
                if writer:
                    writer.write(f)
                if not f.fresh:
                    continue
                fresh+=1
                if fresh==1 or fresh%25==0:
                    lo,hi=f.extrema()
                    print(f'{count:4d}  center {f.at(128,96):.2f} C   '
                          f'min {lo.celsius:.2f} @ ({lo.x},{lo.y})   '
                          f'max {hi.celsius:.2f} @ ({hi.x},{hi.y})')
            if writer:
                print('RAW',writer.path)
    print(f'frames={count} fresh={fresh}')
    if not fresh:
        raise SystemExit('No fresh readings, check warm-up time or recording')


if __name__=='__main__':
    main()

"""Fixed-view Tiny1-B gain experiment. Logs only temperature statistics."""
import time

import numpy as np
from .native_stream import TESTED_PROFILE as INITIAL
from .frames import matrix
from .timing import collect

LOW = dict(INITIAL,gain_raw=0)


def check_return(reference, rows):
    """Compare fixed-scene distributions, never calibrate or offset raw data."""
    def last_window(points):
        data=np.asarray(points,dtype=float)
        if data.ndim!=2 or len(data)<6 or data.shape[1]!=5 or not np.isfinite(data).all():
            return None
        end=data[-1,0]
        window=data[data[:,0]>=end-5]
        if len(window)<6 or end-window[0,0]<4 or np.any(np.diff(window[:,0])<=0):
            return None
        return window[:,1:]

    base, observed = last_window(reference), last_window(rows)
    if base is None or observed is None:
        return dict(result='insufficient')
    target=np.median(base,axis=0)
    delta=np.median(observed,axis=0)-target
    # 2 C is a comparison tolerance for this test, not instrument accuracy.
    agrees=all(np.max(np.abs(samples-target))<=2 for samples in (base,observed))
    return dict(result='consistent' if agrees else 'unconfirmed',
                delta_c=np.round(delta,3).tolist())


def sample(dev, phase, seconds, report):
    start = time.perf_counter_ns()
    report('begin',phase=phase)
    rows = []

    def frames():
        last = None
        due = start
        for t,data in dev.frames():
            if t-start > (seconds+12)*1_000_000_000:
                raise TimeoutError('No timely frames')
            raw = matrix(data)
            if (t >= due and raw.min()!=raw.max()
                    and (last is None or not np.array_equal(raw,last))):
                values = (np.median(raw), np.median(raw[80:112,112:144]),
                          np.percentile(raw,10), np.percentile(raw,90))
                rows.append([round((t-start)*1e-9,3)] +
                            [round(float(v)/16-273.15,3) for v in values])
                due = t+490_000_000
            last = raw
            yield t,data

    stats = collect(frames(), start, seconds)
    report('samples',phase=phase,columns=['t','median','center32','p10','p90'],rows=rows)
    report('summary',phase=phase,**stats)
    if stats['counts']['changed'] < 20 or len(rows)<6:
        raise RuntimeError('No sustained measurement stream')
    return rows


def verify(dev,expected,report):
    actual=dev.checked_profile()
    report('profile',**actual)
    if actual!=expected:
        raise RuntimeError(f'Unexpected profile {actual}, expected {expected}')


def stage(dev, name, expected, reference, report):
    dev.start()
    before=sample(dev,name+'_before',20,report)
    report('comparison',phase=name+'_before',**check_return(reference,before))
    verify(dev,expected,report)
    dev.action('shutter')
    report('manual_sent',stage=name)
    after=sample(dev,name+'_after',32,report)
    report('comparison',phase=name+'_after',**check_return(reference,after))
    verify(dev,expected,report)


def run(dev,report):
    verify(dev,INITIAL,report)
    dev.start()
    reference=sample(dev,'reference',22,report)
    dev.stop_stream()
    verify(dev,INITIAL,report)
    time.sleep(.5)
    try:
        dev.action('low')
        report('low_sent')
        time.sleep(8)
        verify(dev,LOW,report)
        stage(dev,'low',LOW,reference,report)
    finally:
        if dev.error:
            raise RuntimeError('Lost transport, gain not verified')
        dev.stop_stream()
        state=dev.checked_profile()
        report('before_restore',**state)
        if state == LOW:
            time.sleep(.5)
            dev.action('high')
            report('high_sent')
            time.sleep(8)
        verify(dev,INITIAL,report)
        report('profile_restored')
    stage(dev,'high',INITIAL,reference,report)
    dev.stop_stream()
    time.sleep(1)
    dev.start()
    final=sample(dev,'restart_high',18,report)
    report('comparison',phase='restart_high',**check_return(reference,final))
    verify(dev,INITIAL,report)



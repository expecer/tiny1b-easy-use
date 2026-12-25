"""Frame timing and duplicate-run statistics."""
from collections import Counter
from .frames import matrix, FRAME


def collect(stream, start, seconds):
    first = last = valid = previous = hold_start = None
    run = longest = count = 0
    gap = 0
    counts = Counter()
    holds = []

    def finish_hold(end, truncated):
        if run >= 3:
            holds.append(dict(start_s=round((hold_start-first)*1e-9, 3),
                              repeats=run, duration_s=round((end-hold_start)*1e-9, 3),
                              truncated=truncated))

    for t, data in stream:
        if first is None:
            first = t
        if last is not None:
            gap = max(gap, t-last)
        count += 1
        raw = matrix(data)
        flat = raw.max() == raw.min()
        if not flat and valid is None:
            valid = t
        if not flat and data == previous:
            if not run:
                hold_start = last
            run += 1
            longest = max(longest, run)
            counts['repeat'] += 1
        else:
            finish_hold(t, False)
            run = 0
            if flat:
                counts['flat'] += 1
            elif previous and memoryview(previous)[FRAME//2:] == memoryview(data)[FRAME//2:]:
                counts['temp_same_only'] += 1
            else:
                counts['changed'] += 1
        last, previous = t, data
        if last-first >= seconds*1e9:
            break
    if count < 2 or last <= first:
        raise RuntimeError('Too few frames for a timing measurement')
    finish_hold(last, True)
    duration = (last-first)*1e-9
    return dict(frames=count, seconds=duration, fps=(count-1)/duration,
                first_s=(first-start)*1e-9,
                first_nonflat_s=None if valid is None else (valid-start)*1e-9,
                max_arrival_gap_s=gap*1e-9, counts=counts, longest_repeat_frames=longest,
                holds=holds, complete=duration >= seconds)



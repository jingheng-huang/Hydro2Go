"""Dated, advisory temporal coverage; pixel coverage remains a build-time check."""
from datetime import datetime, timezone
from pathlib import Path
import json
from .gaps import missing_intervals, POLICY


def analyze_year(product, year, times):
    import numpy as np
    start = datetime(year, 1, 1, tzinfo=timezone.utc)
    end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    step = round(product.interval_hours * 3600000)
    first = round(start.timestamp() * 1000) + (step if product.end_stamped else 0)
    expected = first + np.arange((end-start).days * product.samples_per_day, dtype='int64') * step
    actual = np.asarray(times, dtype='int64')
    missing = np.setdiff1d(expected, actual)
    indices = np.flatnonzero(np.isin(expected, missing))
    runs = np.split(indices, np.where(np.diff(indices) != 1)[0]+1) if len(indices) else []
    result = dict(year=year, expected_intervals=len(expected), found_intervals=len(actual),
                  missing_intervals=len(missing), missing_fraction=len(missing)/len(expected),
                  max_gap_hours=max((len(run)*product.interval_hours for run in runs), default=0),
                  missing_dates=sorted({datetime.fromtimestamp((int(t)-(step if product.end_stamped else 0))/1000,
                                                              timezone.utc).date().isoformat() for t in missing}))
    try:
        repairs = missing_intervals(actual, expected, product.interval_hours)
        result.update(status='repairable' if repairs else 'complete', reason='')
    except ValueError as exc:
        result.update(status='unavailable', reason=str(exc))
    return result


def ranges(years):
    groups = []
    for year in sorted(set(years)):
        if groups and year == groups[-1][-1]+1:
            groups[-1].append(year)
        else:
            groups.append([year])
    return ', '.join(str(g[0]) if len(g)==1 else f'{g[0]}–{g[-1]}' for g in groups)


def snapshot_summary(key, max_year):
    """Read a shipped audit, never make GEE requests in the website dropdown."""
    try:
        snapshot = json.loads(Path(__file__).with_name('availability_snapshot.json').read_text())
        # A changed interpolation policy invalidates the old classification.
        if snapshot['gap_policy'] != POLICY:
            return None
        rows = [r for r in snapshot['products'][key] if r['year']<=max_year]
        return dict(checked_at=snapshot.get('product_checked_at', {}).get(key, snapshot['checked_at']), scope='timestamps_only',
                    regional_checks=snapshot.get('regional_checks', {}).get(key), years=rows, ranges={s:ranges(r['year'] for r in rows if r['status']==s)
                        for s in ('complete','repairable','unavailable','unknown')})
    except (OSError, ValueError, KeyError, TypeError):
        return None

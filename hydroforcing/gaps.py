"""Small, explicitly bounded gaps; never extrapolate or substitute products."""

POLICY = {'version': 2, 'max_missing_fraction_per_year': .01,
          'max_missing_subdaily_hours': 12, 'max_consecutive_daily_cells': 7, 'max_missing_daily_days_per_year': 7,
          'method': 'linear in time between two observed values; no extrapolation'}


def missing_intervals(times, expected, interval_hours):
    """Return allowable missing slots, rejecting duplicates and large gaps."""
    import numpy as np
    actual = np.asarray(times, dtype='int64')
    expected = np.asarray(expected, dtype='int64')
    if len(np.unique(actual)) != len(actual) or np.setdiff1d(actual, expected).size:
        raise ValueError('duplicate or unexpected source timestamps')
    missing = np.setdiff1d(expected, actual)
    if not len(missing):
        return []
    if interval_hours == 24:
        if len(missing) > POLICY['max_missing_daily_days_per_year']:
            raise ValueError(f"{len(missing)} missing days exceed {POLICY['max_missing_daily_days_per_year']}-day annual limit")
    elif len(missing)/len(expected) > POLICY['max_missing_fraction_per_year']:
        raise ValueError(f"{len(missing)}/{len(expected)} missing intervals exceed "
                         f"{POLICY['max_missing_fraction_per_year']:.0%} annual limit")
    steps = np.flatnonzero(np.isin(expected, missing))
    runs = np.split(steps, np.where(np.diff(steps) != 1)[0]+1)
    max_hours = 24*POLICY['max_consecutive_daily_cells'] if interval_hours == 24 else POLICY['max_missing_subdaily_hours']
    if any(len(run)*interval_hours > max_hours for run in runs):
        raise ValueError(f'missing interval run exceeds {max_hours} hours')
    # No year-edge extrapolation or hidden dependency on unverified adjacent years.
    if steps[0] == 0 or steps[-1] == len(expected)-1:
        raise ValueError('missing source interval at year boundary')
    return missing.tolist()


def fill_daily(values, min_value=0):
    """Fill at most 7 interior days in a cell-year; never extrapolate.

    Input is one complete calendar year. Returns a copy and sparse provenance
    [row, column, first_day_index, number_of_days]. Remaining gaps stay masked.
    """
    import numpy as np
    values = np.asarray(values, dtype='float32').copy()
    missing = ~np.isfinite(values) | (values == -9999.)
    records = []
    for row, col in np.argwhere(missing.any(axis=0)):
        bad = missing[:,row,col]
        if bad.sum() > POLICY['max_missing_daily_days_per_year']:
            continue
        delta = np.diff(np.r_[False,bad,False].astype('int8'))
        for start, end in zip(np.flatnonzero(delta == 1), np.flatnonzero(delta == -1)):
            if start == 0 or end == len(values) or end-start > POLICY['max_consecutive_daily_cells']:
                continue
            before, after = values[start-1,row,col], values[end,row,col]
            if not (np.isfinite(before) and np.isfinite(after) and before >= min_value and after >= min_value):
                continue
            values[start:end,row,col] = np.linspace(before,after,end-start+2)[1:-1]
            records.append([int(row),int(col),int(start),int(end-start)])
    return values, records

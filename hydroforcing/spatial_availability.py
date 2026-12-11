"""Validate every requested year on the source cell nearest to each model clone cell (any interpolation method)."""
from datetime import date, timedelta

# Days read from the NetCDF at a time
DAY_BLOCK = 32


def audit(nc_path, clone_path, output, start_year=None, end_year=None):
    import numpy as np
    import netCDF4
    import rasterio
    from pyproj import Transformer
    from .gee import atomic_json
    #-Centres of the clone cells in degrees
    with rasterio.open(clone_path) as clone:
        clone_rows, clone_cols = np.where(clone.read_masks(1) > 0)
        x, y = rasterio.transform.xy(clone.transform, clone_rows, clone_cols)
        lon, lat = Transformer.from_crs(clone.crs, 'EPSG:4326', always_xy=True).transform(x, y)
    rows = []
    with netCDF4.Dataset(nc_path) as ds:
        #-Nearest source cell of every clone cell
        lon_name = next(n for n in ('lon', 'longitude') if n in ds.variables)
        lat_name = next(n for n in ('lat', 'latitude') if n in ds.variables)
        lons = np.asarray(ds[lon_name][:])
        lats = np.asarray(ds[lat_name][:])
        source_col = np.abs(lons[:, None] - np.asarray(lon)).argmin(axis=0)
        source_row = np.abs(lats[:, None] - np.asarray(lat)).argmin(axis=0)
        half_dx = abs(lons[1] - lons[0]) / 2
        half_dy = abs(lats[1] - lats[0]) / 2
        if (min(lon) < lons.min() - half_dx or max(lon) > lons.max() + half_dx
                or min(lat) < lats.min() - half_dy or max(lat) > lats.max() + half_dy):
            raise ValueError('Precipitation: source grid does not cover model clone')
        precipitation = next(v for v in ds.variables.values() if v.ndim == 3)
        if precipitation.dimensions[1:] != (lat_name, lon_name):
            raise ValueError('Precipitation: unexpected source dimension order')
        time_var = ds[precipitation.dimensions[0]]
        dates = netCDF4.num2date(time_var[:], time_var.units, calendar=getattr(time_var, 'calendar', 'standard'))
        years = np.array([d.year for d in dates])
        r0, r1 = int(source_row.min()), int(source_row.max() + 1)
        c0, c1 = int(source_col.min()), int(source_col.max() + 1)
        requested = range(start_year, end_year+1) if start_year is not None and end_year is not None else np.unique(years)
        for year in requested:
            if start_year is not None and year < start_year:
                continue
            if end_year is not None and year > end_year:
                continue
            #-Every day of the year exactly once, in order
            day_index = np.flatnonzero(years == year)
            days_in_year = (date(int(year) + 1, 1, 1) - date(int(year), 1, 1)).days
            expected = [(date(int(year), 1, 1) + timedelta(days=i)).isoformat() for i in range(days_in_year)]
            actual = [dates[i].strftime('%Y-%m-%d') for i in day_index]
            if actual != expected:
                raise ValueError(f'Precipitation: incomplete, duplicated, or unordered calendar year {year}')
            #-Missing or negative values on the nearest cells, day x clone cell
            bad = np.zeros((len(day_index), len(clone_rows)), dtype=bool)
            for start in range(0, len(day_index), DAY_BLOCK):
                part = day_index[start:start + DAY_BLOCK]
                values = np.ma.filled(precipitation[part, r0:r1, c0:c1], np.nan)[:, source_row - r0, source_col - c0]
                bad[start:start + len(part)] = ~np.isfinite(values) | (values < 0)
            missing = np.flatnonzero(bad.any(axis=1))
            rows.append(dict(year=int(year), status='unavailable' if len(missing) else 'usable',
                             remaining_missing_days=int(len(missing)), affected_model_cells=int(bad.any(axis=0).sum()),
                             dates=[dates[day_index[i]].strftime('%Y-%m-%d') for i in missing]))
    result = dict(scope='current_model_clone_only', source=str(nc_path), clone=str(clone_path), years=rows)
    atomic_json(output, result)
    failures = [r for r in rows if r['status'] == 'unavailable']
    if failures:
        details = '; '.join(f"{r['year']}: {r['remaining_missing_days']} days, first {r['dates'][0]}" for r in failures)
        raise ValueError(f'Precipitation: unavailable years on this basin after bounded interpolation: {details}. '
                         f'No years skipped. See {output}')
    return result

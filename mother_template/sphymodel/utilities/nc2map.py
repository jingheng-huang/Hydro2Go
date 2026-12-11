"""Daily NetCDF forcing on the model grid: P x PCF (glacier part P x GPCF) [-] and T + TEM [degC] per elevation
band, after the precipitation gradient P x exp(PG x dz) normalised to the basin total (PG [1/m], dz [m]) and the
lapse rate T + tlapse x dz [degC m-1]; values below -100 and NaN are filled from the nearest valid cell."""

import netCDF4 as nc 
import os
import numpy as np
import datetime
import json
import re
# Import pcraster before osgeo.gdal: the reverse order aborts the
# interpreter at exit (libc++ 'mutex lock failed', exit code 134).
import pcraster as pcr
from osgeo import gdal
from utilities.geo_process import reclassify_dem, interpolate_below_threshold, interpolate_nan_array



def _date_key(value):
    return (int(value.year), int(value.month), int(value.day))


def _expected_date_keys(startdate, enddate):
    keys = []
    curdate = startdate
    one_day = datetime.timedelta(days=1)
    while curdate <= enddate:
        keys.append(_date_key(curdate))
        curdate += one_day
    return keys


#-units of the vectorised date keys (integer counts only; others go through netCDF4.num2date)
_FAST_TIME_UNITS = {'days': 'D', 'day': 'D', 'd': 'D', 'hours': 'h', 'hour': 'h', 'h': 'h'}
_FAST_CALENDARS = ('standard', 'gregorian', 'proleptic_gregorian')


def _fast_date_keys(values, units, calendar):
    """Date keys of num2date(values, units, calendar) by numpy datetime64 arithmetic; None where that is
    not certain to give the same days (non-integer counts, other units or calendars, dates before 1583)."""
    calendar = str(calendar).strip().lower()
    if calendar not in _FAST_CALENDARS or np.ma.is_masked(values):
        return None
    values = np.asarray(np.ma.getdata(values))
    parts = str(units).strip().split(None, 2)
    if values.ndim != 1 or values.size == 0 or len(parts) < 3 or parts[1].lower() != 'since':
        return None
    step = _FAST_TIME_UNITS.get(parts[0].lower())
    if step is None or values.dtype.kind not in 'iuf':
        return None
    if values.dtype.kind == 'f':
        if not np.all(np.isfinite(values)) or not np.all(values == np.floor(values)) or np.abs(values).max() > 2 ** 52:
            return None
    counts = values.astype(np.int64)
    ref = nc.num2date(0, units=units, calendar=calendar)
    if (ref.hour, ref.minute, ref.second, ref.microsecond) != (0, 0, 0, 0):
        return None
    start = np.datetime64('{:04d}-{:02d}-{:02d}'.format(ref.year, ref.month, ref.day), step)
    days = (start + counts.astype('timedelta64[{}]'.format(step))).astype('datetime64[D]')
    if ref.year < 1583 or days.min() < np.datetime64('1583-01-01') or days.max() > np.datetime64('9999-12-31'):
        return None
    years = days.astype('datetime64[Y]').astype(np.int64) + 1970
    months = days.astype('datetime64[M]')
    month = months.astype(np.int64) % 12 + 1
    day = (days - months.astype('datetime64[D]')).astype(np.int64) + 1
    keys = list(zip(years.tolist(), month.tolist(), day.tolist()))
    sample = sorted({0, len(keys) - 1} | set(range(0, len(keys), max(1, len(keys) // 16))))
    dates = nc.num2date(values[sample], units=units, calendar=calendar)
    if [keys[i] for i in sample] != [_date_key(date) for date in dates]:
        return None
    return keys


def _time_date_keys(values, units, calendar):
    """[_date_key(date) for date in num2date(values, units, calendar)] (vectorised where certain)."""
    try:
        keys = _fast_date_keys(values, units, calendar)
    except Exception:  # noqa: BLE001 - anything unusual: num2date decides (and raises its own errors)
        keys = None
    if keys is None:
        keys = [_date_key(date) for date in nc.num2date(values, units=units, calendar=calendar)]
    return keys


def _read_netcdf_time_info(path, forcing):
    if not os.path.isfile(path):
        raise FileNotFoundError("{} NetCDF file not found: {}".format(forcing, path))
    with nc.Dataset(path, 'r') as ds:
        if 'time' not in ds.variables:
            raise ValueError("{} NetCDF has no time variable: {}".format(forcing, path))
        if 'Band1' not in ds.variables:
            raise ValueError("{} NetCDF has no Band1 variable: {}".format(forcing, path))
        time_var = ds.variables['time']
        units = getattr(time_var, 'units', None)
        if not units:
            raise ValueError("{} NetCDF time variable has no units: {}".format(forcing, path))
        calendar = getattr(time_var, 'calendar', 'standard')
        values = time_var[:]
        date_keys = _time_date_keys(values, units, calendar) if np.size(values) else []
        if not date_keys:
            raise ValueError("{} NetCDF time variable is empty: {}".format(forcing, path))

    duplicate_count = len(date_keys) - len(set(date_keys))
    return {
        'forcing': forcing,
        'path': path,
        'count': len(date_keys),
        'start': date_keys[0] if date_keys else None,
        'end': date_keys[-1] if date_keys else None,
        'date_keys': date_keys,
        'date_key_set': set(date_keys),
        'duplicate_count': duplicate_count,
    }


def validate_netcdf_time_axes(self):
    """Validate that active NetCDF forcings cover and align over the simulation period."""
    infos = []
    for forcing in ['Prec', 'Temp', 'Tmin', 'Tmax']:
        path = getattr(self, forcing + 'NC', None)
        if path:
            infos.append(_read_netcdf_time_info(path, forcing))
            #-the date keys of the file for _forcing_time_index (the same decoding)
            self.__dict__.setdefault('_NetcdfDateKeys', {})[(forcing, path)] = infos[-1]['date_keys']
    if not infos:
        return

    expected = _expected_date_keys(self.startdate, self.enddate)
    expected_set = set(expected)
    for info in infos:
        missing = [key for key in expected if key not in info['date_key_set']]
        if missing:
            first = missing[0]
            last = missing[-1]
            raise ValueError(
                "{} NetCDF does not fully cover the simulation period. "
                "Missing {} day(s), first {:04d}-{:02d}-{:02d}, last {:04d}-{:02d}-{:02d}: {}".format(
                    info['forcing'],
                    len(missing),
                    first[0], first[1], first[2],
                    last[0], last[1], last[2],
                    info['path'],
                )
            )
        if info['duplicate_count'] > 0:
            print(
                "Warning: {} NetCDF contains {} duplicate date(s): {}".format(
                    info['forcing'], info['duplicate_count'], info['path']
                )
            )
        info['simulation_date_keys'] = [key for key in info['date_keys'] if key in expected_set]

    reference = infos[0]['simulation_date_keys']
    reference_forcing = infos[0]['forcing']
    for info in infos[1:]:
        if info['simulation_date_keys'] != reference:
            raise ValueError(
                "{} NetCDF dates are not aligned with {} over the simulation period. "
                "Check the time coordinates before running SPHY.".format(
                    info['forcing'], reference_forcing
                )
            )

    counts = sorted(set(info['count'] for info in infos))
    if len(counts) > 1:
        summary = "; ".join(
            "{} count={} span={:04d}-{:02d}-{:02d}..{:04d}-{:02d}-{:02d}".format(
                info['forcing'],
                info['count'],
                info['start'][0], info['start'][1], info['start'][2],
                info['end'][0], info['end'][1], info['end'][2],
            )
            for info in infos
        )
        print(
            "Warning: NetCDF forcing files have different total time-axis lengths. "
            "The requested simulation period is aligned, but full-file spans differ: {}".format(summary)
        )


def _get_static_cache(self, pcr):
    if hasattr(self, '_nc2map_static_cache'):
        return self._nc2map_static_cache

    mask = pcr.readmap(self.clonefile)
    mask = pcr.pcr2numpy(mask, 0).astype(float)
    mask[mask == 0] = np.nan

    #-basin fraction F per cell: PG normalization preserves sum(P * F); None = equal cells
    basin_weight = None
    if self.BasinFracActive:
        basin_weight = np.asarray(self.BasinFrac_np, dtype=float)

    self._nc2map_static_cache = {
        'mask': mask,
        'basin_weight': basin_weight,
    }
    return self._nc2map_static_cache


def strip_band_suffix(value):
    """A forcing file name without a trailing ',band1'."""
    text = str(value).strip()
    return re.sub(r"\s*,\s*band1\s*$", "", text, flags=re.IGNORECASE).strip()


def _numeric_sequence(value):
    if isinstance(value, (list, tuple)):
        return [float(item) for item in value]
    raw = strip_band_suffix(value)
    try:
        parsed = json.loads(raw)
    except Exception:
        try:
            return [float(raw)]
        except ValueError:
            return None
    if isinstance(parsed, (int, float)):
        return [float(parsed)]
    if isinstance(parsed, list):
        return [float(item) for item in parsed]
    return None


def _resolve_input_path(self, value):
    raw = strip_band_suffix(value)
    path = raw if os.path.isabs(raw) else os.path.join(self.inpath, raw)
    return path


def _read_config_map_array(self, pcr_module, value, cache):
    path = _resolve_input_path(self, value)
    try:
        data = pcr_module.readmap(path)
    except Exception as exc:
        raise FileNotFoundError("Could not read map-valued SPHY config input: {}".format(path)) from exc
    array = pcr_module.pcr2numpy(data, np.nan).astype(float)
    return array * cache['mask']


def _band_mask_for_elevation(self, elevation_min, elevation_max, cache, cache_key):
    if cache_key not in cache:
        band_values = list(range(1, len(elevation_min) + 1))
        _, band_mask = reclassify_dem(
            self.demtiff,
            elevation_min,
            elevation_max,
            band_values,
            0,
            additional_tif=None,
        )
        cache[cache_key] = band_mask
    return cache[cache_key]


def _config_band_array(self, pcr_module, value, elevation_min, elevation_max, outbound_value, cache, band_cache_key):
    numeric_values = _numeric_sequence(value)
    if numeric_values is not None:
        if len(numeric_values) != len(elevation_min):
            raise ValueError(
                "Elevation-band config has {} value(s) but {} band(s): {}".format(
                    len(numeric_values),
                    len(elevation_min),
                    value,
                )
            )
        array, band_mask = reclassify_dem(
            self.demtiff,
            elevation_min,
            elevation_max,
            numeric_values,
            outbound_value,
            additional_tif=None,
        )
        #-cells outside the clone are filled from the nearest band cell, never the source of a fill
        array = np.where(np.isfinite(cache['mask']), array, outbound_value)
        return array, band_mask
    array = _read_config_map_array(self, pcr_module, value, cache)
    band_mask = _band_mask_for_elevation(self, elevation_min, elevation_max, cache, band_cache_key)
    return array, band_mask


def _config_scalar_or_map_array(self, pcr_module, value, cache):
    numeric_values = _numeric_sequence(value)
    if numeric_values is not None:
        if len(numeric_values) != 1:
            raise ValueError("Expected scalar-or-map config value, got: {}".format(value))
        return np.full_like(cache['mask'], numeric_values[0], dtype=float) * cache['mask']
    return _read_config_map_array(self, pcr_module, value, cache)


def _normalize_pg_precipitation(precipitation, correction_factor, mask, weights=None):
    """Rescale P x PG factor so that the daily clone total sum(P * F) is preserved (before PCF/GPCF).

    weights: basin fraction F per cell; None = equal cells.
    """
    precipitation = np.asarray(precipitation, dtype=float)
    correction_factor = np.asarray(correction_factor, dtype=float)
    valid = np.isfinite(mask) & (np.asarray(mask) != 0)
    if precipitation.shape != valid.shape or correction_factor.shape != valid.shape:
        raise ValueError("PG normalization arrays must match the model grid")
    raw = precipitation[valid]
    factors = correction_factor[valid]
    if not np.all(np.isfinite(raw)) or np.any(raw < 0):
        raise ValueError("PG normalization requires finite non-negative precipitation in the basin")
    if not np.all(np.isfinite(factors)) or np.any(factors <= 0):
        raise ValueError("PG normalization requires finite positive factors in the basin")
    result = np.full(precipitation.shape, np.nan, dtype=float)
    w = None
    if weights is not None:
        weights = np.asarray(weights, dtype=float)
        if weights.shape != valid.shape:
            raise ValueError("PG normalization weights must match the model grid")
        w = np.nan_to_num(weights[valid])
    total = np.sum(raw, dtype=np.float64) if w is None else np.sum(raw * w, dtype=np.float64)
    if total == 0:
        result[valid] = 0.0
        return result
    #-common scaling of the factors cancels in the normalization; avoids large products
    scaled_factors = factors / np.max(factors)
    weighted = raw * scaled_factors
    adjusted_total = np.sum(weighted, dtype=np.float64) if w is None else np.sum(weighted * w, dtype=np.float64)
    if not np.isfinite(total) or not np.isfinite(adjusted_total) or adjusted_total <= 0:
        raise ValueError("Invalid precipitation total during PG normalization")
    result[valid] = (weighted / adjusted_total) * total
    return result


def _get_precip_cache(self, cache):
    if 'p_correct_factors' not in cache:
        p_correct_factors, p_band_mask = _config_band_array(
            self,
            pcr,
            self.prcp_correction_factors,
            self.Pelevation_min,
            self.Pelevation_max,
            -999,
            cache,
            'p_band_mask',
        )
        glacier_p_correct_factors, _ = _config_band_array(
            self,
            pcr,
            self.glacier_prcp_correction_factors,
            self.Pelevation_min,
            self.Pelevation_max,
            -999,
            cache,
            'p_band_mask',
        )
        cache['p_correct_factors'] = interpolate_below_threshold(p_correct_factors, -900)
        cache['glacier_p_correct_factors'] = interpolate_below_threshold(glacier_p_correct_factors, -900)
        cache['p_band_mask'] = p_band_mask

    if self.pgradient_flag == 1 and 'pg_correction_factor' not in cache:
        #-cells outside every elevation band get the PG of the nearest band cell (as PCF/TEM)
        pg_gradients, _ = _config_band_array(
            self,
            pcr,
            self.prcp_gradients,
            self.Pelevation_min,
            self.Pelevation_max,
            -999,
            cache,
            'p_band_mask',
        )
        pg_gradients = interpolate_below_threshold(pg_gradients, -900) * cache['mask']
        demdiff_array = _read_dem_diff(self.p_dem_diff, cache['mask'], "Precipitation")
        #-PG [1/m]: factor exp(dz x PG), positive for any elevation difference dz
        pg_exponent = demdiff_array * pg_gradients
        cache['pg_correction_factor'] = np.exp(pg_exponent)
        cache['pg_gradients'] = pg_gradients
        cache['pg_demdiff'] = demdiff_array
        _report_precip_gradient_stats(self, cache['pg_correction_factor'], pg_gradients, demdiff_array)

    return cache


def _report_precip_gradient_stats(self, correction_factor, pg_gradients, demdiff_array):
    if getattr(self, '_pg_correction_stats_reported', False):
        return
    self._pg_correction_stats_reported = True

    finite_factor = correction_factor[np.isfinite(correction_factor)]
    finite_gradient = pg_gradients[np.isfinite(pg_gradients)]
    finite_demdiff = demdiff_array[np.isfinite(demdiff_array)]
    if finite_factor.size == 0:
        print("Warning: precipitation-gradient correction has no finite model cells.")
        return

    factor_percentiles = np.percentile(finite_factor, [0, 5, 50, 95, 100])
    gradient_percentiles = np.percentile(finite_gradient, [0, 50, 100]) if finite_gradient.size else [np.nan, np.nan, np.nan]
    demdiff_percentiles = np.percentile(finite_demdiff, [0, 50, 100]) if finite_demdiff.size else [np.nan, np.nan, np.nan]
    message = (
        "Precipitation gradient uses exp(dz * PG), PG unit=1/m; daily basin-total normalization before PCF/GPCF. "
        "factor min/p05/median/p95/max = {:.3g}/{:.3g}/{:.3g}/{:.3g}/{:.3g}; "
        "PG min/median/max = {:.3g}/{:.3g}/{:.3g}; "
        "dz min/median/max = {:.1f}/{:.1f}/{:.1f} m.".format(
            factor_percentiles[0],
            factor_percentiles[1],
            factor_percentiles[2],
            factor_percentiles[3],
            factor_percentiles[4],
            gradient_percentiles[0],
            gradient_percentiles[1],
            gradient_percentiles[2],
            demdiff_percentiles[0],
            demdiff_percentiles[1],
            demdiff_percentiles[2],
        )
    )
    print(message)
    _write_precip_gradient_report(self, [message])
    if np.nanmin(finite_gradient) < 0:
        raise ValueError(
            "Negative precipitation-gradient values are not supported. "
            "Use non-negative PG values in 1/m and represent rain-shadow effects with PCF/GPCF or spatial factors."
        )
    if factor_percentiles[0] < 0.3 or factor_percentiles[4] > 3:
        warning = (
            "Precipitation-gradient correction factor is outside 0.3-3.0. "
            "This is reported as a warning only; check PG range and DEM difference."
        )
        print("Warning: " + warning)
        _write_precip_gradient_report(self, ["Warning: " + warning])


def _read_dem_diff(path, mask, label):
    """Model DEM - product DEM [m] on the model grid, masked to the clone; nodata cells take the nearest value."""
    demdiff_ds = gdal.Open(path)
    if demdiff_ds is None:
        raise FileNotFoundError("{} DEM-difference raster not found: {}".format(label, path))
    band = demdiff_ds.GetRasterBand(1)
    array = np.array(band.ReadAsArray(), dtype=float)
    nodata = band.GetNoDataValue()
    demdiff_ds = None
    if nodata is not None:
        array[array == nodata] = np.nan
    array[array <= -9999] = np.nan
    inside = np.isfinite(mask)
    gaps = inside & ~np.isfinite(array)
    if gaps.any():
        if not np.isfinite(array).any():
            raise ValueError("{} DEM-difference raster has no valid cell: {}".format(label, path))
        print("Warning: {} DEM difference {} has {} nodata cell(s) inside the model; the nearest valid "
              "difference is used there.".format(label, os.path.basename(path), int(gaps.sum())))
        array = np.where(gaps, interpolate_nan_array(array), array)
    return array * mask


def _forcing_time_table(self, forcing, ds):
    """{date key: first index} of a forcing NetCDF."""
    lookup = self.__dict__.setdefault('_ForcingTimeIndex', {})
    table = lookup.get(forcing)
    if table is None:
        keys = self.__dict__.get('_NetcdfDateKeys', {}).get((forcing, getattr(self, forcing + 'NC', None)))
        if keys is None:
            time_var = ds.variables['time']
            keys = _time_date_keys(time_var[:], time_var.units, getattr(time_var, 'calendar', 'standard'))
        table = {}
        for index, key in enumerate(keys):
            table.setdefault(key, index)
        lookup[forcing] = table
    return table


def _forcing_time_index(self, forcing, ds):
    """Index of the current day in a forcing NetCDF; the calendar day must exist (no nearest match)."""
    table = _forcing_time_table(self, forcing, ds)
    key = _date_key(self.curdate)
    if key not in table:
        raise ValueError(
            "{} NetCDF has no time step for {:04d}-{:02d}-{:02d}: {}".format(
                forcing, key[0], key[1], key[2], getattr(self, forcing + 'NC', '')
            )
        )
    return table[key]


def _write_precip_gradient_report(self, lines):
    """Append to output/precipitation_gradient_report.txt; the first write of a run starts a new file."""
    outpath = getattr(self, 'outpath', '')
    if not outpath:
        return
    try:
        os.makedirs(outpath, exist_ok=True)
        report_path = os.path.join(outpath, 'precipitation_gradient_report.txt')
        mode = 'a' if getattr(self, '_precip_gradient_report_started', False) else 'w'
        self._precip_gradient_report_started = True
        with open(report_path, mode, encoding='utf-8') as f:
            for line in lines:
                f.write(str(line).rstrip() + '\n')
    except OSError as exc:
        print("Warning: could not write precipitation gradient report: {}".format(exc))


def _get_temperature_cache(self, cache):
    if 't_correct_factors' not in cache:
        t_correct_factors, t_band_mask = _config_band_array(
            self,
            pcr,
            self.tem_corfactors,
            self.Televation_min,
            self.Televation_max,
            -999,
            cache,
            't_band_mask',
        )
        cache['t_correct_factors'] = interpolate_below_threshold(t_correct_factors, -900)
        cache['t_band_mask'] = t_band_mask
    if self.tgradient_flag == 1 and 't_lapse_correction' not in cache:
        demdiff_array = _read_dem_diff(self.t_dem_diff, cache['mask'], "Temperature")
        lapse_array = _config_scalar_or_map_array(self, pcr, self.temp_lapse_rate, cache)
        cache['t_lapse_correction'] = demdiff_array * lapse_array
    return cache


def _apply_temperature_correction(self, cache, z):
    zi = np.asarray(z) + cache['t_correct_factors']
    if self.tgradient_flag == 1:
        zi = zi + cache['t_lapse_correction']
    return zi * cache['mask']


def _capture_climate_bands(self, forcing, values, band_mask):
    """Keep today's corrected field for climate_output's elevation-band means."""
    if getattr(self, 'ClimateCSVFLAG', 0) == 1:
        if not hasattr(self, 'ClimateBandInputs'):
            self.ClimateBandInputs = {}
        self.ClimateBandInputs[forcing] = (np.array(values, dtype=float), band_mask)


def _forcing_dataset(self, forcing):
    """Open each forcing NetCDF once per run."""
    datasets = self.__dict__.setdefault('_ForcingDatasets', {})
    ds = datasets.get(forcing)
    if ds is None:
        ds = nc.Dataset(getattr(self, forcing + 'NC'), 'r')
        datasets[forcing] = ds
    return ds


#-Forcing days read per NetCDF call (at most FORCING_BLOCK_BYTES per forcing); the values of a day
# are the same as a single-day read.
FORCING_BLOCK_BYTES = 32 * 1024 ** 2
FORCING_BLOCK_MAX_DAYS = 3660


def _block_stop(self, forcing, ds, idx, days):
    """End (exclusive) of a block of at most `days` days from idx, not past the file or the last simulated day."""
    stop = min(ds.variables['Band1'].shape[0], idx + days)
    enddate = getattr(self, 'enddate', None)
    if enddate is not None:
        last = _forcing_time_table(self, forcing, ds).get(_date_key(enddate))
        if last is not None:
            stop = min(stop, max(idx + 1, last + 1))
    return stop


def _forcing_block(self, forcing, ds, idx):
    """The cached block of raw days that contains idx (read from idx on when it is not cached)."""
    blocks = self.__dict__.setdefault('_ForcingBlocks', {})
    block = blocks.get(forcing)
    if block is None or not (block[0] <= idx < block[1]):
        var = ds.variables['Band1']
        day_bytes = max(1, int(np.prod(var.shape[1:])) * max(var.dtype.itemsize, 8))
        days = int(min(FORCING_BLOCK_MAX_DAYS, max(1, FORCING_BLOCK_BYTES // day_bytes)))
        stop = _block_stop(self, forcing, ds, idx, days)
        # np.array of the masked block = its data, as np.array(var[idx]) of a single day
        block = blocks[forcing] = (idx, stop, np.array(var[idx:stop, :, :]))
    return block


def _forcing_day(self, forcing, ds, idx):
    """np.array(ds.variables['Band1'][idx, :, :]) from a cached block of days."""
    block = _forcing_block(self, forcing, ds, idx)
    return np.array(block[2][idx - block[0]])


def _forcing_days(self, forcing, ds, start, stop):
    """[_forcing_day(idx) for idx in range(start, stop)] as one array (days, ...)."""
    parts = []
    idx = start
    while idx < stop:
        block = _forcing_block(self, forcing, ds, idx)
        end = min(stop, block[1])
        parts.append(block[2][idx - block[0]:end - block[0]])
        idx = end
    return parts[0] if len(parts) == 1 else np.concatenate(parts)


def close_forcing_datasets(self):
    for ds in getattr(self, '_ForcingDatasets', {}).values():
        try:
            ds.close()
        except Exception:
            pass
    self._ForcingDatasets = {}
    self._ForcingBlocks = {}
    self._CorrectedBlocks = {}


#-Corrected forcing in blocks of days (at most CORRECTED_BLOCK_BYTES per forcing); the values are the
# same as day by day.
CORRECTED_BLOCK_BYTES = 16 * 1024 ** 2


def _filled_days(self, forcing, ds, idx, stop):
    """Raw days idx..stop-1 (float64) with values below -100 and NaN filled by interpolation, as day by day."""
    var = ds.variables['Band1']
    z = np.empty((stop - idx,) + tuple(var.shape[1:]), dtype=float)
    raw = _forcing_days(self, forcing, ds, idx, stop)
    z[...] = raw
    flat = raw.reshape(raw.shape[0], -1)
    for k in np.nonzero((flat < -100).any(axis=1) | np.isnan(flat).any(axis=1))[0]:
        day = np.array(raw[k])
        if (day < -100).any():
            day = interpolate_below_threshold(day, -100)
        if np.isnan(day).any():
            day = interpolate_nan_array(day)
        z[k] = day
    return z


def _correct_block(self, forcing, ds, idx, cache):
    """(start, stop, zi block, glacier block or None) of corrected days from idx on, or None (day by day)."""
    mask = cache['mask']
    var = ds.variables['Band1']
    cells = int(np.prod(var.shape[1:]))
    days = int(max(1, min(FORCING_BLOCK_MAX_DAYS, CORRECTED_BLOCK_BYTES // max(1, cells * 8 * 2))))
    stop = _block_stop(self, forcing, ds, idx, days)
    z = _filled_days(self, forcing, ds, idx, stop)
    if forcing.lower() == 'prec':
        cache = _get_precip_cache(self, cache)
        spatial = z
        if self.pgradient_flag == 1:
            spatial = _normalize_pg_block(z, cache['pg_correction_factor'], mask, cache['basin_weight'])
            if spatial is None:
                return None
        zi = spatial * cache['p_correct_factors'] * mask
        glacier = spatial * cache['glacier_p_correct_factors'] * mask
        return idx, stop, zi, glacier
    cache = _get_temperature_cache(self, cache)
    return idx, stop, _apply_temperature_correction(self, cache, z), None


def _normalize_pg_block(precipitation, correction_factor, mask, weights):
    """_normalize_pg_precipitation of every day of a block; None when a day would raise (the day-by-day
    path then raises on that day)."""
    correction_factor = np.asarray(correction_factor, dtype=float)
    valid = np.isfinite(mask) & (np.asarray(mask) != 0)
    #-C order, so the per-day sums equal the 1-D sums of _normalize_pg_precipitation to the last bit
    raw = np.ascontiguousarray(precipitation[:, valid])
    factors = correction_factor[valid]
    if not np.all(np.isfinite(raw)) or np.any(raw < 0):
        return None
    if not np.all(np.isfinite(factors)) or np.any(factors <= 0):
        return None
    w = None
    if weights is not None:
        w = np.nan_to_num(np.asarray(weights, dtype=float)[valid])
    total = np.sum(raw, axis=1, dtype=np.float64) if w is None else np.sum(raw * w, axis=1, dtype=np.float64)
    scaled_factors = factors / np.max(factors)
    weighted = raw * scaled_factors
    adjusted_total = (np.sum(weighted, axis=1, dtype=np.float64) if w is None
                      else np.sum(weighted * w, axis=1, dtype=np.float64))
    wet = total != 0
    if not np.all(np.isfinite(total)) or not np.all(np.isfinite(adjusted_total[wet])) or np.any(adjusted_total[wet] <= 0):
        return None
    result = np.full(precipitation.shape, np.nan, dtype=float)
    values = np.zeros(raw.shape)
    values[wet] = (weighted[wet] / adjusted_total[wet, None]) * total[wet, None]
    result[:, valid] = values
    return result


def _corrected_day(self, forcing, ds, idx, cache):
    """(zi, glacier_zi) of the day from the corrected block (fresh arrays), or None (day by day)."""
    blocks = self.__dict__.setdefault('_CorrectedBlocks', {})
    block = blocks.get(forcing)
    if block is False:
        return None
    if block is None or not (block[0] <= idx < block[1]):
        block = _correct_block(self, forcing, ds, idx, cache)
        blocks[forcing] = False if block is None else block
        if block is None:
            return None
    k = idx - block[0]
    return np.array(block[2][k]), (None if block[3] is None else np.array(block[3][k]))


#-Corrected forcing of the current day on the model grid
def netcdf2pcrDynamic(self, pcr, forcing):

    cache = _get_static_cache(self, pcr)
    mask = cache['mask']

    ds = _forcing_dataset(self, forcing)
    #-index of the current date (exact calendar-day match)
    idx = int(_forcing_time_index(self, forcing, ds))

    # Corrected day from the block of days, else corrected day by day
    corrected = _corrected_day(self, forcing, ds, idx, cache)
    if corrected is not None:
        zi, glacier_zi = corrected
    else:
        #-raw day with missing values (below -100, NaN) interpolated
        z = _forcing_day(self, forcing, ds, idx)
        z = interpolate_below_threshold(z, -100)
        z = interpolate_nan_array(z)
        if forcing.lower() == 'prec' :
            cache = _get_precip_cache(self, cache)
            #-PG redistributes the daily precipitation over the basin; PCF/GPCF are applied after it
            spatial_precip = np.asarray(z, dtype=float)
            if self.pgradient_flag == 1:
                spatial_precip = _normalize_pg_precipitation(
                    spatial_precip, cache['pg_correction_factor'], mask, cache['basin_weight'])
            zi = spatial_precip * cache['p_correct_factors'] * mask
            glacier_zi = spatial_precip * cache['glacier_p_correct_factors'] * mask
        else:
            #-Tmax and Tmin take the same corrections as the mean temperature
            cache = _get_temperature_cache(self, cache)
            zi = _apply_temperature_correction(self, cache, z)

    if forcing.lower() == 'prec' :
        cache = _get_precip_cache(self, cache)
        _capture_climate_bands(self, 'prec', zi, cache['p_band_mask'])
        glacier_zi[np.isnan(glacier_zi)] = -9999
        self.Prec_GLAC_Forcing = pcr.numpy2pcr(pcr.Scalar, glacier_zi, -9999)
    #-temperature (temp, tmax, tmin)
    else:
        cache = _get_temperature_cache(self, cache)
        _capture_climate_bands(self, forcing.lower(), zi, cache['t_band_mask'])
    zi[np.isnan(zi)] = -9999
    output = pcr.numpy2pcr(pcr.Scalar, zi, -9999)
    return output

#-NetCDF path of a forcing; the correction factors are read by sphy.py ([CLIMATE] precnetcdfinput,
# tempnetcdfinput; Tmin and Tmax use the temperature factors)
def getConfigNetcdf(self, config, forcing, section):
    setattr(self, forcing + 'NC', config.get(section, forcing + 'Netcdf'))

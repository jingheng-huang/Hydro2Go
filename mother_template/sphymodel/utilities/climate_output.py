"""Daily basin climate diagnostics (ClimateCSVFLAG) and climate maps (ClimateMapFLAG).

climate.csv: the corrected forcing the model used, as basin, non-glacier and glacier means, weighted
by F x (1 - f), F x f and F (f glacier fraction, F basin fraction). The glacier part uses GPCF and
the glacier temperature GLAC_T; Tmax/Tmin of the glacier part are shifted by GLAC_T - MOD_T.
climate_bands.csv: non-glacier means per elevation band (more than one band only).
climate_maps_<period>.nc: whole-cell precip (period sum, mm) and tair, tmax, tmin (period mean, degC).
"""
import csv
import json
import os

import numpy as np

from utilities import map_output

CLIMATE_FILE = 'climate.csv'
BANDS_FILE = 'climate_bands.csv'
METADATA_FILE = 'climate_metadata.json'
CLIMATE_COLUMNS = ['P_basin', 'P_nonglacier', 'P_glacier',
                   'T_basin', 'T_nonglacier', 'T_glacier',
                   'Tmax_basin', 'Tmax_nonglacier', 'Tmax_glacier',
                   'Tmin_basin', 'Tmin_nonglacier', 'Tmin_glacier']
BAND_VARIABLES = [('P', 'prec'), ('T', 'temp'), ('Tmax', 'tmax'), ('Tmin', 'tmin')]
MAP_FOLDER = 'climate_maps'
# name: (units, cell_methods, long_name); P is summed over the period, temperatures averaged.
MAP_VARIABLES = {
    'P': ('mm', 'time: sum', 'precipitation of the whole cell: corrected P x (1 - f) + glacier P x f'),
    'T': ('degC', 'time: mean', 'air temperature of the whole cell: T x (1 - f) + GLAC_T x f'),
    'Tmax': ('degC', 'time: mean', 'daily maximum air temperature of the whole cell: Tmax x (1 - f) + (Tmax + GLAC_T - T) x f'),
    'Tmin': ('degC', 'time: mean', 'daily minimum air temperature of the whole cell: Tmin x (1 - f) + (Tmin + GLAC_T - T) x f'),
}
MAP_PERIODS = (('D', 'daily'), ('M', 'monthly'), ('Y', 'annual'))
# Output names of the maps (NetCDF variable, PCRaster file prefix), as the water-balance precip.
MAP_NAMES = {'P': 'precip', 'T': 'tair', 'Tmax': 'tmax', 'Tmin': 'tmin'}


def init_maps(self, config):
    """ClimateMapFLAG / ClimateMapFreq of [WATER_BALANCE_OUTPUT]."""
    self.ClimateMapFLAG = config.getint('WATER_BALANCE_OUTPUT', 'ClimateMapFLAG')
    freq = config.get('WATER_BALANCE_OUTPUT', 'ClimateMapFreq')
    parts = {part for part in freq.upper().replace(' ', '').split('+') if part}
    if self.ClimateMapFLAG and (not parts or parts - {'D', 'M', 'Y'}):
        raise ValueError('[WATER_BALANCE_OUTPUT] ClimateMapFreq must combine D, M and Y with +, got {!r}.'.format(freq))
    self.ClimateMapFreq = parts
    self.ClimateMapAcc = {}


def remove_outputs(outpath):
    for name in (CLIMATE_FILE, BANDS_FILE, METADATA_FILE):
        path = os.path.join(outpath, name)
        if os.path.isfile(path):
            os.remove(path)


def _ratio(numerator, denominator):
    return numerator / denominator if denominator > 0 else np.nan


def climate_row(mask, glac_frac, precip, glacier_precip_cell, temps, glacier_t_offset_sum, weights=None):
    """Area-weighted basin, non-glacier and glacier means of one day.

    precip [mm]: non-glacier precipitation; glacier_precip_cell [mm over the cell]: glacier precipitation x f;
    glacier_t_offset_sum: sum(FRAC_GLAC x F x (GLAC_T - MOD_T)); weights: basin fraction F (None = 1).
    """
    if weights is None:
        f = np.where(mask, glac_frac, 0.0)
        land = np.where(mask, 1.0 - f, 0.0)
        n_cells = float(mask.sum())
        glacier_precip_w = np.where(mask, glacier_precip_cell, 0.0)
    else:
        g = np.where(mask, glac_frac, 0.0)
        #-weights in the dtype of the glacier fraction (float32 model maps)
        w = np.where(mask, np.nan_to_num(np.asarray(weights, dtype=float)), 0.0).astype(g.dtype)
        f = g * w
        land = np.where(mask, 1.0 - g, 0.0) * w
        n_cells = float(w.sum())
        glacier_precip_w = np.where(mask, glacier_precip_cell, 0.0) * w
    land_area, glac_area = float(land.sum()), float(f.sum())
    p_land = float(np.sum(np.where(mask, precip, 0.0) * land))
    p_glac = float(np.sum(glacier_precip_w))
    row = {
        'P_basin': _ratio(p_land + p_glac, n_cells),
        'P_nonglacier': _ratio(p_land, land_area),
        'P_glacier': _ratio(p_glac, glac_area),
    }
    for name in ('T', 'Tmax', 'Tmin'):
        values = temps.get(name)
        if values is None:
            row.update({name + '_basin': np.nan, name + '_nonglacier': np.nan, name + '_glacier': np.nan})
            continue
        values = np.where(mask, values, 0.0)
        t_land = float(np.sum(values * land))
        row[name + '_nonglacier'] = _ratio(t_land, land_area)
        #-glacier part at glacier elevation (cell value + GLAC_T - MOD_T), weighted by glacier area
        t_glac = float(np.sum(values * f)) + glacier_t_offset_sum
        row[name + '_glacier'] = _ratio(t_glac, glac_area)
        row[name + '_basin'] = _ratio(t_land + t_glac, n_cells)
    return row


def band_means(values, band_mask, weights=None):
    """Mean of each elevation band; weighted by the basin fraction when given."""
    if weights is None:
        return [float(np.nanmean(values[band_mask == band])) if np.any(band_mask == band) else np.nan
                for band in range(1, int(np.nanmax(band_mask)) + 1)]
    weights = np.nan_to_num(np.asarray(weights, dtype=float))
    means = []
    for band in range(1, int(np.nanmax(band_mask)) + 1):
        sel = (band_mask == band) & np.isfinite(values)
        w = weights[sel]
        means.append(float(np.sum(values[sel] * w) / np.sum(w)) if np.any(sel) and np.sum(w) > 0 else np.nan)
    return means


def band_row(captured, weights=None):
    """Band-mean columns for variables with more than one elevation band."""
    header, values = [], []
    for label, forcing in BAND_VARIABLES:
        if forcing not in captured:
            continue
        field, band_mask = captured[forcing]
        #-bands of the clone cells only
        band_mask = np.where(np.isfinite(field), band_mask, 0)
        means = band_means(field, band_mask, weights)
        if len(means) < 2:
            continue  # a single band only repeats the basin mean
        header += ['{}_band{}'.format(label, band) for band in range(1, len(means) + 1)]
        values += means
    return header, values


def _append(path, header, row):
    new = not os.path.exists(path)
    with open(path, 'a', newline='') as handle:
        writer = csv.writer(handle)
        if new:
            writer.writerow(header)
        writer.writerow(row)


def write_metadata(self, outpath, band_header):
    """Column definitions, units and weights of climate.csv / climate_bands.csv."""
    weighted = bool(getattr(self, 'BasinFracActive', False))
    weight_note = ('F x (1 - f), F x f and F, with F the in-basin fraction of the cell ([GENERAL] basin_fraction)'
                   if weighted else '(1 - f), f and 1 per cell (equal cell areas)')
    columns = {
        'year, month, day': 'model date (output years only)',
        'P_basin': 'mm/day; precipitation used by the water balance: P_nonglacier x (1 - f) + P_glacier x f, '
                   'basin mean (weight ' + ('F' if weighted else '1') + ' per cell)',
        'P_nonglacier': 'mm/day; corrected non-glacier precipitation (PG redistribution, PCF), mean over the '
                        'non-glacier area (weight ' + ('F x (1 - f)' if weighted else '1 - f') + ')',
        'P_glacier': 'mm/day; corrected glacier precipitation (PG redistribution, GPCF), mean over the glacier '
                     'area (weight ' + ('F x f' if weighted else 'f') + '); empty without glaciers',
        'T_basin': 'degC; area-weighted mean of T_nonglacier (non-glacier area) and T_glacier (glacier area): '
                   'it includes the glacier lapse-rate offset GLAC_T - MOD_T, so it is not the plain cell-mean '
                   'air temperature (BasinTair of the reporting table is)',
        'T_nonglacier': 'degC; corrected air temperature (TEM, TLAPSE to the model DEM) over the non-glacier area',
        'T_glacier': 'degC; glacier-hypsometry temperature GLAC_T used by the glacier module (model T plus the '
                     'glacier lapse rate x (GLAC_H - MOD_H)), weighted by glacier area; empty without glaciers',
        'Tmax_basin, Tmin_basin': 'degC; area-weighted means of the non-glacier and glacier parts like T_basin '
                                  '(glacier part shifted by GLAC_T - MOD_T)',
        'Tmax_nonglacier, Tmin_nonglacier': 'degC; means over the non-glacier area',
        'Tmax_glacier, Tmin_glacier': 'degC; cell Tmax/Tmin + GLAC_T - MOD_T, weighted by glacier area',
    }
    metadata = {
        'files': {CLIMATE_FILE: 'daily basin / non-glacier / glacier means of the forcing the model used',
                  BANDS_FILE: 'daily means per elevation band of the corrected non-glacier forcing (only with '
                              'more than one band)'},
        'weights': 'non-glacier, glacier and basin weights per cell: ' + weight_note + '; f = glacier fraction of '
                   'the cell (updated with glacier retreat)',
        'columns': columns,
        'band_columns': {name: 'mean of the corrected forcing over elevation band ' + name.split('_band')[-1]
                         + ' ([CLIMATE] p/t_elevation_min .. max)' for name in band_header},
    }
    with open(os.path.join(outpath, METADATA_FILE), 'w', encoding='utf-8') as handle:
        json.dump(metadata, handle, indent=2)


def report(self, pcr, precip, glacier_precip_cell, temp, tmax, tmin):
    if not self.output_active():
        return
    mask = pcr.pcr2numpy(pcr.scalar(self.clone), 0) > 0
    to_np = lambda field: pcr.pcr2numpy(pcr.scalar(field), np.nan)
    glac_frac = to_np(self.GlacFrac) if self.GlacFLAG else np.zeros(mask.shape)
    weights = _basin_weights(self)
    offset_sum = 0.0
    if self.GlacFLAG:
        table = self.GlacTable
        if weights is None:
            offset_sum = float(((table['GLAC_T'] - table['MOD_T']) * table['FRAC_GLAC']).sum())
        else:
            offset_sum = float(((table['GLAC_T'] - table['MOD_T']).to_numpy(dtype=float)
                                * table['FRAC_GLAC'].to_numpy(dtype=float)
                                * table['BASIN_FRAC'].to_numpy(dtype=float)).sum())
    temps = {'T': to_np(temp), 'Tmax': to_np(tmax), 'Tmin': to_np(tmin)}
    #-without the glacier module the glacier precipitation is the scalar 0
    glacier_precip = to_np(glacier_precip_cell) if self.GlacFLAG else np.zeros(mask.shape)
    row = climate_row(mask, np.nan_to_num(glac_frac), to_np(precip), glacier_precip, temps, offset_sum, weights)
    date = [self.curdate.year, self.curdate.month, self.curdate.day]
    _append(os.path.join(self.outpath, CLIMATE_FILE), ['year', 'month', 'day'] + CLIMATE_COLUMNS,
            date + [row[column] for column in CLIMATE_COLUMNS])

    #-elevation bands, captured by nc2map for each forcing read today
    header, values = band_row(getattr(self, 'ClimateBandInputs', {}), weights)
    if header:
        _append(os.path.join(self.outpath, BANDS_FILE), ['year', 'month', 'day'] + header, date + values)
    if not os.path.isfile(os.path.join(self.outpath, METADATA_FILE)):
        write_metadata(self, self.outpath, header)


def _basin_weights(self):
    """Basin fraction per cell (numpy, 0 outside the clone) or None when off."""
    if self.BasinFracActive:
        return self.BasinFrac_np
    return None


def glacier_t_offset_cell(self):
    """sum(FRAC_GLAC x (GLAC_T - MOD_T)) of the glacier rows of each cell (numpy, model grid)."""
    table = self.GlacTable
    mod_ids = table['MOD_ID'].to_numpy() if 'MOD_ID' in table.columns else table.index.to_numpy()
    mod_ids = np.asarray(mod_ids, dtype=float)
    contrib = ((table['GLAC_T'] - table['MOD_T']) * table['FRAC_GLAC']).to_numpy(dtype=float)
    ok = np.isfinite(mod_ids) & (mod_ids >= 0) & np.isfinite(contrib)
    ids = np.asarray(self.ModelID_1d, dtype=float)
    valid = np.isfinite(ids) & (ids >= 0)
    size = int(max(mod_ids[ok].max() if ok.any() else 0, ids[valid].max() if valid.any() else 0)) + 1
    sums = np.bincount(mod_ids[ok].astype(int), weights=contrib[ok], minlength=size)
    cell = np.zeros(ids.shape)
    cell[valid] = sums[ids[valid].astype(int)]
    return cell.reshape(self.ModelID.shape)


def report_maps(self, pcr, balance_precip, temp, tmax, tmin):
    """Accumulate the daily cell climate and write the maps at the end of each period."""
    if not self.output_active():
        return
    #-glacier part at the glacier elevation (GLAC_T - MOD_T, area weighted), also for Tmax and Tmin
    offset = (pcr.numpy2pcr(pcr.Scalar, glacier_t_offset_cell(self), np.nan) if self.GlacFLAG
              else pcr.scalar(0))
    fields = {'P': pcr.scalar(balance_precip), 'T': pcr.scalar(temp) + offset,
              'Tmax': pcr.scalar(tmax) + offset, 'Tmin': pcr.scalar(tmin) + offset}
    date = self.curdate
    next_day = date + self.datetime.timedelta(days=1)
    for key, period in MAP_PERIODS:
        if key not in self.ClimateMapFreq:
            continue
        acc = self.ClimateMapAcc.setdefault(period, {'days': 0, 'sum': {}})
        acc['days'] += 1
        for name, value in fields.items():
            acc['sum'][name] = acc['sum'][name] + value if name in acc['sum'] else value
        end = (period == 'daily' or (period == 'monthly' and next_day.month != date.month)
               or (period == 'annual' and next_day.year != date.year))
        if end:
            _write_climate_maps(self, pcr, period, acc)
            self.ClimateMapAcc[period] = {'days': 0, 'sum': {}}


def _write_climate_maps(self, pcr, period, acc):
    date = self.curdate
    start = {'daily': date, 'monthly': date.replace(day=1), 'annual': date.replace(month=1, day=1)}[period]
    label = {'daily': '%Y-%m-%d', 'monthly': '%Y-%m', 'annual': '%Y'}[period]
    folder = os.path.join(self.outpath, MAP_FOLDER)
    if not map_output.is_netcdf(self):
        os.makedirs(folder, exist_ok=True)
    nc_path = os.path.join(self.outpath, 'climate_maps_' + period + '.nc')
    for name, total in acc['sum'].items():
        units, cell_methods, long_name = MAP_VARIABLES[name]
        value = total if name == 'P' else total / acc['days']
        map_output.write(self, pcr, value, MAP_NAMES[name], period, start, nc_path,
                         os.path.join(folder, MAP_NAMES[name] + '_' + start.strftime(label) + '.map'),
                         units=units, long_name=long_name, cell_methods=cell_methods)

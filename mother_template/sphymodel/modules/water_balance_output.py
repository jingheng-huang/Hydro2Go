"""Water-balance outputs in output/water_balance ([WATER_BALANCE_OUTPUT]).

Maps (WaterBalanceMapFLAG, WaterBalanceMapFreq D/M/Y): water_balance_maps_<period>.nc (pcraster:
maps/<name>_<period>.map). CSV (WaterBalanceCSVFLAG, WaterBalanceCSVFreq): water_balance_<period>.csv
with basin means, column <name>_mm. Values in mm over the cell (CSV: over the basin); fluxes are
period sums, states the value on the last day of the period.
tws_land = swe + soil_water + capillary_store + groundwater + gw_delay_store + glacier_ice (per cell);
the CSV adds the basin states routing_store (routed water at the pits) and tws = tws_land + routing_store.
g = glacier fraction of the cell.
"""
import csv
import json
import os


# Fluxes (period sums); NetCDF variable / map prefix, CSV column name + '_mm'.
FLUX_NAMES = [
    'precip',                   # water-balance P: corrected P x (1 - g) + glacier P x g
    'rain',
    'snowfall',
    'snowmelt',                 # gross melt of the solid snow stores (land + glacier snowpack + pit release)
    'glacier_melt',             # glacier ice melt
    'et_actual',
    'et_potential',             # Kc x ETref x (1 - g), not reduced by snow cover
    'runoff_total',             # runoff_rain + runoff_snow + runoff_glacier + runoff_baseflow
    'runoff_rain',
    'runoff_snow',
    'runoff_glacier',           # GlacF x (ice melt + glacier snowmelt + rain on the glacier)
    'runoff_baseflow',
    'runoff_glacier_ice',       # ice-melt part of runoff_glacier; not an extra term
    'tws_land_change',          # storage_change_total + storage_change_gw_delay = P - ET - runoff - residual
    'storage_change_total',     # snow + soil + groundwater + glacier ice + capillary
    'storage_change_total_incl_area',
    'storage_change_snow',
    'storage_change_soil',
    'storage_change_groundwater',
    'storage_change_glacier_ice',   # glacier mass balance of the cell, mm w.e.
    'storage_change_capillary',
    'storage_change_gw_delay',  # (soil + glacier percolation) - groundwater recharge
    'area_shift_total',         # storage jump of the annual glacier-fraction update (soil + snow + capillary)
    'area_shift_soil',
    'area_shift_snow',
    'area_shift_capillary',
    'balance_residual',         # P - ET - runoff - tws_land_change
    'balance_residual_incl_area',
    # Gravitational snow redistribution, cell means: net = in + to_glacier - out;
    # basin means out = in + to_glacier + pit_release (pit_release is part of runoff_snow).
    'snow_redist_net',
    'snow_redist_out',
    'snow_redist_in',
    'snow_redist_to_glacier',
    'snow_redist_pit_release',
    # Solid snowpack budget (basin means):
    # snowfall + snow_refreeze - snowmelt - glacier_snow_to_ice = storage_change_snow_solid.
    'snowmelt_nonglacier',
    'snowmelt_on_glacier',      # melt of the snowpack on the glacier part, not ice melt
    'snow_refreeze',
    'glacier_snow_to_ice',
    'storage_change_snow_solid',
]
VARIABLES = [(name, name + '_mm') for name in FLUX_NAMES]

# Storage states, the value on the last day of each period (mm over the model cell).
STATE_NAMES = [
    'swe',              # solid snow + liquid water, non-glacier and glacier snowpacks
    'soil_water',       # (root zone + subsoil) x non-glacier fraction
    'capillary_store',  # capillary rise of the day, added to the root zone the next day
    'groundwater',      # Gw1 + Gw2
    'gw_delay_store',   # recharge-delay store GwRecharge x a / (1 - a), a = exp(-1 / deltaGw)
    'glacier_ice',      # FRAC_GLAC x ICE_DEPTH, mm w.e. over the cell
    'tws_land',         # sum of the states above
]
STATE_VARIABLES = [(name, name + '_mm') for name in STATE_NAMES]
STORAGE_PARTS = STATE_NAMES[:-1]

# CSV only: derivable from the maps or bookkeeping terms of the basin budgets.
CSV_ONLY = {
    'rain', 'storage_change_total', 'storage_change_total_incl_area', 'storage_change_snow',
    'storage_change_soil', 'storage_change_groundwater', 'storage_change_capillary',
    'storage_change_gw_delay', 'area_shift_soil', 'area_shift_snow', 'area_shift_capillary',
    'balance_residual_incl_area', 'snow_redist_out', 'snow_redist_in', 'snow_redist_to_glacier',
    'snow_redist_pit_release', 'snowmelt_nonglacier', 'snow_refreeze', 'glacier_snow_to_ice',
    'storage_change_snow_solid',
}
MAP_FLUXES = [name for name in FLUX_NAMES if name not in CSV_ONLY]
# Maps only, period means (0-1): snow cover of the non-glacier part (snow_cover.cell_scf_maps).
MEAN_MAP_NAMES = ['scf', 'scf_subgrid']

# long_name of the map variables (mm over the in-basin part of the cell unless stated).
LONG_NAMES = {
    'precip': 'precipitation: corrected P x (1 - glacier fraction) + glacier P x glacier fraction',
    'snowfall': 'snowfall, non-glacier and glacier part',
    'snowmelt': 'gross melt of the solid snow stores (non-glacier, glacier snowpack, pit release)',
    'snowmelt_on_glacier': 'melt of the snowpack on the glacier part (not ice melt)',
    'glacier_melt': 'glacier ice melt',
    'et_actual': 'actual evapotranspiration of the non-glacier part',
    'et_potential': 'potential evapotranspiration Kc x ETref x (1 - glacier fraction)',
    'runoff_total': 'total runoff generated in the cell (rain + snow + glacier + baseflow)',
    'runoff_rain': 'runoff from rain',
    'runoff_snow': 'runoff from snowmelt (non-glacier snowpack)',
    'runoff_glacier': 'glacier-area runoff GlacR (ice melt, glacier snowmelt, rain on the glacier)',
    'runoff_baseflow': 'baseflow',
    'runoff_glacier_ice': 'ice-melt part of runoff_glacier',
    'snow_redist_net': 'net gravitational snow redistribution (in + to glacier - out)',
    'storage_change_glacier_ice': 'change of glacier ice (ice only, without the glacier snowpack)',
    'tws_land_change': 'change of tws_land from the fluxes (precip - et_actual - runoff_total - residual)',
    'area_shift_total': 'storage jump of the annual glacier-fraction update (soil, snow, capillary)',
    'balance_residual': 'water-balance residual (per cell: snow redistribution and ice moved by the '
                        'annual glacier update; basin ~0)',
    'swe': 'snow water equivalent, non-glacier and glacier snowpack (solid + liquid)',
    'soil_water': 'soil water (root zone + subsoil) of the non-glacier part',
    'capillary_store': 'capillary rise of the day, added to the root zone the next day',
    'groundwater': 'groundwater storage Gw1 + Gw2',
    'gw_delay_store': 'recharge-delay store (percolated, not yet recharged)',
    'glacier_ice': 'glacier ice, mm w.e. over the cell',
    'tws_land': 'terrestrial water storage on the cell (sum of the six storages, without the routing store)',
    'scf': 'snow-covered share of the non-glacier part: share of days with local SWE >= the SCF '
           'thresholds (mean over the thresholds), as in the calibrated SCF',
    'scf_subgrid': 'sub-grid (relief based) snow-covered share of the non-glacier part, period mean',
}

# Basin states of the CSV only (no map): routing storage and basin water storage.
BASIN_STATE_COLUMNS = ['routing_store_mm', 'tws_mm']


def _zero(pcr):
    return pcr.scalar(0)


def _normalize_freq(freq):
    if not freq:
        return ''
    return freq.upper().replace(' ', '')


def _check_freq(section, key, freq):
    """A frequency is D, M and/or Y joined with + (e.g. M+Y); anything else is an error."""
    parts = freq.split('+') if freq else []
    if not parts or any(part not in ('D', 'M', 'Y') for part in parts):
        raise ValueError('[{}] {} must combine D, M and Y with +, got {!r}.'.format(section, key, freq))


def init(self, config):
    self.WaterBalanceMapFreq = _normalize_freq(config.get('WATER_BALANCE_OUTPUT', 'WaterBalanceMapFreq'))
    self.WaterBalanceMapFLAG = config.getint('WATER_BALANCE_OUTPUT', 'WaterBalanceMapFLAG')
    self.WaterBalanceCSVFreq = _normalize_freq(config.get('WATER_BALANCE_OUTPUT', 'WaterBalanceCSVFreq'))
    self.WaterBalanceCSVFLAG = config.getint('WATER_BALANCE_OUTPUT', 'WaterBalanceCSVFLAG')
    if self.WaterBalanceMapFLAG:
        _check_freq('WATER_BALANCE_OUTPUT', 'WaterBalanceMapFreq', self.WaterBalanceMapFreq)
    if self.WaterBalanceCSVFLAG:
        _check_freq('WATER_BALANCE_OUTPUT', 'WaterBalanceCSVFreq', self.WaterBalanceCSVFreq)


def initial(self, pcr):
    self.WaterBalanceOutputPath = os.path.join(self.outpath, 'water_balance')
    self.WaterBalanceMapPath = os.path.join(self.WaterBalanceOutputPath, 'maps')
    os.makedirs(self.WaterBalanceOutputPath, exist_ok=True)
    #-every run starts new CSV files
    if self.WaterBalanceCSVFLAG:
        for period in ('daily', 'monthly', 'annual'):
            path = os.path.join(self.WaterBalanceOutputPath, 'water_balance_' + period + '.csv')
            if os.path.isfile(path):
                os.remove(path)
    from utilities import map_output
    if self.WaterBalanceMapFLAG and not map_output.is_netcdf(self):
        os.makedirs(self.WaterBalanceMapPath, exist_ok=True)
    if self.WaterBalanceCSVFLAG:
        _routing_setup(self, pcr)

    basin_weighted = bool(getattr(self, 'BasinFracActive', False))
    self.WaterBalanceMonthAcc = _new_accumulator(pcr)
    self.WaterBalanceYearAcc = _new_accumulator(pcr)
    self.WaterBalanceMonthCount = 0
    self.WaterBalanceYearCount = 0
    self.WaterBalanceMonthMean = {}
    self.WaterBalanceYearMean = {}

    metadata = {
        'units': ('mm over the basin polygon (basin-fraction weighted)' if basin_weighted
                  else 'mm over the active model clone'),
        'period_aggregation': 'daily fluxes and storage changes are summed to monthly or annual totals; '
                              'states are the value on the last day of the period',
        'formula': {
            'runoff_total': 'runoff_rain + runoff_snow + runoff_glacier + runoff_baseflow',
            'runoff_glacier': 'glacier-area runoff GlacR: ice melt + glacier snowmelt + rain on the glacier '
                              '(the GlacF share; the percolated share recharges groundwater and is in '
                              'runoff_baseflow)',
            'runoff_glacier_ice': 'ice-melt part of runoff_glacier (GlacF x ice melt); already included in '
                                  'runoff_glacier, not an additional term',
            'storage_change_total': 'storage_change_snow + storage_change_soil + storage_change_groundwater '
                                    '+ storage_change_glacier_ice + storage_change_capillary',
            'storage_change_total_incl_area': 'storage_change_total + area_shift_total',
            'storage_change_gw_delay': '(ActSubPerc + GlacPerc) - GwRecharge: change of the recharge-delay '
                                       'store gw_delay_store',
            'tws_land_change': 'storage_change_total + storage_change_gw_delay; '
                               'precip - et_actual - runoff_total - tws_land_change = balance_residual '
                               'and '
                               'tws_land(end) - tws_land(start) = tws_land_change + area_shift_total',
            'area_shift_total': 'storage jump of soil, snow and capillary store at the annual glacier-fraction '
                                'update (the non-glacier part of the cell changes; no water moves)',
            'balance_residual': 'precip - et_actual - runoff_total - storage_change_total - '
                                'storage_change_gw_delay. '
                                'Basin mean ~0. Per cell it holds the water moved between cells: '
                                '-snow_redist_net, and in the month of the annual glacier update the ice that '
                                'the geometry update moves between the cells of a glacier',
            'balance_residual_incl_area': 'balance_residual - area_shift_total',
            'et_actual': 'actual ET of the snow-free share of the non-glacier part of each cell, as mm over the '
                         'cell area; no ET from snow-covered ground or glaciers (no sublimation)',
            'et_potential': 'Kc x ETref x (1 - glacier fraction): potential ET of the non-glacier part as mm over '
                            'the cell area (same basis as et_actual; divide by (1 - glacier fraction) for mm over '
                            'the non-glacier area). Not reduced by snow cover, so et_actual / et_potential shows '
                            'the combined snow-cover and soil-moisture limitation',
            'snow_redist_net': 'snow_redist_in + snow_redist_to_glacier - snow_redist_out: negative where '
                               'snow is removed, positive where it is deposited',
            'snow_redist_out': 'non-glacier snow above SNOW/SnowMaxSWE that left the cell downhill (includes '
                               'snow_redist_pit_release); basin mean out = in + to_glacier + pit_release',
            'snow_redist_in': 'redistributed snow received on the non-glacier part of the cell',
            'snow_redist_to_glacier': 'redistributed snow received by the glacier snowpack of the cell',
            'snow_redist_pit_release': 'redistributed snow released at the outlet pit as snowmelt runoff (part '
                                       'of runoff_snow and snowmelt)',
            'snowmelt': 'gross melt of the solid snow stores: snowmelt_nonglacier + snowmelt_on_glacier + '
                        'snow_redist_pit_release. It includes liquid water that refroze into the snowpack and '
                        'melted again (snow_refreeze), so snowfall - snowmelt - storage_change_snow is not zero; '
                        'use the snow budget below',
            'snowmelt_nonglacier': 'melt of the non-glacier snowpack (SnowStore), as mm over the cell',
            'snowmelt_on_glacier': 'melt of the snowpack on the glacier part (SnowStore_GLAC), as mm over the '
                                   'cell; not glacier ice melt (glacier_melt)',
            'snow_refreeze': 'liquid water held in a snowpack (non-glacier and glacier) that refroze into the '
                             'solid store on days below 0 degC, plus the liquid water of the glacier snowpack '
                             'when it becomes ice at the annual glacier update',
            'glacier_snow_to_ice': 'glacier snowpack (snow and its liquid water) turned into glacier ice at the '
                                   'annual glacier update (GlacRetreat); leaves the snow store and enters '
                                   'storage_change_glacier_ice',
            'storage_change_snow': 'change of the snow storage: solid snow + liquid water held in the snowpack, '
                                   'non-glacier and glacier snowpack (the swe state); without area_shift_snow',
            'storage_change_snow_solid': 'change of the solid snow storage (non-glacier SnowStore + glacier '
                                         'SnowStore_GLAC); without area_shift_snow. storage_change_snow - '
                                         'storage_change_snow_solid is the change of the liquid water in '
                                         'snowpacks',
            'snow_budget': 'snowfall + snow_refreeze - snowmelt - glacier_snow_to_ice = storage_change_snow_solid '
                           '(basin means; per cell add snow_redist_net + snow_redist_pit_release)',
            'tws_land': 'swe + soil_water + capillary_store + groundwater + gw_delay_store + glacier_ice',
            'routing_store': 'CSV only: routed water on its way to the outlet(s), sum over the pits of '
                             'Q x kx / (1 - kx) days, mm over the basin',
            'tws': 'CSV only: tws_land + routing_store, the basin water storage',
        },
        'map_folder': 'water_balance/maps (pcraster), relative to the output folder',
        'map_format': getattr(self, 'MapFormat', 'netcdf'),
        'map_files': 'water_balance_maps_<daily|monthly|annual>.nc (map_format = netcdf; '
                     'pcraster: <map_name>_<period>.map in map_folder)',
        'map_enabled': bool(self.WaterBalanceMapFLAG),
        'map_frequency': self.WaterBalanceMapFreq if self.WaterBalanceMapFLAG else '',
        'csv_enabled': bool(self.WaterBalanceCSVFLAG),
        'csv_frequency': self.WaterBalanceCSVFreq if self.WaterBalanceCSVFLAG else '',
        'variables': [{'map_name': name if name not in CSV_ONLY else '', 'csv_column': column}
                      for name, column in VARIABLES],
        'state_variables': [{'map_name': name, 'csv_column': column, 'aggregation': 'value on the last day of the period'}
                            for name, column in STATE_VARIABLES]
                           + [{'map_name': '', 'csv_column': column, 'aggregation': 'value on the last day of the period'}
                              for column in BASIN_STATE_COLUMNS],
    }
    self.WaterBalanceStateLast = {}
    with open(os.path.join(self.WaterBalanceOutputPath, 'water_balance_metadata.json'), 'w') as f:
        json.dump(metadata, f, indent=2)


def storages(self, pcr, snow, soil, capillary, glacier):
    """{state name: map} of the day, mm over the cell, with tws_land their sum."""
    zero = _zero(pcr)
    decay = pcr.exp(-1 / self.deltaGw)
    values = {
        'swe': pcr.scalar(snow),
        'soil_water': pcr.scalar(soil),
        'capillary_store': pcr.scalar(capillary),
        'groundwater': self.Gw,
        'gw_delay_store': self.GwRecharge * decay / (1 - decay),
        'glacier_ice': pcr.scalar(glacier) if self.GlacFLAG else zero,
    }
    tws = zero
    for name in STORAGE_PARTS:
        tws = tws + values[name]
    values['tws_land'] = tws
    return values


def report(self, pcr, values, states=None):
    if not self.output_active():
        return
    for name, _column in VARIABLES:
        value = values.get(name, _zero(pcr))
        self.WaterBalanceMonthAcc[name] = self.WaterBalanceMonthAcc[name] + value
        self.WaterBalanceYearAcc[name] = self.WaterBalanceYearAcc[name] + value
    states = states or {}
    self.WaterBalanceStateLast = {name: states.get(name, _zero(pcr)) for name, _column in STATE_VARIABLES}
    #-snow cover of the day (maps only), accumulated for the period means
    scf_today = getattr(self, 'ScfCellToday', None) if self.WaterBalanceMapFLAG else None
    if scf_today is not None:
        for name, value in zip(MEAN_MAP_NAMES, scf_today):
            if value is not None:
                for acc in (self.WaterBalanceMonthMean, self.WaterBalanceYearMean):
                    acc[name] = acc[name] + value if name in acc else value

    self.WaterBalanceMonthCount += 1
    self.WaterBalanceYearCount += 1

    #-daily rows/maps only when D is in a frequency
    if 'D' in self.WaterBalanceCSVFreq or 'D' in self.WaterBalanceMapFreq:
        today = {name: values.get(name, _zero(pcr)) for name, _column in VARIABLES}
        means = {name: value for name, value in zip(MEAN_MAP_NAMES, scf_today or ()) if value is not None}
        _write_period(self, pcr, 'daily', self.curdate.year, self.curdate.month, 1, today, self.curdate.day,
                      means=means)

    dim = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    if self.calendar.isleap(self.curdate.year):
        dim[1] = 29
    is_month_end = self.curdate.day == dim[self.curdate.month - 1]

    ydays = 366 if self.calendar.isleap(self.curdate.year) else 365
    is_year_end = self.timecalc.julian(self)[0] == ydays

    if is_month_end:
        _write_period(self, pcr, 'monthly', self.curdate.year, self.curdate.month, self.WaterBalanceMonthCount,
                      self.WaterBalanceMonthAcc, means=_period_means(self.WaterBalanceMonthMean, self.WaterBalanceMonthCount))
        self.WaterBalanceMonthAcc = _new_accumulator(pcr)
        self.WaterBalanceMonthMean = {}
        self.WaterBalanceMonthCount = 0

    if is_year_end:
        _write_period(self, pcr, 'annual', self.curdate.year, '', self.WaterBalanceYearCount, self.WaterBalanceYearAcc,
                      means=_period_means(self.WaterBalanceYearMean, self.WaterBalanceYearCount))
        self.WaterBalanceYearAcc = _new_accumulator(pcr)
        self.WaterBalanceYearMean = {}
        self.WaterBalanceYearCount = 0


def _period_means(sums, days):
    return {name: total / max(days, 1) for name, total in sums.items()}


def _new_accumulator(pcr):
    return {name: _zero(pcr) for name, _column in VARIABLES}


def _write_period(self, pcr, period, year, month, days, acc, day=None, means=None):
    from utilities.reporting import basin_mean
    freq_key = {'daily': 'D', 'monthly': 'M'}.get(period, 'Y')
    label = str(year) + (('-' + str(month).zfill(2)) if month != '' else '') + \
        (('-' + str(day).zfill(2)) if day is not None else '')

    states = getattr(self, 'WaterBalanceStateLast', {})
    if self.WaterBalanceMapFLAG and freq_key in self.WaterBalanceMapFreq:
        from utilities import map_output
        date = self.datetime.date(year, month if month != '' else 1, day if day is not None else 1)
        nc_path = os.path.join(self.WaterBalanceOutputPath, 'water_balance_maps_' + period + '.nc')
        for name in MAP_FLUXES:
            map_output.write(self, pcr, acc[name], name, period, date, nc_path,
                             os.path.join(self.WaterBalanceMapPath, name + '_' + label + '.map'),
                             units='mm', long_name=LONG_NAMES[name], cell_methods='time: sum')
        for name in STATE_NAMES:
            if name in states:
                map_output.write(self, pcr, pcr.scalar(states[name]), name, period, date, nc_path,
                                 os.path.join(self.WaterBalanceMapPath, name + '_' + label + '.map'),
                                 units='mm', long_name=LONG_NAMES[name],
                                 cell_methods='time: point (last day of the period)',
                                 comment=map_output.STATE_COMMENT)
        for name, value in (means or {}).items():
            map_output.write(self, pcr, value, name, period, date, nc_path,
                             os.path.join(self.WaterBalanceMapPath, name + '_' + label + '.map'),
                             units='1', long_name=LONG_NAMES[name], cell_methods='time: mean')

    if self.WaterBalanceCSVFLAG and freq_key in self.WaterBalanceCSVFreq:
        row = {
            'period': period,
            'year': year,
            'month': month,
            'days': days,
        }
        date_columns = ['period', 'year', 'month', 'days']
        if day is not None:
            row['day'] = day
            date_columns = ['period', 'year', 'month', 'day', 'days']
        for name, column in VARIABLES:
            row[column] = basin_mean(self, pcr, acc[name])
        for name, column in STATE_VARIABLES:
            row[column] = basin_mean(self, pcr, states[name]) if name in states else ''
        if 'tws_land' in states:
            routing = _routing_mm(self, pcr)
            row['routing_store_mm'] = routing
            row['tws_mm'] = row['tws_land_mm'] + routing
        else:
            row['routing_store_mm'] = row['tws_mm'] = ''
        _append_csv(
            os.path.join(self.WaterBalanceOutputPath, 'water_balance_' + period + '.csv'),
            date_columns + [column for _name, column in VARIABLES]
            + [column for _name, column in STATE_VARIABLES] + BASIN_STATE_COLUMNS,
            row,
        )



def _append_csv(path, header, row):
    exists = os.path.exists(path)
    with open(path, 'a', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=header)
        if not exists:
            writer.writeheader()
        writer.writerow(row)


def _routing_setup(self, pcr):
    """Pits of the routing network and the in-basin area [m2] for routing_store."""
    if getattr(self, 'RoutingAreaM2', None) is not None:
        return
    self.RoutingPits = pcr.pit(self.FlowDir) != 0
    self.RoutingAreaM2 = pcr.cellvalue(pcr.maptotal(pcr.ifthen(self.clone, self.CellAreaEff)), 1)[0]


def _routing_mm(self, pcr):
    """Routed water on its way to the outlet(s) [mm over the basin]."""
    storage = pcr.ifthen(self.RoutingPits, self.QRAold * self.kx / (1 - self.kx) * 86400.)
    volume = pcr.cellvalue(pcr.maptotal(storage), 1)[0]
    return volume / self.RoutingAreaM2 * 1000. if self.RoutingAreaM2 > 0 else 0.0

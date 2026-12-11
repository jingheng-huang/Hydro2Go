# The Spatial Processes in HYdrology (SPHY) model:
# A spatially distributed hydrological model 
# Copyright (C) 2013-2019  FutureWater
# Email: sphy@futurewater.nl
#
# Authors (alphabetical order):
# P. Droogers, J. Eekhout, W. Immerzeel, S. Khanal, A. Lutz, G. Simons, W. Terink
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.
import numpy as np
import os
try:
    from utilities.glacier_elevation_validation import validate_glacier_table_elevations
    from utilities import glacier_mass_balance
    from utilities.load_configure import read_map_or_float, safe_numeric_expression
    from utilities.melt_temperature import negative_degrees, positive_degrees
except ModuleNotFoundError as exc:
    if exc.name != 'utilities':
        raise
    from mother_template.sphymodel.utilities.glacier_elevation_validation import validate_glacier_table_elevations
    from mother_template.sphymodel.utilities import glacier_mass_balance
    from mother_template.sphymodel.utilities.load_configure import read_map_or_float, safe_numeric_expression
    from mother_template.sphymodel.utilities.melt_temperature import negative_degrees, positive_degrees
print('glacier module imported')

# Glacier map attributes (CF units, long name); fractions and areas refer to the in-basin part of the cell.
GLACIER_MAP_ATTRS = {
    'glacier_fraction': ('1', 'glacier fraction of the in-basin part of the cell'),
    'glacier_area': ('m2', 'glacier area in the cell: sum over the glacier rows of FRAC_GLAC x in-basin cell area'),
    'ice_volume': ('m3', 'glacier ice in the cell, water equivalent: sum over the glacier rows of FRAC_GLAC x '
                         'ICE_DEPTH x in-basin cell area'),
    'ice_thickness': ('m', 'mean ice thickness of the glacier part of the cell, water equivalent: '
                           'ice_volume / glacier_area'),
}


def report_glacier_maps(self, pcr):
    """Write the glacier geometry of the current date ([GLACIER] glacier_maps = 1)."""
    import pandas as pd
    from utilities import map_output
    table = self.GlacTable
    area = table['FRAC_GLAC'].to_numpy(dtype=float) * _row_cell_area(self, table)
    rows = pd.DataFrame({'area': area, 'volume': area * table['ICE_DEPTH'].to_numpy(dtype=float)}, index=table.index)
    cells = rows.groupby(rows.index).sum()
    values = {'glacier_fraction': self.GlacFrac}
    for name, column in (('glacier_area', 'area'), ('ice_volume', 'volume')):
        grid = np.zeros(self.ModelID_1d.shape)
        grid[self.GlacierKeys] = cells[column].to_numpy()
        values[name] = pcr.ifthen(self.clone, pcr.numpy2pcr(pcr.Scalar, grid.reshape(self.ModelID.shape), self.MV))
    values['ice_thickness'] = pcr.ifthenelse(values['glacier_area'] > 0,
                                             values['ice_volume'] / pcr.max(values['glacier_area'], 1e-9), 0)
    for name, (units, long_name) in GLACIER_MAP_ATTRS.items():
        map_output.write(self, pcr, values[name], name, 'instant', self.curdate,
                         self.outpath + 'glacier_maps.nc',
                         self.outpath + name + '_' + self.curdate.strftime('%Y%m%d') + '.map',
                         units=units, long_name=long_name,
                         cell_methods='time: point (state at the end of the day: first output day, day after '
                                      'the annual geometry update)')


def annual_mass_statistics(table, cell_area):
    """Per-glacier volume change [m3 w.e.], start, end and inventory area [m2] and specific balance [m w.e.].

    cell_area: scalar cell area or per-row in-basin cell area (CELL_AREA) [m2].
    """
    work = table[['GLAC_ID', 'dMelt']].copy()
    work['Area_start_entire_gla'] = table['FRAC_GLAC'] * cell_area
    work['Area_entire_gla'] = table['FRAC_GLAC_new'] * cell_area
    work['Area_reference_entire_gla'] = table['gla_start_extent'] * cell_area
    grouped = work.groupby('GLAC_ID').sum(min_count=1)
    grouped = grouped.rename(columns={'dMelt': 'Volume_change_entire_gla'})
    grouped['Mass_entire_gla'] = grouped['Volume_change_entire_gla'].divide(
        grouped['Area_start_entire_gla'].where(grouped['Area_start_entire_gla'] > 0))
    return grouped


def _read_scalar_map_or_expression(self, pcr, config, section, option):
    """A number, an arithmetic expression of numbers (ddfg = 6 * 1.2) or a map file name."""
    try:
        return safe_numeric_expression(config.get(section, option).strip())
    except (ValueError, SyntaxError, TypeError):
        return read_map_or_float(self, pcr, config, section, option)


#-Cell glacier fraction after rescaling an over-full cell (see limit_cell_glacier_fraction).
GLAC_FRAC_CELL_TARGET = 1. - 1e-12


def limit_cell_glacier_fraction(frac, mod_ids):
    """Scale the row fractions of every model cell whose sum exceeds 1 to GLAC_FRAC_CELL_TARGET.

    Returns (fractions, mask of rescaled rows, number of rescaled cells).
    """
    frac = np.asarray(frac, dtype=float).copy()
    _, group = np.unique(np.asarray(mod_ids), return_inverse=True)
    total = np.bincount(group, weights=frac)
    over = total > 1.
    rows = over[group]
    if not over.any():
        return frac, rows, 0
    # Slightly below 1, so that no summation order rounds the cell total above 1.
    frac[rows] = frac[rows] * (GLAC_FRAC_CELL_TARGET / total[group][rows])
    return frac, rows, int(over.sum())


def _apply_cell_fraction_limit(table, frac_col, depth_col, volume, cell_area, when):
    """Cap the cell glacier fraction at 1 in place, keeping the row ice volume (volume [m3 w.e.], cell_area [m2])."""
    frac, rows, n_cells = limit_cell_glacier_fraction(table[frac_col].to_numpy(dtype=float), table.index.to_numpy())
    if n_cells == 0:
        return 0
    old_frac = table[frac_col].to_numpy(dtype=float)
    depth = table[depth_col].to_numpy(dtype=float).copy()
    volume = np.asarray(volume, dtype=float)
    area = frac * cell_area
    depth[rows] = np.where(area[rows] > 0., volume[rows] / np.where(area[rows] > 0., area[rows], 1.), 0.)
    table[frac_col] = frac
    table[depth_col] = depth
    max_before = np.bincount(np.unique(table.index.to_numpy(), return_inverse=True)[1], weights=old_frac).max()
    print('Glacier fraction: {} model cell(s) had glacier fractions summing to more than 1 {} '
          '(max {:.4f}); rescaled to 1 with ice volume conserved.'.format(n_cells, when, max_before))
    return n_cells


#-Tolerance between glacier.csv BASIN_FRAC and the model basin_fraction.map.
BASIN_FRAC_TOLERANCE = 1e-3


def _row_basin_fraction(self, mod_ids):
    """(basin fraction of the model cell of every row, weighting active); f = 1 without weighting."""
    mod_ids = np.asarray(mod_ids)
    basin_np = getattr(self, 'BasinFrac_np', None)
    active = bool(getattr(self, 'BasinFracActive', False)) and basin_np is not None
    if not active:
        return np.ones(len(mod_ids), dtype=float), False
    frac_1d = np.asarray(basin_np, dtype=float).flatten()
    if frac_1d.shape != self.ModelID_1d.shape:
        raise ValueError('BasinFrac_np shape {} does not match the glacier ModelID map {}.'.format(
            frac_1d.shape, self.ModelID_1d.shape))
    valid = self.ModelID_1d != self.MV
    lookup = dict(zip(self.ModelID_1d[valid].astype(float).astype(np.int64).tolist(), frac_1d[valid].tolist()))
    return np.array([lookup.get(int(m), 0.) for m in mod_ids], dtype=float), True


def _set_row_cell_area(self):
    """Add BASIN_FRAC and CELL_AREA (in-basin area of the row's cell [m2]) to GlacTable.

    FRAC_GLAC of a basin-clipped glacier.csv refers to the in-basin part of the cell, so the row
    glacier area is FRAC_GLAC * CELL_AREA; clipped tables and basin-fraction weighting must go together.
    """
    table = self.GlacTable
    f_row, active = _row_basin_fraction(self, table['MOD_ID'].to_numpy())
    self.GlacHasBasinFrac = 'BASIN_FRAC' in table.columns
    if self.GlacHasBasinFrac:
        basin_frac = np.asarray(table['BASIN_FRAC'].to_numpy(dtype=float), dtype=float)
        if not np.all(np.isfinite(basin_frac)):
            raise ValueError('glacier.csv BASIN_FRAC has missing values; rerun glacier preprocessing.')
        diff = np.abs(basin_frac - f_row)
        if np.any(diff > BASIN_FRAC_TOLERANCE):
            if active:
                raise ValueError(
                    'glacier.csv BASIN_FRAC differs from basin_fraction.map by up to {:.4f} (> {}); '
                    'glacier.csv and basin_fraction.map come from different basin polygons or grids. '
                    'Rerun glacier preprocessing.'.format(float(diff.max()), BASIN_FRAC_TOLERANCE))
            raise ValueError(
                'glacier.csv is clipped to the basin polygon (BASIN_FRAC < 1) but basin-fraction weighting '
                'is off ([GENERAL] basin_fraction is blank); set basin_fraction = basin_fraction.map or '
                'rerun glacier preprocessing without basin clipping.')
    elif active:
        basin_1d = np.asarray(self.BasinFrac_np, dtype=float).flatten()
        clone_1d = getattr(self, '_GlacCloneMask1d', None)
        if clone_1d is None:
            clone_1d = basin_1d > 0.
        if np.any(basin_1d[clone_1d] < 1.):
            raise ValueError(
                'Basin-fraction weighting is active but glacier.csv has no BASIN_FRAC column '
                '(glacier.csv not clipped to the basin; rerun glacier preprocessing).')
    table['BASIN_FRAC'] = f_row
    table['CELL_AREA'] = self.cellArea * f_row


def _row_cell_area(self, table):
    """Per-row cell area [m2] of a glacier table: the CELL_AREA column, or the scalar cellArea."""
    if 'CELL_AREA' in table.columns:
        return table['CELL_AREA'].to_numpy(dtype=float)
    return self.cellArea


def _row_mapping(self):
    """(model-cell group of every row, raster key of every row, number of cells), cached per table size.

    Groups follow the sorted cell order of groupby(index).sum() and self.GlacierKeys.
    """
    n = len(self.GlacTable)
    cache = getattr(self, '_GlacRowMap', None)
    if cache is None or cache[0] != n:
        mod_ids = np.asarray(self.GlacTable.index, dtype=float)
        unique_ids, group = np.unique(mod_ids, return_inverse=True)
        keys = np.asarray(self.GlacierKeys, dtype=np.intp)
        if len(unique_ids) != len(keys):
            raise ValueError('Glacier table model IDs ({}) do not match the glacier cell keys ({}).'.format(
                len(unique_ids), len(keys)))
        cache = (n, group.astype(np.intp), keys[group], len(keys))
        self._GlacRowMap = cache
    return cache[1], cache[2], cache[3]


def _grid_map(self, pcr, cell_values):
    """Map per-glacier-cell values (GlacierKeys order) onto the model grid."""
    values = np.zeros(self.ModelID_1d.shape)
    values[self.GlacierKeys] = cell_values
    return pcr.numpy2pcr(pcr.Scalar, values.reshape(self.ModelID.shape), self.MV)


def _glacier_table_parameter(self, pcr, name, value):
    """GlacTable-aligned Series of a parameter given as a number or a map (sampled at the row's cell)."""
    column = f'__{name}_param'
    if column in self.GlacTable.columns:
        return self.GlacTable[column]
    try:
        values = pcr.pcr2numpy(value, self.MV).flatten()
    except Exception:
        if hasattr(value, 'loc'):
            return value
        self.GlacTable[column] = float(value)
        return self.GlacTable[column]

    model_ids = self.ModelID_1d.astype(float).astype(int)
    valid = values != self.MV
    lookup = {
        int(model_id): float(param_value)
        for model_id, param_value in zip(model_ids[valid], values[valid])
    }
    if 'MOD_ID' in self.GlacTable.columns:
        mod_ids = self.GlacTable['MOD_ID']
    else:
        mod_ids = self.GlacTable.index
    sampled = np.array([lookup.get(int(mod_id), np.nan) for mod_id in mod_ids], dtype=float)
    if np.isnan(sampled).any():
        in_clone = getattr(self, '_GlacCloneMask1d', np.ones(values.shape, dtype=bool))
        finite = values[np.isfinite(values) & valid & in_clone]
        fill_value = float(np.nanmedian(finite)) if finite.size else 0.0
        sampled = np.where(np.isnan(sampled), fill_value, sampled)
    self.GlacTable[column] = sampled
    return self.GlacTable[column]


#-init glacier processes
def init(self, pcr, config, pd):
    #-Table with glacier properties (U_ID,MOD_ID,GLAC_ID,MOD_H,GLAC_H,DEBRIS,FRAC_GLAC,ICE_DEPTH)
    self.GlacTable = pd.read_csv(os.path.join(self.inpath, config.get('GLACIER', 'GlacTable')))
    if self.report_control == 1:
        #-Glacier IDs for the daily per-glacier output; the list used goes to the output folder
        file_path = os.path.join(self.inpath, config.get('STATISTIC', 'choose_glacid_file'))
        self.choose_out_id_file = os.path.join(self.outpath, 'choose_glacid_used.csv')
        self.choose_out_id = []
        try:
            self.choose_out_id = list(pd.read_csv(file_path, header=None)[0])
        except (OSError, ValueError):
            pass
        if len(self.choose_out_id) == 0:
            self.choose_out_id = list(self.GlacTable['GLAC_ID'].unique())
            print(f"Warning: glacier ID file {file_path} is missing, empty or unparsable; reporting all glacier IDs in the clone box.")

    glacier_state_cols = ['MOD_T', 'GLAC_T', 'Prec_GLAC', 'Rain_GLAC', 'Snow_GLAC', 'PotSnowMelt_GLAC',\
                                'ActSnowMelt_GLAC', 'OldSnowStore_GLAC', 'SnowStore_GLAC', 'OldSnowWatStore_GLAC', 'SnowWatStore_GLAC',\
                                'MaxSnowWatStore_GLAC', 'OldTotalSnowStore_GLAC', 'TotalSnowStore_GLAC',\
                                'SnowR_GLAC', 'GlacMelt', 'GlacR', 'GlacPerc', 'SnowR_GLAC_Perc']
    cols = pd.DataFrame(0.0, index=self.GlacTable.index, columns=glacier_state_cols)
    self.GlacTable = pd.concat([self.GlacTable, cols], axis=1)
    #-sort on MOD_ID column
    self.GlacTable.sort_values(by='MOD_ID', inplace=True)
    #-read GlacID flag
    self.GlacID_flag = config.getint('GLACIER','GlacID_flag')
    #-read Glacier variables and split
    self.GlacVars = config.get('GLACIER','GlacVars').split(',')
    #-Glacier model-cell IDs on the clone grid
    self.ModelID = pcr.pcr2numpy(pcr.readmap(os.path.join(self.inpath, config.get('GLACIER', 'ModelID'))), self.MV) #-Nominal
    #-1-D model cell IDs; glacier arrays are indexed by linear raster keys (self.GlacierKeys)
    self.ModelID_1d = self.ModelID.flatten()
    #-Valid MOD_IDs: model cells inside the clone
    clone_mask_1d = pcr.pcr2numpy(self.clone, 0).flatten().astype(np.int8)
    in_clone_model_ids = self.ModelID_1d[(clone_mask_1d == 1) & (self.ModelID_1d != self.MV)]
    valid_model_ids = set(pd.Series(in_clone_model_ids).astype(int).tolist())

    #-Keep only the glacier rows of the clone
    self.GlacTable['MOD_ID'] = pd.to_numeric(self.GlacTable['MOD_ID'], errors='coerce')
    self.GlacTable = self.GlacTable.dropna(subset=['MOD_ID']).copy()
    self.GlacTable['MOD_ID'] = self.GlacTable['MOD_ID'].astype(int)
    original_rows = len(self.GlacTable)
    self.GlacTable = self.GlacTable[self.GlacTable['MOD_ID'].isin(valid_model_ids)].copy()
    removed_rows = original_rows - len(self.GlacTable)
    if len(self.GlacTable) == 0:
        raise ValueError(
            "No glacier rows are inside the current clone domain. "
            "Please check that GLACIER/GlacTable matches the current basin."
        )
    if removed_rows > 0:
        print(f"Info: removed {removed_rows} glacier rows outside current clone/model domain.")
    #-Elevations of every row, also of zero-area rows (0 * NaN would still spoil a cell sum)
    validate_glacier_table_elevations(self.GlacTable, 'GLACIER/GlacTable', active_only=False)
    #-Row cell area: in-basin area of the row's model cell (cellArea * basin fraction)
    self._GlacCloneMask1d = clone_mask_1d == 1
    _set_row_cell_area(self)

    if self.report_control == 1:
        valid_glac_ids = set(self.GlacTable['GLAC_ID'].unique())
        self.choose_out_id = [gid for gid in self.choose_out_id if gid in valid_glac_ids]
        pd.DataFrame(self.choose_out_id).to_csv(self.choose_out_id_file, header=None, index=False)

    #-Model cells that contain glacier area (FRAC_GLAC > 0)
    glac_cells = self.GlacTable.loc[self.GlacTable['FRAC_GLAC'] > 0, 'MOD_ID'].dropna()
    SelModelID = pd.unique(glac_cells.astype(int))
    #-Create keys for glacier cells (index in ModelID_1d where cell has glacier)
    self.GlacierKeys= np.ones(self.ModelID_1d.shape)* self.MV
    n = np.arange(self.ModelID_1d.size)
    clone_indices = n[clone_mask_1d == 1]
    model_ids_in_clone = self.ModelID_1d[clone_mask_1d == 1]
    iCnt= 0
    for ID in SelModelID:
        if ID in model_ids_in_clone:
            key = clone_indices[model_ids_in_clone == ID]
            self.GlacierKeys[iCnt] = key
        iCnt += 1
    self.GlacierKeys = self.GlacierKeys[self.GlacierKeys != self.MV]
    self.GlacierKeys = [int(float(x)) for x in self.GlacierKeys] #-make the index an integer
    #-Read the glacier parameters
    pars = ['DDFG','DDFDG','GlacF']
    for	i in pars:
        setattr(self, i, _read_scalar_map_or_expression(self, pcr, config, 'GLACIER', i))
    #-Monthly temperature lapse rate between model cell and glacier row [degC m-1]
    self.TLapse_table = pd.read_csv(self.inpath + config.get('GLACIER','glacier_tlapse_file'), header=None, index_col=0)
    #-Annual glacier geometry update on/off
    self.GlacRetreat = config.getint('GLACIER','GlacRetreat')
    #-Annual area change (modules/glacier_area.py) and the year up to which the geometry stays fixed
    self.GlacAreaMethod = config.get('GLACIER', 'glacier_area_method').strip().lower()
    self.GlacFreezeUntil = config.getint('GLACIER', 'glacier_freeze_until_year')
    #-glacTable_<date>.csv: per-row glacier table after every annual update
    self.GlacTableOutput = config.getint('GLACIER', 'glacier_table_output')
    #-Calendar-year mass balance: csv = glacMassBalance_<year>.csv, netcdf = glacier_mass_balance.nc
    self.GlacMassBalanceFormat = glacier_mass_balance.output_format(
        config.get('GLACIER', 'glacier_mass_balance_format'))
    #-glacier_maps.nc (glacier fraction, area, ice volume and thickness)
    self.GlacierMapFLAG = config.getint('GLACIER', 'glacier_maps')
    self.GlacierMapsStarted = False
    self.GlacVarsCSVStarted = False
    if self.GlacRetreat == 1:
        #-Get date for updating the glacier fraction (once a year)
        GlacUpdate = config.get('GLACIER', 'GlacUpdate').split(',')
        self.GlacUpdate = {}
        self.GlacUpdate['month'] = int(GlacUpdate[1])
        self.GlacUpdate['day'] = int(GlacUpdate[0])

#-initial glacier processes
def initial(self, pcr, pd):
    self.GlacTable.set_index('MOD_ID', inplace=True)
    #-A model cell is at most fully glacierized
    cell_area = _row_cell_area(self, self.GlacTable)
    _apply_cell_fraction_limit(
        self.GlacTable, 'FRAC_GLAC', 'ICE_DEPTH',
        self.GlacTable['FRAC_GLAC'].to_numpy(dtype=float) * self.GlacTable['ICE_DEPTH'].to_numpy(dtype=float) * cell_area,
        cell_area, 'in the input glacier table')
    #-Initial glacier snowpack: the [SNOW_INIT] values of the non-glacier part (number or map)
    for column, value in (('SnowStore_GLAC', self.SnowStore), ('SnowWatStore_GLAC', self.SnowWatStore)):
        if isinstance(value, (int, float)):
            self.GlacTable[column] = float(value)
        else:
            values_1d = pcr.pcr2numpy(value, self.MV).flatten()
            self.GlacTable.update(pd.DataFrame(data={column: values_1d[self.GlacierKeys]},
                                               index=self.ModelID_1d[self.GlacierKeys]))
    self.GlacTable['TotalSnowStore_GLAC']  = self.GlacTable['SnowStore_GLAC'] + self.GlacTable['SnowWatStore_GLAC']
    #-Glacier melt accumulated since the last annual update
    self.GlacTable['AccuGlacMelt'] = 0.
    #-Per-glacier mass at the previous 31 December (calendar-year mass balance)
    self.GlacCalendarMassPrev = None
    #-Calendar-year tables of the output years {year: table}, rewritten to glacier_mass_balance.nc
    self.GlacCalendarTables = {}
    #-Ice depth at the start of the update period; ICE_DEPTH itself changes every day
    self.GlacTable['ICE_DEPTH_PERIOD_START'] = self.GlacTable['ICE_DEPTH']
    self.GlacTable['ICE_DEPTH_INVENTORY'] = self.GlacTable['ICE_DEPTH']
    #-Initial glacier extent (reference area)
    if 'gla_start_extent' not in self.GlacTable:
        self.GlacTable['gla_start_extent'] = self.GlacTable['FRAC_GLAC']
    #-initialize the glacier fraction
    self.GlacFrac = _cell_map(self, pcr, self.GlacTable['FRAC_GLAC'])

    #-Map of the initial glacier fraction
    self.StartGlacFrac = _cell_map(self, pcr, self.GlacTable['gla_start_extent'])

    #-1-D masks for clean ice and debris-covered ice
    self.CImask = self.GlacTable['DEBRIS'] == 0
    self.DBmask = np.invert(self.CImask)
    #-Glacier ice at the start [mm w.e. over the cell]: bincount sum without the annual update, else the
    # groupby sum of the daily balance in sphy.py
    if self.GlacRetreat != 1:
        self.oldIceDepth = cell_total(self, pcr, 'ICE_DEPTH') * 1000
    else:
        self.oldIceDepth = cell_ice_mm(self, pcr)


def _cell_map(self, pcr, values):
    """Sum of a glacier-table column over the rows of each model cell, as a map on the clone."""
    grid = np.zeros(self.ModelID_1d.shape)
    grid[self.GlacierKeys] = values.groupby(values.index).sum()
    grid = grid.reshape(self.ModelID.shape)
    return pcr.ifthen(self.clone, pcr.numpy2pcr(pcr.Scalar, grid, self.MV))


def cell_ice_mm(self, pcr):
    """Glacier ice [mm w.e. over the cell]: sum over the rows of ICE_DEPTH [m] x FRAC_GLAC."""
    return _cell_map(self, pcr, self.GlacTable['ICE_DEPTH'] * self.GlacTable['FRAC_GLAC']) * 1000


#-dynamic glacier processes
def dynamic(self, pcr, Temp, Precip):
    """Daily glacier snow, melt and runoff of every glacier-table row (numpy arrays of GlacTable columns)."""
    gt = self.GlacTable
    group, row_key, n_cells = _row_mapping(self)
    n = len(gt)

    def col(name):
        return gt[name].to_numpy(dtype=float)

    def param(name, value):
        return np.broadcast_to(np.asarray(_glacier_table_parameter(self, pcr, name, value), dtype=float), (n,))

    ddfs, snowsc, tcrit = param('DDFS', self.DDFS), param('SnowSC', self.SnowSC), param('Tcrit', self.Tcrit)
    ddfg, ddfdg, glacf = param('DDFG', self.DDFG), param('DDFDG', self.DDFDG), param('GlacF', self.GlacF)

    #-Model-cell temperature and glacier precipitation forcing of every row; glacier temperature by lapse rate
    mod_t = pcr.pcr2numpy(Temp, self.MV).flatten()[row_key]
    prec = pcr.pcr2numpy(getattr(self, 'Prec_GLAC_Forcing', Precip), self.MV).flatten()[row_key]
    tlapse = float(self.TLapse_table.loc[self.curdate.month].iloc[0])
    glac_t = mod_t + (col('GLAC_H') - col('MOD_H')) * tlapse
    #-Snow and rain with the linear transition band of the snow module
    phase_width = self.TRain - tcrit
    if np.any(phase_width <= 0):
        raise ValueError('SNOW/TRain must be greater than SNOW/Tcrit for glacier rain-snow partitioning.')
    snow_frac = np.clip((self.TRain - glac_t) / phase_width, 0., 1.)
    snow = prec * snow_frac
    rain = prec * (1. - snow_frac)
    #-Degrees above and below 0 degC of the day ([SNOW] MeltTemperature)
    melt_method = self.SnowMeltTemperature
    half_range = None
    if melt_method == 'diurnal':
        half_range = pcr.pcr2numpy(self.TempHalfRange, np.nan).flatten()[row_key]
    tmelt = positive_degrees(glac_t, half_range, melt_method)

    #-Snow melt: today's snowfall joins the snowpack before melt; the remaining degree-days melt ice (below)
    old_snow_store = col('SnowStore_GLAC')
    pot_snow_melt = tmelt * ddfs
    meltable_snow = old_snow_store + snow
    act_snow_melt = np.minimum(meltable_snow, pot_snow_melt)
    snow_store = meltable_snow - act_snow_melt
    old_snow_wat_store = col('SnowWatStore_GLAC')
    #-Rain enters the snowpack only where snow existed at the start of the day (else it goes to GlacR/GlacPerc)
    rain_on_snowpack = np.where(old_snow_store > 0., rain, 0.)
    #-Refreezing of the liquid water ([SNOW] Refreeze, as snow.py)
    if self.SnowRefreeze == 'continuous':
        #-CFR x DDFS x degrees below 0 degC of the liquid water refreezes; the refrozen water does not
        # switch the ice melt of the day off
        snow_after_melt = snow_store
        liquid_total = old_snow_wat_store + act_snow_melt + rain_on_snowpack
        cfr = param('CFR', self.CFR)
        refreeze = np.minimum(cfr * ddfs * negative_degrees(glac_t, half_range, melt_method), liquid_total)
        snow_store = snow_store + refreeze
        liquid_total = liquid_total - refreeze
        max_snow_wat_store = snowsc * snow_store
        snow_wat_store = np.minimum(max_snow_wat_store, liquid_total)
        #-Snowpack outflow: the liquid water above the holding capacity
        release = liquid_total - snow_wat_store
    else:
        #-SPHY: below a daily mean of 0 degC the whole liquid store and the rain on the snowpack
        # refreeze; melt on such a day (diurnal melt temperature) leaves as outflow
        cold_day_melt = np.where(glac_t < 0., act_snow_melt, 0.)
        stored_melt = act_snow_melt - cold_day_melt
        freeze = glac_t < 0.
        frozen_rain = np.where(freeze, rain_on_snowpack, 0.)
        rain_on_snowpack = rain_on_snowpack - frozen_rain
        refreeze = np.where(freeze, old_snow_wat_store + frozen_rain, 0.)
        snow_store = np.where(freeze, snow_store + old_snow_wat_store + frozen_rain, snow_store)
        snow_after_melt = snow_store
        max_snow_wat_store = snowsc * snow_store
        snow_wat_store = np.minimum(max_snow_wat_store, old_snow_wat_store + stored_melt + rain_on_snowpack)
        snow_wat_store = np.where(freeze, 0., snow_wat_store)
        #-Snowpack outflow where the liquid store is full
        release_mask = snow_wat_store == max_snow_wat_store
        release = np.where(release_mask, stored_melt + rain_on_snowpack - (snow_wat_store - old_snow_wat_store),
                           0.) + cold_day_melt
    #-No cap on the glacier snow: it turns into ice at the annual geometry update
    old_total_snow_store = col('TotalSnowStore_GLAC')
    total_snow_store = snow_store + snow_wat_store
    #-GlacF splits the snowpack outflow into runoff and percolation
    snow_r = glacf * release
    snow_r_perc = (1. - glacf) * release

    #-Glacier melt: full melt where no snow, partial melt where the snowpack melted away today
    ci = np.asarray(self.CImask, dtype=bool)
    db = np.asarray(self.DBmask, dtype=bool)
    partial_melt = (meltable_snow > 0.) & (snow_after_melt == 0.)
    full_melt = (meltable_snow == 0.) & (snow_after_melt == 0.)
    with np.errstate(divide='ignore', invalid='ignore'):
        # degree-days left after melting the old and today's snow
        partial_degree_days = np.maximum(tmelt - act_snow_melt / ddfs, 0.)
    glac_melt = np.zeros(n)
    glac_melt = np.where(partial_melt & ci, partial_degree_days * ddfg, glac_melt)
    glac_melt = np.where(full_melt & ci, tmelt * ddfg, glac_melt)
    glac_melt = np.where(partial_melt & db, partial_degree_days * ddfdg, glac_melt)
    glac_melt = np.where(full_melt & db, tmelt * ddfdg, glac_melt)
    #-Melt limited to the ice left [ICE_DEPTH in m w.e.]; the ice loss is booked daily,
    # the glacier area changes only at the annual update
    ice_depth = col('ICE_DEPTH')
    max_melt = np.maximum(ice_depth * 1000., 0.)
    glac_melt = np.minimum(glac_melt, max_melt)
    ice_depth = np.maximum(ice_depth - glac_melt / 1000., 0.)
    accu_glac_melt = col('AccuGlacMelt') + glac_melt

    #-Glacier runoff and percolation; rain joins the melt only where no snowpack existed
    no_snow = old_snow_store == 0.
    melt_and_rain = np.where(no_snow, glac_melt + rain, glac_melt)
    glac_r = glacf * melt_and_rain
    glac_perc = (1. - glacf) * melt_and_rain

    #-Write the day's state and fluxes back to the glacier table
    updates = {
        'MOD_T': mod_t, 'GLAC_T': glac_t, 'Prec_GLAC': prec, 'Snow_GLAC': snow, 'Rain_GLAC': rain,
        'PotSnowMelt_GLAC': pot_snow_melt, 'ActSnowMelt_GLAC': act_snow_melt,
        'OldSnowStore_GLAC': old_snow_store, 'SnowStore_GLAC': snow_store,
        'MaxSnowWatStore_GLAC': max_snow_wat_store, 'OldSnowWatStore_GLAC': old_snow_wat_store,
        'SnowWatStore_GLAC': snow_wat_store, 'OldTotalSnowStore_GLAC': old_total_snow_store,
        'TotalSnowStore_GLAC': total_snow_store, 'SnowR_GLAC': snow_r, 'SnowR_GLAC_Perc': snow_r_perc,
        'GlacMelt': glac_melt, 'max_melt': max_melt, 'ICE_DEPTH': ice_depth, 'AccuGlacMelt': accu_glac_melt,
        'GlacR': glac_r, 'GlacPerc': glac_perc,
    }
    for name, values in updates.items():
        gt[name] = values

    #-Aggregate to the model grid: sum over the rows of a cell, weighted by glacier fraction
    frac = col('FRAC_GLAC')

    def cell_sum(values):
        return np.bincount(group, weights=values * frac, minlength=n_cells)

    Rain_GLAC = _grid_map(self, pcr, cell_sum(rain))
    self.reporting.reporting(self, pcr, 'TotGlacRain', Rain_GLAC)
    Snow_GLAC = _grid_map(self, pcr, cell_sum(snow))
    self.reporting.reporting(self, pcr, 'TotGlacSnow', Snow_GLAC)
    ActSnowMelt_GLAC = _grid_map(self, pcr, cell_sum(act_snow_melt))
    #-Water refrozen in the glacier snowpack today (part of snow_refreeze_mm)
    self.SnowRefreeze_GLAC = _grid_map(self, pcr, cell_sum(refreeze))
    #-Glacier snowpack turned into ice at the annual update (set by dynamic_reporting)
    self.GlacSnowToIce = 0.
    self.GlacSnowLiquidToIce = 0.
    self.TotalSnowStore_GLAC = _grid_map(self, pcr, cell_sum(total_snow_store))
    self.reporting.reporting(self, pcr, 'StorGlacSnow', self.TotalSnowStore_GLAC)
    SnowR_GLAC = _grid_map(self, pcr, cell_sum(snow_r))
    self.reporting.reporting(self, pcr, 'TotGlacSnowR', SnowR_GLAC)
    GlacMelt = _grid_map(self, pcr, cell_sum(glac_melt))
    self.reporting.reporting(self, pcr, 'TotGlacMelt', GlacMelt)
    if self.mm_rep_FLAG == 1 and self.GMelt_mm_FLAG == 1:
        self.GMeltSubBasinTSS.sample(self.reporting.upstream_mean(self, pcr, GlacMelt))
    GlacIceR = _grid_map(self, pcr, cell_sum(glac_r))
    self.reporting.reporting(self, pcr, 'TotGlacIceR', GlacIceR)
    #-Glacier runoff: ice melt and rain runoff plus snowpack outflow
    GlacR = GlacIceR + SnowR_GLAC
    self.reporting.reporting(self, pcr, 'TotGlacR', GlacR)
    SnowPerc = _grid_map(self, pcr, cell_sum(snow_r_perc))
    self.reporting.reporting(self, pcr, 'TotGlacSnowPerc', SnowPerc)
    GlacIcePerc = _grid_map(self, pcr, cell_sum(glac_perc))
    self.reporting.reporting(self, pcr, 'TotGlacIcePerc', GlacIcePerc)
    #-Glacier percolation: ice melt and rain percolation plus snowpack outflow
    GlacPerc = GlacIcePerc + SnowPerc
    self.reporting.reporting(self, pcr, 'TotGlacPerc', GlacPerc)

    #-Ice-melt runoff only: GlacF x ice melt (no glacier snowmelt, no rain); routed as GlacIceMeltRAtot
    self.GlacIceMeltR = _grid_map(self, pcr, cell_sum(glacf * glac_melt))

    #-Glacier ice storage [mm w.e. over the cell]
    self.reporting.reporting(self, pcr, 'StorGlacIce', _grid_map(self, pcr, cell_sum(ice_depth * 1000.)))

    return Rain_GLAC, Snow_GLAC, ActSnowMelt_GLAC, SnowR_GLAC, GlacMelt, GlacPerc, GlacR, GlacIceR


def cell_total(self, pcr, column):
    """Sum over the rows of each cell of column x FRAC_GLAC (the column's unit over the cell)."""
    group, _row_key, n_cells = _row_mapping(self)
    gt = self.GlacTable
    values = gt[column].to_numpy(dtype=float) * gt['FRAC_GLAC'].to_numpy(dtype=float)
    return _grid_map(self, pcr, np.bincount(group, weights=values, minlength=n_cells))


def add_snow(self, pcr, cell_snow):
    """Add solid snow [mm over the cell] from the snow module to the glacier snowpack of each cell.

    Every glacier row of a cell gets the depth cell_snow / cell glacier fraction (cell mean conserved).
    Returns the snow of cells without glacier rows, which could not be placed.
    """
    gt = self.GlacTable
    group, row_key, n_cells = _row_mapping(self)
    add_cell = np.nan_to_num(pcr.pcr2numpy(pcr.cover(pcr.scalar(cell_snow), 0), 0.).flatten(), nan=0.)
    frac = gt['FRAC_GLAC'].to_numpy(dtype=float)
    cell_frac = np.bincount(group, weights=np.where(frac > 0., frac, 0.), minlength=n_cells)
    has_glacier = np.zeros(add_cell.shape, dtype=bool)
    has_glacier[np.asarray(self.GlacierKeys, dtype=np.intp)] = cell_frac > 0.
    unplaced = np.where(has_glacier, 0., add_cell)
    if not np.any(add_cell[has_glacier] != 0.):
        return pcr.numpy2pcr(pcr.Scalar, unplaced.reshape(self.ModelID.shape), self.MV)
    row_cell_frac = cell_frac[group]
    depth = np.where((frac > 0.) & (row_cell_frac > 0.),
                     add_cell[row_key] / np.where(row_cell_frac > 0., row_cell_frac, 1.), 0.)
    for name in ('SnowStore_GLAC', 'TotalSnowStore_GLAC'):
        gt[name] = gt[name].to_numpy(dtype=float) + depth
    total_snow = gt['TotalSnowStore_GLAC'].to_numpy(dtype=float)
    self.TotalSnowStore_GLAC = _grid_map(self, pcr, np.bincount(group, weights=total_snow * frac, minlength=n_cells))
    return pcr.numpy2pcr(pcr.Scalar, unplaced.reshape(self.ModelID.shape), self.MV)

CALENDAR_MASS_BALANCE_FILE = glacier_mass_balance.CSV_PATTERN


def calendar_mass_snapshot(self, pd):
    """Per-glacier mass balance of the calendar year ending today (31 December), as the Hugonnet et al. (2021) periods.

    Glacier mass = ice + snow/firn on the glacier [m3 w.e.]; Mass_entire_gla is the specific balance over
    the start-of-year area [m w.e.]. Written as glacMassBalance_<year>.csv or glacier_mass_balance.nc.
    """
    gt = self.GlacTable
    cell_area = _row_cell_area(self, gt)
    area = gt['FRAC_GLAC'].to_numpy(dtype=float) * cell_area
    mass = area * (gt['ICE_DEPTH'].to_numpy(dtype=float) + gt['TotalSnowStore_GLAC'].to_numpy(dtype=float) / 1000.0)
    reference = gt['gla_start_extent'].to_numpy(dtype=float) * cell_area
    current = pd.DataFrame({'mass': mass, 'area': area, 'reference': reference},
                           index=pd.Index(gt['GLAC_ID'].to_numpy(), name='GLAC_ID')).groupby(level=0).sum()
    previous = self.GlacCalendarMassPrev
    self.GlacCalendarMassPrev = current
    if previous is None or not self.output_active():
        return None
    joined = current.join(previous, how='outer', rsuffix='_prev').fillna(0.0)
    volume_change = joined['mass'] - joined['mass_prev']
    start_area = joined['area_prev']
    result = pd.DataFrame({
        'GLAC_ID': joined.index.to_numpy(),
        'Volume_change_entire_gla': volume_change.to_numpy(),
        'Area_start_entire_gla': start_area.to_numpy(),
        'Area_entire_gla': joined['area'].to_numpy(),
        'Area_reference_entire_gla': np.maximum(joined['reference'].to_numpy(), joined['reference_prev'].to_numpy()),
    })
    result['Mass_entire_gla'] = glacier_mass_balance.specific_balance(result['Volume_change_entire_gla'],
                                                                      result['Area_start_entire_gla'])
    if self.GlacMassBalanceFormat == 'netcdf':
        tables = self.GlacCalendarTables
        tables[self.curdate.year] = result
        glacier_mass_balance.write(os.path.join(self.outpath, glacier_mass_balance.FILE_NAME), tables)
    else:
        result.to_csv(self.outpath + CALENDAR_MASS_BALANCE_FILE.format(year=self.curdate.year), index=False)
    return result


def _apply_area_settings(self, table, cell_area):
    """FRAC_GLAC_new and ICE_DEPTH_new of the annual update under glacier_freeze_until_year and glacier_area_method."""
    gt = self.GlacTable
    frac = gt['FRAC_GLAC'].to_numpy(dtype=float)
    cell = np.broadcast_to(np.asarray(cell_area, dtype=float), frac.shape)
    ice = gt['ICE_DEPTH'].to_numpy(dtype=float)
    volume = frac * cell * (ice + gt['TotalSnowStore_GLAC'].to_numpy(dtype=float) / 1000)
    if self.curdate.year < self.GlacFreezeUntil:
        table['FRAC_GLAC_new'] = frac
        if self.output_active():                     # the balance of an output year stays in the row
            area = frac * cell
            table['ICE_DEPTH_new'] = np.divide(volume, area, out=np.zeros(frac.shape), where=area > 0.)
        else:
            table['ICE_DEPTH_new'] = gt['ICE_DEPTH_INVENTORY'].to_numpy(dtype=float)
        return
    if self.GlacAreaMethod == 'row':
        _row_area_update(table, cell_area, 'after the {} glacier update'.format(self.curdate.strftime('%Y-%m-%d')))
        return
    from modules import glacier_area
    frac_new, depth_new = glacier_area.area_update(
        self.GlacAreaMethod, gt['GLAC_ID'].to_numpy(), frac, gt['ICE_DEPTH_PERIOD_START'], ice, volume, gt['GLAC_H'], cell,
        gt['gla_start_extent'], gt['ICE_DEPTH_INVENTORY'])
    table['FRAC_GLAC_new'] = frac_new
    table['ICE_DEPTH_new'] = depth_new


def _row_area_update(table, cell_area, when):
    """glacier_area_method = row (SPHY): FRAC_GLAC_new and ICE_DEPTH_new [m w.e.] of the annual update (cell_area [m2])."""
    #-Ablation and accumulation rows
    ablMask = table['dMelt'] < 0.
    #-Set the ablation and accumulation in the corresponding fields
    table['Accumulation'] = 0.
    table['Ablation'] = 0.
    table.loc[np.invert(ablMask),'Accumulation'] = table.loc[np.invert(ablMask), 'dMelt']
    table.loc[ablMask,'Ablation'] = table.loc[ablMask, 'dMelt']
    #-Set the ice volumes for the ablation UIDs
    table['V_ice_ablation'] = 0.
    table.loc[ablMask,'V_ice_ablation'] = table.loc[ablMask,'V_ice_t0']
    #-Calculate totals per Glacier ID
    GlacID_grouped = table.groupby('GLAC_ID').sum()
    GlacID_grouped = GlacID_grouped.loc[:,['dMelt', 'Accumulation', 'V_ice_ablation']]

    #-Glacier totals of dMelt, accumulation and ablation-row ice volume on every row of the glacier
    for column in ('dMelt', 'Accumulation', 'V_ice_ablation'):
        table[column + '_group'] = table['GLAC_ID'].map(GlacID_grouped[column]).fillna(0.)

    #-Ice redistribution in glaciers with a net loss: the accumulation of the gaining rows (donors) moves to
    # the losing rows (receivers) in proportion to their ice volume (mass conserving; docs/model_assumptions.md 1.4)
    donor_rows = (table['dMelt_group'] < 0.) & (table['dMelt'] > 0.)
    receiver_rows = (table['dMelt_group'] < 0.) & (table['dMelt'] <= 0.)

    table['Ice_redist'] = 0.
    table.loc[donor_rows,'Ice_redist'] = - table.loc[donor_rows, 'Accumulation']  # m3
    #-Total accumulation removed per glacier (same value on every row of the glacier).
    GlacID_grouped = table.loc[donor_rows].groupby('GLAC_ID').sum()
    table['Accumulation_group'] = table['GLAC_ID'].map(GlacID_grouped['Accumulation']).fillna(0.)
    #-Share of that volume for each receiving row, weighted by its ice volume.
    safe_denom = table.loc[receiver_rows, 'V_ice_ablation_group'].replace(0, np.nan)
    table.loc[receiver_rows, 'Ice_redist'] = (
        table.loc[receiver_rows, 'V_ice_ablation'] / safe_denom *
        table.loc[receiver_rows, 'Accumulation_group']
    ).fillna(0.)

    #-Update ice volume; V_ice_raw already holds this year's accumulation and ablation.
    table['V_ice_t1'] = table['V_ice_raw'] + table['Ice_redist']
    table['V_ice_t1'] = np.maximum(0., table['V_ice_t1'])

    #-Remove the intermediate columns
    table.drop(['Accumulation', 'Ablation', 'V_ice_ablation', 'dMelt_group',
                'Accumulation_group', 'V_ice_ablation_group', 'Ice_redist', 'V_ice_raw'],
               axis=1, inplace=True, errors='ignore')

    #-Area of the receiving rows scales with V^(1/1.375) (Bahr et al., 1997); k > 1 is possible, so the area can grow
    table['k'] = 1.0
    v0 = table['V_ice_t0'].to_numpy(dtype=float)
    v1 = table['V_ice_t1'].to_numpy(dtype=float)
    with np.errstate(divide='ignore', invalid='ignore'):
        ratio = np.where(np.abs(v0) < 1e-12, np.nan, v1 / v0)
    valid = np.isfinite(ratio) & (ratio >= 0)
    k = np.where(valid, np.power(np.where(valid, ratio, 0.), 1 / 1.375), 0.)
    table.loc[receiver_rows, 'k'] = k[np.asarray(receiver_rows, dtype=bool)]

    table['FRAC_GLAC_t1'] =  (table['FRAC_GLAC'] * table['k']).clip(upper=1)

    #-Update ice thickness
    denom = table['FRAC_GLAC_t1'] * cell_area
    table['ICE_DEPTH_new'] = np.where(denom > 0., table['V_ice_t1'] / denom, 0.)
    noIceMask = (table['ICE_DEPTH_new'] <=0.)

    #-Update glacier fraction
    table['FRAC_GLAC_new'] = table['FRAC_GLAC_t1']
    table.loc[noIceMask,'FRAC_GLAC_new'] = 0.
    #-k > 1 can push the cell sum above 1 (the clip limits single rows): rescale, keeping V_ice_t1
    _apply_cell_fraction_limit(table, 'FRAC_GLAC_new', 'ICE_DEPTH_new',
                               table['V_ice_t1'].to_numpy(dtype=float), cell_area, when)


def _report_glacier_ids(self, pd):
    """Daily glacier-area weighted mean of every GlacVars variable per glacier ID, appended to <var>.csv."""
    gt = self.GlacTable
    glac_ids = gt['GLAC_ID'].to_numpy()
    id_cache = getattr(self, '_GlacIdGroup', None)
    if id_cache is None or id_cache[0] != len(gt) or not np.array_equal(id_cache[1], glac_ids):
        unique_ids, inverse = np.unique(glac_ids, return_inverse=True)
        id_cache = self._GlacIdGroup = (len(gt), glac_ids.copy(), unique_ids, inverse.astype(np.intp))
    unique_ids, inverse = id_cache[2], id_cache[3]
    #-Weights: glacier area of the row in whole-cell units (FRAC_GLAC * basin fraction)
    frac = gt['FRAC_GLAC'].to_numpy(dtype=float)
    if 'BASIN_FRAC' in gt.columns:
        frac = frac * gt['BASIN_FRAC'].to_numpy(dtype=float)
    frac_sum = np.bincount(inverse, weights=frac, minlength=len(unique_ids))
    rows = {}
    with np.errstate(divide='ignore', invalid='ignore'):
        for v in self.GlacVars:
            weighted = np.bincount(inverse, weights=gt[v].to_numpy(dtype=float) * frac, minlength=len(unique_ids))
            rows[v] = np.nan_to_num(weighted / frac_sum, nan=0., posinf=0., neginf=0.)
    rows['FRAC_GLAC'] = frac_sum
    GlacTable_GLACid = pd.DataFrame(rows, index=unique_ids).transpose()  #-ID as columns and vars as index

    #-One row per day for the selected glaciers (report_total_control = 1)
    if self.report_control == 1:
        selected = GlacTable_GLACid[self.choose_out_id]
        for v in self.GlacVars:
            df = pd.DataFrame([selected.loc[v].to_numpy(dtype=float)], index=[self.curdate], columns=self.choose_out_id)
            if not self.GlacVarsCSVStarted:
                df.to_csv(self.outpath + v + '.csv', mode='w')
            else:
                df.to_csv(self.outpath + v + '.csv', mode='a', header=False)
        self.GlacVarsCSVStarted = True


def annual_update(self, pcr):
    """Annual glacier geometry update: new FRAC_GLAC and ICE_DEPTH, the glacier snowpack becomes ice."""
    self.dateAfterUpdate = self.curdate + self.datetime.timedelta(days=1)
    #-The whole glacier snowpack becomes ice [mm over the cell, fractions before the update]
    # (glacier_snow_to_ice_mm); its liquid water freezes with it (part of snow_refreeze_mm)
    self.GlacSnowToIce = pcr.scalar(self.TotalSnowStore_GLAC)
    self.GlacSnowLiquidToIce = cell_total(self, pcr, 'SnowWatStore_GLAC')
    #-Row volumes of the update period [m3 w.e.]
    GlacFracTable = self.GlacTable.loc[:,['U_ID', 'GLAC_ID','FRAC_GLAC','ICE_DEPTH','ICE_DEPTH_PERIOD_START']].copy()
    GlacFracTable['TotalSnowStore_GLAC'] = self.GlacTable['TotalSnowStore_GLAC']
    #-In-basin area of the row's model cell [m2]
    cell_area = _row_cell_area(self, self.GlacTable)
    GlacFracTable['CELL_AREA'] = cell_area
    GlacFracTable['V_ice_t0'] = GlacFracTable['FRAC_GLAC'] * GlacFracTable['ICE_DEPTH_PERIOD_START'] * cell_area
    GlacFracTable['V_ice_current'] = GlacFracTable['FRAC_GLAC'] * GlacFracTable['ICE_DEPTH'] * cell_area
    GlacFracTable['V_snow_to_ice'] = GlacFracTable['FRAC_GLAC'] * (GlacFracTable['TotalSnowStore_GLAC'] / 1000) * cell_area
    GlacFracTable['V_ice_raw'] = GlacFracTable['V_ice_current'] + GlacFracTable['V_snow_to_ice']
    GlacFracTable['dMelt'] = GlacFracTable['V_ice_raw'] - GlacFracTable['V_ice_t0']  #-volume change of the period
    area_denom = GlacFracTable['FRAC_GLAC'] * cell_area
    GlacFracTable['dMelt_meter'] = np.where(
        area_denom > 0.,
        GlacFracTable['dMelt'] / area_denom,
        0.,
    )
    #-Drop intermediate columns
    GlacFracTable.drop(['TotalSnowStore_GLAC', 'ICE_DEPTH_PERIOD_START', 'V_ice_current', 'V_snow_to_ice'], axis=1, inplace=True)

    #-FRAC_GLAC_new and ICE_DEPTH_new of the method ([GLACIER] glacier_area_method) or the geometry freeze
    _apply_area_settings(self, GlacFracTable, cell_area)

    #-Update the glacier table
    self.GlacTable['FRAC_GLAC'] = GlacFracTable['FRAC_GLAC_new']
    self.GlacTable['ICE_DEPTH'] = GlacFracTable['ICE_DEPTH_new']
    self.GlacTable['ICE_DEPTH_PERIOD_START'] = self.GlacTable['ICE_DEPTH']
    self.GlacTable['SnowStore_GLAC'] = 0.
    self.GlacTable['SnowWatStore_GLAC'] = 0.
    self.GlacTable['TotalSnowStore_GLAC'] = 0.
    self.GlacTable['Mass'] = GlacFracTable['dMelt_meter']
    GlacFracTable['gla_start_extent'] = self.GlacTable['gla_start_extent']
    mass_grouped = annual_mass_statistics(GlacFracTable, cell_area)
    for column in mass_grouped.columns:
        self.GlacTable[column] = self.GlacTable['GLAC_ID'].map(mass_grouped[column])

    #-New glacier fraction from the next time step on; sphy.py books the storage shift of the
    # reclassified area separately (area_shift_*)
    oldGlacFrac = self.GlacFrac
    self.GlacFrac = _cell_map(self, pcr, self.GlacTable['FRAC_GLAC'])
    self.reporting.reporting(self, pcr, 'GlacFracOld', oldGlacFrac)
    self.reporting.reporting(self, pcr, 'GlacFracNew', self.GlacFrac)
    self.reporting.reporting(self, pcr, 'GlacFracChange', self.GlacFrac - oldGlacFrac)

    #-The glacier snowpack left the snow storage
    self.TotalSnowStore = self.TotalSnowStore - self.TotalSnowStore_GLAC

    #-Reset the accumulated glacier melt for the next period
    self.GlacTable['AccuGlacMelt'] = 0.


def _write_glacier_table(self):
    """glacTable_<date>.csv on the day after the update (glacier_table_output = 1); usable as glacier.csv of a new run."""
    glac_csv = self.GlacTable.loc[
        :,
        [
            "U_ID",
            "GLAC_ID",
            "MOD_H",
            "GLAC_H",
            "DEBRIS",
            "FRAC_GLAC",
            "ICE_DEPTH",
            "Mass",
            "Mass_entire_gla",
            "Area_entire_gla",
            "Area_start_entire_gla",
            "Area_reference_entire_gla",
            "Volume_change_entire_gla",
            "gla_start_extent",
        ],
    ]
    glac_csv.insert(1, "MOD_ID", self.GlacTable.index)
    if self.GlacHasBasinFrac:
        glac_csv.insert(glac_csv.columns.get_loc("ICE_DEPTH") + 1, "BASIN_FRAC", self.GlacTable["BASIN_FRAC"])
    if self.output_active() and self.GlacTableOutput:
        glac_csv.to_csv(
            self.outpath + "glacTable_" + self.curdate.strftime("%Y%m%d") + ".csv",
            index=False,
        )


def dynamic_reporting(self, pcr, pd):
    #-Calendar-year glacier mass balance, aligned with the Hugonnet periods
    if self.GlacRetreat == 1 and self.curdate.month == 12 and self.curdate.day == 31:
        calendar_mass_snapshot(self, pd)
    #-Reporting for each glacier ID (output years only)
    if self.GlacID_flag and self.output_active():
        _report_glacier_ids(self, pd)
    #-Annual glacier geometry update
    if self.GlacRetreat == 1 and self.curdate.month == self.GlacUpdate['month'] and self.curdate.day == self.GlacUpdate['day']:
        annual_update(self, pcr)
    if self.GlacRetreat == 1 and self.curdate == self.dateAfterUpdate:
        _write_glacier_table(self)
    #-Glacier geometry maps ([GLACIER] glacier_maps): first output day and the day after every annual update
    if self.GlacierMapFLAG == 1 and self.output_active() and (
            not self.GlacierMapsStarted
            or (self.GlacRetreat == 1 and self.curdate == self.dateAfterUpdate)):
        report_glacier_maps(self, pcr)
        self.GlacierMapsStarted = True

"""Calendar-year glacier mass balance of a model run: glacMassBalance_<year>.csv or glacier_mass_balance.nc.

modules/glacier.py computes every 31 December (output years only) one table per glacier (GLAC_ID).
[GLACIER] glacier_mass_balance_format = csv writes one glacMassBalance_<year>.csv per year; netcdf
keeps all tables of the run in one NetCDF file, rewritten after every year:

    dimensions  year (int32, calendar year), glacier (int64 GLAC_ID, sorted union over the years)
    variables   (year, glacier) float64, zlib + shuffle:
                Volume_change_entire_gla  (m3 w.e.), Area_start_entire_gla (m2, 1 January),
                Area_entire_gla (m2, 31 December), Area_reference_entire_gla (m2, fixed inventory area),
                Mass_entire_gla (m w.e., Volume_change / Area_start, NaN where Area_start = 0)
                present (year, glacier) int8: 1 where the glacier has a row in that year's table
                (the other cells are NaN)

table(outpath, year) returns one year from either format with the same columns, rows (sorted by
GLAC_ID) and values.
"""
import os

import numpy as np
import pandas as pd

FILE_NAME = 'glacier_mass_balance.nc'
CSV_PATTERN = 'glacMassBalance_{year}.csv'
VARIABLES = ('Volume_change_entire_gla', 'Area_start_entire_gla', 'Area_entire_gla', 'Area_reference_entire_gla',
             'Mass_entire_gla')
COLUMNS = ('GLAC_ID',) + VARIABLES
PRESENT = 'present'
FORMATS = ('csv', 'netcdf')
_ATTRIBUTES = {
    'Volume_change_entire_gla': ('m3 w.e.', 'glacier mass change (ice + snow/firn on the glacier) over the '
                                            'calendar year, 1 January to 31 December'),
    'Area_start_entire_gla': ('m2', 'glacier area at the start of the year (previous 31 December)'),
    'Area_entire_gla': ('m2', 'glacier area at the end of the year (31 December)'),
    'Area_reference_entire_gla': ('m2', 'fixed reference area: the inventory area at the model start'),
    'Mass_entire_gla': ('m w.e.', 'specific balance: Volume_change_entire_gla / Area_start_entire_gla, NaN where '
                                  'Area_start_entire_gla = 0'),
}


def output_format(value):
    """[GLACIER] glacier_mass_balance_format: csv (blank) or netcdf."""
    value = str(value).strip().lower() or 'csv'
    if value not in FORMATS:
        raise ValueError('[GLACIER] glacier_mass_balance_format must be csv or netcdf, got {!r}'.format(value))
    return value


def specific_balance(volume_change, area_start):
    """Mass_entire_gla (m w.e.): volume change / start-of-year area, NaN where that area is 0."""
    volume_change = np.asarray(volume_change, dtype=float)
    area_start = np.asarray(area_start, dtype=float)
    with np.errstate(divide='ignore', invalid='ignore'):
        return np.where(area_start > 0, volume_change / area_start, np.nan)


def write(path, tables):
    """Write {year: DataFrame with GLAC_ID and VARIABLES} to path (atomically: temporary file, then rename)."""
    import netCDF4

    years = sorted(int(y) for y in tables)
    ids = [np.asarray(tables[y]['GLAC_ID'], dtype=np.int64) for y in years]
    glaciers = np.unique(np.concatenate(ids)) if ids else np.zeros(0, dtype=np.int64)
    tmp = path + '.tmp'
    with netCDF4.Dataset(tmp, 'w', format='NETCDF4') as ds:
        ds.title = 'Calendar-year glacier mass balance per glacier (SPHY modules/glacier.py)'
        ds.description = ('One value per calendar year (1 January to 31 December) and glacier (GLAC_ID of '
                          'glacier.csv). present = 1 where the glacier has a row in that year\'s table, the other '
                          'values are NaN. One year with its present glaciers (sorted by GLAC_ID) equals '
                          'glacMassBalance_<year>.csv (utilities/glacier_mass_balance.table).')
        ds.createDimension('year', len(years))
        ds.createDimension('glacier', len(glaciers))
        year = ds.createVariable('year', 'i4', ('year',))
        year.long_name = 'calendar year'
        year[:] = np.asarray(years, dtype=np.int32)
        glacier = ds.createVariable('glacier', 'i8', ('glacier',))
        glacier.long_name = 'GLAC_ID of glacier.csv'
        glacier[:] = glaciers
        present = np.zeros((len(years), len(glaciers)), dtype=np.int8)
        for row, glac_ids in enumerate(ids):
            present[row, np.searchsorted(glaciers, glac_ids)] = 1
        variable = ds.createVariable(PRESENT, 'i1', ('year', 'glacier'), zlib=True, shuffle=True, complevel=4)
        variable.long_name = 'the glacier has a row in the table of that year'
        variable.flag_values = np.array([0, 1], dtype=np.int8)
        variable.flag_meanings = 'absent present'
        variable[:] = present
        for name in VARIABLES:
            values = np.full((len(years), len(glaciers)), np.nan)
            for row, (y, glac_ids) in enumerate(zip(years, ids)):
                values[row, np.searchsorted(glaciers, glac_ids)] = np.asarray(tables[y][name], dtype=float)
            variable = ds.createVariable(name, 'f8', ('year', 'glacier'), zlib=True, shuffle=True, complevel=4,
                                         fill_value=np.nan)
            variable.units, variable.long_name = _ATTRIBUTES[name]
            variable[:] = values
    os.replace(tmp, path)
    return path


def read(path):
    """(years int array, GLAC_IDs int64 array, {variable: (year, glacier) array, incl. present}) of a file."""
    import netCDF4

    with netCDF4.Dataset(path, 'r') as ds:
        ds.set_auto_maskandscale(False)
        years = np.asarray(ds.variables['year'][:], dtype=np.int64)
        glaciers = np.asarray(ds.variables['glacier'][:], dtype=np.int64)
        values = {name: np.asarray(ds.variables[name][:], dtype=float).reshape(len(years), len(glaciers))
                  for name in VARIABLES}
        values[PRESENT] = np.asarray(ds.variables[PRESENT][:], dtype=bool).reshape(len(years), len(glaciers))
    return years, glaciers, values


def tables_of(path):
    """{year: DataFrame} of every year in the file, each as glacMassBalance_<year>.csv."""
    years, glaciers, values = read(path)
    tables = {}
    for row, year in enumerate(years):
        present = values[PRESENT][row]
        frame = pd.DataFrame({'GLAC_ID': glaciers[present]})
        for name in VARIABLES:
            frame[name] = values[name][row, present]
        tables[int(year)] = frame
    return tables


_CACHE = {}


def _cached_tables(path):
    stat = os.stat(path)
    key = (os.path.abspath(path), stat.st_mtime_ns, stat.st_size)
    if key not in _CACHE:
        _CACHE.clear()
        _CACHE[key] = tables_of(path)
    return _CACHE[key]


def table(outpath, year):
    """The calendar-year table of year in an output folder (a copy), or None.

    Read from glacier_mass_balance.nc when it exists, otherwise from glacMassBalance_<year>.csv.
    """
    path = os.path.join(outpath, FILE_NAME)
    if os.path.isfile(path):
        frame = _cached_tables(path).get(int(year))
        return None if frame is None else frame.copy()
    csv = os.path.join(outpath, CSV_PATTERN.format(year=int(year)))
    return pd.read_csv(csv) if os.path.isfile(csv) else None


def has_year(outpath, year):
    """True when the output folder has the calendar-year table of year (NetCDF or CSV)."""
    path = os.path.join(outpath, FILE_NAME)
    if os.path.isfile(path):
        return int(year) in _cached_tables(path)
    return os.path.isfile(os.path.join(outpath, CSV_PATTERN.format(year=int(year))))

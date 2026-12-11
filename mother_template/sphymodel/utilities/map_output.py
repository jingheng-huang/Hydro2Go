"""Map outputs as compressed CF-1.8 NetCDF or PCRaster maps ([REPORTING] map_format).

netcdf: one file per output family and period with a time axis (float32, zlib, one chunk per time
step, fill value outside the clone, model projection of input/clone.map); pcraster: one
<var>_<period>.map file per variable and period.
"""
import datetime
import os

import numpy as np

MAP_FORMATS = ('netcdf', 'pcraster')
DEFAULT_MAP_FORMAT = 'netcdf'
FILL_VALUE = np.float32(-9999.0)
TIME_UNITS = 'days since 1900-01-01 00:00:00'
TIME_ORIGIN = datetime.date(1900, 1, 1)
# Periods with a time axis: (time value, upper bound) of the period that starts on date.
PERIODS = ('daily', 'monthly', 'annual', 'instant')
# States are written on the last day of a period; the shared time axis stamps the period start.
STATE_COMMENT = ('value on the last day of the period (the upper bound of time_bnds); time is the '
                 'start of the period, shared with the fluxes of this file')


def init(model, config):
    """model.MapFormat from [REPORTING] map_format; open NetCDF files are kept in model.MapOutputFiles."""
    value = config.get('REPORTING', 'map_format').strip().lower()
    if value not in MAP_FORMATS:
        raise ValueError('[REPORTING] map_format must be one of {}, got {!r}.'.format(', '.join(MAP_FORMATS), value))
    model.MapFormat = value
    model.MapOutputFiles = {}
    model.MapTimeIndex = {}
    model.MapGrid = None


def is_netcdf(model):
    return getattr(model, 'MapFormat', DEFAULT_MAP_FORMAT) == 'netcdf'


def write(model, pcr, value, var, period, date, nc_path, map_path, units='', long_name='', cell_methods='',
          comment=''):
    """Write one spatial field.

    period: daily | monthly | annual | instant (a dated snapshot) | summary (no time axis).
    date: first day of the period (or the snapshot date); ignored for summary.
    nc_path: the NetCDF file of this family and period; map_path: the PCRaster file name.
    comment: extra attribute text (e.g. STATE_COMMENT for period-end states).
    """
    #-cells outside the clone are missing
    if getattr(model, 'clone', None) is not None:
        value = pcr.ifthen(model.clone, value)
    if not is_netcdf(model):
        pcr.report(value, map_path)
        return
    ds = _dataset(model, pcr, nc_path)
    values = pcr.pcr2numpy(pcr.scalar(value), np.nan).astype(np.float32)
    values = np.where(np.isfinite(values), values, FILL_VALUE)
    variable = _variable(ds, var, period, units, long_name, cell_methods, comment)
    if period == 'summary':
        variable[:, :] = values
        return
    index = _time_index(model, nc_path, ds, period, date)
    variable[index, :, :] = values


def close_all(model):
    """Close every open NetCDF output (end of the run)."""
    for ds in getattr(model, 'MapOutputFiles', {}).values():
        try:
            ds.close()
        except Exception:  # noqa: BLE001 - already closed
            pass
    model.MapOutputFiles = {}
    model.MapTimeIndex = {}


def _grid(model):
    """(ny, nx, x centres, y centres, WKT) of the model grid, from input/clone.map."""
    if model.MapGrid is None:
        from osgeo import gdal
        path = os.path.join(model.inpath, 'clone.map')
        ds = gdal.Open(path)
        if ds is None:
            raise FileNotFoundError('Cannot open the clone map for the map georeference: ' + path)
        x0, dx, _, y0, _, dy = ds.GetGeoTransform()
        nx, ny = ds.RasterXSize, ds.RasterYSize
        x = x0 + (np.arange(nx) + 0.5) * dx
        y = y0 + (np.arange(ny) + 0.5) * dy
        model.MapGrid = (ny, nx, x, y, ds.GetProjection() or '')
        ds = None
    return model.MapGrid


def _basin_fraction(model, pcr, ny, nx):
    """Basin fraction F of every clone cell (FILL_VALUE outside), None without a clone map."""
    if getattr(model, 'clone', None) is None:
        return None
    frac = model.__dict__.get('BasinFrac')
    if frac is None:
        frac = pcr.scalar(model.clone)
    values = pcr.pcr2numpy(pcr.ifthen(model.clone, pcr.scalar(frac)), np.nan).astype(np.float32)
    if values.shape != (ny, nx):
        return np.full((ny, nx), FILL_VALUE, dtype=np.float32)
    return np.where(np.isfinite(values), values, FILL_VALUE)


def _dataset(model, pcr, path):
    ds = model.MapOutputFiles.get(path)
    if ds is not None:
        return ds
    import netCDF4
    ny, nx, x, y, wkt = _grid(model)
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    if os.path.exists(path):
        os.remove(path)  # every run starts its outputs from empty files
    ds = netCDF4.Dataset(path, 'w', format='NETCDF4')
    ds.Conventions = 'CF-1.8'
    ds.source = 'SPHY (Hydro2Go)'
    ds.history = 'created ' + datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    ds.createDimension('y', ny)
    ds.createDimension('x', nx)
    ds.createDimension('time', None)
    ds.createDimension('nv', 2)
    vx = ds.createVariable('x', 'f8', ('x',))
    vx.standard_name = 'projection_x_coordinate'
    vx.long_name = 'x coordinate of the cell centre'
    vx.units = 'm'
    vx[:] = x
    vy = ds.createVariable('y', 'f8', ('y',))
    vy.standard_name = 'projection_y_coordinate'
    vy.long_name = 'y coordinate of the cell centre'
    vy.units = 'm'
    vy[:] = y
    crs = ds.createVariable('crs', 'i4')
    try:  # CF grid-mapping attributes (grid_mapping_name, ...) for CF tools; GDAL/QGIS read spatial_ref
        from pyproj import CRS
        for key, value in CRS.from_wkt(wkt).to_cf().items():
            if key not in ('crs_wkt', 'spatial_ref') and value is not None:
                crs.setncattr(key, value)
    except Exception:  # noqa: BLE001 - no pyproj or no WKT: the WKT below is still there
        pass
    crs.crs_wkt = wkt
    crs.spatial_ref = wkt  # read by GDAL / QGIS
    #-in-basin fraction F: basin means are sum(F x value) / sum(F), as in the CSV files
    fraction = _basin_fraction(model, pcr, ny, nx)
    if fraction is not None:
        bf = ds.createVariable('basin_fraction', 'f4', ('y', 'x'), zlib=True, fill_value=FILL_VALUE)
        bf.long_name = 'in-basin fraction of the cell (weight of the basin means of the CSV outputs)'
        bf.units = '1'
        bf.grid_mapping = 'crs'
        bf[:, :] = fraction
    vt = ds.createVariable('time', 'f8', ('time',))
    vt.standard_name = 'time'
    vt.units = TIME_UNITS
    vt.calendar = 'standard'
    vt.bounds = 'time_bnds'
    ds.createVariable('time_bnds', 'f8', ('time', 'nv'))
    model.MapOutputFiles[path] = ds
    model.MapTimeIndex[path] = {}
    return ds


def _variable(ds, var, period, units, long_name, cell_methods, comment=''):
    if var in ds.variables:
        return ds.variables[var]
    ny, nx = len(ds.dimensions['y']), len(ds.dimensions['x'])
    if period == 'summary':
        dims, chunks = ('y', 'x'), (ny, nx)
    else:
        dims, chunks = ('time', 'y', 'x'), (1, ny, nx)
    v = ds.createVariable(var, 'f4', dims, zlib=True, complevel=4, shuffle=True,
                          chunksizes=chunks, fill_value=FILL_VALUE)
    v.grid_mapping = 'crs'
    if units:
        v.units = units
    if long_name:
        v.long_name = long_name
    if cell_methods:
        v.cell_methods = cell_methods
    if comment:
        v.comment = comment
    return v


def _period_bounds(period, date):
    start = datetime.date(date.year, date.month, date.day)
    if period == 'monthly':
        start = datetime.date(date.year, date.month, 1)
        end = datetime.date(date.year + (date.month == 12), date.month % 12 + 1, 1)
    elif period == 'annual':
        start = datetime.date(date.year, 1, 1)
        end = datetime.date(date.year + 1, 1, 1)
    else:  # daily and instant
        end = start + datetime.timedelta(days=1)
    return (start - TIME_ORIGIN).days, (end - TIME_ORIGIN).days


def _time_index(model, path, ds, period, date):
    start, end = _period_bounds(period, date)
    known = model.MapTimeIndex[path]
    index = known.get(start)
    if index is None:
        if known:
            ds.sync()  # the previous time step is complete: a run that stops later keeps it readable
        index = len(known)
        ds.variables['time'][index] = start
        ds.variables['time_bnds'][index, :] = [start, end]
        known[start] = index
    return index

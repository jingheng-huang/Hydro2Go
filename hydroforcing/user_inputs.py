"""Validation and normalisation of uploaded DEM, daily forcing, debris cover and ice thickness.

Run as a subprocess in the GIS runtime:

    python -m hydroforcing.user_inputs validate --kind prcp --upload source.nc \
        --boundary basin.geojson --model-res 5000 --ys 1995 --ye 2010 --output stage/

It writes report.json (errors, warnings, summary) into --output and, for an accepted file:
dem.tif; prcp.nc (``pr`` [mm/day]); tmean.nc, tmin.nc, tmax.nc (``tas``/``tasmin``/``tasmax`` [degC]);
debris_cover.gpkg (EPSG:4326, attribute ID_ROW) or ice_thickness.tif [m of ice, nodata -9999], each with
clip_box.json. Forcing keeps its native grid and whole time axis (years before the model start feed the
precipitation history); only units, coordinate names, longitudes (-180..180) and the window change.

Accepted formats (also shown on the website):

- DEM: single-band GeoTIFF with a CRS, metres; pixel size not coarser than
  the model grid; covers the basin plus max(5 km, 4 model cells).
- Forcing: NetCDF (classic or NetCDF-4), CF conventions, daily, one time step
  per calendar day without gaps, regular lon/lat grid in degrees
  (units degrees_east / degrees_north), covering every day of the model years
  including the spin-up. Variable names and units:
    precipitation: pr | prcp | precip | precipitation | tp, daily total in
      mm/day (mm, mm d-1, kg m-2 d-1); kg m-2 s-1 and mm s-1 are multiplied by
      86400, m and m/day by 1000.
    temperature (one file, three variables): tas | tmean | t2m (daily mean),
      tasmin | tmin (daily minimum), tasmax | tmax (daily maximum), in degC
      (degC, °C, celsius); K is converted (- 273.15).
- Debris cover: one shapefile in a .zip (.shp, .shx, .dbf, .prj) or a one-layer .gpkg; polygons with a CRS.
- Ice thickness: single-band GeoTIFF with a CRS, metres of ice, NoData allowed; 0 m counts as no data.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import math
import os
import re
import sys
from pathlib import Path

import numpy as np

from hydroforcing.user_inputs_contract import REPORT_NAME, SAFE_GDAL_ENV

VERSION = 1
KINDS = ('dem', 'prcp', 'temperature', 'debris', 'thickness')

PRECIP_NAMES = ('pr', 'prcp', 'precip', 'precipitation', 'tp')
TEMPERATURE_NAMES = {
    'tmean': ('tas', 'tmean', 't2m'),
    'tmin': ('tasmin', 'tmin'),
    'tmax': ('tasmax', 'tmax'),
}
TEMPERATURE_OUTPUT = {'tmean': ('tmean.nc', 'tas'), 'tmin': ('tmin.nc', 'tasmin'), 'tmax': ('tmax.nc', 'tasmax')}
# units text (lower case, blanks/*/^ removed) -> factor to mm/day
PRECIP_UNITS = {
    'mm/day': 1.0, 'mmday-1': 1.0, 'mmd-1': 1.0, 'mm/d': 1.0, 'mm': 1.0, 'mmperday': 1.0,
    'kgm-2d-1': 1.0, 'kgm-2day-1': 1.0, 'kg/m2/day': 1.0, 'kg/m2/d': 1.0,
    'kgm-2s-1': 86400.0, 'kg/m2/s': 86400.0, 'mms-1': 86400.0, 'mm/s': 86400.0,
    'm': 1000.0, 'm/day': 1000.0, 'md-1': 1000.0, 'mday-1': 1000.0, 'm/d': 1000.0,
    'kgm-2': 1.0, 'kg/m2': 1.0,  # CF daily accumulation
    'ms-1': 86400.0 * 1000.0, 'm/s': 86400.0 * 1000.0,
}
# units text -> offset to degC
TEMPERATURE_UNITS = {
    'degc': 0.0, '°c': 0.0, 'c': 0.0, 'celsius': 0.0, 'degree_celsius': 0.0, 'degrees_celsius': 0.0,
    'deg_c': 0.0, 'degreec': 0.0, 'degreesc': 0.0, 'degrees_c': 0.0, 'degree_c': 0.0,
    'k': -273.15, 'kelvin': -273.15, 'degk': -273.15, 'degrees_kelvin': -273.15,
}
# Optional reference elevation of the forcing (its own orography) in the same file.
OROGRAPHY_NAMES = ('orog', 'z', 'elevation', 'surface_altitude')
OROGRAPHY_UNITS = {'m': 1.0, 'meter': 1.0, 'meters': 1.0, 'metre': 1.0, 'metres': 1.0, 'masl': 1.0, 'ma.s.l.': 1.0,
                   'm2s-2': 1 / 9.80665, 'm2/s2': 1 / 9.80665, 'm^2s^-2': 1 / 9.80665, 'm**2s**-2': 1 / 9.80665}
REFERENCE_TIF = 'reference_elevation.tif'
OROGRAPHY_NC = 'orog.nc'
LON_NAMES = ('lon', 'longitude', 'x')
LAT_NAMES = ('lat', 'latitude', 'y')
TIME_NAMES = ('time', 't')
DEGREE_UNITS_EAST = {'degrees_east', 'degree_east', 'degree_e', 'degrees_e', 'degreee', 'degreese', 'degrees', 'degree', 'deg'}
DEGREE_UNITS_NORTH = {'degrees_north', 'degree_north', 'degree_n', 'degrees_n', 'degreen', 'degreesn', 'degrees', 'degree', 'deg'}
STANDARD_CALENDARS = {'standard', 'gregorian', 'proleptic_gregorian'}

# Margins [degrees] of the forcing around the model box; the build cut is max(0.3, 1.5 x grid step)
# rounded to 0.1 (src/main.py _forcing_clip_extent), one ring of cells for bilinear resampling.
FORCING_CUT_BUFFER_DEG = 0.3
NORMALISED_CROP_MARGIN_DEG = 1.0      # crop of the stored file (cut buffer + 0.5 degree cache snap + slack)
MAX_FORCING_STEP_DEG = 2.0
WINDOW_STEP_DEG = 0.25                # grid step the ready-made crop window allows for
COARSE_FORCING_STEP_DEG = 0.2
PRECIP_MAX_MM_DAY = 1000.0
PRECIP_NEGATIVE_TOLERANCE = -0.01     # mm/day; accumulation-difference and regridding noise in (tolerance, 0) is set to 0
TEMPERATURE_RANGE_C = (-90.0, 60.0)
TRIO_TOLERANCE_C = 0.5
TRIO_MAX_VIOLATION_SHARE = 0.001
DEM_RANGE_M = (-500.0, 9000.0)
DEM_MAX_NODATA_SHARE = 0.01
DEM_SAMPLE_CELLS = 4_000_000
DEM_MAX_PIXELS = 400_000_000          # pixels of the stored (cropped) DEM
DEM_STRIP_ROWS = 512
# Largest HDF5 chunk accepted (uncompressed): reading one value decompresses the whole chunk.
MAX_CHUNK_BYTES = 64 * 2**20
# HDF5 metadata caps (netCDF-C reads every group, variable and attribute when it opens a file).
MAX_HDF5_OBJECTS = 1000               # groups plus datasets
MAX_HDF5_ATTRIBUTE_BYTES = 2**20      # one attribute
MAX_HDF5_ATTRIBUTES_BYTES = 10 * 2**20  # all attributes of the file
MAX_HDF5_VLEN_ELEMENTS = 10000       # values of one variable-length attribute
# Size caps of one forcing variable and of the work spent on it (decompression bombs).
MAX_TIME_STEPS = 80_000               # ~219 years of days
MAX_GRID_CELLS = 4_000_000            # lat x lon of one variable
MAX_READ_BLOCK_BYTES = 64 * 2**20     # float64 block read at once (time chunks of one year at most)
MAX_DECOMPRESSED_BYTES = 16 * 2**30   # uncompressed chunk bytes all reads of one check may decode ...
DECOMPRESSED_PER_FILE_BYTE = 24       # ... or this many times the file size, whichever is larger

NETCDF_SIGNATURES = (b'CDF\x01', b'CDF\x02', b'CDF\x05', b'\x89HDF\r\n\x1a\n')
TIFF_SIGNATURES = (b'II*\x00', b'MM\x00*', b'II+\x00', b'MM\x00+')
ZIP_SIGNATURES = (b'PK\x03\x04',)
GPKG_SIGNATURES = (b'SQLite format 3\x00',)
# Debris cover (the website limits the uploaded file itself, 200 MB by default).
DEBRIS_MAX_FEATURES = 500_000
DEBRIS_MAX_UNZIPPED_BYTES = 2**30     # all files of a .zip together, also when its headers lie
DEBRIS_MAX_ZIP_MEMBERS = 100
DEBRIS_CLIP_MARGIN_DEG = 1.0          # kept around the model box: a boundary adjusted in the review stays covered
DEBRIS_BUILD_MARGIN_DEG = 0.2         # the glacier stage reads the model box plus this (create_glacier_file.py)
DEBRIS_CLIP_NAME = 'clip_box.json'
# Ice thickness (the website limits the uploaded file itself, 200 MB by default). The pixel limits are read from the
# header, before any pixel: a small compressed file can hold an enormous grid.
THICKNESS_MAX_M = 2000.0              # thicker than any glacier: the values are not metres of ice
THICKNESS_MAX_FILE_PIXELS = 2_000_000_000
THICKNESS_MAX_STORED_PIXELS = 200_000_000
THICKNESS_STRIP_ROWS = 512
THICKNESS_NODATA = -9999.0
THICKNESS_CLIP_MARGIN_DEG = 1.0       # kept around the model box: a boundary adjusted in the review stays covered
THICKNESS_COVERAGE_CELLS = 16_000_000  # grid of the coverage check at most (coarser than the glacier grid beyond it)
THICKNESS_COVERAGE_NOTE_PERCENT = 99.5
THICKNESS_PRODUCT = 'User upload'     # GDAL metadata ICE_THICKNESS_PRODUCT, read by the glacier stage and preflight


class UploadError(ValueError):
    """Rejected upload; ``code`` and ``params`` let the website translate the message."""

    def __init__(self, message, code='rejected', **params):
        super().__init__(message)
        self.code = code
        self.params = params


class Report:
    def __init__(self, kind):
        self.kind = kind
        self.errors: list[str] = []
        self.warnings: list[str] = []
        # {code, params, text} of each error/warning: the website translates by code.
        self.error_details: list[dict] = []
        self.warning_details: list[dict] = []
        self.summary: dict = {}
        self.outputs: dict[str, str] = {}

    def error(self, text, code='rejected', **params):
        self.errors.append(text)
        self.error_details.append({'code': code, 'params': params, 'text': text})

    def warn(self, text, code='warning', **params):
        self.warnings.append(text)
        self.warning_details.append({'code': code, 'params': params, 'text': text})

    def as_dict(self):
        return {'version': VERSION, 'kind': self.kind, 'accepted': not self.errors,
                'errors': self.errors, 'warnings': self.warnings, 'error_details': self.error_details,
                'warning_details': self.warning_details, 'summary': self.summary, 'outputs': self.outputs}


def _unit_key(text):
    return re.sub(r'[\s*^·]', '', str(text or '').strip().lower())


def check_signature(path, signatures, label):
    with open(path, 'rb') as handle:
        head = handle.read(16)
    if not any(head.startswith(sig) for sig in signatures):
        raise UploadError(f'The file is not a {label} file (unexpected file signature).', code='bad_signature',
                          format=label)



# HDF5 filters a NetCDF-4 upload may use: the ones built into every HDF5 library.
# Plugin filters (zstd, blosc, ...) would load code from HDF5_PLUGIN_PATH.
def _allowed_hdf5_filters():
    from h5py import h5z
    allowed = {h5z.FILTER_DEFLATE: 'deflate', h5z.FILTER_SHUFFLE: 'shuffle', h5z.FILTER_FLETCHER32: 'fletcher32'}
    if h5z.filter_avail(h5z.FILTER_SZIP):
        allowed[h5z.FILTER_SZIP] = 'szip'
    return allowed


def check_hdf5_structure(path):
    """Refuse an HDF5 file with external data, links or virtual datasets, unusual filters, huge chunks or attributes.

    The structure is read with h5py (metadata only) before netCDF-C opens the file; classic NetCDF passes.
    """
    with open(path, 'rb') as handle:
        if not handle.read(8).startswith(b'\x89HDF'):
            return
    import h5py
    from h5py import h5d, h5o
    allowed = _allowed_hdf5_filters()
    try:
        handle = h5py.File(path, 'r', locking=False)
    except OSError as exc:
        raise UploadError(f'The NetCDF-4 (HDF5) file cannot be opened: {exc}', code='file_unreadable') from exc
    with handle as h5:
        def object_key(obj, where):
            info = h5o.get_info(obj.id)
            return getattr(info, 'addr', None) or getattr(info, 'token', None) or where

        seen = {object_key(h5, '/')}
        soft = []
        stack = [(h5, '')]
        objects = 0
        attribute_bytes = [_check_hdf5_attributes(h5, '/', 0)]
        while stack:
            group, prefix = stack.pop()
            for name in group:
                where = f'{prefix}/{name}'
                link = group.get(name, getlink=True)
                if isinstance(link, h5py.ExternalLink):
                    raise UploadError(f'{where!r} is a link to another file ({link.filename!r}); the file must '
                                      'contain its data itself (save it again with nccopy or xarray).',
                                      code='hdf5_external', where=where)
                if isinstance(link, h5py.SoftLink):
                    soft.append((where, link.path))
                    continue
                if not isinstance(link, h5py.HardLink):
                    raise UploadError(f'{where!r} is a link of an unsupported type.', code='hdf5_external',
                                      where=where)
                obj = group[name]
                key = object_key(obj, where)
                if key in seen:
                    if isinstance(obj, h5py.Group):
                        raise UploadError(f'{where!r} links back to a group that is already in the file (a group '
                                          'cycle or a second link to a group); save the file again with nccopy.',
                                          code='hdf5_structure', where=where)
                    continue
                seen.add(key)
                objects += 1
                if objects > MAX_HDF5_OBJECTS:
                    raise UploadError(f'The file has more than {MAX_HDF5_OBJECTS} groups and variables; a forcing '
                                      'file needs a few.', code='hdf5_structure', limit=MAX_HDF5_OBJECTS)
                attribute_bytes[0] = _check_hdf5_attributes(obj, where, attribute_bytes[0])
                if isinstance(obj, h5py.Group):
                    stack.append((obj, where))
                elif isinstance(obj, h5py.Dataset):
                    _check_hdf5_dataset(obj, where, allowed, h5d)
        for where, target in soft:
            # Without external links anywhere a soft link resolves inside the file;
            # a dangling one is harmless but has no place in a NetCDF file either.
            if not str(target).startswith('/'):
                target = f"{where.rsplit('/', 1)[0]}/{target}"
            if h5.get(str(target), getlink=True) is None:
                raise UploadError(f'{where!r} is a link to {target!r}, which is not in the file.',
                                  code='hdf5_external', where=where)


def _variable_attribute_bytes(obj, attr, name, where):
    """Bytes of a variable-length attribute, values included (at most MAX_HDF5_VLEN_ELEMENTS values)."""
    count = int(attr.get_space().get_simple_extent_npoints())
    if count > MAX_HDF5_VLEN_ELEMENTS:
        raise UploadError(f'Attribute {name!r} of {where!r} has {count} variable-length values; at most '
                          f'{MAX_HDF5_VLEN_ELEMENTS} are accepted.', code='hdf5_attribute', where=where,
                          attribute=name)
    try:
        value = obj.attrs[name]
    except Exception as exc:
        # An attribute that h5py cannot read cannot be used as forcing.
        raise UploadError(f'Attribute {name!r} of {where!r} cannot be read: {exc}', code='hdf5_attribute',
                          where=where, attribute=name) from exc
    size = 0
    for item in np.asarray(value, dtype=object).ravel():
        if isinstance(item, str):
            size += len(item.encode('utf-8', errors='replace'))
        elif isinstance(item, (bytes, bytearray)):
            size += len(item)
        else:
            size += int(np.asarray(item).nbytes)
    return size + 16 * count


def _check_hdf5_attributes(obj, where, total):
    """Size of each attribute of ``obj`` (variable-length values measured); returns the running total."""
    from h5py import h5a, h5t
    for index in range(h5a.get_num_attrs(obj.id)):
        attr = h5a.open(obj.id, index=index)
        size = int(attr.get_storage_size())
        name = attr.name.decode(errors='replace') if isinstance(attr.name, bytes) else str(attr.name)
        kind = attr.get_type()
        if isinstance(kind, h5t.TypeVlenID) or (isinstance(kind, h5t.TypeStringID) and kind.is_variable_str()):
            size = _variable_attribute_bytes(obj, attr, name, where)
        if size > MAX_HDF5_ATTRIBUTE_BYTES:
            raise UploadError(f'Attribute {name!r} of {where!r} has {size / 2**20:.1f} MB; at most '
                              f'{MAX_HDF5_ATTRIBUTE_BYTES // 2**20} MB are accepted.', code='hdf5_attribute',
                              where=where, attribute=name)
        total += size
        if total > MAX_HDF5_ATTRIBUTES_BYTES:
            raise UploadError(f'The attributes of the file have more than {MAX_HDF5_ATTRIBUTES_BYTES // 2**20} MB.',
                              code='hdf5_attribute', where=where, attribute=name)
    return total


def _check_hdf5_dtype(ds, where):
    """Numbers and strings only: compound, opaque, reference and variable-length data have no place in forcing."""
    import h5py
    dtype = ds.dtype
    vlen = h5py.check_vlen_dtype(dtype)
    if vlen is not None:
        if vlen in (str, bytes):
            return
        kind = 'variable-length'
    elif h5py.check_ref_dtype(dtype) is not None:
        kind = 'reference'
    elif dtype.kind == 'V':
        kind = 'compound' if dtype.names else 'opaque'
    elif dtype.kind == 'O':
        kind = 'object'
    else:
        return
    raise UploadError(f'{where!r} holds {kind} data; forcing variables must be numbers.', code='hdf5_dtype',
                      where=where, dtype=kind)


def _check_hdf5_dataset(ds, where, allowed, h5d):
    _check_hdf5_dtype(ds, where)
    plist = ds.id.get_create_plist()
    layout = plist.get_layout()
    if layout == h5d.VIRTUAL:
        raise UploadError(f'{where!r} is a virtual dataset (its data lies in other files); the file must contain '
                          'its data itself.', code='hdf5_external', where=where)
    if plist.get_external_count():
        raise UploadError(f'{where!r} stores its data in an external file; the file must contain its data itself.',
                          code='hdf5_external', where=where)
    for index in range(plist.get_nfilters()):
        code, _, _, label = plist.get_filter(index)
        if code not in allowed:
            name = label.decode(errors='replace') if isinstance(label, bytes) else str(label)
            raise UploadError(f'{where!r} uses the compression filter {name or code!r}; only '
                              + ', '.join(sorted(allowed.values())) + ' are accepted (recompress with '
                              '"nccopy -d 4 in.nc out.nc").', code='hdf5_filter', where=where, filter=name or code)
    if layout == h5d.CHUNKED:
        chunk = plist.get_chunk()
        nbytes = int(np.prod(chunk, dtype='int64')) * int(ds.dtype.itemsize)
        if nbytes > MAX_CHUNK_BYTES:
            raise UploadError(f'{where!r} is stored in chunks of {nbytes / 2**20:.0f} MB (uncompressed); at most '
                              f'{MAX_CHUNK_BYTES // 2**20} MB are accepted (rechunk with '
                              f'"nccopy -d 4 -c time/32,lat/256,lon/256 in.nc out.nc").', code='chunk_too_large', where=where,
                              mb=round(nbytes / 2**20))

# ---------------------------------------------------------------------------
# Model box from the basin boundary
# ---------------------------------------------------------------------------

def basin_bounds(boundary):
    """(west, south, east, north) of the basin in degrees and the UTM EPSG code of the model."""
    import geopandas as gpd
    frame = gpd.read_file(boundary)
    if frame.crs is None:
        frame = frame.set_crs('EPSG:4326')
    frame = frame.to_crs('EPSG:4326')
    if frame.empty or frame.geometry.is_empty.all():
        raise UploadError('The basin boundary is empty.')
    # The UTM zone exactly as the preprocessing picks it (Shp_Processing.get_utm_epsg_code):
    # the mean of the feature centroids, zone int((lon + 180) / 6) + 1.
    centroids = frame.geometry.apply(lambda geom: geom.centroid)  # planar lon/lat centroids, as with shapely there
    lon, lat = float(centroids.x.mean()), float(centroids.y.mean())
    epsg = (32600 if lat >= 0 else 32700) + int((lon + 180) / 6) + 1
    return tuple(float(v) for v in frame.total_bounds), epsg, frame


def model_box_degrees(boundary, model_res):
    """Lon/lat box of the model grid: the basin's UTM box plus one model cell, in degrees.

    The preprocessing builds box_clone (the model rectangle) in UTM; its lon/lat
    envelope is larger than the basin box. One extra cell covers the outward
    snapping of the grid.
    """
    from rasterio.warp import transform_bounds
    bounds, epsg, frame = basin_bounds(boundary)
    west, south, east, north = frame.to_crs(epsg).total_bounds
    pad = float(model_res)
    box = transform_bounds(f'EPSG:{epsg}', 'EPSG:4326', west - pad, south - pad, east + pad, north + pad,
                           densify_pts=21)
    return bounds, tuple(float(v) for v in box), epsg


# ---------------------------------------------------------------------------
# NetCDF forcing
# ---------------------------------------------------------------------------

def _find_name(names, wanted):
    lowered = {name.lower(): name for name in names}
    for candidate in wanted:
        if candidate in lowered:
            return lowered[candidate]
    return None


def _axis(ds, var, wanted, label):
    """Name of the dimension of ``var`` for an axis (whole names; convert_nc.detect_dimensions also accepts parts)."""
    name = _find_name(var.dimensions, wanted)
    if name is None:
        raise UploadError(f'Variable {var.name!r} has dimensions {tuple(var.dimensions)}; one must be named '
                          + ' or '.join(repr(n) for n in wanted) + f' ({label}).', code='axis_missing', axis=label)
    if name not in ds.variables:
        raise UploadError(f'Coordinate variable {name!r} ({label}) is missing.', code='axis_missing', axis=label)
    return name


def _regular_axis(values, name):
    values = np.asarray(values, dtype='float64').ravel()
    if values.size < 2:
        raise UploadError(f'The {name} axis needs at least 2 grid cells.')
    if not np.all(np.isfinite(values)):
        raise UploadError(f'The {name} coordinates contain missing values.')
    steps = np.diff(values)
    step = float((values[-1] - values[0]) / (values.size - 1))
    if step == 0 or np.any(np.sign(steps) != np.sign(step)):
        raise UploadError(f'The {name} coordinates must be strictly increasing or decreasing.',
                          code='axis_not_monotonic', axis=name)
    # Positions against the axis start, so small step errors cannot add up (e.g. a Gaussian grid).
    if np.max(np.abs(values - (values[0] + step * np.arange(values.size)))) > 0.01 * abs(step):
        raise UploadError(f'The {name} grid is not regular (cell centres deviate by more than 1 % of a step).',
                          code='axis_not_regular', axis=name)
    return abs(step)


def _check_degrees(ds, name, accepted, label, lower, upper):
    units = _unit_key(getattr(ds.variables[name], 'units', ''))
    values = np.asarray(ds.variables[name][:], dtype='float64')
    if units and units not in accepted:
        raise UploadError(f'{label} coordinate {name!r} has units {getattr(ds.variables[name], "units", "")!r}; '
                          'a regular longitude/latitude grid in degrees (WGS84) is required, not projected x/y.',
                          code='projected_grid')
    if not units and name.lower() in ('x', 'y'):
        raise UploadError(f'Coordinate {name!r} has no units; x/y axes must state degrees_east/degrees_north '
                          '(a projected grid is not accepted).', code='projected_grid')
    if np.nanmin(values) < lower or np.nanmax(values) > upper:
        raise UploadError(f'{label} coordinates lie outside {lower}..{upper} degrees; a projected grid is not accepted.',
                          code='projected_grid')


def _check_grid_mapping(ds, var):
    mapping = getattr(var, 'grid_mapping', None)
    if not mapping:
        return
    target = ds.variables.get(str(mapping).split(':')[0].strip())
    if target is None:
        return
    name = str(getattr(target, 'grid_mapping_name', 'latitude_longitude')).lower()
    if name != 'latitude_longitude':
        raise UploadError(f'Grid mapping {name!r} is not accepted; provide the data on a longitude/latitude grid.',
                          code='projected_grid')


def _read_dates(ds, time_name):
    import netCDF4
    var = ds.variables[time_name]
    units = getattr(var, 'units', None)
    if not units:
        raise UploadError(f'Time variable {time_name!r} has no units (CF, e.g. "days since 1990-01-01").',
                          code='time_units')
    calendar = str(getattr(var, 'calendar', 'standard')).lower()
    if calendar not in STANDARD_CALENDARS:
        raise UploadError(f'Calendar {calendar!r} is not accepted; use the standard (Gregorian) calendar.',
                          code='calendar', calendar=calendar)
    values = np.asarray(var[:], dtype='float64')
    if values.size == 0:
        raise UploadError('The time axis is empty.')
    try:
        times = netCDF4.num2date(values, units, calendar, only_use_cftime_datetimes=False,
                                 only_use_python_datetimes=True)
    except Exception as exc:
        raise UploadError(f'The time axis cannot be decoded ({units!r}): {exc}', code='time_units') from exc
    dates = [_dt.date(t.year, t.month, t.day) for t in times]
    ordinals = np.array([d.toordinal() for d in dates])
    steps = np.diff(ordinals)
    if steps.size and np.any(steps != 1):
        index = int(np.argmax(steps != 1))
        if steps[index] == 0:
            raise UploadError(f'The time axis is not daily: {dates[index]} appears twice.', code='time_duplicate',
                              date=dates[index].isoformat())
        if steps[index] < 0:
            raise UploadError(f'The time axis is not increasing at {dates[index + 1]}.', code='time_order',
                              date=dates[index + 1].isoformat())
        raise UploadError(f'The time axis has a gap: {dates[index]} is followed by {dates[index + 1]} '
                          '(one time step per day without missing days is required).', code='time_gap',
                          date=dates[index].isoformat(), next=dates[index + 1].isoformat())
    return dates


def _wrapped_lon(values):
    return (np.asarray(values, dtype='float64') + 180.0) % 360.0 - 180.0


class ReadBudget:
    """Uncompressed bytes the reads of one check decode (whole chunks); stops a decompression bomb."""

    def __init__(self, limit=None, file_bytes=0):
        self.limit = int(max(MAX_DECOMPRESSED_BYTES, DECOMPRESSED_PER_FILE_BYTE * int(file_bytes))
                         if limit is None else limit)
        self.used = 0

    def spend(self, nbytes):
        self.used += int(nbytes)
        if self.used > self.limit:
            raise UploadError(f'Reading the file would decompress more than {self.limit / 2**30:.0f} GB; store it '
                              'with chunks of about one month of days and 256 x 256 cells (nccopy -d 4 -c time/32,lat/256,lon/256 in.nc out.nc, '
                              'with the dimension names of the file) or crop it to the basin window.',
                              code='too_much_decompression',
                              gb=round(self.limit / 2**30))


class ForcingGrid:
    """A 3-D forcing variable: axes, dates and the window around the model box."""

    def __init__(self, ds, var_name, budget=None):
        self.ds = ds
        self.var = ds.variables[var_name]
        if self.var.ndim != 3:
            raise UploadError(f'Variable {var_name!r} must have three dimensions (time, lat, lon).',
                              code='not_three_dimensional', variable=var_name)
        self.budget = budget or ReadBudget()
        self.chunks = self.var.chunking() if ds.data_model.startswith('NETCDF4') else 'contiguous'
        self.time_name = _axis(ds, self.var, TIME_NAMES, 'time')
        self.lat_name = _axis(ds, self.var, LAT_NAMES, 'latitude')
        self.lon_name = _axis(ds, self.var, LON_NAMES, 'longitude')
        _check_degrees(ds, self.lon_name, DEGREE_UNITS_EAST, 'Longitude', -180.0, 360.0)
        _check_degrees(ds, self.lat_name, DEGREE_UNITS_NORTH, 'Latitude', -90.0, 90.0)
        _check_grid_mapping(ds, self.var)
        self.order = [self.var.dimensions.index(n) for n in (self.time_name, self.lat_name, self.lon_name)]
        sizes = [self.var.shape[i] for i in self.order]
        if sizes[0] > MAX_TIME_STEPS or sizes[1] * sizes[2] > MAX_GRID_CELLS:
            raise UploadError(f'Variable {var_name!r} has {sizes[0]} time steps and {sizes[1]} x {sizes[2]} grid cells; '
                              f'at most {MAX_TIME_STEPS} days and {MAX_GRID_CELLS:,} cells are accepted (crop the file '
                              'to the basin window).', code='grid_too_large', variable=var_name)
        # Coordinates keep their stored type and values (float32 in ERA5-Land): the
        # resampling derives the grid transform from them, so a float64 round trip
        # would shift bilinear weights slightly.
        self.coord_dtypes = (ds.variables[self.lat_name].dtype, ds.variables[self.lon_name].dtype)
        self.lat = np.asarray(ds.variables[self.lat_name][:], dtype='float64').ravel()
        lon_raw = np.asarray(ds.variables[self.lon_name][:], dtype='float64').ravel()
        self.dlat = _regular_axis(self.lat, 'latitude')
        _regular_axis(lon_raw, 'longitude')
        self.lon = _wrapped_lon(lon_raw) if np.any(np.abs(lon_raw) > 180.0) else lon_raw
        # Indices of the source longitudes in east-ward order after wrapping to -180..180.
        self.lon_sort = np.argsort(self.lon, kind='stable')
        self.dlon = _regular_axis(self.lon[self.lon_sort], 'longitude (-180..180)')
        self.dates = _read_dates(ds, self.time_name)

    def key(self):
        return (self.var.shape, tuple(np.round(self.lat, 6)), tuple(np.round(self.lon, 6)),
                self.dates[0], self.dates[-1])

    def edges(self):
        lon = self.lon[self.lon_sort]
        return (lon[0] - self.dlon / 2, self.lat.min() - self.dlat / 2,
                lon[-1] + self.dlon / 2, self.lat.max() + self.dlat / 2)

    def centres(self):
        lon = self.lon[self.lon_sort]
        return lon[0], self.lat.min(), lon[-1], self.lat.max()

    def window(self, box, margin):
        """(lat indices, lon indices in source order, east-ward permutation) of cells whose centre is in box+margin."""
        west, south, east, north = box
        lat_idx = np.nonzero((self.lat >= south - margin) & (self.lat <= north + margin))[0]
        lon_sorted = self.lon_sort[(self.lon[self.lon_sort] >= west - margin) & (self.lon[self.lon_sort] <= east + margin)]
        lon_idx = np.sort(lon_sorted)
        permutation = np.searchsorted(lon_idx, lon_sorted)
        return lat_idx, lon_idx, permutation

    def _decoded_bytes(self, index):
        """Uncompressed bytes netCDF/HDF5 decodes for ``index``: every chunk it touches, in full."""
        item = int(self.var.dtype.itemsize)
        counts = []
        for sel, size in zip(index, self.var.shape):
            if isinstance(sel, slice):
                start, stop, _ = sel.indices(size)
                counts.append((start, stop))
            else:
                counts.append(np.asarray(sel))
        if self.chunks in (None, 'contiguous'):
            n = 1
            for sel in counts:
                n *= (sel[1] - sel[0]) if isinstance(sel, tuple) else sel.size
            return n * item
        touched = 1
        for sel, chunk in zip(counts, self.chunks):
            if isinstance(sel, tuple):
                touched *= max(0, (sel[1] - 1) // chunk - sel[0] // chunk + 1) if sel[1] > sel[0] else 0
            else:
                touched *= np.unique(sel // chunk).size
        return touched * int(np.prod(self.chunks, dtype='int64')) * item

    def read(self, time_slice, lat_idx, lon_idx, permutation):
        """float64 block (time, lat, lon) with NaN for missing values, longitudes east-ward."""
        index = [None, None, None]
        index[self.order[0]] = time_slice
        index[self.order[1]] = _as_slice(lat_idx)
        index[self.order[2]] = _as_slice(lon_idx)
        self.budget.spend(self._decoded_bytes(index))
        block = self.var[tuple(index)]
        block = np.ma.filled(np.ma.masked_invalid(np.ma.asarray(block, dtype='float64')), np.nan)
        block = np.transpose(block, axes=np.argsort(self.order))  # -> (time, lat, lon)
        return block[:, :, permutation]


def _as_slice(indices):
    """A contiguous index array as a slice (one hyperslab read instead of a point selection)."""
    indices = np.asarray(indices)
    if indices.size and np.all(np.diff(indices) == 1):
        return slice(int(indices[0]), int(indices[-1]) + 1)
    return indices


def _year_slices(dates):
    years = np.array([d.year for d in dates])
    for year in np.unique(years):
        index = np.nonzero(years == year)[0]
        yield int(year), slice(int(index[0]), int(index[-1]) + 1)


def _time_blocks(grid, lat_idx, lon_idx):
    """(year, time slice) pieces of at most one year and MAX_READ_BLOCK_BYTES (float64) each."""
    cells = max(1, int(lat_idx.size) * int(lon_idx.size))
    rows = MAX_READ_BLOCK_BYTES // (cells * 8)
    if rows < 1:
        raise UploadError(f'The forcing window around the basin has {cells:,} cells; that is too many to check.',
                          code='grid_too_large', variable=grid.var.name)
    for year, part in _year_slices(grid.dates):
        for start in range(part.start, part.stop, rows):
            yield year, slice(start, min(start + rows, part.stop))


def _three_d(datasets):
    return [(ds, name) for ds in datasets for name, var in ds.variables.items() if var.ndim == 3]


def _pick_variable(datasets, names, label):
    """(dataset, name) of the one 3-D variable called one of ``names`` in the opened file(s)."""
    three_d = _three_d(datasets)
    found = [(ds, n) for ds, n in three_d if n.lower() in names]
    if len(found) != 1:
        raise UploadError(
            f'The {label} file must contain exactly one 3-D variable named ' + ', '.join(names)
            + f'; found 3-D variables: {", ".join(n for _, n in three_d) or "none"}.', code='variable_names',
            expected=', '.join(names), found=', '.join(n for _, n in three_d) or '-')
    return found[0]


_HDF5_VERSIONS_LOGGED = []


def _log_hdf5_versions():
    """The h5py pre-check and netCDF-C may use different HDF5 builds: log both (once) when they differ."""
    if _HDF5_VERSIONS_LOGGED:
        return
    _HDF5_VERSIONS_LOGGED.append(True)
    try:
        import h5py
        import netCDF4
        checked, read = h5py.version.hdf5_version, getattr(netCDF4, '__hdf5libversion__', '?')
    except ImportError:
        return
    if checked != read:
        sys.stderr.write(f'[user_inputs] HDF5 of the pre-check (h5py) {checked} differs from the one netCDF4 '
                         f'reads with ({read}); the netCDF4 filters are checked as well\n')


# Filters netCDF4 reports (Variable.filters()) that need a plugin or are not built in everywhere.
NETCDF_PLUGIN_FILTERS = ('zstd', 'bzip2', 'blosc')


def _check_netcdf_filters(ds):
    """netCDF4's own view of the compression of every variable, groups included (second check after h5py)."""
    groups = [ds]
    while groups:
        group = groups.pop()
        groups.extend(group.groups.values())
        for var in group.variables.values():
            try:
                filters = var.filters() or {}
            except (AttributeError, RuntimeError):
                # classic file
                continue
            used = [name for name in NETCDF_PLUGIN_FILTERS if filters.get(name)]
            if used:
                raise UploadError(f'Variable {var.name!r} uses the compression filter {used[0]!r}; only deflate, '
                                  'shuffle, fletcher32 and szip are accepted (recompress with '
                                  '"nccopy -d 4 in.nc out.nc").', code='hdf5_filter', where=var.name,
                                  filter=used[0])


class _OpenForcing:
    """The uploaded NetCDF file(s), checked (signature, HDF5 structure) before netCDF4 opens them.

    The website uploads one file; a revalidation passes the normalised files of
    an accepted upload (one per variable).
    """

    def __init__(self, uploads):
        self.paths = [str(uploads)] if isinstance(uploads, (str, os.PathLike)) else [str(p) for p in uploads]
        if not self.paths:
            raise UploadError('No file was given.', code='file_unreadable')
        for path in self.paths:
            check_signature(path, NETCDF_SIGNATURES, 'NetCDF')
            check_hdf5_structure(path)
        self.datasets = []
        self.file_bytes = sum(os.path.getsize(path) for path in self.paths)

    def __enter__(self):
        import netCDF4
        _log_hdf5_versions()
        try:
            for path in self.paths:
                ds = netCDF4.Dataset(path)
                ds.set_auto_maskandscale(True)
                self.datasets.append(ds)
                _check_netcdf_filters(ds)
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *exc):
        for ds in self.datasets:
            ds.close()
        self.datasets = []


def _precip_factor(var):
    units = getattr(var, 'units', None)
    if units is None:
        raise UploadError(f'Variable {var.name!r} has no units attribute; state the precipitation units (mm/day).',
                          code='units_missing', variable=var.name)
    key = _unit_key(units)
    if key not in PRECIP_UNITS:
        raise UploadError(f'Precipitation units {units!r} are not accepted. Use mm/day (daily total); '
                          'kg m-2 s-1, mm s-1, m and m/day are converted.', code='precipitation_units',
                          units=str(units))
    return PRECIP_UNITS[key], str(units)


def _temperature_offset(var):
    units = getattr(var, 'units', None)
    if units is None:
        raise UploadError(f'Variable {var.name!r} has no units attribute; state the temperature units (degC).',
                          code='units_missing', variable=var.name)
    key = _unit_key(units)
    if key not in TEMPERATURE_UNITS:
        raise UploadError(f'Temperature units {units!r} of {var.name!r} are not accepted. Use degC; K is converted.',
                          code='temperature_units', units=str(units), variable=var.name)
    return TEMPERATURE_UNITS[key], str(units)


def forcing_cut_buffer(step):
    """Degrees the build cuts around the model box for a forcing grid of ``step`` degrees (src/main.py)."""
    return max(FORCING_CUT_BUFFER_DEG, 1.5 * float(step or 0.0))


def _check_extent(grid, model_box, report):
    """Forcing cell centres must enclose the model box (bilinear needs neighbours on both sides)."""
    cw, cs, ce, cn = grid.centres()
    west, south, east, north = model_box
    report.summary['grid_cell_centres'] = [round(float(v), 4) for v in (cw, cs, ce, cn)]
    report.summary['model_box_degrees'] = [round(float(v), 4) for v in model_box]
    if west < cw or east > ce or south < cs or north > cn:
        raise UploadError(
            f'The forcing grid (cell centres lon {cw:.3f}..{ce:.3f}, lat {cs:.3f}..{cn:.3f}) does not cover the '
            f'model area (lon {west:.3f}..{east:.3f}, lat {south:.3f}..{north:.3f}). Extend the file by at least '
            f'one grid cell, better {forcing_cut_buffer(max(grid.dlon, grid.dlat)):g} degrees, around the basin.',
            code='coverage',
            west=round(west, 3), east=round(east, 3), south=round(south, 3), north=round(north, 3))
    ew, es, ee, en = grid.edges()
    b = round(forcing_cut_buffer(max(grid.dlon, grid.dlat)), 3)
    if west - b < ew or east + b > ee or south - b < es or north + b > en:
        report.warn(
            f'The forcing grid ends within {b} degrees of the model area; the preprocessing cuts a smaller '
            'window than usual (values inside the grid are unaffected).', code='tight_extent', degrees=b)


def _check_time(dates, ys, ye, report):
    first, last = dates[0], dates[-1]
    report.summary.update(first_date=first.isoformat(), last_date=last.isoformat(),
                          first_year=first.year if (first.month, first.day) == (1, 1) else first.year + 1,
                          last_year=last.year if (last.month, last.day) == (12, 31) else last.year - 1)
    need_first, need_last = _dt.date(ys, 1, 1), _dt.date(ye, 12, 31)
    if first > need_first or last < need_last:
        raise UploadError(
            f'The file covers {first} to {last}; the model years {ys}-{ye} (including the spin-up) need every day '
            f'from {need_first} to {need_last}.', code='time_coverage', first=first.isoformat(),
            last=last.isoformat(), need_first=need_first.isoformat(), need_last=need_last.isoformat())
    history = ys - report.summary['first_year']
    report.summary['history_years_before_start'] = history
    if history <= 0:
        report.warn(
            'The file starts with the model years. Years before the model start would give the slow groundwater '
            'layer a precipitation history; without them the spin-up fallback is used.', code='no_history')


def _grid_summary(grid, report):
    report.summary.update(grid_step_degrees=[round(grid.dlon, 6), round(grid.dlat, 6)],
                          grid_size=[int(grid.lon.size), int(grid.lat.size)], days=len(grid.dates))
    step = max(grid.dlon, grid.dlat)
    if step > MAX_FORCING_STEP_DEG * 1.001:
        raise UploadError(f'The forcing grid step ({step:g} degrees) is coarser than {MAX_FORCING_STEP_DEG} degrees; '
                          f'regrid the data to {MAX_FORCING_STEP_DEG:g} degrees or finer (e.g. cdo remapbil).',
                          code='grid_too_coarse',
                          step=round(step, 4), limit=MAX_FORCING_STEP_DEG)
    if step > COARSE_FORCING_STEP_DEG:
        report.warn(f'The forcing grid is coarse ({step:g} degrees); few cells describe the basin.',
                    code='grid_coarse', step=round(step, 4))


def _clip_tiny_negative(block):
    """Set precipitation in (PRECIP_NEGATIVE_TOLERANCE, 0) to 0; returns the number of values changed."""
    tiny = (block < 0.0) & (block >= PRECIP_NEGATIVE_TOLERANCE)
    count = int(tiny.sum())
    if count:
        block[tiny] = 0.0
    return count


def _scan(grid, factor, offset, ys, ye, model_box, label, report, value_range, clip_negative=False):
    """Missing values and range on the cells the model can read, year by year; returns daily cell means."""
    lat_idx, lon_idx, perm = grid.window(model_box, max(grid.dlon, grid.dlat) * 1.01)
    if lat_idx.size == 0 or lon_idx.size == 0:
        raise UploadError('No forcing cell lies inside the model area.', code='coverage')
    missing_total = values_total = 0
    for year, part in _time_blocks(grid, lat_idx, lon_idx):
        block = grid.read(part, lat_idx, lon_idx, perm) * factor + offset
        if clip_negative:
            _clip_tiny_negative(block)
        missing = ~np.isfinite(block)
        in_model = ys <= year <= ye
        if in_model and missing.any():
            ti, row, col = np.argwhere(missing)[0]
            day = grid.dates[part.start + ti]
            raise UploadError(
                f'{label}: missing value on {day} at lon {grid.lon[lon_idx][perm][col]:.3f}, '
                f'lat {grid.lat[lat_idx][row]:.3f}; the model area must be complete in the model years.',
                code='missing_value', variable=label, date=day.isoformat(),
                lon=round(float(grid.lon[lon_idx][perm][col]), 3), lat=round(float(grid.lat[lat_idx][row]), 3))
        missing_total += int(missing.sum())
        values_total += int(missing.size)
        finite = block[~missing]
        if in_model and finite.size:
            low, high = value_range
            if finite.min() < low or finite.max() > high:
                bad = np.argwhere((block < low) | (block > high))[0]
                day = grid.dates[part.start + bad[0]]
                raise UploadError(f'{label}: value {block[tuple(bad)]:.4g} on {day} is outside {low:g}..{high:g} '
                                  '(after unit conversion); check the units.', code='value_out_of_range',
                                  variable=label, value=float(block[tuple(bad)]), date=day.isoformat(),
                                  low=low, high=high)
        yield year, block
    share = missing_total / values_total if values_total else 0.0
    report.summary.setdefault('missing_share_model_area', {})[label] = round(share, 6)
    if share:
        report.warn(f'{label}: {share:.2%} of the values around the model area are missing '
                    '(outside the model years only).', code='missing_before_start', variable=label,
                    share=round(share * 100, 2))


def _write_normalised(path, grid, lat_idx, lon_idx, perm, var_name, units, long_name, attrs, blocks):
    """NetCDF-4 with time/lat/lon and one float32 variable; blocks yields (time, lat, lon) arrays in order."""
    import netCDF4
    tmp = Path(str(path) + '.tmp')
    first = grid.dates[0]
    lat = grid.lat[lat_idx]
    lon = grid.lon[lon_idx][perm]
    with netCDF4.Dataset(tmp, 'w', format='NETCDF4') as out:
        out.createDimension('time', None)
        out.createDimension('lat', lat.size)
        out.createDimension('lon', lon.size)
        tvar = out.createVariable('time', 'i4', ('time',))
        tvar.units = f'days since {first.isoformat()} 00:00:00'
        tvar.calendar = 'standard'
        tvar.standard_name = 'time'
        tvar.axis = 'T'
        lat_type, lon_type = (dtype if np.dtype(dtype).kind == 'f' else np.dtype('f8') for dtype in grid.coord_dtypes)
        lat_var = out.createVariable('lat', lat_type, ('lat',))
        lat_var[:] = lat
        lat_var.units, lat_var.standard_name, lat_var.axis = 'degrees_north', 'latitude', 'Y'
        lon_var = out.createVariable('lon', lon_type, ('lon',))
        lon_var[:] = lon
        lon_var.units, lon_var.standard_name, lon_var.axis = 'degrees_east', 'longitude', 'X'
        # About one year of days per chunk, never above half the accepted chunk size,
        # so the normalised file passes a later check (revalidation) itself.
        rows = max(1, min(366, len(grid.dates), MAX_CHUNK_BYTES // 2 // (4 * lat.size * lon.size)))
        chunks = (rows, lat.size, lon.size)
        # No _FillValue: missing values are stored as NaN, which every reader
        # (xarray, netCDF4 + nanmean in precip_history_table, ncks) keeps as NaN.
        data = out.createVariable(var_name, 'f4', ('time', 'lat', 'lon'), zlib=True, complevel=4,
                                  chunksizes=chunks, fill_value=False)
        data.units = units
        data.long_name = long_name
        out.Conventions = 'CF-1.8'
        for key, value in attrs.items():
            setattr(out, key, value)
        start = 0
        for block in blocks:
            stop = start + block.shape[0]
            tvar[start:stop] = np.arange(start, stop, dtype='int32')
            data[start:stop, :, :] = block.astype('float32')
            start = stop
    os.replace(tmp, path)


def _find_orography(datasets, grid):
    """(variable, factor to m, units) of the optional 2-D reference elevation on the forcing grid, or None.

    Accepted: orog | z | elevation | surface_altitude in m, or z as geopotential
    (m2 s-2, divided by 9.80665); 2-D (lat, lon) or with one leading time step
    (the ERA5 invariant file). It must use the forcing grid itself.
    """
    found = [var for ds in datasets for name, var in ds.variables.items()
             if name.lower() in OROGRAPHY_NAMES and var.ndim in (2, 3)]
    if not found:
        return None
    if len(found) > 1:
        raise UploadError('The file has more than one reference elevation variable ('
                          + ', '.join(v.name for v in found) + '); keep one.', code='orography_ambiguous')
    var = found[0]
    ds = var.group()
    if var.ndim == 3 and var.shape[0] != 1:
        raise UploadError(f'The reference elevation {var.name!r} must be 2-D (lat, lon).', code='orography_grid',
                          variable=var.name)
    try:
        lat_name = _axis(ds, var, LAT_NAMES, 'latitude')
        lon_name = _axis(ds, var, LON_NAMES, 'longitude')
    except UploadError as exc:
        raise UploadError(f'The reference elevation {var.name!r} has no latitude/longitude axes: {exc}',
                          code='orography_grid', variable=var.name) from exc
    lat = np.asarray(ds.variables[lat_name][:], dtype='float64').ravel()
    lon = np.asarray(ds.variables[lon_name][:], dtype='float64').ravel()
    lon = _wrapped_lon(lon) if np.any(np.abs(lon) > 180.0) else lon
    tol = 1e-3 * min(grid.dlat, grid.dlon)
    if (lat.shape != grid.lat.shape or lon.shape != grid.lon.shape or np.max(np.abs(lat - grid.lat)) > tol
            or np.max(np.abs(lon - grid.lon)) > tol):
        raise UploadError(f'The reference elevation {var.name!r} is not on the grid of the forcing variable.',
                          code='orography_grid', variable=var.name)
    units = getattr(var, 'units', None)
    if units is None or _unit_key(units) not in OROGRAPHY_UNITS:
        raise UploadError(f'The reference elevation {var.name!r} has units {units!r}; use m (or m2 s-2 for '
                          'geopotential z).', code='orography_units', variable=var.name, units=str(units))
    order = (var.dimensions.index(lat_name), var.dimensions.index(lon_name))
    return var, OROGRAPHY_UNITS[_unit_key(units)], str(units), order


def _write_reference_elevation(orography, grid, lat_idx, lon_idx, perm, model_box, output, report):
    """reference_elevation.tif (and orog.nc) on the cropped forcing grid; without orography the build uses SRTM."""
    if orography is None:
        report.summary['reference_elevation'] = {'source': 'srtm_cell_average'}
        report.warn('The file has no reference elevation, so the model assumes that the forcing values belong to '
                    'the SRTM elevation averaged over each forcing cell: the temperature lapse-rate and '
                    'precipitation-gradient corrections start from that elevation. For reanalysis data the '
                    'product\'s own orography can differ a lot (ERA5-Land vs. the SRTM average in the Pamir: '
                    'standard deviation about 270 m, about +-2.7 K). Add the orography of the product as a 2-D '
                    'variable orog (m) or z (geopotential, m2 s-2) on the same grid.',
                    code='reference_elevation_default')
        return
    import rasterio
    from rasterio.transform import from_origin
    var, factor, units, (lat_axis, lon_axis) = orography
    values = np.ma.filled(np.ma.masked_invalid(np.ma.asarray(var[:], dtype='float64')), np.nan)
    values = values.reshape([n for n in values.shape if n != 1] if values.ndim == 3 else values.shape)
    if lat_axis > lon_axis:
        values = values.T
    values = values[np.ix_(lat_idx, lon_idx)][:, perm] * factor
    lat = grid.lat[lat_idx]
    lon = grid.lon[lon_idx][perm]
    inner = grid.window(model_box, max(grid.dlon, grid.dlat) * 1.01)
    inner_lat = np.isin(lat_idx, inner[0])
    inner_lon = np.isin(lon_idx[perm], inner[1])
    model_area = values[np.ix_(inner_lat, inner_lon)]
    if not np.all(np.isfinite(model_area)):
        raise UploadError(f'The reference elevation {var.name!r} has missing values in the model area.',
                          code='orography_missing', variable=var.name)
    finite = values[np.isfinite(values)]
    low, high = float(finite.min()), float(finite.max())
    if low < DEM_RANGE_M[0] or high > DEM_RANGE_M[1]:
        raise UploadError(f'The reference elevation {var.name!r} ({low:.0f}..{high:.0f} m after unit conversion) '
                          f'lies outside {DEM_RANGE_M[0]:g}..{DEM_RANGE_M[1]:g} m; check its units.',
                          code='orography_units', variable=var.name, units=units)
    if lat[0] < lat[-1]:
        # north-up raster
        values, lat = values[::-1], lat[::-1]
    tif = Path(output) / REFERENCE_TIF
    with rasterio.open(tif, 'w', driver='GTiff', width=lon.size, height=lat.size, count=1, dtype='float32',
                       crs='EPSG:4326', nodata=-9999.0,
                       transform=from_origin(float(lon[0]) - grid.dlon / 2, float(lat[0]) + grid.dlat / 2,
                                             grid.dlon, grid.dlat)) as dst:
        dst.write(np.where(np.isfinite(values), values, -9999.0).astype('float32'), 1)
        dst.update_tags(source='user_upload', variable=var.name, units=units)
    import netCDF4
    with netCDF4.Dataset(Path(output) / OROGRAPHY_NC, 'w', format='NETCDF4') as out:
        out.createDimension('lat', lat.size)
        out.createDimension('lon', lon.size)
        lat_type, lon_type = (d if np.dtype(d).kind == 'f' else np.dtype('f8') for d in grid.coord_dtypes)
        out.createVariable('lat', lat_type, ('lat',))[:] = lat
        out['lat'].units = 'degrees_north'
        out.createVariable('lon', lon_type, ('lon',))[:] = lon
        out['lon'].units = 'degrees_east'
        orog = out.createVariable('orog', 'f4', ('lat', 'lon'), zlib=True, fill_value=False)
        orog[:] = values.astype('float32')
        orog.units = 'm'
        orog.long_name = 'reference elevation of the forcing'
    report.outputs['reference_elevation'] = REFERENCE_TIF
    report.outputs['orography_file'] = OROGRAPHY_NC
    report.summary['reference_elevation'] = {'source': 'upload', 'variable': var.name, 'units': units,
                                             'range_m': [round(low, 1), round(high, 1)]}


def _crop(grid, model_box):
    step = max(grid.dlon, grid.dlat)
    # the build cut of this grid plus the 0.5 degree cache snap and slack, and one cell
    margin = max(NORMALISED_CROP_MARGIN_DEG, forcing_cut_buffer(step) + 0.7) + step
    lat_idx, lon_idx, perm = grid.window(model_box, margin)
    return lat_idx, lon_idx, perm


def _source_attrs(kind_key, original_name, sha256):
    attrs = {kind_key: 'user_upload', 'source_file': original_name or '', 'source_sha256': sha256 or '',
             'history': f'{_dt.datetime.now(_dt.timezone.utc):%Y-%m-%dT%H:%M:%SZ} Hydro2Go upload normalisation '
                        '(unit conversion, coordinate names, crop; native grid kept)'}
    return attrs


def process_precipitation(upload, model_box, ys, ye, output, report, original_name='', sha256=''):
    with _OpenForcing(upload) as files:
        ds, name = _pick_variable(files.datasets, PRECIP_NAMES, 'precipitation')
        grid = ForcingGrid(ds, name, ReadBudget(file_bytes=files.file_bytes))
        factor, units = _precip_factor(grid.var)
        report.summary.update(variable=name, units=units, conversion_factor_to_mm_day=factor)
        _grid_summary(grid, report)
        _check_time(grid.dates, ys, ye, report)
        _check_extent(grid, model_box, report)
        orography = _find_orography(files.datasets, grid)
        annual = {}
        for year, block in _scan(grid, factor, 0.0, ys, ye, model_box, 'precipitation', report,
                                 (0.0, PRECIP_MAX_MM_DAY), clip_negative=True):
            if ys <= year <= ye:
                annual[year] = annual.get(year, 0.0) + float(np.nansum(np.nanmean(block, axis=(1, 2))))
        mean_annual = float(np.mean(list(annual.values()))) if annual else float('nan')
        report.summary['mean_annual_precipitation_mm_model_area'] = round(mean_annual, 1)
        if not (10.0 <= mean_annual <= 10000.0):
            report.warn(f'The mean annual precipitation around the basin is {mean_annual:.1f} mm; '
                        'check the units.', code='precipitation_total', mm=round(mean_annual, 1))
        lat_idx, lon_idx, perm = _crop(grid, model_box)
        out = Path(output) / 'prcp.nc'
        clipped = [0]

        def blocks():
            for _, part in _time_blocks(grid, lat_idx, lon_idx):
                block = grid.read(part, lat_idx, lon_idx, perm) * factor
                clipped[0] += _clip_tiny_negative(block)
                yield block
        _write_normalised(out, grid, lat_idx, lon_idx, perm, 'pr', 'mm/day', 'daily precipitation',
                          _source_attrs('precipitation_source', original_name, sha256), blocks())
        report.outputs['prcp_file'] = out.name
        report.summary['tiny_negative_values_set_to_zero'] = clipped[0]
        if clipped[0]:
            report.warn(f'{clipped[0]} precipitation values between {PRECIP_NEGATIVE_TOLERANCE:g} and 0 mm/day '
                        '(regridding noise) were set to 0.', code='negative_precipitation_clipped', count=clipped[0])
        _write_reference_elevation(orography, grid, lat_idx, lon_idx, perm, model_box, output, report)


def process_temperature(upload, model_box, ys, ye, output, report, original_name='', sha256=''):
    with _OpenForcing(upload) as files:
        three_d = _three_d(files.datasets)
        names, sources = {}, {}
        for slot, accepted in TEMPERATURE_NAMES.items():
            found = [(ds, n) for ds, n in three_d if n.lower() in accepted]
            if len(found) != 1:
                listed = ", ".join(n for _, n in three_d) or "none"
                raise UploadError(
                    'The temperature file must contain three 3-D variables: daily mean (tas, tmean or t2m), '
                    f'minimum (tasmin or tmin) and maximum (tasmax or tmax); found: {listed}.',
                    code='temperature_variables', found=listed)
            sources[slot], names[slot] = found[0]
        budget = ReadBudget(file_bytes=files.file_bytes)
        grids = {slot: ForcingGrid(sources[slot], name, budget) for slot, name in names.items()}
        reference = grids['tmean']
        for slot, grid in grids.items():
            if grid.key() != reference.key() or grid.order != reference.order:
                raise UploadError(f'{names[slot]!r} does not use the grid and time axis of {names["tmean"]!r}.',
                                  code='temperature_grids')
        offsets = {}
        for slot, grid in grids.items():
            offsets[slot], units = _temperature_offset(grid.var)
            report.summary.setdefault('variables', {})[slot] = {'name': names[slot], 'units': units}
        _grid_summary(reference, report)
        _check_time(reference.dates, ys, ye, report)
        _check_extent(reference, model_box, report)
        orography = _find_orography(files.datasets, reference)
        scans = {slot: _scan(grid, 1.0, offsets[slot], ys, ye, model_box, slot, report, TEMPERATURE_RANGE_C)
                 for slot, grid in grids.items()}
        violations = checked = 0
        for (year, mean), (_, low), (_, high) in zip(scans['tmean'], scans['tmin'], scans['tmax']):
            if not ys <= year <= ye:
                continue
            bad = (low > mean + TRIO_TOLERANCE_C) | (mean > high + TRIO_TOLERANCE_C)
            violations += int(np.sum(bad))
            checked += int(bad.size)
        for scan in scans.values():
            # finish every scan (its missing-value summary runs at the end)
            for _ in scan:
                pass
        share = violations / checked if checked else 0.0
        report.summary['tmin_tmean_tmax_violation_share'] = round(share, 6)
        if share > TRIO_MAX_VIOLATION_SHARE:
            raise UploadError(f'tmin <= tmean <= tmax (tolerance {TRIO_TOLERANCE_C} degC) fails for {share:.2%} of '
                              'the cell-days in the model years; check the variable names.', code='temperature_order',
                              share=round(share * 100, 2))
        if share:
            report.warn(f'tmin <= tmean <= tmax fails for {share:.3%} of the cell-days (within tolerance).',
                        code='temperature_order_minor', share=round(share * 100, 3))
        lat_idx, lon_idx, perm = _crop(reference, model_box)
        for slot, grid in grids.items():
            filename, var_name = TEMPERATURE_OUTPUT[slot]
            out = Path(output) / filename
            blocks = (grid.read(part, lat_idx, lon_idx, perm) + offsets[slot]
                      for _, part in _time_blocks(grid, lat_idx, lon_idx))
            _write_normalised(out, grid, lat_idx, lon_idx, perm, var_name, 'degC', f'daily {slot} air temperature',
                              _source_attrs('temperature_source', original_name, sha256), blocks)
            report.outputs[{'tmean': 'tem_file', 'tmin': 'tmin_file', 'tmax': 'tmax_file'}[slot]] = filename
        _write_reference_elevation(orography, reference, lat_idx, lon_idx, perm, model_box, output, report)


# ---------------------------------------------------------------------------
# DEM
# ---------------------------------------------------------------------------

def _pixel_size_m(src):
    a, e = abs(src.transform.a), abs(src.transform.e)
    if src.crs.is_geographic:
        lat = (src.bounds.top + src.bounds.bottom) / 2.0
        return a * 111320.0 * math.cos(math.radians(lat)), e * 110574.0
    factor = src.crs.linear_units_factor[1] if src.crs.linear_units_factor else 1.0
    return a * factor, e * factor


def process_dem(upload, boundary, model_res, glacier_res, output, report, original_name='', sha256=''):
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.warp import transform_bounds
    from rasterio.windows import Window, from_bounds
    from hydroforcing.dem import grid_bounds
    check_signature(upload, TIFF_SIGNATURES, 'GeoTIFF')
    bounds, _, _ = basin_bounds(boundary)
    required = grid_bounds(bounds, max(5000, 4 * int(model_res)))
    with rasterio.Env(**SAFE_GDAL_ENV):
        with rasterio.open(upload, driver='GTiff') as src:
            if src.driver != 'GTiff':
                raise UploadError('Only GeoTIFF files are accepted.', code='bad_signature', format='GeoTIFF')
            if src.count != 1:
                raise UploadError(f'The DEM must have one band; this file has {src.count}.', code='dem_bands',
                                  count=src.count)
            if src.crs is None:
                raise UploadError('The DEM has no coordinate reference system (CRS).', code='dem_crs')
            if src.transform.b or src.transform.d:
                raise UploadError('Rotated DEM grids are not accepted.', code='dem_rotated')
            size_x, size_y = _pixel_size_m(src)
            nodata = src.nodata
            report.summary.update(crs=src.crs.to_string(), width=src.width, height=src.height,
                                  pixel_size_m=[round(size_x, 2), round(size_y, 2)], dtype=src.dtypes[0],
                                  # JSON has no NaN: a NaN nodata (common in float DEMs) is reported as "nan"
                                  nodata=None if nodata is None else (float(nodata) if math.isfinite(nodata)
                                                                      else str(nodata).lower()))
            if max(size_x, size_y) > float(model_res) * 1.001:
                raise UploadError(f'The DEM pixel size (about {max(size_x, size_y):.0f} m) is coarser than the model '
                                  f'grid ({int(model_res)} m).', code='dem_coarse',
                                  size=round(max(size_x, size_y)), model_res=int(model_res))
            if glacier_res and max(size_x, size_y) > float(glacier_res) * 1.5:
                report.warn(
                    f'The DEM pixel size (about {max(size_x, size_y):.0f} m) is coarser than the glacier sub-grid '
                    f'({int(glacier_res)} m); glacier elevations become smoother.', code='dem_glacier_coarse',
                    size=round(max(size_x, size_y)), glacier_res=int(glacier_res))
            box = required if src.crs.is_geographic else transform_bounds('EPSG:4326', src.crs, *required, densify_pts=21)
            left, bottom, right, top = src.bounds
            if box[0] < left or box[2] > right or box[1] < bottom or box[3] > top:
                raise UploadError(
                    f'The DEM does not cover the basin plus {max(5000, 4 * int(model_res)) / 1000:g} km '
                    f'(needed lon {required[0]:.3f}..{required[2]:.3f}, lat {required[1]:.3f}..{required[3]:.3f}).',
                    code='dem_coverage', west=round(required[0], 3), east=round(required[2], 3),
                    south=round(required[1], 3), north=round(required[3], 3))
            if src.nodata is None:
                report.warn('The DEM has no nodata value; gaps would read as ordinary elevations.', code='dem_no_nodata')
            basin = bounds if src.crs.is_geographic else transform_bounds('EPSG:4326', src.crs, *bounds, densify_pts=21)
            window = from_bounds(*basin, transform=src.transform).round_offsets().round_lengths()
            scale = max(1.0, math.sqrt(max(1, window.width * window.height) / DEM_SAMPLE_CELLS))
            shape = (max(1, int(window.height / scale)), max(1, int(window.width / scale)))
            values = src.read(1, window=window, out_shape=shape, masked=True, resampling=Resampling.nearest)
            data = np.ma.filled(values.astype('float64'), np.nan)
            if nodata is not None and math.isfinite(nodata):
                data[data == float(nodata)] = np.nan
            missing = ~np.isfinite(data)
            share = float(missing.mean()) if missing.size else 1.0
            report.summary['nodata_share_basin_box'] = round(share, 6)
            if share > DEM_MAX_NODATA_SHARE:
                raise UploadError(f'{share:.1%} of the DEM cells around the basin are missing (at most '
                                  f'{DEM_MAX_NODATA_SHARE:.0%} allowed).', code='dem_missing',
                                  share=round(share * 100, 1))
            if share:
                report.warn(f'{share:.2%} of the DEM cells around the basin are missing.', code='dem_missing_minor',
                            share=round(share * 100, 2))
            finite = data[~missing]
            if finite.size:
                low, high = float(finite.min()), float(finite.max())
                report.summary['elevation_range_m'] = [round(low, 1), round(high, 1)]
                if low < DEM_RANGE_M[0] or high > DEM_RANGE_M[1]:
                    raise UploadError(f'DEM values {low:.0f}..{high:.0f} lie outside {DEM_RANGE_M[0]:g}..'
                                      f'{DEM_RANGE_M[1]:g} m; elevations must be in metres.', code='dem_range',
                                      low=round(low), high=round(high))
            # Stored: the window the model needs plus the same margin again (a boundary
            # adjusted during the review is checked against this copy), never the whole file.
            keep = grid_bounds(bounds, 2 * max(5000, 4 * int(model_res)))
            keep = keep if src.crs.is_geographic else transform_bounds('EPSG:4326', src.crs, *keep, densify_pts=21)
            keep = (max(keep[0], left), max(keep[1], bottom), min(keep[2], right), min(keep[3], top))
            crop = from_bounds(*keep, transform=src.transform).round_offsets(op='floor').round_lengths(op='ceil')
            crop = crop.intersection(Window(0, 0, src.width, src.height))
            width, height = int(crop.width), int(crop.height)
            report.summary['stored_size'] = [width, height]
            if width * height > DEM_MAX_PIXELS:
                raise UploadError(f'The DEM window the model needs has {width * height:,} pixels; at most '
                                  f'{DEM_MAX_PIXELS:,} are accepted (use a coarser DEM).', code='dem_too_large')
            profile = src.profile.copy()
            profile.update(driver='GTiff', tiled=True, blockxsize=512, blockysize=512, compress='deflate',
                           BIGTIFF='IF_SAFER', width=width, height=height,
                           transform=src.window_transform(crop))
            out = Path(output) / 'dem.tif'
            tmp = Path(str(out) + '.tmp.tif')
            with rasterio.open(tmp, 'w', **profile) as dst:
                for row in range(0, height, DEM_STRIP_ROWS):
                    rows = min(DEM_STRIP_ROWS, height - row)
                    strip = Window(int(crop.col_off), int(crop.row_off) + row, width, rows)
                    dst.write(src.read(1, window=strip), 1, window=Window(0, row, width, rows))
                dst.update_tags(source='user_upload', source_file=original_name or '', source_sha256=sha256 or '')
            os.replace(tmp, out)
    report.outputs['dem'] = out.name


# ---------------------------------------------------------------------------
# Debris cover polygons
# ---------------------------------------------------------------------------

def _unsafe_member(member):
    """A ZIP entry that points outside the archive folder or is a link: such a file is refused as a whole."""
    import stat
    name = member.filename.replace('\\', '/')
    return (name.startswith('/') or '..' in name.split('/') or re.match(r'^[A-Za-z]:', name) is not None
            or '\0' in name or stat.S_ISLNK(member.external_attr >> 16))


def _extract_shapefile(upload, folder):
    """The shapefile of a ZIP as folder/debris.shp (.shx, .dbf, .prj, .cpg); names of the archive are never used."""
    import zipfile
    import zlib
    try:
        with zipfile.ZipFile(upload) as archive:
            entries = archive.infolist()
            if any(_unsafe_member(member) for member in entries):
                raise UploadError('The ZIP has an unsafe entry (a path leaving the archive or a link).',
                                  code='debris_zip_unsafe')
            members = [m for m in entries if not m.is_dir() and not m.filename.startswith('__MACOSX/')]
            if len(members) > DEBRIS_MAX_ZIP_MEMBERS:
                raise UploadError(f'The ZIP has more than {DEBRIS_MAX_ZIP_MEMBERS} files.', code='debris_zip_members',
                                  limit=DEBRIS_MAX_ZIP_MEMBERS)
            if any(m.flag_bits & 0x1 for m in members):
                raise UploadError('The ZIP is password-protected.', code='debris_zip_encrypted')
            if sum(m.file_size for m in members) > DEBRIS_MAX_UNZIPPED_BYTES:
                raise UploadError(f'The unpacked ZIP exceeds {DEBRIS_MAX_UNZIPPED_BYTES // 2**20} MB.',
                                  code='debris_zip_too_large', limit=DEBRIS_MAX_UNZIPPED_BYTES // 2**20)
            shapes = [m for m in members if Path(m.filename).suffix.lower() == '.shp'
                      and not Path(m.filename).name.startswith('._')]
            if len(shapes) != 1:
                raise UploadError(f'The ZIP must hold exactly one shapefile; it holds {len(shapes)}.',
                                  code='debris_zip_shapefile', count=len(shapes))
            selected = Path(shapes[0].filename.replace('\\', '/'))
            components = {}
            for member in members:
                name = Path(member.filename.replace('\\', '/'))
                suffix = name.suffix.lower()
                if (name.parent == selected.parent and name.stem.lower() == selected.stem.lower()
                        and suffix in {'.shp', '.shx', '.dbf', '.prj', '.cpg'}):
                    if suffix in components:
                        raise UploadError('The ZIP holds a file of the shapefile twice.', code='debris_zip_shapefile',
                                          count=2)
                    components[suffix] = member
            missing = sorted({'.shp', '.shx', '.dbf', '.prj'} - set(components))
            if missing:
                raise UploadError(f'The shapefile in the ZIP lacks {", ".join(missing)}: .shp, .shx, .dbf and .prj '
                                  'must all be there.', code='debris_zip_components', missing=', '.join(missing))
            written = 0
            for suffix, member in components.items():
                with archive.open(member) as source, open(Path(folder) / ('debris' + suffix), 'wb') as target:
                    for chunk in iter(lambda: source.read(2**20), b''):
                        written += len(chunk)
                        if written > DEBRIS_MAX_UNZIPPED_BYTES:
                            raise UploadError(f'The unpacked ZIP exceeds {DEBRIS_MAX_UNZIPPED_BYTES // 2**20} MB.',
                                              code='debris_zip_too_large', limit=DEBRIS_MAX_UNZIPPED_BYTES // 2**20)
                        target.write(chunk)
    except (zipfile.BadZipFile, zlib.error) as exc:
        raise UploadError(f'The ZIP is damaged: {exc}', code='debris_zip_damaged') from exc
    return Path(folder) / 'debris.shp'


def _read_debris_polygons(source):
    """The polygons of a vector file, geometry only, in its own CRS; refused unless they all are polygons."""
    import pyogrio
    layers = [str(name) for name, geometry in pyogrio.list_layers(source) if geometry is not None]
    if len(layers) != 1:
        raise UploadError(f'The file must have exactly one layer with geometry; it has {len(layers)}.',
                          code='debris_layers', count=len(layers))
    info = pyogrio.read_info(source, layer=layers[0])
    if int(info.get('features') or 0) > DEBRIS_MAX_FEATURES:
        raise UploadError(f'The file has {int(info["features"]):,} features; at most {DEBRIS_MAX_FEATURES:,} are '
                          'accepted.', code='debris_features', count=int(info['features']), limit=DEBRIS_MAX_FEATURES)
    frame = pyogrio.read_dataframe(source, layer=layers[0], columns=[])
    # An undefined GeoPackage srs (ids 0 and -1) reads as a CRS named "Undefined ...".
    if frame.crs is None or 'undefined' in str(frame.crs.name).lower():
        raise UploadError('The file has no coordinate reference system (CRS).', code='debris_crs')
    frame = frame[frame.geometry.notna() & ~frame.geometry.is_empty]
    found = sorted(set(frame.geometry.geom_type) - {'Polygon', 'MultiPolygon'})
    if found:
        raise UploadError(f'Only polygons are accepted; the file also holds {", ".join(found)}.',
                          code='debris_not_polygons', found=', '.join(found))
    return frame, layers[0]


def _polygon_parts(geometry):
    """Valid single polygons of a GeoSeries: repaired, the lines and points a repair leaves dropped."""
    parts = geometry.make_valid().explode(index_parts=False)
    while parts.geom_type.isin(('MultiPolygon', 'GeometryCollection')).any():
        parts = parts.explode(index_parts=False)
    return parts[(parts.geom_type == 'Polygon') & ~parts.is_empty]


def process_debris(upload, boundary, model_res, output, report):
    """Debris-cover polygons of the upload (.zip or .gpkg), or of the stored file in a revalidation (a list:
    debris_cover.gpkg and clip_box.json), as debris_cover.gpkg cut to the model box plus DEBRIS_CLIP_MARGIN_DEG."""
    import tempfile
    import geopandas as gpd
    from shapely.errors import ShapelyError
    from shapely.geometry import box
    _, model_box, epsg = model_box_degrees(boundary, model_res)
    keep = (max(model_box[0] - DEBRIS_CLIP_MARGIN_DEG, -180.0), max(model_box[1] - DEBRIS_CLIP_MARGIN_DEG, -90.0),
            min(model_box[2] + DEBRIS_CLIP_MARGIN_DEG, 180.0), min(model_box[3] + DEBRIS_CLIP_MARGIN_DEG, 90.0))
    revalidation = not isinstance(upload, (str, os.PathLike))
    if revalidation:
        source = next(Path(path) for path in upload if Path(path).name != DEBRIS_CLIP_NAME)
        record = next(Path(path) for path in upload if Path(path).name == DEBRIS_CLIP_NAME)
        stored = json.loads(record.read_text(encoding='utf-8'))['clip_box']
        needed = (model_box[0] - DEBRIS_BUILD_MARGIN_DEG, model_box[1] - DEBRIS_BUILD_MARGIN_DEG,
                  model_box[2] + DEBRIS_BUILD_MARGIN_DEG, model_box[3] + DEBRIS_BUILD_MARGIN_DEG)
        if needed[0] < stored[0] or needed[1] < stored[1] or needed[2] > stored[2] or needed[3] > stored[3]:
            # Only the area around the previous boundary was kept: polygons of the new area may be missing.
            raise UploadError('The changed boundary reaches beyond the area kept from your file; upload the file '
                              'again.', code='debris_boundary_outside')
        keep = (max(keep[0], stored[0]), max(keep[1], stored[1]), min(keep[2], stored[2]), min(keep[3], stored[3]))
    else:
        source = Path(upload)
    suffix = source.suffix.lower()
    if suffix not in ('.zip', '.gpkg'):
        raise UploadError('Upload a .zip holding a shapefile, or a .gpkg file.', code='bad_signature',
                          format='.zip or .gpkg')
    check_signature(source, ZIP_SIGNATURES if suffix == '.zip' else GPKG_SIGNATURES,
                    'ZIP' if suffix == '.zip' else 'GeoPackage')
    with tempfile.TemporaryDirectory(dir=output, prefix='unpacked-') as unpacked:
        frame, layer = _read_debris_polygons(_extract_shapefile(source, unpacked) if suffix == '.zip' else source)
    if frame.empty and not revalidation:
        raise UploadError('The file holds no polygons.', code='debris_empty')
    try:
        invalid = int((~frame.geometry.is_valid).sum())
        repaired = _polygon_parts(frame.geometry.force_2d()).to_crs('EPSG:4326')
        # A wrong CRS shows here: coordinates that are not degrees, or that the CRS cannot place.
        bounds = repaired.bounds
        if not bounds.empty and not (np.isfinite(bounds.to_numpy()).all() and bounds['minx'].min() >= -180
                                     and bounds['maxx'].max() <= 180 and bounds['miny'].min() >= -90
                                     and bounds['maxy'].max() <= 90):
            raise UploadError('The coordinates do not fit the CRS of the file.', code='debris_coordinates')
        repaired = _polygon_parts(repaired)
        near = repaired[repaired.intersects(box(*keep))]
        kept = _polygon_parts(near.intersection(box(*keep)))
        in_box = _polygon_parts(kept[kept.intersects(box(*model_box))].intersection(box(*model_box)))
        area_km2 = float(in_box.to_crs(epsg).area.sum()) / 1e6
    except ShapelyError as exc:
        raise UploadError(f'The polygons could not be repaired: {exc}', code='debris_geometry') from exc
    report.summary.update(crs=str(frame.crs.to_string()), layer=layer, features=len(frame), invalid_repaired=invalid,
                          polygons_stored=len(kept), polygons_in_model_box=len(in_box),
                          area_km2_in_model_box=round(area_km2, 3), clip_box=[round(v, 6) for v in keep])
    if invalid:
        report.warn(f'{invalid} invalid polygon(s) were repaired.', code='debris_repaired', count=invalid)
    if in_box.empty:
        report.warn('No polygon lies in the model area: the glaciers of this basin then count as clean ice.',
                    code='debris_none_in_box')
    out = Path(output) / 'debris_cover.gpkg'
    tmp = Path(str(out) + '.tmp.gpkg')
    normalised = gpd.GeoDataFrame({'ID_ROW': np.arange(1, len(kept) + 1, dtype='int32')},
                                  geometry=kept.reset_index(drop=True), crs='EPSG:4326')
    # ID_ROW: the attribute the glacier stage rasterizes (any value above 0 is debris).
    normalised.to_file(tmp, driver='GPKG', layer='debris_cover', engine='pyogrio', geometry_type='Polygon')
    os.replace(tmp, out)
    (Path(output) / DEBRIS_CLIP_NAME).write_text(json.dumps({'clip_box': list(keep)}), encoding='utf-8')
    report.outputs['dbcovershp'] = out.name
    report.outputs['debris_clip_box'] = DEBRIS_CLIP_NAME


# ---------------------------------------------------------------------------
# Ice thickness raster
# ---------------------------------------------------------------------------

def _glacier_coverage(thickness, boundary, model_res, glacier_res, glaciers, model_box):
    """(glacier cells, of them with a thickness, cell size in m) in the model box, on the UTM grid the glacier stage
    uses (nearest neighbour, as its warp); None without a glacier polygon near the box."""
    import pyogrio
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.features import rasterize
    from rasterio.transform import from_origin
    from rasterio.vrt import WarpedVRT
    if not glaciers or not Path(glaciers).is_file():
        raise UploadError('The glacier outlines are not available on this server.', code='thickness_outlines_missing')
    _, epsg, frame = basin_bounds(boundary)
    outlines = pyogrio.read_dataframe(glaciers, bbox=tuple(model_box), columns=[])
    outlines = outlines[outlines.geometry.notna() & ~outlines.geometry.is_empty]
    if outlines.empty:
        return None
    if outlines.crs is None:
        outlines = outlines.set_crs('EPSG:4326')
    west, south, east, north = frame.to_crs(epsg).total_bounds
    pad = float(model_res)
    west, south, east, north = west - pad, south - pad, east + pad, north + pad
    size = float(glacier_res or model_res)
    size *= max(1.0, math.sqrt((east - west) * (north - south) / size ** 2 / THICKNESS_COVERAGE_CELLS))
    width, height = max(1, math.ceil((east - west) / size)), max(1, math.ceil((north - south) / size))
    transform = from_origin(west, north, size, size)
    geometry = list(outlines.to_crs(epsg).geometry)
    mask = rasterize(((shape, 1) for shape in geometry), out_shape=(height, width), transform=transform, fill=0,
                     dtype='uint8', all_touched=False).astype(bool)
    if not mask.any():
        # glaciers smaller than a cell
        mask = rasterize(((shape, 1) for shape in geometry), out_shape=(height, width), transform=transform, fill=0,
                         dtype='uint8', all_touched=True).astype(bool)
    with rasterio.open(thickness) as src, WarpedVRT(src, crs=f'EPSG:{epsg}', transform=transform, width=width,
                                                    height=height, resampling=Resampling.nearest) as warped:
        values = warped.read(1, masked=True)
    return int(mask.sum()), int((mask & ~np.ma.getmaskarray(values)).sum()), size


def process_thickness(upload, boundary, model_res, glacier_res, glaciers, output, report, original_name='', sha256=''):
    """Ice thickness of the upload (a GeoTIFF), or of the stored file in a revalidation (a list: ice_thickness.tif and
    clip_box.json), as ice_thickness.tif cut to the model box plus THICKNESS_CLIP_MARGIN_DEG. ``glaciers``: the
    outlines the job chose. 0 m counts as no data, as in Farinotti et al. (nodata 0): such glacier cells take the gap
    fill of the glacier stage instead of a thickness that says nothing about the outlines of the model."""
    import rasterio
    from rasterio.warp import transform_bounds
    from rasterio.windows import Window, from_bounds
    _, model_box, _ = model_box_degrees(boundary, model_res)
    keep = (max(model_box[0] - THICKNESS_CLIP_MARGIN_DEG, -180.0), max(model_box[1] - THICKNESS_CLIP_MARGIN_DEG, -90.0),
            min(model_box[2] + THICKNESS_CLIP_MARGIN_DEG, 180.0), min(model_box[3] + THICKNESS_CLIP_MARGIN_DEG, 90.0))
    if isinstance(upload, (str, os.PathLike)):
        source = Path(upload)
    else:
        source = next(Path(path) for path in upload if Path(path).name != DEBRIS_CLIP_NAME)
        record = next(Path(path) for path in upload if Path(path).name == DEBRIS_CLIP_NAME)
        stored = json.loads(record.read_text(encoding='utf-8'))['clip_box']
        if model_box[0] < stored[0] or model_box[1] < stored[1] or model_box[2] > stored[2] or model_box[3] > stored[3]:
            # Only the area around the previous boundary was kept: thickness of the new area may be missing.
            raise UploadError('The changed boundary reaches beyond the area kept from your file; upload the file '
                              'again.', code='thickness_boundary_outside')
        keep = (max(keep[0], stored[0]), max(keep[1], stored[1]), min(keep[2], stored[2]), min(keep[3], stored[3]))
    check_signature(source, TIFF_SIGNATURES, 'GeoTIFF')
    out = Path(output) / 'ice_thickness.tif'
    tmp = Path(str(out) + '.tmp.tif')
    with rasterio.Env(**SAFE_GDAL_ENV):
        with rasterio.open(source, driver='GTiff') as src:
            if src.driver != 'GTiff':
                raise UploadError('Only GeoTIFF files are accepted.', code='bad_signature', format='GeoTIFF')
            if src.count != 1:
                raise UploadError(f'The ice thickness file must have one band; this file has {src.count}.',
                                  code='thickness_bands', count=src.count)
            if src.crs is None:
                raise UploadError('The ice thickness file has no coordinate reference system (CRS).',
                                  code='thickness_crs')
            if src.transform.b or src.transform.d:
                raise UploadError('Rotated grids are not accepted.', code='thickness_rotated')
            if not np.issubdtype(np.dtype(src.dtypes[0]), np.integer) and not np.issubdtype(np.dtype(src.dtypes[0]), np.floating):
                raise UploadError(f'The ice thickness must be real numbers; this file holds {src.dtypes[0]}.',
                                  code='thickness_dtype', dtype=src.dtypes[0])
            if src.width * src.height > THICKNESS_MAX_FILE_PIXELS:
                raise UploadError(f'The file has {src.width * src.height:,} pixels; at most '
                                  f'{THICKNESS_MAX_FILE_PIXELS:,} are accepted. Cut it to your basin.',
                                  code='thickness_file_pixels', count=src.width * src.height,
                                  limit=THICKNESS_MAX_FILE_PIXELS)
            size_x, size_y = _pixel_size_m(src)
            nodata = src.nodata
            report.summary.update(crs=src.crs.to_string(), width=src.width, height=src.height,
                                  pixel_size_m=[round(size_x, 2), round(size_y, 2)], dtype=src.dtypes[0],
                                  # JSON has no NaN: a NaN nodata is reported as "nan"
                                  nodata=None if nodata is None else (float(nodata) if math.isfinite(nodata)
                                                                      else str(nodata).lower()))
            if glacier_res and max(size_x, size_y) > float(glacier_res) * 1.5:
                report.warn(f'The pixel size (about {max(size_x, size_y):.0f} m) is coarser than the glacier sub-grid '
                            f'({int(glacier_res)} m).', code='thickness_coarse', size=round(max(size_x, size_y)),
                            glacier_res=int(glacier_res))
            box = transform_bounds('EPSG:4326', src.crs, *model_box, densify_pts=21)
            left, bottom, right, top = src.bounds
            if (not all(math.isfinite(value) for value in box)
                    or box[2] <= left or box[0] >= right or box[3] <= bottom or box[1] >= top):
                raise UploadError('The file does not overlap the model area (longitude '
                                  f'{model_box[0]:.3f} to {model_box[2]:.3f}, latitude {model_box[1]:.3f} to '
                                  f'{model_box[3]:.3f}).', code='thickness_no_overlap', west=round(model_box[0], 3),
                                  east=round(model_box[2], 3), south=round(model_box[1], 3), north=round(model_box[3], 3))
            wanted = transform_bounds('EPSG:4326', src.crs, *keep, densify_pts=21)
            wanted = (max(wanted[0], left), max(wanted[1], bottom), min(wanted[2], right), min(wanted[3], top))
            crop = from_bounds(*wanted, transform=src.transform).round_offsets(op='floor').round_lengths(op='ceil')
            crop = crop.intersection(Window(0, 0, src.width, src.height))
            width, height = int(crop.width), int(crop.height)
            report.summary['stored_size'] = [width, height]
            if width * height > THICKNESS_MAX_STORED_PIXELS:
                raise UploadError(f'The area the model needs has {width * height:,} pixels in this file; at most '
                                  f'{THICKNESS_MAX_STORED_PIXELS:,} are accepted (use a coarser file).',
                                  code='thickness_too_large', count=width * height, limit=THICKNESS_MAX_STORED_PIXELS)
            scale, offset = src.scales[0], src.offsets[0]
            low, high = math.inf, -math.inf
            try:
                with rasterio.open(tmp, 'w', driver='GTiff', width=width, height=height, count=1, dtype='float32',
                                   crs=src.crs, transform=src.window_transform(crop), nodata=THICKNESS_NODATA, tiled=True,
                                   blockxsize=256, blockysize=256, compress='deflate', BIGTIFF='IF_SAFER') as dst:
                    for row in range(0, height, THICKNESS_STRIP_ROWS):
                        rows = min(THICKNESS_STRIP_ROWS, height - row)
                        strip = Window(int(crop.col_off), int(crop.row_off) + row, width, rows)
                        values = src.read(1, window=strip, masked=True).astype('float64')
                        data = np.ma.filled(values, np.nan) * scale + offset
                        if np.isinf(data).any():
                            raise UploadError('The file holds infinite values; use NoData for gaps.',
                                              code='thickness_range', low='-inf', high='inf')
                        finite = data[np.isfinite(data)]
                        if finite.size:
                            low, high = min(low, float(finite.min())), max(high, float(finite.max()))
                        if low < 0 or high > THICKNESS_MAX_M:
                            raise UploadError(f'Values {low:.1f}..{high:.1f} lie outside 0..{THICKNESS_MAX_M:g} m: the '
                                              'file must hold metres of ice, with gaps as NoData.',
                                              code='thickness_range', low=round(low, 1), high=round(high, 1))
                        data[~np.isfinite(data) | (data == 0)] = THICKNESS_NODATA
                        dst.write(data.astype('float32'), 1, window=Window(0, row, width, rows))
                    dst.update_tags(ICE_THICKNESS_PRODUCT=THICKNESS_PRODUCT, ICE_THICKNESS_UNITS='m (ice)',
                                    source='user_upload', source_file=original_name or '', source_sha256=sha256 or '')
                if high > -math.inf:
                    report.summary['thickness_range_m'] = [round(low, 1), round(high, 1)]
                coverage = _glacier_coverage(tmp, boundary, model_res, glacier_res, glaciers, model_box)
            except BaseException:
                tmp.unlink(missing_ok=True)
                raise
    cells, covered, size = coverage or (0, 0, 0.0)
    report.summary.update(glacier_area_km2_in_model_box=round(cells * size ** 2 / 1e6, 3),
                          glacier_coverage_percent=round(100.0 * covered / cells, 1) if cells else None,
                          clip_box=[round(value, 6) for value in keep])
    if not cells:
        report.warn('No glacier lies in the model area: the file is not used.', code='thickness_no_glaciers')
    elif not covered:
        tmp.unlink(missing_ok=True)
        raise UploadError('The file has no thickness above 0 m over the glaciers of the model area.',
                          code='thickness_no_glacier_data')
    elif 100.0 * covered / cells < THICKNESS_COVERAGE_NOTE_PERCENT:
        share = report.summary['glacier_coverage_percent']
        report.warn(f'Only {share:g} % of the glacier area in the model box has a thickness in your file; the rest is '
                    'filled from neighbouring cells.', code='thickness_low_coverage', share=share)
    os.replace(tmp, out)
    (Path(output) / DEBRIS_CLIP_NAME).write_text(json.dumps({'clip_box': list(keep)}), encoding='utf-8')
    report.outputs['ice_depth_file'] = out.name
    report.outputs['thickness_clip_box'] = DEBRIS_CLIP_NAME


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def crop_window(boundary, model_res):
    """Lon/lat windows an upload must cover (forcing: model box + build cut + one step; DEM: basin + max(5 km, 4 cells)) and crop commands."""
    from hydroforcing.dem import grid_bounds
    bounds, box, _ = model_box_degrees(boundary, model_res)
    margin = forcing_cut_buffer(WINDOW_STEP_DEG) + WINDOW_STEP_DEG
    down = lambda v, q: math.floor(round(v / q, 6)) * q  # noqa: E731
    up = lambda v, q: math.ceil(round(v / q, 6)) * q  # noqa: E731
    west, south = round(down(box[0] - margin, 0.1), 1), round(down(box[1] - margin, 0.1), 1)
    east, north = round(up(box[2] + margin, 0.1), 1), round(up(box[3] + margin, 0.1), 1)
    dem = grid_bounds(bounds, max(5000, 4 * int(model_res)))
    dw, ds, de, dn = (round(down(dem[0], 0.01), 2), round(down(dem[1], 0.01), 2),
                      round(up(dem[2], 0.01), 2), round(up(dem[3], 0.01), 2))
    east360 = lambda v: round(v % 360.0, 1)  # noqa: E731
    return {
        'model_box': [round(v, 4) for v in box],
        'forcing_window': [west, south, east, north],
        'dem_window': [dw, ds, de, dn],
        'commands': {
            'ncks': f'ncks -d lat,{south},{north} -d lon,{west},{east} in.nc out.nc',
            'ncks_0_360': f'ncks -d lat,{south},{north} -d lon,{east360(west)},{east360(east)} in.nc out.nc',
            'cdo': f'cdo sellonlatbox,{west},{east},{south},{north} in.nc out.nc',
            'gdal': f'gdal_translate -projwin {dw} {dn} {de} {ds} -projwin_srs EPSG:4326 in.tif out.tif',
        },
    }


def _finite(value):
    """The report with every NaN/inf float as None (JSON has no NaN)."""
    if isinstance(value, dict):
        return {key: _finite(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite(item) for item in value]
    if isinstance(value, (float, np.floating)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, np.integer):
        return int(value)
    return value


def validate(kind, upload, boundary, model_res, ys, ye, output, glacier_res=None, original_name='', sha256='',
             glaciers=None):
    """Validate ``upload`` (or, with revalidation, a normalised file) and write report.json; returns the report dict."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    report = Report(kind)
    report.summary.update(original_name=original_name, sha256=sha256)
    try:
        if kind not in KINDS:
            raise UploadError(f'Unknown upload kind {kind!r}.')
        if kind == 'dem':
            if not isinstance(upload, (str, os.PathLike)):
                upload = list(upload)[0]
            process_dem(upload, boundary, model_res, glacier_res, output, report, original_name, sha256)
        elif kind == 'debris':
            process_debris(upload, boundary, model_res, output, report)
        elif kind == 'thickness':
            process_thickness(upload, boundary, model_res, glacier_res, glaciers, output, report, original_name, sha256)
        else:
            _, model_box, _ = model_box_degrees(boundary, model_res)
            process = process_precipitation if kind == 'prcp' else process_temperature
            process(upload, model_box, int(ys), int(ye), output, report, original_name, sha256)
    except UploadError as exc:
        report.error(str(exc), exc.code, **exc.params)
    except MemoryError:
        report.error('The file needs more memory to be checked than the server allows.', 'too_much_memory')
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, TypeError) as exc:
        report.error(f'The file could not be read: {type(exc).__name__}: {exc}', 'file_unreadable')
    if report.errors:
        for name in list(report.outputs.values()):
            (output / name).unlink(missing_ok=True)
        report.outputs = {}
    data = _finite(report.as_dict())
    (output / REPORT_NAME).write_text(json.dumps(data, indent=2, allow_nan=False, default=str), encoding='utf-8')
    return data


LIMIT_ENV = {
    # name -> (resource, default, unit factor); set by the website, applied at the start of main()
    'HYDRO2GO_VALIDATOR_CPU_SECONDS': ('RLIMIT_CPU', 1800, 1),
    'HYDRO2GO_VALIDATOR_MEMORY_MB': ('RLIMIT_AS', 4096, 2**20),
    'HYDRO2GO_VALIDATOR_FILE_MB': ('RLIMIT_FSIZE', 300, 2**20),
}


def apply_resource_limits(environ=None):
    """Limit CPU time, address space (Linux) and written file size of this process; returns {resource: limit}."""
    environ = os.environ if environ is None else environ
    try:
        import resource
    except ImportError:
        # Windows
        return {}
    applied = {}
    for name, (attr, default, unit) in LIMIT_ENV.items():
        limit = getattr(resource, attr, None)
        if limit is None or (attr == 'RLIMIT_AS' and not sys.platform.startswith('linux')):
            continue
        try:
            value = max(1, int(environ.get(name) or default)) * unit
        except ValueError:
            value = default * unit
        soft, hard = resource.getrlimit(limit)
        if hard != resource.RLIM_INFINITY:
            value = min(value, hard)
        try:
            resource.setrlimit(limit, (value, hard if hard != resource.RLIM_INFINITY else value))
            applied[attr] = value
        except (ValueError, OSError):
            pass
    return applied


def main(argv=None):
    if argv is None:
        # the command line (website subprocess); tests call main(argv) in their own process
        apply_resource_limits()
    parser = argparse.ArgumentParser(description='Validate and normalise an uploaded DEM, forcing, debris cover or ice thickness file.')
    sub = parser.add_subparsers(dest='command', required=True)
    cmd = sub.add_parser('validate')
    cmd.add_argument('--kind', required=True, choices=KINDS)
    cmd.add_argument('--upload', required=True, action='append',
                     help='the uploaded file; repeated for the normalised files of a revalidation')
    cmd.add_argument('--boundary', required=True)
    cmd.add_argument('--model-res', required=True, type=float)
    cmd.add_argument('--glacier-res', type=float, default=None)
    cmd.add_argument('--glaciers', default=None, help='glacier outlines of the job (kind thickness)')
    cmd.add_argument('--ys', required=True, type=int)
    cmd.add_argument('--ye', required=True, type=int)
    cmd.add_argument('--output', required=True)
    cmd.add_argument('--original-name', default='')
    cmd.add_argument('--sha256', default='')
    win = sub.add_parser('window', help='print the windows an upload must cover (JSON)')
    win.add_argument('--boundary', required=True)
    win.add_argument('--model-res', required=True, type=float)
    args = parser.parse_args(argv)
    if args.command == 'window':
        print(json.dumps(crop_window(args.boundary, args.model_res)))
        return 0
    for key, value in SAFE_GDAL_ENV.items():
        os.environ.setdefault(key, value)
    upload = args.upload[0] if len(args.upload) == 1 else args.upload
    data = validate(args.kind, upload, args.boundary, args.model_res, args.ys, args.ye, args.output,
                    args.glacier_res, args.original_name, args.sha256, args.glaciers)
    print(json.dumps({'accepted': data['accepted'], 'errors': data['errors'], 'warnings': data['warnings']}))
    return 0 if data['accepted'] else 2


if __name__ == '__main__':
    sys.exit(main())

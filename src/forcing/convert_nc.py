"""Cut, reproject and write the daily forcing NetCDF files of the model."""
import re
import subprocess
import os
import numpy as np
import rasterio
import xarray as xr
import netCDF4 as nc
import rioxarray  # noqa: F401  (registers the .rio accessor)
from rasterio.enums import Resampling
import shutil
import uuid
import gc
import time


def _safe_replace(src, dst, retries=8, delay=0.5):
    for attempt in range(retries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == retries - 1:
                raise
            time.sleep(delay)


# Model forcing files: uncompressed NetCDF-3, classic (CDF-1, read by GDAL) below 2 GiB, else CDF-5.
# The time axis is unlimited and the file is written one calendar year at a time.
FORCING_NC_FORMAT_CLASSIC = 'NETCDF3_CLASSIC'
FORCING_NC_FORMAT_LARGE = 'NETCDF3_64BIT_DATA'
# 64 MiB of the 2 GiB classic limit are left for the header, coordinates and time axis.
CLASSIC_FORMAT_MAX_BYTES = 2 ** 31 - 2 ** 26


def forcing_nc_format(n_time, n_y, n_x, bytes_per_value=4):
    """NETCDF3_CLASSIC when the float32 forcing variable fits the classic limit, else CDF-5."""
    size = int(n_time) * int(n_y) * int(n_x) * int(bytes_per_value)
    return FORCING_NC_FORMAT_CLASSIC if size <= CLASSIC_FORMAT_MAX_BYTES else FORCING_NC_FORMAT_LARGE


def _year_chunks(ds):
    """Index arrays of ds.time grouped by calendar year (in file order); [None] without a time axis."""
    if 'time' not in ds.dims:
        return [None]
    years = np.array([int(t.year) for t in ds.indexes['time']])
    order = list(dict.fromkeys(years.tolist()))
    return [np.where(years == year)[0] for year in order]


def _time_encoding(times):
    """Integer days since the first day, as xarray writes a daily axis (int32 in the file)."""
    first = times[0]
    try:
        import pandas as pd
        first_text = pd.Timestamp(first).strftime('%Y-%m-%d')
        calendar = 'proleptic_gregorian'
    except (TypeError, ValueError):
        first_text = '{:04d}-{:02d}-{:02d}'.format(first.year, first.month, first.day)
        calendar = getattr(first, 'calendar', 'standard') or 'standard'
    return 'days since {} 00:00:00'.format(first_text), calendar


def _finish_reprojected(reprojected):
    """Coordinate labels for unlabelled dimensions and the 3-D variable renamed to Band1."""
    for dim in ['time', 'y', 'x']:
        if dim in reprojected.dims and dim not in reprojected.coords:
            reprojected = reprojected.assign_coords({dim: np.arange(reprojected.sizes[dim])})
    for var in list(reprojected.data_vars):
        if len(reprojected[var].dims) == 3:
            reprojected = reprojected.rename({var: "Band1"})
    return reprojected


def _append_time_chunk(path, reprojected, units, calendar):
    """Append one reprojected block along the unlimited time dimension of path."""
    values, _, _ = xr.coding.times.encode_cf_datetime(reprojected['time'].values, units, calendar)
    values = np.asarray(values)
    if not np.allclose(values, np.round(values)):
        raise ValueError(f"Forcing time steps are not whole days after {units}: {values[:3]} ...")
    with nc.Dataset(path, 'a') as out:
        start = len(out.dimensions['time'])
        stop = start + len(values)
        out.variables['time'][start:stop] = np.round(values).astype('int32')
        for var in reprojected.data_vars:
            if 'time' in reprojected[var].dims:
                block = reprojected[var].transpose('time', 'y', 'x').values.astype('float32')
                out.variables[var][start:stop, :, :] = block


def _dataset_summary(ds):
    """One line: dimensions and 3-D variables of a dataset."""
    dims = ", ".join(f"{name}={size}" for name, size in ds.sizes.items())
    variables = ", ".join(f"{name}{tuple(ds[name].dims)}" for name in ds.data_vars)
    return f"dims {dims}; variables {variables or 'none'}"


def reproject_nc(ncfile, source_srs, basedem, outpath, outname, resampling_method='nearest', valid_mask=None, precipitation=False):
    """Reproject a daily NetCDF onto the grid of ``basedem`` year by year; returns the output path."""
    print('Reprojection begin, please wait...')

    ds = xr.open_dataset(ncfile)
    if precipitation:
        ds.attrs.setdefault("precipitation_source", "local_netcdf")
    precipitation_source = ds.attrs.get("precipitation_source")
    temperature_source = ds.attrs.get("temperature_source")
    print(f"Source {os.path.basename(ncfile)}: " + _dataset_summary(ds))

    vars_to_keep = []
    for var in ds.variables:
        if len(ds[var].dims) == 3:
            vars_to_keep.append(var)
    ds = ds[vars_to_keep]
    if 'time_bnds' in ds.variables:
        ds = ds.drop_vars('time_bnds')

    # Time steps at midnight
    if 'time' in ds.coords:
        time = ds['time'].to_index()
        try:
            time = time.normalize()
        except AttributeError:  # CFTimeIndex
            import cftime
            time = xr.CFTimeIndex([cftime.DatetimeGregorian(t.year, t.month, t.day) for t in time])
        new_time = xr.DataArray(time, dims='time', name='time')
        ds = ds.assign_coords(time=new_time)
        print("Time coordinate standardized")

    ds = _standardize_forcing_grid(ds, source_srs)

    temp_output_file = os.path.join(outpath, f"temp_{outname}")
    final_output_file = os.path.join(outpath, outname)
    if os.path.exists(temp_output_file):
        os.remove(temp_output_file)
    units = calendar = None
    chunks = _year_chunks(ds)
    with rasterio.open(basedem) as src:
        grid_shape = (src.height, src.width)
        grid_crs, grid_transform = src.crs, src.transform
        model_valid = src.read_masks(1) > 0
    if (precipitation_source or temperature_source) and valid_mask:
        with rasterio.open(valid_mask) as mask:
            if mask.shape != grid_shape or mask.crs != grid_crs or mask.transform != grid_transform:
                raise ValueError(('Temperature' if temperature_source else 'Precipitation') + ' validation mask does not match model grid')
            model_valid = mask.read_masks(1) > 0
    n_time = ds.sizes.get('time', 1)
    n_vars = sum(1 for var in ds.data_vars if len(ds[var].dims) == 3)
    nc_format = forcing_nc_format(n_time * max(1, n_vars), *grid_shape)
    size_gib = n_time * max(1, n_vars) * grid_shape[0] * grid_shape[1] * 4 / 2 ** 30
    print(f"Writing {outname} as {nc_format} ({n_time} days x {grid_shape[0]} x {grid_shape[1]} cells, "
          f"{size_gib:.2f} GiB)" + ("" if nc_format == FORCING_NC_FORMAT_CLASSIC else
                                    "; above the 2 GiB classic limit, so CDF-5 (GDAL/QGIS cannot open it)."))
    for number, indexer in enumerate(chunks):
        part = ds if indexer is None else ds.isel(time=indexer)
        reprojected = _finish_reprojected(_reproject_to_model_grid(part, basedem, resampling_method))
        if precipitation_source:
            values = reprojected['Band1'].transpose('time', 'y', 'x').values
            bad = (~np.isfinite(values) | (values < 0)) & model_valid[None, :, :]
            if np.any(bad):
                ti, row, col = np.argwhere(bad)[0]
                day = str(reprojected.time.values[ti])[:10]
                raise ValueError(f'Precipitation: {precipitation_source}: missing/negative precipitation on {day} '
                                 f'at model row={row}, col={col}; source coverage is incomplete')
        if temperature_source:
            values = reprojected['Band1'].transpose('time', 'y', 'x').values
            # plausible air/surface temperature [degC]
            bad = (~np.isfinite(values) | (values < -120) | (values > 90)) & model_valid[None, :, :]
            if np.any(bad):
                ti, row, col = np.argwhere(bad)[0]
                day = str(reprojected.time.values[ti])[:10]
                raise ValueError(f'Temperature: {temperature_source}: missing/invalid temperature on {day} '
                                 f'at model row={row}, col={col}; source coverage is incomplete')
        if number == 0:
            print("Reprojected (first year): " + _dataset_summary(reprojected))
            encoding = {var: {'dtype': 'float32', 'zlib': False, 'complevel': None} for var in reprojected.data_vars}
            unlimited = []
            if 'time' in reprojected.dims:
                units, calendar = _time_encoding(ds.indexes['time'])
                encoding['time'] = {'units': units, 'calendar': calendar, 'dtype': 'int32'}
                unlimited = ['time']
            reprojected.to_netcdf(temp_output_file, format=nc_format, engine='netcdf4',
                                  encoding=encoding, unlimited_dims=unlimited)
        else:
            _append_time_chunk(temp_output_file, reprojected, units, calendar)
        reprojected.close()
        del reprojected, part
        gc.collect()
    ds.close()
    gc.collect()

    _safe_replace(temp_output_file, final_output_file)

    return final_output_file


def _standardize_forcing_grid(ds, source_srs):
    """Longitudes in -180..180, north-up and eastward order, x/y names and a CRS."""
    for coord in ['lon', 'longitude', 'x']:
        if coord in ds.coords:
            ds[coord] = (ds[coord] + 180) % 360 - 180

    for lat_coord in ['lat', 'latitude', 'y']:
        if lat_coord in ds.coords and ds[lat_coord].values[0] < ds[lat_coord].values[-1]:
            ds = ds.sortby(lat_coord, ascending=False)
    for lon_coord in ['lon', 'longitude', 'x']:
        if lon_coord in ds.coords and ds[lon_coord].values[0] > ds[lon_coord].values[-1]:
            ds = ds.sortby(lon_coord)

    rename_dict = {coord: 'x' for coord in ['lon', 'longitude'] if coord in ds.coords}
    rename_dict.update({coord: 'y' for coord in ['lat', 'latitude'] if coord in ds.coords})
    ds = ds.rename(rename_dict)

    ds.rio.write_crs(source_srs, inplace=True)
    return ds


GEE_REPROJECT_VERSION = 1
PRECIPITATION_REPROJECT_VERSION = 2


def _exact_nearest_to_model_grid(ds, dst_crs, dst_transform, shape):
    """Nearest source cell of each model cell by the exact inverse transform (precipitation and its DEM)."""
    from pyproj import Transformer
    height, width = shape
    rows, cols = np.indices(shape, dtype='float64')
    xx = dst_transform.c + dst_transform.a * (cols + .5) + dst_transform.b * (rows + .5)
    yy = dst_transform.f + dst_transform.d * (cols + .5) + dst_transform.e * (rows + .5)
    lon, lat = Transformer.from_crs(dst_crs, ds.rio.crs, always_xy=True).transform(xx, yy)
    inverse = ~ds.rio.transform()
    source_cols, source_rows = inverse * (lon, lat)
    finite = np.isfinite(source_cols) & np.isfinite(source_rows)
    source_cols = np.floor(np.where(finite, source_cols, 0)).astype('int64')
    source_rows = np.floor(np.where(finite, source_rows, 0)).astype('int64')
    valid = finite & (source_cols >= 0) & (source_cols < ds.sizes['x']) & (source_rows >= 0) & (source_rows < ds.sizes['y'])
    source_cols = source_cols.clip(0, ds.sizes['x'] - 1)
    source_rows = source_rows.clip(0, ds.sizes['y'] - 1)
    variables = {}
    for name, field in ds.data_vars.items():
        if field.ndim != 3:
            continue
        values = field.transpose('time', 'y', 'x').values[:, source_rows, source_cols]
        values = np.where(valid[None, :, :], values, np.nan)
        variables[name] = (('time', 'y', 'x'), values, field.attrs.copy())
    result = xr.Dataset(variables, coords={'time': ds.time,
        'x': dst_transform.c + (np.arange(width) + .5) * dst_transform.a,
        'y': dst_transform.f + (np.arange(height) + .5) * dst_transform.e}, attrs=ds.attrs.copy())
    result.rio.write_crs(dst_crs, inplace=True)
    result.rio.write_transform(dst_transform, inplace=True)
    return result


def _reproject_to_model_grid(ds, basedem, resampling_method):
    """Resample a standardized forcing dataset onto the grid of basedem."""
    with rasterio.open(basedem) as src:
        dst_crs = src.crs
        dst_transform = src.transform
        dst_width, dst_height = src.width, src.height

    if ds.attrs.get('precipitation_source') and resampling_method in ('nearest', 'near'):
        return _exact_nearest_to_model_grid(ds, dst_crs, dst_transform, (dst_height, dst_width))

    resampling = Resampling[resampling_method]
    return ds.rio.reproject(
        dst_crs,
        transform=dst_transform,
        shape=(dst_height, dst_width),
        resampling=resampling,
    )


def product_dem_on_model_grid(aligned_dem_tif, forcing_nc, basedem, resampling_method, source_srs='EPSG:4326', precipitation=False):
    """Product DEM (on the forcing cells) resampled to the model grid like the forcing [m, float64, NaN = no data]."""
    with rasterio.open(aligned_dem_tif) as src:
        dem = src.read(1).astype(np.float64)
        dem_nodata = src.nodata
        dem_transform = src.transform
    if dem_nodata is not None:
        dem[dem == dem_nodata] = np.nan

    with xr.open_dataset(forcing_nc, decode_times=False) as fds:
        lon_name = next((n for n in ('lon', 'longitude', 'x') if n in fds.coords), None)
        lat_name = next((n for n in ('lat', 'latitude', 'y') if n in fds.coords), None)
        if lon_name is None or lat_name is None:
            raise ValueError("Cannot find lon/lat coordinates in forcing NetCDF: {}".format(forcing_nc))
        precipitation_source = fds.attrs.get('precipitation_source') or ('local_netcdf' if precipitation else None)
        lon = fds[lon_name].values.copy()
        lat = fds[lat_name].values.copy()
        # Warp in the data type of the forcing, as reproject_nc does.
        data_dtype = next((fds[v].dtype for v in fds.data_vars if fds[v].ndim == 3), np.dtype('float32'))

    # For every forcing coordinate, take the aligned-DEM pixel centred on it.
    lon_norm = (np.asarray(lon, dtype=np.float64) + 180.0) % 360.0 - 180.0
    cols = np.floor((lon_norm - dem_transform.c) / dem_transform.a).astype(int)
    rows = np.floor((np.asarray(lat, dtype=np.float64) - dem_transform.f) / dem_transform.e).astype(int)
    if cols.min() < 0 or rows.min() < 0 or cols.max() >= dem.shape[1] or rows.max() >= dem.shape[0]:
        raise ValueError("Aligned product DEM {} does not cover the forcing grid of {}".format(aligned_dem_tif, forcing_nc))
    field = dem[np.ix_(rows, cols)].astype(data_dtype)[np.newaxis, :, :]

    ds = xr.Dataset(
        {'product_dem': (('time', lat_name, lon_name), field)},
        coords={'time': [0], lat_name: lat, lon_name: lon},
    )
    if precipitation_source:
        ds.attrs['precipitation_source'] = precipitation_source
    ds = _standardize_forcing_grid(ds, source_srs)
    reprojected = _reproject_to_model_grid(ds, basedem, resampling_method)
    return np.asarray(reprojected['product_dem'].values[0], dtype=np.float64)


def write_model_minus_product_dem(model_dem_tif, aligned_dem_tif, forcing_nc, resampling_method, out_tif,
                                  source_srs='EPSG:4326', nodata=-9999.0, valid_mask=None, precipitation=False):
    """Write model DEM minus resampled product DEM [m] for the [TGRADIENT]/[PGRADIENT] corrections; returns out_tif."""
    product = product_dem_on_model_grid(aligned_dem_tif, forcing_nc, model_dem_tif, resampling_method, source_srs, precipitation=precipitation)
    with rasterio.open(model_dem_tif) as src:
        model = src.read(1).astype(np.float64)
        crs, transform = src.crs, src.transform
        model_nodata = src.nodata
    valid = np.isfinite(model) & np.isfinite(product)
    if model_nodata is not None:
        valid &= model != model_nodata
    with xr.open_dataset(forcing_nc, decode_times=False) as source:
        temperature_reference = source.attrs.get('temperature_source')
        forcing_source = source.attrs.get('precipitation_source') or temperature_reference or ('local_netcdf' if precipitation else None)
    if forcing_source:
        active = np.isfinite(model)
        if model_nodata is not None:
            active &= model != model_nodata
        if valid_mask:
            with rasterio.open(valid_mask) as mask:
                if mask.shape != model.shape or mask.crs != crs or mask.transform != transform:
                    raise ValueError('Reference-elevation validation mask does not match the model grid')
                active = mask.read_masks(1) > 0
        missing = active & ~np.isfinite(product)
        if missing.any():
            row, col = np.argwhere(missing)[0]
            raise ValueError(f'{"Temperature" if temperature_reference else "Precipitation"}: {forcing_source}: reference DEM missing on model clone '
                             f'at row={row}, col={col}')
    diff = np.where(valid, model - product, nodata)
    with rasterio.open(out_tif, 'w', driver='GTiff', height=diff.shape[0], width=diff.shape[1], count=1,
                       dtype='float64', crs=crs, transform=transform, nodata=nodata) as dst:
        dst.write(diff, 1)
        dst.update_tags(product_dem_resampling=str(resampling_method))
    return out_tif


def reproject_temperature_nc(ncfile, modeldem, outpath, outname, source_srs='EPSG:4326', resampling_method='bilinear',
                             valid_mask=None):
    """Reproject temperature forcing to the model grid; the lapse-rate correction is applied by the model."""
    print(f"Processing temperature data ({resampling_method} resampling, no pre-applied lapse correction)...")
    return reproject_nc(ncfile, source_srs, modeldem, outpath, outname, resampling_method=resampling_method,
                        valid_mask=valid_mask)


def detect_dimensions(nc_file):
    """(latitude, longitude, time) dimension names of a NetCDF file."""
    if not os.path.exists(nc_file):
        raise FileNotFoundError(f"The file {nc_file} does not exist.")

    with nc.Dataset(nc_file, 'r') as ds:
        lat_patterns = ['lat', 'latitude', 'y']
        lon_patterns = ['lon', 'longitude', 'x']
        time_patterns = ['time', 't']

        dims = list(ds.dimensions.keys())

        def find_dim(patterns, taken=()):
            """First dimension, not already taken by another axis, whose name contains one of the patterns."""
            for pattern in patterns:
                matches = [d for d in dims if d not in taken and re.search(pattern, d, re.IGNORECASE)]
                if matches:
                    return matches[0]
            return None

        lat_dim = find_dim(lat_patterns)
        lon_dim = find_dim(lon_patterns, taken=(lat_dim,))
        # 't' would also match 'lat' when no dimension contains 'time'
        time_dim = find_dim(time_patterns, taken=(lat_dim, lon_dim))

        return lat_dim, lon_dim, time_dim

FORCING_CUT_PAD_DEGREES = 0.5  # cache windows snap outward to this grid so nearby basins/resolutions share a cut


def _padded_window(xmin, xmax, ymin, ymax, pad=FORCING_CUT_PAD_DEGREES):
    import math
    lo = lambda v: math.floor(float(v) / pad) * pad
    hi = lambda v: math.ceil(float(v) / pad) * pad
    return lo(xmin), hi(xmax), lo(ymin), hi(ymax)


def _cut_cache_path(cache_dir, raw_nc, ys, ye, window):
    import hashlib, json
    stat = os.stat(raw_nc)
    key = json.dumps({
        "source": os.path.abspath(raw_nc), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns,
        "years": [int(ys), int(ye)], "window": [round(v, 4) for v in window], "version": 1,
    }, sort_keys=True)
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
    stem = os.path.splitext(os.path.basename(raw_nc))[0]
    return os.path.join(cache_dir, f"{stem}_{ys}-{ye}_{digest}.nc")


def _cut_is_slow(raw_nc):
    """True when the file stores one chunk per time step over the whole domain (a cut takes ~10 s: cache it)."""
    try:
        import netCDF4
        with netCDF4.Dataset(raw_nc) as ds:
            for var in ds.variables.values():
                if var.ndim == 3:
                    chunks = var.chunking()
                    return chunks != "contiguous" and int(chunks[0]) <= 1
    except Exception:
        return True
    return False


def cut_nc_nco(ys, ye, xmin, xmax, ymin, ymax, raw_nc, user_choose_nc, cache_dir=None):
    """Cut years ys..ye and the lon/lat window of ``raw_nc`` with ncks.

    With ``cache_dir`` a slow-to-read file is cut on a 0.5 degree window and cached (key: file size,
    modification time, years, window), shared by nearby basins and resolutions.
    """
    if cache_dir and str(cache_dir).strip().lower() in ("off", "no", "0", "false"):
        cache_dir = None
    if cache_dir and not _cut_is_slow(raw_nc):
        print("Forcing file is chunked for fast window reads; the cut cache is not used.")
        cache_dir = None
    if cache_dir:
        window = _padded_window(xmin, xmax, ymin, ymax)
        os.makedirs(cache_dir, exist_ok=True)
        cached = _cut_cache_path(cache_dir, raw_nc, ys, ye, window)
        if os.path.isfile(cached) and os.path.getsize(cached) > 0:
            print(f"Using cached forcing cut: {cached}")
            shutil.copyfile(cached, user_choose_nc)
            return
        temp_cut = cached + f".{uuid.uuid4().hex}.tmp"
        xmin, xmax, ymin, ymax = window
        _cut_nc_nco_uncached(ys, ye, xmin, xmax, ymin, ymax, raw_nc, temp_cut)
        _safe_replace(temp_cut, cached)  # atomic: parallel builds never see a partial file
        print(f"Stored forcing cut in cache: {cached}")
        shutil.copyfile(cached, user_choose_nc)
        return
    _cut_nc_nco_uncached(ys, ye, xmin, xmax, ymin, ymax, raw_nc, user_choose_nc)


def _cut_nc_nco_uncached(ys, ye, xmin, xmax, ymin, ymax, raw_nc, user_choose_nc):
    try:
        lat_dim, lon_dim, time_dim = detect_dimensions(raw_nc)
    except Exception as e:
        print(f"Error in detecting dimensions: {str(e)}")
        raise

    if not all([lat_dim, lon_dim, time_dim]):
        raise ValueError(f"Could not detect all required dimensions. Found: lat={lat_dim}, lon={lon_dim}, time={time_dim}")

    nco_command = [
        "ncks", "-h",
        "-d", f"{time_dim},{ys}-01-01 00:00:00,{ye}-12-31 23:59:59",
        "-d", f"{lon_dim},{xmin},{xmax}",
        "-d", f"{lat_dim},{ymin},{ymax}",
        "-4", "-L", "1", str(raw_nc), str(user_choose_nc),
    ]

    print(f"Executing NCO command: {' '.join(nco_command)}")

    try:
        subprocess.run(nco_command, check=True)
        print(f"NCO processing completed. Output saved to {user_choose_nc}")
    except subprocess.CalledProcessError as e:
        print(f"Error occurred while executing NCO command: {e}")
        raise
    except Exception as e:
        print(f"An unexpected error occurred: {e}")
        raise

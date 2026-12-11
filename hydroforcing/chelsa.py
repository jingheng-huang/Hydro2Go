"""CHELSA v2.1 daily precipitation (Karger et al. 2021) cut from the local database file."""
from pathlib import Path
from datetime import date, timedelta
import os
import time
import numpy as np

from .local_database import KEY

BASE = 'https://os.unil.cloud.switch.ch/chelsa02/'
VERSION = 2
# Read the source in row strips of about 128 MiB (float32 days x rows x columns)
STRIP_BYTES = 128 * 1024**2


def database_dir():
    if os.environ.get('HYDRO2GO_CHELSA_DIR'):
        return Path(os.environ['HYDRO2GO_CHELSA_DIR']).expanduser().resolve()
    root = os.environ.get('HYDRO2GO_TP_DATABASE_DIR')
    return (Path(root) if root else Path(__file__).resolve().parents[1] / 'TP_database_hydro2go') / 'Forcing/CHELSA_prec'


def materialize(bounds, start_year, end_year, dem_file, folder=None):
    """Cut the basin window on the native grid and fill short gaps.

    Returns (NetCDF [mm/day], model DEM averaged on the CHELSA cells [m], provenance).
    """
    import netCDF4
    import rasterio
    from affine import Affine
    from rasterio.warp import reproject, Resampling
    from .gee import atomic_json, digest, lock, native_grid, coordinates, cache_root
    from .gaps import fill_daily, POLICY
    from .local_database import merged_record, MERGED_NAME
    if not folder:
        if os.environ.get('HYDRO2GO_CHELSA_DIR') or os.environ.get('HYDRO2GO_TP_DATABASE_DIR'):
            folder = database_dir()
        else:
            # Default database layout: <root>/Dem/<dem> and <root>/Forcing/CHELSA_prec
            folder = Path(dem_file).resolve().parents[1] / 'Forcing/CHELSA_prec'
    folder = Path(folder)
    if start_year < 1941 or end_year > 2024 or start_year > end_year:
        raise ValueError('CHELSA prec complete source years: 1941–2024')
    years = list(range(start_year, end_year + 1))
    merged = merged_record(folder)
    if not merged:
        raise ValueError(f'CHELSA prec local database file {Path(folder)/MERGED_NAME} is missing.')
    path, record = merged
    # (file, record, index of 1 January of the year in the file) of every year
    sources = []
    missing = []
    for year in years:
        if year not in record['years']:
            missing.append(year)
            continue
        sources.append((path, record, (date(year, 1, 1) - date(min(record['years']), 1, 1)).days))
    if missing:
        raise ValueError(f'CHELSA prec local database has no years {missing}. No years were skipped.')

    #-Window of the basin on the source grid
    source_grid = sources[0][1]['grid']
    source_transform = source_grid['affineTransform']
    source_affine = Affine(source_transform['scaleX'], 0, source_transform['translateX'],
                           0, source_transform['scaleY'], source_transform['translateY'])
    grid = native_grid({'crs': 'EPSG:4326', 'transform': list(source_affine)[:6]}, bounds)
    window_transform = grid['affineTransform']
    window_size = grid['dimensions']
    width, height = window_size['width'], window_size['height']
    col, row = (int(round(n)) for n in
                (~source_affine) * (window_transform['translateX'], window_transform['translateY']))
    if (col < 0 or row < 0 or col + width > source_grid['dimensions']['width']
            or row + height > source_grid['dimensions']['height']):
        raise ValueError('CHELSA requested area extends outside local database')

    #-Cache folder of this window, period, source and DEM
    dem_stat = Path(dem_file).stat()
    identity = dict(version=VERSION, product=KEY, grid=grid, years=years,
                    source_hashes=[m['identity_hash'] for _, m, _ in sources],
                    source_files=sorted({str(p.resolve()) for p, _, _ in sources}),
                    srtm=dict(path=str(Path(dem_file).resolve()), size=dem_stat.st_size,
                              mtime_ns=dem_stat.st_mtime_ns),
                    gap_policy=POLICY)
    outdir = cache_root() / KEY / digest(identity)[:24]
    outdir.mkdir(parents=True, exist_ok=True)
    out = outdir / 'precipitation.nc'
    manifest = outdir / 'precipitation.json'
    dem = outdir / 'srtm_reference.tif'
    tmp = out.with_suffix('.partial.nc')
    started = time.perf_counter()
    with lock(outdir / 'materialize.lock'):
        if out.exists() and manifest.exists() and dem.exists():
            return str(out), str(dem), str(manifest)
        ntime = (date(end_year + 1, 1, 1) - date(start_year, 1, 1)).days
        lon, lat = coordinates(grid)
        records = {}
        with netCDF4.Dataset(tmp, 'w') as ds:
            for name, size in [('time', ntime), ('lat', height), ('lon', width)]:
                ds.createDimension(name, size)
            for name, values, units in [('lat', lat, 'degrees_north'), ('lon', lon, 'degrees_east')]:
                var = ds.createVariable(name, 'f8', (name,))
                var[:] = values
                var.units = units
            var = ds.createVariable('time', 'i4', ('time',))
            var[:] = np.arange(ntime)
            var.units = f'days since {start_year}-01-01'
            var.calendar = 'standard'
            precip = ds.createVariable('precipitation', 'f4', ('time', 'lat', 'lon'), fill_value=-9999., zlib=True,
                                       complevel=1, chunksizes=(min(32, ntime), min(64, height), min(64, width)))
            precip.units = 'mm/day'
            precip.cell_methods = 'time: sum'
            ds.precipitation_source = KEY
            ds.source_band = 'prec'
            ds.source = BASE
            ds.bias_correction = 'not GPCC corrected'
            ds.provenance_file = manifest.name
            for year, (path, source_record, first) in zip(years, sources):
                if source_record['grid'] != source_grid:
                    raise ValueError('CHELSA annual grids differ')
                with netCDF4.Dataset(path) as src:
                    days_in_year = (date(year + 1, 1, 1) - date(year, 1, 1)).days
                    dates = netCDF4.num2date(src['time'][first:first + days_in_year], src['time'].units,
                                             calendar=src['time'].calendar)
                    if len(dates) != days_in_year or any(
                            x.strftime('%Y-%m-%d') != str(date(year, 1, 1) + timedelta(days=i))
                            for i, x in enumerate(dates)):
                        raise ValueError(f'CHELSA {year}: invalid calendar')
                    if not np.all(src['day_complete'][first:first + days_in_year] == 1):
                        raise ValueError(f'CHELSA {year}: incomplete days')
                    offset = (date(year, 1, 1) - date(start_year, 1, 1)).days
                    records[str(year)] = []
                    rows_per_strip = max(1, STRIP_BYTES // (days_in_year * width * 4))
                    for strip_start in range(0, height, rows_per_strip):
                        strip_rows = min(height - strip_start, rows_per_strip)
                        strip = np.ma.filled(
                            src['precipitation'][first:first + days_in_year,
                                                 row + strip_start:row + strip_start + strip_rows, col:col + width],
                            -9999.).astype('float32')
                        if np.any((strip < 0) & (strip != -9999.)):
                            raise ValueError('Negative CHELSA precipitation')
                        strip, filled = fill_daily(strip)
                        precip[offset:offset + days_in_year, strip_start:strip_start + strip_rows, :] = strip
                        records[str(year)].extend([[r + strip_start, c, i, n] for r, c, i, n in filled])
        #-Model DEM averaged on the window cells (reference elevation of the forcing)
        transform = Affine(window_transform['scaleX'], 0, window_transform['translateX'],
                           0, window_transform['scaleY'], window_transform['translateY'])
        demtmp = dem.with_suffix('.partial.tif')
        with rasterio.open(dem_file) as src, rasterio.open(
                demtmp, 'w', driver='GTiff', width=width, height=height, count=1, dtype='float32', crs='EPSG:4326',
                transform=transform, nodata=-9999., compress='deflate') as dst:
            reproject(rasterio.band(src, 1), rasterio.band(dst, 1), resampling=Resampling.average)
        os.replace(demtmp, dem)
        os.replace(tmp, out)
        # source_scale_factor: applied when the merged database was written (it holds mm/day)
        atomic_json(manifest, dict(identity, source=BASE + 'chelsa/global/daily/prec/', product_label='CHELSA v2.1 prec',
                                   output_units='mm/day', source_scale_factor=.1, bias_correction='not GPCC corrected',
                                   daily_interpolation_runs=records, seconds=time.perf_counter() - started,
                                   bytes=out.stat().st_size))
    return str(out), str(dem), str(manifest)

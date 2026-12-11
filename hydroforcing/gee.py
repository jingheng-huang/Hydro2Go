"""Daily precipitation from Earth Engine on the native grid of the product, with a disk cache.

Short gaps are interpolated within gaps.POLICY; subdaily rates are summed over complete UTC days.
Cache files are keyed by the source inventory and shared by model resolutions; recent or
provisional years expire daily.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import hashlib
import io
import json
import math
import os
import shutil
import time
import uuid
import numpy as np
from .catalog import resolve
from .gaps import POLICY, missing_intervals, fill_daily

VERSION = 2
NODATA = -9999.
RAW_MAX_BANDS = 512  # bands of one raw-interval request
PIXELS_REQUEST_MAX_BYTES = 28 * 1024 * 1024  # one computePixels answer
GAP_STRIP_BYTES = 16 * 1024 * 1024  # row strips of the gap filling (366 days, float32)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


@contextmanager
def lock(path):
    """Exclusive file lock across processes."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'a+b') as f:
        if os.name == 'nt':
            import msvcrt
            f.seek(0)
            f.write(b'0')
            f.flush()
            f.seek(0)
            while True:
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(.2)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == 'nt':
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f, fcntl.LOCK_UN)


def atomic_json(path, value):
    tmp = Path(str(path) + '.' + uuid.uuid4().hex + '.tmp')
    tmp.write_text(json.dumps(value, indent=2), encoding='utf-8')
    os.replace(tmp, path)


def cache_root():
    return Path(os.environ.get('HYDRO2GO_PRECIP_CACHE') or
                Path(os.environ.get('HYDRO2GO_DATA_DIR') or Path(__file__).resolve().parents[1] / 'cachefolder') / 'gee_precipitation')


def cached_metadata(root, product, key, fetch, refresh=False):
    """Metadata cached for one hour (checksummed); HYDRO2GO_PRECIP_REFRESH forces a new request."""
    path = Path(root) / '_metadata' / product.key / (key + '.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    with lock(path.with_suffix('.lock')):
        if not refresh and not os.environ.get('HYDRO2GO_PRECIP_REFRESH'):
            try:
                record = json.loads(path.read_text())
                if 0 <= time.time() - record['fetched_at'] < 3600 and digest(record['data']) == record['sha256']:
                    return record['data']
            except (OSError, ValueError, KeyError, TypeError):
                pass
        value = fetch()
        atomic_json(path, {'fetched_at': time.time(), 'sha256': digest(value), 'data': value})
        return value


def initialize(project='', service_account='', key_file=''):
    """Initialize Earth Engine with a service account or stored credentials; never opens a login page."""
    import ee
    if ee.data.is_initialized():
        return
    project = project or os.environ.get('HYDRO2GO_GEE_PROJECT', '')
    service_account = service_account or os.environ.get('HYDRO2GO_GEE_SERVICE_ACCOUNT', '')
    key_file = key_file or os.environ.get('HYDRO2GO_GEE_PRIVATE_KEY_FILE', '')
    if not project:
        raise ValueError('Earth Engine requires gee_project or HYDRO2GO_GEE_PROJECT.')
    if service_account and key_file:
        from Basin_delineator.delineator.gee_stats import init_gee
        init_gee(project=project, service_account=service_account, key_file=key_file)
    else:
        ee.Initialize(project=project)


def retry(call, retry_timeouts=True):
    for attempt in range(4):
        try:
            return call()
        except Exception as exc:
            if not retry_timeouts and any(t in str(exc).lower() for t in ('timeout', 'timed out', 'deadline')):
                raise
            if attempt == 3 or not any(t in str(exc).lower() for t in
                    ('429', '503', '502', 'quota', 'rate limit', 'timeout', 'timed out', 'internal error', 'connection')):
                raise
            time.sleep(2 ** attempt)


def native_grid(projection, bounds):
    """Grid of asset pixels enclosing ``bounds`` (west, south, east, north)."""
    from affine import Affine
    if projection['crs'] not in ('EPSG:4326', 'CRS:84'):
        raise ValueError(f"Unsupported source CRS {projection['crs']}; explicit grid adapter required")
    t = Affine(*projection['transform'])
    if t.b or t.d or t.a <= 0 or t.e >= 0:
        raise ValueError(f'Unexpected native grid {t}')
    west, south, east, north = bounds
    if not np.isfinite([west,south,east,north]).all() or west >= east or south >= north:
        raise ValueError('Precipitation bounds must be finite and ordered west < east, south < north; crossing the antimeridian requires an explicit split')
    c0, r0 = (~t) * (west, north)
    c1, r1 = (~t) * (east, south)
    c0, r0, c1, r1 = math.floor(c0), math.floor(r0), math.ceil(c1), math.ceil(r1)
    # At least two source cells for the reprojection.
    c1, r1 = max(c1, c0 + 2), max(r1, r0 + 2)
    t = t * Affine.translation(c0, r0)
    return {'crsCode': projection['crs'], 'dimensions': {'width': c1-c0, 'height': r1-r0},
            'affineTransform': dict(scaleX=t.a, shearX=t.b, translateX=t.c,
                                    shearY=t.d, scaleY=t.e, translateY=t.f)}


def acquisition_projection(product, source_projection):
    # The harmonized CFS collection mixes CFSR (~0.31°) and CFSv2 (~0.20°) grids: sample all of them
    # (nearest) on the fixed CFSR lattice, independent of the start year.
    if product.key == 'cfsv2':
        return {'crs': 'EPSG:4326', 'transform':
                [0.3124995757764987, 0, -180, 0, -0.31221217943274454, 90]}
    return source_projection


def _source_projection(collection, product, root, start_year):
    return cached_metadata(root, product, f'{start_year}-projection', lambda: retry(
        lambda: collection.filterDate(f'{start_year}-01-01', f'{start_year+1}-01-01').first().select(product.band).projection().getInfo()))


def native_step(source, start_year, root=None):
    """Coarsest lon/lat step [degrees] of the grid materialize() downloads (Earth Engine initialized, except CFSv2)."""
    product = resolve(source)
    if product is None or product.backend != 'gee':
        raise ValueError(f'Not a GEE precipitation source: {source}')
    if product.key == 'cfsv2':
        projection = acquisition_projection(product, None)
    else:
        import ee
        projection = acquisition_projection(product, _source_projection(
            ee.ImageCollection(product.collection), product, Path(root or cache_root()), int(start_year)))
    t = projection['transform']
    return max(abs(float(t[0])), abs(float(t[4])))


def coordinates(grid):
    t, d = grid['affineTransform'], grid['dimensions']
    return (t['translateX'] + (np.arange(d['width']) + .5)*t['scaleX'],
            t['translateY'] + (np.arange(d['height']) + .5)*t['scaleY'])


def validate_timestamps(times, start, end, product):
    """Every subdaily time step must occur exactly once."""
    offset = product.interval_hours if product.end_stamped else 0
    first = datetime.combine(start, datetime.min.time(), timezone.utc).timestamp()*1000 + offset*3600000
    count = (end-start).days * product.samples_per_day
    expected = first + np.arange(count, dtype='int64') * round(product.interval_hours*3600000)
    actual = np.asarray(sorted(times), dtype='int64')
    if not np.array_equal(actual, expected.astype('int64')):
        missing = np.setdiff1d(expected, actual)
        example = datetime.fromtimestamp(float(missing[0])/1000, timezone.utc).isoformat() if len(missing) else 'duplicate/unexpected timestamp'
        raise ValueError(f'Earth Engine: {product.label}: incomplete source intervals {start}..{end}: expected {count}, '
                         f'found {len(actual)}; first problem {example}')


def validate_values(values, label, allow_nodata=False):
    bad = ~np.isfinite(values) | ((values < 0) & ((values != NODATA) if allow_nodata else True))
    if np.any(bad):
        idx = tuple(int(v) for v in np.argwhere(bad)[0])
        raise ValueError(f'{label}: missing/negative precipitation at day,row,col={idx}: {values[idx]}')


def daily_image(collection, product, day):
    import ee
    begin = ee.Date(day.isoformat()).advance(product.interval_hours if product.end_stamped else 0, 'hour')
    c = collection.filterDate(begin, begin.advance(1, 'day')).select(product.band)
    # count() also checks the masks: sum() alone would accept missing hours.
    valid = c.count().eq(product.samples_per_day).And(c.min().gte(0))
    return c.sum().multiply(product.multiplier).updateMask(valid).rename('d'+day.strftime('%Y%m%d')).toFloat()


def use_raw_intervals(product, grid):
    # Small windows download the original intervals; large windows are summed to days on the server.
    d = grid['dimensions']
    return d['width']*d['height']*product.samples_per_day <= 100000


def fetch_raw_intervals(collection, product, days, grid):
    """Original intervals summed to days in float64; a day with any missing interval is NODATA."""
    import ee
    offset = timedelta(hours=product.interval_hours if product.end_stamped else 0)
    begin = datetime.combine(days[0],datetime.min.time())+offset
    end = datetime.combine(days[-1]+timedelta(days=1),datetime.min.time())+offset
    names = ['b'+str(i) for i in range(len(days)*product.samples_per_day)]
    c = collection.filterDate(begin.isoformat(),end.isoformat()).select(product.band).sort('system:time_start')
    stack = c.toBands().rename(names).unmask(NODATA,False)
    payload = retry(lambda: ee.data.computePixels({'expression':stack,'fileFormat':'NPY','grid':grid}),retry_timeouts=False)
    raw = np.load(io.BytesIO(payload),allow_pickle=False,max_header_size=64*1024)
    data = np.stack([raw[name] for name in names]).reshape(len(days),product.samples_per_day,
                        grid['dimensions']['height'],grid['dimensions']['width'])
    valid = (np.isfinite(data)&(data>=0)).all(axis=1)
    values = (data.sum(axis=1,dtype='float64')*product.multiplier).astype('float32')
    values[~valid] = NODATA
    validate_values(values,f'{product.label} {days[0]}..{days[-1]}',allow_nodata=True)
    return values,1


def fetch_block(collection, product, days, grid):
    import ee
    try:
        fields = len(days)*product.samples_per_day
        if use_raw_intervals(product,grid) and fields <= RAW_MAX_BANDS and fields*grid['dimensions']['width']*grid['dimensions']['height']*8 <= PIXELS_REQUEST_MAX_BYTES:
            return fetch_raw_intervals(collection,product,days,grid)
        images = [daily_image(collection, product, day) for day in days]
        stack = ee.Image.cat(images).unmask(NODATA, False)
        raw = retry(lambda: ee.data.computePixels({'expression': stack, 'fileFormat': 'NUMPY_NDARRAY', 'grid': grid}), retry_timeouts=False)
        values = np.stack([raw['d'+d.strftime('%Y%m%d')] for d in days]).astype('float32')
        validate_values(values, f'{product.label} {days[0]}..{days[-1]}', allow_nodata=True)
        return values, 1
    except Exception as exc:
        capacity = any(t in str(exc).lower() for t in ('memory', 'too large', 'timeout', 'timed out', 'deadline', 'capacity'))
        if not capacity or len(days) == 1:
            raise
        split = len(days)//2
        a, na = fetch_block(collection, product, days[:split], grid)
        b, nb = fetch_block(collection, product, days[split:], grid)
        return np.concatenate((a,b)), na+nb+1


def inventory(collection, product, start, end):
    import ee
    offset = timedelta(hours=product.interval_hours if product.end_stamped else 0)
    begin = datetime.combine(start, datetime.min.time())+offset
    finish = datetime.combine(end, datetime.min.time())+offset
    c = collection.filterDate(begin.isoformat(), finish.isoformat()).sort('system:time_start')
    fields = {'times': c.aggregate_array('system:time_start'),
              'ids': c.aggregate_array('system:index'), 'statuses': c.aggregate_histogram('status'),
              'versions': c.aggregate_array('system:version')}
    info = retry(lambda: ee.Dictionary(fields).getInfo())
    try:
        validate_timestamps(info['times'], start, end, product)
    except ValueError as exc:
        first = datetime.combine(start, datetime.min.time(), timezone.utc).timestamp()*1000 + offset.total_seconds()*1000
        expected = first + np.arange((end-start).days*product.samples_per_day)*round(product.interval_hours*3600000)
        try:
            missing = missing_intervals(info['times'], expected, product.interval_hours)
        except ValueError as detail:
            raise ValueError(f'{exc}; interpolation refused: {detail}') from detail
        info['interpolated_intervals'] = missing
    return info


def repair_intervals(collection, product, inventories):
    """Collection with the missing intervals interpolated linearly between their neighbours."""
    import ee
    additions = []
    for info in inventories.values():
        times = np.asarray(info['times'], dtype='int64')
        for stamp in info.get('interpolated_intervals', []):
            before, after = int(times[times < stamp].max()), int(times[times > stamp].min())
            left = collection.filter(ee.Filter.eq('system:time_start', before)).first().select(product.band)
            right = collection.filter(ee.Filter.eq('system:time_start', after)).first().select(product.band)
            weight = (stamp-before)/(after-before)
            valid = left.gte(0).And(right.gte(0))
            image = left.multiply(1-weight).add(right.multiply(weight)).updateMask(valid)
            additions.append(image.set('system:time_start', stamp))
    return collection.merge(ee.ImageCollection.fromImages(additions)) if additions else collection


def srtm_dem(grid, path):
    """SRTM mean elevation of each source cell [m]."""
    import ee
    import rasterio
    from affine import Affine
    t = grid['affineTransform']
    transform = [t[k] for k in ('scaleX','shearX','translateX','shearY','scaleY','translateY')]
    dem = ee.Image('CGIAR/SRTM90_V4').select('elevation')
    # Two mean reductions (via 1/16 source cells): one step exceeds maxPixels.
    middle = [v/16 if i in (0,1,3,4) else v for i,v in enumerate(transform)]
    dem = dem.reduceResolution(ee.Reducer.mean(), maxPixels=65536).reproject(crs=grid['crsCode'], crsTransform=middle)
    dem = dem.reduceResolution(ee.Reducer.mean(), maxPixels=1024).rename('elevation')
    raw = retry(lambda: ee.data.computePixels({'expression':dem.unmask(NODATA,False), 'fileFormat':'NUMPY_NDARRAY','grid':grid}))
    values = raw['elevation'].astype('float32')
    # Ocean cells stay NODATA; coverage of the model clone is checked later.
    values[~np.isfinite(values)] = NODATA
    if np.all(values == NODATA):
        raise ValueError('Earth Engine: SRTM has no coverage in the requested region')
    tmp = str(path)+'.'+uuid.uuid4().hex+'.tif'
    with rasterio.open(tmp,'w',driver='GTiff',width=values.shape[1],height=values.shape[0],count=1,
                       dtype='float32',crs=grid['crsCode'],transform=Affine(*transform),nodata=NODATA) as ds:
        ds.write(values,1)
        ds.update_tags(source='CGIAR/SRTM90_V4',method='mean on native precipitation cells')
    os.replace(tmp,path)


def cached_srtm_dem(root, grid, path):
    """SRTM of ``grid``, cached and shared by the products on the same grid."""
    started = time.perf_counter()
    if path.exists():
        return {'seconds':time.perf_counter()-started,'requests':0,'cache_hit':True}
    shared = Path(root)/'_srtm'/(digest({'grid':grid,'asset':'CGIAR/SRTM90_V4','mean_version':1})[:24]+'.tif')
    with lock(shared.with_suffix('.lock')):
        hit = shared.exists()
        if not hit:
            srtm_dem(grid,shared)
        temporary = path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
        try:
            shutil.copyfile(shared,temporary)
            os.replace(temporary,path)
        finally:
            temporary.unlink(missing_ok=True)
    return {'seconds':time.perf_counter()-started,'requests':0 if hit else 1,'cache_hit':hit}


def covering_cache(root, product, identity, inventories, epochs, start_year, end_year):
    """Cached larger window (at most 4x the area) on the same lattice and inventory, or None."""
    wanted = identity['grid']
    t = wanted['affineTransform']
    d = wanted['dimensions']
    candidates = []
    for path in (Path(root)/product.key).glob(f'*/{start_year}-{end_year}-*.json'):
        try:
            record = json.loads(path.read_text())
            grid = record['grid']
            a = grid['affineTransform']
            size = grid['dimensions']
            if grid['crsCode'] != wanted['crsCode'] or any(abs(a[k]-t[k])>1e-10 for k in ('scaleX','scaleY','shearX','shearY')):
                continue
            col = (t['translateX']-a['translateX'])/a['scaleX']
            row = (t['translateY']-a['translateY'])/a['scaleY']
            if abs(col-round(col))>1e-7 or abs(row-round(row))>1e-7:
                continue
            col,row = round(col),round(row)
            area = size['width']*size['height']
            if col<0 or row<0 or col+d['width']>size['width'] or row+d['height']>size['height'] or area>4*d['width']*d['height']:
                continue
            candidate_identity = dict(identity,grid=grid)
            if any(record.get(k)!=v for k,v in candidate_identity.items()):
                continue
            stamp = digest({'identity':candidate_identity,'inventory':inventories,'epochs':epochs,'gap_policy':POLICY})[:24]
            if path.stem != f'{start_year}-{end_year}-{stamp}':
                continue
            nc,dem = path.with_suffix('.nc'),path.parent/'srtm_reference.tif'
            if nc.exists() and nc.stat().st_size==record['bytes'] and dem.exists():
                candidates.append((area,str(nc),str(dem),str(path)))
        except (OSError,ValueError,KeyError,TypeError,ZeroDivisionError):
            continue
    return min(candidates)[1:] if candidates else None


def requested_inventories(product, years, loader, workers=4, label='GEE precipitation'):
    """{year: inventory}; raises with every year that cannot be used (label starts the message)."""
    def inspect(year):
        try:
            return year, loader(year), None
        except ValueError as exc:
            return year, None, str(exc)
    with ThreadPoolExecutor(max_workers=max(1, min(int(workers), 8))) as pool:
        records = list(pool.map(inspect, years))
    failures = [(year, error) for year, _, error in records if error]
    if failures:
        details = '; '.join(f'{year}: {error}' for year, error in failures)
        raise ValueError(f'{label}: {product.label}: unavailable requested years '
                         f'{", ".join(str(y) for y, _ in failures)} (including spin-up). '
                         'Continuous simulations cannot skip years; select a complete continuous period. ' + details)
    return {year: data for year, data, _ in records}


def materialize(source, bounds, start_year, end_year, root=None, workers=8):
    """(daily NetCDF [mm/day], SRTM of the grid, provenance JSON) of ``source``; Earth Engine initialized."""
    import ee
    import netCDF4
    product = resolve(source)
    if product is None:
        raise ValueError(f'Not a GEE precipitation source: {source}')
    if start_year > end_year or start_year < product.first_year:
        raise ValueError(f'{product.label}: invalid years {start_year}..{end_year}')
    started = time.perf_counter()
    c = ee.ImageCollection(product.collection)
    root = Path(root or cache_root())
    workers = max(1,min(int(workers),8))
    years = list(range(start_year,end_year+1))
    def year_info(y):
        return cached_metadata(root, product, f'{y}-inventory-v{VERSION}-gap1',
                               lambda: inventory(c,product,date(y,1,1),date(y+1,1,1)))
    # Check every year before reading the projection or any pixel.
    inventories = requested_inventories(product, years, year_info, workers)
    projection = _source_projection(c, product, root, start_year)
    grid = native_grid(acquisition_projection(product, projection),bounds)
    width,height = grid['dimensions']['width'],grid['dimensions']['height']
    if max(width,height)>32000 or width*height*4 > PIXELS_REQUEST_MAX_BYTES:
        raise ValueError('Precipitation region too large for one daily computePixels grid; use a smaller region')
    identity = {'version':VERSION,'product':product.key,'collection':product.collection,'band':product.band,
                'grid':grid,'multiplier':product.multiplier,'end_stamped':product.end_stamped}
    if product.key == 'cfsv2':
        identity['grid_policy'] = 'nearest sampling of mixed CFS grids onto fixed pre-2011 lattice'
    folder = Path(root or cache_root()) / product.key / digest(identity)[:24]
    folder.mkdir(parents=True,exist_ok=True)
    c = repair_intervals(c, product, inventories)
    # Recent or provisional years are refreshed daily.
    today = date.today()
    epochs = {y: (today.isoformat() if y>=today.year-1 or
                inventories[y]['statuses'].get('provisional',0) else '') for y in years}
    run_id = digest({'identity':identity,'inventory':inventories,'epochs':epochs,'gap_policy':POLICY})[:24]
    outfile = folder / f'{start_year}-{end_year}-{run_id}.nc'
    manifest = outfile.with_suffix('.json')
    dem = folder / 'srtm_reference.tif'
    with lock(folder/'materialize.lock'):
        if outfile.exists() and manifest.exists() and dem.exists() and not os.environ.get('HYDRO2GO_PRECIP_REFRESH'):
            print(f'{product.label}: cached {start_year}-{end_year} ({time.perf_counter()-started:.2f}s)',flush=True)
            return str(outfile),str(dem),str(manifest)
        if not os.environ.get('HYDRO2GO_PRECIP_REFRESH'):
            covered = covering_cache(root,product,identity,inventories,epochs,start_year,end_year)
            if covered:
                print(f'{product.label}: reused covering native-grid cache ({time.perf_counter()-started:.2f}s)',flush=True)
                return covered
        preferred_days = 128 if product.samples_per_day == 1 else {'gsmap_v8':64, 'cfsv2':64}.get(product.key,32)
        raw_intervals = use_raw_intervals(product,grid)
        if raw_intervals:
            block_days = min(RAW_MAX_BANDS//product.samples_per_day, max(1,PIXELS_REQUEST_MAX_BYTES//(width*height*8*product.samples_per_day)))
        else:
            block_days = min(preferred_days,max(1,PIXELS_REQUEST_MAX_BYTES//(width*height*4)))
        tasks = []
        for y in years:
            begin,end = date(y,1,1),date(y+1,1,1)
            while begin<end:
                stop=min(end,begin+timedelta(days=block_days))
                days=[begin+timedelta(days=i) for i in range((stop-begin).days)]
                stamp=digest({'inventory':inventories[y],'epoch':epochs[y]})[:16]
                tasks.append((days,folder/f'{begin}-{stop}-{stamp}.npz'))
                begin=stop
        def block(task):
            days,path=task
            if path.exists() and not os.environ.get('HYDRO2GO_PRECIP_REFRESH'):
                try:
                    with np.load(path,allow_pickle=False) as data:
                        v=data['precipitation']
                        if v.shape!=(len(days),height,width) or str(data['sha256'])!=hashlib.sha256(v.tobytes()).hexdigest():
                            raise ValueError('corrupt cache')
                        validate_values(v,str(path), allow_nodata=True)
                    return path,0,True
                except (ValueError,OSError,EOFError,KeyError):
                    path.unlink(missing_ok=True)
            v,n=fetch_block(c,product,days,grid)
            tmp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
            with tmp.open('wb') as f:
                np.savez_compressed(f,precipitation=v,sha256=hashlib.sha256(v.tobytes()).hexdigest())
            os.replace(tmp,path)
            print(f'{product.label}: {days[0]}..{days[-1]} ({n} request)',flush=True)
            return path,n,False
        metadata_seconds = time.perf_counter()-started
        ntime=(date(end_year+1,1,1)-date(start_year,1,1)).days
        tmp=outfile.with_name(outfile.name+'.'+uuid.uuid4().hex+'.tmp')
        requests,hits=0,0
        gap_records = {}
        try:
            with netCDF4.Dataset(tmp,'w',format='NETCDF4') as ds:
                ds.createDimension('time',None)
                ds.createDimension('lat',height)
                ds.createDimension('lon',width)
                lon,lat=coordinates(grid)
                for name,values,units in [('lon',lon,'degrees_east'),('lat',lat,'degrees_north')]:
                    var=ds.createVariable(name,'f8',(name,))
                    var[:]=values
                    var.units=units
                tv=ds.createVariable('time','i4',('time',))
                tv.units=f'days since {start_year}-01-01 00:00:00'
                tv.calendar='standard'
                tv[:]=np.arange(ntime)
                p=ds.createVariable('precipitation','f4',('time','lat','lon'),fill_value=NODATA,
                                    zlib=True,complevel=1,chunksizes=(min(32,ntime),min(128,height),min(128,width)))
                p.units='mm/day'
                p.long_name='Total daily precipitation (water equivalent)'
                p.cell_methods='time: sum'
                ds.source=product.collection
                ds.source_band=product.band
                ds.precipitation_source=product.key
                ds.day_definition=product.day_definition
                ds.provenance_file=manifest.name
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    dem_future = ex.submit(cached_srtm_dem,root,grid,dem)
                    # Blocks come back as file paths, so memory does not grow with the queue.
                    for (days,_),(path,n,hit) in zip(tasks,ex.map(block,tasks)):
                        offset=(days[0]-date(start_year,1,1)).days
                        with np.load(path,allow_pickle=False) as data:
                            p[offset:offset+len(days)]=data['precipitation']
                        requests+=n
                        hits+=int(hit)
                    dem_timing = dem_future.result()
                # Fill short gaps year by year, in row strips.
                rows_per_strip = max(1, GAP_STRIP_BYTES//(366*width*4))
                for year in years:
                    first = (date(year,1,1)-date(start_year,1,1)).days
                    stop = (date(year+1,1,1)-date(start_year,1,1)).days
                    records = []
                    for row in range(0,height,rows_per_strip):
                        raw = np.ma.filled(p[first:stop,row:row+rows_per_strip,:], NODATA)
                        repaired, found = fill_daily(raw)
                        if found:
                            p[first:stop,row:row+rows_per_strip,:] = repaired
                            records.extend([[r+row,col,day,n] for r,col,day,n in found])
                    if records:
                        gap_records[str(year)] = records
                ds.gap_policy = json.dumps(POLICY,sort_keys=True)
            os.replace(tmp,outfile)
        finally:
            tmp.unlink(missing_ok=True)
        atomic_json(manifest,dict(identity,years=[start_year,end_year],inventories=inventories,
                  acquired_utc=datetime.now(timezone.utc).isoformat(),srtm='CGIAR/SRTM90_V4',
                  first_requested_asset_projection=projection,
                  precipitation_history_years=[start_year,end_year],
                  missing_policy='bounded temporal interpolation; remaining gaps on model clone fail reprojection',
                  gap_policy=POLICY, daily_interpolation_runs=gap_records,
                  daily_interpolation_fields=["native_row","native_col","zero_based_day_of_year","gap_days"],
                  product_label=product.label,output_units='mm/day',interval_hours=product.interval_hours,
                  day_definition=product.day_definition,
                  source_sampling='nearest; original asset georeferencing interpreted by Earth Engine',
                  aggregation_method='original intervals, float64 client sum' if raw_intervals else 'server daily sum',
                  requests=requests,cache_hits=hits,metadata_seconds=metadata_seconds,srtm_timing=dem_timing,
                  seconds=time.perf_counter()-started,bytes=outfile.stat().st_size))
    print(f'{product.label}: {ntime} days, {requests} pixel requests, {hits} cached blocks, {time.perf_counter()-started:.1f}s',flush=True)
    return str(outfile),str(dem),str(manifest)

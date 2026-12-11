"""Daily Tmean, Tmin and Tmax [degC] from Earth Engine on the native grid of the product, with a disk cache."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import hashlib
import io
import json
import os
import time
import uuid
import numpy as np
from .temperature_catalog import resolve
from . import gee
from .gaps import POLICY, fill_daily

VERSION = 4
NODATA = gee.NODATA
FIELDS = ('tmean', 'tmin', 'tmax')
PIXELS_REQUEST_MAX_BYTES = 24 * 1024 * 1024  # one computePixels answer of all fields of the block days
# Surface temperature: a model cell may miss at most this many days of the first month
MAX_MISSING_DAYS = POLICY['max_missing_daily_days_per_year']
METHODS = {
    'sampled_kelvin': 'mean/min/max of eight UTC instantaneous 3-hour samples; K - 273.15',
    'interval_kelvin': 'mean of four forecast-end instantaneous temperatures; min/max of four UTC 6-hour interval extrema; K - 273.15',
    'daily_extrema': 'supplied daily Tmin/Tmax; Tmean = (Tmin + Tmax) / 2',
    'surface_pair': 'QC-screened day/night surface pair; Tmean = midpoint; Tmin/Tmax = ordered pair; raw * 0.02 - 273.15',
}

def validate_trio(values, label):
    """Plausibility of the trio [degC]; returns the cells where all three fields are valid."""
    valid = np.isfinite(values) & (values != NODATA)
    if np.any(valid & ((values < -120) | (values > 90))):
        raise ValueError(f'{label}: temperature outside -120..90 degrees Celsius')
    all_valid = valid.all(axis=1)
    mean, low, high = values[:,0], values[:,1], values[:,2]
    if np.any(all_valid & (low > high + .001)):
        raise ValueError(f'{label}: Tmin exceeds Tmax')
    if np.any(all_valid & ((low > mean + .001) | (mean > high + .001))):
        where = np.argwhere(all_valid & ((low > mean + .001) | (mean > high + .001)))[0]
        raise ValueError(f'{label}: inconsistent Tmin <= Tmean <= Tmax at day,row,col={where.tolist()}')
    return all_valid


def decode(raw, product):
    """Daily trio [degC] from raw[day, sample, source_band, row, col]."""
    valid = np.isfinite(raw) & (raw != NODATA)
    mode = product.mode
    if mode == 'sampled_kelvin':
        x = raw[:,:,0].astype('float64') - 273.15
        values = np.stack((x.mean(axis=1), x.min(axis=1), x.max(axis=1)), axis=1)
        good = valid[:,:,0].all(axis=1)
    elif mode == 'interval_kelvin':
        x = raw.astype('float64') - 273.15
        values = np.stack((x[:,:,0].mean(axis=1), x[:,:,1].min(axis=1), x[:,:,2].max(axis=1)), axis=1)
        good = valid.all(axis=(1,2))
    elif mode == 'daily_extrema':
        low, high = raw[:,0,0], raw[:,0,1]
        values = np.stack(((low.astype('float64')+high)/2, low, high), axis=1)
        good = valid[:,0,:2].all(axis=1)
    else:
        day, night = raw[:,0,0], raw[:,0,1]
        qday, qnight = raw[:,0,2].astype('int32'), raw[:,0,3].astype('int32')
        # MOD11A1 QC: LST produced, good data quality, LST error <= 2 K.
        good = valid[:,0].all(axis=1) & (day > 0) & (night > 0)
        for qa in (qday,qnight):
            good &= ((qa & 3) <= 1) & (((qa >> 2) & 3) == 0) & (((qa >> 6) & 3) <= 1)
        a,b = day.astype('float64')*.02-273.15, night.astype('float64')*.02-273.15
        values = np.stack(((a+b)/2, np.minimum(a,b), np.maximum(a,b)),axis=1)
    values = values.astype('float32')
    values[~np.broadcast_to(good[:,None],values.shape)] = NODATA
    validate_trio(values, product.label)
    return values


def repair_intervals(collection, product, inventories):
    """Collection with the missing intervals interpolated linearly, all bands together."""
    import ee
    additions = []
    for info in inventories.values():
        times = np.asarray(info['times'],dtype='int64')
        for stamp in info.get('interpolated_intervals',[]):
            before,after = int(times[times<stamp].max()),int(times[times>stamp].min())
            left = collection.filter(ee.Filter.eq('system:time_start',before)).first().select(list(product.bands))
            right = collection.filter(ee.Filter.eq('system:time_start',after)).first().select(list(product.bands))
            w = (stamp-before)/(after-before)
            additions.append(left.multiply(1-w).add(right.multiply(w)).set('system:time_start',stamp))
    return collection.merge(ee.ImageCollection.fromImages(additions)) if additions else collection


def fetch_block(collection, product, days, grid):
    import ee
    try:
        count = len(days)*product.samples_per_day*len(product.bands)
        names = ['b'+str(i) for i in range(count)]
        c = collection.filterDate(str(days[0]),str(days[-1]+timedelta(days=1))).sort('system:time_start').select(list(product.bands))
        expression = c.toBands().rename(names).toFloat().unmask(NODATA,False)
        payload = gee.retry(lambda: ee.data.computePixels({'expression':expression,'fileFormat':'NPY','grid':grid}),retry_timeouts=False)
        raw = np.load(io.BytesIO(payload),allow_pickle=False,max_header_size=64*1024)
        values = np.stack([raw[name] for name in names]).reshape(len(days),product.samples_per_day,len(product.bands),
                      grid['dimensions']['height'],grid['dimensions']['width'])
        return decode(values,product),1
    except Exception as exc:
        if len(days)==1 or not any(t in str(exc).lower() for t in ('memory','too large','timeout','timed out','deadline','capacity')):
            raise
        middle = len(days)//2
        a,na = fetch_block(collection,product,days[:middle],grid)
        b,nb = fetch_block(collection,product,days[middle:],grid)
        return np.concatenate((a,b)),na+nb+1


def _cache_folder(root):
    return Path(root or os.environ.get('HYDRO2GO_TEMPERATURE_CACHE') or gee.cache_root().parent/'gee_temperature')
def _source_projection(collection,product,root,start_year):
    return gee.cached_metadata(root,product,f'{start_year}-temperature-projection',lambda:gee.retry(
        lambda:collection.filterDate(f'{start_year}-01-01',f'{start_year+1}-01-01').first().select(product.band).projection().getInfo()),
        refresh=bool(os.environ.get('HYDRO2GO_TEMPERATURE_REFRESH')))
def _target_projection(product,source_projection):
    if product.mode == 'surface_pair':
        return {'crs':'EPSG:4326','transform':[1/120,0,-180,0,-1/120,90]}
    return gee.acquisition_projection(product,source_projection)
def native_step(source,start_year,root=None):
    """Coarsest lon/lat step [degrees] of the grid materialize() downloads (Earth Engine initialized, except CFSv2 and MODIS)."""
    import ee
    product = resolve(source)
    if product is None:
        raise ValueError(f'Unknown temperature source {source}')
    fixed = product.key == 'cfsv2' or product.mode == 'surface_pair'
    projection = None if fixed else _source_projection(ee.ImageCollection(product.collection),product,_cache_folder(root),int(start_year))
    t = _target_projection(product,projection)['transform']
    return max(abs(float(t[0])),abs(float(t[4])))
def materialize(source,bounds,start_year,end_year,root=None,workers=8,model_clone=None,resampling="bilinear"):
    """Return (three geographic Celsius NetCDFs, matching SRTM, provenance)."""
    import ee
    import netCDF4
    product = resolve(source)
    if product is None:
        raise ValueError(f'Unknown temperature source {source}')
    first = product.complete_first_year or product.first_year
    if start_year < first or start_year > end_year or end_year > (product.last_year or date.today().year-1):
        raise ValueError(f'{product.label}: complete-year range is {first}..{product.last_year or date.today().year-1}, requested {start_year}..{end_year}')
    started = time.perf_counter()
    root = _cache_folder(root)
    workers = max(1,min(int(workers),8))
    c = ee.ImageCollection(product.collection)
    years = list(range(start_year,end_year+1))
    def inspect(y):
        return gee.cached_metadata(root,product,f'{y}-temperature-inventory-v{VERSION}',
            lambda: gee.inventory(c,product,date(y,1,1),date(y+1,1,1)),
            refresh=bool(os.environ.get('HYDRO2GO_TEMPERATURE_REFRESH')))
    inventories = gee.requested_inventories(product,years,inspect,workers,label='GEE temperature')
    projection = _source_projection(c,product,root,start_year)
    grid = gee.native_grid(_target_projection(product,projection),bounds)
    width,height = grid['dimensions']['width'],grid['dimensions']['height']
    fields_per_day = product.samples_per_day*len(product.bands)
    # CFSv2 (three bands, six-hourly): larger requests.
    max_bands = 1024 if product.key == "cfsv2" else gee.RAW_MAX_BANDS
    block_days = min(max_bands//fields_per_day,max(1,PIXELS_REQUEST_MAX_BYTES//(width*height*8*fields_per_day)))
    if width*height*fields_per_day*8 > PIXELS_REQUEST_MAX_BYTES:
        raise ValueError('Temperature window too large for one source day; split the region')
    identity = dict(version=VERSION,product=product.key,collection=product.collection,bands=list(product.bands),
                    grid=grid,method=METHODS[product.mode],gap_policy=POLICY,
                    day_definition=product.day_definition,uncertainty=product.uncertainty)
    if product.mode=='surface_pair':
        identity['grid_policy']='nearest sampling from native MODIS sinusoidal cells onto fixed 30-arcsec geographic lattice'
    folder=root/product.key/gee.digest(identity)[:24]
    folder.mkdir(parents=True,exist_ok=True)
    epochs = {y:date.today().isoformat() if y>=date.today().year-1 else '' for y in years}
    stamp = gee.digest(dict(identity=identity,inventories=inventories,epochs=epochs))[:24]
    outputs = [folder/f'{start_year}-{end_year}-{stamp}_{field}.nc' for field in FIELDS]
    manifest = folder/f'{start_year}-{end_year}-{stamp}.json'
    dem = folder/'srtm_reference.tif'
    with gee.lock(folder/'materialize.lock'):
        if manifest.exists() and dem.exists() and not os.environ.get('HYDRO2GO_TEMPERATURE_REFRESH'):
            try:
                record=json.loads(manifest.read_text())
                if all(p.exists() and p.stat().st_size==record['bytes'][f] for p,f in zip(outputs,FIELDS)):
                    print(f'{product.label}: cached temperature trio ({time.perf_counter()-started:.2f}s)',flush=True)
                    return tuple(str(p) for p in outputs),str(dem),str(manifest)
            except (OSError,ValueError,KeyError):
                pass
        c=repair_intervals(c,product,inventories)
        tasks=[]
        for y in years:
            begin,end=date(y,1,1),date(y+1,1,1)
            invstamp=gee.digest(dict(inventory=inventories[y],epoch=epochs[y]))[:16]
            while begin<end:
                stop=min(end,begin+timedelta(days=block_days))
                tasks.append(([begin+timedelta(days=i) for i in range((stop-begin).days)],folder/f'{begin}-{stop}-{invstamp}.npz'))
                begin=stop
        def block(task):
            days,path=task
            if path.exists() and not os.environ.get('HYDRO2GO_TEMPERATURE_REFRESH'):
                try:
                    with np.load(path,allow_pickle=False) as data:
                        v=data['temperature']
                        if v.shape!=(len(days),3,height,width) or str(data['sha256'])!=hashlib.sha256(v.tobytes()).hexdigest():
                            raise ValueError('Corrupt temperature block')
                        validate_trio(v,str(path))
                    return path,0,True
                except (ValueError,OSError,EOFError,KeyError):
                    path.unlink(missing_ok=True)
            v,n=fetch_block(c,product,days,grid)
            tmp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
            with tmp.open('wb') as f:
                np.savez_compressed(f,temperature=v,sha256=hashlib.sha256(v.tobytes()).hexdigest())
            os.replace(tmp,path)
            print(f'{product.label}: temperature {days[0]}..{days[-1]} ({n} request)',flush=True)
            return path,n,False
        surface_preview = None
        preview_requests = 0
        if product.mode == 'surface_pair' and model_clone:
            # Refuse cloudy windows after the first month: more than seven missing days exceed the gap policy.
            import rasterio
            from rasterio.warp import reproject
            from rasterio.enums import Resampling
            from affine import Affine
            preview_stop = date(start_year,2,1)
            preview_tasks = [task for task in tasks if task[0][0] < preview_stop]
            with ThreadPoolExecutor(max_workers=workers) as ex:
                preview_blocks = list(ex.map(block,preview_tasks))
            t = grid['affineTransform']
            source_transform = Affine(*[t[k] for k in ('scaleX','shearX','translateX','shearY','scaleY','translateY')])
            with rasterio.open(model_clone) as clone:
                active = clone.read_masks(1)>0
                shape,model_transform,model_crs = clone.shape,clone.transform,clone.crs
            missing = np.zeros(shape,dtype='int32')
            first_bad={}
            days_checked=0
            for (days,_),(path,n,_) in zip(preview_tasks,preview_blocks):
                preview_requests += n
                with np.load(path,allow_pickle=False) as data:
                    for index,day in enumerate(days):
                        if day>=preview_stop:
                            break
                        source = data['temperature'][index,0].copy()
                        source[source==NODATA] = np.nan
                        destination = np.full(shape,np.nan,dtype='float32')
                        reproject(source,destination,src_transform=source_transform,src_crs=grid['crsCode'],src_nodata=np.nan,
                                  dst_transform=model_transform,dst_crs=model_crs,dst_nodata=np.nan,
                                  resampling=Resampling[resampling])
                        bad=active & ~np.isfinite(destination)
                        missing+=bad
                        days_checked+=1
                        for row,col in np.argwhere(bad):
                            first_bad.setdefault((int(row),int(col)),str(day))
            surface_preview = dict(days=days_checked,maximum_missing_days=int(missing[active].max()),
                                   affected_model_cells=int((active & (missing>MAX_MISSING_DAYS)).sum()),requests=preview_requests)
            gee.atomic_json(folder/'surface_coverage_preview.json',surface_preview)
            if np.any(active & (missing>MAX_MISSING_DAYS)):
                row,col=np.argwhere(active & (missing>MAX_MISSING_DAYS))[0]
                raise ValueError(f'Temperature: {product.key}: cloud/QA gaps exceed short interpolation policy; '
                                 f'{missing[row,col]}/{days_checked} missing dates in first month, first missing on '
                                 f'{first_bad[(int(row),int(col))]} at model row={row}, col={col}. '
                                 'Land surface temperature; no automatic air-temperature substitution. Choose a complete temperature source.')
        nt=(date(end_year+1,1,1)-date(start_year,1,1)).days
        temps=[p.with_name(p.name+'.'+uuid.uuid4().hex+'.tmp') for p in outputs]
        datasets=[]
        variables=[]
        requests=preview_requests
        hits=0
        gap_records={}
        missing_counts={}
        metadata_seconds=time.perf_counter()-started
        try:
            lon,lat=gee.coordinates(grid)
            for field,tmp in zip(FIELDS,temps):
                ds=netCDF4.Dataset(tmp,'w',format='NETCDF4')
                datasets.append(ds)
                ds.createDimension('time',None)
                ds.createDimension('lat',height)
                ds.createDimension('lon',width)
                for name,values,units in [('lon',lon,'degrees_east'),('lat',lat,'degrees_north')]:
                    var=ds.createVariable(name,'f8',(name,))
                    var[:]=values
                    var.units=units
                tv=ds.createVariable('time','i4',('time',))
                tv.units=f'days since {start_year}-01-01'
                tv.calendar='standard'
                tv[:]=np.arange(nt)
                var=ds.createVariable('temperature','f4',('time','lat','lon'),fill_value=NODATA,zlib=True,complevel=1,
                                     chunksizes=(min(32,nt),min(128,height),min(128,width)))
                var.units='degC'
                var.long_name=field+' '+('land surface temperature proxy' if product.mode=='surface_pair' else '2-m air temperature')
                variables.append(var)
                ds.temperature_source=product.key
                ds.temperature_kind='land_surface' if product.mode=='surface_pair' else 'air_2m'
                ds.temperature_field=field
                ds.source=product.collection
                ds.day_definition=product.day_definition
                ds.temperature_uncertainty=product.uncertainty
                ds.provenance_file=manifest.name
            with ThreadPoolExecutor(max_workers=workers) as ex:
                dem_future=ex.submit(gee.cached_srtm_dem,root,grid,dem)
                for (days,_),(path,n,hit) in zip(tasks,ex.map(block,tasks)):
                    offset=(days[0]-date(start_year,1,1)).days
                    with np.load(path,allow_pickle=False) as data:
                        for j,var in enumerate(variables):
                            var[offset:offset+len(days)]=data['temperature'][:,j]
                    requests+=n
                    hits+=int(hit)
                dem_timing=dem_future.result()
            rows=max(1,gee.GAP_STRIP_BYTES//(366*width*4))
            for y in years:
                first_index=(date(y,1,1)-date(start_year,1,1)).days
                stop=(date(y+1,1,1)-date(start_year,1,1)).days
                count_before=count_after=0
                records=[]
                for row in range(0,height,rows):
                    trio=[]
                    for field,var in zip(FIELDS,variables):
                        raw=np.ma.filled(var[first_index:stop,row:row+rows,:],NODATA)
                        count_before+=int((raw==NODATA).sum())
                        repaired,found=fill_daily(raw,min_value=-120)
                        count_after+=int((repaired==NODATA).sum())
                        if found:
                            var[first_index:stop,row:row+rows,:]=repaired
                        records.extend([[field,r+row,col,day,n] for r,col,day,n in found])
                        trio.append(repaired)
                    validate_trio(np.stack(trio,axis=1),f'{product.label} {y}')
                missing_counts[str(y)]={'before':count_before,'after':count_after,'total_field_cells':(stop-first_index)*height*width*3}
                if records:
                    gap_records[str(y)]=records
            for ds in datasets:
                ds.close()
            datasets=[]
            for tmp,out in zip(temps,outputs):
                os.replace(tmp,out)
            gee.atomic_json(manifest,dict(identity,years=[start_year,end_year],inventories=inventories,
                source_projection=projection,acquired_utc=datetime.now(timezone.utc).isoformat(),srtm='CGIAR/SRTM90_V4',
                units='degC',day_definition=product.day_definition,uncertainty=product.uncertainty,surface_coverage_preview=surface_preview,
                temperature_kind='land_surface' if product.mode=='surface_pair' else 'air_2m',
                daily_interpolation_runs=gap_records,missing_counts=missing_counts,
                requests=requests,cache_hits=hits,metadata_seconds=metadata_seconds,srtm_timing=dem_timing,
                seconds=time.perf_counter()-started,bytes={f:p.stat().st_size for f,p in zip(FIELDS,outputs)}))
        finally:
            for ds in datasets:
                ds.close()
            for tmp in temps:
                tmp.unlink(missing_ok=True)
    print(f'{product.label}: {nt} days, temperature trio, {requests} requests, {hits} cached blocks, {time.perf_counter()-started:.1f}s',flush=True)
    return tuple(str(p) for p in outputs),str(dem),str(manifest)

"""Geospatial helpers: raster conversion, masking, zonal statistics, interpolation and the soil map limits."""
import shutil
import subprocess
import numpy as np
import os
# Import pcraster before osgeo.gdal: the reverse order aborts the
# interpreter at exit (libc++ 'mutex lock failed', exit code 134).
import pcraster as pcr
import pandas as pd
from osgeo import gdal, gdalconst, ogr, osr
import time


class _Lazy:
    """A module (or one of its attributes) imported on first use (preprocessing-only dependencies)."""

    def __init__(self, module, attribute=None, also=()):
        self.__dict__.update(_module=module, _attribute=attribute, _also=also, _object=None)

    def _get(self):
        obj = self.__dict__['_object']
        if obj is None:
            import importlib
            for name in self.__dict__['_also']:
                importlib.import_module(name)
            obj = importlib.import_module(self.__dict__['_module'])
            if self.__dict__['_attribute']:
                obj = getattr(obj, self.__dict__['_attribute'])
            self.__dict__['_object'] = obj
        return obj

    def __getattr__(self, name):
        return getattr(self._get(), name)

    def __call__(self, *args, **kwargs):
        return self._get()(*args, **kwargs)


rasterio = _Lazy('rasterio')
fiona = _Lazy('fiona')
xr = _Lazy('xarray', also=('rioxarray',))        # rioxarray adds the .rio accessor
gpd = _Lazy('geopandas')
griddata = _Lazy('scipy.interpolate', 'griddata')

gdal.UseExceptions()


def get_mapinfo(fi):
    dataset = rasterio.open(fi)
    extent = dataset.bounds
    crs = str(dataset.crs)
    nrow = dataset.height ; ncol = dataset.width
    xres, yres  = dataset.res
    info = {'extent':extent,"crs": crs, "nrow": nrow , "ncol": ncol, 'xres':xres, 'yres':yres}
    return info


def numpy_to_tiff(arr, fo, extent, col_number, row_number, crs, nodata = -9999):
    transform = rasterio.transform.from_bounds(extent[0],extent[1],extent[2],extent[3], col_number, row_number)

    new_dataset = rasterio.open(fo, 'w', driver='GTiff', height = row_number, width = col_number, count=1, 
    dtype=str(arr.dtype), transform = transform, crs=crs,bounds=extent, nodata = nodata)

    new_dataset.write(arr, 1)
    new_dataset.close()
    return None


#-Polygonize a raster band into vector features
def polygon_response(raster, poligonized_shp,  band_num=1):
    src_ds = gdal.Open(raster)
    try:
        srcband = src_ds.GetRasterBand(band_num)
    except RuntimeError as e:
        print('Band ( %i ) not found' % band_num)
        print(e)
    #-source CRS
    prj = osr.SpatialReference()
    prj.ImportFromWkt(src_ds.GetProjection())
    #-output data source
    dst_layername = poligonized_shp
    drv = ogr.GetDriverByName("ESRI Shapefile")
    dst_ds = drv.CreateDataSource(dst_layername)
    dst_layer = dst_ds.CreateLayer(dst_layername, srs=prj)
    newField = ogr.FieldDefn('value', ogr.OFTReal)  # add a value field to save the raster value
    dst_layer.CreateField(newField)
    #-raster cells to polygons
    gdal.Polygonize(srcband, None, dst_layer, 0 )
    dst_ds.Destroy()
    print('Polygonized: {}'.format(poligonized_shp))


def delete_shp_field(fi, field, nodata):
    #-delete the features whose field equals nodata
    shapefile = ogr.Open(fi, 1)
    if shapefile is None:
        raise RuntimeError("Unable to open shapefile for editing: {}".format(fi))
    layer = shapefile.GetLayer()
    layer_name = layer.GetName()
    layer.SetAttributeFilter("{} = {}".format(field, nodata))
    deleted_count = 0
    for feat in layer:
        layer.DeleteFeature(feat.GetFID())
        deleted_count += 1
    layer.SetAttributeFilter(None)
    layer.SyncToDisk()
    layer = None
    if deleted_count:
        try:
            shapefile.ExecuteSQL('REPACK ' + layer_name)
        except RuntimeError as exc:
            print("Warning: SHP repack skipped after deleting {} feature(s): {}".format(deleted_count, exc))
    shapefile = None
    print('Deleted {} nodata feature(s) of {}'.format(deleted_count, fi))
    return None

def let_ras_statistic(fi):
    infile = fi
    outfile = infile + 'junk.tif'
    translated = gdal.Translate(outfile, infile, options=gdal.TranslateOptions(stats=True))
    if translated is None:
        raise RuntimeError("GDAL failed to translate raster and compute statistics: {}".format(infile))
    translated = None
    for attempt in range(8):
        try:
            os.replace(outfile, fi)
            break
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.5)




def zonal_sta_with_zone_raster(zone_raster, value_raster, methods):
    """Zonal statistics (mean, count, sum, max, min) of value_raster per zone id of the aligned zone_raster."""
    with rasterio.open(zone_raster) as zsrc, rasterio.open(value_raster) as vsrc:
        z = zsrc.read(1)
        v = vsrc.read(1)

        if z.shape != v.shape:
            raise ValueError(f"zone/value raster shape mismatch: {z.shape} vs {v.shape}")

        zone_nodata = zsrc.nodata
        value_nodata = vsrc.nodata

        valid = np.isfinite(z) & np.isfinite(v)
        if zone_nodata is not None:
            valid &= (z != zone_nodata)
        if value_nodata is not None:
            valid &= (v != value_nodata)

        zones = z[valid].astype(np.int64)
        vals = v[valid].astype(np.float64)
        positive = zones > 0
        zones = zones[positive]
        vals = vals[positive]

        if len(zones) == 0:
            return pd.DataFrame(columns=methods)

        max_zone = int(zones.max())
        base_counts = np.bincount(zones, minlength=max_zone + 1).astype(np.float64)

        out = pd.DataFrame(index=np.arange(1, max_zone + 1, dtype=np.int64))

        if 'count' in methods:
            out['count'] = base_counts[1:]
        if 'sum' in methods or 'mean' in methods:
            sums = np.bincount(zones, weights=vals, minlength=max_zone + 1)
            if 'sum' in methods:
                out['sum'] = sums[1:]
            if 'mean' in methods:
                means = np.divide(sums, base_counts, out=np.full_like(sums, np.nan), where=base_counts > 0)
                out['mean'] = means[1:]
        if 'max' in methods:
            out['max'] = pd.Series(vals, index=zones).groupby(level=0).max().reindex(out.index)
        if 'min' in methods:
            out['min'] = pd.Series(vals, index=zones).groupby(level=0).min().reindex(out.index)

        return out


def mask_data(infile, mask, outfile):
    with rasterio.open(infile) as src_in, rasterio.open(mask) as src_mask:
        in_arr = src_in.read(1)
        mask_arr = src_mask.read(1)
        nodata = src_in.nodata if src_in.nodata is not None else -9999

        valid_mask = np.isfinite(mask_arr) & (mask_arr != 0)
        if src_mask.nodata is not None:
            valid_mask &= (mask_arr != src_mask.nodata)

        out_arr = np.where(valid_mask, in_arr, nodata)
        profile = src_in.profile.copy()
        profile.update(nodata=nodata)

        with rasterio.open(outfile, 'w', **profile) as dst:
            dst.write(out_arr.astype(profile['dtype']), 1)

    return None


def raster_nonzero_to_one(infile, outfile, nodata=-9999):
    """Convert non-zero, non-nodata pixels to 1 while keeping nodata outside features."""
    with rasterio.open(infile) as src:
        arr = src.read(1)
        profile = src.profile.copy()

        valid = np.isfinite(arr) & (arr != 0)
        if src.nodata is not None:
            valid &= (arr != src.nodata)

        out_arr = np.where(valid, 1, nodata).astype(np.int32)
        profile.update(dtype='int32', nodata=nodata)

        with rasterio.open(outfile, 'w', **profile) as dst:
            dst.write(out_arr, 1)


def _polygon_parts(geom):
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    if geom.geom_type == "MultiPolygon":
        return list(geom.geoms)
    if geom.geom_type == "GeometryCollection":
        parts = []
        for sub_geom in geom.geoms:
            parts.extend(_polygon_parts(sub_geom))
        return parts
    return []


def _keep_polygon_features(gdf):
    rows = []
    for _, row in gdf.iterrows():
        for polygon in _polygon_parts(row.geometry):
            new_row = row.copy()
            new_row.geometry = polygon
            rows.append(new_row)

    if not rows:
        return gpd.GeoDataFrame(columns=gdf.columns, crs=gdf.crs)

    return gpd.GeoDataFrame(rows, columns=gdf.columns, crs=gdf.crs)


class Spatial_process(object):
    def __init__(self, fi, fo, s_crs, d_crs, resolution, extent):
        self.fi = fi
        self.fo = fo
        self.s_crs = s_crs
        self.d_crs = d_crs
        self.res = float(resolution)
        self.bound = extent
    def reproject(self):
        gdal.Warp(self.fo,self.fi, srcSRS=self.s_crs, dstSRS=self.d_crs)
        return None

    def reproject_resample(self):
        gdal.Warp(self.fo,self.fi, srcSRS=self.s_crs, dstSRS=self.d_crs, xRes=self.res, yRes=self.res, outputBounds = self.bound)
        return None


def cover_file(fi, fo):
    #-replace fo by fi
    tempname = fo
    os.remove(fo)
    os.rename(fi, tempname)

class Shp_processing(object):
    def __init__(self, infile, outfile, dst_res, extent, field,
    noData=-9999, outputType= gdalconst.GDT_Float64, clipshp = None, numbered = None, scaling = None, allTouched = True):
        """Rasterize field of the vector infile to outfile on a dst_res grid of extent.

        clipshp: clip to this polygon; numbered: number the cells sequentially; scaling: renumber the
        cell ids from 1 (with clipshp).
        """
        self.infile = infile
        self.outfile = outfile
        self.dst_res = dst_res
        with fiona.open(self.infile) as c:
            crs = c.crs
        #-fiona >= 1.9 returns a CRS object, fiona < 1.9 a {'init': ...} dict
        self.src_crs = crs.to_wkt() if hasattr(crs, 'to_wkt') else crs
        self.extent = extent
        self.layer = infile.split('/')[-1].split('.shp')[0]
        self.field = field
        self.noData = noData
        self.num_type = outputType
        self.clipshp = clipshp
        self.numbered = numbered
        self.allTouched = allTouched
        self.xmin = list(extent)[0]
        self.ymin = list(extent)[1]
        self.xmax = list(extent)[2]
        self.ymax = list(extent)[3]
        self.ncol = int((self.xmax - self.xmin)/float(dst_res))
        self.nrow = int((self.ymax - self.ymin)/ float(dst_res))
        self.scaling = scaling


    def rasterize(self):

        gdal.Rasterize(self.outfile, self.infile, xRes=self.dst_res, yRes=self.dst_res, outputBounds=self.extent, \
                        layers=self.layer, attribute=self.field, noData=self.noData, outputType=self.num_type, allTouched=self.allTouched)

        if self.clipshp:
            infile = self.outfile
            outfile = self.outfile + 'temp.tif'
            gdal.Warp(outfile, infile, cutlineDSName= self.clipshp)
            cover_file(outfile, infile)

        if self.numbered:
            # Create a sequential ID array for model grid cells.
            arr = np.arange(1, self.ncol*self.nrow+1, 1).reshape(self.nrow, self.ncol)
            arr = arr.astype('Float64')
            outfile = self.outfile + '-temp1.tif'
            numpy_to_tiff(arr, outfile, self.extent, self.ncol, self.nrow, self.src_crs)
            #-keep the cells inside the rasterized features
            infile = self.outfile + '-temp1.tif'
            outfile = self.outfile + '-temp2.tif'
            mask_data(infile, self.outfile, outfile)
            cover_file(outfile, self.outfile)
            os.remove(self.outfile + '-temp1.tif')

        if self.scaling:
            # Shift IDs so the minimum value starts at 1.
            infile =  self.outfile 
            outfile = self.outfile + 'temp3.tif'
            gtiff = gdal.Open(infile)
            scrband = gtiff.GetRasterBand(1)
            stats = scrband.GetStatistics(True, True)
            min_ras = stats[0]
            subprocess.run(['gdal_calc.py', '-A', infile, '--outfile={}'.format(outfile),
                            '--calc=A-{}+1'.format(min_ras)], check=True)
            let_ras_statistic(outfile)
            cover_file(outfile, infile)


#-Append one row to a CSV file
def write_list_to_csv(value, outfile):
    with open(outfile, 'at') as f:
        print(*value, sep=',', file=f)


def array2raster(newRasterfn, refdataset, array, dtype):
    """Write a numpy array (2-D, or 3-D with bands last) as GeoTIFF on the grid of refdataset (Byte or Float32)."""
    dataset = gdal.Open(refdataset, gdal.GA_ReadOnly)
    cols = array.shape[1]
    rows = array.shape[0]
    originX, pixelWidth, _, originY, _, pixelHeight = dataset.GetGeoTransform()

    driver = gdal.GetDriverByName('GTiff')

    #-data type
    GDT_dtype = gdal.GDT_Unknown
    if dtype == "Byte": 
        GDT_dtype = gdal.GDT_Byte
    elif dtype == "Float32":
        GDT_dtype = gdal.GDT_Float32
    else:
        raise ValueError(f"array2raster: data type {dtype!r} is not Byte or Float32.")

    #-number of bands
    if array.ndim == 2:
        band_num = 1
    else:
        band_num = array.shape[2]

    outRaster = driver.Create(newRasterfn, cols, rows, band_num, GDT_dtype)
    outRaster.SetGeoTransform((originX, pixelWidth, 0, originY, 0, pixelHeight))

    for b in range(band_num):
        outband = outRaster.GetRasterBand(b + 1)
        if band_num == 1:
            outband.WriteArray(array)
        else:
            outband.WriteArray(array[:,:,b])

    #-spatial reference of the input file
    prj=dataset.GetProjection()
    outRasterSRS = osr.SpatialReference(wkt=prj)
    outRaster.SetProjection(outRasterSRS.ExportToWkt())
    outband.FlushCache()



def mask_array(inmap, mask, ths,  out_tif, ref):
    """DEM above 0 where mask <= ths, else 0, written to out_tif on the grid of ref."""
    mask = pcr.readmap(mask)
    mask = pcr.pcr2numpy(mask, -999)
    keep = np.where(mask > ths, 0, 1)
    inmap = pcr.readmap(inmap)  # dem
    inmap_array = pcr.pcr2numpy(inmap, -999)
    inmap_array = np.where(inmap_array > 0, inmap_array, 0)
    out = inmap_array * keep
    array2raster(out_tif, ref, out, 'Float32')
    let_ras_statistic(out_tif)


#-Reclassify DEM elevation bands into band values (forcing corrections per elevation band)
def reclassify_dem(basedem, elevation_min, elevation_max, value_list, outbound_value, 
                   additional_tif=None, mask_replace_value=None):
    """(value per cell, band number per cell) of the elevation bands [elevation_min, elevation_max] [m].

    outbound_value: value outside every band; additional_tif / mask_replace_value: optional mask.
    """
    ds = gdal.Open(basedem)
    dem_array = np.array(ds.GetRasterBand(1).ReadAsArray())

    correction_array = np.full_like(dem_array, outbound_value)
    band_mask_array = np.zeros_like(dem_array)

    num_bands = len(elevation_min)
    for i in range(num_bands):
        band_mask = (dem_array >= elevation_min[i]) & (dem_array <= elevation_max[i])
        correction_array[band_mask] = value_list[i]
        band_mask_array[band_mask] = i + 1

    #-optional mask
    if additional_tif is not None:
        if mask_replace_value is None:
            raise ValueError("mask_replace_value must be specified when using additional_tif")

        additional_ds = gdal.Open(additional_tif)
        additional_array = np.array(additional_ds.GetRasterBand(1).ReadAsArray())
        mask = additional_array > 0  
        correction_array[mask] = mask_replace_value  
        band_mask_array[mask] = 0  

    return correction_array, band_mask_array


def interpolate_below_threshold(matrix, threshold):
    """Matrix with the values below threshold replaced by the nearest valid value."""
    matrix = np.asarray(matrix)
    below = matrix < threshold
    if not below.any():
        return matrix
    #-nearest valid source cell per pattern of missing cells, cached (the pattern repeats every day)
    key = (matrix.shape, below.tobytes())
    mapping = _NEAREST_SOURCE_CACHE.get(key)
    if mapping is None:
        y, x = np.where(~below)
        Y, X = np.mgrid[0:matrix.shape[0], 0:matrix.shape[1]]
        source_index = np.ravel_multi_index((y, x), matrix.shape).astype(float)
        mapping = griddata((y, x), source_index, (Y, X), method='nearest').astype(np.intp)
        if len(_NEAREST_SOURCE_CACHE) > 16:
            _NEAREST_SOURCE_CACHE.clear()
        _NEAREST_SOURCE_CACHE[key] = mapping
    return matrix.ravel()[mapping]


_NEAREST_SOURCE_CACHE = {}


def forcing_grid_from_netcdf(forcing_nc):
    """Lon/lat cell grid of a forcing NetCDF (coordinates = cell centres): (xmin, ymin, xmax, ymax, xres, yres)."""
    with xr.open_dataset(forcing_nc, decode_times=False) as ds:
        lon_name = next((n for n in ('lon', 'longitude', 'x') if n in ds.coords or n in ds.variables), None)
        lat_name = next((n for n in ('lat', 'latitude', 'y') if n in ds.coords or n in ds.variables), None)
        if lon_name is None or lat_name is None:
            raise ValueError("Cannot find lon/lat coordinates in forcing NetCDF: {}".format(forcing_nc))
        lon = np.asarray(ds[lon_name].values, dtype=float)
        lat = np.asarray(ds[lat_name].values, dtype=float)
    lon = np.sort((lon + 180.0) % 360.0 - 180.0)
    lat = np.sort(lat)
    if lon.size < 2 or lat.size < 2:
        raise ValueError("Forcing NetCDF grid needs at least 2 cells per axis: {}".format(forcing_nc))
    xres = float(np.median(np.diff(lon)))
    yres = float(np.median(np.diff(lat)))
    return (float(lon[0]) - xres / 2.0, float(lat[0]) - yres / 2.0,
            float(lon[-1]) + xres / 2.0, float(lat[-1]) + yres / 2.0, xres, yres)


def align_product_dem_to_forcing_grid(product_dem, forcing_nc, out_tif):
    """Average a forcing-product DEM onto the exact grid of the forcing NetCDF.

    A DEM already on the forcing grid (the ERA5-Land orography) is copied cell by cell; another DEM
    is averaged onto the forcing cells. The result is resampled to the model grid like the forcing.
    """
    xmin, ymin, xmax, ymax, xres, yres = forcing_grid_from_netcdf(forcing_nc)
    #-a DEM on the forcing grid is copied: averaging would mix in neighbours through the float32
    # jitter of the NetCDF coordinates (up to ~9 m)
    src = gdal.Open(str(product_dem))
    gt = src.GetGeoTransform()
    src = None
    tol = 1e-3 * abs(xres)
    same_grid = (abs(gt[1] - abs(xres)) < 1e-4 * abs(xres) and abs(abs(gt[5]) - abs(yres)) < 1e-4 * abs(yres)
                 and abs(((gt[0] - xmin) / abs(xres) + 0.5) % 1.0 - 0.5) * abs(xres) < tol
                 and abs(((gt[3] - ymax) / abs(yres) + 0.5) % 1.0 - 0.5) * abs(yres) < tol)
    result = gdal.Warp(
        out_tif,
        product_dem,
        format='GTiff',
        dstSRS='EPSG:4326',
        outputBounds=(xmin, ymin, xmax, ymax),
        xRes=xres,
        yRes=yres,
        resampleAlg='near' if same_grid else 'average',
        dstNodata=-9999,
        outputType=gdalconst.GDT_Float32,
    )
    if result is None:
        raise RuntimeError("Could not align product DEM {} to forcing grid {}".format(product_dem, forcing_nc))
    result = None
    return out_tif




def translate_to_tif(file, outputType = gdalconst.GDT_Float64):
    if file.endswith('.map'): 
        infile = file
        outfile = file.replace('.map', '.tif')
        gdal.Translate(outfile, infile,  outputType = outputType)   
        let_ras_statistic(outfile)
    else:
        outfile = file
    return outfile


def reproject_map(inras, outras, s_srs, t_srs):
        """Reproject inras to t_srs."""
        warp_options = {
            'format': 'GTiff',
            'srcSRS': s_srs,
            'dstSRS': t_srs
        }
        gdal.Warp(outras, inras, **warp_options)


def reprojected_extent(inras, s_srs, t_srs, work_dir):
    """[xmin, ymin, xmax, ymax] of inras reprojected to t_srs (via a temporary folder in work_dir)."""
    import tempfile
    temp_dir = tempfile.mkdtemp(prefix='reproject_', dir=work_dir)
    try:
        outras = os.path.join(temp_dir, os.path.basename(inras) + '_reprojected.tif')
        reproject_map(inras, outras, s_srs, t_srs)
        with rasterio.open(outras) as dataset:
            return list(dataset.bounds)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def rename_shapefile_components(input_shp_path, output_shp_path):
    """Rename the .shp, .shx, .dbf and .prj files of a shapefile."""
    input_dir = os.path.dirname(input_shp_path)
    output_dir = os.path.dirname(output_shp_path)
    input_base = os.path.splitext(os.path.basename(input_shp_path))[0]
    output_base = os.path.splitext(os.path.basename(output_shp_path))[0]
    extensions = ['.shp', '.shx', '.dbf', '.prj']
    for ext in extensions:
        input_file = os.path.join(input_dir, input_base + ext)
        output_file = os.path.join(output_dir, output_base + ext)
        if os.path.exists(input_file):
            os.rename(input_file, output_file)

def set_crs_on_shapefile(file_path, epsg_code):
    """Set the CRS of a shapefile in place (EPSG code)."""
    with fiona.open(file_path, 'r') as shape:
        epsg_code = epsg_code if isinstance(epsg_code, int) else epsg_code.split(":")[-1]
        try:
            from fiona.crs import CRS as _FionaCRS  # fiona >= 1.9
            new_crs = _FionaCRS.from_epsg(int(epsg_code))
        except ImportError:  # fiona < 1.9
            from fiona.crs import from_epsg
            new_crs = from_epsg(int(epsg_code))

        meta = shape.meta
        meta['crs'] = new_crs

        temp_file_path = file_path.replace('.shp', '_temp.shp')

        with fiona.open(temp_file_path, 'w', **meta) as new_shape:
            for feature in shape:
                new_shape.write(feature)

    rename_shapefile_components(temp_file_path, file_path)
    print(f'CRS set to EPSG:{epsg_code} for {file_path}')


def interpolate_nan_array(data):
    """Array with NaN values filled by nearest-neighbour interpolation (scipy griddata)."""
    if not np.any(np.isnan(data)):
        return data

    y, x = np.indices(data.shape)
    not_nan = ~np.isnan(data)
    points = np.column_stack((x[not_nan], y[not_nan]))
    values = data[not_nan]

    x_interp, y_interp = np.meshgrid(np.arange(data.shape[1]), np.arange(data.shape[0]))

    interpolated = griddata(points, values, (x_interp, y_interp), method='nearest')

    return interpolated


def interpolate_nodata(input_tif_path, output_tif_path):
    src_ds = gdal.Open(input_tif_path, gdalconst.GA_ReadOnly)
    if src_ds is None:
        raise IOError(f"Cannot open input raster: {input_tif_path}")

    driver = gdal.GetDriverByName('GTiff')
    out_ds = driver.CreateCopy(output_tif_path, src_ds, strict=0)
    out_band = out_ds.GetRasterBand(1)
    nodata_value = out_band.GetNoDataValue()

    arr = out_band.ReadAsArray()
    if nodata_value is None or not np.any(arr == nodata_value):
        out_band.FlushCache()
        out_ds = None
        src_ds = None
        print("No nodata found, skip interpolation:", output_tif_path)
        return

    #-fill no-data cells by inverse-distance interpolation (GDAL FillNodata, search radius 100 pixels)
    gdal.FillNodata(targetBand=out_band, maskBand=None, maxSearchDist=100, smoothingIterations=0)

    out_band.SetNoDataValue(nodata_value)
    out_band.FlushCache()
    out_ds = None
    src_ds = None
    print("Interpolation complete, output file:", output_tif_path)

#-Copy tifB to tifC without the cells where the mask has data
def reverse_mask_data(tifB_path, mask_file, tifC_path):
    tifA = gdal.Open(mask_file)
    tifA_band = tifA.GetRasterBand(1)
    tifA_data = tifA_band.ReadAsArray()

    tifB = gdal.Open(tifB_path)
    tifB_band = tifB.GetRasterBand(1)
    tifB_data = tifB_band.ReadAsArray()

    if tifA_data.shape != tifB_data.shape:
        raise ValueError("The input raster files must have the same dimensions")

    #-cells where both rasters have data
    intersection = (tifA_data != tifA_band.GetNoDataValue()) & (tifB_data != tifB_band.GetNoDataValue())

    tifB_data[intersection] = tifB_band.GetNoDataValue()

    driver = gdal.GetDriverByName('GTiff')
    tifC = driver.Create(tifC_path, tifB.RasterXSize, tifB.RasterYSize, 1, tifB_band.DataType)
    tifC.SetGeoTransform(tifB.GetGeoTransform())
    tifC.SetProjection(tifB.GetProjection())

    tifC_band = tifC.GetRasterBand(1)
    tifC_band.WriteArray(tifB_data)
    tifC_band.SetNoDataValue(tifB_band.GetNoDataValue())
    tifC_band.FlushCache()

    tifA = None
    tifB = None
    tifC = None

    print(f"Output written to {tifC_path}")


# Soil water content limits (volume fraction) and the minimum spacing kept
# between the ordered thresholds Dry < Wilt < Field < Sat.
SOIL_WC_LIMITS = {
    'field': (0.05, 0.60),
    'sat': (0.30, 0.80),
    'dry': (0.005, 0.35),
    'wilt': (0.01, 0.45),
}
SOIL_WC_ORDER_GAP = {'field_below_sat': 0.02, 'wilt_below_field': 0.01, 'dry_below_wilt': 0.005}


def _count_changed_cells(before, after):
    changed = pcr.ifthenelse(pcr.abs(after - before) > 1e-9, pcr.scalar(1), pcr.scalar(0))
    return int(round(pcr.cellvalue(pcr.maptotal(changed), 1)[0]))


def adjust_soil_maps(RootFieldMap, RootSatMap, RootDryMap, RootWiltMap, SubSatMap, SubFieldMap, verbose=True):
    """Clip the soil water contents to SOIL_WC_LIMITS and keep Dry < Wilt < Field < Sat (SOIL_WC_ORDER_GAP).

    A threshold is lowered only where it violates the order; the number of changed cells is printed.
    """
    inputs = {
        'RootField': RootFieldMap, 'RootSat': RootSatMap, 'RootDry': RootDryMap,
        'RootWilt': RootWiltMap, 'SubSat': SubSatMap, 'SubField': SubFieldMap,
    }

    def clip(value, key):
        low, high = SOIL_WC_LIMITS[key]
        return pcr.max(pcr.min(value, high), low)

    #-physical range
    RootFieldMap = clip(RootFieldMap, 'field')
    SubFieldMap = clip(SubFieldMap, 'field')
    RootSatMap = clip(RootSatMap, 'sat')
    SubSatMap = clip(SubSatMap, 'sat')
    RootDryMap = clip(RootDryMap, 'dry')
    RootWiltMap = clip(RootWiltMap, 'wilt')

    #-ordering from the top down, lowering only the violating cells
    RootFieldMap = pcr.max(pcr.min(RootFieldMap, RootSatMap - SOIL_WC_ORDER_GAP['field_below_sat']), SOIL_WC_LIMITS['field'][0])
    SubFieldMap = pcr.max(pcr.min(SubFieldMap, SubSatMap - SOIL_WC_ORDER_GAP['field_below_sat']), SOIL_WC_LIMITS['field'][0])
    RootWiltMap = pcr.max(pcr.min(RootWiltMap, RootFieldMap - SOIL_WC_ORDER_GAP['wilt_below_field']), SOIL_WC_LIMITS['wilt'][0])
    RootDryMap = pcr.max(pcr.min(RootDryMap, RootWiltMap - SOIL_WC_ORDER_GAP['dry_below_wilt']), SOIL_WC_LIMITS['dry'][0])

    outputs = {
        'RootField': RootFieldMap, 'RootSat': RootSatMap, 'RootDry': RootDryMap,
        'RootWilt': RootWiltMap, 'SubSat': SubSatMap, 'SubField': SubFieldMap,
    }
    if verbose:
        for name, before in inputs.items():
            try:
                changed = _count_changed_cells(pcr.scalar(before), pcr.scalar(outputs[name]))
            except Exception:
                continue
            if changed:
                print('adjust_soil_maps: {} modified in {} cell(s) to keep range/order'.format(name, changed))

    return RootFieldMap, RootSatMap, RootDryMap, RootWiltMap, SubSatMap, SubFieldMap

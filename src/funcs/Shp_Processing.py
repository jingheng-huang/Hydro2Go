"""Vector reprojection and rasterization, UTM zone of a basin."""
# pcraster before osgeo.gdal: the reverse import order aborts the interpreter at exit.
import pcraster  # noqa: F401
from osgeo import gdal, ogr
import os
import sys
import fiona
from pyproj import CRS as _PyprojCRS
from shapely.geometry import shape
gdal.UseExceptions()


def _drop_laundered_field_warning(err_class, err_num, message):
    """GDAL error handler: silent for shortened shapefile field names, prints everything else."""
    if err_class == gdal.CE_Warning and "Normalized/laundered field name" in str(message):
        return
    label = "Warning" if err_class == gdal.CE_Warning else "ERROR"
    print(f"{label} {err_num}: {message}", file=sys.stderr)


def crs_epsg(crs):
    """EPSG code of a fiona CRS (dict or fiona.crs.CRS), or None."""
    if crs is None:
        return None
    if hasattr(crs, 'to_epsg'):
        code = crs.to_epsg()
        if code:
            return code
        crs = crs.to_wkt() if hasattr(crs, 'to_wkt') else crs
    elif isinstance(crs, dict) and 'init' in crs:
        crs = crs['init']
    try:
        return _PyprojCRS.from_user_input(crs).to_epsg()
    except Exception:
        return None


class Vector2Vector():
    def __init__(self, input_shp, output_shp, target_epsg):
        self.input_shp = input_shp
        self.output_shp = output_shp
        self.target_epsg = target_epsg

    def reproject(self):
        """Reproject input_shp to EPSG:target_epsg as output_shp."""
        temp_shp = self.output_shp.replace(".shp", "_reprojected.shp")
        self._reproject_shapefile(self.input_shp, temp_shp)
        self._rename_shapefile(temp_shp, self.output_shp)

    def _rename_shapefile(self, old_shp_path, new_shp_path):
        """Rename every component file of a shapefile."""
        old_base = old_shp_path[:-4]
        new_base = new_shp_path[:-4]
        extensions = ['.shp', '.shx', '.dbf', '.prj', '.cpg', '.sbn', '.sbx', '.idx', '.atx', '.xml', '.qix']
        for ext in extensions:
            old_file = f"{old_base}{ext}"
            new_file = f"{new_base}{ext}"
            if os.path.exists(old_file):
                os.rename(old_file, new_file)

    def _reproject_shapefile(self, input_shp, output_shp):
        if os.path.exists(output_shp):
            os.remove(output_shp)
        options = gdal.VectorTranslateOptions(
            format="ESRI Shapefile",
            dstSRS=f"EPSG:{self.target_epsg}",
            layerCreationOptions=["SPATIAL_INDEX=NO"]
        )
        # GDAL shortens .gpkg field names to the 10 characters of a .dbf; the model does not read them.
        gdal.PushErrorHandler(_drop_laundered_field_warning)
        try:
            gdal.VectorTranslate(output_shp, input_shp, options=options)
        finally:
            gdal.PopErrorHandler()


class Vector2Raster():
    def __init__(self, input_shp, output_tif, target_epsg, pixel_size, **kwargs):
        self.input_shp = input_shp
        self.output_tif = output_tif
        self.target_epsg = target_epsg
        self.pixel_size = pixel_size
        self.convert_to_pcraster = kwargs.get('convert_to_pcraster', True)
        self.pcraster_type = kwargs.get('pcraster_type', 'Scalar')

    def rasterize(self):
        """Burn the polygons as 1 on a grid of pixel_size aligned to whole multiples of it."""
        proj_shapefile = ogr.Open(self.input_shp)
        if proj_shapefile is None:
            raise Exception(f"Failed to open the projected shapefile at {self.input_shp}")
        proj_layer = proj_shapefile.GetLayer()

        spatial_ref = proj_layer.GetSpatialRef()
        x_min, x_max, y_min, y_max = proj_layer.GetExtent()

        x_min_adj = x_min - (x_min % self.pixel_size)
        x_max_adj = x_max + (self.pixel_size - (x_max % self.pixel_size))
        y_min_adj = y_min - (y_min % self.pixel_size)
        y_max_adj = y_max + (self.pixel_size - (y_max % self.pixel_size))

        x_decimal = (x_max_adj - x_min_adj) / self.pixel_size
        y_decimal = (y_max_adj - y_min_adj) / self.pixel_size
        x_res = int(x_decimal) + (1 if x_decimal - int(x_decimal) > 0.5 else 0)
        y_res = int(y_decimal) + (1 if y_decimal - int(y_decimal) > 0.5 else 0)

        if os.path.exists(self.output_tif):
            os.remove(self.output_tif)

        driver = gdal.GetDriverByName('GTiff')
        raster = driver.Create(self.output_tif, x_res, y_res, 1, gdal.GDT_Byte)
        raster.SetProjection(spatial_ref.ExportToWkt())
        raster.SetGeoTransform((x_min_adj, self.pixel_size, 0, y_max_adj, 0, -self.pixel_size))

        gdal.RasterizeLayer(raster, [1], proj_layer, burn_values=[1],)
        raster = None
        if self.convert_to_pcraster:
            self._convert_to_pcraster()

    def _convert_to_pcraster(self):
        """Write the GeoTIFF output as a PCRaster map of type self.pcraster_type (.tif -> .map)."""
        output_map = self.output_tif.replace('.tif', '.map')
        pcr_type_map = {
            'Scalar': gdal.GDT_Float32,
            'Nominal': gdal.GDT_Int32,
            'Ordinal': gdal.GDT_Int32,
            'Boolean': gdal.GDT_Byte,
            'Ldd': gdal.GDT_Byte
        }
        pcr_gdal_type = pcr_type_map.get(self.pcraster_type, gdal.GDT_Float32)
        gdal.Translate(output_map, self.output_tif, format='PCRaster', outputType=pcr_gdal_type)
        print(f"Converted to PCRaster format: {output_map} as {self.pcraster_type}")

class VectorInfo():
    def __init__(self, inputshp):
        self.inputshp = inputshp

    def _get_utm_zone(self, lon):
        """Calculate UTM zone number based on longitude."""
        return int((lon + 180) / 6) + 1

    def get_utm_epsg_code(self):
        """UTM EPSG code of a WGS84 shapefile: zone of the mean centroid longitude, hemisphere of its latitude."""
        with fiona.open(self.inputshp) as src:
            epsg = crs_epsg(src.crs)
            if epsg != 4326:
                raise ValueError(
                    f"Shapefile must be in WGS84 (EPSG:4326); detected EPSG {epsg}: {self.inputshp}"
                )

            total_lon = 0.0
            total_lat = 0.0
            count = 0
            for feature in src:
                geom = shape(feature['geometry'])
                centroid = geom.centroid
                total_lon += centroid.x
                total_lat += centroid.y
                count += 1
            if count == 0:
                raise ValueError(f"Shapefile has no features: {self.inputshp}")
            central_lon = total_lon / count
            central_lat = total_lat / count

            utm_zone = self._get_utm_zone(central_lon)
            if central_lat >= 0:
                epsg_code = 32600 + utm_zone  # Northern hemisphere
            else:
                epsg_code = 32700 + utm_zone  # Southern hemisphere

            return epsg_code

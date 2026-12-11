"""Raster reprojection and resampling with GDAL."""
from osgeo import gdal
gdal.UseExceptions()


class Rasterinfo():
    def __init__(self, extent):
        self.extent = extent

    def get_extent_from_map(self):
        """(xmin, ymin, xmax, ymax) of the raster self.extent."""
        dataset = gdal.Open(self.extent)
        if dataset is None:
            raise FileNotFoundError(f"Unable to open the file: {self.extent}")
        geotransform = dataset.GetGeoTransform()
        x_min = geotransform[0]
        y_max = geotransform[3]
        x_max = x_min + (dataset.RasterXSize * geotransform[1])
        y_min = y_max + (dataset.RasterYSize * geotransform[5])
        return (x_min, y_min, x_max, y_max)

class Raster2Raster(Rasterinfo):
    def __init__(self, inras, outras, s_srs, t_srs, t_res, resamp_method, extent, **kwargs):
        """extent: (xmin, ymin, xmax, ymax) or the path of a raster with the target extent."""
        super().__init__(extent)
        self.inras = inras
        self.outras = outras
        self.s_srs = s_srs
        self.t_srs = t_srs
        self.t_res = t_res
        self.resamp_method = resamp_method
        self.convert_to_pcraster = kwargs.get('convert_to_pcraster', True)
        self.pcraster_type = kwargs.get('pcraster_type', 'Scalar')
        self.overview_level = kwargs.get('overview_level', 'AUTO')
        self.output_type = kwargs.get('output_type')

    def _convert_to_pcraster(self):
        """Write the GeoTIFF output as a PCRaster map of type self.pcraster_type (.tif -> .map)."""
        output_map = self.outras.replace('.tif', '.map')
        pcr_type_map = {
            'Scalar': gdal.GDT_Float32,
            'Nominal': gdal.GDT_Int32,
            'Boolean': gdal.GDT_Byte,
            'Ldd': gdal.GDT_Byte
        }
        pcr_gdal_type = pcr_type_map.get(self.pcraster_type)
        gdal.Translate(output_map, self.outras, format='PCRaster', outputType=pcr_gdal_type)
        print(f"Converted to PCRaster format: {output_map} as {self.pcraster_type}")

    def reproject(self):
        """Reproject the raster to t_srs."""
        warp_options = {
            'format': 'GTiff',
            'srcSRS': self.s_srs,
            'dstSRS': self.t_srs
        }
        gdal.Warp(self.outras, self.inras, **warp_options)
        print(f'Reprojection to {self.outras}')

    def reproject_resample(self):
        """Reproject and resample to t_res on the extent, then optionally write the PCRaster map."""
        extent = self.get_extent_from_map() if isinstance(self.extent, str) else self.extent
        warp_options = {
            'format': 'GTiff',
            'srcSRS': self.s_srs,
            'dstSRS': self.t_srs,
            'overviewLevel': self.overview_level,
            'outputBounds': extent,
            'xRes': self.t_res,
            'yRes': self.t_res,
            'resampleAlg': self.resamp_method,
            'targetAlignedPixels': True
        }
        if self.output_type is not None:
            warp_options['outputType'] = self.output_type
        gdal.Warp(self.outras, self.inras, **warp_options)
        if self.convert_to_pcraster:
            self._convert_to_pcraster()
        print(f'reprojec_resample to {self.outras}')

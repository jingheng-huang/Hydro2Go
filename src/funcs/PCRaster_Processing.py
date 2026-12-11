"""PCRaster map conversion, LDD repair, sub-basins and map polygonisation."""
import numpy as np
import pcraster as pcr
from osgeo import gdal
import os
import geopandas as gpd
import rasterio
import rasterio.features
import shapely.geometry
gdal.UseExceptions()


class BasinQualityError(ValueError):
    pass


class PCR2PCR():
    def __init__(self, input_map, output_map, out_type, **kwargs):
        """out_type: 'Scalar', 'Nominal', 'Ordinal', 'Boolean' or 'Ldd'; kwargs: input_nodata, output_nodata,
        clone_map and outlet."""
        pcrnames = {
            'Ldd': pcr.Ldd,
            'Scalar': pcr.Scalar,
            'Nominal': pcr.Nominal,
            'Ordinal': pcr.Ordinal,
            'Boolean': pcr.Boolean
        }
        self.input_map = input_map
        self.output_map = output_map
        self.out_type = out_type
        self.pcrnames = pcrnames
        self.input_nodata = kwargs.get('input_nodata')
        self.output_nodata = kwargs.get('output_nodata')
        self.clone_map = kwargs.get('clone_map')
        self.outlet = kwargs.get('outlet')
        if not os.path.exists(self.input_map):
            raise FileNotFoundError(f"Input pcrmap '{self.input_map}' not found.")

    def _save_map(self, pcrmap):
        try:
            pcr.report(pcrmap, self.output_map)
        except Exception as exc:
            raise RuntimeError(f"Failed to save map {self.output_map}: {exc}") from exc

    def _pcr2numpy(self, pcrmap, nodata):
        array = pcr.pcr2numpy(pcrmap, nodata)
        return array

    def _numpy2pcr(self, array, outtype, nodata):
        pcrmap = pcr.numpy2pcr(self.pcrnames[outtype], array, nodata)
        return pcrmap

    def ldd_repair(self):
        """Repaired LDD of the input map."""
        ldd_map = pcr.readmap(self.input_map)
        ldd_map = self._convert_data_type(ldd_map, 255, 'Ldd')
        repaired_ldd_map = pcr.lddrepair(ldd_map)
        ldd_map_out = self._convert_data_type(repaired_ldd_map, 255, 'Ldd')
        self._save_map(ldd_map_out)

    def _convert_data_type(self, pcrmap, nodata, out_type):
        """pcrmap as out_type, passed through numpy with the nodata value."""
        if out_type== 'Scalar':
            converted_map = pcr.scalar(pcrmap)
        elif out_type== 'Nominal':
            converted_map = pcr.nominal(pcrmap)
        elif out_type== 'Ordinal':
            converted_map = pcr.ordinal(pcrmap)
        elif out_type== 'Boolean':
            converted_map = pcr.boolean(pcrmap)
        elif out_type== 'Ldd':
            converted_map = pcr.ldd(pcrmap)
        else:
            raise ValueError(f"Unsupported output type: {out_type}")
        array  = self._pcr2numpy(converted_map, nodata)
        converted_map = self._numpy2pcr(array, out_type, nodata)
        return converted_map


    def clip_by_clone(self):
        """The input map inside the clone (clone = 1), missing value outside."""
        pcr.setclone(self.clone_map)
        input_map = pcr.readmap(self.input_map)
        clonemap = pcr.readmap(self.clone_map)
        clipped_map = pcr.ifthen(clonemap == 1, input_map)
        clipped_map = self._convert_data_type(clipped_map, self.output_nodata, self.out_type)
        self._save_map(clipped_map)


    def get_subbasins(self):
        """Sub-basins of the outlets (self.outlet) on the input LDD."""
        ldd_map = pcr.readmap(self.input_map)
        subbasins = pcr.subcatchment(ldd_map, self.outlet)
        subbasins_out = self._convert_data_type(subbasins, 255, 'Nominal')
        self._save_map(subbasins_out)
        return subbasins_out

    def reclassify_range(self, min_value, max_value, new_value):
        """Cells with min_value <= value <= max_value set to new_value."""
        input_map = pcr.readmap(self.input_map)
        # Integer maps cannot hold NaN: the defined cells are tracked separately.
        valid = pcr.pcr2numpy(pcr.defined(input_map), 0).astype(bool)
        input_array = pcr.pcr2numpy(input_map, 0).astype(np.float64)
        result_array = input_array.copy()
        mask = (input_array >= min_value) & (input_array <= max_value) & valid
        result_array[mask] = new_value
        nodata = self.output_nodata if self.output_nodata is not None else -9999
        result_array[~valid] = nodata
        result_map = self._numpy2pcr(result_array, self.out_type, nodata)
        self._save_map(result_map)
        print(f"Reclassification complete: values from {min_value} to {max_value} "
            f"set to {new_value}, saved as {self.out_type} type to: {self.output_map}")

        return result_map


class Map2Vector:
    def __init__(self, input_map, output_shp, target_crs=None, nodata=None):
        """target_crs: CRS of the shapefile (None = that of the map); nodata: default the map's, else -9999."""
        self.input_map = input_map
        self.output_shp = output_shp
        self.target_crs = target_crs
        self.nodata = nodata
        if not os.path.exists(self.input_map):
            raise FileNotFoundError(f"Input pcrmap '{self.input_map}' not found.")

    def convert_to_polygons(self):
        """Polygons of equal map value (column 'value'), written to output_shp; raises when it cannot be written."""
        with rasterio.open(self.input_map) as src:
            array = src.read(1)
            transform = src.transform
            source_crs = src.crs
            if self.nodata is None:
                self.nodata = src.nodata if src.nodata is not None else -9999
        mask = (array != self.nodata) & (~np.isnan(array))
        shapes = rasterio.features.shapes(array, mask=mask, transform=transform)

        geometries = []
        values = []
        for geom, value in shapes:
            geometries.append(shapely.geometry.shape(geom))
            values.append(value)
        gdf = gpd.GeoDataFrame({'geometry': geometries, 'value': values}, crs=source_crs)

        if self.target_crs and self.target_crs != source_crs:
            try:
                gdf = gdf.to_crs(self.target_crs)
            except Exception as e:
                raise RuntimeError(f"Reprojection of {self.input_map} to {self.target_crs} failed: {e}") from e
            print(f"Reprojected from {source_crs} to {self.target_crs}")

        try:
            gdf.to_file(self.output_shp)
        except Exception as e:
            raise RuntimeError(f"Failed to save shapefile {self.output_shp}: {e}") from e
        print(f"Polygon vector file successfully saved to {self.output_shp}")
        return gdf

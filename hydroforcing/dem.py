"""Elevation products for the model DEM (dem/high_dem) and their download from Earth Engine.

Products are sampled (nearest) on a source-aligned 1 arcsecond grid; boundary routing keeps MERIT.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, asdict
from pathlib import Path
import json
import math
import os
import uuid


@dataclass(frozen=True)
class Product:
    key: str
    label: str
    asset: str
    band: str
    collection: bool
    vertical_datum: str
    citation: str
    grid_offset_arcsec: float = 0.0


PRODUCTS = (
    Product('srtm90', 'SRTM v4.1 · 90 m', '', 'elevation', False, 'EGM96', 'CGIAR-CSI SRTM v4.1'),
    Product('copernicus30', 'Copernicus GLO-30 · 2024_1 · 30 m',
            'COPERNICUS/DEM/GLO30_2024_1', 'DEM', True, 'EGM2008',
            'produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved. '
            'The organisations in charge of the Copernicus programme by law or by delegation do not incur any liability for any use of the Copernicus WorldDEM-30', grid_offset_arcsec=-0.5),
    Product('nasadem30', 'NASADEM · 2000 · 30 m', 'NASA/NASADEM_HGT/001',
            'elevation', False, 'EGM96', 'NASA JPL (2020), NASADEM HGT V001, doi:10.5067/MEaSUREs/NASADEM/NASADEM_HGT.001', grid_offset_arcsec=-0.5),
    Product('alos30', 'ALOS AW3D30 · v4.1 · 30 m', 'JAXA/ALOS/AW3D30/V4_1',
            'DSM', True, 'EGM96', 'ALOS World 3D-30m (AW3D30) v4.1, JAXA'),
)


def resolve(key):
    return next((p for p in PRODUCTS if p.key == key), None)


def grid_bounds(bounds, padding_m, offset_arcsec=0.0):
    """Padded bounds snapped outwards to the source lattice (pixel edges at offset_arcsec)."""
    west, south, east, north = map(float, bounds)
    if not all(math.isfinite(v) for v in bounds) or not (-180 <= west < east <= 180 and -90 < south < north < 90):
        raise ValueError('DEM bounds must be finite, ordered and not cross the antimeridian.')
    dy = padding_m / 110000
    dx = dy / max(.01, math.cos(math.radians(max(abs(south), abs(north)))))
    def snap(value, rounding):
        return (rounding(value*3600-offset_arcsec)+offset_arcsec)/3600
    west, east = snap(west-dx, math.floor), snap(east+dx, math.ceil)
    south, north = snap(south-dy, math.floor), snap(north+dy, math.ceil)
    if west < -180 or east > 180 or south <= -90 or north >= 90:
        raise ValueError('DEM padded bounds cross the antimeridian or a pole.')
    return west, south, east, north


def fetch(key, boundary, output, model_res):
    import ee
    import geopandas as gpd
    import numpy as np
    import rasterio
    from rasterio.features import geometry_mask
    from rasterio.transform import from_origin
    from rasterio.windows import Window, transform as window_transform
    from .gee import initialize, retry, lock, atomic_json, digest, NODATA

    product = resolve(key)
    if product is None or not product.asset:
        raise ValueError(f'Not a cloud DEM: {key}')
    frame = gpd.read_file(boundary).to_crs('EPSG:4326')
    if frame.empty or frame.geometry.is_empty.any() or not frame.geometry.is_valid.all():
        raise ValueError('DEM requires a nonempty valid basin boundary with a CRS.')
    shapes = [g.__geo_interface__ for g in frame.geometry]
    bounds = grid_bounds(frame.total_bounds, max(5000, 4*int(model_res)), product.grid_offset_arcsec)
    west, south, east, north = bounds
    width, height = round((east-west)*3600), round((north-south)*3600)
    if width*height > 500_000_000:
        raise ValueError('Requested 30 m DEM exceeds 500 million pixels; use a smaller basin or SRTM.')
    transform = from_origin(west, north, 1/3600, 1/3600)
    identity = dict(version=2, product=asdict(product), bounds=bounds, width=width, height=height,
                    boundary=digest(shapes), sampling='nearest on source-aligned EPSG:4326 1 arcsecond grid; no vertical datum conversion')
    identity = json.loads(json.dumps(identity))
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    manifest = output.with_suffix('.json')
    with lock(output.with_suffix('.lock')):
        if output.is_file() and manifest.is_file():
            try:
                if json.loads(manifest.read_text()) == identity:
                    with rasterio.open(output) as src:
                        if src.width == width and src.height == height and src.transform == transform and src.tags().get('identity') == digest(identity):
                            print(f'DEM cache: {product.label}: {output}', flush=True)
                            return str(output)
            except (OSError, ValueError, rasterio.errors.RasterioError):
                pass
        initialize()
        region = ee.Geometry.Rectangle(list(bounds), proj='EPSG:4326', geodesic=False)
        if product.collection:
            collection = ee.ImageCollection(product.asset).filterBounds(region).sort('system:index')
            if retry(lambda: collection.size().getInfo()) == 0:
                raise ValueError(f'{product.label}: no tiles cover the basin.')
            image = collection.select(product.band).mosaic()
        else:
            image = ee.Image(product.asset).select(product.band)
        image = image.rename('elevation').toFloat().unmask(NODATA, False)
        tmp = output.with_name(output.name + '.' + uuid.uuid4().hex + '.tmp.tif')
        try:
            with rasterio.open(tmp, 'w', driver='GTiff', width=width, height=height, count=1,
                               dtype='float32', crs='EPSG:4326', transform=transform, nodata=NODATA,
                               tiled=True, compress='deflate', BIGTIFF='IF_SAFER') as dst:
                dst.update_tags(identity=digest(identity), source=product.asset, vertical_datum=product.vertical_datum,
                                citation=product.citation)
                def read_tile(window):
                    affine = window_transform(window, transform)
                    grid = {'dimensions': {'width': int(window.width), 'height': int(window.height)},
                            'crsCode': 'EPSG:4326',
                            'affineTransform': dict(scaleX=affine.a, shearX=0, translateX=affine.c,
                                                    shearY=0, scaleY=affine.e, translateY=affine.f)}
                    raw = retry(lambda: ee.data.computePixels(dict(
                        expression=image, fileFormat='NUMPY_NDARRAY', grid=grid)))
                    return window, affine, raw['elevation'].astype('float32')

                # Four tiles in flight at a time.
                with ThreadPoolExecutor(max_workers=4) as pool:
                    for row in range(0, height, 1024):
                        for start_col in range(0, width, 4096):
                            windows = [Window(col, row, min(1024,width-col), min(1024,height-row))
                                       for col in range(start_col, min(start_col+4096,width), 1024)]
                            for window, affine, values in pool.map(read_tile, windows):
                                h, w = int(window.height), int(window.width)
                                if values.shape != (h,w):
                                    raise ValueError(f'{product.label}: unexpected raster tile dimensions.')
                                missing = ~np.isfinite(values) | (values == NODATA)
                                inside = geometry_mask(shapes, (h,w), affine, invert=True, all_touched=True)
                                if (inside & missing).any():
                                    raise ValueError(f'{product.label}: missing elevation inside the basin; choose another DEM.')
                                values[missing] = NODATA
                                dst.write(values, 1, window=window)
                            print(f'DEM {product.label}: rows {row+1}-{min(row+1024,height)}/{height}, '
                                  f'columns {min(start_col+4096,width)}/{width}', flush=True)
            os.replace(tmp, output)
            atomic_json(manifest, identity)
        finally:
            tmp.unlink(missing_ok=True)
    return str(output)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True)
    parser.add_argument('--boundary', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--model-res', required=True, type=int)
    args = parser.parse_args()
    fetch(args.source, args.boundary, args.output, args.model_res)

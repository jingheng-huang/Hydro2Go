"""SoilGrids 2.0 (Poggio et al. 2021) + Saxton and Rawls (2006): the eight SPHY soil maps of a basin box.

Properties come from the Earth Engine assets projects/soilgrids-isric/<property>_mean on a 1/400 degree
EPSG:4326 grid (nearest). Units (ISRIC): sand, clay g/kg; soc dg/kg (OM = 1.724 SOC, van Bemmelen);
bdod cg/cm3; cfvo cm3/dm3. The pedotransfer functions are applied to the five depths; root zone 0-30 cm
and subsoil 30-100 cm are thickness-weighted means (Ksat: harmonic mean, layers in series). Cells without
SoilGrids values (water, glacier, rock) are filled by inverse-distance interpolation from the surrounding soil
cells (GDAL FillNodata).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import math
import os
import shutil
import time
import uuid

import numpy as np

from . import saxton_rawls

VERSION = 2
ASSET = 'projects/soilgrids-isric/{prop}_mean'
PROPERTIES = ('sand', 'clay', 'soc', 'bdod', 'cfvo')
VAN_BEMMELEN = 1.724
DEPTHS = ((0, 5), (5, 15), (15, 30), (30, 60), (60, 100))
ROOT_ZONE_CM = (0, 30)
SUBSOIL_CM = (30, 100)
RESOLUTION_DEG = 1.0 / 400.0
TILE = 512
NODATA = -9999.0
FILL_SEARCH_PIXELS = 4000  # about 10 degrees: fill every gap of a basin box
# cfg key -> (output file, zone, property)
OUTPUTS = {
    'root_field_file': ('SR2006_theta33kPa_0-30cm.tif', 'root', 'theta_33'),
    'root_sat_file': ('SR2006_thetaS_0-30cm.tif', 'root', 'theta_s'),
    'root_wilt_file': ('SR2006_thetapF3_0-30cm.tif', 'root', 'theta_pf3'),
    'root_dry_file': ('SR2006_theta1500kPa_0-30cm.tif', 'root', 'theta_1500'),
    'root_ksat_file': ('SR2006_Ksat_mmday_0-30cm.tif', 'root', 'ksat'),
    'sub_field_file': ('SR2006_theta33kPa_30-100cm.tif', 'sub', 'theta_33'),
    'sub_sat_file': ('SR2006_thetaS_30-100cm.tif', 'sub', 'theta_s'),
    'sub_ksat_file': ('SR2006_Ksat_mmday_30-100cm.tif', 'sub', 'ksat'),
}
PROVENANCE_NAME = 'soil_source.json'
FILLED_MASK_NAME = 'SoilGrids_filled_mask.tif'  # 1 = filled from the surrounding soil cells, 0 = SoilGrids
GAP_FILLING = ('cells without SoilGrids values (water, mostly glacier and bare rock above about 4500 m) '
               'filled from the nearest valid soil cells (GDAL FillNodata, inverse distance)')


def band_name(prop, depth):
    return f'{prop}_{depth[0]}-{depth[1]}cm_mean'


def to_ptf_inputs(raw):
    """Sand and clay mass fractions, OM [% by weight], bulk density [g/cm3] and gravel volume fraction."""
    sand = raw['sand'] * 1e-3            # g/kg -> fraction
    clay = raw['clay'] * 1e-3            # g/kg -> fraction
    om = raw['soc'] * 1e-2 * VAN_BEMMELEN  # dg/kg -> g/kg (/10) -> % (/10); x 1.724
    bulk_density = raw['bdod'] * 1e-2    # cg/cm3 -> g/cm3
    gravel = raw['cfvo'] * 1e-3          # cm3/dm3 -> fraction
    return sand, clay, om, bulk_density, gravel


def valid_mask(raw):
    """Cells with a usable SoilGrids value of every property (0 sand + 0 clay or 0 bulk density = no soil)."""
    ok = np.ones(np.shape(raw['sand']), dtype=bool)
    for prop in PROPERTIES:
        values = raw[prop]
        ok &= np.isfinite(values) & (values != NODATA) & (values >= 0)
    ok &= (raw['sand'] + raw['clay']) > 0
    ok &= raw['bdod'] > 0
    return ok


def zone_properties(layers, gravel=True):
    """{'root': {...}, 'sub': {...}, 'valid': mask} from the five layers ({prop: array in mapped units})."""
    per_layer = []
    valid = None
    for raw in layers:
        ok = valid_mask(raw)
        valid = ok if valid is None else valid & ok
        clean = {prop: np.where(ok, raw[prop], 0.0) for prop in PROPERTIES}
        clean['sand'] = np.where(ok, clean['sand'], 400.0)  # placeholder loam, masked out afterwards
        clean['clay'] = np.where(ok, clean['clay'], 200.0)
        clean['bdod'] = np.where(ok, clean['bdod'], 140.0)
        sand, clay, om, bulk_density, rv = to_ptf_inputs(clean)
        per_layer.append(saxton_rawls.properties(sand, clay, om, bulk_density, rv if gravel else None))
    result = {'valid': valid}
    for zone, (top, bottom) in (('root', ROOT_ZONE_CM), ('sub', SUBSOIL_CM)):
        weights = saxton_rawls.depth_weights(DEPTHS, top, bottom)
        values = {}
        for key in ('theta_1500', 'theta_pf3', 'theta_33', 'theta_s'):
            values[key] = saxton_rawls.weighted_mean([p[key] for p in per_layer], weights)
        values['ksat'] = saxton_rawls.weighted_harmonic_mean([p['ksat'] for p in per_layer], weights)
        result[zone] = values
    return result


def grid_for(bounds, resolution=RESOLUTION_DEG):
    """Snap (west, south, east, north) outwards to the 1/400 degree lattice."""
    west, south, east, north = map(float, bounds)
    if not all(math.isfinite(v) for v in (west, south, east, north)) or not (west < east and south < north):
        raise ValueError(f'Soil box must be finite and ordered, got {bounds}.')
    west = math.floor(west / resolution) * resolution
    south = math.floor(south / resolution) * resolution
    east = math.ceil(east / resolution) * resolution
    north = math.ceil(north / resolution) * resolution
    width, height = round((east - west) / resolution), round((north - south) / resolution)
    return (round(west, 6), round(south, 6), round(east, 6), round(north, 6)), width, height


def cache_root():
    explicit = os.environ.get('HYDRO2GO_SOIL_CACHE', '').strip()
    if explicit:
        return Path(explicit)
    data_dir = os.environ.get('HYDRO2GO_DATA_DIR', '').strip()
    base = Path(data_dir) if data_dir else Path(__file__).resolve().parents[1] / 'cachefolder'
    return base / 'soilgrids_soil'


def identity_for(bounds, width, height, gravel=True):
    return {
        'version': VERSION, 'ptf_version': saxton_rawls.VERSION, 'product': 'soilgrids_sr2006',
        'assets': [ASSET.format(prop=p) for p in PROPERTIES], 'depths_cm': [list(d) for d in DEPTHS],
        'bounds': list(bounds), 'width': width, 'height': height, 'resolution_deg': RESOLUTION_DEG,
        'gravel_correction': bool(gravel),
    }


def fetch_raw(bounds, width, height, workers=4):
    """{(prop, depth): float32 array} of SoilGrids mapped values on the grid (NODATA where masked)."""
    import ee
    from .gee import retry

    images = [ee.Image(ASSET.format(prop=prop)).select([band_name(prop, d) for d in DEPTHS]) for prop in PROPERTIES]
    image = ee.Image.cat(images).unmask(int(NODATA), False).toInt16()
    west, south, east, north = bounds
    names = [band_name(prop, d) for prop in PROPERTIES for d in DEPTHS]
    out = {name: np.full((height, width), NODATA, dtype='float32') for name in names}

    def read_tile(window):
        row, col, h, w = window
        grid = {'dimensions': {'width': w, 'height': h}, 'crsCode': 'EPSG:4326',
                'affineTransform': dict(scaleX=RESOLUTION_DEG, shearX=0, translateX=west + col * RESOLUTION_DEG,
                                        shearY=0, scaleY=-RESOLUTION_DEG, translateY=north - row * RESOLUTION_DEG)}
        raw = retry(lambda: ee.data.computePixels(dict(expression=image, fileFormat='NUMPY_NDARRAY', grid=grid)))
        return window, raw

    windows = [(row, col, min(TILE, height - row), min(TILE, width - col))
               for row in range(0, height, TILE) for col in range(0, width, TILE)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for done, ((row, col, h, w), raw) in enumerate(pool.map(read_tile, windows), 1):
            for name in names:
                values = np.asarray(raw[name], dtype='float32')
                if values.shape != (h, w):
                    raise ValueError(f'SoilGrids: unexpected tile shape {values.shape} for {name}.')
                out[name][row:row + h, col:col + w] = values
            print(f'SoilGrids tiles {done}/{len(windows)}', flush=True)
    return {(prop, d): out[band_name(prop, d)] for prop in PROPERTIES for d in DEPTHS}


def fill_gaps(values, valid):
    """Fill invalid cells by inverse-distance interpolation (GDAL FillNodata), the rest with the median; returns the array."""
    from rasterio.fill import fillnodata
    filled = fillnodata(np.where(valid, values, NODATA).astype('float32'), mask=valid.astype('uint8'),
                        max_search_distance=FILL_SEARCH_PIXELS, smoothing_iterations=0)
    leftover = ~np.isfinite(filled) | (filled == NODATA)
    if leftover.any():
        filled[leftover] = float(np.median(values[valid]))
    return filled


def build_maps(raw, bounds, width, height, folder, identity, gravel=True):
    """Write the eight GeoTIFFs and soil_source.json into ``folder``; returns {cfg key: path}."""
    import rasterio
    from rasterio.transform import from_origin

    layers = [{prop: raw[(prop, d)].astype('float64') for prop in PROPERTIES} for d in DEPTHS]
    zones = zone_properties(layers, gravel=gravel)
    valid = zones['valid']
    if not valid.any():
        raise ValueError('SoilGrids has no soil values in the model box (water, ice or rock only).')
    transform = from_origin(bounds[0], bounds[3], RESOLUTION_DEG, RESOLUTION_DEG)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    paths = {}
    stats = {}
    for key, (name, zone, prop) in OUTPUTS.items():
        values = fill_gaps(zones[zone][prop].astype('float32'), valid)
        path = folder / name
        with rasterio.open(path, 'w', driver='GTiff', width=width, height=height, count=1, dtype='float32',
                           crs='EPSG:4326', transform=transform, nodata=NODATA, tiled=True,
                           compress='deflate') as dst:
            dst.write(values, 1)
            dst.update_tags(product='SoilGrids 2.0 + Saxton & Rawls (2006)', property=prop,
                            units='mm/day' if prop == 'ksat' else 'm3/m3',
                            depth='0-30 cm' if zone == 'root' else '30-100 cm')
        paths[key] = str(path)
        stats[key] = {'min': float(values.min()), 'mean': float(values.mean()), 'max': float(values.max())}
    with rasterio.open(folder / FILLED_MASK_NAME, 'w', driver='GTiff', width=width, height=height, count=1,
                       dtype='uint8', crs='EPSG:4326', transform=transform, tiled=True, compress='deflate') as dst:
        dst.write((~valid).astype('uint8'), 1)
        dst.update_tags(product='SoilGrids 2.0 gap mask', values='1 = filled from the nearest soil cells, 0 = SoilGrids')
    provenance = provenance_record(identity, paths, filled_fraction=float(1.0 - valid.mean()), stats=stats)
    provenance['filled_mask_file'] = FILLED_MASK_NAME
    (folder / PROVENANCE_NAME).write_text(json.dumps(provenance, indent=2), encoding='utf-8')
    return paths


def provenance_record(identity, paths, filled_fraction=None, stats=None):
    return {
        'soil_source': 'soilgrids_sr2006',
        'pedotransfer': 'Saxton and Rawls (2006), hydroforcing/saxton_rawls.py v%d' % saxton_rawls.VERSION,
        'unit_conversion': {'sand': 'g/kg / 1000', 'clay': 'g/kg / 1000', 'soc': 'dg/kg / 100 = %, OM = 1.724 SOC',
                            'bdod': 'cg/cm3 / 100 = g/cm3', 'cfvo': 'cm3/dm3 / 1000 = volume fraction'},
        'depth_aggregation': 'root zone 0-30 cm, subsoil 30-100 cm; water contents thickness-weighted mean, '
                             'Ksat thickness-weighted harmonic mean of the 0-5/5-15/15-30/30-60/60-100 cm layers',
        'units': {'water_content': 'm3/m3', 'ksat': 'mm/day'},
        'gap_filling': GAP_FILLING, 'filled_fraction': filled_fraction,
        'filled_fraction_scope': 'soil box (model box plus margin), 250 m cells',
        'identity': identity, 'files': {key: os.path.basename(path) for key, path in paths.items()},
        'statistics': stats or {},
    }


def materialize(bounds, root=None, workers=4, gravel=True, initialize=None):
    """({cfg key: path}, provenance path) of the cached soil maps; ``initialize`` logs in to Earth Engine when needed."""
    from .gee import lock, digest
    box, width, height = grid_for(bounds)
    if width * height > 50_000_000:
        raise ValueError('SoilGrids box exceeds 50 million pixels; use a smaller basin.')
    identity = identity_for(box, width, height, gravel=gravel)
    folder = Path(root or cache_root()) / digest(identity)[:24]
    provenance = folder / PROVENANCE_NAME
    with lock(str(folder) + '.lock'):
        try:
            record = json.loads(provenance.read_text(encoding='utf-8'))
            paths = {key: str(folder / name) for key, name in record['files'].items()}
            if record['identity'] == identity and set(paths) == set(OUTPUTS) and all(
                    os.path.isfile(p) for p in [*paths.values(), str(folder / record['filled_mask_file'])]):
                print(f'SoilGrids soil cache: {folder}', flush=True)
                return paths, str(provenance)
        except (OSError, ValueError, KeyError, TypeError):
            pass
        started = time.time()
        if initialize is not None:
            initialize()
        raw = fetch_raw(box, width, height, workers=workers)
        tmp = folder.with_name(folder.name + '.' + uuid.uuid4().hex + '.tmp')
        try:
            build_maps(raw, box, width, height, tmp, identity, gravel=gravel)
            if folder.exists():
                shutil.rmtree(folder)
            os.replace(tmp, folder)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        print(f'SoilGrids + Saxton & Rawls soil maps written in {time.time() - started:.0f} s: {folder}', flush=True)
    record = json.loads(provenance.read_text(encoding='utf-8'))
    return {key: str(folder / name) for key, name in record['files'].items()}, str(provenance)

"""Local network bundles (clone, LDD, station, boundary) of a single-outlet basin: export, validation, import.

Version 1 holds exact native basin masks; version 2 keeps a user or native-MERIT polygon with fractional edge
coverage and synthetic routing. Validation checks internal consistency, not geographic accuracy.
"""
import hashlib
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.features import shapes
from shapely.geometry import shape
from shapely.ops import unary_union
from ._vendor import pyflwdir

POLYGON_ROUTING_METHODS = {'user_boundary_constrained_routing_v1',
                         'native_merit_boundary_constrained_routing_v1'}

FILES = {'clone.map', 'ldd.map', 'station.map', 'boundary.gpkg',
         'clone.map.aux.xml', 'ldd.map.aux.xml', 'station.map.aux.xml'}


def load_local_network_bundle(directory):
    root = Path(directory).resolve()
    manifest_path = root / 'manifest.json'
    raw = manifest_path.read_bytes()
    meta = json.loads(raw)
    if type(meta.get('version')) is not int or meta['version'] not in (1, 2):
        raise ValueError('Unsupported local-network bundle version.')
    if set(meta.get('files', {})) != FILES:
        raise ValueError('Bundle must contain exactly clone, LDD, station and boundary files.')
    for name, expected in meta['files'].items():
        path = root / name
        if not path.is_file() or path.resolve().parent != root:
            raise ValueError('Missing or external bundle file: ' + name)
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError('Bundle hash mismatch: ' + name)
    import pcraster as pcr
    expected_types = {'clone.map': pcr.Boolean, 'ldd.map': pcr.Ldd, 'station.map': pcr.Nominal}
    arrays = {}
    grid = None
    for name in ['clone.map', 'ldd.map', 'station.map']:
        with rasterio.open(root / name) as src:
            signature = (src.crs, src.transform, src.shape)
            if grid is None:
                grid = signature
            if signature != grid or src.count != 1:
                raise ValueError('Bundle raster grids differ: ' + name)
            expected_scale = {'clone.map': 'VS_BOOLEAN', 'ldd.map': 'VS_LDD',
                              'station.map': 'VS_NOMINAL'}[name]
            if src.driver != 'PCRaster' or src.tags().get('PCRASTER_VALUESCALE') != expected_scale:
                raise ValueError('Bundle requires the matching PCRaster value type: ' + name)
            if pcr.readmap(str(root / name)).dataType() != expected_types[name]:
                raise ValueError('Bundle requires the matching PCRaster value type: ' + name)
            arrays[name] = src.read(1, masked=True)
    crs, transform, dimensions = grid
    if crs is None or not crs.is_projected or crs.linear_units != 'metre':
        raise ValueError('Bundle needs a projected metre CRS.')
    if (transform.b != 0 or transform.d != 0 or transform.a <= 0
            or transform.e != -transform.a):
        raise ValueError('Bundle needs a north-up square grid.')
    clone = arrays['clone.map']
    valid = ~np.ma.getmaskarray(clone)
    if not valid.any() or np.any(clone.data[valid] != 1):
        raise ValueError('Clone must contain ones and missing values only.')
    ldd = arrays['ldd.map']
    if not np.array_equal(~np.ma.getmaskarray(ldd), valid):
        raise ValueError('LDD support differs from clone.')
    if not np.isin(ldd.data[valid], np.arange(1, 10)).all():
        raise ValueError('Invalid LDD direction code.')
    station = arrays['station.map'].filled(0)
    if np.count_nonzero(station) != 1 or station.max() != 1:
        raise ValueError('Exactly one station with identifier1 is required.')
    outlet = int(np.flatnonzero(station)[0])
    if not valid.ravel()[outlet] or ldd.data.ravel()[outlet] != 5:
        raise ValueError('Station must be the basin outlet pit.')
    directions = ldd.filled(255).astype('uint8')
    flow = pyflwdir.from_array(directions, ftype='ldd', transform=transform, latlon=False)
    if not flow.isvalid or len(flow.idxs_pit) != 1:
        raise ValueError('Bundle network has cycles or multiple exits.')
    if not np.array_equal(flow.basins(idxs=[outlet]) > 0, valid):
        raise ValueError('Station catchment does not reproduce clone.')
    boundary = gpd.read_file(root / 'boundary.gpkg')
    if boundary.crs is None or len(boundary) != 1:
        raise ValueError('Exactly one georeferenced boundary feature is required.')
    geom = boundary.to_crs(crs).geometry.iloc[0]
    if geom is None or geom.is_empty or not geom.is_valid or geom.geom_type not in {'Polygon', 'MultiPolygon'}:
        raise ValueError('Invalid basin polygon.')
    pixels = unary_union([shape(g) for g, value in shapes(valid.astype('uint8'), mask=valid, transform=transform) if value])
    if meta['version'] == 1:
        if geom.symmetric_difference(pixels).area > max(1e-4, geom.area * 1e-8):
            raise ValueError('Version1 requires exact native-grid polygon coverage.')
    else:
        if meta.get('delineation', {}).get('method') not in POLYGON_ROUTING_METHODS:
            raise ValueError('Version2 requires explicitly polygon-constrained routing.')
        from .ihu_routing import coverage_fraction
        fraction = coverage_fraction(geom, dimensions, transform)
        # Bridge cells (no polygon overlap) only connect detached polygon parts to the outlet.
        bridge = np.zeros(dimensions, dtype=bool)
        for row, col in meta['delineation'].get('bridge_cells', []):
            bridge[row, col] = True
        if (np.any(bridge & (fraction > 0)) or not np.array_equal((fraction > 0) | bridge, valid)
                or geom.difference(pixels).area > max(1e-4, geom.area * 1e-8)):
            raise ValueError('User boundary coverage does not match the supplied network grid.')
    return dict(root=str(root), manifest=meta, identity=hashlib.sha256(raw).hexdigest(),
                crs=crs, transform=transform, shape=dimensions, resolution=transform.a,
                clone=valid, ldd=directions, station=station, polygon=geom)


def bridge_cells(quality_path):
    """[(row, col)] bridge cells of an imported version-2 bundle ([] otherwise)."""
    path = Path(quality_path)
    if not path.is_file():
        return []
    quality = json.loads(path.read_text(encoding='utf-8'))
    if quality.get('method') != 'local_network_bundle':
        return []
    cells = ((quality.get('provenance') or {}).get('delineation') or {}).get('bridge_cells', [])
    return [(int(row), int(col)) for row, col in cells]


def begin_from_bundle(owner, directory):
    """Install a validated local network as the routing grid of the model (clone, LDD, stations)."""
    import pcraster as pcr
    from . import PCRaster_Processing, Raster_Processing
    bundle = load_local_network_bundle(directory)
    if float(owner.model_res) != bundle['resolution']:
        raise ValueError('Local bundle grid must match model_res; implicit resampling is forbidden.')
    paths = owner._ensure_list(owner.main_and_subbasin_shps)
    if len(paths) != 1:
        raise ValueError('Local bundle import currently requires one independent basin.')
    supplied = gpd.read_file(paths[0]).to_crs(bundle['crs'])
    geom = supplied.geometry.unary_union
    if geom.symmetric_difference(bundle['polygon']).area > max(1e-4, geom.area * 1e-8):
        raise ValueError('Configured basin differs from local bundle boundary.')
    requested_outlets = getattr(owner, 'flow_outlets', None)
    if requested_outlets:
        from pyproj import Transformer
        if len(requested_outlets) != 1:
            raise ValueError('Local bundle requires exactly one configured outlet.')
        x, y = Transformer.from_crs(4326, bundle['crs'], always_xy=True).transform(*requested_outlets[0])
        row, col = np.argwhere(bundle['station'] == 1)[0]
        sx, sy = bundle['transform'] * (float(col) + .5, float(row) + .5)
        if not np.isfinite([x, y]).all() or np.hypot(x-sx, y-sy) > .01:
            raise ValueError('Configured outlet differs from local bundle station.')
    owner.projection = bundle['crs'].to_epsg()
    if owner.projection is None:
        raise ValueError('Local bundle import requires an EPSG projection.')
    owner.local_network_identity = bundle['identity']
    owner.local_network_mode = True
    owner.clone_cover_polygon_enabled = False
    owner.mainbasin_shp = paths[0]
    owner._remove_stage_manifest('begin')
    owner._mark('rebuilt', 'validated local network import')
    folder = Path(owner.model_input_folder)
    temp = Path(owner.temp_folder)
    pcr.setclone(*bundle['shape'], bundle['resolution'], bundle['transform'].c, bundle['transform'].f)
    fields = {'clone.map': pcr.numpy2pcr(pcr.Boolean, bundle['clone'].astype('uint8'), 0),
              'ldd.map': pcr.numpy2pcr(pcr.Ldd, bundle['ldd'], 255),
              'station.map': pcr.numpy2pcr(pcr.Nominal, bundle['station'].astype('int32'), 0)}
    fields['sub_basins.map'] = pcr.catchment(fields['ldd.map'], fields['station.map'])
    for name, field in fields.items():
        for target in [folder / name, temp / name]:
            pcr.report(field, str(target)); owner._set_projection(str(target))
    pcr.report(fields['ldd.map'], str(temp / 'box_ldd_repair.map'))
    owner._set_projection(str(temp / 'box_ldd_repair.map'))
    owner.clonemap_file = str(folder / 'clone.map')
    owner.box_clonemap_file = str(folder / 'box_clone.map')
    owner._write_box_clone(owner.clonemap_file, owner.box_clonemap_file)
    owner._set_projection(owner.box_clonemap_file)
    for stem, target_crs in [('box_clone', None), ('box_clone84', 'EPSG:4326')]:
        owner._clear_stage_outputs([str(folder / (stem + ext)) for ext in ['.shp','.shx','.dbf','.prj','.cpg']])
        PCRaster_Processing.Map2Vector(owner.box_clonemap_file, str(folder / (stem+'.shp')), target_crs=target_crs).convert_to_polygons()
    owner.box_clone_shp = str(folder / 'box_clone.shp')
    owner.box_clone84_shp = str(folder / 'box_clone84.shp')
    owner.clonemap84_file = str(folder / 'clone84.tif')
    Raster_Processing.Raster2Raster(owner.clonemap_file, owner.clonemap84_file, f'EPSG:{owner.projection}', 'EPSG:4326', None, None, None).reproject()
    quality = dict(method='local_network_bundle', geographic_validation='not_independently_verified',
                   bundle_identity=bundle['identity'], native_grid_exact=bundle['manifest']['version'] == 1,
                   boundary_polygon_preserved=True,
                   routing_interpretation=bundle['manifest']['delineation'].get('interpretation', 'original_local_dem_network'),
                   model_resolution_m=bundle['resolution'], provenance=bundle['manifest'])
    (folder / 'flow_direction_quality.json').write_text(json.dumps(quality, indent=2))
    owner._write_stage_manifest('begin', owner._begin_manifest())


def export_local_network_bundle(result, directory, *, provenance):
    """Publish a new validated native bundle from the accepted delineation result.

    Existing directories are never overwritten. A failed validation leaves no
    published bundle. Source provenance is caller supplied, not independently verified.
    """
    import tempfile
    import shutil
    import pcraster as pcr
    from osgeo import gdal
    if result.network is None:
        raise ValueError('Delineation must retain its accepted network before export.')
    if not isinstance(provenance, dict) or not provenance:
        raise ValueError('Local network export requires nonempty source provenance.')
    destination = Path(directory).absolute()
    if destination.exists():
        raise FileExistsError('Local bundle destination already exists: ' + str(destination))
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix='.local-network-', dir=destination.parent))
    try:
        network = result.network
        tr = network['transform']
        pcr.setclone(*network['clone'].shape, tr.a, tr.c, tr.f)
        for name, kind, array, mv in [
                ('clone.map', pcr.Boolean, network['clone'].astype('uint8'), 0),
                ('ldd.map', pcr.Ldd, network['ldd'], 255),
                ('station.map', pcr.Nominal, network['station'].astype('int32'), 0)]:
            path = staging / name
            pcr.report(pcr.numpy2pcr(kind, np.ascontiguousarray(array), mv), str(path))
            ds = gdal.Open(str(path), gdal.GA_Update)
            ds.SetProjection(rasterio.crs.CRS.from_user_input(network['crs']).to_wkt())
            ds = None
        gpd.GeoDataFrame(geometry=[result.geometry], crs=4326).to_file(staging / 'boundary.gpkg', driver='GPKG')
        version = 2 if result.diagnostics.get('method') in POLYGON_ROUTING_METHODS else 1
        manifest = dict(version=version, geographic_validation='not_independently_verified',
                        provenance=provenance, delineation=result.diagnostics,
                        files={name: hashlib.sha256((staging / name).read_bytes()).hexdigest() for name in sorted(FILES)})
        (staging / 'manifest.json').write_text(json.dumps(manifest, indent=2, allow_nan=False), encoding='utf-8')
        load_local_network_bundle(staging)
        if destination.exists():
            raise FileExistsError('Local bundle destination appeared during export.')
        staging.rename(destination)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return load_local_network_bundle(destination)

"""Local DEM catchments on a projected grid, accepted when two growing windows give the same cells."""
from dataclasses import dataclass
from pathlib import Path
import sys

import geopandas as gpd
import numpy as np
from affine import Affine
from osgeo import gdal
from pyproj import Transformer
from rasterio.features import shapes, rasterize
from shapely.geometry import shape, box
from shapely.ops import unary_union


@dataclass
class LocalCatchment:
    geometry: object
    longitude: float
    latitude: float
    diagnostics: dict
    network: object = None


class LocalDelineationError(ValueError):
    def __init__(self, message, diagnostics=None):
        super().__init__(message)
        self.diagnostics = diagnostics or {}



def outlet_context(flow, area, distance, valid, outlet, transform, inverse,
                   snap_radius):
    """Diagnostics of the largest outlet within twice the snap radius; the selected outlet stays."""
    radius = 2 * snap_radius
    ids = np.flatnonzero(valid & (distance <= radius))
    if not ids.size:
        return None
    order = np.lexsort((ids, distance.ravel()[ids], -area.ravel()[ids]))
    candidate = int(ids[order[0]])

    def downstream_path(index):
        path = set()
        while 0 <= index < flow.size and index not in path:
            path.add(index)
            index = int(flow.idxs_ds[index])
        return path

    selected_path = downstream_path(outlet)
    nearest = int(ids[np.lexsort((ids, distance.ravel()[ids]))[0]])
    nearest_path = downstream_path(nearest)
    nearest_relation = ('same_cell' if nearest == outlet else
                        'selected_downstream' if outlet in nearest_path else
                        'selected_upstream' if nearest in selected_path else
                        'different_branches' if selected_path & nearest_path else
                        'separate_drainage')
    nr, nc = divmod(nearest, area.shape[1])
    nx, ny = transform * (nc + .5, nr + .5)
    nearest_lon, nearest_lat = inverse.transform(nx, ny)
    candidate_path = downstream_path(candidate)
    relation = ('same_cell' if candidate == outlet else
                'downstream' if candidate in selected_path else
                'upstream' if outlet in candidate_path else
                'different_branches' if selected_path & candidate_path else
                'separate_drainage')
    row, col = divmod(candidate, area.shape[1])
    x, y = transform * (col + .5, row + .5)
    lon, lat = inverse.transform(x, y)
    mask = flow.basins(idxs=[candidate]) > 0
    from scipy.ndimage import binary_dilation
    incomplete = bool(mask[0].any() or mask[-1].any() or mask[:, 0].any()
                      or mask[:, -1].any()
                      or (binary_dilation(mask, structure=np.ones((3, 3))) & ~valid).any())
    nearest_mask = flow.basins(idxs=[nearest]) > 0
    nearest_incomplete = bool(
        nearest_mask[0].any() or nearest_mask[-1].any()
        or nearest_mask[:, 0].any() or nearest_mask[:, -1].any()
        or (binary_dilation(nearest_mask, structure=np.ones((3, 3))) & ~valid).any())
    return dict(search_radius_m=radius, candidate_outlet=[lon, lat],
                candidate_distance_m=float(distance[row, col]),
                candidate_area_km2=float(area[row, col] / 1e6),
                area_ratio=float(area[row, col] / area.ravel()[outlet]),
                relation_to_selected=relation, candidate_incomplete=incomplete,
                automatically_applied=False,
                input_nearest_cell=dict(
                    outlet=[nearest_lon, nearest_lat],
                    distance_m=float(distance.ravel()[nearest]),
                    area_km2=float(area.ravel()[nearest] / 1e6),
                    incomplete=nearest_incomplete,
                    relation_to_selected=nearest_relation,
                    interpretation='nearest_valid_cell_not_observed_channel'))


def delineate_local_dem(dem_path, longitude, latitude, *, resolution=90.,
                        snap_radius=180., radii=None,
                        target_glacier_geometry=None, target_min_fraction=None,
                        required_upstream_points=None, excluded_upstream_points=None,
                        upstream_point_snap_radius=None, retain_network=False):
    """Local DEM catchment; a basin clipped by the default windows (to 32 km) is retried with 48/64 km
    windows (at most 4 million cells), then 80/96 km (5 million). Explicit radii disable the retries."""
    defaults = (4000., 8000., 16000., 24000., 32000.)
    settings = dict(resolution=resolution, snap_radius=snap_radius,
                    target_glacier_geometry=target_glacier_geometry,
                    target_min_fraction=target_min_fraction,
                    required_upstream_points=required_upstream_points,
                    excluded_upstream_points=excluded_upstream_points,
                    upstream_point_snap_radius=upstream_point_snap_radius,
                    retain_network=retain_network)
    try:
        return _delineate_local_dem(dem_path, longitude, latitude,
                                   radii=defaults if radii is None else radii, **settings)
    except LocalDelineationError as exc:
        attempts = exc.diagnostics.get('attempts', [])
        # No retry for explicit radii, unmet constraints, missing data or grids too large for memory.
        if (radii is not None or not attempts or 'cells' not in attempts[-1]
                or attempts[-1].get('touches_nodata', False)
                or not any(a.get('touches_edge', False) for a in attempts)
                or (np.ceil(128000. / resolution) + 2) ** 2 > 4_000_000):
            raise
        extension = dict(initial_attempts=attempts,
                         radii_m=[*defaults, 48000., 64000.],
                         reason='Default window limit reached; outlet search unchanged.',
                         projected_cell_limit=4_000_000)
    try:
        result = _delineate_local_dem(dem_path, longitude, latitude,
                                     radii=extension['radii_m'], **settings)
    except LocalDelineationError as exc:
        exc.diagnostics['window_extension'] = extension
        attempts = exc.diagnostics.get('attempts', [])
        # Second tier for long catchments clipped at 64 km.
        if (not attempts or 'cells' not in attempts[-1]
                or attempts[-1].get('touches_nodata', False)
                or not any(a.get('touches_edge', False) for a in attempts)
                or (np.ceil(192000. / resolution) + 2) ** 2 > 5_000_000):
            raise
        extended = dict(initial_attempts=extension['initial_attempts'],
                        previous_extension=extension, previous_attempts=attempts,
                        radii_m=[*extension['radii_m'], 80000., 96000.],
                        reason='64km window limit reached; outlet search unchanged.',
                        projected_cell_limit=5_000_000)
    else:
        result.diagnostics['window_extension'] = extension
        return result
    try:
        result = _delineate_local_dem(dem_path, longitude, latitude,
                                     radii=extended['radii_m'], **settings)
    except LocalDelineationError as exc:
        exc.diagnostics['window_extension'] = extended
        raise
    extension = extended
    result.diagnostics['window_extension'] = extension
    return result


def _delineate_local_dem(dem_path, longitude, latitude, *, resolution=90.,
                        snap_radius=180., radii=(4000., 8000., 16000., 24000., 32000.),
                        target_glacier_geometry=None, target_min_fraction=None,
                        required_upstream_points=None, excluded_upstream_points=None,
                        upstream_point_snap_radius=None, retain_network=False):
    """Catchment that is complete and has the same cells in two successive windows.

    Default: the outlet is the cell of largest upstream area within snap_radius [m]. Glacier-target
    mode: the nearest ice-free cell that drains at least target_min_fraction of the glacier. Point
    mode: the nearest cell downstream of every required and no excluded upstream point (WGS84 pairs).
    """
    src_root = str(Path(__file__).resolve().parents[2] / 'src')
    if src_root not in sys.path:
        sys.path.insert(0, src_root)
    from funcs._vendor import pyflwdir
    if not (-180 <= longitude <= 180 and -80 < latitude < 84):
        raise LocalDelineationError('Local DEM delineation requires a valid UTM outlet.')
    if not np.isfinite(resolution) or resolution <= 0 or not np.isfinite(snap_radius) or snap_radius < 0:
        raise ValueError('Finite positive resolution and finite nonnegative snap radius required.')
    radii = np.asarray(radii, dtype=float)
    if (radii.ndim != 1 or radii.size < 2 or not np.isfinite(radii).all()
            or (radii <= 0).any() or (np.diff(radii) < resolution).any()):
        raise ValueError('At least two finite positive window radii, expanding by at least one pixel, required.')
    if (radii <= snap_radius).any():
        raise ValueError('Every DEM window must contain the complete outlet search radius.')
    if (target_glacier_geometry is None) != (target_min_fraction is None):
        raise ValueError('Glacier-target mode requires both geometry and minimum fraction.')
    if target_min_fraction is not None and not (0 < target_min_fraction <= 1):
        raise ValueError('Target glacier fraction must be in (0, 1].')
    point_mode = any(value is not None for value in (
        required_upstream_points, excluded_upstream_points, upstream_point_snap_radius))
    required_geo = excluded_geo = None
    if point_mode:
        if target_glacier_geometry is not None:
            raise ValueError('Upstream point constraints and glacier-target mode are independent; do not combine them.')
        if (upstream_point_snap_radius is None or not np.isfinite(upstream_point_snap_radius)
                or upstream_point_snap_radius <= 0):
            raise ValueError('Upstream point constraints require an explicit positive point snap radius.')
        def geographic_points(values, required):
            points = np.asarray([] if values is None else values, dtype=float)
            if not required and not points.size:
                return np.empty((0, 2))
            if (points.ndim != 2 or points.shape[1] != 2 or not len(points)
                    or not np.isfinite(points).all()
                    or (np.abs(points[:, 0]) > 180).any()
                    or (points[:, 1] <= -80).any() or (points[:, 1] >= 84).any()):
                raise ValueError('Upstream points require valid WGS84 lon/lat pairs and at least one required point.')
            return points
        required_geo = geographic_points(required_upstream_points, True)
        excluded_geo = geographic_points(excluded_upstream_points, False)
    epsg = (32600 if latitude >= 0 else 32700) + min(60, int((longitude + 180) // 6) + 1)
    forward = Transformer.from_crs(4326, epsg, always_xy=True)
    inverse = Transformer.from_crs(epsg, 4326, always_xy=True)
    ox, oy = forward.transform(longitude, latitude)
    required_xy = excluded_xy = None
    if point_mode:
        required_xy = np.asarray([forward.transform(float(lon), float(lat))
                                  for lon, lat in required_geo])
        excluded_xy = np.asarray([forward.transform(float(lon), float(lat))
                                  for lon, lat in excluded_geo]).reshape(-1, 2)
    target = None
    if target_glacier_geometry is not None:
        if (target_glacier_geometry.is_empty or not target_glacier_geometry.is_valid
                or target_glacier_geometry.geom_type not in ('Polygon', 'MultiPolygon')):
            raise ValueError('Target glacier must be a valid nonempty polygon.')
        target = gpd.GeoSeries([target_glacier_geometry], crs=4326).to_crs(epsg).iloc[0]
        if target.area <= 0 or not np.isfinite(target.area):
            raise ValueError('Target glacier has no finite positive area.')
    previous = None
    previous_seed_signature = None
    attempts = []
    # Warp once to the largest window: every window then reads the same resampled elevations.
    max_radius = float(radii[-1])
    grid_left = np.floor((ox-max_radius)/resolution)*resolution
    grid_right = np.ceil((ox+max_radius)/resolution)*resolution
    grid_bottom = np.floor((oy-max_radius)/resolution)*resolution
    grid_top = np.ceil((oy+max_radius)/resolution)*resolution
    ds = gdal.Warp('', str(dem_path), format='MEM', dstSRS=f'EPSG:{epsg}',
                   outputBounds=(grid_left,grid_bottom,grid_right,grid_top),
                   xRes=resolution, yRes=resolution, resampleAlg='bilinear',
                   outputType=gdal.GDT_Float32, dstNodata=-9999,
                   overviewLevel='NONE', errorThreshold=0)
    if ds is None:
        raise LocalDelineationError('Cannot read the DEM around the outlet.')
    elevation = ds.ReadAsArray()
    ds = None
    for radius in radii:
        left = np.floor((ox-radius)/resolution)*resolution
        right = np.ceil((ox+radius)/resolution)*resolution
        bottom = np.floor((oy-radius)/resolution)*resolution
        top = np.ceil((oy+radius)/resolution)*resolution
        col0 = int(round((left-grid_left)/resolution))
        row0 = int(round((grid_top-top)/resolution))
        width = int(round((right-left)/resolution))
        height = int(round((top-bottom)/resolution))
        dem = elevation[row0:row0+height, col0:col0+width].copy()
        tr = Affine(resolution,0,left,0,-resolution,top)
        valid = np.isfinite(dem) & (dem != -9999)
        dem[~valid] = -9999
        rows, cols = np.indices(dem.shape)
        distance = np.hypot(left+(cols+.5)*resolution-ox, top-(rows+.5)*resolution-oy)
        search = valid & (distance <= snap_radius)
        if not search.any():
            raise LocalDelineationError('No valid DEM cell within the outlet snap radius.')
        # Priority-flood fill (pyflwdir defaults); the filled surface is kept for the diagnostics.
        from funcs._vendor.pyflwdir.dem import fill_depressions
        filled, d8 = fill_depressions(dem, nodata=-9999, max_depth=-1., outlets='edge')
        flow = pyflwdir.from_array(d8, ftype='d8', check_ftype=False,
                                  transform=tr, latlon=False)
        area = flow.upstream_area(unit='m2')
        # Deterministic tie-breaking: nearer pixel, then row-major order.
        ids = np.flatnonzero(search)
        target_fraction = None
        point_constraints = None
        seed_signature = None
        if point_mode:
            from delineator.upstream_constraints import constrain_outlets, PointConstraintUnavailable
            try:
                ids, point_constraints = constrain_outlets(
                    flow, valid, tr, ids, required_xy, excluded_xy, upstream_point_snap_radius)
            except PointConstraintUnavailable as exc:
                attempts.append(dict(radius_m=radius, reason=str(exc)))
                previous = previous_seed_signature = None
                continue
            seed_signature = tuple((seed['role'], seed['point_index'], *seed['snapped_xy'])
                                   for seed in point_constraints['seeds'])
            order = np.lexsort((ids, -area.ravel()[ids], distance.ravel()[ids]))
        elif target is not None:
            # Exact overlap area per cell, so a glacier smaller than a cell is not lost.
            weights = np.zeros(dem.shape, dtype='float64')
            touched = rasterize([(target, 1)], out_shape=dem.shape,
                                transform=tr, all_touched=True).astype(bool)
            for r, c in np.argwhere(touched & valid):
                x, y = tr * (int(c), int(r))
                weights[r, c] = target.intersection(
                    box(x, y-resolution, x+resolution, y)).area
            if abs(weights.sum() - target.area) > max(1e-3, target.area * 1e-8):
                attempts.append(dict(radius_m=radius, reason='Target glacier is clipped or has missing DEM.'))
                previous = None
                continue
            target_fraction = flow.accuflux(weights) / target.area
            ids = np.flatnonzero(search & (weights == 0)
                                 & (target_fraction >= target_min_fraction - 1e-12))
            if not ids.size:
                ice_free_search = search & (weights == 0)
                attempts.append(dict(
                    radius_m=radius,
                    reason='No ice-free outlet meets target fraction within distance cap.',
                    required_target_fraction=float(target_min_fraction),
                    maximum_fraction_within_cap=(float(target_fraction[ice_free_search].max())
                                                 if ice_free_search.any() else None),
                    ice_free_candidate_cells=int(ice_free_search.sum())))
                previous = None
                continue
            order = np.lexsort((ids, area.ravel()[ids], distance.ravel()[ids]))
        else:
            order = np.lexsort((ids, distance.ravel()[ids], -area.ravel()[ids]))
        outlet = int(ids[order[0]])
        mask = flow.basins(idxs=[outlet]) > 0
        touches_edge = bool(mask[0].any() or mask[-1].any() or mask[:,0].any() or mask[:,-1].any())
        from scipy.ndimage import binary_dilation
        touches_nodata = bool((binary_dilation(mask, structure=np.ones((3,3))) & ~valid).any())
        row, col = divmod(outlet, dem.shape[1])
        sx, sy = tr * (col+.5,row+.5)
        # Grid coordinates, invariant to the crop window's dimensions/origin.
        rr, cc = np.nonzero(mask)
        keys = frozenset(zip((np.rint(left/resolution).astype(int)+cc).tolist(),
                             (np.rint(top/resolution).astype(int)-rr-1).tolist()))
        attempts.append(dict(radius_m=radius, cells=int(mask.sum()), touches_edge=touches_edge,
                             touches_nodata=touches_nodata, snap_distance_m=float(distance[row,col])))
        if point_mode:
            attempts[-1].update(upstream_point_seeds=point_constraints['seeds'],
                                upstream_point_seeds_match_previous=seed_signature == previous_seed_signature)
        if (not touches_edge and not touches_nodata and keys == previous
                and seed_signature == previous_seed_signature):
            polygons = [shape(geom) for geom,value in shapes(mask.astype('uint8'), mask=mask, transform=tr) if value==1]
            geom = unary_union(polygons)
            if geom.is_empty or not geom.is_valid:
                raise LocalDelineationError('Invalid local catchment geometry.')
            lon, lat = inverse.transform(sx,sy)
            geographic = gpd.GeoSeries([geom],crs=epsg).to_crs(4326).iloc[0]
            if point_constraints is not None:
                # Input and snapped points in WGS84 for the boundary review.
                point_constraints = dict(point_constraints, seeds=[dict(
                    seed,
                    input_wgs84=list(inverse.transform(*seed['input_xy'])),
                    snapped_wgs84=list(inverse.transform(*seed['snapped_xy'])))
                    for seed in point_constraints['seeds']])
            context = outlet_context(flow, area, distance, valid, outlet, tr,
                                     inverse, snap_radius)
            from delineator.conditioning_diagnostics import conditioning_summary
            conditioning = conditioning_summary(flow, dem, filled, mask, resolution**2)
            sensitivity = None
            if target_fraction is not None:
                from delineator.target_sensitivity import coverage_sensitivity
                sensitivity = coverage_sensitivity(
                    flow, area, distance, valid, search & (weights == 0),
                    target_fraction, target_min_fraction, outlet, tr, inverse)
            network = None
            if retain_network:
                r0, r1 = int(rr.min()), int(rr.max()) + 1
                c0, c1 = int(cc.min()), int(cc.max()) + 1
                ldd = flow.to_array('ldd')
                ldd[~mask] = 255
                ldd.ravel()[outlet] = 5
                station = np.zeros(mask.shape, dtype='int32')
                station.ravel()[outlet] = 1
                network = dict(ldd=ldd[r0:r1,c0:c1].copy(),
                    clone=mask[r0:r1,c0:c1].copy(), station=station[r0:r1,c0:c1].copy(),
                    transform=tr * Affine.translation(c0,r0), crs=f'EPSG:{epsg}')
            return LocalCatchment(geographic,lon,lat,dict(method='local_dem',resolution_m=resolution,
                    crs=f'EPSG:{epsg}',area_km2=geom.area/1e6,snap_distance_m=float(distance[row,col]),
                    input_outlet=[longitude,latitude],snapped_outlet=[lon,lat],window_stable=True,
                    elevation_sampling='single_projected_grid',
                    projected_grid_radius_m=max_radius,
                    outlet_selection=('nearest_target_glacier_contribution' if target is not None
                                      else 'required_and_excluded_upstream_points' if point_mode
                                      else 'maximum_upstream_area'),
                    input_point_role=('search_anchor' if target is not None or point_mode else 'outlet'),
                    upstream_point_constraints=(dict(
                        required_wgs84=required_geo.tolist(), excluded_wgs84=excluded_geo.tolist(),
                        snapped_points_stable=True, **point_constraints) if point_mode else None),
                    target_min_fraction=target_min_fraction,
                    target_coverage_sensitivity=sensitivity,
                    target_glacier_fraction=(float(target_fraction.ravel()[outlet])
                                             if target_fraction is not None else None),
                    geographic_validation='not_independently_verified',
                    outlet_context=context, conditioning=conditioning, attempts=attempts), network=network)
        previous = keys if not touches_edge and not touches_nodata else None
        previous_seed_signature = seed_signature if previous is not None else None
    raise LocalDelineationError(
        f'Local catchment did not stabilize within the DEM windows: {attempts}',
        diagnostics=dict(attempts=attempts, projected_grid_radius_m=max_radius))


def configured_dem_path(config):
    """DEM of the local delineation: LOCAL_DELINEATION_DEM, else [Database] dem of the preprocess cfg."""
    routing_dem = getattr(config, "LOCAL_DELINEATION_DEM", "")
    if routing_dem:
        return Path(routing_dem)
    import configparser
    template = Path(__file__).resolve().parents[2] / 'mother_template/preprocess/SPHY_preprocess_config_template.cfg'
    parser = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=('#', ';'))
    parser.read(template)
    dem = parser.get('Database', 'dem', fallback=str(Path(config.SPHY_GLOBAL_DATABASE_DIR) / 'Dem/SRTMV4.1_TP_dem90m.tif'))
    overrides = getattr(config, 'PREPROCESS_CFG_OVERRIDES', {}).get('Database', {})
    return Path(str(overrides.get('dem', dem)).replace(
        '${DATABASE_ROOT}', str(config.SPHY_GLOBAL_DATABASE_DIR)))


def export_accepted_network(result, config, output_directory):
    """Write the accepted network to a new local_networks/<uuid> bundle."""
    import uuid
    from funcs.local_network_bundle import export_local_network_bundle
    source = configured_dem_path(config).resolve()
    stat = source.stat()
    destination = Path(output_directory).resolve() / 'local_networks' / uuid.uuid4().hex
    bundle = export_local_network_bundle(result, destination, provenance={
        'dem_path': str(source), 'dem_size_bytes': stat.st_size,
        'dem_mtime_ns': stat.st_mtime_ns,
        'source_verification': 'path_and_stat_only_not_raster_content_hash',
        'merit_direction_sources': [dict(path=str(Path(p).resolve()),
            size_bytes=Path(p).stat().st_size, mtime_ns=Path(p).stat().st_mtime_ns)
            for p in result.diagnostics.get('source_files', [])],
    })
    return dict(path=str(bundle['root']), identity=bundle['identity'], version=bundle['manifest']['version'],
                resolution_m=bundle['resolution'],
                geographic_validation='not_independently_verified')


def target_glacier_polygon(config, glacier_id):
    """EPSG:4326 outline of a target glacier: RGI60-... from RGI_V6_SHP, RGI2000-v7.0-G-... from RGI_V7_SHP."""
    from .outlet_table import TARGET_GLACIER_ID_ERROR, target_glacier_inventory
    # The id is validated before it enters the inventory filter.
    inventory = target_glacier_inventory(glacier_id)
    if inventory is None:
        raise ValueError(TARGET_GLACIER_ID_ERROR)
    path = getattr(config, 'RGI_V6_SHP' if inventory == 'rgi6' else 'RGI_V7_SHP', '')
    if not path or not Path(path).is_file():
        label = 'RGI 6.0' if inventory == 'rgi6' else 'RGI 7.0'
        raise LocalDelineationError(f'The {label} glacier outlines of target {glacier_id} are not available '
                                    f'({"RGI_V6_SHP" if inventory == "rgi6" else "RGI_V7_SHP"} = {path!r}).')
    ice = gpd.read_file(path, where=f"RGIId = '{glacier_id}'")
    if len(ice) != 1 or ice.crs is None:
        raise LocalDelineationError(f'Target {glacier_id} must resolve to one georeferenced glacier.')
    return ice.to_crs(4326).geometry.iloc[0]


def delineate_glacier_target(config, longitude, latitude, request, *, retain_network=False):
    """Glacier-target catchment; a failure raises (no gauge-basin fallback)."""
    glacier_id = request['glacier_id']
    result = delineate_local_dem(
        configured_dem_path(config), longitude, latitude,
        target_glacier_geometry=target_glacier_polygon(config, glacier_id),
        target_min_fraction=request['minimum_fraction'],
        snap_radius=request['search_radius_m'], resolution=request['resolution_m'],
        retain_network=retain_network,
        **({'radii': request['radii_m']} if 'radii_m' in request else {}))
    result.diagnostics.update(target_glacier_id=glacier_id, input_point_role='search_anchor',
                              accepted=True)
    return result


def delineate_requested_local_dem(config, longitude, latitude, request, *, retain_network=False):
    """Catchment of a glacier_target or upstream_points outlet-table request."""
    mode = request['mode']
    if mode == 'glacier_target':
        return delineate_glacier_target(config, longitude, latitude, request,
                                        retain_network=retain_network)
    if mode != 'upstream_points':
        raise ValueError(f'Unsupported explicit local DEM mode: {mode}')
    result = delineate_local_dem(
        configured_dem_path(config), longitude, latitude,
        resolution=request['resolution_m'], snap_radius=request['search_radius_m'],
        required_upstream_points=request['required_points'],
        excluded_upstream_points=request['excluded_points'],
        upstream_point_snap_radius=request['point_snap_radius_m'],
        retain_network=retain_network,
        **({'radii': request['radii_m']} if 'radii_m' in request else {}))
    result.diagnostics.update(request_mode=mode, accepted=True)
    return result


def glacier_overlap_evidence(projected, inventory, native_area):
    """Glacier presence in a catchment: ice area >= 3 MERIT pixels or a whole inventory glacier (metre CRS)."""
    valid = inventory.geometry.is_valid & (inventory.geometry.area > 0)
    inventory = inventory.loc[valid]
    overlaps = inventory.geometry.intersection(projected)
    ice_area = float(unary_union(overlaps.tolist()).area) if len(overlaps) else 0.
    complete = inventory.geometry.map(projected.covers).astype(bool)
    substantial = ice_area >= 3 * native_area
    ids = (overlaps.area > native_area) | complete
    return dict(
        glacier_area_km2=ice_area / 1e6,
        glaciers=[str(v) for v in inventory.loc[ids, 'RGIId']],
        fully_contained_glaciers=[str(v) for v in inventory.loc[complete, 'RGIId']],
        glacier_overlap_basis=('substantial_area' if substantial else
                               'complete_inventory_glacier' if complete.any() else
                               'insufficient_overlap'),
        glacier_presence_supported=bool(substantial or complete.any()))


def try_small_glacier(config, longitude, latitude, *, retain_network=False, model_resolution=90):
    """(result, diagnostic) of a glaciated headwater below THRESHOLD_MULTIPLE MERIT pixels; result None otherwise."""
    from pyproj import Geod
    source = str(getattr(config, 'SMALL_GLACIER_BOUNDARY_SOURCE', 'merit')).lower()
    if source not in {'merit', 'dem'}:
        raise ValueError('SMALL_GLACIER_BOUNDARY_SOURCE must be merit or dem.')
    diagnostic = dict(method='native_merit_probe' if source == 'merit' else 'local_dem_probe', accepted=False)
    dem = configured_dem_path(config)
    glaciers = Path(config.RGI_V6_SHP)
    if not dem.is_file() or not glaciers.is_file():
        diagnostic['reason'] = 'Local DEM or glacier inventory unavailable.'
        return None, diagnostic
    # Area of one 3 arc-second MERIT pixel at this latitude.
    half = 1/2400
    native_area = abs(Geod(ellps='WGS84').polygon_area_perimeter(
        [longitude-half,longitude+half,longitude+half,longitude-half],
        [latitude-half,latitude-half,latitude+half,latitude+half])[0])
    limit = float(config.THRESHOLD_MULTIPLE) * native_area / 1e6
    diagnostic.update(small_area_limit_km2=limit, native_pixel_area_m2=native_area,
                      threshold_native_pixels=float(config.THRESHOLD_MULTIPLE))
    # Glaciers within the largest probe window, read before any DEM processing.
    delta_y = 64000/110000
    delta_x = delta_y / max(.1,np.cos(np.deg2rad(latitude)))
    nearby = gpd.read_file(glaciers, bbox=(longitude-delta_x,latitude-delta_y,
                                          longitude+delta_x,latitude+delta_y))
    if nearby.empty:
        diagnostic['reason'] = 'No glacier in local search region.'
        return None, diagnostic
    try:
        if source == 'merit':
            from .native_merit import delineate_native_merit
            result = delineate_native_merit(config.MERIT_FDIR_DIR, longitude, latitude)
        else:
            result = delineate_local_dem(dem, longitude, latitude, retain_network=retain_network)
    except LocalDelineationError as exc:
        diagnostic.update(exc.diagnostics)
        diagnostic['reason'] = str(exc)
        if source == 'merit':
            near = gpd.GeoSeries([box(longitude-.015, latitude-.015,
                                     longitude+.015, latitude+.015)], crs=4326).to_crs(nearby.crs).iloc[0]
            attempts = exc.diagnostics.get('attempts', [])
            # A failed small glacier probe needs a boundary correction; large clipped basins use MERIT-Basins.
            small_probe = not attempts or attempts[-1].get('cells', 0) < float(config.THRESHOLD_MULTIPLE)
            diagnostic['requires_boundary_correction'] = bool(small_probe and nearby.intersects(near).any())
        return None, diagnostic
    diagnostic.update(result.diagnostics)
    if result.diagnostics['area_km2'] >= limit:
        diagnostic['reason'] = 'Catchment exceeds native stream-support threshold.'
        return None, diagnostic
    projected = gpd.GeoSeries([result.geometry],crs=4326).to_crs(result.diagnostics['crs']).iloc[0]
    nearby = nearby.to_crs(result.diagnostics['crs'])
    diagnostic.update(glacier_overlap_evidence(projected, nearby, native_area))
    if not diagnostic['glacier_presence_supported']:
        diagnostic['reason'] = 'No substantial upstream glacier overlap.'
        diagnostic['requires_boundary_correction'] = source == 'merit' and diagnostic['glacier_area_km2'] > 0
        return None, diagnostic
    diagnostic.update(accepted=True, reason='Stable small glaciated native MERIT catchment.' if source == 'merit' else 'Stable small glaciated DEM catchment.')
    result.diagnostics = diagnostic
    if source == 'merit':
        from .native_merit import record_glacier_review, retain_model_network
        record_glacier_review(result, nearby)
        if retain_network:
            result = retain_model_network(result, dem, model_resolution)
        diagnostic = result.diagnostics
    return result, diagnostic

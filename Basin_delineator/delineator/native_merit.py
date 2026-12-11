"""Catchments on the native MERIT Hydro D8 grid (3 arc-seconds), without MERIT-Basins polygons."""
from contextlib import ExitStack
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.features import shapes
from rasterio.merge import merge
from scipy.ndimage import binary_dilation
from shapely.geometry import box, shape
from shapely.ops import unary_union

from .local_dem import LocalCatchment, LocalDelineationError


def delineate_native_merit(directory, longitude, latitude, *, snap_radius=180,
                           radii=(8000, 16000, 32000, 64000), target=None,
                           target_min_fraction=.9):
    """Catchment boundary that is complete and identical in two successive windows (radii in m).

    The outlet is the cell of largest upstream area within snap_radius [m], or with a target glacier
    the nearest ice-free cell that drains at least target_min_fraction of it.
    """
    from funcs._vendor import pyflwdir
    from funcs.ihu_routing import _merge_valid_d8, coverage_fraction
    if not (-180 <= longitude <= 180 and -80 < latitude < 84):
        raise ValueError('Invalid outlet coordinates.')
    if not np.isfinite(snap_radius) or snap_radius <= 0:
        raise ValueError('A positive finite snap radius is required.')
    if len(radii) < 2 or any(not np.isfinite(r) or r <= 0 for r in radii) or any(a >= b for a, b in zip(radii, radii[1:])):
        raise ValueError('At least two increasing positive windows are required.')
    if not 0 < target_min_fraction <= 1:
        raise ValueError('Invalid glacier overlap requirement.')
    sources = []
    for path in sorted(Path(directory).glob('flowdir*.tif')):
        with rasterio.open(path) as ds:
            if ds.crs != rasterio.crs.CRS.from_epsg(4326):
                raise ValueError('Native MERIT direction rasters must be WGS84.')
            sources.append((path, box(*ds.bounds), ds.transform))
    epsg = (32600 if latitude >= 0 else 32700) + min(60, int((longitude+180)//6)+1)
    forward = Transformer.from_crs(4326, epsg, always_xy=True)
    ox, oy = forward.transform(longitude, latitude)
    project = lambda geom: gpd.GeoSeries([geom], crs=4326).to_crs(epsg).iloc[0]
    projected_target = project(target) if target is not None else None
    attempts, previous = [], None
    for radius in radii:
        dy = radius/110000
        dx = dy/np.cos(np.deg2rad(latitude))
        bounds = (longitude-dx, latitude-dy, longitude+dx, latitude+dy)
        selected_sources = [(p, t) for p, b, t in sources if b.intersects(box(*bounds))]
        if not selected_sources:
            raise LocalDelineationError('No native MERIT coverage.', dict(attempts=attempts))
        grid = selected_sources[0][1]
        sx, sy = grid.a, -grid.e
        if sx <= 0 or sy <= 0 or grid.b or grid.d:
            raise ValueError('Unsupported native MERIT grid.')
        for _, tr in selected_sources:
            if not np.allclose([tr.a, tr.e], [sx, -sy], rtol=0, atol=1e-12) or not np.allclose([(tr.c-grid.c)/sx, (tr.f-grid.f)/sy], np.rint([(tr.c-grid.c)/sx, (tr.f-grid.f)/sy]), atol=1e-6, rtol=0):
                raise ValueError('MERIT regional grids are not aligned; categorical reprojection is forbidden.')
        bounds = (grid.c+np.floor((bounds[0]-grid.c)/sx)*sx,
                  grid.f+np.floor((bounds[1]-grid.f)/sy)*sy,
                  grid.c+np.ceil((bounds[2]-grid.c)/sx)*sx,
                  grid.f+np.ceil((bounds[3]-grid.f)/sy)*sy)
        if ((bounds[2]-bounds[0])/sx)*((bounds[3]-bounds[1])/sy) > 8_000_000:
            raise LocalDelineationError('Native MERIT search exceeds eight million pixels.', dict(attempts=attempts))
        with ExitStack() as stack:
            datasets = [stack.enter_context(rasterio.open(p)) for p, _ in selected_sources]
            array, tr = merge(datasets, bounds=bounds, nodata=247, dtype='uint8', method=_merge_valid_d8)
        d8 = array[0]
        valid = np.isin(d8, [1, 2, 4, 8, 16, 32, 64, 128])
        flow = pyflwdir.from_array(d8, ftype='d8', transform=tr, latlon=True)
        if not flow.isvalid:
            raise LocalDelineationError('Native MERIT network contains cycles.', dict(attempts=attempts))
        rr, cc = np.indices(d8.shape)
        x, y = forward.transform(tr.c+(cc+.5)*sx, tr.f-(rr+.5)*sy)
        distance = np.hypot(x-ox, y-oy).ravel()
        ids = np.flatnonzero(valid.ravel() & (distance <= snap_radius))
        if target is None:
            area = flow.upstream_area(unit='km2').ravel()
            ids = ids[np.lexsort((ids, distance[ids], -area[ids]))]
        else:
            fraction = coverage_fraction(target, d8.shape, tr)
            if fraction.sum() <= 0:
                raise LocalDelineationError('Target glacier is outside the search grid.')
            contribution = flow.accuflux(fraction).ravel()/fraction.sum()
            maximum_coverage_proxy = float(contribution[ids[fraction.ravel()[ids] == 0]].max(initial=0))
            ids = ids[(fraction.ravel()[ids] == 0) & (contribution[ids] >= target_min_fraction-1e-4)]
            ids = ids[np.lexsort((ids, distance[ids]))]
        selected = None
        for idx in ids:
            mask = flow.basins(idxs=[int(idx)]) > 0
            geom = unary_union([shape(g) for g, _ in shapes(mask.astype('uint8'), mask=mask, transform=tr)])
            projected = project(geom)
            coverage = projected.intersection(projected_target).area/projected_target.area if target is not None else None
            if coverage is None or coverage >= target_min_fraction-1e-8:
                selected = (int(idx), mask, geom, projected, coverage)
                break
        if selected is None:
            attempts.append(dict(radius_m=float(radius), no_candidate=True,
                                 max_target_fraction_proxy=maximum_coverage_proxy if target is not None else None))
            previous = None
            continue
        idx, mask, geom, projected, coverage = selected
        edge = bool(mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any())
        missing = bool((binary_dilation(mask, structure=np.ones((3, 3))) & ~valid).any())
        # Cell keys in the coordinates of the first MERIT tile, independent of the window.
        r, c = np.nonzero(mask)
        origin = sources[0][2]
        row_offset = int(round((origin.f-tr.f)/sy))
        col_offset = int(round((tr.c-origin.c)/sx))
        keys = set(zip(row_offset+r, col_offset+c))
        stable = previous == keys
        attempts.append(dict(radius_m=float(radius), cells=int(mask.sum()),
                             touches_edge=edge, touches_invalid_direction=missing, stable=stable))
        if stable and not edge and not missing:
            row, col = divmod(idx, d8.shape[1])
            lon, lat = tr.c+(col+.5)*sx, tr.f-(row+.5)*sy
            diagnostic = dict(method='native_merit_d8_v1', boundary_source='native_merit',
                              area_km2=float(projected.area/1e6), crs=f'EPSG:{epsg}',
                              native_resolution_arc_seconds=float(sx*3600),
                              input_outlet=[longitude, latitude], snapped_outlet=[lon, lat],
                              snap_distance_m=float(distance[idx]), window_stable=True,
                              outlet_selection='maximum_upstream_area' if target is None else 'nearest_glacier_target_outlet',
                              target_glacier_fraction=coverage, target_min_fraction=target_min_fraction if target is not None else None,
                              geographic_validation='not_independently_verified',
                              source_files=[str(p) for p, _ in selected_sources], attempts=attempts)
            return LocalCatchment(geom, lon, lat, diagnostic)
        previous = keys if not edge and not missing else None
    raise LocalDelineationError('No complete stable native MERIT catchment within bounded windows.', dict(attempts=attempts))


def record_glacier_review(result, inventory):
    """Record the glaciers that overlap the catchment and flag a review when the largest one is partial."""
    projected = gpd.GeoSeries([result.geometry], crs=4326).to_crs(inventory.crs).iloc[0]
    rows = []
    for _, glacier in inventory.iterrows():
        geom = glacier.geometry
        if geom is None or not geom.is_valid or geom.area <= 0:
            continue
        overlap = geom.intersection(projected).area
        if overlap > 0:
            rows.append(dict(id=str(glacier.RGIId), fraction=float(overlap/geom.area),
                             overlap_km2=float(overlap/1e6)))
    rows.sort(key=lambda r: r['overlap_km2'], reverse=True)
    result.diagnostics.update(glacier_inventory_overlap=rows[:12],
                              partial_glacier_review_required=bool(rows and rows[0]['fraction'] < .9))


def retain_model_network(result, dem, resolution):
    """Model routing network inside the native MERIT boundary (build_polygon_network on the model DEM)."""
    from .user_boundary_network import build_polygon_network
    original = dict(result.diagnostics)
    native_outlet = [result.longitude, result.latitude]
    network = build_polygon_network(result.geometry, dem, *native_outlet,
                                    resolution=resolution,
                                    snap_radius=max(180, float(resolution)*np.sqrt(2)))
    model_info = dict(network.diagnostics)
    network.diagnostics = dict(original,
        method='native_merit_boundary_constrained_routing_v1', boundary_source='native_merit',
        interpretation='synthetic_network_for_native_merit_boundary',
        native_boundary_area_km2=original['area_km2'],
        area_km2=model_info['area_km2'],
        native_merit_outlet=native_outlet,
        native_merit_snap_distance_m=original['snap_distance_m'],
        model_outlet_offset_m=model_info['snap_distance_m'],
        snapped_outlet=[network.longitude, network.latitude],
        resolution_m=float(resolution), crs=f"EPSG:{network.network['crs']}",
        domain_cells=model_info['domain_cells'], basin_fraction_weighting='yes',
        # A polygon split on the model grid is joined by bridge cells (bundle validation needs them).
        bridge_cells=model_info.get('bridge_cells', []),
        routing=dict(method=model_info['method'], interpretation='polygon_constrained_single_outlet',
                     categorical_d8_reprojected=False, **{k: model_info[k] for k in
                        ('outlet_row', 'outlet_col', 'uphill_penalty')}))
    # Distance from the input outlet to the model station; the native snap distance is kept above.
    from pyproj import Geod
    network.diagnostics['snap_distance_m'] = float(Geod(ellps='WGS84').inv(
        *original['input_outlet'], network.longitude, network.latitude)[2])
    return network


def delineate_native_glacier_target(config, longitude, latitude, request, *,
                                    retain_network=False, model_resolution=90):
    """Glacier-target catchment on native MERIT."""
    from .local_dem import configured_dem_path, target_glacier_polygon
    rid = request['glacier_id']
    result = delineate_native_merit(config.MERIT_FDIR_DIR, longitude, latitude,
        target=target_glacier_polygon(config, rid), target_min_fraction=request['minimum_fraction'],
        snap_radius=request['search_radius_m'],
        **({'radii': request['radii_m']} if 'radii_m' in request else {}))
    result.diagnostics.update(target_glacier_id=rid, input_point_role='search_anchor', accepted=True)
    if retain_network:
        result = retain_model_network(result, configured_dem_path(config), model_resolution)
    return result

"""Nested IHU routing: each child basin is upscaled separately and linked to its downstream station.

Coarse boundary conflicts are resolved by rerouting parent cells around child cells (existing edges preferred),
not by clipping a finished catchment.
"""
import heapq

import numpy as np
import geopandas as gpd
import rasterio as rio
from rasterio.features import rasterize

from ._vendor import pyflwdir
from .PCRaster_Processing import BasinQualityError

_CODES = {(0, 1): 1, (1, 1): 2, (1, 0): 4, (1, -1): 8,
          (0, -1): 16, (-1, -1): 32, (-1, 0): 64, (-1, 1): 128}


def _hierarchy(masks):
    """Require one containing root and disjoint or strictly nested children."""
    sizes = [int(m.sum()) for m in masks]
    if any(n == 0 for n in sizes):
        raise BasinQualityError('Nested basin has no valid fine-grid cells.')
    parents = [None] * len(masks)
    for i in range(1, len(masks)):
        containers = [j for j in range(len(masks)) if sizes[j] > sizes[i]
                      and not np.any(masks[i] & ~masks[j])]
        if not containers:
            raise BasinQualityError(f'Nested basin {i + 1} is not contained in a larger basin.')
        parents[i] = min(containers, key=lambda j: sizes[j])
    for i in range(len(masks)):
        for j in range(i):
            if np.any(masks[i] & masks[j]):
                if np.array_equal(masks[i], masks[j]):
                    raise BasinQualityError('Nested basins coincide on this grid; use a finer resolution.')
                if np.any(masks[i] & ~masks[j]) and np.any(masks[j] & ~masks[i]):
                    raise BasinQualityError('Nested basin masks overlap without containment; use a finer grid or check boundaries.')
    if any(np.any(m & ~masks[0]) for m in masks[1:]):
        raise BasinQualityError('The first nested basin must contain every child basin.')
    return parents


def _route_zone(preferred, zone, outlet):
    """D8 tree to a fixed outlet; minimize changed edges per path, then length."""
    nr, nc = zone.shape
    if not zone.flat[outlet]:
        raise BasinQualityError('A nested outlet is outside its exclusive routing zone.')
    size = zone.size
    edits = np.full(size, size + 1, dtype='int64')
    hops = edits.copy()
    downstream = np.full(size, -1, dtype='int64')
    edits[outlet] = hops[outlet] = 0
    downstream[outlet] = outlet
    queue = [(0, 0, int(outlet))]
    while queue:
        nedit, length, v = heapq.heappop(queue)
        if (nedit, length) != (edits[v], hops[v]):
            continue
        r, c = divmod(v, nc)
        for dr, dc in _CODES:
            rr, cc = r + dr, c + dc
            if not (0 <= rr < nr and 0 <= cc < nc and zone[rr, cc]):
                continue
            u = rr * nc + cc
            candidate = (nedit + int(preferred[u] != v), length + 1)
            if candidate < (edits[u], hops[u]):
                edits[u], hops[u] = candidate
                downstream[u] = v
                heapq.heappush(queue, (*candidate, u))
    if np.any(downstream[np.flatnonzero(zone)] < 0):
        raise BasinQualityError('Nested boundary splits a coarse routing zone into disconnected pieces; use a finer model grid.')
    return downstream


def build_nested_ihu(fine, dem, geometries, outlets, crs, factor):
    if len(outlets) != len(geometries):
        raise BasinQualityError('Boundary-constrained nested IHU requires one configured outlet per basin.')
    valid = fine.mask.reshape(fine.shape)
    masks = [rasterize([(g, 1)], out_shape=fine.shape, transform=fine.transform).astype(bool)
             & valid for g in geometries]
    parents = _hierarchy(masks)
    if not np.array_equal(masks[0], valid):
        raise BasinQualityError('The main nested boundary does not cover the routing grid.')
    uparea = fine.upstream_area(unit='km2')
    root = int(fine.idxs_pit[np.argmax(uparea.ravel()[fine.idxs_pit])])
    gates = [root]
    fine_links = [root]
    fine_width = fine.shape[1]
    radius = max(2, int(np.ceil(2000 / abs(fine.transform.a))))
    for i, mask in enumerate(masks[1:], 1):
        point = gpd.GeoSeries(gpd.points_from_xy([outlets[i][0]], [outlets[i][1]]), crs=4326).to_crs(crs).iloc[0]
        rr, cc = rio.transform.rowcol(fine.transform, point.x, point.y)
        inside = np.flatnonzero(mask)
        exits = inside[~mask.ravel()[fine.idxs_ds[inside]]]
        near = [int(idx) for idx in exits
                if max(abs(idx // fine_width - rr), abs(idx % fine_width - cc)) <= radius]
        if not near:
            raise BasinQualityError(f'No fine river exit within 2 km of nested station {i + 1}.')
        gate = max(near, key=lambda idx: float(uparea.flat[idx]))
        gates.append(gate)
        fine_links.append(int(fine.idxs_ds[gate]))
    zones = [m.copy() for m in masks]
    for i, parent in enumerate(parents[1:], 1):
        zones[parent] &= ~masks[i]
    array = np.full(fine.shape, 247, dtype='uint8')
    original_d8 = fine.to_array('d8')
    for i, zone in enumerate(zones):
        if not zone.flat[gates[i]]:
            raise BasinQualityError('Nested station lies in another child basin or shares its outlet.')
        if i and not zones[parents[i]].flat[fine_links[i]]:
            raise BasinQualityError('A nested station does not discharge directly into its parent routing zone.')
        auxiliary = np.where(zone, dem, -9999).astype('float32')
        _, d8 = pyflwdir.dem.fill_depressions(auxiliary, idxs_pit=np.array([gates[i]]), nodata=-9999)
        array[zone] = d8[zone]
        if i:
            array.flat[gates[i]] = original_d8.flat[gates[i]]
    constrained = pyflwdir.from_array(array, ftype='d8', transform=fine.transform, latlon=False)
    if not constrained.isvalid or not np.array_equal(constrained.mask, fine.mask) or len(constrained.idxs_pit) != 1:
        raise BasinQualityError('Nested fine routing is disconnected, cyclic, or changed the valid mask.')
    for mask, gate in zip(masks, gates):
        if not np.array_equal(constrained.basins(idxs=np.array([gate])) > 0, mask):
            raise BasinQualityError('Nested fine catchment does not reproduce its center-mask boundary.')

    coarse, _ = constrained.upscale(factor, method='ihu', uparea=constrained.upstream_area(unit='km2'))
    grids = [coarse]
    coarse_masks = [coarse.mask.reshape(coarse.shape).copy()]
    ports = [int(coarse.idxs_pit[0])]
    if len(coarse.idxs_pit) != 1:
        raise BasinQualityError('Nested parent IHU produced multiple coarse outlets.')
    for i in range(1, len(masks)):
        isolated_d8 = np.where(masks[i], array, 247).astype('uint8')
        isolated_d8.flat[gates[i]] = 0
        isolated = pyflwdir.from_array(isolated_d8, ftype='d8', transform=fine.transform, latlon=False)
        child, idxs_out = isolated.upscale(factor, method='ihu', uparea=isolated.upstream_area(unit='km2'))
        candidates = np.flatnonzero(idxs_out.ravel() == gates[i])
        if len(candidates) != 1:
            raise BasinQualityError('IHU did not preserve a unique nested outlet.')
        port = int(candidates[0])
        grids.append(child)
        ports.append(port)
        coarse_masks.append(child.basins(idxs=np.array([port])) > 0)
    # A shared coarse cell cannot belong to two separate sibling catchments.
    # Fail explicitly instead of silently assigning it or changing the reference.
    if _hierarchy(coarse_masks) != parents:
        raise BasinQualityError('Nested containment changes at model resolution; use a finer grid.')
    coarse_zones = [m.copy() for m in coarse_masks]
    for i, parent in enumerate(parents[1:], 1):
        coarse_zones[parent] &= ~coarse_masks[i]
    result = np.full(coarse.shape, 247, dtype='uint8')
    width = coarse.shape[1]
    changes = []
    for i, zone in enumerate(coarse_zones):
        downstream = _route_zone(grids[i].idxs_ds, zone, ports[i])
        for idx in np.flatnonzero(zone):
            target = int(downstream[idx])
            result.flat[idx] = 0 if idx == target else _CODES[(target // width - idx // width, target % width - idx % width)]
        changes.append(int(np.count_nonzero(zone & (result != grids[i].to_array('d8')))))
    links = []
    for i in range(1, len(masks)):
        idx = fine_links[i]
        target = None
        seen = set()
        while idx not in seen:
            seen.add(idx)
            r, c = divmod(idx, fine_width)
            r, c = r // factor, c // factor
            if coarse_zones[parents[i]][r, c] and max(abs(r - ports[i] // width), abs(c - ports[i] % width)) <= 1:
                target = r * width + c
                break
            nxt = int(constrained.idxs_ds[idx])
            if nxt == idx:
                break
            idx = nxt
        if target is None:
            raise BasinQualityError('No adjacent parent coarse cell on the nested downstream path; use a finer grid.')
        result.flat[ports[i]] = _CODES[(target // width - ports[i] // width, target % width - ports[i] % width)]
        links.append(dict(station_id=i + 1, parent_station_id=parents[i] + 1,
                          outlet_row=ports[i] // width, outlet_col=ports[i] % width,
                          downstream_row=target // width, downstream_col=target % width))
    fixed = pyflwdir.from_array(result, ftype='d8', transform=coarse.transform, latlon=False)
    if not fixed.isvalid or len(fixed.idxs_pit) != 1 or not np.array_equal(fixed.mask, coarse.mask):
        raise BasinQualityError('Nested coarse routing is invalid or changed the main model footprint.')
    for mask, port in zip(coarse_masks, ports):
        if not np.array_equal(fixed.basins(idxs=np.array([port])) > 0, mask):
            raise BasinQualityError('Nested coarse catchment does not reproduce its constrained IHU basin.')
    protected = {i: divmod(port, width) for i, port in enumerate(ports)}
    report = dict(method='partitioned_ihu_with_connected_outlets', parents=parents,
                  fine_masks_exact=True, coarse_masks_exact=True, main_footprint_unchanged=True,
                  fine_changed_cells=int(np.count_nonzero(array != original_d8)),
                  coarse_changed_cells=int(np.count_nonzero(result != coarse.to_array('d8'))),
                  zone_rerouted_cells=changes, links=links)
    return fixed, protected, report

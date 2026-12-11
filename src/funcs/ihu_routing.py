"""Polygon-constrained MERIT bridge grid and IHU upscaling of the flow network.

MERIT accumulation is projected as -log10(accumulation) onto a centre-masked UTM grid of at most 250 m, a fine D8
network is derived there, local breaks are linked with native MERIT evidence, and IHU upscales the network to the
model grid. The quality check uses the model cells with positive polygon overlap.
"""
from contextlib import ExitStack
import json
import math
from pathlib import Path

import geopandas as gpd
import numpy as np
import pcraster as pcr
import rasterio as rio
from affine import Affine
from rasterio.features import rasterize
from rasterio.merge import merge
from rasterio.warp import reproject, Resampling
from shapely.geometry import box
from shapely.ops import unary_union

from .PCRaster_Processing import BasinQualityError
from .clone_cover import MIN_OVERLAP_M2


def source_pairs(fdir_dir, accum_dir, basin_paths):
    """Find paired regional MERIT rasters intersecting the reference geometry."""
    paths = [basin_paths] if isinstance(basin_paths, (str, Path)) else basin_paths
    from .basin_fraction import valid_basin_geometry
    geom = unary_union([valid_basin_geometry(gpd.read_file(p).to_crs(4326).geometry.union_all(), p) for p in paths])
    pairs = []
    for path in sorted(Path(fdir_dir).glob('flowdir*.tif')):
        with rio.open(path) as ds:
            if ds.crs != rio.crs.CRS.from_epsg(4326):
                raise ValueError(f'MERIT flow direction must be EPSG:4326: {path}')
            if not geom.intersects(box(*ds.bounds)):
                continue
            acc = Path(accum_dir) / path.name.replace('flowdir', 'accum', 1)
            if not acc.is_file():
                raise FileNotFoundError(f'Missing paired MERIT accumulation: {acc}')
            with rio.open(acc) as ads:
                if (ads.crs, ads.transform, ads.shape) != (ds.crs, ds.transform, ds.shape):
                    raise ValueError(f'MERIT flow direction / accumulation grids differ: {path}, {acc}')
            pairs.append((str(path), str(acc)))
    if not pairs:
        raise FileNotFoundError(f'No MERIT flowdir*.tif covers the basin in {fdir_dir}')
    return pairs


def _merge_valid_d8(merged, new, merged_mask, new_mask, **kwargs):
    # Regional MERIT files can hold zeros without nodata outside their region; only valid D8 codes are merged.
    valid = np.isin(new, [1, 2, 4, 8, 16, 32, 64, 128]) & ~new_mask
    np.copyto(merged, new, where=merged_mask & valid)


def coverage_fraction(geom, shape, transform):
    """Fraction of each cell covered by the polygon (1 inside, 0 outside, exact on the boundary)."""
    touched = rasterize([(geom, 1)], out_shape=shape, transform=transform, all_touched=True).astype(bool)
    frac = touched.astype(float)
    # Interior cells are fully covered; only boundary cells need the exact intersection.
    boundary = rasterize([(geom.boundary, 1)], out_shape=shape, transform=transform, all_touched=True).astype(bool)
    cell_area = abs(transform.a * transform.e)
    for r, c in np.argwhere(touched & boundary):
        x, y = transform * (int(c), int(r))
        frac[r, c] = geom.intersection(box(x, y + transform.e, x + transform.a, y)).area / cell_area
    return frac


def overlap_reference(geom, shape, transform, min_fraction=None):
    """Reference cells of a basin polygon on the model grid.

    min_fraction=None keeps every cell with strictly positive intersection
    (edge touches excluded); a fraction such as 0.5 keeps only cells whose
    majority lies inside the polygon, i.e. the best representation the coarse
    grid can give. Small basins are judged against both (see build_ihu_routing).
    """
    frac = coverage_fraction(geom, shape, transform)
    cell_area = abs(transform.a * transform.e)
    if min_fraction is None:
        return frac * cell_area > MIN_OVERLAP_M2
    return frac >= float(min_fraction)


def quality_passes(met, owner):
    """Basin quality rule: IoU threshold plus a relative-or-absolute area tolerance."""
    return bool(met['iou'] >= float(getattr(owner, 'basin_quality_iou_threshold', .85)) and
                (abs(met['area_bias']) <= float(getattr(owner, 'basin_quality_area_tolerance', .25)) or
                 met['area_difference_cells'] <= int(getattr(owner, 'basin_quality_area_abs_tolerance_cells', 10))))


def _score(pred, ref):
    n, p = int(ref.sum()), int(pred.sum())
    if n == 0:
        raise BasinQualityError('IHU reference contains no model cells.')
    return dict(reference_cells=n, model_cells=p,
                iou=float(np.count_nonzero(pred & ref) / np.count_nonzero(pred | ref)),
                area_bias=float(p / n - 1), area_difference_cells=abs(p - n))


def _quality_metrics(pred, ref_positive, ref_majority, owner):
    """Keep the positive-overlap verdict valid when no cell is majority covered."""
    met = _score(pred, ref_positive)  # An empty primary reference remains an error.
    majority_available = bool(np.any(ref_majority))
    majority = _score(pred, ref_majority) if majority_available else None
    met.update(iou_majority=majority['iou'] if majority else None,
               area_bias_majority=majority['area_bias'] if majority else None,
               reference_cells_majority=majority['reference_cells'] if majority else 0,
               majority_reference_available=majority_available,
               majority_fraction=float(getattr(owner, 'basin_quality_majority_fraction', .5)))
    met['passes_positive_overlap'] = quality_passes(met, owner)
    met['passes_majority'] = quality_passes(majority, owner) if majority else False
    met['passes'] = met['passes_positive_overlap'] or met['passes_majority']
    return met


def _write_tif(path, data, transform, crs, nodata):
    with rio.open(path, 'w', driver='GTiff', height=data.shape[0], width=data.shape[1],
                  count=1, dtype=data.dtype, transform=transform, crs=crs,
                  nodata=nodata, compress='deflate') as ds:
        ds.write(data, 1)


def _repair_merit_links(fine, d8, accum, native_mask, native_tr, crs):
    """Reconnect adjacent components only when a short native MERIT trace proves it.

    Keep the center mask unchanged. A trace may cross excluded bridge cells,
    but every native cell must remain in the native polygon-center mask.
    Connections are D8-adjacent and rejected if they introduce a cycle.
    """
    from ._vendor import pyflwdir
    from pyproj import Transformer

    offsets = {1: (0, 1), 2: (1, 1), 4: (1, 0), 8: (1, -1),
               16: (0, -1), 32: (-1, -1), 64: (-1, 0), 128: (-1, 1)}
    to_native = Transformer.from_crs(crs, 4326, always_xy=True)
    to_fine = Transformer.from_crs(4326, crs, always_xy=True)
    original_mask = fine.mask.copy()
    changes = []
    upa = fine.upstream_area(unit='km2')
    pits = sorted(map(int, fine.idxs_pit), key=lambda i: float(upa.flat[i]))
    # The largest component is the main drainage network, not a repair target.
    for pit in pits[:-1]:
        pr, pc = divmod(pit, fine.shape[1])
        labels = fine.basins()
        source_label = labels[pr, pc]
        neighbors = []
        for code, (dr, dc) in offsets.items():
            r, c = pr + dr, pc + dc
            if (0 <= r < fine.shape[0] and 0 <= c < fine.shape[1]
                    and fine.mask.reshape(fine.shape)[r, c]
                    and labels[r, c] != source_label):
                neighbors.append((r, c, code))
        if not neighbors:
            continue
        # Find the strongest native channel within this terminating fine cell.
        corners = [fine.transform * (pc + dc, pr + dr)
                   for dc, dr in [(0, 0), (1, 0), (0, 1), (1, 1)]]
        lon, lat = to_native.transform(*zip(*corners))
        rr, cc = rio.transform.rowcol(native_tr, lon, lat)
        r0, r1 = max(0, min(rr)-1), min(d8.shape[0], max(rr)+2)
        c0, c1 = max(0, min(cc)-1), min(d8.shape[1], max(cc)+2)
        starts = []
        for r in range(r0, r1):
            for c in range(c0, c1):
                if not native_mask[r, c]:
                    continue
                lon, lat = native_tr * (c + .5, r + .5)
                x, y = to_fine.transform(lon, lat)
                fr, fc = rio.transform.rowcol(fine.transform, x, y)
                if (fr, fc) == (pr, pc):
                    starts.append((float(accum[r, c]), r, c))
        if not starts:
            continue
        _, r, c = max(starts)
        seen, target = set(), None
        # follow the native MERIT path at most 128 cells and 4 fine cells away from the pit
        for _ in range(128):
            if ((r, c) in seen or not (0 <= r < d8.shape[0] and 0 <= c < d8.shape[1])
                    or not native_mask[r, c]):
                break
            seen.add((r, c))
            lon, lat = native_tr * (c + .5, r + .5)
            x, y = to_fine.transform(lon, lat)
            fr, fc = rio.transform.rowcol(fine.transform, x, y)
            if not (0 <= fr < fine.shape[0] and 0 <= fc < fine.shape[1]):
                break
            if max(abs(fr-pr), abs(fc-pc)) > 4:
                break
            label = labels[fr, fc]
            if label and label != source_label:
                # Only an adjacent receiving cell close to the proven path.
                candidates = [(r2, c2, code) for r2, c2, code in neighbors
                              if labels[r2, c2] == label
                              and max(abs(r2-fr), abs(c2-fc)) <= 1]
                if candidates:
                    target = max(candidates, key=lambda v: float(upa[v[0], v[1]]))
                break
            delta = offsets.get(int(d8[r, c]))
            if delta is None:
                break
            r, c = r + delta[0], c + delta[1]
        if target is None:
            continue
        tr, tc, code = target
        array = fine.to_array('d8').copy()
        array[pr, pc] = code
        updated = pyflwdir.from_array(array, ftype='d8', transform=fine.transform, latlon=False)
        if not updated.isvalid or not np.array_equal(updated.mask, original_mask):
            raise BasinQualityError('MERIT link repair would change the mask or introduce a cycle.')
        changes.append(dict(source_row=pr, source_col=pc, target_row=tr, target_col=tc,
                            upstream_area_km2=float(upa[pr, pc]), native_trace_cells=len(seen)))
        fine = updated
        upa = fine.upstream_area(unit='km2')
    pit_areas = sorted(map(float, upa.ravel()[fine.idxs_pit]), reverse=True)
    return fine, dict(repairs=changes, remaining_pits=int(len(fine.idxs_pit)),
                      pit_upstream_areas_km2=pit_areas,
                      secondary_pits_area_km2=float(sum(pit_areas[1:])),
                      mask_unchanged=bool(np.array_equal(fine.mask, original_mask)))


def _apply_clone_cover(owner, fine, factor, ldd, union_mask, station, basin_masks, geometries, transform,
                       metadata, temp):
    """Extend the accepted IHU clone to every polygon cell and rewrite box_ldd_repair.map.

    Returns the text of flow_direction_quality.json with the ``clone_cover`` block.
    """
    from . import clone_cover

    upstream = fine.upstream_area(unit='km2')

    def fine_targets(cells):
        return clone_cover.fine_exit_targets(fine.idxs_ds, upstream, fine.shape, factor, cells)

    new_ldd, new_mask, diagnostics = clone_cover.extend_clone(
        ldd, union_mask, station, geometries, transform, fine_targets=fine_targets)
    catchments = clone_cover.verify_extension(ldd, union_mask, new_ldd, new_mask, station, diagnostics)
    res = float(transform.a)
    pcr.setclone(new_ldd.shape[0], new_ldd.shape[1], res, transform.c, transform.f)
    field = pcr.numpy2pcr(pcr.Ldd, np.ascontiguousarray(new_ldd), 255)
    repaired = pcr.lddrepair(field)
    repaired_np = pcr.pcr2numpy(repaired, 255)
    if not np.array_equal(repaired_np, new_ldd):
        raise BasinQualityError('Clone cover LDD changed during PCRaster repair in cell(s) (row, col) '
                                f'{clone_cover.cells_text(repaired_np != new_ldd)}; refusing an inconsistent network.')
    for i, pred in enumerate(basin_masks):
        single = np.where(station == i + 1, i + 1, 0).astype('int32')
        reproduced = pcr.pcr2numpy(pcr.catchment(repaired, pcr.numpy2pcr(pcr.Nominal, single, 0)), 0) > 0
        if not np.array_equal(reproduced, catchments[i + 1]) or np.any(pred & ~reproduced):
            raise BasinQualityError(
                f'PCRaster catchment does not reproduce the covered basin of station {i + 1}; differing cell(s) '
                f'(row, col): {clone_cover.cells_text((reproduced != catchments[i + 1]) | (pred & ~reproduced))}.')
    pcr.report(repaired, str(temp / 'box_ldd_repair.map'))
    owner._set_projection(str(temp / 'box_ldd_repair.map'))
    print(clone_cover.summary_line(diagnostics))
    messages = []
    if diagnostics['relaxed_subbasin_cells']:
        messages.append(f"Clone cover: {diagnostics['relaxed_subbasin_cells']} added cell(s) drain to another "
                        "sub-basin than the one their polygon part lies in; see clone_cover in "
                        "flow_direction_quality.json.")
    if diagnostics['bridge_cells']:
        messages.append(
            f"Clone cover: the basin polygon has detached part(s); {diagnostics['bridge_cells']} bridge cell(s) "
            f"without polygon overlap (row, col: {clone_cover.cells_text([(b['row'], b['col']) for b in diagnostics['bridge']])}) "
            f"connect them to the model. They count with the in-basin fraction {diagnostics['bridge_fraction']:g} "
            f"({diagnostics['bridge_area_km2']:.6f} km2 more than the polygon area); check the basin polygon if "
            "the detached part is not intended.")
    if diagnostics['snow_blocked_cells']:
        messages.append(
            f"Clone cover: {diagnostics['snow_blocked_cells']} added cell(s) drain into a cell with an in-basin "
            f"fraction <= {clone_cover.THIN_FRACTION:g} and had no other neighbour; the model does not move "
            "redistributed snow (SnowMaxSWE) into such a cell, so their snow above the limit stays in place.")
    for message in messages:
        try:
            from funcs import run_log
            run_log.warn(message)
        except ImportError:
            print('WARNING: ' + message)
    metadata['clone_cover'] = diagnostics
    return json.dumps(metadata, indent=2)


def bridge_factor(model_res, geometry84, native_resolution):
    """Factor model_res / bridge cell size: 250 m bridge cells, native MERIT spacing below 5000 native cells."""
    from pyproj import Geod
    geod = Geod(ellps='WGS84')
    lon, lat = geometry84.centroid.coords[0]
    dx = geod.inv(lon, lat, lon + native_resolution, lat)[2]
    dy = geod.inv(lon, lat, lon, lat + native_resolution)[2]
    area = abs(geod.geometry_area_perimeter(geometry84)[0])
    target = min(250., dx, dy) if area < 5000 * dx * dy else 250.
    return max(2, math.ceil(float(model_res) / target))


def build_ihu_routing(owner, reproject_shps):
    """IHU routing of the model grid: box_ldd_repair.map, station.map and ihu_quality.json in temp,
    flow_direction_quality.json in input."""
    try:
        from ._vendor import pyflwdir
    except ImportError as exc:
        raise ImportError('The bundled IHU engine requires affine, numba, numpy and scipy; install the project environment.yml dependencies.') from exc
    res = float(owner.model_res)
    if not math.isfinite(res) or res <= 0:
        raise ValueError('IHU model_res must be positive and finite.')
    temp = Path(owner.temp_folder)
    crs = rio.crs.CRS.from_epsg(int(owner.projection))
    from .basin_fraction import valid_basin_geometry
    geometries = [valid_basin_geometry(gpd.read_file(p).to_crs(crs).geometry.union_all(), p) for p in reproject_shps]
    geom = unary_union(geometries)
    geom84 = gpd.GeoSeries([geom], crs=crs).to_crs(4326).iloc[0]
    pairs = source_pairs(owner.merit_fdir_dir, owner.merit_accum_dir, reproject_shps)

    # Align MERIT window to its native grid. Padding only supports file reads;
    # both native MERIT and projected fine cells are subsequently polygon-masked.
    with rio.open(pairs[0][0]) as ds:
        native_res = ds.res[0]
        x0, y0 = ds.transform.c, ds.transform.f
    xmin, ymin, xmax, ymax = geom84.bounds
    # window: basin box + 0.2 degree, snapped to 0.1 degree (120 MERIT cells of 3 arcsec)
    left = x0 + math.floor((xmin - .2 - x0) / (120 * native_res)) * 120 * native_res
    right = x0 + math.ceil((xmax + .2 - x0) / (120 * native_res)) * 120 * native_res
    bottom = y0 + math.floor((ymin - .2 - y0) / (120 * native_res)) * 120 * native_res
    top = y0 + math.ceil((ymax + .2 - y0) / (120 * native_res)) * 120 * native_res
    bounds = (left, bottom, right, top)
    with ExitStack() as stack:
        directions = [stack.enter_context(rio.open(p[0])) for p in pairs]
        accumulations = [stack.enter_context(rio.open(p[1])) for p in pairs]
        # 247 = MERIT no-data code
        d8, native_tr = merge(directions, bounds=bounds, nodata=247, dtype='uint8', method=_merge_valid_d8)
        accum, acc_tr = merge(accumulations, bounds=bounds, nodata=-9999, dtype='float32', method='max')
    d8, accum = d8[0], accum[0]
    if native_tr != acc_tr or d8.shape != accum.shape:
        raise ValueError('Merged MERIT direction and accumulation grids differ.')
    native_mask = rasterize([(geom84, 1)], out_shape=d8.shape, transform=native_tr).astype(bool)
    native_mask &= np.isin(d8, [1, 2, 4, 8, 16, 32, 64, 128]) & np.isfinite(accum) & (accum >= 0)
    if not native_mask.any():
        raise BasinQualityError('No valid MERIT cells inside the reference basin.')

    # Exact requested resolution, including sizes not divisible by 250 m.
    factor = bridge_factor(res, geom84, native_res)
    fine_res = res / factor

    # Match the existing model-grid origin and pad two cells for routing.
    # Retain the full box: cropping it after routing can sever flow paths.
    xmin, ymin, xmax, ymax = geom.bounds
    west = math.floor(xmin / res) * res - 2 * res
    north = (math.floor(ymax / res) + 1) * res + 2 * res
    east = (math.floor(xmax / res) + 1) * res + 2 * res
    south = math.floor(ymin / res) * res - 2 * res
    coarse_tr = Affine(res, 0, west, 0, -res, north)
    coarse_shape = (round((north - south) / res), round((east - west) / res))
    fine_tr = coarse_tr * Affine.scale(1 / factor, 1 / factor)
    fine_shape = tuple(n * factor for n in coarse_shape)
    synthetic = np.where(native_mask, -np.log10(np.maximum(accum, 1)), -9999).astype('float32')
    dem = np.full(fine_shape, -9999, dtype='float32')
    reproject(synthetic, dem, src_transform=native_tr, src_crs=4326, src_nodata=-9999,
              dst_transform=fine_tr, dst_crs=crs, dst_nodata=-9999, resampling=Resampling.min)
    fine_mask = rasterize([(geom, 1)], out_shape=fine_shape, transform=fine_tr).astype(bool)
    dem[~fine_mask] = -9999
    fine = pyflwdir.from_dem(dem, nodata=-9999, transform=fine_tr, latlon=False)
    if not fine.mask.any() or not fine.isvalid:
        raise BasinQualityError('IHU bridge produced an empty or invalid fine network.')
    fine, connectivity = _repair_merit_links(fine, d8, accum, native_mask, native_tr, crs)
    print(f'IHU MERIT link repairs: {len(connectivity["repairs"])}, remaining fine pits: {connectivity["remaining_pits"]}')
    outlets = getattr(owner, 'flow_outlets', []) or []
    if outlets and len(outlets) != len(geometries):
        raise ValueError('flow_outlets must follow main_and_subbasin_shps with one coordinate pair per basin.')
    protected, nested = {}, None
    if len(geometries) > 1:
        from .ihu_nested import build_nested_ihu
        for coordinate in outlets:
            lon, lat = map(float, coordinate)
            if not np.isfinite([lon, lat]).all() or not (-180 <= lon <= 180 and -90 <= lat <= 90):
                raise ValueError('Invalid nested flow_outlets coordinate.')
        coarse, protected, nested = build_nested_ihu(fine, dem, geometries, outlets, crs, factor)
    else:
        uparea = fine.upstream_area(unit='km2')
        coarse, _ = fine.upscale(factor, method='ihu', uparea=uparea)
    if not coarse.isvalid:
        raise BasinQualityError('IHU produced an invalid coarse flow network.')

    station = np.zeros(coarse.shape, dtype='int32')
    union_mask = np.zeros(coarse.shape, dtype=bool)
    basin_masks, report = [], []
    for i, basin in enumerate(geometries):
        basin84 = gpd.GeoSeries([basin], crs=crs).to_crs(4326).iloc[0]
        if outlets:
            lon, lat = map(float, outlets[i])
            if not np.isfinite([lon, lat]).all() or not (-180 <= lon <= 180 and -90 <= lat <= 90):
                raise ValueError(f'Invalid flow_outlets coordinate at basin {i + 1}.')
        else:
            allowed = rasterize([(basin84, 1)], out_shape=d8.shape, transform=native_tr).astype(bool) & native_mask
            if not allowed.any():
                raise BasinQualityError(f'No MERIT cells in basin {i + 1}.')
            rr, cc = np.unravel_index(np.argmax(np.where(allowed, accum, -1)), accum.shape)
            lon, lat = rio.transform.xy(native_tr, rr, cc)
        point = gpd.GeoSeries(gpd.points_from_xy([lon], [lat]), crs=4326).to_crs(crs).iloc[0]
        rr, cc = rio.transform.rowcol(coarse.transform, point.x, point.y)
        ref = overlap_reference(basin, coarse.shape, coarse.transform)
        candidates = []
        for r in range(max(0, rr - 1), min(coarse.shape[0], rr + 2)):
            for c in range(max(0, cc - 1), min(coarse.shape[1], cc + 2)):
                if i in protected and (r, c) != protected[i]:
                    continue
                idx = r * coarse.shape[1] + c
                if not coarse.mask.flat[idx]:
                    continue
                pred = coarse.basins(idxs=np.array([idx])) > 0
                # Candidates are ranked against the acceptance reference (positive-area overlap).
                score = _score(pred, ref)
                candidates.append((score['iou'], -abs(score['area_bias']), r, c, pred))
        if not candidates:
            raise BasinQualityError(f'IHU found no outlet within one model cell for basin {i + 1}.')
        _, _, r, c, pred = max(candidates, key=lambda item: item[:2])
        if station[r, c]:
            raise BasinQualityError('Two basin stations occupy the same IHU cell; choose a finer resolution.')
        station[r, c] = i + 1
        # Accepted when it matches the positive-overlap reference or the majority-coverage reference
        # (cells at least basin_quality_majority_fraction inside the polygon; small basins).
        majority_fraction = float(getattr(owner, 'basin_quality_majority_fraction', .5))
        met = _quality_metrics(pred, ref, overlap_reference(basin, coarse.shape, coarse.transform, majority_fraction), owner)
        met.update(basin=Path(reproject_shps[i]).stem, station_id=i + 1, outlet_row=r, outlet_col=c,
                   configured_outlet_row=int(rr), configured_outlet_col=int(cc),
                   outlet_selection_reference='positive_area_overlap', candidate_count=len(candidates),
                   outlet_selection='protected_nested_gate' if i in protected else 'bounded_overlap_score')
        _write_tif(temp / f'ihu_reference_{i + 1}.tif', ref.astype('uint8'), coarse.transform, crs, 0)
        _write_tif(temp / f'ihu_basin_{i + 1}.tif', pred.astype('uint8'), coarse.transform, crs, 0)
        union_mask |= pred
        basin_masks.append(pred)
        report.append(met)
        majority_text = (f'{met["iou_majority"]:.4f}, area bias {met["area_bias_majority"]:+.2%}'
                         if met['majority_reference_available'] else 'not evaluable: 0 cells')
        print(f'IHU basin {i + 1}: IoU={met["iou"]:.4f} (majority reference {majority_text}), '
              f'area bias={met["area_bias"]:+.2%}, passes={met["passes"]}')

    # Area diagnostics against the polygon (exact in-polygon fraction); they do not change pass/fail.
    from .basin_fraction import basin_area_entries
    f_union = np.clip(coverage_fraction(geom, coarse.shape, coarse.transform), 0.0, 1.0)
    for i, (met, area) in enumerate(zip(report, basin_area_entries(geometries, basin_masks, f_union, res * res))):
        met.update(area)
        print(f'IHU basin {i + 1} area: polygon {area["polygon_area_km2"]:,.1f} km2, model {area["model_area_km2"]:,.1f} km2 '
              f'({area["true_area_bias"]:+.2%}), f-weighted {area["model_effective_area_km2"]:,.1f} km2 '
              f'({area["true_effective_area_bias"]:+.2%})')
        for warning in area['area_warnings']:
            print(f'IHU basin {i + 1} area warning: {warning}')

    ldd = coarse.to_array('ldd')
    ldd[~union_mask] = 255
    # Only routes leaving the selected union become pits; nested stations keep routing to the main outlet.
    downstream = coarse.idxs_ds.reshape(coarse.shape)
    selected = np.flatnonzero(union_mask)
    exits = selected[~union_mask.ravel()[downstream.ravel()[selected]]]
    ldd.ravel()[exits] = 5
    pcr.setclone(coarse.shape[0], coarse.shape[1], res, coarse.transform.c, coarse.transform.f)
    field = pcr.numpy2pcr(pcr.Ldd, np.ascontiguousarray(ldd), 255)
    repaired = pcr.lddrepair(field)
    repair_matches = np.array_equal(pcr.pcr2numpy(repaired, 255), ldd)
    if not repair_matches:
        raise BasinQualityError('IHU LDD changed during PCRaster repair; refusing an inconsistent network.')
    for i, pred in enumerate(basin_masks):
        single = np.where(station == i + 1, i + 1, 0).astype('int32')
        reproduced = pcr.pcr2numpy(pcr.catchment(repaired, pcr.numpy2pcr(pcr.Nominal, single, 0)), 0) > 0
        if not np.array_equal(reproduced, pred):
            raise BasinQualityError(f'PCRaster catchment does not reproduce IHU basin {i + 1}.')
    pcr.report(repaired, str(temp / 'box_ldd_repair.map'))
    pcr.report(pcr.numpy2pcr(pcr.Nominal, station, 0), str(temp / 'station.map'))
    for filename in ('box_ldd_repair.map', 'station.map'):
        owner._set_projection(str(temp / filename))
    metadata = dict(method='ihu', algorithm=('center_mask_merit_bridge_source_scale_ihu_nested_v5' if nested
                                             else 'center_mask_merit_bridge_source_scale_ihu_overlap_outlet_v4'),
                    fine_resolution_m=fine_res, model_resolution_m=res,
                    reference='positive_area_overlap', fine_mask='cell_center',
                    source_pairs=pairs, connectivity=connectivity, nested_constraints=nested, pcraster_matches=True, basins=report)
    report_text = json.dumps(metadata, indent=2)
    (temp / 'ihu_quality.json').write_text(report_text, encoding='utf-8')
    if not all(item['passes'] for item in report):
        raise BasinQualityError('IHU basin quality check failed; see temporary/ihu_quality.json.')

    # Clone cover ([General] clone_cover_polygon, default on): after the quality check, add the polygon cells
    # the catchment misses.
    if getattr(owner, 'clone_cover_polygon_enabled', False):
        report_text = _apply_clone_cover(owner, fine, factor, ldd, union_mask, station, basin_masks,
                                         geometries, coarse.transform, metadata, temp)

    (Path(owner.model_input_folder) / 'flow_direction_quality.json').write_text(report_text, encoding='utf-8')

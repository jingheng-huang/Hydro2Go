"""Basin-fraction weighting of boundary cells.

f = area(cell & P) / area(cell), with P the union of the basin polygons in the model CRS (exact vector
intersection; missing value outside the clone). The model keeps states and fluxes in mm over the in-basin part
of each cell; aggregation and routing use f * cell area.
"""
import json
import os
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio as rio
from shapely.ops import unary_union

from .ihu_routing import coverage_fraction

MISSING_VALUE = -9999.0
METHOD = "exact_polygon_coverage"

# Area warnings: raw (whole-cell) bias is informational; the f-weighted area must match the polygon closely for
# the outermost basin, more loosely for nested children (their cells inside the union have f = 1).
RAW_BIAS_WARNING = 0.10
EFFECTIVE_BIAS_WARNING_OUTERMOST = 0.01
EFFECTIVE_BIAS_WARNING_NESTED = 0.05


INVALID_GEOMETRY_AREA_WARNING = 0.001  # make_valid changed the polygon area by more than 0.1 %


def valid_basin_geometry(geometry, source):
    """Valid polygon of one basin file: an invalid one is repaired with make_valid and reported."""
    from shapely.validation import make_valid

    if geometry is None or geometry.is_empty:
        raise ValueError(f"Basin polygon is empty: {source}")
    if geometry.is_valid:
        return geometry
    from shapely.validation import explain_validity

    reason = explain_validity(geometry)
    area_before = geometry.area
    repaired = make_valid(geometry)
    if repaired.geom_type == "GeometryCollection":
        repaired = unary_union([g for g in repaired.geoms if g.geom_type in ("Polygon", "MultiPolygon")])
    if repaired.is_empty or not repaired.is_valid:
        raise ValueError(f"Basin polygon of {source} is invalid ({reason}) and could not be repaired; "
                         "fix the shapefile (e.g. QGIS 'Fix geometries').")
    change = abs(repaired.area - area_before) / area_before if area_before > 0 else 1.0
    message = (f"Basin polygon of {source} is invalid ({reason}); repaired with make_valid, area change "
               f"{change:+.3%}.")
    if change > INVALID_GEOMETRY_AREA_WARNING:
        try:
            from funcs import run_log
            run_log.warn(message + " Check the shapefile.")
        except ImportError:
            print("WARNING: " + message)
    else:
        print(message)
    return repaired


def load_basin_geometries(basin_paths, crs):
    """(per-basin geometries, dissolved union) in ``crs``; invalid polygons are repaired."""
    geometries = [valid_basin_geometry(gpd.read_file(p).to_crs(crs).geometry.union_all(), p) for p in basin_paths]
    if not geometries:
        raise ValueError("Basin fraction needs at least one basin polygon (main_and_subbasin_shps).")
    return geometries, unary_union(geometries)


def fraction_grid(geom, shape, transform, clone_mask=None):
    """Exact in-polygon fraction of each cell, clipped to [0, 1]; NaN outside the clone."""
    frac = np.clip(coverage_fraction(geom, shape, transform), 0.0, 1.0)
    if clone_mask is not None:
        frac = np.where(clone_mask, frac, np.nan)
    return frac


def nested_children(masks):
    """True for each basin whose model catchment is a strict subset of another one."""
    flags = []
    for i, mask in enumerate(masks):
        size = int(np.count_nonzero(mask))
        flags.append(any(
            j != i and int(np.count_nonzero(other)) > size and not np.any(mask & ~other)
            for j, other in enumerate(masks)
        ))
    return flags


def _area_warnings(entry):
    warnings = []
    raw = entry["true_area_bias"]
    effective = entry["true_effective_area_bias"]
    if raw is not None and raw > RAW_BIAS_WARNING:
        warnings.append(
            f"raw model area exceeds the polygon by {raw:+.1%} (> {RAW_BIAS_WARNING:.0%}; informational, "
            "whole-cell boundary slivers and any bridge cells to detached polygon parts)")
    limit = EFFECTIVE_BIAS_WARNING_NESTED if entry["nested_child"] else EFFECTIVE_BIAS_WARNING_OUTERMOST
    if effective is not None and abs(effective) > limit:
        role = "nested child" if entry["nested_child"] else "outermost basin"
        warnings.append(
            f"basin-fraction weighted area differs from the polygon by {effective:+.2%} "
            f"(> {limit:.0%} for a {role})")
    return warnings


def basin_area_entries(geometries, masks, frac, cell_area_m2):
    """Polygon and model area [km2] of each basin; masks: model catchments in basin order, weighted by frac."""
    weights = np.nan_to_num(np.asarray(frac, dtype=float), nan=0.0)
    children = nested_children(masks)
    entries = []
    for geom, mask, child in zip(geometries, masks, children):
        polygon = float(geom.area) / 1e6
        raw = float(np.count_nonzero(mask)) * cell_area_m2 / 1e6
        effective = float(weights[mask].sum()) * cell_area_m2 / 1e6
        entry = dict(
            polygon_area_km2=polygon,
            model_area_km2=raw,
            model_effective_area_km2=effective,
            true_area_bias=(raw / polygon - 1.0) if polygon > 0 else None,
            true_effective_area_bias=(effective / polygon - 1.0) if polygon > 0 else None,
            nested_child=bool(child),
        )
        entry["area_warnings"] = _area_warnings(entry)
        entries.append(entry)
    return entries


def area_summary(union, frac, cell_area_m2):
    """Whole-model area diagnostics; ``frac`` is NaN outside the clone."""
    inside = np.isfinite(frac)
    values = frac[inside]
    polygon = float(union.area) / 1e6
    raw = float(values.size) * cell_area_m2 / 1e6
    effective = float(values.sum()) * cell_area_m2 / 1e6
    return dict(
        polygon_area_km2=polygon,
        model_raw_area_km2=raw,
        model_effective_area_km2=effective,
        # f is the exact share of P in each clone cell, so the rest of P lies outside the model.
        polygon_area_outside_model_km2=max(0.0, polygon - effective),
        raw_bias=(raw / polygon - 1.0) if polygon > 0 else None,
        effective_bias=(effective / polygon - 1.0) if polygon > 0 else None,
        clone_cells=int(values.size),
        boundary_cells=int(np.count_nonzero(values < 1.0)),
        min_f=float(values.min()) if values.size else None,
        cells_f_zero=int(np.count_nonzero(values <= 0.0)),
        cell_area_km2=cell_area_m2 / 1e6,
    )


def read_clone(clone_path):
    """(clone mask, transform, shape) of a PCRaster/GDAL clone raster."""
    with rio.open(clone_path) as src:
        data = src.read(1, masked=True)
        transform, shape = src.transform, (src.height, src.width)
    if abs(transform.b) > 0 or abs(transform.d) > 0 or transform.e >= 0:
        raise ValueError(f"Clone grid must be north-up without rotation: {clone_path}")
    mask = ~np.ma.getmaskarray(data) & (np.ma.filled(data, 0) != 0)
    return mask, transform, shape


def write_fraction_map(path, frac, clone_path, epsg):
    """Write f as a PCRaster Scalar map on the clone grid (MV = -9999, projection set)."""
    import pcraster as pcr
    from osgeo import gdal, osr

    pcr.setclone(str(clone_path))
    values = np.where(np.isfinite(frac), frac, MISSING_VALUE).astype("float32")
    pcr.report(pcr.numpy2pcr(pcr.Scalar, np.ascontiguousarray(values), MISSING_VALUE), str(path))
    dataset = gdal.Open(str(path), gdal.GA_Update)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(int(epsg))
    dataset.SetProjection(srs.ExportToWkt())
    dataset = None


def write_polygons(union, crs, path, path84):
    """Dissolved basin polygon in the model CRS and in WGS84."""
    frame = gpd.GeoDataFrame({"name": ["basin_union"]}, geometry=[union], crs=crs)
    frame.to_file(path)
    frame.to_crs(4326).to_file(path84)


def station_catchments(ldd_path, station_path, clone_path):
    """{station id: boolean catchment grid} from the model LDD, or {} when unavailable."""
    if not (os.path.exists(ldd_path) and os.path.exists(station_path)):
        return {}
    import pcraster as pcr

    pcr.setclone(str(clone_path))
    ldd = pcr.readmap(str(ldd_path))
    station = pcr.readmap(str(station_path))
    ids = np.unique(pcr.pcr2numpy(pcr.scalar(station), 0).astype("int64"))
    catchments = {}
    for station_id in (int(v) for v in ids if v > 0):
        point = pcr.ifthen(pcr.scalar(station) == station_id, pcr.boolean(1))
        catchments[station_id] = pcr.pcr2numpy(pcr.catchment(ldd, point), 0) > 0
    return catchments


def fine_pit_area_km2(quality_path):
    """Largest fine-network pit area from flow_direction_quality.json (IHU only)."""
    if not quality_path or not os.path.exists(quality_path):
        return None
    try:
        areas = json.loads(Path(quality_path).read_text(encoding="utf-8"))["connectivity"]["pit_upstream_areas_km2"]
        return float(areas[0]) if areas else None
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None


def merge_quality_block(quality_path, diagnostics):
    """Merge the ``basin_area`` block into flow_direction_quality.json when it exists."""
    if not quality_path or not os.path.exists(quality_path):
        return False
    path = Path(quality_path)
    try:
        quality = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    block = {key: diagnostics[key] for key in (
        "method", "polygon_area_km2", "model_raw_area_km2", "model_effective_area_km2",
        "polygon_area_outside_model_km2", "raw_bias", "effective_bias", "boundary_cells",
        "min_f", "cells_f_zero", "fine_pit_area_km2", "stations")}
    for key in ("bridge_cells", "bridge_fraction", "bridge_area_km2"):  # clone-cover bridge cells only
        if key in diagnostics:
            block[key] = diagnostics[key]
    if quality.get("basin_area") == block:
        return True
    quality["basin_area"] = block
    path.write_text(json.dumps(quality, indent=2), encoding="utf-8")
    return True


def apply_bridge_fraction(frac, clone_mask, bridge_cells, bridge_fraction):
    """(frac, excess): the clone-cover bridge cells get bridge_fraction; excess is the fraction added [cells]."""
    frac = np.array(frac, dtype=float, copy=True)
    excess = 0.0
    for row, col in bridge_cells:
        if not (0 <= row < frac.shape[0] and 0 <= col < frac.shape[1]) or not clone_mask[row, col]:
            raise ValueError(f"Clone-cover bridge cell (row {row}, column {col}) is not a cell of clone.map; "
                             "flow_direction_quality.json and clone.map come from different builds "
                             "(rerun the routing stage).")
        value = max(float(frac[row, col]), float(bridge_fraction))
        excess += value - float(frac[row, col])
        frac[row, col] = value
    return frac, excess


def build_basin_fraction(basin_paths, epsg, clone_path, input_folder, model_res=None,
                         bridge_cells=None, bridge_fraction=None):
    """Write basin_fraction.map, basin_polygon(84).shp and basin_fraction.json; return the diagnostics.

    bridge_cells: (row, col) of the clone-cover bridge cells, which get max(f, bridge_fraction).
    """
    input_folder = Path(input_folder)
    crs = rio.crs.CRS.from_epsg(int(epsg))
    names = [Path(p).stem for p in basin_paths]
    geometries, union = load_basin_geometries(basin_paths, crs)
    clone_mask, transform, shape = read_clone(clone_path)
    if not clone_mask.any():
        raise ValueError(f"Clone map has no active cells: {clone_path}")
    cell_area = abs(transform.a * transform.e)
    frac = fraction_grid(union, shape, transform, clone_mask)
    bridge_excess = None
    if bridge_cells:
        frac, bridge_excess = apply_bridge_fraction(frac, clone_mask, bridge_cells, bridge_fraction)

    write_polygons(union, crs, input_folder / "basin_polygon.shp", input_folder / "basin_polygon84.shp")
    write_fraction_map(input_folder / "basin_fraction.map", frac, clone_path, epsg)

    quality_path = input_folder / "flow_direction_quality.json"
    diagnostics = dict(method=METHOD, projection=int(epsg), model_res=model_res,
                       basins=names, **area_summary(union, frac, cell_area))
    if bridge_excess is not None:
        diagnostics["bridge_cells"] = len(bridge_cells)
        diagnostics["bridge_fraction"] = float(bridge_fraction)
        diagnostics["bridge_area_km2"] = bridge_excess * cell_area / 1e6
        diagnostics["polygon_area_outside_model_km2"] = max(
            0.0, diagnostics["polygon_area_km2"] - (diagnostics["model_effective_area_km2"] - diagnostics["bridge_area_km2"]))
    diagnostics["fine_pit_area_km2"] = fine_pit_area_km2(quality_path)

    catchments = station_catchments(input_folder / "ldd.map", input_folder / "station.map", clone_path)
    stations = []
    ids = sorted(catchments)
    if catchments and ids == list(range(1, len(geometries) + 1)):
        entries = basin_area_entries(geometries, [catchments[i] for i in ids], frac, cell_area)
        for station_id, name, entry in zip(ids, names, entries):
            stations.append(dict(station_id=station_id, basin=name, **entry))
    else:
        if catchments:
            print(f"Basin fraction: station ids {ids} do not map one-to-one onto "
                  f"{len(geometries)} basin polygon(s); per-station polygon comparison skipped.")
        weights = np.nan_to_num(frac, nan=0.0)
        for station_id in ids:
            mask = catchments[station_id]
            stations.append(dict(
                station_id=station_id,
                model_area_km2=float(np.count_nonzero(mask)) * cell_area / 1e6,
                model_effective_area_km2=float(weights[mask].sum()) * cell_area / 1e6))
    diagnostics["stations"] = stations

    (input_folder / "basin_fraction.json").write_text(json.dumps(diagnostics, indent=2), encoding="utf-8")
    merge_quality_block(quality_path, diagnostics)
    print_summary(diagnostics)
    return diagnostics


def print_summary(diagnostics):
    print(f"Basin fraction: polygon {diagnostics['polygon_area_km2']:,.1f} km2, model raw {diagnostics['model_raw_area_km2']:,.1f} km2 "
          f"({diagnostics['raw_bias']:+.2%}), f-weighted {diagnostics['model_effective_area_km2']:,.1f} km2 ({diagnostics['effective_bias']:+.2%}); "
          f"boundary cells {diagnostics['boundary_cells']}, min f {diagnostics['min_f']:.4f}, cells with f = 0: {diagnostics['cells_f_zero']}")
    for station in diagnostics.get("stations", []):
        for warning in station.get("area_warnings", []):
            print(f"Basin fraction warning (station {station['station_id']} {station.get('basin', '')}): {warning}")

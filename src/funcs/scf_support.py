"""SCF support: cells, weights and elevation bands of the snow-cover fraction (SCF).

The simulated SCF and the MODIS SCF observation (Basin_delineator/delineator/modis_pixels.py) use the same
support, the in-basin non-glacier area of every model cell:
- w_land = f * (1 - g0), w_glac = f * g0, with f the basin fraction (1 without weighting) and g0 the summed
  FRAC_GLAC of the cell in glacier.csv (capped at 1); w_land = 0 where 1 - g0 <= SCF_MIN_NONGLAC_FRAC.
  Weights are in units of the cell area.
- N bands of equal non-glacier area from w_land-weighted elevation percentiles (dem.map); every clone cell
  gets one band.
Products: scf_bands.tif (Int16, 1..N, 0 outside the clone), scf_weights.tif (Float64, bands w_land and w_glac,
0 outside) and scf_support.json (edges, statistics, totals, scf_support_id).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np

from .elevation_bands import assign_elevation_bands, weighted_elevation_bands

VERSION = 1
METHOD = "equal_nonglacier_area_cells_v1"
# Must equal modules/snow.py SNOW_MIN_NONGLAC_FRAC.
SCF_MIN_NONGLAC_FRAC = 0.01

BANDS_FILE = "scf_bands.tif"
WEIGHTS_FILE = "scf_weights.tif"
SUPPORT_FILE = "scf_support.json"
OUTPUT_FILES = (BANDS_FILE, WEIGHTS_FILE, SUPPORT_FILE)
# Stage manifest: content SHA-256 of the model maps the support was built from.
MANIFEST_FILE = ".scf_support_manifest.json"
MANIFEST_VERSION = 1
MANIFEST_CONTENT_KEYS = ("clone", "dem", "model_id", "glacier_csv", "basin_fraction", "basin_polygon")
BANDS_NODATA = 0
WEIGHT_BANDS = ("w_land", "w_glac")
BAND_RULE = (
    "band i of cell = 1 + number of inner edges <= model-cell elevation (dem.map); inner edge k lies after "
    "the first distinct elevation whose cumulative w_land share reaches k/N, midway to the next distinct "
    "elevation (cm); outer bands open-ended; every clone cell gets a band"
)


class ScfSupportError(RuntimeError):
    """input/scf_support.json or its rasters are missing or stale."""


def file_sha256(path):
    """SHA-256 of a file's bytes."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def array_sha256(array, dtype):
    """SHA-256 of an array's values as little-endian ``dtype`` in C order (shape included)."""
    data = np.ascontiguousarray(np.asarray(array).astype(np.dtype(dtype).newbyteorder("<")))
    digest = hashlib.sha256(json.dumps(list(data.shape)).encode("ascii"))
    digest.update(data.tobytes())
    return digest.hexdigest()


def support_id(identity):
    """scf_support_id: SHA-256 of the canonical JSON (sorted keys, no spaces) of the identity block."""
    text = json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read_raster(path):
    """(values as float64 with NaN for missing values, transform, shape, crs) of band 1."""
    import rasterio

    with rasterio.open(path) as src:
        data = src.read(1, masked=True)
        values = np.ma.filled(data.astype(np.float64), np.nan)
        return values, src.transform, (src.height, src.width), src.crs


def _same_grid(path, shape, transform, clone_shape, clone_transform):
    if tuple(shape) != tuple(clone_shape) or not np.allclose(
            tuple(transform)[:6], tuple(clone_transform)[:6], rtol=0.0, atol=1e-6):
        raise ScfSupportError(f"{path} is not on the clone.map grid; rerun the preprocess stages that write it.")


def read_clone_mask(clone_path):
    """(clone mask, transform, shape, crs); a cell is in the clone when it holds a non-zero value."""
    values, transform, shape, crs = _read_raster(clone_path)
    if abs(transform.b) > 0 or abs(transform.d) > 0 or transform.e >= 0:
        raise ScfSupportError(f"Clone grid must be north-up without rotation: {clone_path}")
    mask = np.isfinite(values) & (np.nan_to_num(values, nan=0.0) != 0)
    return mask, transform, shape, crs


def cell_glacier_fraction(glacier_csv, model_id_path, clone_mask, transform):
    """(g0 grid, info): summed FRAC_GLAC of each cell's MOD_ID rows, capped at 1; 0 without glacier rows."""
    import pandas as pd

    shape = clone_mask.shape
    g0 = np.zeros(shape, dtype=np.float64)
    info = {"glacier_csv": os.path.exists(glacier_csv), "rows": 0, "clone_cells_with_glacier": 0,
            "cells_capped_at_1": 0, "basin_frac_column": False}
    if not info["glacier_csv"]:
        return g0, info
    table = pd.read_csv(glacier_csv)
    info["rows"] = int(len(table))
    info["basin_frac_column"] = "BASIN_FRAC" in table.columns
    if table.empty:
        return g0, info
    missing = [col for col in ("MOD_ID", "FRAC_GLAC") if col not in table.columns]
    if missing:
        raise ScfSupportError(f"{glacier_csv} has no column(s) {missing}; rerun the glacier stage.")
    if not os.path.exists(model_id_path):
        raise ScfSupportError(f"{model_id_path} is missing but {glacier_csv} has glacier rows; rerun the glacier stage.")
    ids, id_transform, id_shape, _ = _read_raster(model_id_path)
    _same_grid(model_id_path, id_shape, id_transform, shape, transform)
    mod_id = pd.to_numeric(table["MOD_ID"], errors="coerce")
    frac = pd.to_numeric(table["FRAC_GLAC"], errors="coerce").fillna(0.0)
    per_cell = frac[mod_id.notna()].groupby(mod_id[mod_id.notna()].astype(np.int64)).sum()
    cell_ids = np.where(clone_mask & np.isfinite(ids), ids, -1).astype(np.int64)
    lookup = pd.Series(per_cell.to_numpy(dtype=np.float64), index=per_cell.index.to_numpy(dtype=np.int64))
    values = pd.Series(cell_ids.ravel()).map(lookup).to_numpy(dtype=np.float64)
    total = np.where(np.isfinite(values), values, 0.0).reshape(shape)
    total = np.where(clone_mask, total, 0.0)
    info["cells_capped_at_1"] = int(np.count_nonzero(total > 1.0))
    g0 = np.clip(total, 0.0, 1.0)
    info["clone_cells_with_glacier"] = int(np.count_nonzero(g0 > 0))
    return g0, info


def glacier_csv_has_basin_frac(glacier_csv):
    """True when glacier.csv has a BASIN_FRAC column (clipped to the basin polygon)."""
    import pandas as pd

    columns = pd.read_csv(glacier_csv, nrows=0).columns
    return any(str(c).strip().lower() == "basin_frac" for c in columns)


def _warn(message):
    try:
        from funcs import run_log
        run_log.warn(message)
    except ImportError:
        print("WARNING: " + message)


def check_basin_frac_column(glacier_csv, model_id_path, frac, clone_mask, transform, tolerance=1e-3):
    """With basin-fraction weighting, glacier.csv must be the basin-clipped table of this basin_fraction.map."""
    import pandas as pd

    if not os.path.exists(glacier_csv):
        return
    table = pd.read_csv(glacier_csv)
    if table.empty:
        return
    if "BASIN_FRAC" not in table.columns:
        raise ScfSupportError(
            f"Basin-fraction weighting is on, but {glacier_csv} has no BASIN_FRAC column: FRAC_GLAC would not be "
            "relative to the in-basin cell area. Rebuild the glacier inputs ([General] prepare_glacier = yes).")
    ids, id_transform, id_shape, _ = _read_raster(model_id_path)
    _same_grid(model_id_path, id_shape, id_transform, clone_mask.shape, transform)
    cell_ids = np.where(clone_mask & np.isfinite(ids), ids, -1).astype(np.int64).ravel()
    f_by_id = pd.Series(np.where(clone_mask, frac, np.nan).ravel(), index=cell_ids)
    f_by_id = f_by_id[f_by_id.index >= 0]
    f_by_id = f_by_id[~f_by_id.index.duplicated()]
    mod_id = pd.to_numeric(table["MOD_ID"], errors="coerce")
    rows = table[mod_id.isin(f_by_id.index)]
    if rows.empty:
        return
    expected = f_by_id.loc[pd.to_numeric(rows["MOD_ID"]).astype(np.int64)].to_numpy(dtype=float)
    recorded = pd.to_numeric(rows["BASIN_FRAC"], errors="coerce").to_numpy(dtype=float)
    bad = ~(np.abs(recorded - expected) <= tolerance)
    if bad.any():
        raise ScfSupportError(
            f"{int(bad.sum())} glacier.csv row(s) have a BASIN_FRAC that differs from basin_fraction.map by more "
            f"than {tolerance:g}: glacier.csv was built for another basin fraction. Rebuild the glacier inputs "
            "([General] prepare_glacier = yes).")


def support_weights(frac, g0, clone_mask):
    """(w_land, w_glac, sliver) on the clone grid; the sliver test is in float32, as in modules/snow.py."""
    frac = np.where(clone_mask, np.asarray(frac, dtype=np.float64), 0.0)
    g0 = np.where(clone_mask, np.clip(np.asarray(g0, dtype=np.float64), 0.0, 1.0), 0.0)
    g32 = g0.astype(np.float32)
    nonglac32 = np.maximum(np.float32(1.0) - g32, np.float32(0.0))
    sliver = clone_mask & (g32 > 0) & (nonglac32 <= np.float32(SCF_MIN_NONGLAC_FRAC))
    w_land = np.where(clone_mask & ~sliver, frac * (1.0 - g0), 0.0)
    w_glac = np.where(clone_mask, frac * g0, 0.0)
    return w_land, w_glac, sliver


def _write_bands(path, bands, transform, crs):
    import rasterio

    with rasterio.open(path, "w", driver="GTiff", height=bands.shape[0], width=bands.shape[1], count=1,
                       dtype="int16", nodata=BANDS_NODATA, transform=transform, crs=crs,
                       compress="deflate") as dst:
        dst.write(bands.astype(np.int16), 1)
        dst.set_band_description(1, "scf_band")


def _write_weights(path, w_land, w_glac, transform, crs):
    import rasterio

    with rasterio.open(path, "w", driver="GTiff", height=w_land.shape[0], width=w_land.shape[1], count=2,
                       dtype="float64", transform=transform, crs=crs, compress="deflate") as dst:
        dst.write(w_land.astype(np.float64), 1)
        dst.write(w_glac.astype(np.float64), 2)
        for index, name in enumerate(WEIGHT_BANDS, start=1):
            dst.set_band_description(index, name)


def _read_products(folder):
    """(bands int16 array, weights float64 array (2, H, W)) as written by build_scf_support."""
    import rasterio

    with rasterio.open(folder / BANDS_FILE) as src:
        bands = src.read(1)
    with rasterio.open(folder / WEIGHTS_FILE) as src:
        weights = src.read()
    return bands, weights


def _glaciershp_signature(glaciershp):
    text = "" if glaciershp is None else str(glaciershp).strip()
    if not text:
        return {"path": "", "name": "", "exists": False, "size": None, "mtime_ns": None}
    path = os.path.abspath(os.path.expanduser(text))
    exists = os.path.exists(path)
    stat = os.stat(path) if exists else None
    return {"path": path, "name": os.path.basename(path), "exists": exists,
            "size": int(stat.st_size) if stat else None, "mtime_ns": int(stat.st_mtime_ns) if stat else None}


def _band_statistics(bands, dem, w_land, w_glac, frac, clone_mask, lower, upper, cell_area_km2):
    total_land = float(w_land.sum())
    rows = []
    for index in range(1, len(lower) + 1):
        member = clone_mask & (bands == index)
        land = w_land[member]
        with_land = land > 0
        z = dem[member]
        rows.append({
            "band": index,
            "lower": float(lower[index - 1]),
            "upper": float(upper[index - 1]),
            "cells": int(np.count_nonzero(member)),
            "cells_with_nonglacier_area": int(np.count_nonzero(with_land)),
            "nonglacier_area_km2": float(land.sum()) * cell_area_km2,
            "glacier_area_km2": float(w_glac[member].sum()) * cell_area_km2,
            "in_basin_area_km2": float(frac[member].sum()) * cell_area_km2,
            "nonglacier_share": float(land.sum()) / total_land if total_land > 0 else 0.0,
            "mean_elevation_m": float((land * z).sum() / land.sum()) if land.sum() > 0 else None,
            "min_elevation_m": float(z[with_land].min()) if with_land.any() else None,
            "max_elevation_m": float(z[with_land].max()) if with_land.any() else None,
        })
    return rows


def build_scf_support(input_folder, n_bands, basin_weighting, glaciershp="", epsg=None):
    """Write scf_bands.tif, scf_weights.tif and scf_support.json from the model inputs; return the support."""
    from rasterio.crs import CRS

    folder = Path(input_folder)
    n_bands = int(n_bands)
    clone_path = folder / "clone.map"
    clone_mask, transform, shape, clone_crs = read_clone_mask(clone_path)
    if not clone_mask.any():
        raise ScfSupportError(f"{clone_path} has no active cell.")
    crs = CRS.from_epsg(int(epsg)) if epsg not in (None, "") else clone_crs
    cell_area_m2 = abs(transform.a * transform.e)
    cell_area_km2 = cell_area_m2 / 1e6

    dem_path = folder / "dem.map"
    dem, dem_transform, dem_shape, _ = _read_raster(dem_path)
    _same_grid(dem_path, dem_shape, dem_transform, shape, transform)
    missing_dem = clone_mask & ~np.isfinite(dem)
    if missing_dem.any():
        raise ScfSupportError(f"{dem_path} has no elevation in {int(missing_dem.sum())} clone cell(s).")

    polygon = folder / "basin_polygon.shp"
    if basin_weighting:
        frac_path = folder / "basin_fraction.map"
        missing = [str(p) for p in (frac_path, polygon) if not p.exists()]
        if missing:
            raise ScfSupportError(f"Basin-fraction weighting is on but {missing} are missing; "
                                  "run create_basin_fraction() first.")
        frac, frac_transform, frac_shape, _ = _read_raster(frac_path)
        _same_grid(frac_path, frac_shape, frac_transform, shape, transform)
        if np.any(clone_mask & ~np.isfinite(frac)):
            raise ScfSupportError(f"{frac_path} has no value in some clone cells.")
        frac = np.where(clone_mask, np.clip(frac, 0.0, 1.0), 0.0)
        domain = {"type": "basin_polygon", "file": "basin_polygon.shp", "file84": "basin_polygon84.shp",
                  "shp_sha256": file_sha256(polygon)}
        domain_identity = {"type": "basin_polygon", "shp_sha256": domain["shp_sha256"]}
    else:
        frac = np.where(clone_mask, 1.0, 0.0)
        domain = {"type": "clone_cells", "file": BANDS_FILE,
                  "description": "union of the clone cells (scf_bands.tif > 0); basin-fraction weighting off"}
        domain_identity = {"type": "clone_cells"}

    glacier_csv = folder / "glacier.csv"
    model_id = folder / "model_ID.map"
    g0, glacier_info = cell_glacier_fraction(str(glacier_csv), str(model_id), clone_mask, transform)
    if basin_weighting and glacier_info["rows"]:
        check_basin_frac_column(str(glacier_csv), str(model_id), frac, clone_mask, transform)
    elif not basin_weighting and glacier_info["rows"] and glacier_csv_has_basin_frac(str(glacier_csv)):
        raise ScfSupportError(
            f"{glacier_csv} carries a BASIN_FRAC column (glaciers clipped to the basin polygon) but basin-fraction "
            "weighting is off: the whole-cell SCF support would count the clipped glacier area as whole cells. "
            "Set [General] basin_fraction_weighting = yes, or prepare_glacier = yes to rebuild whole-cell glaciers.")
    w_land, w_glac, sliver = support_weights(frac, g0, clone_mask)

    lower, upper = weighted_elevation_bands(dem[clone_mask], w_land[clone_mask], n_bands)
    bands = np.zeros(shape, dtype=np.int16)
    bands[clone_mask] = assign_elevation_bands(dem[clone_mask], lower, upper).astype(np.int16)

    glacier_mask = "rgi" if float(w_glac.sum()) > 0 else "none"
    shp = _glaciershp_signature(glaciershp)
    if glacier_mask == "rgi" and not shp["exists"]:
        _warn(f"the model has glacier area but [Database] glaciershp ({shp['path'] or 'blank'}) is not "
              "found; the SCF observation needs these RGI outlines to leave out glacier pixels.")

    _write_bands(folder / BANDS_FILE, bands, transform, crs)
    _write_weights(folder / WEIGHTS_FILE, w_land, w_glac, transform, crs)
    bands_read, weights_read = _read_products(folder)

    epsg_value = crs.to_epsg() if crs is not None else None
    grid = {"epsg": epsg_value, "width": int(shape[1]), "height": int(shape[0]),
            "geotransform": [float(v) for v in transform.to_gdal()], "cell_area_m2": float(cell_area_m2)}
    identity = {
        "version": VERSION,
        "method": METHOD,
        "n_bands": n_bands,
        "bands_lower": [float(v) for v in lower],
        "bands_upper": [float(v) for v in upper],
        "grid": {key: grid[key] for key in ("epsg", "width", "height", "geotransform")},
        "scf_bands_sha256": array_sha256(bands_read, "int16"),
        "scf_weights_sha256": array_sha256(weights_read, "float64"),
        "domain": domain_identity,
        "glacier_mask": glacier_mask,
        "glaciershp": {"name": shp["name"], "size": shp["size"]} if glacier_mask == "rgi" else None,
        "sliver": SCF_MIN_NONGLAC_FRAC,
    }

    band_stats = _band_statistics(bands, dem, w_land, w_glac, frac, clone_mask, lower, upper, cell_area_km2)
    land_total = float(w_land.sum())
    totals = {
        "clone_cells": int(clone_mask.sum()),
        "cells_with_nonglacier_area": int(np.count_nonzero(w_land > 0)),
        "sliver_cells": int(sliver.sum()),
        "sliver_nonglacier_area_km2": float((frac * (1.0 - g0))[sliver].sum()) * cell_area_km2,
        "nonglacier_area_km2": land_total * cell_area_km2,
        "glacier_area_km2": float(w_glac.sum()) * cell_area_km2,
        "in_basin_area_km2": float(frac[clone_mask].sum()) * cell_area_km2,
        "mean_nonglacier_elevation_m": float((w_land * np.nan_to_num(dem)).sum() / land_total),
        "glacier_rows": glacier_info["rows"],
        "clone_cells_with_glacier": glacier_info["clone_cells_with_glacier"],
        "cells_glacier_fraction_capped": glacier_info["cells_capped_at_1"],
    }

    support = {
        "version": VERSION,
        "method": METHOD,
        "scf_support_id": support_id(identity),
        "n_bands": n_bands,
        "bands_lower": identity["bands_lower"],
        "bands_upper": identity["bands_upper"],
        "band_rule": BAND_RULE,
        "files": {"scf_bands": BANDS_FILE, "scf_weights": WEIGHTS_FILE, "weight_bands": list(WEIGHT_BANDS),
                  "scf_bands_nodata": BANDS_NODATA},
        "grid": grid,
        "domain": domain,
        "basin_weighting": bool(basin_weighting),
        "glacier_mask": glacier_mask,
        "glaciershp": shp,
        "glacier_csv_sha256": file_sha256(glacier_csv) if glacier_csv.exists() else "",
        "sliver": SCF_MIN_NONGLAC_FRAC,
        "dem": "dem.map",
        "bands": band_stats,
        "totals": totals,
        "scf_support_id_inputs": identity,
    }
    (folder / SUPPORT_FILE).write_text(json.dumps(support, indent=2), encoding="utf-8")
    print_summary(support)
    return support


def read_scf_support(input_folder, n_bands=None, verify=True):
    """scf_support.json of a model input folder; ScfSupportError when missing, stale or of another band number."""
    folder = Path(input_folder)
    path = folder / SUPPORT_FILE
    rerun = "rerun the SPHY preprocess (stage create_scf_support)"
    if not path.exists():
        raise ScfSupportError(f"{path} is missing; {rerun}.")
    try:
        support = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ScfSupportError(f"{path} cannot be read ({exc}); {rerun}.") from exc
    if support.get("version") != VERSION or support.get("method") != METHOD:
        raise ScfSupportError(f"{path} is version {support.get('version')!r} / method {support.get('method')!r}, "
                              f"expected {VERSION} / {METHOD}; {rerun}.")
    missing = [name for name in (BANDS_FILE, WEIGHTS_FILE) if not (folder / name).exists()]
    if missing:
        raise ScfSupportError(f"{missing} missing in {folder}; {rerun}.")
    if verify:
        identity = support.get("scf_support_id_inputs") or {}
        bands, weights = _read_products(folder)
        if (identity.get("scf_bands_sha256") != array_sha256(bands, "int16")
                or identity.get("scf_weights_sha256") != array_sha256(weights, "float64")
                or support.get("scf_support_id") != support_id(identity)):
            raise ScfSupportError(f"{BANDS_FILE} / {WEIGHTS_FILE} do not match {path} (scf_support_id); {rerun}.")
    if n_bands is not None and int(n_bands) != int(support["n_bands"]):
        raise ScfSupportError(f"{path} has {support['n_bands']} SCF band(s) but statistic_bands_number = {n_bands}; "
                              f"{rerun}.")
    return support


def support_change_reason(input_folder, n_bands=None):
    """Why the SCF support cannot serve the observations (stale support or changed model maps), or None."""
    folder = Path(input_folder)
    try:
        read_scf_support(folder, n_bands=n_bands)
    except ScfSupportError as exc:
        return str(exc)
    path = folder / MANIFEST_FILE
    if not path.exists():
        return f"{path.name} is missing (SCF support of an interrupted preprocess)"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"{path.name} unreadable: {exc}"
    if (manifest.get("stage"), manifest.get("version"), manifest.get("method")) != (
            "scf_support", MANIFEST_VERSION, METHOD):
        return (f"{path.name} is stage {manifest.get('stage')!r} version {manifest.get('version')!r} / method "
                f"{manifest.get('method')!r}, expected scf_support {MANIFEST_VERSION} / {METHOD}")
    if n_bands is not None and str(manifest.get("n_bands")) != str(int(n_bands)):
        return f"{path.name} records {manifest.get('n_bands')} band(s), statistic_bands_number = {n_bands}"
    for key in MANIFEST_CONTENT_KEYS:
        entry = manifest.get(key)
        if not isinstance(entry, dict) or "file" not in entry:
            continue  # e.g. {"enabled": false} without basin-fraction weighting
        current = folder / str(entry["file"])
        digest = file_sha256(current) if current.exists() else ""
        if digest != entry.get("sha256"):
            return f"{entry['file']} changed after the SCF support was built"
    return None


def print_summary(support):
    totals = support["totals"]
    print(f"SCF support ({support['method']}, {support['n_bands']} band(s), glacier mask {support['glacier_mask']}, "
          f"domain {support['domain']['type']}): non-glacier {totals['nonglacier_area_km2']:,.1f} km2 in "
          f"{totals['cells_with_nonglacier_area']} of {totals['clone_cells']} clone cells, glacier "
          f"{totals['glacier_area_km2']:,.1f} km2, {totals['sliver_cells']} sliver cell(s); "
          f"id {support['scf_support_id'][:12]}")
    for band in support["bands"]:
        print(f"  band {band['band']}: {band['lower']:.2f}-{band['upper']:.2f} m, {band['cells']} cells, "
              f"non-glacier {band['nonglacier_area_km2']:,.1f} km2 ({band['nonglacier_share']:.1%})")

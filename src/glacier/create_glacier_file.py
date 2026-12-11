"""Glacier inputs of a SPHY model.

Arguments: clone_map high_dem model_dem glacier_shp dbcover_shp ice_depth outpath glacier_resolution
program_path [basin_polygon_shp basin_fraction_map]

Outputs in outpath:
- glacier.csv: one row per (model cell MOD_ID, glacier GLAC_ID, surface DEBRIS 0 clean / 1 debris) with
  GLAC_H, ICE_DEPTH [m w.e.] and FRAC_GLAC of that row's own high-resolution pixels.
- model_ID.map, model_ID2.map (cells with glacier), dem_without_gla.tif / dem_without_gla84.tif.
- ID_Glacier_Relation_with_RGI.csv, glacier_inventory.json, glacier_ice_thickness_fill.json.
- glacier_clip_summary.json (basin clipping only).

With basin clipping (argv[10] = basin polygon in the model CRS, argv[11] = basin_fraction.map) only the
pixels inside the polygon count: FRAC_GLAC is relative to the in-basin part of the cell and glacier.csv
gets BASIN_FRAC, so the row glacier area is FRAC_GLAC * BASIN_FRAC * cell area.
A model without glaciers gets a glacier.csv with its header only (the preprocess sets GlacFLAG = 0).
"""

import pcraster as pcr
import rasterio
import numpy as np
from osgeo import gdal, gdalconst
import os
import hashlib
import json
import pandas as pd
import fiona
import sys
import shutil
import uuid
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import geopandas as gpd
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from glacier_sources import (
    DEFAULT_ICE_THICKNESS_PRODUCT,
    RGI_ID_FORMATS,
    inventory_of_rgiid as _inventory_of_rgiid,
    ice_thickness_product as _ice_thickness_product,
    nan_to_nodata as _nan_to_nodata,
    outline_inventory as _outline_inventory,
)
from hydroforcing.user_inputs import DEBRIS_BUILD_MARGIN_DEG  # noqa: E402
from glacier_table import (
    ICE_DENSITY,
    aggregate_glacier_cells,
    finalize_glacier_result_table,
    model_ids_from_clone,
)


def tif_to_map(infile, outfile, pcr_type='nominal', gdal_type=gdalconst.GDT_Float64):
    """Convert a GeoTIFF to a PCRaster map of type pcr_type."""
    tmp_map = outfile + "_tmp.map"
    gdal.Translate(tmp_map, infile, outputType=gdal_type)
    if pcr_type == 'nominal':
        pcr.report(pcr.nominal(tmp_map), outfile)
    elif pcr_type == 'scalar':
        pcr.report(pcr.scalar(tmp_map), outfile)
    elif pcr_type == 'boolean':
        pcr.report(pcr.boolean(tmp_map), outfile)
    else:
        raise ValueError(f"Unsupported pcr_type: {pcr_type}")
    if os.path.exists(tmp_map):
        os.remove(tmp_map)

clone_map = sys.argv[1]
high_dem = sys.argv[2]
model_dem = sys.argv[3]
glacier_shp = sys.argv[4]
dbcover_shp = sys.argv[5]
ice_depth = sys.argv[6]
outpath = sys.argv[7]
high_res = int(sys.argv[8])
program_path = sys.argv[9]
basin_polygon_shp = sys.argv[10] if len(sys.argv) > 10 and str(sys.argv[10]).strip() else None
basin_fraction_map = sys.argv[11] if len(sys.argv) > 11 and str(sys.argv[11]).strip() else None
if (basin_polygon_shp is None) != (basin_fraction_map is None):
    raise ValueError("Basin clipping needs both argv[10] (basin_polygon.shp) and argv[11] (basin_fraction.map).")
BASIN_CLIP = basin_polygon_shp is not None

GLACIER_INVENTORY = _outline_inventory(glacier_shp)
ICE_THICKNESS_PRODUCT = _ice_thickness_product(ice_depth)


def _upload_record(path):
    """The upload_source.json record next to a website upload, or None."""
    sidecar = Path(str(path)).with_name('upload_source.json')
    try:
        record = json.loads(sidecar.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) and record.get('source') == 'user_upload' else None


def _debris_cover_record(path):
    """Source of the debris cover polygons for glacier_inventory.json."""
    record = {"name": os.path.basename(str(path)),
              "size": os.path.getsize(path) if os.path.isfile(path) else None}
    upload = _upload_record(path)
    if upload is None:
        return {**record, "source": "database", "label": "Scherler et al. 2018"}
    summary = upload.get("report_summary") or {}
    return {**record, "source": "user_upload", "label": "User upload", "original_name": upload.get("file_name"),
            "sha256": upload.get("sha256"), "polygons_in_model_box": summary.get("polygons_in_model_box"),
            "area_km2_in_model_box": summary.get("area_km2_in_model_box")}


def _ice_thickness_record(path):
    """Source of the ice thickness for glacier_inventory.json; an upload is used without rescaling."""
    record = {"name": os.path.basename(str(path)),
              "size": os.path.getsize(path) if os.path.isfile(path) else None}
    upload = _upload_record(path)
    if upload is None:
        return {**record, "source": "database", "label": ICE_THICKNESS_PRODUCT}
    summary = upload.get("report_summary") or {}
    return {**record, "source": "user_upload", "label": "User upload", "original_name": upload.get("file_name"),
            "sha256": upload.get("sha256"), "glacier_coverage_percent": summary.get("glacier_coverage_percent")}


def _debris_cache_root(path, shared_root, build_folder):
    """Projected debris polygons of an upload stay in the build folder, removed after the stage."""
    return Path(build_folder) if _upload_record(path) else shared_root


def _write_glacier_inventory():
    """glacier_inventory.json: inventory of the model glaciers (local_glacier_gmb.model_glacier_inventory)."""
    prefix, _, label = RGI_ID_FORMATS[GLACIER_INVENTORY]
    record = {
        "inventory": GLACIER_INVENTORY,
        "inventory_label": label,
        "rgi_id_prefix": prefix,
        "glaciershp": {"name": os.path.basename(str(glacier_shp)),
                       "size": os.path.getsize(glacier_shp) if os.path.isfile(glacier_shp) else None},
        "ice_thickness_product": ICE_THICKNESS_PRODUCT,
        "ice_thickness": _ice_thickness_record(ice_depth),
        "debris_cover": _debris_cover_record(dbcover_shp),
    }
    with open(os.path.join(outpath, 'glacier_inventory.json'), 'w', encoding='utf-8') as handle:
        json.dump(record, handle, indent=2)
        handle.write("\n")


def _append_template_utilities(path):
    base = Path(str(path).strip()).expanduser().resolve()
    candidates = [
        base / "mother_template" / "sphymodel" / "utilities",
        base.parent / "mother_template" / "sphymodel" / "utilities",
    ]
    for candidate in candidates:
        if candidate.is_dir():
            sys.path.append(str(candidate))
            return
    raise FileNotFoundError("mother_template/sphymodel utilities folder was not found from program_path: {}".format(path))


_append_template_utilities(program_path)
import geo_process


KNOWN_VECTOR_WARNING_PATTERNS = (
    r".*organizePolygons\(\) received an unexpected geometry.*",
    r".*cannot be translated to Simple Geometry.*",
)


def _read_vector_quiet(path, bbox=None):
    layer = None
    if str(path).lower().endswith(".gpkg"):
        layers = fiona.listlayers(path)
        layer = layers[0] if layers else None
    with warnings.catch_warnings():
        for pattern in KNOWN_VECTOR_WARNING_PATTERNS:
            warnings.filterwarnings("ignore", message=pattern, category=RuntimeWarning)
        if layer:
            return gpd.read_file(path, layer=layer, bbox=bbox)
        return gpd.read_file(path, bbox=bbox)


def _clean_polygon_gdf(gdf, label):
    before_count = len(gdf)
    gdf = gdf[gdf.geometry.notna()].copy()
    gdf = gdf[~gdf.geometry.is_empty].copy()
    if gdf.empty:
        print(f"Warning: {label} vector clip is empty after dropping empty geometries.")
        return gdf

    invalid_before = int((~gdf.geometry.is_valid).sum())
    gdf["geometry"] = gdf.geometry.make_valid()
    gdf = geo_process._keep_polygon_features(gdf)
    gdf = gdf[gdf.geometry.notna()].copy()
    gdf = gdf[~gdf.geometry.is_empty].copy()
    gdf = gdf[gdf.geometry.is_valid].copy()

    if invalid_before or len(gdf) != before_count:
        # Multi-part geometries are split into parts, so the row count can grow.
        print(
            f"Cleaned {label} vector geometries: {invalid_before} invalid repaired, "
            f"{before_count} feature(s) in -> {len(gdf)} polygon part(s) out"
        )
    return gdf


def _source_stamp(path):
    p = Path(path).expanduser().resolve()
    st = p.stat()
    return {
        "path": str(p),
        "size": int(st.st_size),
        "mtime_ns": int(st.st_mtime_ns),
    }


def _vector_cache_root(program_path):
    override = os.environ.get("SPHY_GLACIER_VECTOR_CACHE", "").strip()
    if override:
        root = Path(override).expanduser()
    else:
        root = Path(program_path).expanduser().resolve() / "cachefolder" / "glacier_vector"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _cache_key(label, source_path, bbox_4326, dst_crs):
    payload = {
        "label": label,
        "source": _source_stamp(source_path),
        "bbox_4326": [round(float(v), 6) for v in bbox_4326],
        "dst_crs": str(dst_crs),
        "version": 1,
    }
    raw = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:20], payload


def _cached_projected_vector(source_path, label, bbox_4326, dst_crs, cache_root):
    """Polygons of source_path inside bbox_4326, cleaned and projected to dst_crs (cached); None if empty."""
    key, manifest = _cache_key(label, source_path, bbox_4326, dst_crs)
    cache_dir = cache_root / f"{label}_{key}"
    cached_shp = cache_dir / f"{label}_projected.shp"
    manifest_path = cache_dir / "manifest.json"

    if cached_shp.exists() and manifest_path.exists():
        print(f"Using cached {label} vector: {cached_shp}")
        return str(cached_shp)

    # Written in a private folder and renamed into place, so parallel builds never see a partial cache.
    work_dir = cache_root / f"{label}_{key}.tmp-{uuid.uuid4().hex}"
    work_dir.mkdir(parents=True, exist_ok=True)
    print(f"Creating cached {label} vector: {cached_shp}")
    try:
        gdf = _read_vector_quiet(source_path, bbox=tuple(bbox_4326))
        if gdf.crs is None:
            gdf = gdf.set_crs("EPSG:4326")
        gdf = _clean_polygon_gdf(gdf, label)
        if gdf.empty:
            print(f"No {label} polygons in the model box {bbox_4326}.")
            return None

        gdf = gdf.to_crs(dst_crs)
        gdf = _clean_polygon_gdf(gdf, label)
        gdf.to_file(work_dir / cached_shp.name, engine="fiona")
        with open(work_dir / manifest_path.name, "w", encoding="utf-8") as fp:
            json.dump(manifest, fp, indent=2, sort_keys=True)
        try:
            os.rename(work_dir, cache_dir)
        except OSError:
            if cached_shp.exists() and manifest_path.exists():
                print(f"Another build finished the same {label} cache first; using it.")
            else:
                raise
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
    return str(cached_shp)


GLACIER_TABLE_COLUMNS = ["U_ID", "MOD_ID", "GLAC_ID", "MOD_H", "GLAC_H", "DEBRIS", "FRAC_GLAC", "ICE_DEPTH"]


def _clone_model_ids():
    """MOD_IDs of the model clone (input/clone.map next to the outputs); None without clone.map.

    The script runs on box_clone.map, the whole clone rectangle, so cells outside the model clone are dropped.
    """
    source = os.path.join(outpath, 'clone.map')
    if not os.path.exists(source):
        return None
    with rasterio.open(source) as dataset:
        ids = model_ids_from_clone(dataset.read(1, masked=True), fix_nodata)
    if ids.shape != (mod_info['nrow'], mod_info['ncol']):
        raise ValueError(f"{source} grid {ids.shape} does not match the glacier clone grid.")
    return set(ids[ids > 0].astype(int).tolist())


def _write_glacier_free_outputs(reason):
    """Outputs of a model without glaciers; the SPHY preprocess then sets GlacFLAG = 0."""
    print(f"No glaciers in the model ({reason}): writing an empty glacier.csv; "
          "dem_without_gla.tif = model DEM; the glacier module is switched off (GlacFLAG = 0).")
    empty_ids = np.full((mod_info['nrow'], mod_info['ncol']), float(fix_nodata))
    empty_tif = os.path.join(junk_dir, 'model_ID2.tif')
    geo_process.numpy_to_tiff(empty_ids, empty_tif, mod_info['extent'], mod_info['ncol'],
                              mod_info['nrow'], mod_info['crs'], nodata=fix_nodata)
    tif_to_map(empty_tif, os.path.join(junk_dir, 'model_ID2.map'), pcr_type='nominal')
    dem_without = os.path.join(junk_dir, 'dem_without_gla.tif')
    geo_process.reverse_mask_data(model_dem, empty_tif, dem_without)
    srs = geo_process.get_mapinfo(dem_without)
    gdal.Warp(os.path.join(junk_dir, 'dem_without_gla84.tif'), dem_without,
              format='GTiff', srcSRS=srs['crs'], dstSRS='EPSG:4326')
    columns = GLACIER_TABLE_COLUMNS + (["BASIN_FRAC"] if BASIN_CLIP else []) + ['O1region', 'ID_RGI']
    pd.DataFrame(columns=columns).to_csv(os.path.join(outpath, 'glacier.csv'), index=False)
    pd.DataFrame(columns=['ID_ROW', 'O1region', 'ID_RGI', 'RGIId']).to_csv(
        os.path.join(outpath, 'ID_Glacier_Relation_with_RGI.csv'), index=False)
    _write_glacier_inventory()
    for name in ('model_ID.map', 'model_ID2.map', 'dem_without_gla.tif', 'dem_without_gla84.tif'):
        shutil.copy(os.path.join(junk_dir, name), os.path.join(outpath, name))
    summary = {"glacier_cells": 0, "cells_without_thickness": 0, "filled_fraction": 0.0,
               "note": f"glacier-free model: {reason}"}
    with open(os.path.join(outpath, 'glacier_ice_thickness_fill.json'), 'w', encoding='utf-8') as handle:
        json.dump(summary, handle, indent=2)
    clip_summary = os.path.join(outpath, 'glacier_clip_summary.json')
    if BASIN_CLIP:
        with open(clip_summary, 'w', encoding='utf-8') as handle:
            json.dump({"method": "glacier-free model", "reason": reason,
                       "clipped": {"glacier_area_km2": 0.0, "glacier_count": 0,
                                   "model_reference_area_km2": 0.0}}, handle, indent=2)
    elif os.path.exists(clip_summary):
        os.remove(clip_summary)
    shutil.rmtree(junk_dir)
    print('Glacier file preparation done (no glaciers)!')
    sys.stdout.flush()
    sys.exit(0)


def _write_zero_raster_like(reference_tif, out_tif):
    """A 0-valued raster on the grid of reference_tif (debris cover without polygons)."""
    with rasterio.open(reference_tif) as ref:
        profile = ref.profile.copy()
        profile.update(dtype='float64', nodata=None, count=1)
        with rasterio.open(out_tif, 'w', **profile) as dst:
            dst.write(np.zeros((ref.height, ref.width), dtype='float64'), 1)


junk_dir = os.path.join(outpath, 'glacier_junkdir')
try:
    shutil.rmtree(junk_dir)
except FileNotFoundError:
    pass
os.mkdir(junk_dir)

clone_map = geo_process.translate_to_tif(clone_map, outputType=gdalconst.GDT_Byte)
model_dem = geo_process.translate_to_tif(model_dem, outputType=gdalconst.GDT_Float64)

fix_nodata = -9999
mod_info = geo_process.get_mapinfo(clone_map)

high_res_pixels = mod_info['nrow'] * mod_info['ncol'] * (mod_info['xres'] / high_res) ** 2
if high_res_pixels > 2147483647:
    raise ValueError(
        f"The high-resolution glacier grid would have {high_res_pixels:.3g} pixels (> 2^31 - 1); raise "
        "[Glacier] glacier_resolution or use a smaller model box."
    )

# Model cell IDs (row-major) of the valid clone cells; PCRaster Boolean nodata is 255, not 0.
with rasterio.open(clone_map) as dataset:
    mod_arr = model_ids_from_clone(dataset.read(1, masked=True), fix_nodata)
CLONE_IDS = _clone_model_ids()
geo_process.numpy_to_tiff(mod_arr, os.path.join(junk_dir, 'model_ID.tif'), mod_info['extent'], mod_info['ncol'],
                          mod_info['nrow'], mod_info['crs'], nodata=fix_nodata)
geo_process.let_ras_statistic(os.path.join(junk_dir, 'model_ID.tif'))
tif_to_map(
    os.path.join(junk_dir, 'model_ID.tif'),
    os.path.join(junk_dir, 'model_ID.map'),
    pcr_type='nominal'
)

# Glacier outlines: clipped in EPSG:4326 to the model box (+0.2 degrees), then projected to the model CRS.
infile = clone_map
outfile = os.path.join(junk_dir, 'box.shp')
geo_process.polygon_response(infile, outfile)
geo_process.delete_shp_field(outfile, 'value', 0)
geo_process.set_crs_on_shapefile(outfile, mod_info['crs'])

box_extent_84 = geo_process.reprojected_extent(clone_map, mod_info['crs'], 'epsg:4326', junk_dir)
# Model box plus the margin the debris upload check also uses
buffer = DEBRIS_BUILD_MARGIN_DEG
box_extent_84[0] = round(box_extent_84[0] - buffer, 2)  # xmin
box_extent_84[1] = round(box_extent_84[1] - buffer, 2)  # ymin
box_extent_84[2] = round(box_extent_84[2] + buffer, 2)  # xmax
box_extent_84[3] = round(box_extent_84[3] + buffer, 2)  # ymax
print(f"Model box in WGS84 (buffered {buffer} deg): {box_extent_84}")

vector_cache_root = _vector_cache_root(program_path)
glacier_reproject_shp = _cached_projected_vector(
    glacier_shp,
    "rgi",
    box_extent_84,
    mod_info["crs"],
    vector_cache_root,
)
if glacier_reproject_shp is None:
    _write_glacier_free_outputs("no RGI glacier polygon within 0.2 degrees of the model box")

# Glacier location on the model grid (all touched) and glacier IDs on the high-resolution grid.
infile = glacier_reproject_shp
outfile = os.path.join(junk_dir, 'glacier_coarse.tif')
clip_shp = os.path.join(junk_dir, 'box.shp')
m = geo_process.Shp_processing(infile, outfile, mod_info['xres'], mod_info['extent'],
                                'ID_ROW', outputType=gdalconst.GDT_Float64, clipshp=clip_shp, allTouched=True)
m.rasterize()
geo_process.let_ras_statistic(os.path.join(junk_dir, 'glacier_coarse.tif'))

infile = glacier_reproject_shp
outfile = os.path.join(junk_dir, 'glacier_id_high_res.tif')
m = geo_process.Shp_processing(infile, outfile, high_res, mod_info['extent'],
                               'ID_ROW', outputType=gdalconst.GDT_Float64, allTouched=False)
m.rasterize()

infile = os.path.join(junk_dir, 'glacier_id_high_res.tif')
outfile = os.path.join(junk_dir, 'glacier_mask_high_res.tif')
geo_process.raster_nonzero_to_one(infile, outfile, nodata=-9999)

dbcover_reproject_shp = _cached_projected_vector(
    dbcover_shp,
    "dbcover",
    box_extent_84,
    mod_info["crs"],
    _debris_cache_root(dbcover_shp, vector_cache_root, junk_dir),
)

outfile = os.path.join(junk_dir, 'dbcover_high_res.tif')
if dbcover_reproject_shp is None:
    # No debris-cover polygon near the model: every glacier pixel is clean ice.
    _write_zero_raster_like(os.path.join(junk_dir, 'glacier_id_high_res.tif'), outfile)
else:
    m = geo_process.Shp_processing(dbcover_reproject_shp, outfile, high_res, mod_info['extent'],
                                   'ID_ROW', outputType=gdalconst.GDT_Float64, allTouched=False)
    m.rasterize()

glacier_mask = os.path.join(junk_dir, 'glacier_mask_high_res.tif')

def build_glacier_dem():
    infile = high_dem
    outfile = os.path.join(junk_dir, 'box_dem_high_res.tif')
    srs_info = geo_process.get_mapinfo(infile)
    # Uncovered pixels stay nodata, also for sources without nodata metadata.
    gdal.Warp(outfile, infile, srcSRS=srs_info['crs'], dstSRS=mod_info['crs'],
              xRes=high_res, yRes=high_res, outputBounds=mod_info['extent'],
              dstNodata=fix_nodata, outputType=gdalconst.GDT_Float64)
    geo_process.mask_data(outfile, glacier_mask, os.path.join(junk_dir, 'glacier_dem_high_res.tif'))

def build_ice_depth():
    infile = ice_depth
    outfile = os.path.join(junk_dir, 'box_ice_depth_resample.tif')
    srs_info = geo_process.get_mapinfo(infile)
    m = geo_process.Spatial_process(infile, outfile, srs_info['crs'], mod_info['crs'], high_res, mod_info['extent'])
    m.reproject_resample()
    _nan_to_nodata(outfile)
    inter_out = os.path.join(junk_dir, 'box_ice_depth_interpolatejunk.tif')
    geo_process.interpolate_nodata(outfile, inter_out)
    geo_process.mask_data(inter_out, glacier_mask, os.path.join(junk_dir, 'ice_depth_high_res.tif'))
    _report_ice_thickness_fill(outfile, glacier_mask, basin_high)


ICE_THICKNESS_FILL_WARNING_FRACTION = 0.10
def _product_short_name():
    """'Farinotti' / 'IceBoost' (the words of the fill report)."""
    return ICE_THICKNESS_PRODUCT.split(' et al')[0].split(' v')[0].split(' (')[0].strip() or 'Farinotti'


def _report_ice_thickness_fill(resampled_ice_depth, glacier_mask_tif, basin_mask=None):
    """Write glacier_ice_thickness_fill.json: share of glacier pixels without an ice thickness value.

    src/main.py warns when the filled share exceeds ICE_THICKNESS_FILL_WARNING_FRACTION.
    """
    with rasterio.open(resampled_ice_depth) as depth_src, rasterio.open(glacier_mask_tif) as mask_src:
        depth = depth_src.read(1, masked=True)
        glacier = mask_src.read(1, masked=True)
    glacier_values = np.asarray(glacier.astype(float).filled(0.0))
    glacier_cells = (~np.ma.getmaskarray(glacier)) & (glacier_values > 0)
    if basin_mask is not None:
        if basin_mask.shape != glacier_cells.shape:
            raise ValueError(f"Basin mask {basin_mask.shape} does not match the glacier grid {glacier_cells.shape}.")
        glacier_cells &= basin_mask
    depth_values = np.asarray(depth.astype(float).filled(np.nan))
    missing = glacier_cells & (np.ma.getmaskarray(depth) | ~np.isfinite(depth_values))
    total = int(glacier_cells.sum())
    filled = int(missing.sum())
    fraction = filled / total if total else 0.0
    summary = {
        "glacier_cells": total,
        "cells_without_thickness": filled,
        "filled_fraction": round(fraction, 4),
        "fill_method": "gdal.FillNodata (inverse distance weighting, search radius 100 pixels) "
                       f"of the resampled {_product_short_name()} thickness",
        "warning_fraction": ICE_THICKNESS_FILL_WARNING_FRACTION,
    }
    if ICE_THICKNESS_PRODUCT != DEFAULT_ICE_THICKNESS_PRODUCT:
        summary["product"] = ICE_THICKNESS_PRODUCT
    with open(os.path.join(outpath, 'glacier_ice_thickness_fill.json'), 'w', encoding='utf-8') as handle:
        json.dump(summary, handle, indent=2)
    print(f"Ice thickness: {filled}/{total} glacier cells ({fraction:.1%}) have no {_product_short_name()} value and were "
          f"filled with {summary['fill_method']}.")

def build_model_dem():
    infile = model_dem
    outfile = os.path.join(junk_dir, 'model_dem_resample.tif')
    srs_info = geo_process.get_mapinfo(infile)
    m = geo_process.Spatial_process(infile, outfile, srs_info['crs'], mod_info['crs'], mod_info['xres'], mod_info['extent'])
    m.reproject_resample()

def _rasterize_basin_high(polygon_shp, reference_tif):
    """In-basin mask on the high-resolution glacier grid (pixel centres, all_touched=False)."""
    from rasterio import features
    with rasterio.open(reference_tif) as ref:
        shape, transform, crs = (ref.height, ref.width), ref.transform, ref.crs
    basin = _read_vector_quiet(polygon_shp)
    if basin.crs is None:
        raise ValueError(f"Basin polygon has no CRS: {polygon_shp}")
    if crs is not None:
        basin = basin.to_crs(crs)
    basin = basin[basin.geometry.notna() & ~basin.geometry.is_empty]
    if basin.empty:
        raise ValueError(f"Basin polygon is empty: {polygon_shp}")
    mask = features.rasterize(
        ((geom, 1) for geom in basin.geometry), out_shape=shape, transform=transform,
        fill=0, all_touched=False, dtype='uint8',
    )
    return mask.astype(bool), basin


def _read_basin_fraction(fraction_map, clone_tif):
    """f on the clone grid as float array; NaN outside the clone (MV)."""
    with rasterio.open(fraction_map) as src, rasterio.open(clone_tif) as clone_src:
        if (src.height, src.width) != (clone_src.height, clone_src.width) or \
                not src.transform.almost_equals(clone_src.transform):
            raise ValueError(
                f"basin_fraction.map grid {src.shape} {tuple(src.transform)[:6]} does not match the clone grid "
                f"{clone_src.shape} {tuple(clone_src.transform)[:6]}."
            )
        data = src.read(1, masked=True).astype(float)
    values = np.ma.filled(data, np.nan)
    values[values <= -9998] = np.nan
    return values


if BASIN_CLIP:
    basin_high, basin_gdf = _rasterize_basin_high(
        basin_polygon_shp, os.path.join(junk_dir, 'glacier_id_high_res.tif'))
    basin_fraction_grid = _read_basin_fraction(basin_fraction_map, clone_map)
    if CLONE_IDS is None:  # the model clone = the cells with an in-basin fraction
        CLONE_IDS = set(np.flatnonzero(np.isfinite(basin_fraction_grid.ravel())) + 1)
else:
    basin_high = None
if CLONE_IDS is None:  # no clone.map: every cell of the clone rectangle counts
    CLONE_IDS = set(np.flatnonzero(mod_arr.ravel() > 0) + 1)
CLONE_IDS = {int(i) for i in CLONE_IDS}

with ThreadPoolExecutor(max_workers=3) as executor:
    futures = [executor.submit(job) for job in (build_glacier_dem, build_ice_depth, build_model_dem)]
    for future in futures:
        future.result()

# model_ID2: the model cell IDs of the cells with glacier.
infile = os.path.join(junk_dir, 'model_ID.tif')
outfile = os.path.join(junk_dir, 'model_ID2.tif')
mask = os.path.join(junk_dir, 'glacier_coarse.tif')
geo_process.mask_data(infile, mask, outfile)

tif_to_map(
    outfile,
    os.path.join(junk_dir, 'model_ID2.map'),
    pcr_type='nominal'
)

# The same MOD_IDs on the high-resolution grid, so every glacier pixel maps to its model cell.
infile = os.path.join(junk_dir, 'model_ID2.tif')
outfile = os.path.join(junk_dir, 'model_ID2.shp')
geo_process.polygon_response(infile, outfile)
geo_process.delete_shp_field(outfile, 'value', fix_nodata)

infile = os.path.join(junk_dir, 'model_ID2.shp')
outfile = os.path.join(junk_dir, 'model_ID2_high_res.tif')
m = geo_process.Shp_processing(infile, outfile, high_res, mod_info['extent'],
                               'value', outputType=gdalconst.GDT_Float64, allTouched=False)
m.rasterize()

# Model DEM without the glacier cells, in the model CRS and in EPSG:4326.
mask = os.path.join(junk_dir, 'model_ID2.tif')
infile = model_dem
outfile = os.path.join(junk_dir, 'dem_without_gla.tif')
geo_process.reverse_mask_data(infile, mask, outfile)

infile = outfile
srs_info = geo_process.get_mapinfo(infile)
outfile = os.path.join(junk_dir, 'dem_without_gla84.tif')
warp_options = {
            'format': 'GTiff',
            'srcSRS': srs_info['crs'],
            'dstSRS': 'EPSG:4326'
        }
gdal.Warp(outfile, infile, **warp_options)

# Glacier statistics per (MOD_ID, GLAC_ID, DEBRIS) from the high-resolution pixels.
print('get zonal statistics')
if (mod_info['xres'] % high_res) or (mod_info['yres'] % high_res):
    raise ValueError(
        f"model_res ({mod_info['xres']} x {mod_info['yres']} m) must be a whole multiple of "
        f"glacier_resolution ({high_res} m); otherwise FRAC_GLAC is biased."
    )
pixels_per_cell = (mod_info['xres'] * mod_info['yres']) / (high_res * high_res)
zone_model = os.path.join(junk_dir, 'model_ID2.tif')
zone_high = os.path.join(junk_dir, 'model_ID2_high_res.tif')

mod_h_series = geo_process.zonal_sta_with_zone_raster(
    zone_model,
    os.path.join(junk_dir, 'model_dem_resample.tif'),
    ['mean'],
)['mean']

with rasterio.open(zone_high) as src_zone, \
        rasterio.open(os.path.join(junk_dir, 'glacier_id_high_res.tif')) as src_gid, \
        rasterio.open(os.path.join(junk_dir, 'glacier_dem_high_res.tif')) as src_gdem, \
        rasterio.open(os.path.join(junk_dir, 'dbcover_high_res.tif')) as src_db, \
        rasterio.open(os.path.join(junk_dir, 'ice_depth_high_res.tif')) as src_ice:
    zone_arr = src_zone.read(1)
    gid_arr = src_gid.read(1)
    gdem_arr = src_gdem.read(1, masked=True).astype(float).filled(np.nan)
    db_arr = src_db.read(1)
    ice_arr = src_ice.read(1)

valid = np.isfinite(zone_arr) & np.isfinite(gid_arr) & (zone_arr > 0) & (gid_arr > 0)
if not valid.any():
    _write_glacier_free_outputs("RGI polygons lie near the model box but cover no model cell")


def _pair_frame(mask):
    """One row per glacier pixel of mask."""
    return pd.DataFrame({
        'MOD_ID': zone_arr[mask].astype(int),
        'GLAC_ID': gid_arr[mask].astype(int),
        'GLAC_H': gdem_arr[mask].astype(float),
        'ICE_DEPTH': ice_arr[mask].astype(float),
        'DEBRIS_MASK': (db_arr[mask] > 0).astype(int),
    })


def _in_model(frame):
    """The pixels of the model clone cells."""
    return frame[frame['MOD_ID'].isin(CLONE_IDS)]


if not BASIN_CLIP:
    pair_df = _in_model(_pair_frame(valid))
    glacier_stats = aggregate_glacier_cells(pair_df, pixels_per_cell, mod_h=mod_h_series)
else:
    # Only pixels inside the basin polygon count: GLAC_H and ICE_DEPTH are averaged over the clipped
    # pixels of each surface type, FRAC_GLAC is relative to the in-basin pixels of the model cell.
    nrow, ncol = mod_info['nrow'], mod_info['ncol']
    refine = int(round(mod_info['xres'] / high_res))
    if basin_high.shape != (nrow * refine, ncol * refine) or zone_arr.shape != basin_high.shape:
        raise ValueError(
            f"High-resolution glacier grid {basin_high.shape} is not the model grid ({nrow} x {ncol}) "
            f"refined by {refine}; cannot count in-basin pixels per model cell."
        )
    n_basin = basin_high.reshape(nrow, refine, ncol, refine).sum(axis=(1, 3)).astype(np.int64).ravel()
    model_ids_flat = np.arange(1, nrow * ncol + 1)
    outside_clone = ~np.isfinite(basin_fraction_grid.ravel())
    outside_high = np.repeat(np.repeat(outside_clone.reshape(nrow, ncol), refine, axis=0), refine, axis=1)
    # The high-res zone raster must map every glacier pixel to the model cell it lies in.
    block_ids = np.repeat(np.repeat(model_ids_flat.reshape(nrow, ncol), refine, axis=0), refine, axis=1)
    misplaced = int(np.count_nonzero(valid & (np.where(valid, zone_arr, 0).astype(np.int64) != block_ids)))
    if misplaced:
        raise ValueError(f"{misplaced} glacier pixels have a zone MOD_ID different from their model cell.")
    del block_ids
    fraction_flat = basin_fraction_grid.ravel()
    basin_pixels = dict(zip(model_ids_flat.tolist(), n_basin.tolist()))
    basin_fraction = {int(i): float(v) for i, v in zip(model_ids_flat, fraction_flat) if np.isfinite(v)}

    unclipped_df = _pair_frame(valid)
    in_clone_unclipped = unclipped_df['MOD_ID'].map(basin_fraction).notna().to_numpy()
    unclipped_df = unclipped_df[in_clone_unclipped]
    clipped_df = _pair_frame(valid & basin_high)
    in_clone = clipped_df['MOD_ID'].map(basin_fraction).fillna(0).to_numpy() > 0
    pair_df = _in_model(clipped_df)
    # Glacier pixels inside the basin polygon whose model cell is outside the clone are not simulated.
    in_clone_high = np.isfinite(zone_arr) & (zone_arr > 0) & ~outside_high
    dropped_mask = basin_high & np.isfinite(gid_arr) & (gid_arr > 0) & ~in_clone_high
    dropped_pixels_outside_clone = int(dropped_mask.sum())
    dropped_area_km2 = dropped_pixels_outside_clone * float(high_res) ** 2 / 1e6
    del in_clone_high, dropped_mask, outside_high
    glacier_stats = aggregate_glacier_cells(
        pair_df, pixels_per_cell, mod_h=mod_h_series,
        basin_pixels=basin_pixels, basin_fraction=basin_fraction,
    )
    clip_info = dict(
        unclipped_df=unclipped_df,
        clipped_df=clipped_df[in_clone],
        dropped_pixels_outside_clone=dropped_pixels_outside_clone,
        dropped_area_km2=dropped_area_km2,
        clone_ids=set(basin_fraction),
    )

# The glacier fractions of a model cell must not sum above 1.
frac_sum = glacier_stats.groupby('MOD_ID')['FRAC_GLAC'].sum()
problem_cells = frac_sum[frac_sum > 1.001]
if len(problem_cells) > 0:
    print("WARNING: Some model cells have glacier fraction > 1")
    print(problem_cells.head())
    raise ValueError("FRAC_GLAC sum exceeds 1 in some MOD_IDs")


def _build_glacier_meta_map(shp_path):
    """{ID_ROW: (O1region, ID_RGI, RGIId)} of the glacier outlines (RGIId None without the field)."""
    meta_map = {}
    with fiona.open(shp_path, 'r') as src:
        for feat in src:
            props = feat.get('properties', {})
            if not props:
                continue

            lower_key_map = {str(k).lower(): k for k in props.keys()}
            id_row_key = lower_key_map.get('id_row')
            id_rgi_key = lower_key_map.get('id_rgi')
            o1region_key = lower_key_map.get('o1region')
            rgiid_key = lower_key_map.get('rgiid')

            if id_row_key is None or id_rgi_key is None:
                continue

            try:
                id_row = int(float(props.get(id_row_key)))
            except (TypeError, ValueError):
                continue

            meta_map[id_row] = (
                props.get(o1region_key) if o1region_key else None,
                props.get(id_rgi_key),
                props.get(rgiid_key) if rgiid_key else None,
            )
    return meta_map


def _write_glacier_clip_summary(result_table, info):
    """glacier_clip_summary.json: glacier area and ice before/after clipping to the basin polygon."""
    pixel_area = float(high_res) * float(high_res)
    cell_area = float(mod_info['xres']) * float(mod_info['yres'])

    def pixel_totals(df):
        return {
            "glacier_area_km2": len(df) * pixel_area / 1e6,
            "ice_volume_km3_we": float(df['ICE_DEPTH'].fillna(0).sum()) * ICE_DENSITY * pixel_area / 1e9,
            "glacier_count": int(df['GLAC_ID'].nunique()),
        }

    unclipped = pixel_totals(info['unclipped_df'])
    clipped = pixel_totals(info['clipped_df'])
    result_table = result_table[result_table['MOD_ID'].isin(info['clone_ids'])]
    area = result_table['FRAC_GLAC'] * result_table['BASIN_FRAC'] * cell_area
    clipped["model_reference_area_km2"] = float(area.sum()) / 1e6
    clipped["model_ice_volume_km3_we"] = float((area * result_table['ICE_DEPTH']).sum()) / 1e9
    clipped["max_cell_glacier_fraction"] = float(result_table.groupby('MOD_ID')['FRAC_GLAC'].sum().max())

    rgi = _read_vector_quiet(glacier_reproject_shp)
    rgi = rgi.to_crs(basin_gdf.crs) if rgi.crs is not None and basin_gdf.crs is not None else rgi
    basin_union = basin_gdf.geometry.union_all()
    hits = rgi[rgi.intersects(basin_union)]
    rgi_in_polygon_km2 = float(hits.geometry.intersection(basin_union).area.sum()) / 1e6

    unclipped_ids = set(info['unclipped_df']['GLAC_ID'].unique())
    kept_ids = set(result_table['GLAC_ID'].unique())
    summary = {
        "method": "glacier pixels inside the basin polygon (all_touched=False); "
                  "FRAC_GLAC relative to the in-basin pixels of the model cell",
        "basin_polygon": str(Path(basin_polygon_shp).resolve()),
        "basin_fraction_map": str(Path(basin_fraction_map).resolve()),
        "glacier_resolution_m": float(high_res),
        "model_res_m": float(mod_info['xres']),
        "unclipped_in_clone": unclipped,
        "clipped": clipped,
        "rgi_intersect_polygon_area_km2": rgi_in_polygon_km2,
        "clipped_vs_rgi_polygon_area_ratio": (clipped["model_reference_area_km2"] / rgi_in_polygon_km2
                                              if rgi_in_polygon_km2 > 0 else None),
        "dropped_glacier_count": len(unclipped_ids - kept_ids),
        # Glacier pixels inside the basin polygon but in model cells outside the clone.
        "dropped_in_basin_pixels_outside_clone": int(info['dropped_pixels_outside_clone']),
        "dropped_in_basin_area_km2": float(info['dropped_area_km2']),
    }
    with open(os.path.join(outpath, 'glacier_clip_summary.json'), 'w', encoding='utf-8') as handle:
        json.dump(summary, handle, indent=2)
    ratio = summary["clipped_vs_rgi_polygon_area_ratio"]
    print(
        "Glacier basin clip: RGI inside polygon {:.1f} km2, in the model {:.1f} km2 (ratio {}), inside the polygon "
        "but outside the clone {:.1f} km2 ({} pixels); whole-cell area was {:.1f} km2; ice {:.2f} -> {:.2f} km3 "
        "w.e., {} glacier(s) dropped.".format(
            rgi_in_polygon_km2, clipped["model_reference_area_km2"], f"{ratio:.3f}" if ratio is not None else "n/a",
            summary["dropped_in_basin_area_km2"], summary["dropped_in_basin_pixels_outside_clone"],
            unclipped["glacier_area_km2"], unclipped["ice_volume_km3_we"], clipped["model_ice_volume_km3_we"],
            summary["dropped_glacier_count"],
        )
    )
    return summary


result = finalize_glacier_result_table(glacier_stats) if not glacier_stats.empty else glacier_stats.iloc[0:0]
meta_map = _build_glacier_meta_map(glacier_reproject_shp)
result['O1region'] = result['GLAC_ID'].map(lambda x: meta_map.get(int(x), (None, None, None))[0])
result['ID_RGI'] = result['GLAC_ID'].map(lambda x: meta_map.get(int(x), (None, None, None))[1])
if result.empty:
    _write_glacier_free_outputs(
        "no glacier pixel inside the basin polygon" if BASIN_CLIP else "no glacier pixel on the model cells"
    )
clip_summary_path = os.path.join(outpath, 'glacier_clip_summary.json')
if BASIN_CLIP:
    _write_glacier_clip_summary(result, clip_info)
elif os.path.exists(clip_summary_path):
    os.remove(clip_summary_path)
outfile = os.path.join(junk_dir, 'glacier.csv')
result.to_csv(outfile, index=None)
print(f"glacier.csv: {len(result)} row(s), {result['GLAC_ID'].nunique() if len(result) else 0} glacier(s), "
      f"{result['MOD_ID'].nunique() if len(result) else 0} model cell(s) with glacier.")

shutil.copy(os.path.join(junk_dir, 'model_ID.map'), os.path.join(outpath, 'model_ID.map'))
shutil.copy(os.path.join(junk_dir, 'model_ID2.map'), os.path.join(outpath, 'model_ID2.map'))
shutil.copy(os.path.join(junk_dir, 'glacier.csv'), os.path.join(outpath, 'glacier.csv'))
shutil.copy(os.path.join(junk_dir, 'dem_without_gla.tif'), os.path.join(outpath, 'dem_without_gla.tif'))
shutil.copy(os.path.join(junk_dir, 'dem_without_gla84.tif'), os.path.join(outpath, 'dem_without_gla84.tif'))
relation_outfile = os.path.join(outpath, 'ID_Glacier_Relation_with_RGI.csv')
relation = result[['GLAC_ID', 'O1region', 'ID_RGI']].drop_duplicates().rename(columns={'GLAC_ID': 'ID_ROW'})


def _relation_rgiid(id_row, region, number):
    """RGIId of a relation row: the outline's own RGIId, else formatted in the outline inventory."""
    own = meta_map.get(int(id_row), (None, None, None))[2]
    if own:
        if _inventory_of_rgiid(own) != GLACIER_INVENTORY:
            raise ValueError(f"Glacier {id_row}: RGIId {own!r} is not of the {GLACIER_INVENTORY} outlines.")
        return str(own).strip()
    if pd.isna(region) or pd.isna(number):
        return ''
    return RGI_ID_FORMATS[GLACIER_INVENTORY][1].format(int(float(region)), int(float(number)))


# GMB glacier ids are matched by the full RGIId, never by O1region / ID_RGI numbers that two inventories share.
relation['RGIId'] = [_relation_rgiid(*row) for row in relation[['ID_ROW', 'O1region', 'ID_RGI']].itertuples(index=False)]
relation.to_csv(relation_outfile, index=False)
_write_glacier_inventory()
shutil.rmtree(junk_dir)
print('Glacier file preparation done!')

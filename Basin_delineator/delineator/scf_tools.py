"""Snow-cover fraction (SCF) observations.

Region route (calculate_scf_stats): delineation-only basins; Earth Engine reduces the basin polygon
per DEM-percentile band. Pixel route (calculate_scf_stats_by_support): SPHY models; the SCF support
of the model is pixelized on the native MODIS grid, Earth Engine returns per-pixel monthly counts
(cached per window and year), and masking and aggregation are local.
"""

from __future__ import annotations

import os
from typing import Any, Callable, Iterable

import pandas as pd

from delineator import gee_stats
from delineator.gee_stats import basin_snow_stats_by_collection
from delineator.local_glacier_gmb import (
    DEFAULT_RGI_V6_SHP,
    atomic_output,
    manifest_path_for,
    non_glacier_geometry,
    to_wsl_path,
    write_json_manifest,
)
from delineator.modis_pixels import (
    REDUCTION_GRID_LABEL,
    ModisPixelCache,
    PixelZones,
    aggregate_monthly_scf,
    daily_ndsi_collection_ids,
    pixelize_scf_support,
)


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def calculate_scf_stats(
    geometry,
    snow_kwargs: dict[str, Any],
    rgi_shp: str = DEFAULT_RGI_V6_SHP,
    exclude_glacier: bool | str = True,
    label: str = "basin",
    ndsi_snow_threshold: int | None = None,
) -> dict[str, Any]:
    """Region-route SCF [%] of a delineated basin (non-glacier or whole basin) in DEM-percentile bands."""
    snow_kwargs = dict(snow_kwargs)
    if ndsi_snow_threshold is not None:
        snow_kwargs["ndsi_snow_threshold"] = int(ndsi_snow_threshold)
    use_non_glacier = _as_bool(exclude_glacier)
    stats_geometry = geometry
    scope = "whole_basin"

    if use_non_glacier:
        # The local RGI mask stays exact (no simplification).
        stats_geometry = non_glacier_geometry(geometry, rgi_shp=rgi_shp, simplify_tolerance_m=None)
        scope = "non_glacier_local_rgi_v6"
        print(f"Calculating non-glacier SCF for {label} using local RGI v6 mask.")
    else:
        print(f"Calculating {scope} SCF for {label}.")

    stats = basin_snow_stats_by_collection(stats_geometry, **snow_kwargs)
    stats["geometry_scope"] = scope
    stats["exclude_glacier"] = use_non_glacier
    stats["band_edge_source"] = "gee_dem_percentiles"
    return stats


def write_scf_workbook(
    output_xlsx: str,
    snow_stats: dict[str, Any],
    manifest: dict[str, Any] | None = None,
) -> None:
    """Write the SCF workbook (band1..bandN, BasinMean, bandinfo) and its manifest."""
    out_path = to_wsl_path(output_xlsx)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    # Remove the old manifest first, so a failed write leaves no matching manifest.
    stale_manifest = manifest_path_for(out_path)
    if os.path.exists(stale_manifest):
        os.remove(stale_manifest)
    with atomic_output(out_path) as temp_path, pd.ExcelWriter(temp_path) as writer:
        for sheet_name, df in snow_stats["bands"].items():
            df.to_excel(writer, sheet_name=sheet_name, index=False)
        snow_stats["basin_mean"].to_excel(writer, sheet_name="BasinMean", index=False)
        snow_stats["band_info"].to_excel(writer, sheet_name="bandinfo", index=False)
    if manifest is not None:
        write_json_manifest(manifest_path_for(out_path), manifest)


# Pixel route (SPHY models)
def support_collection_ids(snow_collection_id: str) -> list[str]:
    """Earth Engine collections of the pixel route; only daily NDSI products qualify."""
    try:
        return daily_ndsi_collection_ids(snow_collection_id)
    except ValueError:
        raise ValueError(
            f"GEE_SNOW_COLLECTION = {snow_collection_id!r} cannot build the SCF observation of a SPHY model "
            "(prepare_sphy_observations = yes): the observation is computed from daily NDSI_Snow_Cover of native "
            "MODIS pixels. Use \"MODIS/061/MOD10A1+MYD10A1\" (default), \"MODIS/061/MOD10A1\" or "
            "\"MODIS/061/MYD10A1\", or set calibrate_scf = no."
        ) from None


def calculate_scf_stats_by_support(
    input_dir: str | None = None,
    zones: PixelZones | None = None,
    *,
    exclude_glacier: bool = True,
    snow_collection_id: str = gee_stats.MODIS_TERRA_AQUA_DAILY_NDSI_COLLECTION,
    snow_band: str = gee_stats.MODIS_DAILY_NDSI_BAND,
    start_year: int = 2001,
    end_year: int = 2025,
    ndsi_snow_threshold: int = gee_stats.MODIS_DAILY_NDSI_SNOW_THRESHOLD,
    cache: ModisPixelCache | None = None,
    cache_root: str | os.PathLike | None = None,
    before_fetch: Callable[[], None] | None = None,
    label: str = "target",
) -> dict[str, Any]:
    """Monthly SCF [%] per SCF band of a SPHY model from native MODIS pixels.

    Years missing from the pixel cache are fetched from Earth Engine and cached as each completes;
    before_fetch runs once before the first request. Returns the workbook dict plus "pixel_cache"
    and, after a fetch, "modis_projection".
    """
    collection_ids = support_collection_ids(snow_collection_id)
    if zones is None:
        if input_dir is None:
            raise ValueError("calculate_scf_stats_by_support needs input_dir or zones")
        zones = pixelize_scf_support(input_dir, None, exclude_glacier)
    start_year, end_year = int(start_year), int(end_year)
    if end_year < start_year:
        raise ValueError(f"SCF end year {end_year} is before the start year {start_year}")
    years = list(range(start_year, end_year + 1))
    threshold = int(ndsi_snow_threshold)
    if cache is None:
        cache = ModisPixelCache(zones.window, collection_ids, snow_band, threshold, root=cache_root,
                                counts_version=gee_stats.MODIS_PIXEL_COUNTS_VERSION)
    missing = cache.missing_years(years)
    fetched: list[int] = []
    projection = None
    end_info = None
    if missing:
        print(
            f"MODIS pixel counts for {label}: {len(years) - len(missing)} of {len(years)} year(s) in the cache "
            f"{cache.directory}; fetching {_year_ranges(missing)} from Earth Engine "
            f"(window {zones.window.width} x {zones.window.height} pixels)."
        )
        if before_fetch is not None:
            before_fetch()
        projection = gee_stats.modis_projection_info(collection_ids, snow_band)
        # Latest image day of every collection, for years that may still gain images.
        end_info = gee_stats.daily_ndsi_end_info(collection_ids, missing)

        def store(year: int, counts: dict[str, Any]) -> None:
            cache.write_year(int(year), counts)
            fetched.append(int(year))

        gee_stats.fetch_monthly_pixel_counts_for_years(
            zones.window, missing, collection_ids, snow_band, threshold,
            projection=projection, end_date=None if end_info is None else str(end_info["end_date"]),
            on_result=store, keep_results=False, label=f"MODIS pixel counts {label}",
        )
    else:
        print(f"MODIS pixel counts for {label}: all {len(years)} year(s) {start_year}-{end_year} reused from the "
              f"cache {cache.directory}; no Earth Engine request.")
    incomplete: list[int] = []
    for year in years:
        # Metadata only; an incomplete year is used now and fetched again by the next run.
        info = cache.year_info(year)
        if info is None or (not info["final"] and year not in fetched):
            raise RuntimeError(f"MODIS pixel cache {cache.directory} has no counts for {year} after the fetch.")
        if not info["final"]:
            incomplete.append(year)
    stats = aggregate_monthly_scf(zones, cache.lazy_archive(years), start_year, end_year,
                                  product=snow_collection_id, ndsi_snow_threshold=threshold)
    stats["reduction_grid"] = REDUCTION_GRID_LABEL
    stats["pixel_cache"] = {
        "directory": str(cache.directory),
        "key": cache.key,
        "counts_version": gee_stats.MODIS_PIXEL_COUNTS_VERSION,
        "years_reused": [y for y in years if y not in fetched],
        "years_fetched": sorted(fetched),
        "incomplete_years": incomplete,
        "collections_active": list(collection_ids) if end_info is None else list(end_info["collections_active"]),
        "collections_inactive": {} if end_info is None else dict(end_info["collections_inactive"]),
        "modis_end_date": None if end_info is None else str(end_info["end_date"]),
    }
    if projection is not None:
        stats["modis_projection"] = projection
    return stats


def _year_ranges(years: Iterable[int]) -> str:
    """'2001-2003, 2007' of a list of years."""
    years = sorted(int(y) for y in years)
    parts: list[str] = []
    start = prev = None
    for year in years:
        if start is None:
            start = prev = year
        elif year == prev + 1:
            prev = year
        else:
            parts.append(f"{start}-{prev}" if prev != start else str(start))
            start = prev = year
    if start is not None:
        parts.append(f"{start}-{prev}" if prev != start else str(start))
    return ", ".join(parts)

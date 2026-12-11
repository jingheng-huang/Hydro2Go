"""Earth Engine and local basin statistics (DEM mean, glacier area, SCF, GMB) of delineated basins.

SCF of delineation-only basins uses the region route of delineator.gee_stats; SPHY models
compute SCF later from the pixel route.
"""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd
import sigfig

import config
from delineator.config_values import absolute_path_text, default_database_root, parse_bool
from config import (
    CALC_GEE_STATS,
    GEE_DEM_BAND,
    GEE_DEM_IMAGE,
    GEE_MAX_PIXELS,
    GEE_PRIVATE_KEY_FILE,
    GEE_PROJECT,
    GEE_SCALE,
    GEE_SERVICE_ACCOUNT,
    GEE_SNOW_BAND,
    GEE_SNOW_COLLECTION,
    GEE_SNOW_ELEV_BANDS,
    GEE_SNOW_END_YEAR,
    GEE_SNOW_START_YEAR,
    GMB_END_YEAR,
    GMB_START_YEAR,
    OUTPUT_DIR,
)

GEE_SNOW_NDSI_THRESHOLD = getattr(config, "GEE_SNOW_NDSI_THRESHOLD", 40)
CALC_LOCAL_GMB = getattr(config, "CALC_LOCAL_GMB", True)
SCF_EXCLUDE_GLACIER = getattr(config, "SCF_EXCLUDE_GLACIER", True)

# Database root when the configuration does not set SPHY_GLOBAL_DATABASE_DIR.
DEFAULT_DATABASE_ROOT = default_database_root()
SPHY_GLOBAL_DATABASE_DIR = getattr(config, "SPHY_GLOBAL_DATABASE_DIR", DEFAULT_DATABASE_ROOT)


def _db_path(*parts: str) -> str:
    root = str(SPHY_GLOBAL_DATABASE_DIR).strip() or DEFAULT_DATABASE_ROOT
    return absolute_path_text(os.path.join(root, *parts))


RGI_V6_SHP = absolute_path_text(getattr(config, "RGI_V6_SHP", _db_path("Glacier", "World", "RGIV6", "RGIV6_Merge.gpkg")))
RGI_V6_ATTRIBUTES_CSV = absolute_path_text(getattr(
    config, "RGI_V6_ATTRIBUTES_CSV", _db_path("Glacier", "World", "RGIV6", "RGIV6_World_G_Attributes.csv")))

from delineator.gee_stats import (
    basin_dem_mean,
    init_gee,
    scf_reduction_grid,
)
from delineator.local_glacier_gmb import (
    GMB_SOURCE,
    aggregate_basin_gmb,
    basin_geometry_signature,
    gmb_source_manifest,
    parse_gmb_periods,
    product_manifest_matches,
    select_rgi_by_geometry,
    selected_rgi_area_km2,
    source_content_signature,
    warn_dropped_glaciers,
    write_gmb_workbook,
)
from delineator.outlet_table import PREPARE_COL
from delineator.modis_pixels import resolve_snow_end_year
from delineator.scf_tools import calculate_scf_stats, write_scf_workbook

# None or blank: the latest complete MODIS year.
GEE_SNOW_END_YEAR = resolve_snow_end_year(GEE_SNOW_END_YEAR)


def _as_bool(value: object, name: str = "SCF_EXCLUDE_GLACIER") -> bool:
    return parse_bool(value, name)


def should_run_existing_gee_output(
    output_path: str,
    basin_id: str,
    product_name: str,
    question: str,
    skip_existing: bool,
    expected_manifest: dict | None = None,
) -> bool:
    if not os.path.exists(output_path):
        return True

    if skip_existing:
        if expected_manifest is not None and not product_manifest_matches(output_path, expected_manifest):
            print(
                f"Detected existing {product_name} for basin {basin_id}, but its manifest "
                "does not match current settings; recalculating despite the matching skip flag."
            )
            return True
        print(
            f"Detected existing {product_name} for basin {basin_id}: {output_path}. "
            "Skipping because the matching skip flag is enabled."
        )
        return False

    if not sys.stdin.isatty():
        # Batch runs cannot answer: recalculate.
        print(
            f"Detected existing {product_name} for basin {basin_id}: {output_path}. "
            "No interactive terminal; recalculating. Pass the matching skip flag to reuse it."
        )
        return True
    answer = input(
        f"Detected existing {product_name} for basin {basin_id}: {output_path}. "
        f"{question} (yes/no): "
    ).strip().lower()
    return answer in {"y", "yes"}


def _round_or_nan(value: float, sigfigs: int) -> float:
    if value != value:
        return np.nan
    return sigfig.round(value, sigfigs)


def initialize_gee_if_enabled(verbose: bool = True) -> None:
    if not CALC_GEE_STATS:
        return
    if verbose:
        print("Initializing Google Earth Engine for basin statistics...")
    init_gee(
        project=GEE_PROJECT,
        service_account=GEE_SERVICE_ACCOUNT,
        key_file=GEE_PRIVATE_KEY_FILE,
    )


def apply_gee_stats(
    wid: str,
    basin_poly,
    up_area: float,
    gages_df,
    mybasin_gdf,
    skip_scf: bool = False,
    skip_gmb: bool = False,
    verbose: bool = True,
) -> dict[str, float]:
    t_parts = {}
    if PREPARE_COL in gages_df.columns:
        prepare = parse_bool(gages_df.at[wid, PREPARE_COL], f"{PREPARE_COL} of outlet {wid}", default=False)
        prepare_flag = "yes" if prepare else "no"
    else:
        prepare_flag = "no"

    selected_rgi_for_basin: pd.DataFrame | None = None

    def load_selected_rgi() -> pd.DataFrame:
        nonlocal selected_rgi_for_basin
        if selected_rgi_for_basin is None:
            selected_rgi_for_basin = select_rgi_by_geometry(
                basin_poly,
                rgi_shp=RGI_V6_SHP,
                attributes_csv=RGI_V6_ATTRIBUTES_CSV,
            )
        return selected_rgi_for_basin

    if CALC_GEE_STATS:
        print('starting GEE DEM/SCF stats')
        t_part_start = time.perf_counter()
        print('starting GEE STATS DEM')
        dem_mean_m = basin_dem_mean(
            basin_poly,
            dem_image_id=GEE_DEM_IMAGE,
            dem_band=GEE_DEM_BAND,
            max_pixels=GEE_MAX_PIXELS,
            scale=GEE_SCALE,
        )
        print('starting local RGI v6 glacier area')
        glacier_area_km2 = selected_rgi_area_km2(load_selected_rgi())
        glacier_ratio = glacier_area_km2 / up_area if up_area else np.nan
        gages_df.at[wid, 'dem_mean_m'] = _round_or_nan(dem_mean_m, 4)
        gages_df.at[wid, 'glacier_area_km2'] = _round_or_nan(glacier_area_km2, 4)
        gages_df.at[wid, 'glacier_ratio'] = _round_or_nan(glacier_ratio, 6)
        mybasin_gdf['dem_mean_m'] = gages_df.at[wid, 'dem_mean_m']
        mybasin_gdf['glacier_area_km2'] = gages_df.at[wid, 'glacier_area_km2']
        mybasin_gdf['glacier_ratio'] = gages_df.at[wid, 'glacier_ratio']

        if prepare_flag == "yes":
            print(
                f"Skipping delineated-boundary SCF for basin {wid}; "
                "prepare_sphy_observations=yes will calculate SCF from SPHY clone.map later."
            )
        else:
            snow_xlsx = f"{OUTPUT_DIR}/{wid}_snowcoverfraction.xlsx"
            scf_scope = "non_glacier_local_rgi_v6" if _as_bool(SCF_EXCLUDE_GLACIER) else "whole_basin"
            scf_manifest = {
                "product_type": "scf_workbook",
                "target": str(wid),
                "scf_boundary": "basin_polygon",
                "scf_scope": scf_scope,
                "scf_exclude_glacier": _as_bool(SCF_EXCLUDE_GLACIER),
                "dem_image_id": GEE_DEM_IMAGE,
                "dem_band": GEE_DEM_BAND,
                "snow_collection_id": GEE_SNOW_COLLECTION,
                "snow_band": GEE_SNOW_BAND,
                "start_year": int(GEE_SNOW_START_YEAR),
                "end_year": int(GEE_SNOW_END_YEAR),
                "reduction_grid": scf_reduction_grid(GEE_SNOW_COLLECTION),
                "scf_band_source": "gee_dem_percentiles",
                "scf_n_bands": int(GEE_SNOW_ELEV_BANDS),
                "scf_units": "percent",
                "ndsi_snow_threshold": int(GEE_SNOW_NDSI_THRESHOLD),
                "basin_geometry": basin_geometry_signature(basin_poly),
                "rgi_source": source_content_signature(RGI_V6_SHP) if _as_bool(SCF_EXCLUDE_GLACIER) else None,
            }
            run_snow_stats = should_run_existing_gee_output(
                snow_xlsx,
                wid,
                "snow cover workbook",
                "Recalculate snow-cover fraction for this basin?",
                skip_scf,
                expected_manifest=scf_manifest,
            )
            if run_snow_stats:
                print('starting GEE STATS Snow Cover')
                snow_kwargs = dict(
                    dem_image_id=GEE_DEM_IMAGE,
                    dem_band=GEE_DEM_BAND,
                    snow_collection_id=GEE_SNOW_COLLECTION,
                    snow_band=GEE_SNOW_BAND,
                    start_year=GEE_SNOW_START_YEAR,
                    end_year=GEE_SNOW_END_YEAR,
                    n_bands=GEE_SNOW_ELEV_BANDS,
                    max_pixels=GEE_MAX_PIXELS,
                )
                snow_stats = calculate_scf_stats(
                    basin_poly,
                    snow_kwargs=snow_kwargs,
                    rgi_shp=RGI_V6_SHP,
                    exclude_glacier=SCF_EXCLUDE_GLACIER,
                    label=f"basin {wid}",
                    ndsi_snow_threshold=int(GEE_SNOW_NDSI_THRESHOLD),
                )
                scf_value = snow_stats["scf_mean"]
                gages_df.at[wid, 'scf'] = sigfig.round(scf_value, 4) if scf_value == scf_value else np.nan
                gages_df.at[wid, 'scf_exclude_glacier'] = _as_bool(SCF_EXCLUDE_GLACIER)
                mybasin_gdf['scf'] = gages_df.at[wid, 'scf']
                mybasin_gdf['scf_exclude_glacier'] = gages_df.at[wid, 'scf_exclude_glacier']
                write_scf_workbook(snow_xlsx, snow_stats, manifest=scf_manifest)
            else:
                print(f"Skipping snow-cover fraction for basin {wid}.")
        t_parts['gee_stats'] = time.perf_counter() - t_part_start

    if CALC_LOCAL_GMB:
        gmb_periods = parse_gmb_periods(None, GMB_START_YEAR, GMB_END_YEAR)  # delineation-only: one period
        gmb_xlsx = f"{OUTPUT_DIR}/{wid}_glacier_gmb_{gmb_periods[0][0]}_{gmb_periods[-1][1]}.xlsx"
        if prepare_flag == "yes":
            if verbose:
                print(
                    f"Skipping local Hugonnet GMB for basin {wid} during delineation; "
                    "prepare_sphy_observations=yes uses SPHY glacier.csv after glacier preprocessing."
                )
        else:
            expected_manifest = {
                "Prepare_SPHY_observations": "no",
                "boundary_source": "delineated_basin_geometry",
                "start_year": int(gmb_periods[0][0]),
                "end_year": int(gmb_periods[-1][1]),
                "periods": [f"{a}-{b}" for a, b in gmb_periods],
                "basin_geometry": basin_geometry_signature(basin_poly),
                "rgi_source": source_content_signature(RGI_V6_SHP),
                "rgi_attributes_source": source_content_signature(RGI_V6_ATTRIBUTES_CSV),
                **gmb_source_manifest(calibration_periods=gmb_periods),
            }
            if skip_gmb and os.path.exists(gmb_xlsx) and product_manifest_matches(gmb_xlsx, expected_manifest):
                print(f"Skipping local GMB for basin {wid}: {gmb_xlsx}")
            else:
                if verbose:
                    print(f"starting local glacier mass balance ({GMB_SOURCE})")
                t_part_start = time.perf_counter()
                selected_rgi = load_selected_rgi()
                result = aggregate_basin_gmb(selected_rgi, gmb_periods, label=f"basin {wid}")
                warn_dropped_glaciers(f"basin {wid}", result)
                manifest = {
                    **expected_manifest,
                    "gmb_source_used": result.source,
                    "rgi_selected_count": int(result.selected_count),
                    "rgi_retained_count": int(result.retained_count),
                }
                write_gmb_workbook(gmb_xlsx, result, manifest=manifest)
                t_parts["local_gmb"] = time.perf_counter() - t_part_start

    return t_parts

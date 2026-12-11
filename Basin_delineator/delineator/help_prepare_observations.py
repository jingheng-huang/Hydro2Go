"""Prepare SPHY observation workbooks and companion files in strict mode."""

from __future__ import annotations

import os
import sys
from pathlib import Path
import re

import pandas as pd

from delineator.prepare_SPHYpreprocessCFG import (
    SOURCE_BASIN_AREA_COL,
    SOURCE_BASIN_RANK_COL,
    TARGET_BASIN_INDEX_COL,
    _build_basin_hierarchy,
    _annotate_basin_geometry,
    _expand_target_with_descendants,
    _is_blank_cell,
    _is_blank_runoff_path,
    _make_basin_entries,
    _parse_year_range_cell,
    _shared_calibration_choice,
    _target_basin_signature,
    _target_period_windows,
    _target_validation_windows,
    _target_scf_bands,
    _target_winter_months,
    target_has_calibration,
    automatic_window_limits,
    resolve_window_limits,
)
from delineator.config_values import absolute_path_text, default_database_root, parse_bool

try:
    import config as _config
except ImportError:  # imported without a build configuration: the defaults of hydromodel_config.py
    _config = None


def _setting(name: str, default):
    return getattr(_config, name, default)


GEE_PROJECT = _setting("GEE_PROJECT", "")
GEE_SERVICE_ACCOUNT = _setting("GEE_SERVICE_ACCOUNT", "")
GEE_PRIVATE_KEY_FILE = _setting("GEE_PRIVATE_KEY_FILE", "")
GEE_SNOW_COLLECTION = _setting("GEE_SNOW_COLLECTION", "MODIS/061/MOD10A1+MYD10A1")
GEE_SNOW_BAND = _setting("GEE_SNOW_BAND", "NDSI_Snow_Cover")
GEE_SNOW_ELEV_BANDS = _setting("GEE_SNOW_ELEV_BANDS", 1)
GEE_SNOW_START_YEAR = _setting("GEE_SNOW_START_YEAR", 2001)
GEE_SNOW_END_YEAR = _setting("GEE_SNOW_END_YEAR", None)
SCF_MIN_VALID_FRACTION = _setting("SCF_MIN_VALID_FRACTION", 0.4)
GEE_SNOW_NDSI_THRESHOLD = _setting("GEE_SNOW_NDSI_THRESHOLD", 40)
SCF_EXCLUDE_GLACIER = _setting("SCF_EXCLUDE_GLACIER", True)

# SCF support of the SPHY model (input/scf_bands.tif, scf_weights.tif, scf_support.json).
_SRC_DIR = str(Path(__file__).resolve().parents[2] / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)
from funcs import scf_support as sphy_scf_support  # noqa: E402

# Plausible specific runoff [mm/yr] of a discharge series in m3/s; outside it the unit is likely wrong.
SPECIFIC_RUNOFF_MM_PER_YEAR_RANGE = (10.0, 4000.0)

# Database root when the configuration does not set SPHY_GLOBAL_DATABASE_DIR.
DEFAULT_DATABASE_ROOT = default_database_root()
SPHY_GLOBAL_DATABASE_DIR = _setting("SPHY_GLOBAL_DATABASE_DIR", DEFAULT_DATABASE_ROOT)


def _db_path(*parts: str) -> str:
    root = str(SPHY_GLOBAL_DATABASE_DIR).strip() or DEFAULT_DATABASE_ROOT
    return absolute_path_text(os.path.join(root, *parts))


RGI_V6_ATTRIBUTES_CSV = absolute_path_text(_setting(
    "RGI_V6_ATTRIBUTES_CSV", _db_path("Glacier", "World", "RGIV6", "RGIV6_World_G_Attributes.csv")))
RGI_V6_SHP = absolute_path_text(_setting("RGI_V6_SHP", _db_path("Glacier", "World", "RGIV6", "RGIV6_Merge.gpkg")))
RGI_V7_SHP = absolute_path_text(_setting("RGI_V7_SHP", _db_path("Glacier", "World", "RGIV7", "RGIV7_Merge.gpkg")))
RGI_V7_ATTRIBUTES_CSV = absolute_path_text(_setting(
    "RGI_V7_ATTRIBUTES_CSV", _db_path("Glacier", "World", "RGIV7", "RGIV7_World_G_Attributes.csv")))

from delineator.gee_stats import MODIS_PIXEL_COUNTS_VERSION, init_gee
from delineator.local_glacier_gmb import (
    BARANDUN_VALIDATION_SHEET,
    BarandunCoverageError,
    GMB_BASIN_SCALE_METHOD,
    RGI7_RGI6_LINKS_CSV,
    aggregate_barandun_gmb,
    map_barandun_to_rgi7,
    GMB_SOURCE,
    inventory_area_record,
    model_gmb_boundary_geometry,
    model_glacier_inventory,
    report_inventory_area,
    select_rgi_by_geometry,
    aggregate_basin_gmb,
    gmb_aggregation_method,
    gmb_source_manifest,
    gmb_source_name,
    atomic_output,
    parse_gmb_periods,
    choose_glacier_df,
    file_sha256,
    NoModelGlaciersError,
    glacier_csv_has_basin_fraction,
    glacier_csv_row_count,
    manifest_path_for,
    product_manifest_matches,
    read_json_manifest,
    select_rgi_by_glacier_csv,
    source_content_signature,
    warn_dropped_glaciers,
    write_gmb_workbook,
    write_json_manifest,
)
from delineator.modis_pixels import (
    MODIS_GRID,
    PIXEL_CACHE_VERSION,
    SCOPE_NON_GLACIER,
    SCOPE_WHOLE_BASIN,
    PixelZones,
    pixelize_scf_support,
    resolve_snow_end_year,
    year_is_final,
)

# None or blank: the latest complete MODIS year.
GEE_SNOW_END_YEAR = resolve_snow_end_year(GEE_SNOW_END_YEAR)
from delineator.outlet_table import (GROUP_COL, OWN_GMB_COL, PREPARE_COL, RUNOFF_PATH_COL, normalize_outlet_columns,
                              resolve_runoff_path)
from delineator import own_gmb
from delineator.runoff_parse import (
    RUNOFF_WINDOW_MISSING_WARNING,
    RunoffParsed,
    _looks_monthly,
    load_runoff as _load_runoff,
    parse_runoff_df as _parse_runoff_df,
    runoff_value_warnings,
    runoff_window_coverage,
)
from delineator.scf_tools import calculate_scf_stats_by_support, support_collection_ids, write_scf_workbook


def specific_runoff_mm_per_year(mean_discharge_m3s: float, area_km2: float) -> float:
    """Specific runoff [mm/yr] of a mean discharge [m3/s] over a basin area [km2]."""
    if not (area_km2 and area_km2 > 0) or mean_discharge_m3s != mean_discharge_m3s:
        return float("nan")
    return mean_discharge_m3s * 365.25 * 86400.0 / (area_km2 * 1e6) * 1000.0


REQUIRED_CONFIG_COLS = [
    PREPARE_COL,
    RUNOFF_PATH_COL,
    "id",
]
OBSERVATION_MANIFEST = "observation_boundary_manifest.json"
_GEE_READY = False


def _as_bool(value: object, name: str = "SCF_EXCLUDE_GLACIER") -> bool:
    return parse_bool(value, name)


def _offline_scf_smoke_enabled() -> bool:
    return os.environ.get("HYDRO2GO_OFFLINE_SCF_SMOKE", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "y",
        "on",
    }


# Offline smoke workbooks hold fixed seasonal SCF values; their manifest marks them synthetic.
SYNTHETIC_SCF_SOURCE = "HYDRO2GO_OFFLINE_SCF_SMOKE synthetic seasonal values (not MODIS)"


def _write_offline_scf_smoke_workbook(
    scf_path: str,
    expected_manifest: dict[str, object],
    zones: PixelZones | None = None,
) -> None:
    """Synthetic seasonal SCF for every band of the SCF support (no MODIS, no Earth Engine)."""
    rows = []
    for year in range(int(GEE_SNOW_START_YEAR), int(GEE_SNOW_END_YEAR) + 1):
        for month in range(1, 13):
            if month in {12, 1, 2, 3}:
                mean = 65.0
            elif month in {4, 11}:
                mean = 45.0
            elif month in {5, 10}:
                mean = 25.0
            else:
                mean = 8.0
            rows.append({"year": year, "month": month, "mean": mean, "valid_fraction": 1.0, "image_count": 60.0})
    band1 = pd.DataFrame(rows)
    n_bands = zones.n_bands if zones is not None else int(expected_manifest.get("scf_n_bands", 1) or 1)
    if zones is not None:
        band_info = zones.band_info()
    else:
        band_info = pd.DataFrame([{"band": band, "source": SYNTHETIC_SCF_SOURCE} for band in range(1, n_bands + 1)])
    snow_stats = {
        "bands": {f"band{band}": band1.copy() for band in range(1, n_bands + 1)},
        "basin_mean": band1.copy(),
        "band_info": band_info,
    }
    write_scf_workbook(
        scf_path, snow_stats,
        manifest={**expected_manifest, "synthetic": True, "synthetic_source": SYNTHETIC_SCF_SOURCE},
    )


def _scf_workbook_is_synthetic(scf_path: str) -> bool:
    manifest = read_json_manifest(manifest_path_for(scf_path))
    return bool(manifest and manifest.get("synthetic"))


def _scf_workbook_partial_years(scf_path: str) -> tuple[list[int], list[int]]:
    """(years that were incomplete when the workbook was built, those of them complete now)."""
    manifest = read_json_manifest(manifest_path_for(scf_path)) or {}
    recorded = manifest.get("incomplete_years") or []
    partial = sorted(int(year) for year in recorded)
    return partial, [year for year in partial if year_is_final(year)]


def _require_columns(df: pd.DataFrame, required: list[str], label: str) -> None:
    missing = [col for col in required if col not in df.columns]
    if missing:
        raise ValueError(f"{label} missing required columns: {missing}")


def _mask_low_coverage_scf(
    band_df: pd.DataFrame,
    min_valid_fraction: float,
    label: str,
) -> pd.DataFrame:
    """Observation-sheet SCF (year, month, value, valid_fraction); months below min_valid_fraction are blank."""
    out_df = band_df[["year", "month", "mean"]].copy()
    out_df.columns = ["year", "month", "value"]
    if "valid_fraction" not in band_df.columns:
        out_df["valid_fraction"] = float("nan")
        print(
            f"Warning: {label} has no valid_fraction column; "
            f"SCF_MIN_VALID_FRACTION={min_valid_fraction:g} cannot be applied."
        )
        return out_df
    valid_fraction = pd.to_numeric(band_df["valid_fraction"], errors="coerce")
    out_df["valid_fraction"] = valid_fraction
    low = out_df["value"].notna() & valid_fraction.notna() & (valid_fraction < float(min_valid_fraction))
    if low.any():
        months = ", ".join(f"{int(y)}-{int(m):02d}" for y, m in out_df.loc[low, ["year", "month"]].values[:12])
        more = " ..." if int(low.sum()) > 12 else ""
        print(
            f"{label}: {int(low.sum())} of {int(out_df['value'].notna().sum())} months have clear-sky "
            f"valid_fraction < {min_valid_fraction:g} and are left blank: {months}{more}"
        )
        out_df.loc[low, "value"] = float("nan")
    if out_df["value"].notna().sum() == 0:
        print(
            f"WARNING: {label} has no SCF month left after SCF_MIN_VALID_FRACTION={min_valid_fraction:g}; "
            "lower SCF_MIN_VALID_FRACTION or switch off SCF calibration."
        )
    return out_df


def _load_scf_sheets(
    scf_path: str,
    min_valid_fraction: float | None = None,
) -> dict[str, pd.DataFrame]:
    if not os.path.exists(scf_path):
        raise FileNotFoundError(f"SCF workbook not found: {scf_path}")
    if min_valid_fraction is None:
        min_valid_fraction = float(SCF_MIN_VALID_FRACTION)

    with pd.ExcelFile(scf_path) as xls:
        sheet_names = list(xls.sheet_names)
    band_sheets = [s for s in sheet_names if re.match(r"^band\d+$", s, flags=re.IGNORECASE)]
    if not band_sheets:
        raise ValueError(f"SCF workbook has no band sheets (band1..bandn): {scf_path}")

    result = {}
    for sheet in sorted(band_sheets, key=lambda x: int(re.findall(r"\d+", x)[0])):
        band_df = pd.read_excel(scf_path, sheet_name=sheet)
        _require_columns(band_df, ["year", "month", "mean"], f"SCF sheet {sheet}")
        result[sheet.lower()] = _mask_low_coverage_scf(
            band_df,
            min_valid_fraction,
            f"SCF {os.path.basename(scf_path)} {sheet}",
        )
    return result


def _write_gmb_annual_observation(gmb_path: str, input_dir: str) -> None:
    """Runmodel/input/gmb_annual_observation.csv (report only) and gmb_annual_barandun.csv (validation only)."""
    for sheet, name in (("GMB_annual", GMB_ANNUAL_OBSERVATION_CSV),
                        (BARANDUN_VALIDATION_SHEET, GMB_ANNUAL_BARANDUN_CSV)):
        target = os.path.join(input_dir, name)
        try:
            annual = pd.read_excel(gmb_path, sheet_name=sheet)
        except ValueError:  # workbook without the sheet
            if os.path.exists(target):
                os.remove(target)
            continue
        annual.to_csv(target, index=False, float_format="%.6g")


def _load_gmb(gmb_path: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    if not os.path.exists(gmb_path):
        raise FileNotFoundError(f"GMB workbook not found: {gmb_path}")

    gmb_df = pd.read_excel(gmb_path, sheet_name="GMB")
    if "value" in gmb_df.columns:
        value_col = "value"
    elif "dhdt_m_yr" in gmb_df.columns:
        value_col = "dhdt_m_yr"
    else:
        raise ValueError("GMB sheet missing required value column: value or dhdt_m_yr")
    _require_columns(gmb_df, ["period", value_col], "GMB sheet")
    cols = ["period", value_col]
    if "err" in gmb_df.columns:
        cols.append("err")
    elif "err_dhdt" in gmb_df.columns:
        cols.append("err_dhdt")
    # years and note (a period shorter than 10 years) are kept for the record.
    cols += [column for column in ("years", "note") if column in gmb_df.columns]
    gmb_out = gmb_df[cols].copy()
    rename = {value_col: "value", "err_dhdt": "err"}
    gmb_out = gmb_out.rename(columns=rename)
    # err: Hugonnet et al. (2021) err_dmdtda, 1 sigma; it sets the calibration deadband.

    rgi_df = pd.read_excel(gmb_path, sheet_name="RGIcode")
    _require_columns(rgi_df, ["O1Region", "ID_RGI", "ID_ROW"], "RGIcode sheet")
    # rgiid: RGI 7.0 glaciers are listed in choose_glac_id.csv by RGIId.
    rgi_out = rgi_df[["O1Region", "ID_RGI", "ID_ROW"] + (["rgiid"] if "rgiid" in rgi_df.columns else [])].copy()

    return gmb_out, rgi_out


def _manifest_path(obs_dir: str) -> str:
    return os.path.join(obs_dir, OBSERVATION_MANIFEST)


def _check_observation_boundary_manifest(obs_dir: str, target_name: str) -> None:
    manifest_path = _manifest_path(obs_dir)
    existing = read_json_manifest(manifest_path)
    if existing is not None:
        existing_flag = str(existing.get("Prepare_SPHY_observations", "")).strip().lower()
        if existing_flag != "yes":
            raise RuntimeError(
                f"The observation folder of '{target_name}' was built with "
                f"Prepare_SPHY_observations={existing_flag!r}. Use a new HydroModel output "
                "folder or remove the old observation products before writing SPHY-boundary SCF/GMB."
            )
        return

    conflict_names = {
        "observation.xlsx",
        "choose_glac_id.csv",
        "choose_glac_id_all_region.csv",
        "snowcoverfraction.xlsx",
    }
    if os.path.isdir(obs_dir):
        existing_names = set(os.listdir(obs_dir))
        has_gmb = any(name.startswith("glacier_gmb_") and name.endswith(".xlsx") for name in existing_names)
        conflicts = sorted(existing_names.intersection(conflict_names))
        if conflicts or has_gmb:
            shown = ", ".join(conflicts[:10])
            if has_gmb:
                shown = f"{shown}, glacier_gmb_*.xlsx" if shown else "glacier_gmb_*.xlsx"
            raise RuntimeError(
                f"Observation folder for '{target_name}' already contains observation products "
                f"without {OBSERVATION_MANIFEST}: {shown}. To avoid mixing delineated-boundary "
                "and SPHY-boundary SCF/GMB, write to a new HydroModel output folder or clean this "
                "target's observations folder."
            )


GMB_WEIGHT_SOURCE_WHOLE_CELL = "FRAC_GLAC * clone cell area inside active clone cells"
GMB_WEIGHT_SOURCE_BASIN_CLIPPED = "FRAC_GLAC × BASIN_FRAC × cell area (glacier clipped to basin polygon)"


def _gmb_weight_source(glacier_csv: str) -> str:
    """Hugonnet GMB weight description of the glacier table."""
    if glacier_csv_has_basin_fraction(glacier_csv):
        return GMB_WEIGHT_SOURCE_BASIN_CLIPPED
    return GMB_WEIGHT_SOURCE_WHOLE_CELL


def _write_observation_boundary_manifest(
    obs_dir: str,
    target_name: str,
    scf_path: str | None,
    gmb_path: str | None,
    choose_glac_path: str,
    gmb_weight_source: str = GMB_WEIGHT_SOURCE_WHOLE_CELL,
    scf_status: str = "calibrated",
    gmb_status: str = "calibrated",
    glacier_csv_sha256: str | None = None,
    gmb_source: str | None = None,
) -> None:
    scf_exclude_glacier = _as_bool(SCF_EXCLUDE_GLACIER)
    # SCF entries from the SCF workbook manifest; the preprocess compares scf_support_id with the model.
    scf_manifest = (read_json_manifest(manifest_path_for(scf_path)) if scf_path else None) or {}
    manifest = {
        "Prepare_SPHY_observations": "yes",
        "boundary_source": "sphy_clone_map",
        "scf_boundary": str(scf_manifest.get("scf_domain", "")),
        "scf_exclude_glacier": scf_exclude_glacier,
        "scf_scope": str(scf_manifest.get("scf_scope") or _scf_scope(scf_exclude_glacier)),
        "scf_mask_source": str(scf_manifest.get("scf_mask_source", "")),
        "scf_band_source": str(scf_manifest.get("scf_band_source", "")),
        "scf_support_id": str(scf_manifest.get("scf_support_id") or ""),
        "scf_support": str(scf_manifest.get("scf_support", "")),
        # Daily MODIS collections still producing images, and those that stopped (id -> last image day).
        "scf_collections_active": list(scf_manifest.get("collections_active", [])),
        "scf_collections_inactive": dict(scf_manifest.get("collections_inactive", {}) or {}),
        "modis_zone_sha256": str(scf_manifest.get("modis_zone_sha256", "")),
        "reduction_grid": str(scf_manifest.get("reduction_grid", "")),
        "gmb_boundary": "sphy_clone_model_ID2_grid",
        "gmb_mask_source": "clone.map + model_ID2.map via glacier.csv MOD_ID",
        "gmb_weight_source": gmb_weight_source,
        "gmb_source": gmb_source or gmb_source_name(),
        "gmb_aggregation_method": (OWN_GMB_AGGREGATION_METHOD if gmb_source == OWN_GMB_SOURCE_NAME
                                   else gmb_aggregation_method(_gmb_source_key(gmb_source))),
        "target": str(target_name),
        # "calibrated", or why the observation is absent.
        "scf_observation": scf_status,
        "gmb_observation": gmb_status,
        "scf_file": os.path.basename(scf_path) if scf_path else "",
        "scf_synthetic": bool(scf_path and _scf_workbook_is_synthetic(scf_path)),
        "gmb_file": os.path.basename(gmb_path) if gmb_path else "",
        "choose_glacier_file": os.path.basename(choose_glac_path) if gmb_path else "",
        # glacier.csv the GMB observation was built from; the preprocess refuses a different one.
        "glacier_csv_sha256": glacier_csv_sha256 or "",
        "scf_n_bands": int(scf_manifest.get("scf_n_bands", GEE_SNOW_ELEV_BANDS)),
        "scf_units": "percent",
        "ndsi_snow_threshold": int(GEE_SNOW_NDSI_THRESHOLD),
        "scf_min_valid_fraction": float(SCF_MIN_VALID_FRACTION),
    }
    write_json_manifest(_manifest_path(obs_dir), manifest)


def _write_observation_readme(
    obs_dir: str,
    target_name: str,
    runoff_summary_path: str,
    scf_path: str,
    gmb_path: str,
    choose_glac_path: str,
) -> None:
    readme_path = os.path.join(obs_dir, "README.md")
    text = f"""# Observations: {target_name}

This folder holds the observations of the model and how each one was built; the calibration (PEST) compares the model with them.

## Files

- `observation.xlsx`: combined observation workbook used by the generated preprocess cfg. `TR*` sheets are runoff, `WR*` sheets are winter runoff, `scf*` sheets are snow-cover fraction (months with clear-sky `valid_fraction` below SCF_MIN_VALID_FRACTION = {float(SCF_MIN_VALID_FRACTION):g} are blank and not calibrated), and `gmb_mean` is Hugonnet GMB. Runoff values that are negative (missing-value codes such as -999/-9999) are blank.
- `{os.path.basename(choose_glac_path)}`: Hugonnet/RGI v6 glacier selection for this target (absent without a GMB observation). It contains `O1Region` and `ID_RGI`, not SPHY `GLAC_ID`.
- `{os.path.basename(gmb_path) if gmb_path else 'glacier_gmb_<start>_<end>.xlsx (not written: no GMB observation)'}`: source Hugonnet GMB workbook. Its `RGIcode` sheet is the source for `{os.path.basename(choose_glac_path)}`; its `GMB` sheet is copied into `observation.xlsx` as `gmb_mean`.
- `{os.path.basename(scf_path) if scf_path else 'snowcoverfraction.xlsx (not written: no SCF observation)'}`: source SCF workbook (sheets `band1`..`bandN`, `BasinMean`, `bandinfo`): raw monthly MODIS Terra+Aqua snow-cover fraction in percent, `valid_fraction` and `image_count` per SCF band. Its manifest (`snowcoverfraction.manifest.json`) records the SCF support, MODIS pixels and settings it was built with.
- `{SCF_PIXEL_CHECK if scf_path else SCF_PIXEL_CHECK + ' (not written: no SCF observation)'}`: area check of the SCF pixels: per band the model non-glacier area and the MODIS pixel area (km2), glacier area inside the kept pixels, pixels outside the clone, and the MODIS pixel cache used.
- `{os.path.basename(runoff_summary_path)}`: runoff file summary and time coverage.
- `{OBSERVATION_MANIFEST}`: machine-readable manifest for boundary/mask sources, including the `scf_support_id` of the SCF observation.

## SCF observation

The observed and simulated SCF of band i cover the same area: the in-basin non-glacier area of the model cells of band i. The SPHY preprocess writes it to `Runmodel/input/scf_bands.tif` (band of every model cell; N bands of equal non-glacier area), `scf_weights.tif` (in-basin non-glacier and glacier share of every cell) and `scf_support.json`. The observation of band i averages the native MODIS 500 m pixels (MOD10A1/MYD10A1 sinusoidal grid) whose centre lies inside the basin polygon, outside the RGI v6 glacier outlines (SCF_EXCLUDE_GLACIER = True and glaciers in the model) and inside a model cell of band i with non-glacier area. Monthly SCF = 100 x sum(snow pixel-days) / sum(clear-sky pixel-days), with snow = NDSI_Snow_Cover > {int(GEE_SNOW_NDSI_THRESHOLD)}; `valid_fraction` = clear-sky pixel-days / (pixels x images). Earth Engine only returns per-pixel monthly counts on the native MODIS grid; they are cached per basin window and year, so other model resolutions and band numbers of this basin reuse them. A rebuilt SCF support (other basin polygon, glacier table, DEM, grid or band number) changes `scf_support_id`; the SPHY preprocess then asks for new observations.

## Downstream SPHY Files

During SPHY preprocessing, `{os.path.basename(choose_glac_path)}` is mapped through the RGI v6 attribute table to `Runmodel/input/choose_gla(row)_id_Hugonnet.csv`. That downstream file is the SPHY `GLAC_ID` subset used for simulated GMB statistics.

`Runmodel/input/choose_gla(row)_id_all_region.csv` lists all model glacier IDs from `Runmodel/input/glacier.csv`. It is a diagnostic/backup list, not the default Hugonnet GMB comparison set.

The GMB selection here is based on SPHY `clone.map` plus `model_ID2.map` via `glacier.csv` `MOD_ID`; it is not selected from the rectangular `box_clone.map`.
"""
    with open(readme_path, "w", encoding="utf-8") as f:
        f.write(text)


SCF_PIXEL_CHECK = "scf_pixel_check.json"
SCF_BAND_SOURCE = "scf_bands.tif (equal non-glacier area model cells of scf_support.json)"


def _scf_scope(exclude_glacier: bool) -> str:
    return SCOPE_NON_GLACIER if exclude_glacier else SCOPE_WHOLE_BASIN


def _read_target_scf_support(input_dir: str, n_bands: int | None = None) -> dict[str, object]:
    """input/scf_support.json of the model, checked against its rasters and the band count (default GEE_SNOW_ELEV_BANDS)."""
    try:
        return sphy_scf_support.read_scf_support(input_dir, n_bands=int(GEE_SNOW_ELEV_BANDS if n_bands is None else n_bands))
    except sphy_scf_support.ScfSupportError as exc:
        raise RuntimeError(
            f"The SCF observation needs the SCF support of the SPHY model: {exc} The observation bootstrap "
            "preprocess pass (src/main.py, stage create_scf_support) writes it before the observations; "
            "rerun build_hydromodel.py."
        ) from exc


def _scf_glaciershp(support: dict[str, object], exclude_glacier: bool) -> str | None:
    """RGI outlines of the glacier stage that mask the non-glacier SCF; None without a glacier mask.

    A recorded path that does not exist here is replaced by RGI_V6_SHP or RGI_V7_SHP of the same name and size.
    """
    if not exclude_glacier or str(support.get("glacier_mask", "none")) != "rgi":
        return None
    recorded = support.get("glaciershp") if isinstance(support.get("glaciershp"), dict) else {}
    path = str(recorded.get("path") or "")
    if path and os.path.exists(path):
        return path
    for fallback in (RGI_V6_SHP, RGI_V7_SHP):
        if (fallback and os.path.exists(fallback) and os.path.basename(fallback) == recorded.get("name")
                and os.path.getsize(fallback) == recorded.get("size")):
            return fallback
    raise FileNotFoundError(
        f"The non-glacier SCF needs the RGI outlines of the glacier stage ({path or 'not recorded'}, "
        f"see input/scf_support.json), which do not exist here; neither RGI_V6_SHP = {RGI_V6_SHP!r} nor "
        f"RGI_V7_SHP = {RGI_V7_SHP!r} is the same file."
    )


def _scf_mask_source(zones: PixelZones) -> str:
    if zones.scope == SCOPE_NON_GLACIER:
        if zones.glacier_mask == "rgi":
            return ("MODIS pixel centres in the SCF domain, outside the RGI v6 outlines of the glacier stage, "
                    "in model cells with w_land > 0 (scf_weights.tif)")
        return ("MODIS pixel centres in the SCF domain, in model cells with w_land > 0 (scf_weights.tif); "
                "no glacier in the model, no RGI mask")
    return "MODIS pixel centres in the SCF domain, in model cells with w_land + w_glac > 0 (scf_weights.tif)"


def _expected_scf_manifest(
    target_name: str,
    zones: PixelZones,
    support: dict[str, object] | None = None,
) -> dict[str, object]:
    """Manifest of the SCF workbook: every input that changes its values."""
    domain = (support or {}).get("domain") if isinstance((support or {}).get("domain"), dict) else {}
    return {
        "product_type": "scf_workbook",
        "target": str(target_name),
        **zones.manifest_fields(),
        "scf_domain": str(domain.get("type", "")),
        "scf_exclude_glacier": bool(zones.exclude_glacier),
        "scf_mask_source": _scf_mask_source(zones),
        "scf_band_source": SCF_BAND_SOURCE,
        "snow_collection_id": GEE_SNOW_COLLECTION,
        "snow_collections": support_collection_ids(GEE_SNOW_COLLECTION),
        "snow_band": GEE_SNOW_BAND,
        "start_year": int(GEE_SNOW_START_YEAR),
        "end_year": int(GEE_SNOW_END_YEAR),
        "ndsi_snow_threshold": int(GEE_SNOW_NDSI_THRESHOLD),
        "scf_units": "percent",
        "modis_counts_version": MODIS_PIXEL_COUNTS_VERSION,
        "pixel_cache_version": int(PIXEL_CACHE_VERSION),
    }


def _runmodel_input_dir(selected_hydromodel_root: str, target_name: str) -> str:
    return os.path.join(selected_hydromodel_root, str(target_name), "Runmodel", "input")


def _ensure_gee_ready() -> None:
    global _GEE_READY
    if _GEE_READY:
        return
    init_gee(
        project=GEE_PROJECT,
        service_account=GEE_SERVICE_ACCOUNT,
        key_file=GEE_PRIVATE_KEY_FILE,
    )
    _GEE_READY = True


def _print_scf_pixel_summary(target_name: str, zones: PixelZones) -> None:
    totals = zones.diagnostics.get("totals", {})
    print(
        f"SCF pixels of '{target_name}' ({zones.scope}, glacier mask {zones.glacier_mask}): "
        f"{totals.get('zone_pixels', sum(zones.counts))} MODIS pixels = {totals.get('zone_km2', float('nan')):,.1f} km2 "
        f"vs model {totals.get('model_km2', float('nan')):,.1f} km2 ({totals.get('area_diff_pct', float('nan')):+.2f} %); "
        f"window {zones.window.width} x {zones.window.height} pixels"
        + (f"; glacier area in kept pixels {totals['glacier_contamination_km2']:,.1f} km2 "
           f"({totals['glacier_contamination_pct']:.2f} %)" if "glacier_contamination_km2" in totals else "")
    )
    for row in zones.diagnostics.get("bands", []):
        print(f"  band {row['band']}: {row['modis_pixels']} pixels = {row['modis_km2']:,.1f} km2 vs model "
              f"{row['model_km2']:,.1f} km2 ({row['area_diff_pct']:+.2f} %)")
    for warning in zones.diagnostics.get("warnings", []):
        print(f"  Warning: {warning}")


def _write_scf_pixel_check(
    obs_dir: str,
    target_name: str,
    zones: PixelZones,
    manifest: dict[str, object],
    status: str,
    stats: dict[str, object] | None = None,
) -> str:
    """observations/scf_pixel_check.json: how the SCF pixels compare with the model support."""
    stats = stats or {}
    projection = stats.get("modis_projection")
    check = {
        "target": str(target_name),
        "status": status,
        "synthetic": status == "synthetic",
        "scf_support_id": zones.scf_support_id,
        "scf_scope": zones.scope,
        "glacier_mask": zones.glacier_mask,
        "reduction_grid": manifest.get("reduction_grid"),
        "modis_zone_sha256": zones.zone_sha256,
        "modis_window": zones.window.to_dict(),
        "modis_grid": MODIS_GRID,
        # Only when counts were fetched in this run.
        "modis_grid_verified": projection is not None,
        "modis_projection": projection,
        "rgi": zones.rgi_signature,
        "band_edges": {"lower": list(zones.bands_lower), "upper": list(zones.bands_upper)},
        "pixel_counts": list(zones.counts),
        "totals": zones.diagnostics.get("totals", {}),
        "bands": zones.diagnostics.get("bands", []),
        "warnings": zones.diagnostics.get("warnings", []),
        "pixel_cache": stats.get("pixel_cache"),
        "years": [int(GEE_SNOW_START_YEAR), int(GEE_SNOW_END_YEAR)],
        "snow_collection_id": GEE_SNOW_COLLECTION,
        "ndsi_snow_threshold": int(GEE_SNOW_NDSI_THRESHOLD),
    }
    path = os.path.join(obs_dir, SCF_PIXEL_CHECK)
    write_json_manifest(path, check)
    return path


def _ensure_target_scf_workbook(
    target_name: str,
    obs_dir: str,
    input_dir: str,
    skip_scf: bool,
    n_bands: int | None = None,
) -> str:
    """snowcoverfraction.xlsx of a SPHY model from the native MODIS pixels of its SCF support.

    --skip-scf reuses a workbook with a matching manifest whose incomplete years are still incomplete;
    pixel counts come from the pixel cache, Earth Engine only for years not cached.
    """
    scf_path = os.path.join(obs_dir, "snowcoverfraction.xlsx")
    scf_exclude_glacier = _as_bool(SCF_EXCLUDE_GLACIER)
    support_collection_ids(GEE_SNOW_COLLECTION)  # daily NDSI products only
    support = _read_target_scf_support(input_dir, n_bands)
    zones = pixelize_scf_support(
        input_dir, support, exclude_glacier=scf_exclude_glacier,
        glaciershp=_scf_glaciershp(support, scf_exclude_glacier),
    )
    _print_scf_pixel_summary(target_name, zones)
    expected_manifest = _expected_scf_manifest(target_name, zones, support)
    offline_smoke = _offline_scf_smoke_enabled()
    if skip_scf and os.path.exists(scf_path):
        if product_manifest_matches(scf_path, expected_manifest):
            synthetic = _scf_workbook_is_synthetic(scf_path)
            partial, completed = ([], []) if synthetic else _scf_workbook_partial_years(scf_path)
            if synthetic and not offline_smoke:
                print(
                    f"Existing SCF workbook for '{target_name}' is a synthetic offline smoke workbook; "
                    "recalculating from MODIS despite --skip-scf."
                )
            elif completed:
                print(
                    f"Existing SCF workbook for '{target_name}' holds MODIS year(s) {completed} fetched before "
                    "they were complete; recalculating despite --skip-scf."
                )
            else:
                if partial:
                    print(f"The SCF workbook of '{target_name}' holds the incomplete MODIS year(s) {partial}.")
                print(f"Skipping SPHY SCF for '{target_name}' (same support and MODIS pixels): {scf_path}")
                status = "synthetic" if _scf_workbook_is_synthetic(scf_path) else "reused"
                _write_scf_pixel_check(obs_dir, target_name, zones, expected_manifest, status)
                return scf_path
        else:
            print(
                f"Existing SCF workbook for '{target_name}' was built on another SCF support, MODIS pixel set "
                "or snow setting; recalculating despite --skip-scf."
            )
    if skip_scf and offline_smoke:
        print(
            f"Creating offline smoke SCF workbook for '{target_name}' because "
            "HYDRO2GO_OFFLINE_SCF_SMOKE=1 (synthetic values, marked in its manifest)."
        )
        _write_offline_scf_smoke_workbook(scf_path, expected_manifest, zones)
        _write_scf_pixel_check(obs_dir, target_name, zones, expected_manifest, "synthetic")
        return scf_path
    scope_label = "non-glacier" if scf_exclude_glacier else "whole-basin"
    print(f"Calculating SPHY {scope_label} SCF for '{target_name}' from native MODIS pixels "
          f"(support {str(zones.scf_support_id)[:12]}, {zones.n_bands} band(s)).")
    snow_stats = calculate_scf_stats_by_support(
        input_dir,
        zones,
        exclude_glacier=scf_exclude_glacier,
        snow_collection_id=GEE_SNOW_COLLECTION,
        snow_band=GEE_SNOW_BAND,
        start_year=int(GEE_SNOW_START_YEAR),
        end_year=int(GEE_SNOW_END_YEAR),
        ndsi_snow_threshold=int(GEE_SNOW_NDSI_THRESHOLD),
        before_fetch=_ensure_gee_ready,
        label=f"target {target_name}",
    )
    # Years fetched before they were complete; --skip-scf rebuilds the workbook once they are.
    pixel_cache = snow_stats.get("pixel_cache") or {}
    incomplete = [int(y) for y in pixel_cache.get("incomplete_years", [])]
    if incomplete:
        print(f"MODIS year(s) {incomplete} of '{target_name}' are not complete yet; the next run "
              "downloads them again.")
    inactive = dict(pixel_cache.get("collections_inactive") or {})
    if inactive:
        print(f"Warning: SCF of '{target_name}': collection(s) without new images "
              + ", ".join(f"{cid} (last image {day})" for cid, day in inactive.items())
              + "; the incomplete year(s) use the remaining collection(s) "
              f"{', '.join(pixel_cache.get('collections_active', []))} after that day (recorded in the manifest).")
    write_scf_workbook(scf_path, snow_stats, manifest={
        **expected_manifest, "incomplete_years": incomplete,
        "collections_active": list(pixel_cache.get("collections_active", support_collection_ids(GEE_SNOW_COLLECTION))),
        "collections_inactive": inactive,
    })
    _write_scf_pixel_check(obs_dir, target_name, zones, expected_manifest, "computed", snow_stats)
    return scf_path


GMB_ANNUAL_OBSERVATION_CSV = "gmb_annual_observation.csv"
GMB_ANNUAL_BARANDUN_CSV = "gmb_annual_barandun.csv"


def target_gmb_periods(group_sorted: pd.DataFrame, target_name: str, gmb_start_year: int,
                       gmb_end_year: int) -> list[tuple[int, int]]:
    """GMB periods of one model: gmb_yrs and gmb_val_yrs, or gmb_start_year-gmb_end_year in automatic mode."""
    windows = _target_period_windows(group_sorted, target_name)
    if windows is None:
        return parse_gmb_periods(None, gmb_start_year, gmb_end_year)
    periods = [windows["gmb"]]
    validation = _target_validation_windows(group_sorted, target_name, windows)
    if "gmb" in validation:
        periods.append(validation["gmb"])
    return parse_gmb_periods(periods)


def target_gmb_calibration_periods(group_sorted: pd.DataFrame, target_name: str, gmb_start_year: int,
                                   gmb_end_year: int) -> list[tuple[int, int]]:
    """GMB calibration period of one model: gmb_yrs, or gmb_start_year-gmb_end_year in automatic mode."""
    windows = _target_period_windows(group_sorted, target_name)
    if windows is None:
        return parse_gmb_periods(None, gmb_start_year, gmb_end_year)
    return parse_gmb_periods([windows["gmb"]])


def _expected_gmb_manifest(input_dir: str, periods: list[tuple[int, int]],
                           calibration_periods: list[tuple[int, int]] | None = None) -> dict[str, object]:
    glacier_csv = os.path.join(input_dir, "glacier.csv")
    inventory = model_glacier_inventory(input_dir) if os.path.exists(glacier_csv) else "rgi6"
    # RGI 7.0 models only.
    basin_scale = {} if inventory == "rgi6" else {
        "model_inventory": inventory,
        "gmb_method": GMB_BASIN_SCALE_METHOD,
        "rgi6_outlines_source": source_content_signature(RGI_V6_SHP),
        "basin_polygon_source": source_content_signature(os.path.join(input_dir, "basin_polygon.shp")),
        **({"links_source": source_content_signature(RGI7_RGI6_LINKS_CSV)} if GMB_SOURCE == "barandun" else {}),
    }
    return {
        **basin_scale,
        "Prepare_SPHY_observations": "yes",
        "boundary_source": "sphy_clone_model_ID2_grid",
        "glacier_csv_filter": "MOD_ID inside clone.map and model_ID2.map",
        "area_weight_source": _gmb_weight_source(glacier_csv),
        "start_year": int(periods[0][0]),
        "end_year": int(periods[-1][1]),
        "periods": [f"{a}-{b}" for a, b in periods],
        "glacier_csv_sha256": file_sha256(glacier_csv) if os.path.exists(glacier_csv) else "",
        "clone_source": source_content_signature(os.path.join(input_dir, "clone.map")),
        "glacier_grid_source": source_content_signature(os.path.join(input_dir, "model_ID2.map")),
        "rgi_attributes_source": source_content_signature(RGI_V6_ATTRIBUTES_CSV),
        **gmb_source_manifest(calibration_periods=periods if calibration_periods is None else calibration_periods),
    }


def _gmb_source_key(source_name: str | None) -> str | None:
    """GMB_SOURCES key of a data file name (gmb_source_name), None for the configured source."""
    return {gmb_source_name("hugonnet"): "hugonnet", gmb_source_name("barandun"): "barandun"}.get(source_name)


def gmb_source_used(gmb_path: str) -> str:
    """Data file name of the source a GMB workbook was built from (Barandun may fall back to Hugonnet)."""
    manifest = read_json_manifest(manifest_path_for(gmb_path)) or {}
    return gmb_source_name(manifest.get("gmb_source_used") or GMB_SOURCE)


def _ensure_target_gmb_workbook(
    target_name: str,
    obs_dir: str,
    input_dir: str,
    periods: list[tuple[int, int]],
    skip_gmb: bool,
    calibration_periods: list[tuple[int, int]] | None = None,
) -> str:
    """GMB workbook of the periods; the Barandun validation leaves out the years of calibration_periods."""
    gmb_path = os.path.join(obs_dir, f"glacier_gmb_{periods[0][0]}_{periods[-1][1]}.xlsx")
    expected_manifest = _expected_gmb_manifest(input_dir, periods, calibration_periods)
    if skip_gmb and os.path.exists(gmb_path) and product_manifest_matches(gmb_path, expected_manifest):
        print(f"Skipping SPHY-boundary GMB for '{target_name}': {gmb_path}")
        return gmb_path

    glacier_csv = os.path.join(input_dir, "glacier.csv")
    clone_map = os.path.join(input_dir, "clone.map")
    print(
        f"Calculating SPHY-boundary GMB ({GMB_SOURCE}) for '{target_name}' "
        f"from clone.map intersected with {glacier_csv}."
    )
    glacier_grid_map = os.path.join(input_dir, "model_ID2.map")
    selected_rgi = select_rgi_by_glacier_csv(
        glacier_csv,
        clone_map=clone_map,
        glacier_grid_map=glacier_grid_map,
    )
    inventory = model_glacier_inventory(input_dir)
    basin_scale = {}
    if inventory == "rgi6":
        result = aggregate_basin_gmb(selected_rgi, periods, label=f"target {target_name}",
                                     calibration_periods=calibration_periods)
    else:
        result, basin_scale = _basin_scale_gmb(target_name, input_dir, selected_rgi, periods, calibration_periods)
    warn_dropped_glaciers(f"target {target_name}", result)
    short = result.gmb[result.gmb["note"].astype(str).str.len() > 0]
    for _, row in short.iterrows():
        print(f"WARNING: GMB period {row['period']} of '{target_name}' is {row['note']}.")
    manifest = {
        **expected_manifest,
        "rgi_selected_count": int(result.selected_count),
        "rgi_retained_count": int(result.retained_count),
        "gmb_source_used": result.source,
        **basin_scale,
    }
    write_gmb_workbook(gmb_path, result, manifest=manifest)
    return gmb_path


def _basin_scale_gmb(target_name: str, input_dir: str, model_selection: pd.DataFrame, periods, calibration_periods):
    """(GMBResult, manifest record) of an RGI 7.0 model: GMB of the RGI 6.0 glaciers inside the model boundary."""
    boundary, boundary_label = model_gmb_boundary_geometry(input_dir)
    observation = select_rgi_by_geometry(boundary, RGI_V6_SHP, RGI_V6_ATTRIBUTES_CSV)
    if observation.empty:
        raise NoModelGlaciersError(f"No RGI 6.0 glacier inside the model boundary of '{target_name}' for the "
                                   "basin-scale GMB observation.")
    label = f"target {target_name}"
    record = inventory_area_record(model_selection, observation, model_glacier_inventory(input_dir))
    record["boundary"] = boundary_label
    report_inventory_area(label, record)
    result, mapping = _barandun_rgi7_gmb(label, observation, model_selection, periods, calibration_periods) \
        if GMB_SOURCE == "barandun" else (None, None)
    if result is None:
        result = aggregate_basin_gmb(observation, periods, source="hugonnet", label=label,
                                     calibration_periods=calibration_periods)
        result.rgi_codes = model_selection.reset_index(drop=True)  # simulated: every model glacier
    result.inventory_area = record
    manifest = {"gmb_boundary_source": boundary_label, "inventory_area": record,
                "rgi6_observation_count": int(result.selected_count)}
    if mapping:
        result.barandun_mapping = mapping
        manifest["barandun_rgi7_mapping"] = mapping
    return result, manifest


def _barandun_rgi7_gmb(label, observation, model_selection, periods, calibration_periods):
    """(result, mapping record) of the Barandun GMB of an RGI 7.0 model; result None when coverage or mapping fails."""
    try:
        result = aggregate_barandun_gmb(observation, periods, calibration_periods=calibration_periods)
    except BarandunCoverageError as exc:
        print(f"WARNING: {label}: GMB_SOURCE = 'barandun' but {exc}; the GMB observation uses the Hugonnet et al. "
              "(2021) basin mean of the RGI 6.0 glaciers instead.")
        return None, {"passed": False, "reason": str(exc)}
    keys = set(zip(result.rgi_codes["O1Region"].astype(int), result.rgi_codes["ID_RGI"].astype(int)))
    barandun = observation[[(int(r), int(n)) in keys for r, n in zip(observation["O1Region"], observation["ID_RGI"])]]
    s7, mapping = map_barandun_to_rgi7(barandun, model_selection)
    print(f"Barandun -> RGI 7.0 ({label}): {mapping['barandun_rgi6_glaciers']} Barandun glaciers "
          f"({mapping['barandun_rgi6_km2']:.1f} km2) -> {mapping['rgi7_glaciers']} RGI 7.0 glaciers "
          f"({mapping['rgi7_model_km2']:.1f} km2): q_A {mapping['q_area']:+.1%}, q_O {mapping['q_overlap']:.1%}, "
          f"q_F {mapping['q_foreign']:.1%}.")
    if not mapping["passed"]:
        print(f"WARNING: {label}: GMB_SOURCE = 'barandun' but the Barandun glaciers map to RGI 7.0 glaciers badly "
              f"(limits |q_A| <= {mapping['q_area_abs_max']:.0%}, q_O >= {mapping['q_overlap_min']:.0%}, "
              f"q_F <= {mapping['q_foreign_max']:.0%}); the GMB observation uses the Hugonnet et al. (2021) basin "
              "mean of the RGI 6.0 glaciers instead.")
        return None, mapping
    result.rgi_codes = s7
    return result, mapping


OWN_GMB_SOURCE_NAME = "user table (outlet column use_own_gmb_obs)"
OWN_GMB_AGGREGATION_METHOD = "none: one observation group per glacier (gmb1, gmb2, ...)"
OWN_GMB_WEIGHT_SOURCE = "per-glacier user observation (model glacier reference area)"


def _target_own_gmb_path(group_sorted: pd.DataFrame, target_name: str) -> str | None:
    """use_own_gmb_obs of a model: one GMB observation per model, so the outlets must agree."""
    if OWN_GMB_COL not in group_sorted.columns:
        return None
    paths = {resolve_runoff_path(value) for value in group_sorted[OWN_GMB_COL] if not _is_blank_cell(value)}
    if len(paths) > 1:
        raise ValueError(f"Outlets of model '{target_name}' give different {OWN_GMB_COL} files ({sorted(paths)}); "
                         "one model has one glacier mass balance observation.")
    return paths.pop() if paths else None


def _build_own_gmb(target_name: str, obs_dir: str, input_dir: str, own_path: str):
    """(sheets {gmb1: frame, ...}, RGIcode frame, copied table, (first, last year)) of a user GMB table.

    Every glacier must be a model glacier of the model's inventory; each becomes its own observation group.
    """
    import shutil

    inventory = model_glacier_inventory(input_dir)
    table = own_gmb.read_table(own_path)
    table_inventory = own_gmb.table_inventory(table)
    label = own_gmb.INVENTORY_LABELS[inventory]
    if table_inventory != inventory:
        raise ValueError(f"{OWN_GMB_COL} of '{target_name}': the table lists {own_gmb.INVENTORY_LABELS[table_inventory]} "
                         f"glacier ids, but the model uses {label} outlines; give the {label} ids of the glaciers "
                         f"(or build the model with GLACIER_OUTLINES = \"{table_inventory}\").")
    selected = select_rgi_by_glacier_csv(
        os.path.join(input_dir, "glacier.csv"),
        clone_map=os.path.join(input_dir, "clone.map"),
        glacier_grid_map=os.path.join(input_dir, "model_ID2.map"),
    )
    by_id = {str(rgi).upper(): row for rgi, row in zip(selected["rgiid"], selected.to_dict("records"))}
    missing = [rgi for rgi in table if rgi.upper() not in by_id]
    if missing:
        raise ValueError(
            f"The glacier mass balance table {Path(own_path).name} ({OWN_GMB_COL}) lists {len(missing)} glacier(s) "
            f"that are not in the model basin (outside the boundary, or no {label} glacier there): "
            f"{', '.join(missing[:10])}{' ...' if len(missing) > 10 else ''}. Remove them from the table and "
            "submit again.")
    # A glacier mostly outside the model is simulated only in its in-model part.
    try:
        attributes_csv = RGI_V6_ATTRIBUTES_CSV if inventory == "rgi6" else RGI_V7_ATTRIBUTES_CSV
        attributes = pd.read_csv(attributes_csv, usecols=["RGIId", "Area"])
        areas = dict(zip(attributes["RGIId"].str.upper(), attributes["Area"] * 1e6))
        for rgi in table:
            whole = areas.get(rgi.upper())
            inside = float(by_id[rgi.upper()]["weight_area"])
            if whole and inside < 0.5 * whole:
                print(f"WARNING: {OWN_GMB_COL}: only {inside / whole:.0%} of {rgi} lies in the model; its simulated "
                      "balance covers that part only, the observation the whole glacier.")
    except (OSError, ValueError, KeyError) as exc:
        print(f"Glacier inventory areas not checked ({exc}).")
    sheets, rows = {}, []
    for index, (rgi, records) in enumerate(table.items(), start=1):
        frame = pd.DataFrame([{"period": r["period"], "value": r["value"], "err": r["err"]} for r in records])
        frame["RGIId"] = rgi
        sheets[f"gmb{index}"] = frame
        # rgiid: RGI 7.0 numbers overlap RGI 6.0 ones.
        rows.append({k: by_id[rgi.upper()][k] for k in ("O1Region", "ID_RGI", "ID_ROW", "rgiid")})
    copied = os.path.join(obs_dir, "own_gmb_observations" + Path(own_path).suffix.lower())
    if os.path.abspath(copied) != os.path.abspath(own_path):
        shutil.copyfile(own_path, copied)
    print(f"Own glacier mass balance for '{target_name}': {len(sheets)} glacier(s) from {own_path} "
          f"(groups gmb1..gmb{len(sheets)}); Hugonnet is not used.")
    return sheets, pd.DataFrame(rows), copied, own_gmb.year_span(table)


def _target_observation_plan(group_sorted: pd.DataFrame, target_name: str, input_dir: str) -> dict[str, str]:
    """{"scf": status, "gmb": status}: "calibrated", "calibrate_scf=no", "calibrate_gmb=no" or "no glaciers in the model"."""
    plan = {"scf": "calibrated", "gmb": "calibrated"}
    if _shared_calibration_choice(group_sorted, "scf", target_name) == "no":
        plan["scf"] = "calibrate_scf=no"
    if _shared_calibration_choice(group_sorted, "gmb", target_name) == "no":
        plan["gmb"] = "calibrate_gmb=no"
    elif glacier_csv_row_count(os.path.join(input_dir, "glacier.csv")) == 0:
        plan["gmb"] = "no glaciers in the model"
    return plan


def _automatic_window(group_sorted, target_name, plan, gmb_start_year, gmb_end_year, parsed_by_id,
                      gmb_label="Hugonnet GMB"):
    """(first, last year) of the automatic calibration window (as in prepare_SPHYpreprocessCFG), or None."""
    try:
        if _target_period_windows(group_sorted, target_name) is not None:
            return None
        limits = automatic_window_limits(
            group_sorted, target_name,
            modis_years=(int(GEE_SNOW_START_YEAR), int(GEE_SNOW_END_YEAR)) if plan["scf"] == "calibrated" else None,
            gmb_years=(int(gmb_start_year), int(gmb_end_year)) if plan["gmb"] == "calibrated" else None,
            gmb_label=gmb_label,
            parsed_by_id=parsed_by_id,
        )
        if not limits:
            return None
        return resolve_window_limits(limits, target_name)
    except ValueError as exc:
        print(f"Automatic calibration window of '{target_name}' not resolved here ({exc}); "
              "the runoff coverage below refers to the whole record.")
        return None


def prepare_observations(
    config_df: pd.DataFrame,
    output_dir: str,
    gmb_start_year: int,
    gmb_end_year: int,
    hydromodel_dirname: str = "HydroModel",
    hydromodel_root: str | None = None,
    isolated_basins: bool = False,
    skip_scf: bool = False,
    skip_gmb: bool = False,
) -> None:
    """Observation packages of the selected models; observation.xlsx is replaced only when complete."""
    config_df = normalize_outlet_columns(config_df)
    _require_columns(config_df, REQUIRED_CONFIG_COLS, "Config table")

    flags = [parse_bool(value, f"{PREPARE_COL} of outlet {oid}", default=False)
             for oid, value in zip(config_df["id"], config_df[PREPARE_COL])]
    selected = config_df[flags].copy()
    if selected.empty:
        return

    selected_hydromodel_root = hydromodel_root or os.path.join(output_dir, hydromodel_dirname)

    selected = _annotate_basin_geometry(selected, output_dir)
    selected = selected.sort_values([SOURCE_BASIN_RANK_COL, "id"]).reset_index(drop=True)

    basin_entries = _make_basin_entries(selected, output_dir)
    for entry in basin_entries:
        if not os.path.exists(str(entry["path"])):
            raise FileNotFoundError(f"Missing basin boundary: {entry['path']}")
    basin_hierarchy, parent_map = _build_basin_hierarchy(basin_entries)
    if basin_hierarchy:
        print(f"Detected basin hierarchy across selected basins: {basin_hierarchy}")

    targets: list[tuple[str, str, pd.DataFrame]] = []
    target_signatures: set[tuple[str, ...]] = set()

    def add_target(target_name: str, target_kind: str, target_df: pd.DataFrame) -> None:
        signature = _target_basin_signature(target_df)
        if signature in target_signatures:
            return
        targets.append((str(target_name), target_kind, target_df))
        target_signatures.add(signature)

    if isolated_basins:
        for _, row in selected.iterrows():
            target_df = pd.DataFrame([row]).reset_index(drop=True)
            target_df[TARGET_BASIN_INDEX_COL] = [1]
            add_target(str(row["id"]), "ID", target_df)
    else:
        if GROUP_COL in selected.columns:
            for group_name, group_df in selected.groupby(GROUP_COL, dropna=False):
                group_roots = [str(x) for x in group_df["id"].tolist()]
                group_sorted = _expand_target_with_descendants(selected, group_roots, parent_map)
                add_target(str(group_name), "Group", group_sorted)

        # Per-id targets unless a group already holds the same basin set.
        for _, row in selected.iterrows():
            id_df = _expand_target_with_descendants(selected, [str(row["id"])], parent_map)
            add_target(str(row["id"]), "ID", id_df)

    for target_name, target_kind, group_sorted in targets:
        if not target_has_calibration(group_sorted, target_name):
            print(f"Plain model '{target_name}': all observations disabled; no observation workbook or remote request.")
            continue
        winter_month = _target_winter_months(group_sorted, target_name)
        n_bands = _target_scf_bands(group_sorted, target_name, GEE_SNOW_ELEV_BANDS)
        parsed_runoff_by_index = {}
        parsed_by_id: dict[str, RunoffParsed] = {}
        for _, row in group_sorted.iterrows():
            basin_index = int(row[TARGET_BASIN_INDEX_COL])
            if _is_blank_runoff_path(row[RUNOFF_PATH_COL]):
                parsed_runoff_by_index[basin_index] = None
            else:
                runoff_path = resolve_runoff_path(row[RUNOFF_PATH_COL])
                parsed_runoff_by_index[basin_index] = _parse_runoff_df(
                    _load_runoff(runoff_path),
                    runoff_path,
                )
                parsed_by_id[str(row["id"])] = parsed_runoff_by_index[basin_index]

        obs_dir = os.path.join(selected_hydromodel_root, target_name, "observations")
        os.makedirs(obs_dir, exist_ok=True)
        _check_observation_boundary_manifest(obs_dir, target_name)

        observation_path = os.path.join(obs_dir, "observation.xlsx")
        runoff_summary_path = os.path.join(obs_dir, "runoff_data_summary.txt")
        choose_glac_path = os.path.join(obs_dir, "choose_glac_id.csv")
        input_dir = _runmodel_input_dir(selected_hydromodel_root, target_name)
        glacier_csv = os.path.join(input_dir, "glacier.csv")

        # SCF and GMB first; observation.xlsx only once every product is available.
        plan = _target_observation_plan(group_sorted, target_name, input_dir)
        scf_path = gmb_path = None
        scf_sheets: dict[str, pd.DataFrame] = {}
        gmb_out = rgi_out = None
        own_gmb_sheets: dict[str, pd.DataFrame] = {}
        own_gmb_path = _target_own_gmb_path(group_sorted, target_name) if plan["gmb"] == "calibrated" else None
        gmb_years = (gmb_start_year, gmb_end_year)
        if plan["scf"] == "calibrated":
            scf_path = _ensure_target_scf_workbook(
                target_name=target_name,
                obs_dir=obs_dir,
                input_dir=input_dir,
                skip_scf=skip_scf,
                n_bands=n_bands,
            )
            scf_sheets = _load_scf_sheets(scf_path)
        else:
            print(f"No SCF observation for '{target_name}' ({plan['scf']}); no Earth Engine request.")
            stale_check = os.path.join(obs_dir, SCF_PIXEL_CHECK)
            if os.path.exists(stale_check):
                os.remove(stale_check)
        if plan["gmb"] == "calibrated" and own_gmb_path:
            try:
                own_gmb_sheets, rgi_out, gmb_path, span = _build_own_gmb(target_name, obs_dir, input_dir, own_gmb_path)
            except NoModelGlaciersError as exc:
                plan["gmb"] = "no glaciers in the model"
                print(f"No GMB observation: {exc}")
            else:
                gmb_years = (span[0], span[1] + 1)  # [start, end) like the Hugonnet years
        elif plan["gmb"] == "calibrated":
            try:
                gmb_path = _ensure_target_gmb_workbook(
                    target_name=target_name,
                    obs_dir=obs_dir,
                    input_dir=input_dir,
                    periods=target_gmb_periods(group_sorted, target_name, gmb_start_year, gmb_end_year),
                    skip_gmb=skip_gmb,
                    calibration_periods=target_gmb_calibration_periods(group_sorted, target_name, gmb_start_year,
                                                                       gmb_end_year),
                )
            except NoModelGlaciersError as exc:
                plan["gmb"] = "no glaciers in the model"
                print(f"No GMB observation: {exc}")
            else:
                gmb_out, rgi_out = _load_gmb(gmb_path)
                _write_gmb_annual_observation(gmb_path, input_dir)
        if plan["gmb"] != "calibrated":
            print(f"No GMB observation for '{target_name}' ({plan['gmb']}).")
            if os.path.exists(choose_glac_path):
                os.remove(choose_glac_path)

        summary_lines = [f"{target_kind}: {target_name}"]
        # Automatic window mode: runoff coverage is judged inside the window of the cfg generator.
        auto_window = _automatic_window(group_sorted, target_name, plan, *gmb_years, parsed_by_id,
                                        gmb_label="own GMB" if own_gmb_sheets else "Hugonnet GMB")

        if (not scf_sheets and plan["gmb"] != "calibrated"
                and all(_is_blank_runoff_path(row[RUNOFF_PATH_COL]) for _, row in group_sorted.iterrows())):
            # An Excel workbook needs at least one sheet.
            raise ValueError(
                f"'{target_name}' has no observation to calibrate against: "
                f"no runoff, no snow cover, and for glacier mass balance: {plan['gmb']}. "
                "Add a runoff file or calibrate snow cover, or switch the automatic calibration off."
            )
        with atomic_output(observation_path) as observation_tmp, pd.ExcelWriter(observation_tmp) as writer:
            for _, row in group_sorted.iterrows():
                basin_index = int(row[TARGET_BASIN_INDEX_COL])

                if _is_blank_runoff_path(row[RUNOFF_PATH_COL]):
                    summary_lines.extend(
                        [
                            f"BasinIndex: {basin_index}",
                            f"id: {row['id']}",
                            "runoff_data_path: <empty>",
                            "runoff_used: no",
                            "time_scale: empty",
                            "start_time: ",
                            "end_time: ",
                            "expected_count: 0",
                            "actual_count: 0",
                            "missing_ratio: 1.000000",
                            "",
                        ]
                    )
                    continue

                runoff_path = resolve_runoff_path(row[RUNOFF_PATH_COL])
                runoff_source_name = os.path.basename(runoff_path) or "<uploaded runoff file>"
                parsed = parsed_runoff_by_index[basin_index]

                parsed.data.to_excel(writer, sheet_name=f"TR{basin_index}", index=False)

                if parsed.scale == "daily":
                    winter_df = parsed.data[parsed.data["month"].isin(winter_month)][["year", "month", "day", "value"]]
                else:
                    winter_df = parsed.data[parsed.data["month"].isin(winter_month)][["year", "month", "value"]]
                winter_df.to_excel(writer, sheet_name=f"WR{basin_index}", index=False)

                area_km2 = float("nan")
                if SOURCE_BASIN_AREA_COL in row and pd.notna(row[SOURCE_BASIN_AREA_COL]):
                    area_km2 = float(row[SOURCE_BASIN_AREA_COL]) / 1e6  # projected m2 -> km2
                specific_runoff = specific_runoff_mm_per_year(parsed.mean_value, area_km2)
                low, high = SPECIFIC_RUNOFF_MM_PER_YEAR_RANGE
                if specific_runoff != specific_runoff:
                    unit_check = "not checked (basin area or mean discharge unavailable)"
                elif specific_runoff < low or specific_runoff > high:
                    unit_check = (
                        f"WARNING: {specific_runoff:.0f} mm/yr is outside {low:.0f}-{high:.0f} mm/yr; "
                        "runoff must be discharge in m3/s"
                    )
                    print(f"Warning: runoff of '{row['id']}' ({runoff_source_name}): {unit_check}.")
                else:
                    unit_check = "ok"
                if parsed.sentinel_count:
                    codes = ", ".join(f"{v:g}" for v in parsed.sentinel_values[:5])
                    codes += " ..." if len(parsed.sentinel_values) > 5 else ""
                    print(
                        f"WARNING: runoff of '{row['id']}' ({runoff_source_name}) has {parsed.sentinel_count} "
                        f"negative or non-finite values ({codes}); discharge in m3/s cannot be negative, "
                        "so they are treated as missing-value codes and left blank."
                    )
                if parsed.nan_count:
                    print(
                        f"Warning: runoff of '{row['id']}' has {parsed.nan_count} rows without a value "
                        f"({parsed.nan_ratio:.1%}); years: {', '.join(str(y) for y in parsed.years_with_nan)}."
                    )
                for message in runoff_value_warnings(parsed, f"'{row['id']}' ({runoff_source_name})"):
                    print(message)
                window_years = None
                window_label = None
                if "runoff_yrs" in row.index and not _is_blank_cell(row["runoff_yrs"]):
                    window_years = _parse_year_range_cell(row["runoff_yrs"], "runoff_yrs")
                elif auto_window is not None:
                    window_years = auto_window
                    window_label = f"{auto_window[0]}-{auto_window[1]} (automatic window)"
                coverage = runoff_window_coverage(parsed, window_years, window_label)
                window_check = "ok"
                if coverage["missing_ratio"] > RUNOFF_WINDOW_MISSING_WARNING:
                    window_check = (
                        f"WARNING: {coverage['missing_ratio']:.0%} of the {parsed.scale} time steps in "
                        f"{coverage['window']} have no runoff value "
                        f"({coverage['valid_count']} of {coverage['expected_count']} present)"
                    )
                    valid_rows = parsed.data[parsed.data["value"].notna()]
                    if parsed.scale == "daily" and not valid_rows.empty and _looks_monthly(
                        pd.to_datetime(valid_rows[["year", "month", "day"]])
                    ):
                        window_check += (
                            "; the record has one value per month - if it is monthly data, "
                            "use year, month, value columns"
                        )
                    print(f"WARNING: runoff of '{row['id']}' ({runoff_source_name}): {window_check}.")
                summary_lines.extend(
                    [
                        f"BasinIndex: {basin_index}",
                        f"id: {row['id']}",
                        f"Runoff_data_file: {runoff_source_name}",
                        "runoff_used: yes",
                        f"time_scale: {parsed.scale}",
                        f"start_time: {parsed.start.strftime('%Y-%m-%d')}",
                        f"end_time: {parsed.end.strftime('%Y-%m-%d')}",
                        f"expected_count: {parsed.expected_count}",
                        f"actual_count: {parsed.actual_count}",
                        f"missing_ratio: {parsed.missing_ratio:.6f}",
                        f"nan_count: {parsed.nan_count}",
                        f"nan_ratio: {parsed.nan_ratio:.6f}",
                        f"valid_ratio: {(parsed.actual_count - parsed.nan_count) / parsed.expected_count if parsed.expected_count else 0:.6f}",
                        "years_with_nan: " + (", ".join(str(y) for y in parsed.years_with_nan) or "none"),
                        f"negative_or_sentinel_count: {parsed.sentinel_count}",
                        "negative_or_sentinel_values: "
                        + (", ".join(f"{v:g}" for v in parsed.sentinel_values) or "none"),
                        f"non_numeric_count: {parsed.non_numeric_count}",
                        "suspected_missing_codes: "
                        + (", ".join(f"{v:g}" for v in parsed.suspect_code_values) or "none"),
                        f"date_interpretation: {parsed.date_note or 'as given'}",
                        f"calibration_window: {coverage['window']}",
                        f"calibration_window_expected_count: {coverage['expected_count']}",
                        f"calibration_window_valid_count: {coverage['valid_count']}",
                        f"calibration_window_missing_ratio: {coverage['missing_ratio']:.6f}",
                        f"calibration_window_check: {window_check}",
                        f"mean_discharge_m3s: {parsed.mean_value:.4f}",
                        f"basin_area_km2: {area_km2:.2f}",
                        f"specific_runoff_mm_yr: {specific_runoff:.1f}",
                        f"unit_check: {unit_check}",
                        "",
                    ]
                )

            for sheet_name, df_sheet in scf_sheets.items():
                band_num = re.findall(r"\d+", sheet_name)[0]
                out_name = f"scf{band_num}"
                df_sheet.to_excel(writer, sheet_name=out_name, index=False)

            if gmb_out is not None:
                gmb_out.to_excel(writer, sheet_name="gmb_mean", index=False)
            for sheet_name, frame in own_gmb_sheets.items():
                frame.to_excel(writer, sheet_name=sheet_name, index=False)

        summary_lines.append(f"scf_observation: {plan['scf']}")
        summary_lines.append(f"gmb_observation: {plan['gmb']}")
        if rgi_out is not None:
            choose_glacier_df(rgi_out).to_csv(choose_glac_path, index=False)
        with open(runoff_summary_path, "w", encoding="utf-8") as f:
            f.write("\n".join(summary_lines).strip() + "\n")
        _write_observation_boundary_manifest(
            obs_dir=obs_dir,
            target_name=target_name,
            scf_path=scf_path,
            gmb_path=gmb_path,
            choose_glac_path=choose_glac_path,
            gmb_weight_source=OWN_GMB_WEIGHT_SOURCE if own_gmb_sheets else _gmb_weight_source(glacier_csv),
            gmb_source=(OWN_GMB_SOURCE_NAME if own_gmb_sheets
                        else gmb_source_used(gmb_path) if gmb_path else None),
            scf_status=plan["scf"],
            gmb_status=plan["gmb"],
            glacier_csv_sha256=file_sha256(glacier_csv) if gmb_path and os.path.exists(glacier_csv) else None,
        )
        _write_observation_readme(
            obs_dir=obs_dir,
            target_name=target_name,
            runoff_summary_path=runoff_summary_path,
            scf_path=scf_path,
            gmb_path=gmb_path,
            choose_glac_path=choose_glac_path,
        )

"""Preprocess cfg of every SPHY model (independent basin or group) from the outlet table and observations."""

from __future__ import annotations

import ast
import os
from pathlib import Path
import re
import json
import math
from dataclasses import dataclass

import pandas as pd

from delineator import preflight
from delineator.config_values import (ACCEPTED_WORDS, absolute_path_text, clone_cover_decision, clone_cover_message,
                                      default_database_root, parse_bool, validation_enabled)
from delineator.outlet_table import (
    FORCING_CUT_COL,
    GROUP_COL,
    MODEL_RES_COL,
    PREPARE_COL,
    RUNOFF_PATH_COL,
    SCF_BANDS_COL,
    WINTER_MONTHS_COL,
    basin_boundary_path,
    normalize_outlet_columns,
    parse_winter_months,
    resolve_runoff_path,
)
from delineator.runoff_parse import RunoffParsed, parse_runoff_file


REQUIRED_COLS = [
    PREPARE_COL,
    "id",
    RUNOFF_PATH_COL,
]
TARGET_BASIN_INDEX_COL = "_TargetBasinIndex"
SOURCE_BASIN_AREA_COL = "_BasinArea"
SOURCE_BASIN_RANK_COL = "_BasinRank"
try:
    from config import SCF_EXCLUDE_GLACIER
except ImportError:
    SCF_EXCLUDE_GLACIER = True


def _model_resolution(value: object) -> str:
    """Validate a grid size in metres and return it as the cfg text."""
    try:
        resolution = float(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(f"model_res must be a positive finite number in metres, got: {value!r}") from None
    if isinstance(value, bool) or not math.isfinite(resolution) or resolution <= 0:
        raise ValueError(f"model_res must be a positive finite number in metres, got: {value!r}")
    return str(int(resolution)) if resolution.is_integer() else str(resolution)


def _local_network_settings(directory, boundary_paths, model_resolution, explicit_outlets=None):
    """cfg settings of a local network bundle: its station as flow_outlets, no clone cover."""
    import geopandas as gpd
    import numpy as np
    from pyproj import Transformer
    from funcs.local_network_bundle import load_local_network_bundle
    bundle = load_local_network_bundle(directory)
    if float(model_resolution) != bundle['resolution']:
        raise ValueError('Local network bundle resolution must equal model_res; no implicit resampling.')
    if len(boundary_paths) != 1:
        raise ValueError('Local network bundle requires one independent basin.')
    polygon = gpd.read_file(boundary_paths[0]).to_crs(bundle['crs']).geometry.unary_union
    if polygon.symmetric_difference(bundle['polygon']).area > max(1e-4, polygon.area * 1e-8):
        raise ValueError('Configured basin differs from local network bundle boundary.')
    row, col = np.argwhere(bundle['station'] == 1)[0]
    x, y = bundle['transform'] * (float(col) + .5, float(row) + .5)
    if explicit_outlets is not None:
        try:
            supplied = json.loads(str(explicit_outlets))
            if len(supplied) != 1 or len(supplied[0]) != 2:
                raise ValueError('Expected one longitude/latitude pair.')
            sx, sy = Transformer.from_crs(4326, bundle['crs'], always_xy=True).transform(*supplied[0])
            if not np.isfinite([sx, sy]).all() or np.hypot(sx-x, sy-y) > .01:
                raise ValueError('Outlet is not the bundle station.')
        except (ValueError, TypeError, KeyError) as exc:
            raise ValueError('Explicit flow_outlets conflict with the selected local network bundle.') from exc
    lon, lat = Transformer.from_crs(bundle['crs'], 4326, always_xy=True).transform(x, y)
    return dict(local_network_bundle=str(bundle['root']),
                flow_outlets=json.dumps([[lon, lat]]), clone_cover_polygon='no')


def own_boundary_bundle(boundary_paths, target_name):
    """Local network bundle of an own boundary (use_own_boundary, from <id>.delineation.json), or ""."""
    found = []
    for path in boundary_paths:
        record = Path(path).with_suffix(".delineation.json")
        if not record.is_file():
            continue
        diagnostic = json.loads(record.read_text(encoding="utf-8"))
        bundle = (diagnostic.get("local_network_bundle") or {}).get("path")
        if diagnostic.get("boundary_source") == "user_upload" and diagnostic.get("accepted", True) and bundle:
            found.append(bundle)
    if found and len(boundary_paths) != 1:
        raise ValueError(f"Model '{target_name}' contains an outlet with use_own_boundary; such an outlet must be an "
                         "independent model (no group, GENERATE_ISOLATED_HYDROMODEL = yes).")
    return found[0] if found else ""


def _flow_direction_settings(cfg_overrides: dict[str, str]) -> dict[str, str]:
    """Basin-fraction weighting, clone cover request and MERIT paths of the cfg."""
    import sys
    cfg = sys.modules.get("config")
    weighting = str(cfg_overrides.get("basin_fraction_weighting",
                                      getattr(cfg, "BASIN_FRACTION_WEIGHTING", "yes"))).strip().lower()
    if weighting not in {"yes", "no"}:
        raise ValueError('BASIN_FRACTION_WEIGHTING must be "yes" or "no".')
    # Requested here; decided per model in _clone_cover_setting
    cover = parse_bool(cfg_overrides.get("clone_cover_polygon", getattr(cfg, "CLONE_COVER_POLYGON", True)),
                       "CLONE_COVER_POLYGON", default=True)
    root = _configured_database_root()
    return {
        "basin_fraction_weighting": weighting,
        "clone_cover_polygon": "yes" if cover else "no",
        "merit_fdir_dir": str(cfg_overrides.get("merit_fdir_dir", getattr(cfg, "MERIT_FDIR_DIR", os.path.join(root, "tp_Basin_delineator", "MERIT_Flowdir")))),
        "merit_accum_dir": str(cfg_overrides.get("merit_accum_dir", getattr(cfg, "MERIT_ACCUM_DIR", os.path.join(root, "tp_Basin_delineator", "MERIT_Flowacc")))),
    }


def _clone_cover_setting(flow_settings: dict[str, str], polygon_count: int, target_name: str = "") -> str:
    """[General] clone_cover_polygon of one model: yes only for a single-basin model with weighting on."""
    requested = flow_settings.get("clone_cover_polygon", "yes") == "yes"
    weighting_on = flow_settings.get("basin_fraction_weighting", "yes") == "yes"
    enabled, reason = clone_cover_decision(requested, weighting_on, polygon_count)
    if requested:
        print((f"{target_name}: " if target_name else "") + clone_cover_message(enabled, reason))
    return "yes" if enabled else "no"


SCF_SIMULATION_FILE = (
    "SCF_TSS_Monthly_without_glacier.csv"
    if parse_bool(SCF_EXCLUDE_GLACIER, "SCF_EXCLUDE_GLACIER")
    else "SCF_TSS_Monthly_with_glacier.csv"
)
# Used when the config sets no SPHY_GLOBAL_DATABASE_DIR
DEFAULT_DATABASE_ROOT = default_database_root()
PERIOD_COLS = {
    "runoff": "runoff_yrs",
    "wr": "wr_yrs",
    "scf": "scf_yrs",
    "gmb": "gmb_yrs",
}
# Optional validation windows: metrics reported as val_<metric>, never calibrated.
VALIDATION_PERIOD_COLS = {
    "runoff": "runoff_val_yrs",
    "wr": "wr_val_yrs",
    "scf": "scf_val_yrs",
    "gmb": "gmb_val_yrs",
}
# calibrate_* switch of each window
PERIOD_SWITCHES = {"runoff": "tr", "wr": "wr", "scf": "scf", "gmb": "gmb"}
YEAR_OVERRIDE_COLS = ("ys", "ye")
SPINUP_COL = "spinupyears"
# Model years: ys = first observation year - spinupyears, ye = last observation year. The groundwater
# steady-state reset needs at least 2 spin-up years (one averaging year, one year to rebuild the seasonal cycle).
DEFAULT_SPINUP_YEARS = 4
MIN_SPINUP_YEARS = 2


@dataclass
class TimeWindow:
    start: pd.Timestamp
    end: pd.Timestamp
    resolution: str  # year | month | day


def _configured_database_root() -> str:
    """SPHY_GLOBAL_DATABASE_DIR of the loaded config, else the default database root."""
    try:
        from config import SPHY_GLOBAL_DATABASE_DIR
    except ImportError:
        return DEFAULT_DATABASE_ROOT

    text = str(SPHY_GLOBAL_DATABASE_DIR).strip()
    if not text:
        return DEFAULT_DATABASE_ROOT
    return absolute_path_text(text).rstrip("/")


def _normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Lower-case the column names (case-insensitive headers) and check the required ones."""
    out = normalize_outlet_columns(df).copy()
    for col in REQUIRED_COLS:
        if col not in out.columns:
            raise ValueError(f"OUTLETS_CSV missing required column: {col}")
    return out


def _drop_blank_config_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Drop rows whose required cells are all blank."""
    cols = [col for col in REQUIRED_COLS if col in df.columns]
    if not cols:
        return df

    blank_required = df[cols].apply(lambda col: col.map(_is_blank_cell)).all(axis=1)
    if not blank_required.any():
        return df

    dropped = int(blank_required.sum())
    out = df.loc[~blank_required].copy()
    print(f"Dropped {dropped} blank outlet row(s) from configuration table.")
    return out.reset_index(drop=True)


def _is_blank_cell(value: object) -> bool:
    """True for NaN and blank or 'nan'/'none'/'null' text."""
    if pd.isna(value):
        return True
    text = str(value).strip()
    return text == "" or text.lower() in {"nan", "none", "null", "<na>"}


def _is_blank_runoff_path(value: object) -> bool:
    """True for a blank runoff_data_path cell."""
    return _is_blank_cell(value)


def _require_nonblank_groups_when_grouped(selected: pd.DataFrame) -> None:
    """Grouped models (GENERATE_ISOLATED_HYDROMODEL = no) need a group on every prepared row."""
    if GROUP_COL not in selected.columns:
        return

    yes_rows = selected[selected["flag"] == "yes"].copy()
    missing = yes_rows[yes_rows[GROUP_COL].map(_is_blank_cell)]
    if missing.empty:
        return

    ids = ", ".join(str(value) for value in missing["id"].head(20).tolist())
    extra = "" if len(missing) <= 20 else f", ... ({len(missing)} total)"
    raise ValueError(
        "GENERATE_ISOLATED_HYDROMODEL is 'no', so every "
        "prepare_sphy_observations=yes outlet must have a non-empty group. "
        "Fill the group column in OUTLETS_CSV, or set "
        "GENERATE_ISOLATED_HYDROMODEL='yes' for independent basin runs. "
        f"Missing group for id(s): {ids}{extra}"
    )


YEAR_RANGE_RE = re.compile(r"(\d{4})\s*[-\u2013]\s*(\d{4})")


def _parse_year_range_cell(value: object, col_name: str) -> tuple[int, int]:
    """'2001-2010' (inclusive years; an en dash is accepted) -> (2001, 2010); nothing else."""
    text = str(value).strip()
    match = YEAR_RANGE_RE.fullmatch(text)
    if match is None:
        raise ValueError(
            f"{col_name} must use year range format xxxx-xxxx, got: {text!r}"
        )
    start_year, end_year = int(match.group(1)), int(match.group(2))
    if start_year > end_year:
        raise ValueError(f"{col_name} start year is after end year: {text!r}")
    return start_year, end_year


def _parse_year_cell(value: object, col_name: str) -> int:
    """A single four-digit year."""
    text = str(value).strip()
    years = [int(x) for x in re.findall(r"(\d{4})", text)]
    if len(years) != 1:
        raise ValueError(f"{col_name} must use year format xxxx, got: {text!r}")
    return years[0]


FORCING_CUT_MODEL = "model"


def _parse_forcing_cut_cell(value: object) -> str | tuple[int, int] | None:
    """forcing_cut cell: None (blank, to the last whole forcing year), 'model' (ys..ye) or (first, last)."""
    if _is_blank_cell(value):
        return None
    text = str(value).strip()
    if text.lower() == FORCING_CUT_MODEL:
        return FORCING_CUT_MODEL
    try:
        return _parse_year_range_cell(text, FORCING_CUT_COL)
    except ValueError:
        raise ValueError(
            f"{FORCING_CUT_COL} must be blank (to the end of the forcing record), {FORCING_CUT_MODEL!r} "
            f"(model years only) or a year range xxxx-xxxx, got: {text!r}"
        ) from None


def _target_forcing_cut(group_df: pd.DataFrame, target_name: str) -> str | tuple[int, int] | None:
    """The forcing_cut setting of one model; outlets sharing the model must agree."""
    if FORCING_CUT_COL not in group_df.columns:
        return None
    values = {_parse_forcing_cut_cell(value) for value in group_df[FORCING_CUT_COL].tolist()}
    values.discard(None)
    if len(values) > 1:
        raise ValueError(f"Conflicting {FORCING_CUT_COL} values for target '{target_name}': {sorted(map(str, values))}")
    return values.pop() if values else None


def _resolve_forcing_cut(setting, ys: int, ye: int, coverage, target_name: str) -> list[int]:
    """[first, last] year of the forcing cut; it must contain the model years ys..ye."""
    if setting == FORCING_CUT_MODEL:
        return [int(ys), int(ye)]
    if setting is None:
        last = preflight.forcing_year_span(coverage)[1] if coverage is not None else int(ye)
        return [int(ys), max(int(ye), last)]
    first, last = int(setting[0]), int(setting[1])
    if first > int(ys) or last < int(ye):
        raise ValueError(
            f"{FORCING_CUT_COL} = {first}-{last} of '{target_name}' must contain the model years {ys}-{ye}.")
    if coverage is not None:
        record_first, record_last = preflight.forcing_year_span(coverage)
        if first < record_first or last > record_last:
            raise ValueError(
                f"{FORCING_CUT_COL} = {first}-{last} of '{target_name}' is outside the whole years "
                f"{record_first}-{record_last} of the forcing record.")
    return [first, last]


def _calibration_choice(row: pd.Series, kind: str) -> str:
    """yes/no of an outlet's calibrate_<kind> switch; blank or missing means yes."""
    value = row.get(f"calibrate_{kind}", "yes")
    if _is_blank_cell(value):
        return "yes"
    try:
        return "yes" if parse_bool(value, f"calibrate_{kind}") else "no"
    except ValueError:
        raise ValueError(
            f"Outlet {row['id']}: calibrate_{kind} must be yes, no, or blank ({ACCEPTED_WORDS}); got {value!r}."
        ) from None


def target_has_calibration(group_df: pd.DataFrame, target_name: str = "") -> bool:
    """True when the model calibrates at least one observation group."""
    shared = [_shared_calibration_choice(group_df, kind, target_name) for kind in ('scf', 'gmb')]
    runoff = [_calibration_choice(row, kind) for _, row in group_df.iterrows() for kind in ('tr', 'wr')]
    return any(choice == 'yes' for choice in shared + runoff)


def _shared_calibration_choice(group_df: pd.DataFrame, kind: str, target_name: str = "") -> str:
    """calibrate_scf / calibrate_gmb of a model; outlets sharing the model must agree."""
    choices = {_calibration_choice(row, kind) for _, row in group_df.iterrows()}
    if len(choices) > 1:
        where = f" of '{target_name}'" if target_name else ""
        ids = ", ".join(f"{row['id']}={_calibration_choice(row, kind)}" for _, row in group_df.iterrows())
        raise ValueError(
            f"Outlets sharing one model{where} must agree on calibrate_{kind} because "
            f"{'the scf bands are' if kind == 'scf' else 'gmb_mean is'} shared ({ids})."
        )
    return choices.pop() if choices else "yes"


def _target_period_windows(
    group_df: pd.DataFrame,
    target_name: str,
) -> dict[str, tuple[int, int]] | None:
    """Calibration windows of one model (runoff_yrs, wr_yrs, scf_yrs, gmb_yrs), or None for the automatic window.

    Calibrated groups fill all windows or none; a group with calibrate_* = no gets the span of the others.
    """
    if all(col not in group_df.columns for col in PERIOD_COLS.values()):
        return None

    parsed_by_key: dict[str, list[tuple[int, int]]] = {}
    blank_by_col: dict[str, list[str]] = {}
    for key, col in PERIOD_COLS.items():
        kind = PERIOD_SWITCHES[key]
        for _, row in group_df.iterrows():
            if _calibration_choice(row, kind) == "no":
                continue
            if col not in group_df.columns or _is_blank_cell(row[col]):
                blank_by_col.setdefault(col, []).append(str(row["id"]))
            else:
                parsed_by_key.setdefault(key, []).append(_parse_year_range_cell(row[col], col))

    if not parsed_by_key:
        return None
    if blank_by_col:
        detail = "; ".join(
            f"{col} (id: {', '.join(ids)})" for col, ids in blank_by_col.items()
        )
        raise ValueError(
            f"Target '{target_name}': the calibration windows are only partly filled. "
            f"Fill {detail}, or leave all windows of the calibrated groups blank to use the "
            "automatic overlap of the observations. Windows of groups with calibrate_*=no "
            "may stay blank."
        )

    windows: dict[str, tuple[int, int]] = {}
    for key, parsed in parsed_by_key.items():
        col = PERIOD_COLS[key]
        start_year = max(start for start, _ in parsed)
        end_year = min(end for _, end in parsed)
        if start_year > end_year:
            values = ", ".join(
                f"{start}-{end}" for start, end in sorted(set(parsed))
            )
            raise ValueError(
                f"{col} values for target '{target_name}' have no common overlap: {values}"
            )
        windows[key] = (start_year, end_year)

    # Window of the groups switched off: the span of the used windows (gmb_yrs end exclusive)
    placeholder = (
        min(start for start, _ in windows.values()),
        max(end - 1 if key == "gmb" else end for key, (_, end) in windows.items()),
    )
    for key in PERIOD_COLS:
        windows.setdefault(key, placeholder)
    return windows


def _target_validation_windows(
    group_df: pd.DataFrame,
    target_name: str,
    calibration_windows: dict[str, tuple[int, int]] | None,
) -> dict[str, tuple[int, int]]:
    """Validation windows of one model (*_val_yrs); they need explicit calibration windows and must not overlap them."""
    windows: dict[str, tuple[int, int]] = {}
    for key, col in VALIDATION_PERIOD_COLS.items():
        if col not in group_df.columns:
            continue
        parsed = [_parse_year_range_cell(row[col], col) for _, row in group_df.iterrows()
                  if _calibration_choice(row, PERIOD_SWITCHES[key]) != "no" and not _is_blank_cell(row[col])]
        if not parsed:
            continue
        if not validation_enabled():
            raise ValueError(f"Target '{target_name}': {col} is set but the build config has VALIDATION = False "
                             "(no validation windows); leave it blank or set VALIDATION = True.")
        if calibration_windows is None:
            raise ValueError(f"Target '{target_name}': {col} needs explicit calibration windows (runoff_yrs, "
                             "wr_yrs, scf_yrs, gmb_yrs); the automatic window has no fixed calibration years.")
        start, end = max(a for a, _ in parsed), min(b for _, b in parsed)
        if start > end:
            raise ValueError(f"{col} values for target '{target_name}' have no common overlap: "
                             + ", ".join(f"{a}-{b}" for a, b in sorted(set(parsed))))
        cal = calibration_windows.get(key)
        # gmb windows are Hugonnet labels with an exclusive end (2000-2010 = 2000..2009).
        overlap = cal is not None and ((start < cal[1] and cal[0] < end) if key == "gmb"
                                       else (start <= cal[1] and cal[0] <= end))
        if overlap:
            raise ValueError(f"Target '{target_name}': {col} {start}-{end} overlaps the calibration window "
                             f"{PERIOD_COLS[key]} {cal[0]}-{cal[1]}; validation years must not be calibrated.")
        windows[key] = (start, end)
    return windows


def _build_validation_sheet_dict(
    obs_path: str,
    calibration_sheet_dates: dict[str, list[str]],
    validation_windows: dict[str, tuple[int, int]],
    target_name: str,
) -> dict[str, list[str]]:
    """validation_sheetname_date: the calibrated sheets clipped to the validation windows (GMB: periods fully inside)."""
    out: dict[str, list[str]] = {}
    for sheet in calibration_sheet_dates:
        key = _sheet_period_key(sheet)
        if key is None or key not in validation_windows:
            continue
        start_year, end_year = validation_windows[key]
        df = pd.read_excel(obs_path, sheet_name=sheet)
        if _is_gmb_sheet(sheet):
            labels = _filter_gmb_period_labels_by_overlap(_extract_gmb_period_labels(df), start_year, end_year)
            if labels:
                out[sheet] = labels
            else:
                print(f"{sheet} of '{target_name}' has no period inside the validation window "
                      f"{start_year}-{end_year}; no validation for it.")
            continue
        window = _extract_window_from_sheet(df, sheet)
        try:
            start, end = _clip_window_to_years(window, (start_year, end_year), sheet)
        except ValueError:
            print(f"{sheet} of '{target_name}' has no data in the validation window "
                  f"{start_year}-{end_year}; no validation for it.")
            continue
        out[sheet] = [_format_by_resolution(start, window.resolution), _format_by_resolution(end, window.resolution)]
    return out


def _target_model_resolution(
    group_df: pd.DataFrame,
    target_name: str,
    cfg_overrides: dict[str, str],
) -> str:
    """Grid size [m] of one model from model_res (outlets must agree); the cfg override only without the column."""
    if MODEL_RES_COL in group_df.columns:
        _require_filled_cells(group_df, MODEL_RES_COL, target_name,
                              "grid size in metres, for example 1000, 5000 or 10000")
        values: dict[float, str] = {}
        for value in group_df[MODEL_RES_COL].tolist():
            text = str(value).strip()
            try:
                values[float(text)] = text
            except ValueError:
                raise ValueError(
                    f"{MODEL_RES_COL} must be a grid size in metres for target '{target_name}', got: {text!r}"
                ) from None
        if len(values) > 1:
            raise ValueError(
                f"Conflicting {MODEL_RES_COL} values for target '{target_name}': {sorted(values.values())}"
            )
        if values:
            return _model_resolution(values.popitem()[1])
    if "model_res" in cfg_overrides:
        return _model_resolution(cfg_overrides["model_res"])
    raise ValueError(
        f"{MODEL_RES_COL} is required in OUTLETS_CSV for target '{target_name}' "
        "(grid size in metres, for example 1000, 5000 or 10000)."
    )


def _require_filled_cells(group_df: pd.DataFrame, col: str, target_name: str, meaning: str) -> None:
    """Error when a row of the model leaves col blank."""
    blank_ids = [str(row["id"]) for _, row in group_df.iterrows() if _is_blank_cell(row[col])]
    if blank_ids:
        raise ValueError(
            f"{col} is blank for outlet(s) {', '.join(blank_ids)} of target '{target_name}'; every "
            f"prepare_sphy_observations=yes row needs it ({meaning})."
        )


def _target_winter_months(group_df: pd.DataFrame, target_name: str) -> list[int]:
    """Winter months of one model (cfg key wintermonth); outlets sharing the model must agree."""
    if WINTER_MONTHS_COL not in group_df.columns:
        raise ValueError(f"OUTLETS_CSV missing required column: {WINTER_MONTHS_COL} (for example 10-3 or 11,12,1,2)")
    _require_filled_cells(group_df, WINTER_MONTHS_COL, target_name, "for example 10-3 or 11,12,1,2")
    parsed: dict[tuple[int, ...], str] = {}
    for value in group_df[WINTER_MONTHS_COL].tolist():
        try:
            months = parse_winter_months(value)
        except ValueError as exc:
            raise ValueError(f"Target '{target_name}': {exc}") from None
        parsed[tuple(months)] = str(value).strip()
    if len(parsed) > 1:
        raise ValueError(
            f"Conflicting {WINTER_MONTHS_COL} values for target '{target_name}': {sorted(parsed.values())}"
        )
    if not parsed:
        raise ValueError(
            f"{WINTER_MONTHS_COL} is required in OUTLETS_CSV for target '{target_name}' "
            "(for example 10-3 or 11,12,1,2)."
        )
    return list(parsed.popitem()[0])


def _target_scf_bands(group_df: pd.DataFrame, target_name: str, default: int) -> int:
    """SCF elevation bands of one model (scf_bands, blank = default); outlets sharing the model must agree."""
    if SCF_BANDS_COL not in group_df.columns:
        return int(default)
    values: set[int] = set()
    for value in group_df[SCF_BANDS_COL].tolist():
        if _is_blank_cell(value):
            continue
        text = str(value).strip()
        try:
            number = float(text)
        except ValueError:
            raise ValueError(
                f"{SCF_BANDS_COL} must be a whole number of SCF elevation bands for target '{target_name}', "
                f"got: {text!r}"
            ) from None
        if number < 1 or number != int(number):
            raise ValueError(
                f"{SCF_BANDS_COL} must be a whole number >= 1 for target '{target_name}', got: {text!r}"
            )
        values.add(int(number))
    if len(values) > 1:
        raise ValueError(
            f"Conflicting {SCF_BANDS_COL} values for target '{target_name}': {sorted(values)} "
            "(the SCF bands are shared by the model)."
        )
    return values.pop() if values else int(default)


def _target_year_overrides(
    group_df: pd.DataFrame,
    target_name: str,
) -> dict[str, int]:
    """Forced ys / ye of one model from the outlet table."""
    overrides: dict[str, int] = {}
    for col in YEAR_OVERRIDE_COLS:
        if col not in group_df.columns:
            continue

        values = [
            value
            for value in group_df[col].tolist()
            if not _is_blank_cell(value)
        ]
        if not values:
            continue

        parsed = [_parse_year_cell(value, col) for value in values]
        unique = sorted(set(parsed))
        if len(unique) > 1:
            raise ValueError(
                f"Conflicting {col} values for target '{target_name}': {unique}"
            )
        overrides[col] = unique[0]

    return overrides


def _target_spinup_years(group_df: pd.DataFrame, target_name: str) -> int:
    """Spin-up years of one model (spinupyears, blank = DEFAULT_SPINUP_YEARS, at least MIN_SPINUP_YEARS)."""
    if SPINUP_COL not in group_df.columns:
        return DEFAULT_SPINUP_YEARS
    values = set()
    for value in group_df[SPINUP_COL].tolist():
        if _is_blank_cell(value):
            continue
        text = str(value).strip()
        try:
            number = float(text)
        except ValueError:
            raise ValueError(f"{SPINUP_COL} must be a whole number of years, got: {text!r}") from None
        if number < 0 or number != int(number):
            raise ValueError(f"{SPINUP_COL} must be a non-negative whole number of years, got: {text!r}")
        if number < MIN_SPINUP_YEARS:
            raise ValueError(
                f"{SPINUP_COL} must be at least {MIN_SPINUP_YEARS} years for target '{target_name}' "
                f"(got {int(number)}): the groundwater steady-state reset needs one averaging year "
                "and one year to rebuild the seasonal cycle before outputs start."
            )
        values.add(int(number))
    if len(values) > 1:
        raise ValueError(f"Conflicting {SPINUP_COL} values for target '{target_name}': {sorted(values)}")
    return values.pop() if values else DEFAULT_SPINUP_YEARS


def _runoff_record_years(
    runoff_path: str, parsed: RunoffParsed | None = None
) -> tuple[tuple[int, int], tuple[int, int] | None]:
    """((first, last) year of the runoff record, (first, last) year with a valid value or None)."""
    if parsed is None:
        if not os.path.exists(runoff_path):
            raise FileNotFoundError(f"Runoff data file not found: {runoff_path}")
        parsed = parse_runoff_file(runoff_path)
    return (int(parsed.start.year), int(parsed.end.year)), parsed.valid_years()


def _choose_group_runoff_window(
    group_df: pd.DataFrame,
    target_name: str = "",
    parsed_by_id: dict[str, RunoffParsed] | None = None,
) -> tuple[int, int] | None:
    """Automatic runoff window: overlap of the valid years of the calibrated records (their union without overlap)."""
    spans: list[tuple[str, int, int]] = []
    for _, row in group_df.iterrows():
        if _is_blank_cell(row[RUNOFF_PATH_COL]):
            continue
        if _calibration_choice(row, "tr") == "no" and _calibration_choice(row, "wr") == "no":
            continue
        runoff_path = resolve_runoff_path(row[RUNOFF_PATH_COL])
        parsed = (parsed_by_id or {}).get(str(row["id"]))
        record, valid = _runoff_record_years(runoff_path, parsed)
        if valid is None:
            raise ValueError(
                f"Runoff record of '{row['id']}' ({os.path.basename(runoff_path)}) has no valid value "
                f"(years {record[0]}-{record[1]}); every value is blank, non-numeric or a negative "
                "missing-value code."
            )
        print(
            f"Runoff record of '{row['id']}': years {record[0]}-{record[1]}, valid values "
            f"{valid[0]}-{valid[1]} (from file {os.path.basename(runoff_path)})"
        )
        spans.append((str(row["id"]), valid[0], valid[1]))
    if not spans:
        return None
    start = max(s for _, s, _ in spans)
    end = min(e for _, _, e in spans)
    if start <= end:
        return start, end
    detail = ", ".join(f"{oid} {s}-{e}" for oid, s, e in spans)
    print(
        f"Warning: the runoff records of '{target_name}' do not overlap ({detail}); "
        "the model years span all of them."
    )
    return min(s for _, s, _ in spans), max(e for _, _, e in spans)


def automatic_window_limits(
    group_df: pd.DataFrame,
    target_name: str,
    modis_years: tuple[int, int] | None,
    gmb_years: tuple[int, int] | None,
    parsed_by_id: dict[str, RunoffParsed] | None = None,
    gmb_label: str = "Hugonnet GMB",
) -> list[tuple[str, int, int]]:
    """(name, first year, last year) of the runoff, MODIS and GMB records that limit the automatic window."""
    limits: list[tuple[str, int, int]] = []
    runoff_window = _choose_group_runoff_window(group_df, target_name, parsed_by_id)
    if runoff_window is not None:
        limits.append(("runoff", int(runoff_window[0]), int(runoff_window[1])))
    if modis_years is not None:
        limits.append(("MODIS SCF", int(modis_years[0]), int(modis_years[1])))
    if gmb_years is not None:
        limits.append((gmb_label, int(gmb_years[0]), int(gmb_years[1]) - 1))
    return limits


def resolve_window_limits(limits: list[tuple[str, int, int]], target_name: str) -> tuple[int, int]:
    """Overlap (first, last year) of automatic_window_limits; an error when they do not overlap."""
    common_start = max(start for _, start, _ in limits)
    common_end = min(end for _, _, end in limits)
    if common_start > common_end:
        detail = ", ".join(f"{name} {start}-{end}" for name, start, end in limits)
        raise ValueError(
            f"Cannot determine a common observation period for '{target_name}': {detail} do not overlap. "
            "Switch off the groups that do not overlap (calibrate_scf / calibrate_gmb = no) "
            "or give the calibration windows (runoff_yrs, ...) explicitly."
        )
    return common_start, common_end


def _clean_geometry(geometry):
    """Invalid geometries repaired with buffer(0)."""
    if geometry is None or geometry.is_empty:
        return geometry
    if not geometry.is_valid:
        geometry = geometry.buffer(0)
    return geometry


def _load_projected_basin_geometries(basin_entries: list[dict[str, object]]) -> list[dict[str, object]]:
    """Basin polygons and areas in the UTM zone of the first basin."""
    import geopandas as gpd
    from shapely.ops import unary_union

    loaded: list[dict[str, object]] = []
    target_crs = None

    for entry in basin_entries:
        shp_path = str(entry["path"])
        gdf = gpd.read_file(shp_path)
        if gdf.empty:
            raise ValueError(f"Basin shapefile is empty: {shp_path}")

        loaded.append({**entry, "gdf": gdf})

        if target_crs is None and gdf.crs is not None:
            try:
                target_crs = gdf.estimate_utm_crs()
            except Exception:
                target_crs = None
            if target_crs is None:
                target_crs = gdf.crs

    basin_infos: list[dict[str, object]] = []
    for item in loaded:
        gdf = item["gdf"]
        if target_crs is not None and gdf.crs is not None and gdf.crs != target_crs:
            gdf = gdf.to_crs(target_crs)

        geometries = [
            _clean_geometry(geom)
            for geom in gdf.geometry
            if geom is not None and not geom.is_empty
        ]
        geometries = [geom for geom in geometries if geom is not None and not geom.is_empty]
        if not geometries:
            raise ValueError(f"Basin shapefile has no usable geometry: {item['path']}")

        basin_geom = _clean_geometry(unary_union(geometries))
        if basin_geom is None or basin_geom.is_empty:
            raise ValueError(f"Basin shapefile has no usable geometry: {item['path']}")

        area = float(basin_geom.area)
        if area <= 0:
            raise ValueError(f"Basin shapefile has non-positive area: {item['path']}")

        basin_infos.append(
            {
                "id": str(item["id"]),
                "order": int(item["order"]),
                "path": str(item["path"]),
                "geometry": basin_geom,
                "area": area,
            }
        )

    return basin_infos


def _build_basin_hierarchy(
    basin_entries: list[dict[str, object]],
    containment_threshold: float = 0.95,
) -> tuple[dict[str, list[str]], dict[str, str | None]]:
    """Nested basins: the parent is the smallest larger basin covering containment_threshold of the child."""
    parent_map: dict[str, str | None] = {str(entry["id"]): None for entry in basin_entries}
    if len(basin_entries) <= 1:
        return {}, parent_map

    basin_infos = _load_projected_basin_geometries(basin_entries)
    order_lookup = {info["id"]: info["order"] for info in basin_infos}
    area_lookup = {info["id"]: float(info["area"]) for info in basin_infos}

    for child in basin_infos:
        child_geom = child["geometry"]
        child_area = float(child["area"])
        candidates: list[tuple[float, int, str]] = []

        for parent in basin_infos:
            if parent["id"] == child["id"]:
                continue
            parent_area = float(parent["area"])
            if parent_area <= child_area:
                continue

            parent_geom = parent["geometry"]
            if not parent_geom.intersects(child_geom):
                continue

            overlap_area = float(parent_geom.intersection(child_geom).area)
            coverage = overlap_area / child_area if child_area > 0 else 0.0
            if coverage >= containment_threshold:
                candidates.append((parent_area, int(parent["order"]), str(parent["id"])))

        if candidates:
            candidates.sort()
            parent_map[str(child["id"])] = candidates[0][2]

    children_by_parent: dict[str, list[str]] = {str(entry["id"]): [] for entry in basin_entries}
    for child_id, parent_id in parent_map.items():
        if parent_id is not None:
            children_by_parent.setdefault(parent_id, []).append(child_id)

    hierarchy = {
        parent_id: sorted(
            children,
            key=lambda child_id: (
                -area_lookup.get(child_id, 0.0),
                order_lookup.get(child_id, 10**9),
                child_id,
            ),
        )
        for parent_id, children in children_by_parent.items()
        if children
    }
    return hierarchy, parent_map


def _make_basin_entries(
    rows_df: pd.DataFrame,
    output_dir: str,
    path_converter=None,
) -> list[dict[str, object]]:
    """{id, order, path} of every basin boundary."""
    entries: list[dict[str, object]] = []
    for _, row in rows_df.iterrows():
        shp_path = basin_boundary_path(output_dir, row["id"])
        if path_converter is not None:
            shp_path = path_converter(shp_path)
        entries.append(
            {
                "id": str(row["id"]),
                "order": int(row.get(SOURCE_BASIN_RANK_COL, 10**9)),
                "path": shp_path,
            }
        )
    return entries


def _annotate_basin_geometry(
    rows_df: pd.DataFrame,
    output_dir: str,
    path_converter=None,
) -> pd.DataFrame:
    """Rows with basin area and area rank (largest first)."""
    out = rows_df.copy()
    temp_entries: list[dict[str, object]] = []
    for fallback_rank, (_, row) in enumerate(out.iterrows(), start=1):
        shp_path = basin_boundary_path(output_dir, row["id"])
        if path_converter is not None:
            shp_path = path_converter(shp_path)
        if not os.path.exists(shp_path):
            raise FileNotFoundError(
                f"Missing basin boundary of outlet {row['id']}: {shp_path}. Delineate the outlet first "
                "(boundaries are written in the OUTPUT_EXT format of hydromodel_config.py)."
            )
        temp_entries.append(
            {
                "id": str(row["id"]),
                "order": fallback_rank,
                "path": shp_path,
            }
        )

    basin_infos = _load_projected_basin_geometries(temp_entries)
    area_lookup = {str(info["id"]): float(info["area"]) for info in basin_infos}
    out[SOURCE_BASIN_AREA_COL] = out["id"].astype(str).map(area_lookup).astype(float)

    area_rank = {
        str(info["id"]): rank
        for rank, info in enumerate(
            sorted(basin_infos, key=lambda item: (-float(item["area"]), str(item["id"]))),
            start=1,
        )
    }
    out[SOURCE_BASIN_RANK_COL] = out["id"].astype(str).map(area_rank).astype(int)
    return out


def _expand_target_with_descendants(
    all_rows_df: pd.DataFrame,
    root_ids: list[str],
    parent_map: dict[str, str | None],
) -> pd.DataFrame:
    """Rows of the root basins and their nested basins, in basin order, with the model basin index."""
    all_rows = all_rows_df.copy()
    all_rows["_id_str"] = all_rows["id"].astype(str)
    row_lookup = {str(row["_id_str"]): row for _, row in all_rows.iterrows()}
    rank_lookup = {
        str(row["_id_str"]): int(row[SOURCE_BASIN_RANK_COL])
        for _, row in all_rows.iterrows()
    }
    area_lookup = {
        str(row["_id_str"]): float(row.get(SOURCE_BASIN_AREA_COL, 0.0))
        for _, row in all_rows.iterrows()
    }

    children_by_parent: dict[str, list[str]] = {}
    for child_id, parent_id in parent_map.items():
        if parent_id is None:
            continue
        if child_id in row_lookup and parent_id in row_lookup:
            children_by_parent.setdefault(parent_id, []).append(child_id)

    def sort_ids(ids):
        return sorted(
            ids,
            key=lambda basin_id: (
                -area_lookup.get(basin_id, 0.0),
                rank_lookup.get(basin_id, 10**9),
                basin_id,
            ),
        )

    target_ids: set[str] = set()
    stack = [str(root_id) for root_id in root_ids if str(root_id) in row_lookup]
    while stack:
        basin_id = stack.pop()
        if basin_id in target_ids:
            continue
        target_ids.add(basin_id)
        stack.extend(children_by_parent.get(basin_id, []))

    ordered_ids: list[str] = []
    visited: set[str] = set()

    def visit(basin_id: str) -> None:
        if basin_id in visited or basin_id not in target_ids:
            return
        visited.add(basin_id)
        ordered_ids.append(basin_id)
        for child_id in sort_ids(children_by_parent.get(basin_id, [])):
            visit(child_id)

    roots = [
        basin_id
        for basin_id in target_ids
        if parent_map.get(basin_id) not in target_ids
    ]
    for basin_id in sort_ids(roots):
        visit(basin_id)
    for basin_id in sort_ids(target_ids - visited):
        visit(basin_id)

    target_df = pd.DataFrame([row_lookup[basin_id] for basin_id in ordered_ids])
    target_df = target_df.drop(columns=["_id_str"], errors="ignore").reset_index(drop=True)
    target_df[TARGET_BASIN_INDEX_COL] = list(range(1, len(target_df) + 1))
    return target_df


def _target_basin_signature(rows_df: pd.DataFrame) -> tuple[str, ...]:
    """Ordered basin ids of a model."""
    return tuple(str(x) for x in rows_df["id"].tolist())


def _extract_window_from_sheet(df: pd.DataFrame, sheet_name: str) -> TimeWindow:
    """First and last date and resolution (day, month, year) of an observation sheet."""
    data = df.dropna(how="all")
    if data.empty:
        raise ValueError(f"Observation sheet is empty: {sheet_name}")

    cols = {str(c).strip().lower(): c for c in data.columns}

    if "year" in cols and "month" in cols and "day" in cols:
        dt = pd.to_datetime(
            {
                "year": pd.to_numeric(data[cols["year"]], errors="coerce"),
                "month": pd.to_numeric(data[cols["month"]], errors="coerce"),
                "day": pd.to_numeric(data[cols["day"]], errors="coerce"),
            },
            errors="coerce",
        ).dropna()
        if dt.empty:
            raise ValueError(f"Cannot parse daily time range in sheet: {sheet_name}")
        return TimeWindow(dt.min(), dt.max(), "day")

    if "year" in cols and "month" in cols:
        y = pd.to_numeric(data[cols["year"]], errors="coerce")
        m = pd.to_numeric(data[cols["month"]], errors="coerce")
        dt = pd.to_datetime({"year": y, "month": m, "day": 1}, errors="coerce").dropna()
        if dt.empty:
            raise ValueError(f"Cannot parse monthly time range in sheet: {sheet_name}")
        return TimeWindow(dt.min(), dt.max(), "month")

    if "year" in cols:
        y = pd.to_numeric(data[cols["year"]], errors="coerce").dropna().astype(int)
        if y.empty:
            raise ValueError(f"Cannot parse yearly time range in sheet: {sheet_name}")
        return TimeWindow(
            pd.Timestamp(year=int(y.min()), month=1, day=1),
            pd.Timestamp(year=int(y.max()), month=12, day=31),
            "year",
        )

    if "period" in cols:
        years = []
        for val in data[cols["period"]].dropna().astype(str):
            found = re.findall(r"(\d{4})", val)
            if not found:
                continue
            years.extend(int(x) for x in found)
        if not years:
            raise ValueError(f"Cannot parse 'period' year range in sheet: {sheet_name}")
        return TimeWindow(
            pd.Timestamp(year=min(years), month=1, day=1),
            pd.Timestamp(year=max(years), month=12, day=31),
            "year",
        )

    date_like_cols = [
        c for c in data.columns if "date" in str(c).strip().lower() or "time" in str(c).strip().lower()
    ]
    for c in date_like_cols:
        parsed = pd.to_datetime(data[c], errors="coerce").dropna()
        if parsed.empty:
            continue
        has_day = (parsed.dt.day != 1).any()
        has_month = (parsed.dt.month != 1).any()
        if has_day:
            resolution = "day"
        elif has_month:
            resolution = "month"
        else:
            resolution = "year"
        return TimeWindow(parsed.min(), parsed.max(), resolution)

    raise ValueError(f"Unable to detect time range in observation sheet: {sheet_name}")


def _format_by_resolution(ts: pd.Timestamp, resolution: str) -> str:
    if resolution == "year":
        return f"{ts.year:04d}"
    if resolution == "month":
        return ts.strftime("%Y-%m")
    return ts.strftime("%Y-%m-%d")


def _year_bounds_from_date_token(token: str) -> tuple[int, int]:
    """(first, last) year of a date or period text."""
    raw = str(token).strip()
    if not raw:
        raise ValueError("Empty date token")
    year_hits = [int(x) for x in re.findall(r"(\d{4})", raw)]
    if len(year_hits) >= 2:
        return year_hits[0], year_hits[-1]
    if len(year_hits) == 1:
        return year_hits[0], year_hits[0]
    if re.fullmatch(r"\d{4}", raw):
        y = int(raw)
        return y, y
    if re.fullmatch(r"\d{4}-\d{2}", raw):
        y = int(raw[:4])
        return y, y
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        y = int(raw[:4])
        return y, y
    ts = pd.to_datetime(raw, errors="coerce")
    if pd.isna(ts):
        raise ValueError(f"Cannot parse year from date token: {raw}")
    return int(ts.year), int(ts.year)


# Simulated balance of single glaciers per period label (post_processing.write_glacier_gmb):
# column = RGI id of the gmb<k> sheet of a user GMB table (outlet column use_own_gmb_obs).
GLACIER_GMB_PERIOD_FILE = "simu_GMB_glaciers_period.csv"


def _is_gmb_sheet(name: object) -> bool:
    """gmb_mean (Hugonnet basin mean) or gmb1, gmb2, ... (one user-observed glacier each)."""
    low = str(name).strip().lower()
    return low == "gmb_mean" or re.fullmatch(r"gmb\d+", low) is not None


def own_gmb_years(observation_file: str) -> tuple[int, int] | None:
    """[start, end) years of the own glacier sheets gmb1.. of observation.xlsx (use_own_gmb_obs), or None."""
    spans = []
    with pd.ExcelFile(observation_file) as workbook:
        for name in workbook.sheet_names:
            if re.fullmatch(r"gmb\d+", name.strip().lower()):
                labels = workbook.parse(name)["period"].dropna().astype(str)
                spans += [_gmb_label_years(label) for label in labels]
    if not spans:
        return None
    return min(a for a, _ in spans), max(b for _, b in spans) + 1


def _gmb_label_years(label: object) -> tuple[int, int]:
    """Calendar years of a GMB period label: "2015-2020" is [2015-01-01, 2020-01-01), so 2015-2019."""
    years = [int(x) for x in re.findall(r"(\d{4})", str(label))]
    if not years:
        raise ValueError(f"Cannot parse years from gmb_mean period label: {label!r}")
    if len(years) == 1:
        return years[0], years[0]
    start, end = years[0], years[-1]
    return start, max(start, end - 1)


def _sheet_year_bounds(sheet_name: str, bounds: object) -> tuple[int, int] | None:
    """(first, last) calendar year of one observation_sheetname_date entry (gmb end exclusive)."""
    if not isinstance(bounds, (list, tuple)):
        return None
    tokens = [str(x).strip() for x in bounds if str(x).strip()]
    if not tokens:
        return None
    if _is_gmb_sheet(sheet_name):
        spans = [_gmb_label_years(token) for token in tokens]
        return min(a for a, _ in spans), max(b for _, b in spans)
    start_y, _ = _year_bounds_from_date_token(tokens[0])
    _, end_y = _year_bounds_from_date_token(tokens[-1])
    return start_y, end_y


def _calibrated_common_period(sheet_dates: dict[str, list[str]], excluded: list[str]) -> tuple[int, int] | None:
    """Overlap (first, last year) of the calibrated sheets (excluded ones do not count), or None."""
    excluded_lower = {str(name).lower() for name in excluded}
    starts: list[int] = []
    ends: list[int] = []
    for sheet_name, bounds in sheet_dates.items():
        if str(sheet_name).lower() in excluded_lower:
            continue
        span = _sheet_year_bounds(sheet_name, bounds)
        if span is None:
            continue
        starts.append(span[0])
        ends.append(span[1])
    if not starts or max(starts) > min(ends):
        return None
    return max(starts), min(ends)


def _infer_covered_period_years(sheet_dates: dict[str, list[str]]) -> tuple[int, int] | None:
    """Union (first, last year) of every observation window of the cfg."""
    spans = [_sheet_year_bounds(name, bounds) for name, bounds in sheet_dates.items()]
    spans = [span for span in spans if span is not None]
    if not spans:
        return None
    return min(a for a, _ in spans), max(b for _, b in spans)


def _period_year_bounds(period: list[object] | tuple[object, ...]) -> tuple[int, int] | None:
    """(first, last) year of a [start, end] period."""
    if not isinstance(period, (list, tuple)) or len(period) < 2:
        return None
    start_raw = str(period[0]).strip()
    end_raw = str(period[1]).strip()
    if not start_raw or not end_raw:
        return None
    start_y, _ = _year_bounds_from_date_token(start_raw)
    _, end_y = _year_bounds_from_date_token(end_raw)
    return start_y, end_y


def _finalize_cfg_year_bounds(
    ys: int,
    ye: int,
    sheet_dates: dict[str, list[str]],
) -> tuple[int, int]:
    """ys / ye widened to contain every observation window."""
    final_ys = int(ys)
    final_ye = int(ye)

    observation_bounds = _infer_covered_period_years(sheet_dates)
    if observation_bounds is not None:
        obs_start, obs_end = observation_bounds
        final_ys = min(final_ys, int(obs_start))
        final_ye = max(final_ye, int(obs_end))

    if final_ys > final_ye:
        raise ValueError(f"Invalid cfg year bounds after final check: ys={final_ys}, ye={final_ye}")
    return final_ys, final_ye


def _clip_calculate_components_period(
    period: list[object] | tuple[object, ...],
    ys: int,
    ye: int,
) -> list[object]:
    """calculate_components_period clipped to the years ys..ye."""
    bounds = _period_year_bounds(period)
    if bounds is None:
        return list(period) if isinstance(period, tuple) else period

    calc_start, calc_end = bounds
    cfg_ys = int(ys)
    cfg_ye = int(ye)
    clipped_start = min(max(int(calc_start), cfg_ys), cfg_ye)
    clipped_end = min(max(int(calc_end), cfg_ys), cfg_ye)
    if clipped_start > clipped_end:
        clipped_start, clipped_end = clipped_end, clipped_start
    return [clipped_start, clipped_end]


def _sheet_sort_key(name: str) -> tuple[int, int, str]:
    """Sheet order TR, WR, GMB, SCF."""
    low = name.lower()
    m = re.match(r"^(tr|wr|scf)(\d+)$", low)
    if m:
        order = {"tr": 0, "wr": 1, "scf": 3}[m.group(1)]
        return order, int(m.group(2)), low
    if low == "gmb_mean":
        return 2, 0, low
    m = re.match(r"^gmb(\d+)$", low)
    if m:
        return 2, int(m.group(1)), low
    return 9, 0, low


def _infer_resolution_from_bounds(bounds: list[str] | tuple[str, str] | None) -> str | None:
    """'day', 'month' or 'year' from the format of a window bound."""
    if not bounds or len(bounds) < 1:
        return None
    first = str(bounds[0]).strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}$", first):
        return "day"
    if re.match(r"^\d{4}-\d{2}$", first):
        return "month"
    if re.match(r"^\d{4}$", first):
        return "year"
    return None


def _runoff_simufile_name(base: str, resolution: str | None) -> str:
    """Simulated runoff file of a resolution (QAllDTS.csv, QAllDTS_month.csv, ...)."""
    if resolution == "month":
        return f"{base}_month.csv"
    if resolution == "year":
        return f"{base}_year.csv"
    return f"{base}.csv"


def _parse_gmb_period_spans(df: pd.DataFrame) -> list[tuple[int, int]]:
    """(first, last) years of the period column of a GMB sheet."""
    if "period" not in {str(c).strip().lower() for c in df.columns}:
        raise ValueError("gmb_mean sheet must include a 'period' column")
    period_col = [c for c in df.columns if str(c).strip().lower() == "period"][0]
    spans: list[tuple[int, int]] = []
    for raw in df[period_col].dropna().astype(str):
        years = [int(x) for x in re.findall(r"(\d{4})", raw)]
        if len(years) >= 2:
            spans.append((years[0], years[-1]))
        elif len(years) == 1:
            spans.append((years[0], years[0]))
    if not spans:
        raise ValueError("Unable to parse period bounds in gmb_mean sheet")
    return spans


def _extract_gmb_period_labels(df: pd.DataFrame) -> list[str]:
    """Distinct period labels of a GMB sheet, in sheet order."""
    if "period" not in {str(c).strip().lower() for c in df.columns}:
        raise ValueError("gmb_mean sheet must include a 'period' column")
    period_col = [c for c in df.columns if str(c).strip().lower() == "period"][0]
    labels: list[str] = []
    seen: set[str] = set()
    for raw in df[period_col].dropna().astype(str):
        txt = raw.strip()
        if not txt or txt in seen:
            continue
        labels.append(txt)
        seen.add(txt)
    if not labels:
        raise ValueError("Unable to parse period labels in gmb_mean sheet")
    return labels


def _filter_gmb_period_labels_by_overlap(
    labels: list[str], common_start_year: int, common_end_year: int
) -> list[str]:
    """GMB periods fully inside [common_start_year, common_end_year] (label years as written)."""
    filtered: list[str] = []
    for raw in labels:
        years = [int(x) for x in re.findall(r"(\d{4})", str(raw))]
        if not years:
            continue
        start_y = min(years)
        end_y = max(years)
        if start_y < common_start_year or end_y > common_end_year:
            continue
        filtered.append(str(raw).strip())
    return filtered


def _filter_gmb_period_labels_overlapping(labels: list[str], start_year: int, end_year: int) -> list[str]:
    """GMB periods sharing at least one year with [start_year, end_year] (automatic window)."""
    filtered: list[str] = []
    for raw in labels:
        start_y, end_y = _gmb_label_years(raw)
        if end_y < int(start_year) or start_y > int(end_year):
            continue
        filtered.append(str(raw).strip())
    return filtered


def _sheet_period_key(sheet_name: str) -> str | None:
    """Window key ('runoff', 'wr', 'scf', 'gmb') of an observation sheet."""
    if re.match(r"^TR\d+$", sheet_name, flags=re.IGNORECASE):
        return "runoff"
    if re.match(r"^WR\d+$", sheet_name, flags=re.IGNORECASE):
        return "wr"
    if re.match(r"^scf\d+$", sheet_name, flags=re.IGNORECASE):
        return "scf"
    if _is_gmb_sheet(sheet_name):
        return "gmb"
    return None


def _clip_window_to_years(
    window: TimeWindow,
    year_window: tuple[int, int],
    sheet_name: str,
) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Sheet window clipped to whole years; an error without overlap."""
    start_year, end_year = year_window
    target_start = pd.Timestamp(year=int(start_year), month=1, day=1)
    target_end = pd.Timestamp(year=int(end_year), month=12, day=31)
    start = max(window.start, target_start)
    end = min(window.end, target_end)
    if start > end:
        raise ValueError(
            f"No overlap between requested {start_year}-{end_year} and sheet range for: {sheet_name}"
        )
    return start, end


def _build_observation_sheet_dict(
    obs_path: str,
    period_windows: dict[str, tuple[int, int]],
    basin_indices: list[int] | None = None,
    runoff_basin_indices: list[int] | None = None,
    include_scf: bool = True,
    include_gmb: bool = True,
    disabled_sheets: set[str] | None = None,
    automatic: bool = False,
) -> tuple[str, str, dict[str, list[str]]]:
    """(observation_sheetname_date, simufiles_to_compare, windows) from observation.xlsx.

    The sheets are clipped to period_windows (automatic: narrowed to the overlap of the calibrated sheets,
    GMB periods overlapping it). disabled_sheets (calibrate_tr/wr = no) keep zero weight or are dropped.
    """
    if not os.path.exists(obs_path):
        raise FileNotFoundError(f"Missing observation workbook: {obs_path}")
    disabled = {str(name).lower() for name in (disabled_sheets or set())}

    with pd.ExcelFile(obs_path) as xls:
        workbook_sheet_names = list(xls.sheet_names)
    if not workbook_sheet_names:
        raise ValueError(f"Observation workbook has no sheets: {obs_path}")

    sheet_dates: dict[str, list[str]] = {}
    tr_indices: list[int] = []
    wr_indices: list[int] = []
    scf_indices: list[int] = []
    has_gmb = False
    gmb_columns: dict[str, tuple[str, str]] = {}  # gmb sheet -> (simulation file, column)
    own_gmb_seen = False  # an own glacier sheet gmb1.. took part (calibrate_gmb = yes)
    runoff_windows: dict[str, tuple[pd.Timestamp, pd.Timestamp, str]] = {}
    scf_windows: dict[str, tuple[pd.Timestamp, pd.Timestamp, str]] = {}
    allowed_runoff_indices = (
        {int(x) for x in runoff_basin_indices}
        if runoff_basin_indices is not None
        else None
    )

    for sheet in sorted(workbook_sheet_names, key=_sheet_sort_key):
        if winter_recession_module().is_recession_sheet(sheet):
            continue  # rec<i> sheets are rebuilt from WR<i> by add_recession_observations
        df = pd.read_excel(obs_path, sheet_name=sheet)
        tr_m = re.match(r"^TR(\d+)$", sheet, flags=re.IGNORECASE)
        wr_m = re.match(r"^WR(\d+)$", sheet, flags=re.IGNORECASE)
        scf_m = re.match(r"^scf(\d+)$", sheet, flags=re.IGNORECASE)
        runoff_m = tr_m or wr_m

        if runoff_m:
            sheet_idx = int(runoff_m.group(1))
            if allowed_runoff_indices is not None and sheet_idx not in allowed_runoff_indices:
                continue
        if scf_m and not include_scf:
            continue
        if _is_gmb_sheet(sheet) and not include_gmb:
            continue

        if _is_gmb_sheet(sheet):
            if df.dropna(how="all").empty:
                raise ValueError(f"Observation sheet is empty: {sheet}")
            _parse_gmb_period_spans(df)  # validation of the period column
            labels = _extract_gmb_period_labels(df)
            gmb_start_year, gmb_end_year = period_windows["gmb"]
            # Own glacier periods (gmb1..) must lie fully inside the window, also in automatic mode
            if automatic and sheet.lower() == "gmb_mean":
                labels = _filter_gmb_period_labels_overlapping(labels, int(gmb_start_year), int(gmb_end_year))
            else:
                # Automatic windows end with an inclusive last year; period labels end exclusive.
                labels = _filter_gmb_period_labels_by_overlap(labels, int(gmb_start_year),
                                                              int(gmb_end_year) + (1 if automatic else 0))
            own_gmb_seen = own_gmb_seen or sheet.lower() != "gmb_mean"
            if not labels and sheet.lower() != "gmb_mean":
                last = int(gmb_end_year) + (1 if automatic else 0)
                print(f"{sheet} ({df['RGIId'].iloc[0] if 'RGIId' in df.columns else 'own GMB'}) has no period "
                      f"fully inside {gmb_start_year}-{last} (end year exclusive); left out.")
                continue
            if not labels:
                raise ValueError(
                    f"No gmb_mean periods are {'overlapping' if automatic else 'fully contained in'} the "
                    f"{'automatic window' if automatic else 'requested gmb_yrs'} {gmb_start_year}-{gmb_end_year}"
                )
            sheet_dates[sheet] = labels
            if sheet.lower() == "gmb_mean":
                gmb_columns[sheet] = ("simu_GMB_period.csv", "value")
            else:
                if "RGIId" not in df.columns or df["RGIId"].dropna().nunique() != 1:
                    raise ValueError(f"Own GMB sheet {sheet} must have one RGIId; rebuild the observations.")
                gmb_columns[sheet] = (GLACIER_GMB_PERIOD_FILE, str(df["RGIId"].dropna().iloc[0]))
        elif df.dropna(how="all").empty:
            if tr_m or wr_m:
                continue
            else:
                raise ValueError(f"Observation sheet is empty: {sheet}")
        else:
            window = _extract_window_from_sheet(df, sheet)
            period_key = _sheet_period_key(sheet)
            try:
                start, end = _clip_window_to_years(window, period_windows[period_key], sheet)
            except ValueError as exc:
                if sheet.lower() not in disabled:
                    raise
                print(f"{sheet} is not calibrated and has no data in the model window ({exc}); left out.")
                continue
            sheet_dates[sheet] = [_format_by_resolution(start, window.resolution), _format_by_resolution(end, window.resolution)]
            if tr_m or wr_m:
                runoff_windows[sheet] = (start, end, window.resolution)
            elif scf_m:
                scf_windows[sheet] = (start, end, window.resolution)

        if tr_m:
            tr_indices.append(int(tr_m.group(1)))
        elif wr_m:
            wr_indices.append(int(wr_m.group(1)))
        elif _is_gmb_sheet(sheet):
            has_gmb = True
        elif scf_m:
            scf_indices.append(int(scf_m.group(1)))

    all_non_gmb_windows = {**runoff_windows, **scf_windows}
    # Sheets with zero weight (calibrate_tr/wr = no) do not narrow the common period.
    non_gmb_windows = {
        name: value for name, value in all_non_gmb_windows.items()
        if name.lower() not in disabled
    }
    if automatic and non_gmb_windows:
        common_start_year = max(v[0].year for v in non_gmb_windows.values())
        common_end_year = min(v[1].year for v in non_gmb_windows.values())
        if common_start_year > common_end_year:
            detail = ", ".join(f"{name} {v[0]:%Y-%m-%d}..{v[1]:%Y-%m-%d}" for name, v in non_gmb_windows.items())
            raise ValueError(
                f"The calibrated observation sheets of {os.path.basename(os.path.dirname(obs_path))} do not "
                f"overlap ({detail}); give the calibration windows (runoff_yrs, ...) explicitly."
            )
        common_start_ts = pd.Timestamp(year=common_start_year, month=1, day=1)
        common_end_ts = pd.Timestamp(year=common_end_year, month=12, day=31)
        for sheet, (start, end, resolution) in all_non_gmb_windows.items():
            clipped_start = max(start, common_start_ts)
            clipped_end = min(end, common_end_ts)
            if clipped_start <= clipped_end:
                sheet_dates[sheet] = [
                    _format_by_resolution(clipped_start, resolution),
                    _format_by_resolution(clipped_end, resolution),
                ]
            elif sheet.lower() in disabled:
                print(f"{sheet} is not calibrated and does not overlap the common period "
                      f"{common_start_year}-{common_end_year}; left out.")
                sheet_dates.pop(sheet, None)
                dropped = int(re.findall(r"\d+", sheet)[0])
                if sheet.upper().startswith("TR"):
                    tr_indices = [i for i in tr_indices if i != dropped]
                elif sheet.upper().startswith("WR"):
                    wr_indices = [i for i in wr_indices if i != dropped]
        for gmb_sheet in [name for name in sheet_dates if _is_gmb_sheet(name)]:
            # GMB periods overlapping the (narrowed) common window of the other observations.
            if gmb_sheet.lower() == "gmb_mean":
                labels = _filter_gmb_period_labels_overlapping(sheet_dates[gmb_sheet], common_start_year, common_end_year)
            else:
                labels = _filter_gmb_period_labels_by_overlap(sheet_dates[gmb_sheet], common_start_year,
                                                              common_end_year + 1)
            if not labels and gmb_sheet.lower() != "gmb_mean":
                print(f"{gmb_sheet} has no period overlapping the common window "
                      f"{common_start_year}-{common_end_year}; left out.")
                sheet_dates.pop(gmb_sheet)
                gmb_columns.pop(gmb_sheet, None)
                continue
            if not labels:
                raise ValueError(
                    f"No gmb_mean period overlaps the common window {common_start_year}-{common_end_year} of "
                    "the other observations; set calibrate_gmb = no or give gmb_yrs explicitly."
                )
            sheet_dates[gmb_sheet] = labels
    if (has_gmb or own_gmb_seen) and not gmb_columns:
        raise ValueError("No glacier of the own GMB table has a period inside the calibration window; "
                         "set calibrate_gmb = no or extend gmb_yrs.")
    has_gmb = bool(gmb_columns)

    ordered_sheet_dates: dict[str, list[str]] = {}

    ordered_basin_indices: list[int] = []
    if basin_indices:
        ordered_basin_indices = [int(x) for x in basin_indices]
    else:
        ordered_basin_indices = sorted(set(tr_indices + wr_indices))

    for idx in ordered_basin_indices:
        tr_key = f"TR{idx}"
        if tr_key in sheet_dates:
            ordered_sheet_dates[tr_key] = sheet_dates[tr_key]
        wr_key = f"WR{idx}"
        if wr_key in sheet_dates:
            ordered_sheet_dates[wr_key] = sheet_dates[wr_key]

    for key in sorted(sheet_dates.keys(), key=_sheet_sort_key):
        if re.match(r"^(TR|WR)\d+$", key, flags=re.IGNORECASE):
            continue
        ordered_sheet_dates[key] = sheet_dates[key]

    sim_entries: list[tuple[str, str]] = []
    tr_seen = {int(i) for i in tr_indices}
    wr_seen = {int(i) for i in wr_indices}
    for idx in ordered_basin_indices:
        tr_key = f"TR{idx}"
        if idx in tr_seen:
            tr_resolution = _infer_resolution_from_bounds(ordered_sheet_dates.get(tr_key))
            sim_entries.append((_runoff_simufile_name("QAllDTS", tr_resolution), f"value{idx}"))
        wr_key = f"WR{idx}"
        if idx in wr_seen:
            wr_resolution = _infer_resolution_from_bounds(ordered_sheet_dates.get(wr_key))
            sim_entries.append((_runoff_simufile_name("WRDTS", wr_resolution), f"value{idx}"))
    for gmb_sheet in sorted(gmb_columns, key=_sheet_sort_key):
        sim_entries.append(gmb_columns[gmb_sheet])
    for idx in sorted(set(scf_indices)):
        sim_entries.append((SCF_SIMULATION_FILE, str(idx)))

    simufiles_str = "[" + ", ".join([f"('{k}','{v}')" for k, v in sim_entries]) + "]"
    return str(ordered_sheet_dates), simufiles_str, ordered_sheet_dates


_WINTER_RECESSION = None


def winter_recession_module():
    """mother_template/sphymodel/utilities/winter_recession.py, loaded by path."""
    global _WINTER_RECESSION
    if _WINTER_RECESSION is None:
        import importlib.util

        path = Path(__file__).resolve().parents[2] / "mother_template" / "sphymodel" / "utilities" / "winter_recession.py"
        spec = importlib.util.spec_from_file_location("hydro2go_winter_recession", path)
        module = importlib.util.module_from_spec(spec)
        import sys
        sys.modules[spec.name] = module  # dataclasses resolve the module by name
        spec.loader.exec_module(module)
        _WINTER_RECESSION = module
    return _WINTER_RECESSION


def add_recession_observations(
    obs_path: str,
    sheet_date: str,
    simufiles: str,
    winter_months: list[int],
    disabled_sheets: set[str] | None,
    target_name: str,
) -> tuple[str, str, dict[str, str]]:
    """Add the winter recession coefficient rec<i> [1/d] of every calibrated daily WR<i> sheet.

    Returns (sheet_date, simufiles, {rec name: status}); rec sheets of an earlier build are replaced.
    """
    rec = winter_recession_module()
    windows = ast.literal_eval(sheet_date) if sheet_date else {}
    sims = [tuple(item) for item in ast.literal_eval(simufiles)] if simufiles else []
    disabled = {str(name).lower() for name in (disabled_sheets or set())}
    sheets: dict[str, pd.DataFrame] = {}
    statuses: dict[str, str] = {}
    added: list[tuple[str, str, str]] = []
    for name, bounds in list(windows.items()):
        if not re.fullmatch(r"WR\d+", str(name), flags=re.IGNORECASE):
            continue
        rec_name = rec.recession_group_name(name)
        if str(name).lower() in disabled:
            statuses[rec_name] = f"not created: {name} is not calibrated (calibrate_wr = no)"
            continue
        try:
            series = rec.daily_series_from_sheet(pd.read_excel(obs_path, sheet_name=name))
        except ValueError as exc:
            statuses[rec_name] = f"not created: {exc}"
            continue
        first_day, last_day = (pd.Timestamp(str(b).replace("_", "-")) for b in bounds)
        if len(str(bounds[1]).replace("_", "-")) == 7:  # month bound YYYY-MM
            last_day = last_day + pd.offsets.MonthEnd(0)
        result = rec.observed_recession(series, winter_months, first_day, last_day)
        if not result.suitable:
            statuses[rec_name] = f"not created: {result.reason}"
            continue
        sheets.update(rec.recession_sheets(rec_name, result, winter_months, first_day, last_day))
        added.append((rec_name, result.period, "value" + re.findall(r"\d+", name)[0]))
        statuses[rec_name] = (f"k_obs = {result.k:.4g} 1/d, se = {result.se:.2g}, {result.n_winters} of "
                              f"{len(result.winters)} winters kept, CV = {result.cv:.2f}, period {result.period}")
    rec.replace_recession_sheets(obs_path, sheets)
    for rec_name, period, column in added:
        windows[rec_name] = [period]
        sims.append((rec.SIMULATION_FILE, column))
    for rec_name, status in statuses.items():
        print(f"Winter recession observation {rec_name} of '{target_name}': {status}")
    sims_text = "[" + ", ".join(f"('{k}','{v}')" for k, v in sims) + "]"
    return str(windows), sims_text, statuses


DATABASE_ROOT_TOKEN = "${DATABASE_ROOT}"


def _replace_database_root(line: str, database_root: str | None) -> str:
    """Resolve the ${DATABASE_ROOT} token in a template line."""
    root = (database_root or DEFAULT_DATABASE_ROOT).rstrip("/")
    return line.replace(DATABASE_ROOT_TOKEN, root)


INLINE_COMMENT_MARKER = re.compile(r"\s[#;]")


def _refuse_inline_comment_markers(output_cfg: str) -> None:
    """Remove the cfg and stop when a value contains " #" or " ;" (read as an inline comment by the preprocess)."""
    offending = []
    with open(output_cfg, "r", encoding="utf-8") as f:
        for line in f:
            stripped = line.strip()
            if not stripped or stripped.startswith(("#", ";", "[")) or "=" not in line:
                continue
            key, value = line.split("=", 1)
            if INLINE_COMMENT_MARKER.search(value.strip()):
                offending.append(f"{key.strip()} = {value.strip()}")
    if offending:
        os.remove(output_cfg)
        raise ValueError(
            "Generated preprocess cfg values contain ' #' or ' ;', which the preprocess reads as the start of "
            "an inline comment (the value would be cut there):\n  " + "\n  ".join(offending[:10])
            + "\nRename the folders/files concerned (e.g. 'Project #2' -> 'Project_2') and rerun."
        )


def _apply_section_overrides(output_cfg: str, overrides: dict[str, dict[str, str]],
                             database_root: str | None = None) -> None:
    """Write PREPROCESS_CFG_OVERRIDES ({section: {key: value}}) into a generated cfg (${DATABASE_ROOT} resolved)."""
    if not overrides:
        return
    with open(output_cfg, "r", encoding="utf-8") as f:
        lines = f.readlines()
    pending = {section.lower(): {key.lower(): value for key, value in values.items()}
               for section, values in overrides.items()}
    section = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip().lower()
            continue
        if section not in pending or not stripped or stripped.startswith(("#", ";")) or "=" not in line:
            continue
        key = line.split("=", 1)[0].strip()
        if key.lower() in pending[section]:
            value = pending[section].pop(key.lower())
            lines[index] = f"{key} = {_replace_database_root(str(value), database_root)}\n"
    missing = [f"[{name}] {key}" for name, keys in pending.items() for key in keys]
    if missing:
        raise ValueError(f"PREPROCESS_CFG_OVERRIDES keys not found in {output_cfg}: {', '.join(missing)}")
    with open(output_cfg, "w", encoding="utf-8") as f:
        f.writelines(lines)


def excluded_wr_groups(group_df, statistic_bands_number: int | None = None):
    """Observation groups with zero PEST weight: TR<i>/WR<i>, scf1..scfN and gmb_mean switched off."""
    excluded = []
    for _, row in group_df.iterrows():
        for kind in ('tr', 'wr'):
            if _calibration_choice(row, kind) == 'no':
                excluded.append(f"{kind.upper()}{int(row[TARGET_BASIN_INDEX_COL])}")
    if _shared_calibration_choice(group_df, 'scf') == 'no':
        bands = int(statistic_bands_number) if statistic_bands_number else 1
        excluded.extend(f"scf{band}" for band in range(1, bands + 1))
    if _shared_calibration_choice(group_df, 'gmb') == 'no':
        excluded.append('gmb_mean')  # own GMB sheets (gmb1..) are not written with calibrate_gmb = no
    return excluded


# Written above "prepare_glacier = no" of a generated cfg (README, "After the build").
PREPARE_GLACIER_NO_COMMENT = (
    "# prepare_glacier was set to no by the build: build_hydromodel.py builds the glacier products in its\n"
    "# first (bootstrap) pass and reuses them here. To rebuild the glaciers when you rerun\n"
    "# run_preprocess.sh with this cfg by hand, change it to yes.\n"
)


def _replace_general_section(
    template_path: str,
    output_path: str,
    updates: dict[str, str],
    database_root: str | None = None,
) -> None:
    """Write the template with the generated keys replaced and ${DATABASE_ROOT} resolved."""
    if not os.path.exists(template_path):
        raise FileNotFoundError(f"Template cfg file not found: {template_path}")

    with open(template_path, "r", encoding="utf-8") as f:
        lines = f.readlines()

    out_lines: list[str] = []
    found_keys: set[str] = set()

    for line in lines:
        stripped = line.strip()
        if ("=" in line) and stripped and (not stripped.startswith("#")) and (not stripped.startswith("[")):
            key = line.split("=", 1)[0].strip()
            if key in updates:
                if key == "prepare_glacier" and str(updates[key]).strip().lower() == "no":
                    out_lines.append(PREPARE_GLACIER_NO_COMMENT)
                out_lines.append(f"{key} = {updates[key]}\n")
                found_keys.add(key)
                continue

        out_lines.append(_replace_database_root(line, database_root))

    missing_keys = [k for k in updates if k not in found_keys]
    if missing_keys:
        raise ValueError(
            "CFG template is missing required keys for replacement: "
            + ", ".join(missing_keys)
        )

    with open(output_path, "w", encoding="utf-8") as f:
        f.writelines(out_lines)


def _enforce_cfg_year_bounds(output_cfg: str, ys: int, ye: int) -> None:
    """Write ys / ye into [General] of a generated cfg."""
    with open(output_cfg, "r", encoding="utf-8") as f:
        lines = f.readlines()

    in_general = False
    changed = False
    out_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_general = stripped.lower() == "[general]"
            out_lines.append(line)
            continue
        if in_general and stripped.startswith("ys") and "=" in line:
            out_lines.append(f"ys = {int(ys)}\n")
            changed = True
            continue
        if in_general and stripped.startswith("ye") and "=" in line:
            out_lines.append(f"ye = {int(ye)}\n")
            changed = True
            continue
        out_lines.append(line)

    if changed:
        with open(output_cfg, "w", encoding="utf-8") as f:
            f.writelines(out_lines)


def prepare_SPHYpreprocessCFG(
    config_df: pd.DataFrame,
    output_dir: str,
    statistic_bands_number: int,
    modis_start_year: int,
    modis_end_year: int,
    gmb_start_year: int,
    gmb_end_year: int,
    cfg_overrides: dict[str, str] | None = None,
    hydromodel_dirname: str = "HydroModel",
    hydromodel_root: str | None = None,
    isolated_basins: bool = False,
    require_observations: bool = True,
    check_inputs: bool = True,
) -> list[str]:
    """Write <model>preprocess.cfg of every model and return their paths.

    Models are groups (all rows of a group prepared) and single outlets with their nested basins, or
    only single outlets with isolated_basins. require_observations=False writes the bootstrap cfg
    without observation.xlsx; check_inputs=False skips the database checks (tests).
    """
    if int(statistic_bands_number) <= 0:
        raise ValueError("statistic_bands_number must be a positive integer")

    # Rows with prepare_sphy_observations yes or no
    df = _drop_blank_config_rows(_normalize_columns(config_df))
    df["flag"] = df[PREPARE_COL].astype(str).str.strip().str.lower()
    selected = df[df["flag"].isin(["yes", "no"])].copy()

    if selected.empty:
        return []

    if not isolated_basins:
        _require_nonblank_groups_when_grouped(selected)

    selected = _annotate_basin_geometry(selected, output_dir, path_converter=absolute_path_text)
    yes_selected = selected[selected["flag"] == "yes"].copy().sort_values(
        [SOURCE_BASIN_RANK_COL, "id"]
    ).reset_index(drop=True)

    all_parent_map: dict[str, str | None] = {
        str(row["id"]): None for _, row in yes_selected.iterrows()
    }
    if not yes_selected.empty:
        all_basin_entries = _make_basin_entries(yes_selected, output_dir, path_converter=absolute_path_text)
        for entry in all_basin_entries:
            if not os.path.exists(str(entry["path"])):
                raise FileNotFoundError(f"Missing basin shapefile: {entry['path']}")
        all_basin_hierarchy, all_parent_map = _build_basin_hierarchy(all_basin_entries)
        if all_basin_hierarchy:
            print(f"Detected basin hierarchy across selected basins: {all_basin_hierarchy}")

    # (model name, rows of the model)
    targets: list[tuple[str, pd.DataFrame]] = []
    target_signatures: set[tuple[str, ...]] = set()

    def add_target(target_name: str, target_df: pd.DataFrame) -> None:
        signature = _target_basin_signature(target_df)
        if signature in target_signatures:
            return
        targets.append((str(target_name), target_df))
        target_signatures.add(signature)

    if isolated_basins:
        for _, row in yes_selected.iterrows():
            target_df = pd.DataFrame([row]).reset_index(drop=True)
            target_df[TARGET_BASIN_INDEX_COL] = [1]
            add_target(str(row["id"]), target_df)
    else:
        # One model per group whose rows are all prepared
        if GROUP_COL in selected.columns:
            for group_name, group_df in selected.groupby(GROUP_COL, dropna=False):
                vals = set(group_df["flag"].unique())
                if len(vals) > 1:
                    raise ValueError(
                        f"Group '{group_name}' has inconsistent prepare_sphy_observations flags: {sorted(vals)}"
                    )
                if vals == {"yes"}:
                    group_roots = [str(x) for x in group_df["id"].tolist()]
                    add_target(
                        str(group_name),
                        _expand_target_with_descendants(yes_selected, group_roots, all_parent_map),
                    )

        # One model per outlet unless a group model has the same basins
        for _, row in yes_selected.iterrows():
            add_target(
                str(row["id"]),
                _expand_target_with_descendants(yes_selected, [str(row["id"])], all_parent_map),
            )

    if not targets:
        return []

    template_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
        "mother_template",
        "preprocess",
        "SPHY_preprocess_config_template.cfg",
    )
    database_root = _configured_database_root()
    cfg_overrides = cfg_overrides or {}
    flow_settings = _flow_direction_settings(cfg_overrides)
    section_overrides = preflight.configured_preprocess_overrides()
    template_values = preflight.load_preprocess_template(database_root, section_overrides, template_path)
    for key, value in cfg_overrides.items():
        # Build overrides (bootstrap pass, --skip-* flags) win over PREPROCESS_CFG_OVERRIDES
        for section in template_values.sections():
            if template_values.has_option(section, key):
                template_values[section][key] = str(value)
    glacier_resolution = template_values.get("Glacier", "glacier_resolution", fallback="100")
    prepare_glacier = parse_bool(template_values.get("General", "prepare_glacier", fallback="yes"),
                                 "[General] prepare_glacier", default=True)
    database_paths = preflight.template_database_paths(template_values, prepare_glacier=prepare_glacier)
    forcing_paths = {key: database_paths[key] for key in preflight.FORCING_KEYS if key in database_paths}
    forcing_coverage = None
    if check_inputs and forcing_paths:
        prepare_forcing = parse_bool(template_values.get("General", "prepare_forcing", fallback="yes"),
                                     "[General] prepare_forcing", default=True)
        if prepare_forcing or not preflight.missing_paths(forcing_paths.items()):
            forcing_coverage = preflight.forcing_coverage(forcing_paths, database_root=database_root)
    selected_hydromodel_root = hydromodel_root or os.path.join(output_dir, hydromodel_dirname)
    generated_cfgs: list[str] = []

    for target_name, group_df in targets:
        model_resolution = _target_model_resolution(group_df, str(target_name), cfg_overrides)
        if check_inputs:
            preflight.check_resolution_multiple(model_resolution, glacier_resolution, str(target_name))
        winter_months = _target_winter_months(group_df, str(target_name))
        scf_bands = _target_scf_bands(group_df, str(target_name), statistic_bands_number)
        period_windows = _target_period_windows(group_df, str(target_name))
        validation_windows = _target_validation_windows(group_df, str(target_name), period_windows)
        spinup_years = _target_spinup_years(group_df, str(target_name))
        year_overrides = _target_year_overrides(group_df, str(target_name))
        basin_indices = [int(x) for x in group_df[TARGET_BASIN_INDEX_COL].tolist()]
        if basin_indices != list(range(1, len(basin_indices) + 1)):
            # Station ids, value{i} columns and TR{i}/WR{i} sheets use this index
            raise ValueError(
                f"Basin indices of '{target_name}' must be 1..{len(basin_indices)} in basin order, got {basin_indices}."
            )

        # SCF and GMB switched off: no sheets, no limit on the model years
        scf_choice = _shared_calibration_choice(group_df, "scf", str(target_name))
        gmb_choice = _shared_calibration_choice(group_df, "gmb", str(target_name))
        include_scf = scf_choice == "yes"
        include_gmb = gmb_choice == "yes"
        plain_model = not target_has_calibration(group_df, str(target_name))
        if plain_model and not {"ys", "ye"} <= set(year_overrides):
            raise ValueError(f"Plain model '{target_name}' has all observations disabled; set both ys and ye in the outlet table.")
        if plain_model and int(year_overrides["ys"]) + spinup_years > int(year_overrides["ye"]):
            raise ValueError(f"spinupyears={spinup_years} leaves no output years for plain model '{target_name}' "
                             f"in {year_overrides['ys']}-{year_overrides['ye']}")
        if plain_model:
            period_windows = None
        target_requires_observations = require_observations and not plain_model

        group_root = absolute_path_text(os.path.join(selected_hydromodel_root, str(target_name)))
        runmodel = absolute_path_text(os.path.join(group_root, "Runmodel"))
        obs_dir = absolute_path_text(os.path.join(group_root, "observations"))
        observation_file = absolute_path_text(os.path.join(obs_dir, "observation.xlsx"))
        choose_glac = absolute_path_text(os.path.join(obs_dir, "choose_glac_id.csv"))

        if target_requires_observations:
            if not os.path.exists(observation_file):
                raise FileNotFoundError(f"Missing required file: {observation_file}")
            with pd.ExcelFile(observation_file) as workbook:
                workbook_sheets = {name.lower() for name in workbook.sheet_names}
            if include_gmb and not any(_is_gmb_sheet(name) for name in workbook_sheets):
                print(f"'{target_name}' has no gmb_mean observation (no glaciers in the model); "
                      "GMB is not calibrated.")
                include_gmb = False
            if include_scf and not any(re.fullmatch(r"scf\d+", name) for name in workbook_sheets):
                print(f"'{target_name}' has no SCF observation sheets; SCF is not calibrated.")
                include_scf = False
            if include_gmb and not os.path.exists(choose_glac):
                raise FileNotFoundError(f"Missing required file: {choose_glac}")

        # Calibration windows: from the outlet table, or the automatic common window of the observations
        automatic = period_windows is None
        own_gmb_span = (own_gmb_years(observation_file)
                        if automatic and include_gmb and target_requires_observations else None)
        if automatic:
            limits = automatic_window_limits(
                group_df, str(target_name),
                modis_years=(int(modis_start_year), int(modis_end_year)) if include_scf else None,
                # GMB limits only the final pass: the bootstrap pass does not know the glaciers yet
                gmb_years=(own_gmb_span or (int(gmb_start_year), int(gmb_end_year)))
                if include_gmb and target_requires_observations else None,
                gmb_label="own GMB" if own_gmb_span else "Hugonnet GMB",
            )
            if not limits:
                if {"ys", "ye"} <= set(year_overrides):
                    limits.append(("forced ys/ye", int(year_overrides["ys"]) + spinup_years, int(year_overrides["ye"])))
                else:
                    raise ValueError(
                        f"Cannot determine the model years of '{target_name}': it calibrates no runoff, "
                        "SCF or GMB observation. Give runoff_data_path, switch a calibration group on, "
                        "or set both ys and ye in the outlet table."
                    )
            common_start, common_end = resolve_window_limits(limits, str(target_name))
            gmb_pending = include_gmb and not target_requires_observations
            window_label = "Plain model output years" if plain_model else "Automatic calibration window"
            print(f"{window_label} of '{target_name}': {common_start}-{common_end} "
                  f"({', '.join(f'{name} {start}-{end}' for name, start, end in limits)}"
                  + ("; provisional: the Hugonnet GMB years are added after the glacier pass, when the "
                     "glaciers of the model are known" if gmb_pending else "") + ")")
            windows = {key: (common_start, common_end) for key in PERIOD_COLS}
        else:
            windows = dict(period_windows)
            used = {key: value for key, value in windows.items()
                    if (key != "scf" or include_scf) and (key != "gmb" or include_gmb)}
            common_start = min(start for start, _ in used.values())
            common_end = max(end for _, end in used.values())

        # Basin boundaries of the model
        shp_list = []
        basin_entries: list[dict[str, object]] = []
        for _, row in group_df.iterrows():
            shp_path = absolute_path_text(basin_boundary_path(output_dir, row["id"]))
            if not os.path.exists(shp_path):
                raise FileNotFoundError(f"Missing basin boundary for '{target_name}': {shp_path}")
            shp_list.append(shp_path)
            target_order = int(row[TARGET_BASIN_INDEX_COL])
            basin_entries.append(
                {
                    "id": str(row["id"]),
                    "order": target_order,
                    "path": shp_path,
                }
            )
        if not isolated_basins:
            basin_hierarchy, _ = _build_basin_hierarchy(basin_entries)
            if basin_hierarchy:
                print(f"Detected basin hierarchy for '{target_name}': {basin_hierarchy}")
        if check_inputs:
            glacier_csv = os.path.join(runmodel, "input", "glacier.csv")
            has_glaciers = os.path.exists(glacier_csv) and len(pd.read_csv(glacier_csv)) > 0
            _check_target_extent(str(target_name), shp_list, forcing_coverage,
                                 database_paths.get("high_dem") if prepare_glacier or has_glaciers else None,
                                 high_dem_required=has_glaciers, model_dem=database_paths.get("dem"))

        # observation_sheetname_date and simufiles_to_compare from observation.xlsx
        runoff_basin_indices = [
            int(row[TARGET_BASIN_INDEX_COL])
            for _, row in group_df.iterrows()
            if not _is_blank_cell(row[RUNOFF_PATH_COL])
        ]
        disabled_sheets = {
            f"{kind.upper()}{int(row[TARGET_BASIN_INDEX_COL])}"
            for _, row in group_df.iterrows()
            for kind in ("tr", "wr")
            if _calibration_choice(row, kind) == "no"
        }
        excluded_wr = excluded_wr_groups(group_df, scf_bands)
        if target_requires_observations:
            sheet_date, simufiles, sheet_dates = _build_observation_sheet_dict(
                observation_file,
                windows,
                basin_indices=basin_indices,
                runoff_basin_indices=runoff_basin_indices,
                include_scf=include_scf,
                include_gmb=include_gmb,
                disabled_sheets=disabled_sheets,
                automatic=automatic,
            )
            sheet_date, simufiles, _ = add_recession_observations(
                observation_file, sheet_date, simufiles, winter_months, disabled_sheets, str(target_name))
            if not include_gmb and "gmb_mean" not in excluded_wr:
                excluded_wr.append("gmb_mean")
            validation_dates = (_build_validation_sheet_dict(observation_file, ast.literal_eval(sheet_date),
                                                             validation_windows, str(target_name))
                                if validation_windows else {})
            if validation_dates:
                print(f"Validation windows of '{target_name}' (reported as val_<metric>, not calibrated): "
                      f"{validation_dates}")
            # Model years cover the calibration and validation windows
            covered = _infer_covered_period_years(sheet_dates)
            validation_covered = _infer_covered_period_years(validation_dates) if validation_dates else None
            if covered is not None and validation_covered is not None:
                covered = (min(covered[0], validation_covered[0]), max(covered[1], validation_covered[1]))
            if covered is None:
                raise ValueError(
                    f"No observation sheet of '{target_name}' lies inside the calibration window "
                    f"{common_start}-{common_end}: {observation_file}"
                )
        else:
            sheet_dates = {}
            sheet_date = "{}"
            simufiles = "[]"
            validation_dates = {}
            covered = (int(common_start), int(common_end))

        # Model years: spin-up before the first observation year, end in the last observation year
        first_obs_year, last_obs_year = int(covered[0]), int(covered[1])
        ys = first_obs_year - spinup_years
        cfg_ye = last_obs_year
        checked_ys, checked_ye = _finalize_cfg_year_bounds(ys, cfg_ye, sheet_dates)
        if (checked_ys, checked_ye) != (ys, cfg_ye):
            print(
                f"Adjusted cfg year bounds for '{target_name}' to cover observations "
                f"ys={checked_ys}, ye={checked_ye}"
            )
        ys, cfg_ye = checked_ys, checked_ye
        if year_overrides:
            old_ys, old_ye = ys, cfg_ye
            ys = int(year_overrides.get("ys", ys))
            cfg_ye = int(year_overrides.get("ye", cfg_ye))
            if ys > cfg_ye:
                raise ValueError(
                    f"Invalid forced year bounds for '{target_name}': ys={ys}, ye={cfg_ye}"
                )
            if "ye" in year_overrides and sheet_dates and cfg_ye < last_obs_year:
                raise ValueError(
                    f"Forced ye={cfg_ye} of '{target_name}' ends before the observations used for calibration "
                    f"(last year {last_obs_year}; a gmb_mean period 2015-2020 ends in 2019). Set ye >= "
                    f"{last_obs_year}, shorten the calibration windows (runoff_yrs, ...), or leave ye blank."
                )
            if (ys, cfg_ye) != (old_ys, old_ye):
                print(
                    f"Applied outlet year override for '{target_name}': "
                    f"ys={ys}, ye={cfg_ye}"
                )
        # Model start moved earlier when the outputs would miss the first observations (a forced ys is an error)
        output_ys = ys + spinup_years
        if output_ys > first_obs_year:
            if "ys" in year_overrides:
                raise ValueError(
                    f"Forced ys={ys} of '{target_name}' with spinupyears={spinup_years} starts the outputs in "
                    f"{output_ys}, after the first observation year {first_obs_year}. Set ys <= "
                    f"{first_obs_year - spinup_years}, reduce spinupyears (minimum {MIN_SPINUP_YEARS}), "
                    "or leave ys blank."
                )
            print(
                f"Moved model start for '{target_name}' from {ys} to {first_obs_year - spinup_years} "
                f"so that outputs (after {spinup_years} spin-up years) cover observations from {first_obs_year}"
            )
            ys = first_obs_year - spinup_years
            output_ys = first_obs_year
        if output_ys > cfg_ye:
            raise ValueError(
                f"spinupyears={spinup_years} leaves no output years for "
                f"'{target_name}' in {ys}-{cfg_ye}"
            )
        if forcing_coverage is not None and (require_observations or year_overrides):
            check_ys = ys if (require_observations or "ys" in year_overrides) else None
            check_ye = cfg_ye if (require_observations or "ye" in year_overrides) else None
            first, last = preflight.forcing_year_span(forcing_coverage)
            preflight.check_model_years(first if check_ys is None else check_ys,
                                        last if check_ye is None else check_ye,
                                        forcing_coverage, str(target_name))

        # calculate_components_period: overlap of the calibrated sheets, else the output years
        common_period = _calibrated_common_period(sheet_dates, excluded_wr) if sheet_dates else None
        if common_period is None:
            calculate_period = [int(output_ys), int(cfg_ye)]
            if sheet_dates:
                print(f"The calibrated observations of '{target_name}' have no common years; "
                      f"calculate_components_period uses the output years {calculate_period}.")
        else:
            calculate_period = [int(common_period[0]), int(common_period[1])]
        checked_calculate_period = _clip_calculate_components_period(
            calculate_period,
            output_ys,
            cfg_ye,
        )
        if checked_calculate_period != calculate_period:
            print(
                f"Adjusted calculate_components_period for '{target_name}' to fit cfg "
                f"year bounds: {checked_calculate_period}"
            )
        calculate_period = checked_calculate_period

        if target_requires_observations:
            _print_target_periods(
                str(target_name), ys, cfg_ye, spinup_years, sheet_dates, winter_months,
                calculate_period, scf_choice=scf_choice if include_scf or scf_choice == "no" else "absent",
                gmb_choice=gmb_choice if include_gmb or gmb_choice == "no" else "absent",
                excluded=excluded_wr, gmb_source=_gmb_source_label(obs_dir),
            )

        cfg_updates = {
            "out_folder": runmodel,
            "main_and_subbasin_shps": str(shp_list),
            "model_res": model_resolution,
            "ys": str(ys),
            "ye": str(cfg_ye),
            "spinupyears": str(spinup_years),
            "forcing_cut": str(_resolve_forcing_cut(_target_forcing_cut(group_df, str(target_name)),
                                                    ys, cfg_ye, forcing_coverage, str(target_name))),
            "choose_rgi_id_zone_file": choose_glac,
            "wintermonth": str(winter_months),
            "statistic_bands_number": str(int(scf_bands)),
            "observation_file": observation_file,
            "observation_sheetname_date": sheet_date,
            "validation_sheetname_date": str(validation_dates),
            "excluded_observation_groups": repr(excluded_wr),
            "simufiles_to_compare": simufiles,
            "calculate_components_period": str(calculate_period),
            "comment": "default",
        }
        if target_requires_observations and not include_gmb:
            cfg_updates["choose_rgi_id_zone_file"] = ""
            cfg_updates["glamass_statistic_flag"] = "0"
        # Outlets in basin order (station ids); without coordinates the IHU stage picks the MERIT outlet
        if {"lng", "lat"}.issubset(group_df.columns):
            outlets = [[float(row["lng"]), float(row["lat"])] for _, row in group_df.iterrows()]
            if not all(math.isfinite(v) for point in outlets for v in point):
                raise ValueError("Basin outlet coordinates must be finite.")
            cfg_updates["flow_outlets"] = json.dumps(outlets)
        import config as build_config
        cfg_updates.update(gee_project=getattr(build_config, "GEE_PROJECT", ""),
                           gee_service_account=getattr(build_config, "GEE_SERVICE_ACCOUNT", ""),
                           gee_private_key_file=getattr(build_config, "GEE_PRIVATE_KEY_FILE", ""))
        cfg_updates.update(cfg_overrides)
        if plain_model:
            # A model without calibrated observations gets no observations or PEST files
            cfg_updates.update(calibration_flag="0", prepare_calibration_files="no", observation_file="",
                               observation_sheetname_date="{}", validation_sheetname_date="{}",
                               simufiles_to_compare="[]",
                               choose_rgi_id_zone_file="", glamass_statistic_flag="0")
        cfg_updates.update(flow_settings)
        local_bundle = (template_values.get('General', 'local_network_bundle', fallback='').strip()
                        or own_boundary_bundle(shp_list, str(target_name)))
        cfg_updates["clone_cover_polygon"] = ('no' if local_bundle else
            _clone_cover_setting(flow_settings, len(shp_list), str(target_name)))
        cfg_updates["model_res"] = model_resolution

        local_settings = {}
        if local_bundle:
            # Outlet of the accepted bundle (the table point may be a glacier search anchor)
            explicit_outlets = cfg_overrides.get('flow_outlets',
                section_overrides.get('General', {}).get('flow_outlets'))
            local_settings = _local_network_settings(local_bundle, shp_list, model_resolution,
                                                     explicit_outlets=explicit_outlets)
            local_settings.update(model_res=model_resolution,
                                  main_and_subbasin_shps=str(shp_list))
            cfg_updates.update(local_settings)

        os.makedirs(group_root, exist_ok=True)
        output_cfg = os.path.join(group_root, f"{target_name}preprocess.cfg")
        _replace_general_section(template_path, output_cfg, cfg_updates, database_root=database_root)
        # PREPROCESS_CFG_OVERRIDES of user settings; build overrides (cfg_overrides) win
        _apply_section_overrides(output_cfg, {
            section: {key: value for key, value in values.items() if key not in cfg_overrides
                      and key not in local_settings
                      and not (plain_model and key in {'calibration_flag', 'prepare_calibration_files', 'observation_file',
                                                       'observation_sheetname_date', 'validation_sheetname_date',
                                                       'simufiles_to_compare',
                                                       'choose_rgi_id_zone_file', 'glamass_statistic_flag'})}
            for section, values in section_overrides.items()
        }, database_root=database_root)
        _enforce_cfg_year_bounds(output_cfg, ys, cfg_ye)
        _refuse_inline_comment_markers(output_cfg)
        generated_cfgs.append(output_cfg)

    return generated_cfgs


def _check_target_extent(target_name: str, boundary_paths: list[str], coverage, high_dem: str | None,
                         high_dem_required: bool = False, model_dem: str | None = None) -> None:
    """Basin extent inside the forcing grid, dem and high_dem (high_dem required only with glaciers)."""
    if coverage is None and not high_dem and not model_dem:
        return
    import geopandas as gpd

    bounds = []
    for path in boundary_paths:
        gdf = gpd.read_file(path)
        if gdf.crs is not None:
            gdf = gdf.to_crs("EPSG:4326")
        bounds.append(gdf.total_bounds)
    box = (min(b[0] for b in bounds), min(b[1] for b in bounds), max(b[2] for b in bounds), max(b[3] for b in bounds))
    label = f"basin extent of '{target_name}'"
    if coverage is not None:
        preflight.check_extent_in_forcing(box, coverage, label)
    if model_dem:
        for message in preflight.check_high_dem(model_dem, box, label, sample=False, source_key="dem"):
            preflight.warn_once(message)
    if high_dem:
        try:
            messages = preflight.check_high_dem(high_dem, box, label)
        except preflight.PreflightError as exc:
            if high_dem_required:
                raise
            messages = [f"{exc} Only glaciers and dem_std.tif use it."]
        for message in messages:
            preflight.warn_once(message)


def _gmb_source_label(obs_dir) -> str:
    """GMB source of the observations ('Hugonnet', 'Barandun', 'own table' or '') from the boundary manifest."""
    try:
        with open(os.path.join(str(obs_dir), "observation_boundary_manifest.json"), encoding="utf-8") as handle:
            source = str(json.load(handle).get("gmb_source", "") or "")
    except (OSError, ValueError, AttributeError):
        return ""
    if source.startswith("user table"):
        return "own table"
    if "barandun" in source.lower():
        return "Barandun"
    return "Hugonnet" if source else ""


def _print_target_periods(target_name, ys, ye, spinup_years, sheet_dates, winter_months, calculate_period,
                          scf_choice, gmb_choice, excluded, gmb_source="") -> None:
    """Print the resolved periods of one model."""
    excluded_lower = {str(name).lower() for name in excluded}

    def calibrated(name):
        return name.lower() not in excluded_lower

    lines = [f"Resolved periods for '{target_name}':",
             f"  model years      : {ys}-{ye} (spin-up {spinup_years} year(s); outputs {ys + spinup_years}-{ye})"]
    for name, bounds in sheet_dates.items():
        # Groups with zero weight: no window printed
        if re.fullmatch(r"TR\d+", name, flags=re.IGNORECASE):
            lines.append(f"  runoff {name:<9}: " + (f"{bounds[0]} .. {bounds[-1]}" if calibrated(name)
                                                    else "not calibrated (calibrate_tr=no)"))
        elif re.fullmatch(r"WR\d+", name, flags=re.IGNORECASE):
            lines.append(f"  winter {name:<9}: " + (f"{bounds[0]} .. {bounds[-1]}, months {winter_months}"
                                                    if calibrated(name) else "not calibrated (calibrate_wr=no)"))
        elif re.fullmatch(r"scf\d+", name, flags=re.IGNORECASE):
            lines.append(f"  SCF {name:<12}: " + (f"{bounds[0]} .. {bounds[-1]}" if calibrated(name)
                                                  else "not calibrated (calibrate_scf=no)"))
        elif _is_gmb_sheet(name):
            spans = [_gmb_label_years(label) for label in bounds if re.findall(r"\d{4}", str(label))]
            span = f" = [{min(s for s, _ in spans)}-01-01, {max(e for _, e in spans) + 1}-01-01)" if spans else ""
            gmb_title = f"GMB ({gmb_source})" if gmb_source else "GMB"
            title = f"{gmb_title:<17}: " if name.lower() == "gmb_mean" else f"GMB own {name:<9}: "
            lines.append("  " + title + (f"{', '.join(str(b) for b in bounds)}{span}" if calibrated(name)
                                                    else "not calibrated (calibrate_gmb=no)"))
    if scf_choice != "yes":
        lines.append("  SCF              : " + ("not calibrated (calibrate_scf=no)" if scf_choice == "no"
                                                 else "no SCF observation"))
    if gmb_choice != "yes":
        lines.append("  GMB              : " + ("not calibrated (calibrate_gmb=no)" if gmb_choice == "no"
                                                 else "no GMB observation (no glaciers)"))
    lines.append(f"  components period: {calculate_period}")
    print("\n".join(lines))

"""Columns of the outlet table (OUTLETS_CSV), read case-insensitively as the lower-case names below."""

from __future__ import annotations

import datetime
import json
import os
import re
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

# Canonical column names, in template order.
ID_COL = "id"
LAT_COL = "lat"
LNG_COL = "lng"
PREPARE_COL = "prepare_sphy_observations"
RUNOFF_PATH_COL = "runoff_data_path"
GROUP_COL = "group"
RUNOFF_YRS_COL = "runoff_yrs"
WR_YRS_COL = "wr_yrs"
SCF_YRS_COL = "scf_yrs"
GMB_YRS_COL = "gmb_yrs"
# Optional validation windows (explicit calibration windows required): reported, never calibrated.
RUNOFF_VAL_YRS_COL = "runoff_val_yrs"
WR_VAL_YRS_COL = "wr_val_yrs"
SCF_VAL_YRS_COL = "scf_val_yrs"
GMB_VAL_YRS_COL = "gmb_val_yrs"
YS_COL = "ys"
YE_COL = "ye"
SPINUP_COL = "spinupyears"
FORCING_CUT_COL = "forcing_cut"
MODEL_RES_COL = "model_res"
WINTER_MONTHS_COL = "winter_months"
SCF_BANDS_COL = "scf_bands"
CALIBRATE_TR_COL = "calibrate_tr"
CALIBRATE_WR_COL = "calibrate_wr"
CALIBRATE_SCF_COL = "calibrate_scf"
CALIBRATE_GMB_COL = "calibrate_gmb"
# Path of the user glacier mass balance table (delineator/own_gmb.py); blank = Hugonnet.
OWN_GMB_COL = "use_own_gmb_obs"
# Path of the user's own basin boundary (shp/gpkg/geojson/zip); used as supplied, all water
# forced to the row's lat/lng outlet (delineator/user_boundary_network.py). Blank = delineate.
OWN_BOUNDARY_COL = "use_own_boundary"
NOTES_COL = "notes"

TEMPLATE_COLUMNS = [
    ID_COL,
    LAT_COL,
    LNG_COL,
    PREPARE_COL,
    RUNOFF_PATH_COL,
    GROUP_COL,
    RUNOFF_YRS_COL,
    WR_YRS_COL,
    SCF_YRS_COL,
    GMB_YRS_COL,
    RUNOFF_VAL_YRS_COL,
    WR_VAL_YRS_COL,
    SCF_VAL_YRS_COL,
    GMB_VAL_YRS_COL,
    YS_COL,
    YE_COL,
    SPINUP_COL,
    FORCING_CUT_COL,
    MODEL_RES_COL,
    WINTER_MONTHS_COL,
    SCF_BANDS_COL,
    CALIBRATE_TR_COL,
    CALIBRATE_WR_COL,
    CALIBRATE_SCF_COL,
    CALIBRATE_GMB_COL,
    OWN_GMB_COL,
    OWN_BOUNDARY_COL,
    NOTES_COL,
]


BOUNDARY_FORMATS = ("shp", "gpkg", "geojson")


def boundary_extension(ext: object | None = None) -> str:
    """Basin boundary file format: OUTPUT_EXT of the loaded hydromodel config (shp without one)."""
    if ext is None:
        cfg = sys.modules.get("config")
        ext = getattr(cfg, "OUTPUT_EXT", "shp") if cfg is not None else "shp"
    text = str(ext or "").strip().lstrip(".").lower()
    if not text:
        raise ValueError(
            "OUTPUT_EXT is blank, so no basin boundary files were written; the observation/SPHY stage "
            'needs them. Set OUTPUT_EXT = "shp" or "gpkg" in hydromodel_config.py and rerun.'
        )
    if text not in BOUNDARY_FORMATS:
        raise ValueError(f"OUTPUT_EXT must be one of {BOUNDARY_FORMATS} for SPHY models, got {ext!r}.")
    return text


def basin_boundary_path(output_dir: str, basin_id: object, ext: object | None = None) -> str:
    """OUTPUT_DIR/<id>.<OUTPUT_EXT>: the basin boundary written by the delineation."""
    return os.path.join(str(output_dir), f"{validate_outlet_name(basin_id)}.{boundary_extension(ext)}")


def validate_outlet_name(value: object, column: str = ID_COL) -> str:
    """An outlet ID/group is a portable single filename component, never a path."""
    text = str(value).strip()
    if (is_blank_cell(value) or text in {'.', '..'}
            or re.search(r'[<>:"/\\|?*\x00-\x1f\x7f]', text)
            or text.endswith('.')
            or re.fullmatch(r'(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', text)):
        raise ValueError(f"Outlet {column} {value!r} must be a single file/folder name, without path separators or reserved names.")
    return text


def resolve_runoff_path(value: object, base_dir: str | None = None) -> str:
    """Absolute path of a runoff_data_path cell; a relative path is relative to base_dir (default: the
    folder of OUTLETS_CSV)."""
    from delineator.config_values import normalize_path_text

    text = os.path.expanduser(normalize_path_text(value))
    if os.path.isabs(text) or re.match(r"^[A-Za-z]:/", text):
        return text
    if base_dir is None:
        cfg = sys.modules.get("config")
        outlets = str(getattr(cfg, "OUTLETS_CSV", "") or "").strip() if cfg is not None else ""
        base_dir = os.path.dirname(os.path.abspath(normalize_path_text(outlets))) if outlets else os.getcwd()
    return os.path.abspath(os.path.join(base_dir, text))


# Longest winter a range like 10-3 may describe; longer or non-wrapping ranges must be written as a list.
MAX_WINTER_RANGE_MONTHS = 6


def parse_winter_months(value: object) -> list[int]:
    """Winter months of one outlet: a range across the new year (``10-3``) or a list (``11,12,1,2``)."""
    if isinstance(value, (pd.Timestamp, datetime.datetime, datetime.date)):
        raise ValueError(
            f"winter_months is a date ({value}): Excel converted a range like 10-3 into a date. "
            "Format the cell as text before typing it, or write the months as a list: 10,11,12,1,2,3."
        )
    if isinstance(value, float) and not isinstance(value, bool) and value == int(value):
        value = int(value)  # 10.0 read from a numeric spreadsheet cell
    text = str(value).strip().replace("\u2013", "-").replace("\u2014", "-")
    if re.fullmatch(r"\d{1,2}\.0+", text):
        text = text.split(".")[0]
    range_match = re.fullmatch(r"(\d{1,2})\s*-\s*(\d{1,2})", text)
    if range_match:
        first, last = int(range_match.group(1)), int(range_match.group(2))
        if not (1 <= first <= 12 and 1 <= last <= 12):
            raise ValueError(f"winter_months must use months 1-12, got: {text!r}")
        if first <= last:
            raise ValueError(
                f"winter_months range {text!r} does not wrap around the new year (a winter such as 10-3 runs "
                "from October to March). If these months are meant, write them as a list: "
                + ",".join(str(m) for m in range(first, last + 1)) + "."
            )
        months = [first]
        while months[-1] != last:
            months.append(months[-1] % 12 + 1)
        if len(months) > MAX_WINTER_RANGE_MONTHS:
            raise ValueError(
                f"winter_months range {text!r} spans {len(months)} months (more than {MAX_WINTER_RANGE_MONTHS}); "
                "if that is intended, write the months as a list: " + ",".join(str(m) for m in months) + "."
            )
        return months
    parts = [part for part in re.split(r"[,;/\s]+", text) if part]
    if not parts:
        raise ValueError("winter_months is blank; use a range like 10-3 or a list like 11,12,1,2")
    months: list[int] = []
    for part in parts:
        if not re.fullmatch(r"\d{1,2}", part) or not 1 <= int(part) <= 12:
            raise ValueError(f"winter_months must be a range like 10-3 or a list of months 1-12, got: {text!r}")
        if int(part) in months:
            raise ValueError(f"winter_months lists month {int(part)} twice: {text!r}")
        months.append(int(part))
    return months


def normalize_outlet_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Copy with stripped, lower-case column names; headers that then coincide are an error."""
    renamed = {col: str(col).strip().lower() for col in df.columns}
    seen: dict[str, list[str]] = {}
    for original in df.columns:
        seen.setdefault(renamed[original], []).append(str(original))
    duplicates = {name: originals for name, originals in seen.items() if len(originals) > 1}
    if duplicates:
        shown = "; ".join(f"{name}: {originals}" for name, originals in sorted(duplicates.items()))
        raise ValueError(
            "The outlet table has duplicate columns (identical or differing only in case or spaces) "
            f"(column names are case-insensitive): {shown}"
        )
    return df.rename(columns=renamed)


def is_blank_cell(value: object) -> bool:
    """True for None, NaN and blank or 'nan'/'none'/'null' text."""
    if value is None:
        return True
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    return text == "" or text.lower() in {"nan", "none", "null", "<na>"}


# Target glacier of delineation_mode = glacier_target: an RGI 6.0 or RGI 7.0 id; the id says which
# inventory (RGI_V6_SHP / RGI_V7_SHP) the target polygon comes from, independent of the model's outlines.
TARGET_GLACIER_ID_PATTERNS = {'rgi6': r'RGI60-\d{2}\.\d{5}', 'rgi7': r'RGI2000-v7\.0-G-\d{2}-\d{5}'}
TARGET_GLACIER_ID_ERROR = ('target_glacier_id must be an RGI 6.0 or RGI 7.0 ID, e.g. RGI60-13.07076 or '
                           'RGI2000-v7.0-G-13-07076.')


def target_glacier_inventory(glacier_id):
    """'rgi6' / 'rgi7' of a target glacier id, None when it is neither."""
    text = str(glacier_id).strip()
    return next((key for key, pattern in TARGET_GLACIER_ID_PATTERNS.items() if re.fullmatch(pattern, text)), None)


def glacier_target_request(row):
    """Glacier-target request of a row; None for a gauge row."""
    raw_mode = row.get('delineation_mode')
    mode = 'gauge' if is_blank_cell(raw_mode) else str(raw_mode).strip().lower()
    fields = ('target_glacier_id', 'target_min_fraction', 'outlet_search_radius_m')
    if mode not in ('gauge', 'glacier_target'):
        raise ValueError('delineation_mode must be gauge or glacier_target.')
    supplied = [not is_blank_cell(row.get(key)) for key in fields]
    has_resolution = not is_blank_cell(row.get('delineation_resolution_m'))
    has_windows = not is_blank_cell(row.get('delineation_window_radii_m'))
    if mode == 'gauge':
        if any(supplied) or has_resolution or has_windows:
            raise ValueError('Target glacier fields require delineation_mode=glacier_target; '
                             'the input point then becomes a movable search anchor.')
        return None
    if not all(supplied):
        raise ValueError('glacier_target requires target_glacier_id, target_min_fraction '
                         'and outlet_search_radius_m.')
    glacier_id = str(row['target_glacier_id']).strip()
    if target_glacier_inventory(glacier_id) is None:
        raise ValueError(TARGET_GLACIER_ID_ERROR)
    try:
        fraction = float(row['target_min_fraction'])
        radius = float(row['outlet_search_radius_m'])
        resolution = float(row['delineation_resolution_m']) if has_resolution else 90.
    except (TypeError, ValueError) as exc:
        raise ValueError('Target fraction and search radius must be numeric.') from exc
    if not np.isfinite(fraction) or not 0 < fraction <= 1:
        raise ValueError('target_min_fraction must be in (0, 1].')
    if not np.isfinite(radius) or radius <= 0:
        raise ValueError('outlet_search_radius_m must be finite and positive.')
    if not np.isfinite(resolution) or resolution <= 0:
        raise ValueError('delineation_resolution_m must be finite and positive.')
    request = dict(glacier_id=glacier_id, minimum_fraction=fraction, search_radius_m=radius,
                   resolution_m=resolution)
    radii = _window_radii_request(row, request)
    if radii is not None:
        request['radii_m'] = radii
    return request


def _window_radii_request(row, request):
    """Window radii [m] of delineation_window_radii_m (JSON array), or None when blank."""
    value = row.get('delineation_window_radii_m')
    if is_blank_cell(value):
        return None
    try:
        radii = np.asarray(json.loads(value) if isinstance(value, str) else value, dtype=float)
    except (ValueError, TypeError) as exc:
        raise ValueError('delineation_window_radii_m must be a JSON array of window radii in metres.') from exc
    if (radii.ndim != 1 or radii.size < 2 or not np.isfinite(radii).all()
            or (radii <= request['search_radius_m']).any()
            or (np.diff(radii) < request['resolution_m']).any()):
        raise ValueError('delineation_window_radii_m requires at least two finite radii larger than '
                         'the outlet search radius, expanding by at least one DEM pixel.')
    return radii.tolist()


def local_dem_request(row):
    """Local DEM request (glacier_target or upstream_points) of a row; None for a gauge row.

    Coordinates and window radii are JSON arrays; fields of another mode are an error.
    """
    raw_mode = row.get('delineation_mode')
    mode = 'gauge' if is_blank_cell(raw_mode) else str(raw_mode).strip().lower()
    point_fields = ('required_upstream_points', 'excluded_upstream_points',
                    'upstream_point_snap_radius_m')
    if mode not in ('gauge', 'glacier_target', 'upstream_points'):
        raise ValueError('delineation_mode must be gauge, glacier_target or upstream_points.')
    has_windows = not is_blank_cell(row.get('delineation_window_radii_m'))
    if mode != 'upstream_points':
        if any(not is_blank_cell(row.get(key)) for key in point_fields):
            raise ValueError('Upstream point fields require delineation_mode=upstream_points.')
        if mode == 'gauge' and has_windows:
            raise ValueError('delineation_window_radii_m requires an explicit local DEM mode.')
        request = glacier_target_request(row)
        if request is None:
            return None
        request = dict(mode=mode, **request)
    else:
        if any(not is_blank_cell(row.get(key)) for key in ('target_glacier_id', 'target_min_fraction')):
            raise ValueError('upstream_points cannot be combined with glacier-target fields.')

        def point_pairs(key, required):
            value = row.get(key)
            if is_blank_cell(value):
                if required:
                    raise ValueError(f'{key} requires a nonempty JSON array of [longitude, latitude] pairs.')
                return []
            try:
                points = np.asarray(json.loads(value) if isinstance(value, str) else value, dtype=float)
            except (ValueError, TypeError) as exc:
                raise ValueError(f'{key} must be a JSON array of WGS84 coordinate pairs.') from exc
            if not required and points.size == 0:
                return []
            if (points.ndim != 2 or points.shape[1] != 2 or not len(points)
                    or not np.isfinite(points).all() or (np.abs(points[:, 0]) > 180).any()
                    or (points[:, 1] <= -80).any() or (points[:, 1] >= 84).any()):
                raise ValueError(f'{key} must contain valid WGS84 lon/lat pairs within UTM latitude coverage.')
            return points.tolist()

        def positive_number(key, default=None):
            value = row.get(key)
            if is_blank_cell(value):
                if default is None:
                    raise ValueError(f'upstream_points requires explicit {key}.')
                value = default
            try:
                number = float(value)
            except (ValueError, TypeError) as exc:
                raise ValueError(f'{key} must be finite and positive.') from exc
            if not np.isfinite(number) or number <= 0:
                raise ValueError(f'{key} must be finite and positive.')
            return number

        request = dict(mode=mode, required_points=point_pairs('required_upstream_points', True),
                       excluded_points=point_pairs('excluded_upstream_points', False),
                       point_snap_radius_m=positive_number('upstream_point_snap_radius_m'),
                       search_radius_m=positive_number('outlet_search_radius_m'),
                       resolution_m=positive_number('delineation_resolution_m', 90.))
    if has_windows and 'radii_m' not in request:
        request['radii_m'] = _window_radii_request(row, request)
    return request


def drop_blank_outlet_rows(gages_df: pd.DataFrame, label: str = "the outlet table", verbose: bool = False) -> pd.DataFrame:
    """Remove spreadsheet rows that contain no outlet id/coordinates."""
    required = [col for col in (ID_COL, LAT_COL, LNG_COL) if col in gages_df.columns]
    if not required:
        return gages_df

    blank_required = gages_df[required].apply(lambda col: col.map(is_blank_cell)).all(axis=1)
    if not blank_required.any():
        return gages_df

    dropped = int(blank_required.sum())
    out = gages_df.loc[~blank_required].copy()
    if verbose:
        print(f"Dropped {dropped} blank outlet row(s) from {label}.")
    return out.reset_index(drop=True)


def read_outlets_table(outlets_file: str, verbose: bool = False) -> pd.DataFrame:
    """Outlet table (CSV or Excel) with lower-case columns; ids are text (00123 stays 00123) and
    runoff_data_path is absolute (relative to the table folder)."""
    suffix = Path(outlets_file).suffix.lower()
    if suffix == ".csv":
        header_rows = pd.read_csv(
            outlets_file, header=None, nrows=1, dtype=str,
            keep_default_na=False, skipinitialspace=True,
        )
    elif suffix in {".xlsx", ".xls"}:
        header_rows = pd.read_excel(
            outlets_file, header=None, nrows=1, dtype=str, keep_default_na=False,
        )
    else:
        raise ValueError(
            f"Unsupported outlets file type: {suffix}. Please provide a .csv, .xlsx, or .xls file."
        )
    # Headers read as data first: header=0 would rename duplicates (model_res -> model_res.1).
    if header_rows.empty:
        raise ValueError(f"The outlet table has no header row: {outlets_file}")
    header = header_rows.iloc[0].tolist()
    normalize_outlet_columns(pd.DataFrame(columns=header))
    dtype_map = {col: "str" for col in header if str(col).strip().lower() in {ID_COL, RUNOFF_PATH_COL}}
    if suffix == ".csv":
        gages_df = pd.read_csv(outlets_file, header=0, dtype=dtype_map, skipinitialspace=True)
    else:
        gages_df = pd.read_excel(outlets_file, header=0, dtype=dtype_map)

    gages_df = normalize_outlet_columns(gages_df)
    # Coordinates without stray (non-breaking) spaces
    for col in (LAT_COL, LNG_COL):
        if col in gages_df.columns:
            cleaned = gages_df[col].astype(str).str.replace("\u00a0", " ", regex=False).str.strip()
            cleaned = cleaned.where(~gages_df[col].isna(), other="")
            numeric = pd.to_numeric(cleaned.replace("", pd.NA), errors="coerce")
            bad = numeric.isna() & (cleaned != "") & ~cleaned.str.lower().isin({"nan", "none", "<na>"})
            if bad.any():
                raise ValueError(
                    f"Column '{col}' in {outlets_file} has non-numeric value(s): "
                    f"{cleaned[bad].head(5).tolist()}"
                )
            gages_df[col] = numeric.astype(float)
    if ID_COL in gages_df.columns:
        gages_df[ID_COL] = gages_df[ID_COL].astype("string").str.strip()
        gages_df.loc[gages_df[ID_COL].map(is_blank_cell), ID_COL] = pd.NA
    for col in (ID_COL, GROUP_COL):
        if col in gages_df.columns:
            for value in gages_df[col]:
                if not is_blank_cell(value):
                    validate_outlet_name(value, col)
    if RUNOFF_PATH_COL in gages_df.columns:
        base_dir = os.path.dirname(os.path.abspath(str(outlets_file)))
        gages_df[RUNOFF_PATH_COL] = [
            value if is_blank_cell(value) else resolve_runoff_path(value, base_dir=base_dir)
            for value in gages_df[RUNOFF_PATH_COL]
        ]
    return drop_blank_outlet_rows(gages_df, label=str(outlets_file), verbose=verbose)


NEAREST_DISTANCE_COL = "_nearest_distance"


def normalize_joined_right_id(joined: pd.DataFrame, index_name: str | None,
                              target_col: str) -> pd.DataFrame:
    """Rename the right-index column of a spatial join (index_name, else index_right) to target_col."""
    candidates = [index_name, "index_right"] if index_name else ["index_right"]
    source = next((name for name in candidates if name in joined.columns), None)
    if source is None:
        raise ValueError(f"Spatial join has no right index column: expected {candidates}.")
    if source == target_col:
        return joined
    if target_col in joined.columns:
        raise ValueError(f"Spatial join cannot rename {source!r}: {target_col!r} already exists.")
    return joined.rename(columns={source: target_col})


def keep_one_nearest_match(joined: pd.DataFrame, right_id_col: str, label: str) -> pd.DataFrame:
    """One row per outlet after a spatial join: the smallest distance, then the lowest right id."""
    duplicated = joined.index.duplicated(keep=False)
    if not duplicated.any():
        return joined.drop(columns=[NEAREST_DISTANCE_COL], errors="ignore")
    ids = sorted({str(value) for value in joined.loc[duplicated, "id"]}) if "id" in joined.columns else []
    if NEAREST_DISTANCE_COL in joined.columns:
        distance = pd.to_numeric(joined[NEAREST_DISTANCE_COL], errors="coerce").fillna(np.inf).to_numpy()
    else:  # intersects join: every match has distance 0
        distance = np.zeros(len(joined))
    order = pd.DataFrame({
        "_pos": np.arange(len(joined)),
        "_key": joined.index,
        "_dist": distance,
        "_right": pd.to_numeric(joined[right_id_col], errors="coerce").to_numpy(),
    })
    order = order.sort_values(["_dist", "_right", "_pos"], kind="mergesort").drop_duplicates("_key", keep="first")
    kept = joined.iloc[sorted(order["_pos"].tolist())]
    warnings.warn(
        f"Outlet(s) {', '.join(ids)} lie equally close to several {label}; kept the nearest one with the "
        "lowest id. Move the outlet slightly inside the intended catchment to choose another.",
        stacklevel=2,
    )
    print(f"Warning: outlet(s) {', '.join(ids)} matched several {label} at the same distance; kept one.")
    return kept.drop(columns=[NEAREST_DISTANCE_COL], errors="ignore")


def remove_stale_boundary_files(output_dir: str, basin_id: str) -> list[str]:
    """Delete OUTPUT_DIR/<id>.{shp,gpkg,geojson} and shapefile sidecars of an outlet whose delineation failed."""
    removed = []
    root = Path(output_dir).resolve()
    stem = root / validate_outlet_name(basin_id)
    paths = [stem.with_name(stem.name + ext)
             for ext in (".shp", ".shx", ".dbf", ".prj", ".cpg", ".qpj", ".gpkg", ".geojson")]
    # Validate the complete set before deleting anything, including symlink targets.
    for path in paths:
        if not path.resolve().is_relative_to(root):
            raise ValueError(f"Boundary cleanup target is outside output_dir: {path}")
    for path in paths:
        if path.exists():
            path.unlink()
            removed.append(str(path))
    return removed


_SHAPEFILE_SIDECARS = (".shp", ".shx", ".dbf", ".prj", ".cpg", ".qpj")


def _boundary_content_sha(path) -> str | None:
    """Geometry + all attributes of a boundary file (None when unreadable)."""
    src_dir = str(Path(__file__).resolve().parents[2] / "src")
    if src_dir not in sys.path:
        sys.path.insert(0, src_dir)
    from funcs.stage_manifest import vector_content_sha256

    return vector_content_sha256(str(path), attributes="all")


def write_boundary_if_changed(frame, outfile) -> bool:
    """Write a basin boundary unless the existing file has the same geometry, CRS and attributes
    (a rewritten GeoPackage would trigger a rebuild of every later stage); True when written."""
    import shutil
    import tempfile

    outfile = Path(outfile)
    tmp_dir = Path(tempfile.mkdtemp(prefix=f".{outfile.stem}_write_", dir=str(outfile.parent)))
    try:
        tmp_file = tmp_dir / outfile.name
        with warnings.catch_warnings():
            warnings.simplefilter(action="ignore", category=UserWarning)
            frame.to_file(str(tmp_file))
        if outfile.exists():
            new_sha = _boundary_content_sha(tmp_file)
            if new_sha is not None and new_sha == _boundary_content_sha(outfile):
                return False
        if outfile.suffix.lower() == ".shp":
            for ext in _SHAPEFILE_SIDECARS:
                old = outfile.with_suffix(ext)
                if old.exists():
                    old.unlink()
        for part in sorted(tmp_dir.iterdir()):
            os.replace(str(part), str(outfile.parent / part.name))
        return True
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


# Whole-number columns of the outlet table (a blank cell next to a filled one makes pandas read floats).
INTEGER_OUTPUT_COLS = (YS_COL, YE_COL, SPINUP_COL, MODEL_RES_COL, SCF_BANDS_COL)


def whole_number_columns_as_integers(frame: pd.DataFrame, columns=INTEGER_OUTPUT_COLS) -> pd.DataFrame:
    """Copy of frame with whole-number columns as Int64 (1995, not 1995.0); other columns unchanged."""
    out = frame.copy()
    for col in columns:
        if col not in out.columns:
            continue
        numeric = pd.to_numeric(out[col], errors="coerce")
        filled = ~out[col].map(is_blank_cell)
        if not filled.any() or numeric[filled].isna().any():
            continue
        values = numeric[filled]
        if not np.isfinite(values).all() or (values != values.round()).any():
            continue
        out[col] = numeric.where(filled).round().astype("Int64")
    return out

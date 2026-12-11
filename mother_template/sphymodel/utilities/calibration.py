"""PEST++ calibration inputs: observation and simulation series, weights, deadbands, TSPROC files."""
import ast
import contextlib
import io
import pandas as pd
import os
import sys
import numpy as np
import re

GMB_OBSERVATION_SIGMA_FLOOR = 0.25        # m w.e. yr-1: lower bound of the SD in the GMB weight
GMB_OBSERVATION_MIN_EFFECTIVE_COUNT = 10  # n in the GMB weight is at least this
SCF_OBSERVATION_WEIGHT_SCALE = 0.7        # SCF groups together weigh 0.7 / sqrt(n_bands) each
SINGLE_VALUE_WEIGHT = 0.2                 # a group with one non-GMB value
SCF_OBSERVATION_RE = re.compile(r"^scf\d+$", re.IGNORECASE)
FULL_YEAR_MONTHS = 12
# Mean winter recession coefficient k (observation group rec<i>, utilities/winter_recession.py):
# w = RECESSION_WEIGHT_SCALE / max(se_k, RECESSION_SE_FLOOR_FRACTION * k_obs), so the group
# phi is c^2 * z^2 with z = (k_sim - k_obs) / sigma. The floor 0.10 is the low end of the
# relative standard error of the test basins (se/k = 0.09-0.14). c = 0.15 keeps total runoff
# the main target; Smart Tune does not change this weight.
RECESSION_OBSERVATION_RE = re.compile(r"^rec\d+$", re.IGNORECASE)
RECESSION_WEIGHT_SCALE = 0.15
RECESSION_SE_FLOOR_FRACTION = 0.10
WINTER_RUNOFF_OBSERVATION_RE = re.compile(r"^(wr|wbr)\d*$", re.IGNORECASE)
TOTAL_RUNOFF_OBSERVATION_RE = re.compile(r"^(r|tr)\d*$", re.IGNORECASE)
OBSERVATION_UNCERTAINTY_SECTION = "ObservationUncertainty"
# Default SCF deadband, percentage points around MODIS (the mean model SCF is scored).
SCF_DEFAULT_DEADBAND = 15
# Default GMB deadband k x err: k = 2.58 for Hugonnet et al. (2021) (1-sigma err, 99 % interval),
# 1 for Barandun et al. (2021) and own tables (blank err = no deadband).
GMB_DEADBAND_COLUMN = "err"
GMB_DEADBAND_SIGMA = 2.58
GMB_SOURCE_OPTION = "gmb_source"
GMB_SOURCE_BARANDUN = "barandun"
GMB_SOURCE_HUGONNET = "hugonnet"
GMB_SOURCE_OWN_TABLE = "own table"


def gmb_source_key(source=""):
    """'hugonnet', 'barandun' or 'own table' of a GMB source: its key or the observation manifest
    gmb_source (the data file name, e.g. Barandun2021_annual_mb.csv); '' when it is not recorded."""
    source = str(source or "").strip()
    if source.lower().startswith(("user table", GMB_SOURCE_OWN_TABLE)):
        return GMB_SOURCE_OWN_TABLE
    if GMB_SOURCE_BARANDUN in source.lower():
        return GMB_SOURCE_BARANDUN
    return GMB_SOURCE_HUGONNET if source else ""


def gmb_deadband_sigma(gmb_source=""):
    """k of the deadband k x err of a GMB source; 2.58 (Hugonnet) when the source is not recorded."""
    return 1.0 if gmb_source_key(gmb_source) in (GMB_SOURCE_BARANDUN, GMB_SOURCE_OWN_TABLE) else GMB_DEADBAND_SIGMA


def config_gmb_deadband_sigma(config):
    """k of the GMB source of a run config ([Calibration] gmb_source)."""
    section = _find_config_section(config, "Calibration")
    if section is None or not config.has_option(section, GMB_SOURCE_OPTION):
        return GMB_DEADBAND_SIGMA
    return gmb_deadband_sigma(config.get(section, GMB_SOURCE_OPTION))

SUPPORTED_INPUT_STRUCTURES = [
    "year, month, day, value",
    "year, month, value",
    "year, value",
    "period, value",
]
SUPPORTED_PERIOD_FORMATS = [
    "YYYY-YYYY",
    "YYYY_MM-YYYY_MM",
    "YYYY_MM_DD-YYYY_MM_DD",
]


def _normalize_columns(df):
    df = df.copy()
    df.columns = [str(col).strip().lower() for col in df.columns]
    return df


def _parse_period_start(period_str):
    if pd.isna(period_str):
        raise ValueError("Period contains empty value.")
    text = str(period_str).strip()
    if text.count("-") != 1:
        raise ValueError(
            f"Unsupported period '{text}'. Supported period formats: {', '.join(SUPPORTED_PERIOD_FORMATS)}."
        )
    start_raw, end_raw = text.split("-")
    start_raw, end_raw = start_raw.strip(), end_raw.strip()
    if re.fullmatch(r"\d{4}", start_raw) and re.fullmatch(r"\d{4}", end_raw):
        precision = "year"
        start = pd.Timestamp(int(float(start_raw)), 1, 1)
        end = pd.Timestamp(int(float(end_raw)), 12, 31)
    elif re.fullmatch(r"\d{4}_\d{2}", start_raw) and re.fullmatch(r"\d{4}_\d{2}", end_raw):
        precision = "month"
        sy, sm = start_raw.split("_")
        ey, em = end_raw.split("_")
        start = pd.Timestamp(int(float(sy)), int(float(sm)), 1)
        end = (pd.Timestamp(int(float(ey)), int(float(em)), 1) + pd.offsets.MonthEnd(1))
    elif re.fullmatch(r"\d{4}_\d{2}_\d{2}", start_raw) and re.fullmatch(r"\d{4}_\d{2}_\d{2}", end_raw):
        precision = "day"
        sy, sm, sd = start_raw.split("_")
        ey, em, ed = end_raw.split("_")
        start = pd.Timestamp(int(float(sy)), int(float(sm)), int(float(sd)))
        end = pd.Timestamp(int(float(ey)), int(float(em)), int(float(ed)))
    else:
        raise ValueError(
            "Unsupported period format. Supported input structures: "
            + ", ".join(SUPPORTED_INPUT_STRUCTURES)
            + ". Supported period sub-formats: "
            + ", ".join(SUPPORTED_PERIOD_FORMATS)
            + "."
        )
    if end < start:
        raise ValueError(f"Invalid period '{text}': end is earlier than start.")
    # The first day of the period represents it.
    return start, precision


def _is_period_selector(date_selector):
    """Return True when selector is a list/tuple of period labels like '2000-2005'."""
    if not isinstance(date_selector, (list, tuple)) or len(date_selector) == 0:
        return False
    return all(
        isinstance(item, str)
        and item.strip().count("-") == 1
        and any(
            re.fullmatch(pattern, item.strip())
            for pattern in (
                r"\d{4}-\d{4}",
                r"\d{4}_\d{2}-\d{4}_\d{2}",
                r"\d{4}_\d{2}_\d{2}-\d{4}_\d{2}_\d{2}",
            )
        )
        for item in date_selector
    )


def _period_selector_precision(period_selector):
    first = str(period_selector[0]).strip()
    if re.fullmatch(r"\d{4}-\d{4}", first):
        return "year"
    if re.fullmatch(r"\d{4}_\d{2}-\d{4}_\d{2}", first):
        return "month"
    if re.fullmatch(r"\d{4}_\d{2}_\d{2}-\d{4}_\d{2}_\d{2}", first):
        return "day"
    raise ValueError(f"Unsupported period selector format: {first}")


def _build_date_from_dataframe(df, require_value=True):
    df = _normalize_columns(df)
    if require_value and "value" not in df.columns:
        raise ValueError("Missing required 'value' column.")
    if {"year", "month", "day"}.issubset(df.columns):
        date = pd.to_datetime(
            {
                "year": pd.to_numeric(df["year"], errors="raise").astype(float).astype(int),
                "month": pd.to_numeric(df["month"], errors="raise").astype(float).astype(int),
                "day": pd.to_numeric(df["day"], errors="raise").astype(float).astype(int),
            }
        )
        precision = "day"
    elif {"year", "month"}.issubset(df.columns):
        date = pd.to_datetime(
            {
                "year": pd.to_numeric(df["year"], errors="raise").astype(float).astype(int),
                "month": pd.to_numeric(df["month"], errors="raise").astype(float).astype(int),
                "day": 1,
            }
        )
        precision = "month"
    elif "year" in df.columns:
        date = pd.to_datetime(pd.to_numeric(df["year"], errors="raise").astype(float).astype(int).astype(str) + "-01-01")
        precision = "year"
    elif "period" in df.columns:
        parsed = df["period"].apply(_parse_period_start)
        date = parsed.apply(lambda x: x[0])
        precision = parsed.apply(lambda x: x[1]).mode().iloc[0]
    else:
        raise ValueError(
            "Unsupported input structure. Supported input structures: "
            + ", ".join(SUPPORTED_INPUT_STRUCTURES)
            + "."
        )
    out = df.copy()
    out["date"] = pd.to_datetime(date)
    return out, precision


def _parse_date_range(date_range):
    if isinstance(date_range, str) and "-" in date_range and "_" in date_range:
        left, right = [x.strip() for x in date_range.split("-", 1)]
        return pd.to_datetime(left.replace("_", "-")), pd.to_datetime(right.replace("_", "-"))
    if isinstance(date_range, (list, tuple)) and len(date_range) == 2:
        start_raw, end_raw = date_range
        if isinstance(start_raw, str) and isinstance(end_raw, str) and "_" in start_raw and "_" in end_raw:
            return pd.to_datetime(start_raw.replace("_", "-")), pd.to_datetime(end_raw.replace("_", "-"))
        if isinstance(start_raw, str) and isinstance(end_raw, str) and re.fullmatch(r"\d{4}", start_raw) and re.fullmatch(r"\d{4}", end_raw):
            return pd.Timestamp(int(start_raw), 1, 1), pd.Timestamp(int(end_raw), 12, 31)
        if isinstance(start_raw, (int, float)) and isinstance(end_raw, (int, float)):
            return pd.Timestamp(int(start_raw), 1, 1), pd.Timestamp(int(end_raw), 12, 31)
        return pd.to_datetime(start_raw), pd.to_datetime(end_raw)
    raise ValueError(f"Unsupported date range: {date_range}")


def _tsproc_import_end_date(start_date, end_date):
    """TSPROC requires DATE_2 to be later than DATE_1, even for one sample."""
    start_date = pd.to_datetime(start_date)
    end_date = pd.to_datetime(end_date)
    if end_date <= start_date:
        return start_date + pd.Timedelta(days=1)
    return end_date


def _count_scf_observations(sheets_to_process):
    return sum(
        1
        for sheet in sheets_to_process.keys()
        if SCF_OBSERVATION_RE.fullmatch(str(sheet).strip())
    )


def _is_gmb_observation(name):
    lower_name = str(name).strip().lower()
    return lower_name.startswith("gmb")


def _is_winter_runoff_observation(name):
    return bool(WINTER_RUNOFF_OBSERVATION_RE.fullmatch(str(name).strip()))


def _is_total_runoff_observation(name):
    return bool(TOTAL_RUNOFF_OBSERVATION_RE.fullmatch(str(name).strip()))


def _period_end_from_label(period_str):
    text = str(period_str).strip()
    if text.count("-") != 1:
        raise ValueError(f"Unsupported period '{text}'.")
    _, end_raw = [part.strip() for part in text.split("-", 1)]
    if re.fullmatch(r"\d{4}", end_raw):
        return pd.Timestamp(int(float(end_raw)), 12, 31)
    if re.fullmatch(r"\d{4}_\d{2}", end_raw):
        year, month = end_raw.split("_")
        return pd.Timestamp(int(float(year)), int(float(month)), 1) + pd.offsets.MonthEnd(1)
    if re.fullmatch(r"\d{4}_\d{2}_\d{2}", end_raw):
        year, month, day = end_raw.split("_")
        return pd.Timestamp(int(float(year)), int(float(month)), int(float(day)))
    raise ValueError(f"Unsupported period end in '{text}'.")


def _selected_years(date_selector):
    """Set of calendar years covered by a selector (period labels or a date window), or None."""
    if date_selector is None:
        return None

    try:
        if _is_period_selector(date_selector):
            years = set()
            for period_label in date_selector:
                start, _ = _parse_period_start(period_label)
                end = _period_end_from_label(period_label)
                years.update(range(int(start.year), int(end.year) + 1))
            return years or None

        start_date, end_date = _parse_date_range(date_selector)
    except Exception:
        return None

    start_date = pd.to_datetime(start_date)
    end_date = pd.to_datetime(end_date)
    if end_date < start_date:
        return None
    return set(range(int(start_date.year), int(end_date.year) + 1))


def _winter_runoff_overlap_multiplier(sheet, sheets_to_process):
    """Scale winter runoff by the years it shares with total runoff.

    multiplier = sqrt(|WR years & TR years| / |TR years|): winter runoff inside the
    total-runoff window repeats information the daily series already carries. Years
    without overlap are independent information, so no overlap gives 1.0 (the TR
    group with the most shared years is the reference).
    """
    if not _is_winter_runoff_observation(sheet) or not sheets_to_process:
        return 1.0, "no total-runoff overlap scaling"

    normalized_sheet = str(sheet).strip().lower()
    winter_selector = None
    for obs_name, date_selector in sheets_to_process.items():
        if str(obs_name).strip().lower() == normalized_sheet:
            winter_selector = date_selector
            break

    winter_years = _selected_years(winter_selector)
    total_year_sets = [
        _selected_years(date_selector)
        for obs_name, date_selector in sheets_to_process.items()
        if _is_total_runoff_observation(obs_name)
    ]
    total_year_sets = [years for years in total_year_sets if years]

    if not winter_years or not total_year_sets:
        return 1.0, "total-runoff overlap scaling unavailable"

    best_overlap, reference_years = 0, len(total_year_sets[0])
    for years in total_year_sets:
        overlap = len(winter_years & years)
        if overlap > best_overlap or (overlap == best_overlap and len(years) > reference_years):
            best_overlap, reference_years = overlap, len(years)
    if best_overlap == 0:
        return 1.0, "winter runoff years do not overlap total runoff years: no overlap scaling"

    multiplier = float(np.sqrt(float(best_overlap) / float(reference_years)))
    return (
        multiplier,
        f"winter runoff overlap scale=sqrt({best_overlap}/{reference_years}) "
        f"(shared years/total-runoff years)",
    )


def _literal_or_raw(value):
    if not isinstance(value, str):
        return value
    text = value.strip()
    if text == "":
        return ""
    try:
        return ast.literal_eval(text)
    except Exception:
        if text.startswith("[") and text.endswith("]"):
            inner = text[1:-1].strip()
            if inner == "":
                return []
            return [item.strip().strip("'\"") for item in inner.split(",")]
        return text


def _parse_uncertainty_scalar(raw_value):
    value = _literal_or_raw(raw_value)
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if text == "" or text.lower() in {"none", "no", "false", "off"}:
            return None
        if text.endswith("%"):
            number = float(text[:-1].strip())
            if number < 0:
                raise ValueError(f"Observation uncertainty cannot be negative: {raw_value}")
            return {
                "mode": "relative",
                "value": number / 100.0,
                "label": f"{number:g}%",
            }
        number = float(text)
    else:
        number = float(value)

    if not np.isfinite(number) or number < 0:
        raise ValueError(f"Observation uncertainty must be a non-negative finite value: {raw_value}")
    return {
        "mode": "absolute",
        "value": number,
        "label": f"{number:g}",
    }


def parse_observation_uncertainty_value(raw_value):
    value = _literal_or_raw(raw_value)
    if value is None:
        return None
    if isinstance(value, str) and value.strip() == "":
        return None
    if isinstance(value, (list, tuple, np.ndarray)):
        items = [_parse_uncertainty_scalar(item) for item in list(value)]
        if any(item is None for item in items):
            raise ValueError(f"Observation uncertainty lists cannot contain empty values: {raw_value}")
        return {
            "kind": "list",
            "items": items,
            "label": f"list[{len(items)}]",
        }

    scalar = _parse_uncertainty_scalar(value)
    if scalar is None:
        return None
    scalar["kind"] = "scalar"
    return scalar


def _normalize_uncertainty_key(name):
    return str(name).strip().lower()


def _is_scf_uncertainty_key(name):
    return str(name).strip().lower().startswith("scf")


def _coerce_scf_uncertainty_spec(key, spec):
    if spec is None or not _is_scf_uncertainty_key(key):
        return spec

    def convert_item(item):
        if item.get("mode") != "relative":
            return item
        converted = dict(item)
        converted["mode"] = "absolute"
        converted["value"] = float(item["value"]) * 100.0
        return converted

    converted_spec = dict(spec)
    if converted_spec.get("kind") == "scalar":
        converted_spec.update(convert_item(converted_spec))
    elif converted_spec.get("kind") == "list":
        converted_spec["items"] = [convert_item(item) for item in converted_spec["items"]]
    return converted_spec


def _find_config_section(config, section_name):
    if config is None or not hasattr(config, "sections"):
        return None
    target = section_name.lower()
    for section in config.sections():
        if str(section).strip().lower() == target:
            return section
    return None


def parse_observation_uncertainty_config(config):
    """Deadband rules of [ObservationUncertainty] (e.g. SCF = 25%, GMB = 0.3)."""
    rules = {}

    section = _find_config_section(config, OBSERVATION_UNCERTAINTY_SECTION)
    if section is not None:
        for key, raw_value in config.items(section):
            spec = parse_observation_uncertainty_value(raw_value)
            if spec is not None:
                spec = _coerce_scf_uncertainty_spec(key, spec)
                rules[_normalize_uncertainty_key(key)] = spec
    return rules


def _filter_observation_frame_for_selector(df, obs_name, date_range):
    if _is_period_selector(date_range):
        if "period" not in df.columns:
            raise ValueError(
                f"Sheet '{obs_name}' selector uses period labels, but no 'period' column exists."
            )
        selector = {str(x).strip() for x in date_range}
        return df[df["period"].astype(str).str.strip().isin(selector)]

    start_date, end_date = _parse_date_range(date_range)
    return df[(df["date"] >= start_date) & (df["date"] <= end_date)]


def _excel_engine_for_file(file_path):
    lower = str(file_path).lower()
    if lower.endswith(".xlsx"):
        return "openpyxl"
    if lower.endswith(".xls"):
        return "xlrd"
    return None


_EXCEL_FILE_CACHE = {}
_EXCEL_DIGEST_CACHE = {}
#-Layout version of the pickled sheets (part of the cache key).
_SHEET_CACHE_VERSION = 1


def _sheet_cache_folder():
    """Folder of the pickled observation sheets: SPHY_CACHE_DIR, else ~/.cache/sphy/observation_sheets."""
    root = os.environ.get("SPHY_CACHE_DIR", "").strip()
    if root:
        return os.path.join(root, "observation_sheets")
    return os.path.join(os.path.expanduser("~"), ".cache", "sphy", "observation_sheets")


def _sheet_cache_path(file_path, kwargs):
    """Pickle of a parsed sheet in the user cache, keyed by the workbook content, the read arguments
    and the pandas/Python versions; None when the arguments are not plain values or the workbook
    cannot be read."""
    import hashlib
    if not all(isinstance(v, (str, int, float, bool, type(None))) for v in kwargs.values()):
        return None
    try:
        stat = os.stat(file_path)
        stat_key = (os.path.realpath(file_path), stat.st_mtime_ns, stat.st_size)
        digest = _EXCEL_DIGEST_CACHE.get(stat_key)
        if digest is None:
            with open(file_path, "rb") as handle:
                digest = hashlib.sha256(handle.read()).hexdigest()
            _EXCEL_DIGEST_CACHE[stat_key] = digest
        key = repr((_SHEET_CACHE_VERSION, digest, sorted(kwargs.items()), pd.__version__, sys.version_info[:2]))
        return os.path.join(_sheet_cache_folder(), hashlib.sha256(key.encode()).hexdigest()[:32] + ".pkl")
    except (OSError, TypeError):
        return None


def _private_cache_entry(path, folder):
    """True when a pickle may be read from (folder) or written to (not folder) path: on POSIX the folder,
    and the file when it exists, belong to the current user and nobody else can write them (unpickling
    runs code, so a pickle placed by another user is never read). Windows: always True."""
    import stat
    if os.name != "posix" or not hasattr(os, "getuid"):
        return True
    uid = os.getuid()
    try:
        info = os.stat(os.path.dirname(path))
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mode & 0o022:
            return False
        if folder:
            return True
        info = os.lstat(path)
        return stat.S_ISREG(info.st_mode) and info.st_uid == uid and not info.st_mode & 0o022
    except OSError:
        return False


def _write_sheet_cache(path, df):
    """Pickle df to path atomically (a unique temporary file in the same folder, then os.replace), so
    that runs starting at the same time on the same workbook never read a partly written file. A
    folder that cannot be written only means no cache."""
    import tempfile
    tmp = None
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        if not _private_cache_entry(path, folder=True):
            return
        handle, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".tmp",
                                       dir=os.path.dirname(path))
        with os.fdopen(handle, "wb") as stream:
            pd.to_pickle(df, stream)
        os.replace(tmp, path)
        tmp = None
    except Exception:
        pass
    finally:
        if tmp is not None:
            try:
                os.remove(tmp)
            except OSError:
                pass


def _read_excel(file_path, **kwargs):
    # Parsed sheets are cached as pickles keyed by the workbook content, in a folder only the current
    # user can write (_private_cache_entry); an unreadable pickle is parsed again and replaced.
    path = _sheet_cache_path(file_path, kwargs) if str(file_path).lower().endswith((".xlsx", ".xlsm")) else None
    if path is not None and os.path.isfile(path) and _private_cache_entry(path, folder=False):
        try:
            df = pd.read_pickle(path)
            if isinstance(df, (pd.DataFrame, dict)):
                return df
        except Exception:
            pass
    df = _read_excel_file(file_path, **kwargs)
    if path is not None and isinstance(df, (pd.DataFrame, dict)):
        _write_sheet_cache(path, df)
    return df


def _read_excel_file(file_path, **kwargs):
    # The workbook is opened once per file version; each call parses only the requested sheet.
    engine = _excel_engine_for_file(file_path)
    try:
        stat = os.stat(file_path)
        key = (os.path.realpath(file_path), stat.st_mtime_ns, stat.st_size, engine)
    except (OSError, TypeError):
        key = None
    if key is not None:
        excel_file = _EXCEL_FILE_CACHE.get(key)
        if excel_file is None:
            # Read the bytes first so no file handle stays open (Windows locks open files).
            with open(file_path, "rb") as handle:
                excel_file = pd.ExcelFile(io.BytesIO(handle.read()), engine=engine)
            _EXCEL_FILE_CACHE[key] = excel_file
        return pd.read_excel(excel_file, **kwargs)
    if engine:
        return pd.read_excel(file_path, engine=engine, **kwargs)
    return pd.read_excel(file_path, **kwargs)


def _read_observation_sheet(file_path, obs_name):
    return _read_excel(file_path, sheet_name=obs_name)


def extract_gmb_errors(file_path, obs_name, date_range):
    """err (1 sigma) of the selected valid rows of a GMB observation sheet, in sheet order."""
    df = _read_observation_sheet(file_path, obs_name)
    df, _ = _build_date_from_dataframe(df)
    if GMB_DEADBAND_COLUMN not in df.columns:
        raise ValueError(
            f"GMB observation sheet '{obs_name}' has no '{GMB_DEADBAND_COLUMN}' column (1-sigma "
            "Hugonnet uncertainty), needed for the default GMB deadband. Rebuild the observations "
            "with build_hydromodel.py."
        )

    filtered_df = _filter_observation_frame_for_selector(df, obs_name, date_range)
    filtered_df = filtered_df.dropna(subset=["value"])
    if filtered_df.empty:
        raise ValueError(f"GMB observation sheet '{obs_name}' has no valid values in the selected period.")

    errors = pd.to_numeric(filtered_df[GMB_DEADBAND_COLUMN], errors="coerce").to_numpy(dtype=float)
    if np.isnan(errors).any():
        raise ValueError(
            f"GMB observation sheet '{obs_name}' has empty or non-numeric {GMB_DEADBAND_COLUMN} value(s) "
            "in the selected valid observation rows."
        )
    if not np.all(np.isfinite(errors)) or np.any(errors < 0):
        raise ValueError(
            f"GMB observation sheet '{obs_name}' has non-finite or negative {GMB_DEADBAND_COLUMN} value(s) "
            "in the selected valid observation rows."
        )
    return errors.tolist()


def gmb_deadband_rows(file_path, observation_sheetname_date, sigma):
    """Rows (observation, period, err, k, deadband, note) of the default GMB deadbands: the record of k
    and sigma a calibration used (written to Runmodel/input/gmb_deadband.csv by the build); note =
    the note of the observation sheet (e.g. a period shorter than 10 years)."""
    rows = []
    for obs_name, date_range in (observation_sheetname_date or {}).items():
        if not _is_gmb_observation(obs_name):
            continue
        df, _ = _build_date_from_dataframe(_read_observation_sheet(file_path, obs_name))
        selected = _filter_observation_frame_for_selector(df, obs_name, date_range).dropna(subset=["value"])
        labels = (selected["period"].astype(str) if "period" in selected.columns
                  else selected["date"].astype(str))
        notes = (selected["note"].fillna("").astype(str) if "note" in selected.columns
                 else pd.Series("", index=selected.index))
        for label, note, err in zip(labels, notes, extract_gmb_errors(file_path, obs_name, date_range)):
            rows.append({"observation": obs_name, "period": label, "err": err, "k": sigma,
                         "deadband": sigma * err, "note": note})
    return rows


def extract_gmb_uncertainty_from_err(file_path, obs_name, date_range, sigma=GMB_DEADBAND_SIGMA):
    """Deadband of a GMB observation sheet: sigma (k) x the err values of the selected rows."""
    return [sigma * value for value in extract_gmb_errors(file_path, obs_name, date_range)]


def config_without_gmb_deadband_lists(config):
    """Copy of config without the GMB entries of [ObservationUncertainty] that are lists (the
    deadbands the build wrote for the calibration periods), so other periods get k x their err."""
    import configparser
    copy = configparser.RawConfigParser()
    copy.optionxform = str
    if config is None or not hasattr(config, "sections"):
        return copy
    for section in config.sections():
        copy.add_section(section)
        deadbands = str(section).strip().lower() == OBSERVATION_UNCERTAINTY_SECTION.lower()
        for key, value in config.items(section):
            if deadbands and _is_gmb_observation(key) and isinstance(_literal_or_raw(value), (list, tuple)):
                continue
            copy.set(section, key, value)
    return copy


def build_observation_uncertainty_rules(config, obs_file=None, observation_sheetname_date=None,
                                        gmb_sigma=None):
    """Deadband rules: the explicit ones plus the defaults.

    SCF: 15 percentage points, clipped to [0, 100]; GMB: k x the err values of the sheet (k = gmb_sigma,
    else that of [Calibration] gmb_source: Hugonnet 2.58, Barandun and own table 1); runoff: none.
    """
    if gmb_sigma is None:
        gmb_sigma = config_gmb_deadband_sigma(config)
    rules = parse_observation_uncertainty_config(config)
    observation_sheetname_date = observation_sheetname_date or {}

    if any(str(name).strip().lower().startswith("scf") for name in observation_sheetname_date):
        rules.setdefault("scf", parse_observation_uncertainty_value(SCF_DEFAULT_DEADBAND))

    for obs_name, date_range in observation_sheetname_date.items():
        if not _is_gmb_observation(obs_name):
            continue
        explicit_rule, _ = get_observation_uncertainty_rule(obs_name, rules)
        if explicit_rule is not None:
            continue
        if not obs_file:
            raise ValueError(
                f"Cannot build default GMB uncertainty for '{obs_name}' without observation_file."
            )
        err_values = extract_gmb_uncertainty_from_err(obs_file, obs_name, date_range, gmb_sigma)
        rules[_normalize_uncertainty_key(obs_name)] = parse_observation_uncertainty_value(err_values)

    return rules


def _uncertainty_spec_to_config_value(spec):
    if spec["kind"] == "scalar":
        if spec["mode"] == "relative":
            return spec["label"]
        return spec["value"]

    if spec["kind"] == "list":
        return [
            item["label"] if item["mode"] == "relative" else item["value"]
            for item in spec["items"]
        ]

    raise ValueError(f"Unknown observation uncertainty kind: {spec['kind']}")


def _output_uncertainty_key(key, observation_sheetname_date):
    lower_key = str(key).strip().lower()
    if lower_key == "scf":
        return "SCF"
    if lower_key in {"gmb", "gmb_mean"}:
        return "GMB"
    if lower_key in {"r", "tr", "wr", "wbr"}:
        return lower_key.upper()

    gmb_obs = [
        str(name).strip().lower()
        for name in (observation_sheetname_date or {})
        if _is_gmb_observation(name)
    ]
    if len(gmb_obs) == 1 and lower_key == gmb_obs[0]:
        return "GMB"

    return str(key)


def _setdefault_case_insensitive(mapping, key, value):
    existing = {str(item).strip().lower() for item in mapping}
    if str(key).strip().lower() not in existing:
        mapping[key] = value


def build_observation_uncertainty_config_values(config, obs_file=None, observation_sheetname_date=None,
                                                gmb_sigma=None):
    """Explicit cfg values of the deadbands, defaults written out (SCF 15, GMB k x err, runoff 0)."""
    observation_sheetname_date = observation_sheetname_date or {}
    rules = build_observation_uncertainty_rules(
        config,
        obs_file=obs_file,
        observation_sheetname_date=observation_sheetname_date,
        gmb_sigma=gmb_sigma,
    )

    values = {}
    for key, spec in rules.items():
        output_key = _output_uncertainty_key(key, observation_sheetname_date)
        values[output_key] = _uncertainty_spec_to_config_value(spec)

    _setdefault_case_insensitive(values, "R", 0)
    _setdefault_case_insensitive(values, "TR", 0)
    _setdefault_case_insensitive(values, "WR", 0)
    _setdefault_case_insensitive(values, "WBR", 0)
    return values


def _observation_uncertainty_candidates(obs_name):
    lower_name = str(obs_name).strip().lower()
    candidates = [lower_name]

    if _is_gmb_observation(lower_name):
        candidates.append("gmb")
    if lower_name.startswith("scf"):
        candidates.append("scf")
    if _is_winter_runoff_observation(lower_name):
        candidates.append("wr")

    alpha_prefix = re.match(r"^[a-z]+", lower_name)
    if alpha_prefix:
        candidates.append(alpha_prefix.group(0))

    unique_candidates = []
    for candidate in candidates:
        if candidate and candidate not in unique_candidates:
            unique_candidates.append(candidate)
    return unique_candidates


def get_observation_uncertainty_rule(obs_name, rules):
    if not rules:
        return None, None
    normalized_rules = {
        _normalize_uncertainty_key(key): value for key, value in rules.items()
    }
    for candidate in _observation_uncertainty_candidates(obs_name):
        if candidate in normalized_rules:
            return normalized_rules[candidate], candidate
    return None, None


def _scalar_uncertainty_tolerance(spec, observed_value):
    if spec["mode"] == "relative":
        return abs(float(observed_value)) * float(spec["value"])
    if spec["mode"] == "absolute":
        return float(spec["value"])
    raise ValueError(f"Unknown observation uncertainty mode: {spec['mode']}")


def _observation_uncertainty_tolerances(obs_name, observed, valid_mask, rule):
    observed_valid = observed[valid_mask]
    if rule["kind"] == "scalar":
        return np.array(
            [_scalar_uncertainty_tolerance(rule, value) for value in observed_valid],
            dtype=float,
        )

    if rule["kind"] == "list":
        items = rule["items"]
        if len(items) != len(observed_valid):
            raise ValueError(
                f"Observation uncertainty list for '{obs_name}' has {len(items)} value(s), "
                f"but {len(observed_valid)} valid observation value(s) are used by PEST."
            )
        return np.array(
            [
                _scalar_uncertainty_tolerance(item, observed_value)
                for item, observed_value in zip(items, observed_valid)
            ],
            dtype=float,
        )

    raise ValueError(f"Unknown observation uncertainty kind: {rule['kind']}")


def _clip_observation_deadband(obs_name, obs_low, obs_high):
    if _is_scf_uncertainty_key(obs_name):
        return (
            np.clip(obs_low, 0.0, 100.0),
            np.clip(obs_high, 0.0, 100.0),
        )
    return obs_low, obs_high


def apply_observation_uncertainty(
    obs_name,
    simulated,
    observed,
    rules,
):
    """Simulated values with a zero-penalty deadband around the observations.

    adjusted - observed = sign(diff) * max(|diff| - tolerance, 0). SCF is scored with column '1',
    the mean SCF over the snow_threshold_min values.
    """
    simulated = np.asarray(simulated, dtype=float)
    observed = np.asarray(observed, dtype=float)
    if len(simulated) != len(observed):
        raise ValueError(
            f"Length mismatch for '{obs_name}': simulated has {len(simulated)} value(s), "
            f"observed has {len(observed)} value(s)."
        )

    rule, matched_key = get_observation_uncertainty_rule(obs_name, rules)
    info = {
        "applied": False,
        "matched_key": matched_key,
        "count": 0,
        "zeroed_count": 0,
        "mean_tolerance": 0.0,
        "min_tolerance": 0.0,
        "label": "",
    }
    if rule is None:
        return simulated.copy(), info

    valid_mask = ~(np.isnan(simulated) | np.isnan(observed))
    if not valid_mask.any():
        raise ValueError(f"No valid simulated/observed pairs for '{obs_name}' uncertainty adjustment.")

    tolerances = _observation_uncertainty_tolerances(obs_name, observed, valid_mask, rule)
    if not np.all(np.isfinite(tolerances)) or np.any(tolerances < 0):
        raise ValueError(f"Invalid uncertainty tolerance computed for '{obs_name}'.")
    if np.all(tolerances == 0):
        info["count"] = int(valid_mask.sum())
        return simulated.copy(), info

    adjusted = simulated.copy()
    observed_valid = observed[valid_mask]
    obs_low = observed_valid - tolerances
    obs_high = observed_valid + tolerances
    obs_low, obs_high = _clip_observation_deadband(obs_name, obs_low, obs_high)
    simulated_valid = simulated[valid_mask]
    adjusted_residual = np.zeros_like(observed_valid, dtype=float)
    simulated_above = simulated_valid > obs_high
    simulated_below = simulated_valid < obs_low
    adjusted_residual[simulated_above] = simulated_valid[simulated_above] - obs_high[simulated_above]
    adjusted_residual[simulated_below] = simulated_valid[simulated_below] - obs_low[simulated_below]
    adjusted[valid_mask] = observed[valid_mask] + adjusted_residual

    info.update(
        {
            "applied": True,
            "count": int(valid_mask.sum()),
            "zeroed_count": int(np.sum(adjusted_residual == 0.0)),
            "mean_tolerance": float(np.mean(tolerances)) if len(tolerances) else 0.0,
            "min_tolerance": float(np.min(tolerances)) if len(tolerances) else 0.0,
            "label": str(rule.get("label", "")),
        }
    )
    return adjusted, info


def _read_aligned_observation_and_simulation_tss(obs_name, obs_tss_file, simu_tss_file):
    obs_df = _read_tss_frame(obs_tss_file)[["date", "value"]].rename(columns={"value": "observed"})
    simu_df = _read_tss_frame(simu_tss_file)[["date", "value"]].rename(columns={"value": "simulated"})

    if obs_df["date"].duplicated().any():
        raise ValueError(f"Observation TSS for '{obs_name}' has duplicated dates.")
    if simu_df["date"].duplicated().any():
        raise ValueError(f"Simulation TSS for '{obs_name}' has duplicated dates.")

    merged = obs_df.merge(simu_df, on="date", how="inner").sort_values("date")
    if len(merged) != len(obs_df) or len(merged) != len(simu_df):
        raise ValueError(
            f"Observation and simulation TSS dates do not match for '{obs_name}': "
            f"obs={len(obs_df)}, simu={len(simu_df)}, matched={len(merged)}."
        )
    return merged


def apply_observation_uncertainty_to_simu_tss(
    obs_tss_files,
    simu_tss_files,
    rules,
    output_folder,
):
    os.makedirs(output_folder, exist_ok=True)
    rules = rules or {}
    adjusted_files = dict(simu_tss_files)
    summaries = {}

    for obs_name, simu_tss_file in simu_tss_files.items():
        rule, _ = get_observation_uncertainty_rule(obs_name, rules)
        if rule is None:
            continue
        if obs_name not in obs_tss_files:
            raise ValueError(f"Missing observation TSS for '{obs_name}' uncertainty adjustment.")

        merged = _read_aligned_observation_and_simulation_tss(
            obs_name,
            obs_tss_files[obs_name],
            simu_tss_file,
        )
        adjusted_values, info = apply_observation_uncertainty(
            obs_name,
            merged["simulated"].to_numpy(dtype=float),
            merged["observed"].to_numpy(dtype=float),
            rules,
        )
        if not info.get("applied"):
            continue

        out_file = os.path.join(output_folder, f"M{obs_name}.tss")
        with open(out_file, "w") as f:
            for date, value in zip(merged["date"], adjusted_values):
                timestamp = pd.to_datetime(date)
                f.write(f"M{obs_name} {timestamp.strftime('%d/%m/%Y')} 00:00:00 {value:.7f}\n")

        adjusted_files[obs_name] = out_file
        summaries[obs_name] = info

    return adjusted_files, summaries


def _calculate_base_observation_weight(sheet, values, scale):
    count = int(values.shape[0])
    if count < 1:
        raise ValueError(
            f"No valid numeric 'value' entries found in sheet {sheet}."
        )

    variance = float(np.var(values)) if count > 1 else 0.0

    if _is_gmb_observation(sheet):
        # Period-mean annual rates: weight limited by an annual uncertainty floor.
        sample_variance = variance if np.isfinite(variance) and variance > 0 else 0.0
        effective_variance = max(sample_variance, GMB_OBSERVATION_SIGMA_FLOOR ** 2)
        effective_count = max(count, GMB_OBSERVATION_MIN_EFFECTIVE_COUNT)
        base_weight = float(np.sqrt(float(scale) / (effective_variance * effective_count)))
        detail = (
            f"count={count}, sample_variance={variance:.6g}, "
            f"effective_variance={effective_variance:.6g}, n_eff={effective_count}, "
            f"sigma_floor={GMB_OBSERVATION_SIGMA_FLOOR:g} m w.e. yr^-1, scale={scale}; "
            "GMB annual-rate uncertainty floor"
        )
        return base_weight, detail

    if count == 1:
        return SINGLE_VALUE_WEIGHT, "default single-value weight"

    if variance <= 0 or not np.isfinite(variance):
        raise ValueError(
            f"Variance is zero or invalid in sheet {sheet}, cannot calculate weight."
        )

    base_weight = float(np.sqrt(float(scale) / (variance * count)))
    return base_weight, f"count={count}, variance={variance:.6g}, scale={scale}"


def _observation_weight_multiplier(sheet, scf_count, sheets_to_process=None, winter_month_count=None):
    """Weak-constraint multiplier of an auxiliary group: (multiplier, explanation).

    winter_month_count: distinct calendar months of a WR/WBR sheet in its window (required there).
    """
    sheet_name = str(sheet).strip()

    # Single glaciers of a user GMB table (gmb1..gmbN) share 1/sqrt(N) and count as one GMB observation.
    if _is_gmb_observation(sheet_name):
        glaciers = [name for name in (sheets_to_process or {}) if re.fullmatch(r"gmb\d+", str(name).strip().lower())]
        if re.fullmatch(r"gmb\d+", sheet_name.lower()) and len(glaciers) > 1:
            return 1.0 / np.sqrt(len(glaciers)), f"GMB glacier group x 1/sqrt({len(glaciers)})"
        return 1.0, "GMB no extra scaling"

    if SCF_OBSERVATION_RE.fullmatch(sheet_name):
        normalized_count = max(1, int(scf_count))
        # N SCF elevation bands share 1/sqrt(N): together one auxiliary snow constraint.
        multiplier = SCF_OBSERVATION_WEIGHT_SCALE / np.sqrt(normalized_count)
        return (
            float(multiplier),
            f"SCF weak-constraint scale={SCF_OBSERVATION_WEIGHT_SCALE:g}/sqrt({normalized_count})",
        )

    if _is_winter_runoff_observation(sheet_name):
        # sqrt(n_months/12): a partial-year target (n_months distinct months of the sheet, e.g. 4 for
        # Nov-Feb); the overlap factor discounts WR years already inside the total-runoff window.
        if winter_month_count is None:
            raise ValueError(
                f"The weight of winter-runoff group '{sheet_name}' needs the number of winter months "
                "of its observation sheet (winter_month_count)."
            )
        months = int(winter_month_count)
        if not 1 <= months <= FULL_YEAR_MONTHS:
            raise ValueError(
                f"Winter-runoff group '{sheet_name}' has {months} distinct months; expected 1..{FULL_YEAR_MONTHS}."
            )
        month_multiplier = np.sqrt(months / FULL_YEAR_MONTHS)
        overlap_multiplier, overlap_detail = _winter_runoff_overlap_multiplier(
            sheet_name,
            sheets_to_process,
        )
        multiplier = month_multiplier * overlap_multiplier
        return (
            float(multiplier),
            f"winter runoff month scale=sqrt({months}/{FULL_YEAR_MONTHS}) "
            f"(distinct months of the sheet in its window); {overlap_detail}",
        )

    return 1.0, "primary target; no weak-constraint scaling"


def _print_weight_calculation(sheet, base_weight, multiplier, final_weight, detail):
    print(
        f"Calculated weight for sheet '{sheet}': base={base_weight:.6g}, "
        f"multiplier={multiplier:.6g}, final={final_weight:.6g} ({detail})"
    )


def _weight_frame_for_sheet(file_path, sheet, date_range):
    """Rows of one sheet with a valid value inside its window (the observations PEST sees)."""
    df = _read_excel(file_path, sheet_name=sheet)
    df, _ = _build_date_from_dataframe(df)
    filtered = _filter_observation_frame_for_selector(df, sheet, date_range)
    if filtered.empty:
        raise ValueError(f"No data in the specified date range {date_range!r} for sheet '{sheet}'.")
    filtered = filtered.copy()
    filtered["value"] = pd.to_numeric(filtered["value"], errors="coerce")
    return filtered[filtered["value"].notna()]


def _weight_values_for_sheet(file_path, sheet, date_range):
    """Valid numeric observation values of one sheet inside its selector window."""
    return _weight_frame_for_sheet(file_path, sheet, date_range)["value"]


def winter_month_count_of_frame(frame):
    """Distinct calendar months of the valid observations (the WR month factor sqrt(n/12))."""
    return int(pd.to_datetime(frame["date"]).dt.month.nunique())


def _is_recession_observation(name):
    return bool(RECESSION_OBSERVATION_RE.fullmatch(str(name).strip()))


def _calculate_recession_observation_weight(sheet, frame):
    """w = RECESSION_WEIGHT_SCALE / max(se, RECESSION_SE_FLOOR_FRACTION * |k_obs|).

    The sheet holds one row: value = mean winter recession coefficient k_obs [1/d], se = its standard error.
    """
    if len(frame) != 1:
        raise ValueError(f"Recession sheet '{sheet}' must have exactly one row in its window, got {len(frame)}.")
    columns = {str(c).strip().lower(): c for c in frame.columns}
    if "se" not in columns:
        raise ValueError(f"Recession sheet '{sheet}' has no 'se' column (standard error of k).")
    k_obs = float(frame["value"].iloc[0])
    se = float(pd.to_numeric(frame[columns["se"]], errors="coerce").iloc[0])
    if not (np.isfinite(k_obs) and k_obs > 0 and np.isfinite(se) and se >= 0):
        raise ValueError(f"Recession sheet '{sheet}' has an invalid k={k_obs!r} or se={se!r}.")
    sigma = max(se, RECESSION_SE_FLOOR_FRACTION * k_obs)
    weight = RECESSION_WEIGHT_SCALE / sigma
    detail = (
        f"k_obs={k_obs:.6g} 1/d, se={se:.6g}, sigma=max(se, {RECESSION_SE_FLOOR_FRACTION:g} x k_obs)={sigma:.6g}, "
        f"c={RECESSION_WEIGHT_SCALE:g}; recession weight c/sigma"
    )
    return float(weight), detail


def calculate_observation_weight(file_path, sheet, date_range, sheets_to_process, scale=1):
    """Default PEST weight of one observation group: (weight, explanation); ValueError when it cannot be computed."""
    frame = _weight_frame_for_sheet(file_path, sheet, date_range)
    if _is_recession_observation(sheet):
        base_weight, base_detail = _calculate_recession_observation_weight(sheet, frame)
        multiplier, multiplier_detail = 1.0, "no extra scaling (not a Smart Tune target)"
    else:
        base_weight, base_detail = _calculate_base_observation_weight(sheet, frame["value"], scale)
        multiplier, multiplier_detail = _observation_weight_multiplier(
            sheet,
            _count_scf_observations(sheets_to_process),
            sheets_to_process,
            winter_month_count=winter_month_count_of_frame(frame) if _is_winter_runoff_observation(sheet) else None,
        )
    # 6 significant digits: large rivers have weights far below 1e-6.
    weight = float(f"{float(base_weight * multiplier):.6g}")
    if not np.isfinite(weight) or weight <= 0:
        raise ValueError(
            f"Observation weight of sheet '{sheet}' is {weight!r} (base={base_weight:.6g}, "
            f"multiplier={multiplier:.6g}); check the observation values."
        )
    detail = f"{base_detail}; {multiplier_detail}"
    _print_weight_calculation(sheet, base_weight, multiplier, weight, detail)
    return weight, detail


def calculate_weights_by_sheet(file_path, sheets_to_process, scale=1):
    """{sheet: PEST weight} in the order of sheets_to_process; an unusable sheet raises ValueError.

    base = sqrt(scale / (variance * count)); GMB: sqrt(scale / (max(variance, 0.25^2) * max(count, 10)));
    a single-value non-GMB group: 0.2. Multipliers: gmb1..N 1/sqrt(N); scf1..N 0.7/sqrt(N);
    wr/wbr sqrt(n_months/12) * sqrt(WR_years/TR_years); runoff 1. rec<i>: c / max(se, 0.10 * k_obs).
    """
    scf_count = _count_scf_observations(sheets_to_process)
    print(
        "Default observation weight calculation: "
        f"GMB sigma_floor={GMB_OBSERVATION_SIGMA_FLOOR:g} m w.e. yr^-1, "
        f"n_eff_min={GMB_OBSERVATION_MIN_EFFECTIVE_COUNT}, no extra GMB scaling; "
        f"SCF x {SCF_OBSERVATION_WEIGHT_SCALE:g}/sqrt(n_scf_groups), "
        f"n_scf_groups={scf_count}; "
        f"WR/WBR x sqrt(n_winter_months/{FULL_YEAR_MONTHS}) x sqrt(WR_years/TR_years); "
        f"rec (winter recession k) = {RECESSION_WEIGHT_SCALE:g}/max(se, {RECESSION_SE_FLOOR_FRACTION:g} x k_obs); "
        "other runoff groups unchanged."
    )
    weights = {}
    for sheet, date_range in sheets_to_process.items():
        try:
            weights[sheet], _ = calculate_observation_weight(
                file_path, sheet, date_range, sheets_to_process, scale
            )
        except Exception as exc:
            raise ValueError(f"Cannot calculate the weight of observation sheet '{sheet}': {exc}") from exc
    return weights


def calculate_weights(file_path, sheets_to_process, scale=1):
    """List form of calculate_weights_by_sheet, in the order of sheets_to_process."""
    weights = calculate_weights_by_sheet(file_path, sheets_to_process, scale)
    return [weights[sheet] for sheet in sheets_to_process]

def extract_obs_data(file_path, observation_name_date, observation_weight, keep_nan=True):
    """Observations of the sheets in their windows (inclusive) with their weights: DataFrame date, value, weight.

    Windows: [start, end] as days, months ('2001-01') or years, or a list of period labels.
    Month and year values are dated on their first day. keep_nan=False drops empty values.
    """

    result_dates = []
    result_values = []
    result_weights = []

    for (obs_name, date_range), weight in zip(observation_name_date.items(), observation_weight):
        df = _read_excel(file_path, sheet_name=obs_name)
        try:
            # One `date` column: day, month (day 1), year (1 January) or period (first day).
            df, _ = _build_date_from_dataframe(df)

            filtered_df = _filter_observation_frame_for_selector(df, obs_name, date_range)

            # Remove NaN values if keep_nan is False
            if not keep_nan:
                before_drop = len(filtered_df)
                filtered_df = filtered_df.dropna(subset=['value'])
                removed_count = before_drop - len(filtered_df)
                if removed_count > 0:
                    print(
                        f"Warning: dropped {removed_count} empty observation rows in sheet "
                        f"{obs_name} before comparison."
                    )

            result_dates.extend(filtered_df['date'].tolist())
            result_values.extend(filtered_df['value'].tolist())
            result_weights.extend([weight] * len(filtered_df))

        except Exception as e:
            print(f"Error processing sheet {obs_name}: {str(e)}")
            raise

    if not result_values:
        raise ValueError("No data was extracted from the Excel file")

    # Final output schema is always: date, value, weight.
    result_df = pd.DataFrame({'date': result_dates, 'value': result_values, 'weight': result_weights})
    return result_df

def extract_obs_frame(file_path, obs_name, date_range, keep_nan=True):
    """Observations of one sheet inside its selector, in sheet order.

    Columns: date, value and, for period data, period. Unlike extract_obs_data the
    period label is kept, so observations can be paired with simulations by label
    (several GMB periods share a start date).
    """
    df = _read_observation_sheet(file_path, obs_name)
    df, precision = _build_date_from_dataframe(df)
    filtered_df = _filter_observation_frame_for_selector(df, obs_name, date_range)
    if not keep_nan:
        before_drop = len(filtered_df)
        filtered_df = filtered_df.dropna(subset=["value"])
        if before_drop > len(filtered_df):
            print(
                f"Warning: dropped {before_drop - len(filtered_df)} empty observation rows in sheet "
                f"{obs_name} before comparison."
            )
    columns = ["date", "value"] + (["period"] if "period" in filtered_df.columns else [])
    result = filtered_df[columns].reset_index(drop=True)
    result.attrs['temporal_precision'] = precision
    return result


def pair_observations_with_simulations(obs_frame, simu_frame, key, obs_name):
    """Pair observed and simulated values by `key` ('date' or 'period'), keeping observation order.

    Observation order matters: per-observation uncertainty lists (GMB err) follow the
    sheet order. Every observation needs exactly one simulated value; duplicates or
    missing keys raise ValueError instead of shifting values by position.
    """
    def normalized(frame, name):
        values = frame[key]
        values = pd.to_datetime(values) if key == "date" else values.astype(str).str.strip()
        duplicated = values[values.duplicated()]
        if len(duplicated):
            raise ValueError(f"{name} of '{obs_name}' has duplicate {key} value(s): "
                             f"{', '.join(str(v) for v in duplicated.unique()[:5])}")
        return values

    obs = pd.DataFrame({"_key": normalized(obs_frame, "Observation").to_numpy(),
                        "obs": pd.to_numeric(obs_frame["value"], errors="coerce").to_numpy(dtype=float)})
    sim = pd.DataFrame({"_key": normalized(simu_frame, "Simulation").to_numpy(),
                        "sim": pd.to_numeric(simu_frame["value"], errors="coerce").to_numpy(dtype=float)})
    merged = obs.merge(sim, on="_key", how="left", indicator=True, validate="one_to_one")
    missing = merged.loc[merged["_merge"] != "both", "_key"]
    if len(missing):
        raise ValueError(f"Simulation lacks {len(missing)} observation {key}(s) of '{obs_name}': "
                         f"{', '.join(str(v) for v in missing[:10])}")
    return merged.drop(columns="_merge").rename(columns={"_key": key})


def extract_simu_data(
    file_path,
    dates,
    returnvalue,
    months=None,
    target_precision_override=None,
    selector_kind=None,
    include_period=False,
):
    """Simulated values (DataFrame date, value) of column returnvalue at the selected dates.

    selector_kind: 'range' (inclusive [start, end]), 'explicit' (dates) or 'period' (labels);
    None infers it (Series/DatetimeIndex/array = explicit, period labels = period, else range).
    months: calendar months to keep (None = all).
    """
    if file_path.lower().endswith((".xlsx", ".xls")):
        df = _read_excel(file_path)
    else:
        df = pd.read_csv(file_path)
    if df.empty:
        raise ValueError(f"Simulation file has no data rows: {file_path}")
    # Date axis and precision of the simulation file (value columns value1, value2, ...).
    df, simu_precision = _build_date_from_dataframe(df, require_value=False)

    def _infer_target_precision(date_values):
        """Precision (year, month or day) of the given dates; empty or ambiguous input gives day (strictest check)."""
        date_series = pd.to_datetime(pd.Series(date_values)).dropna().drop_duplicates().sort_values()
        if date_series.empty:
            return "day"

        # Years as YYYY-01-01, months as YYYY-MM-01.
        if (date_series.dt.month.eq(1) & date_series.dt.day.eq(1)).all():
            if date_series.dt.year.nunique() == len(date_series):
                return "year"

        if date_series.dt.day.eq(1).all():
            ym_unique = date_series.dt.to_period("M").nunique()
            if ym_unique == len(date_series):
                return "month"

        return "day"

    def _infer_precision_from_date_selector(date_selector):
        """Precision (day, month or year) of a selector: [2001, 2006] year, ['2001-01', '2006-12'] month,
        ['2001-01-01', '2006-12-31'] day; an explicit date list by its dates."""
        if isinstance(date_selector, (list, tuple)) and len(date_selector) == 2:
            start_raw, end_raw = date_selector

            # Numeric year range: [2001, 2006]
            if isinstance(start_raw, (int, float)) and isinstance(end_raw, (int, float)):
                return "year"

            if isinstance(start_raw, str) and isinstance(end_raw, str):
                start_s, end_s = start_raw.strip(), end_raw.strip()
                if re.fullmatch(r"\d{4}", start_s) and re.fullmatch(r"\d{4}", end_s):
                    return "year"
                if re.fullmatch(r"\d{4}-\d{2}", start_s) and re.fullmatch(r"\d{4}-\d{2}", end_s):
                    return "month"
                if re.fullmatch(r"\d{4}_\d{2}", start_s) and re.fullmatch(r"\d{4}_\d{2}", end_s):
                    return "month"
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", start_s) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", end_s):
                    return "day"
                if re.fullmatch(r"\d{4}_\d{2}_\d{2}", start_s) and re.fullmatch(r"\d{4}_\d{2}_\d{2}", end_s):
                    return "day"

        # For explicit date sequences (e.g. obs_dates), infer from actual timestamps.
        return _infer_target_precision(date_selector)
    
    if selector_kind is None:
        if isinstance(dates, (pd.Series, pd.DatetimeIndex, np.ndarray)):
            selector_kind = "explicit"
        elif _is_period_selector(dates):
            selector_kind = "period"
        elif isinstance(dates, (list, tuple)) and len(dates) == 2:
            selector_kind = "range"
        else:
            selector_kind = "explicit"
    if selector_kind not in ("range", "explicit", "period"):
        raise ValueError(f"selector_kind must be 'range', 'explicit' or 'period', got {selector_kind!r}.")
    if selector_kind == "period":
        if not _is_period_selector(dates):
            raise ValueError(f"Invalid period selector: {dates!r}")
        if "period" not in df.columns:
            raise ValueError(
                f"Simulation file '{file_path}' has no 'period' column, but period selector was provided."
            )
        target_precision = target_precision_override or _period_selector_precision(dates)
        if target_precision != simu_precision:
            raise ValueError(
                f"Temporal resolution mismatch between selector ({target_precision}) "
                f"and simulation file ({simu_precision}) in {file_path}. "
                "Please make both resolutions identical before comparison."
            )
        selector = {str(x).strip() for x in dates}
        filtered_df = df[df["period"].astype(str).str.strip().isin(selector)]
        missing_periods = sorted(selector.difference(set(df["period"].astype(str).str.strip())))
        if missing_periods:
            preview = ", ".join(missing_periods[:10])
            raise ValueError(
                f"Simulation file '{file_path}' is missing {len(missing_periods)} requested period(s). "
                f"Missing periods (first up to 10): {preview}."
            )
    elif selector_kind == "range":
        if not (isinstance(dates, (list, tuple)) and len(dates) == 2):
            raise ValueError(f"A date range must be [start, end], got {dates!r}")
        target_precision = target_precision_override or _infer_precision_from_date_selector(dates)
        if target_precision != simu_precision:
            file_name = os.path.basename(file_path)
            suggestion = ""
            if target_precision == "month" and simu_precision == "day":
                suggestion = (
                    " Hint: use a monthly simulation file (for example '*_month.csv') "
                    f"instead of daily DTS (current: '{file_name}')."
                )
            elif target_precision == "year" and simu_precision in ("day", "month"):
                suggestion = (
                    " Hint: use a yearly simulation file (for example '*_year.csv') "
                    f"or switch observation selector to {simu_precision} precision."
                )
            elif target_precision == "day" and simu_precision in ("month", "year"):
                suggestion = (
                    " Hint: choose the daily simulation file (for example '*DTS.csv') "
                    "or change observation selector to monthly/yearly."
                )
            raise ValueError(
                f"Temporal resolution mismatch between observation selector ({target_precision}) "
                f"and simulation file ({simu_precision}) in {file_path}. "
                "Please make both resolutions identical before comparison."
                + suggestion
            )
        start_date, end_date = _parse_date_range(dates)
        # Inclusive range filter.
        filtered_df = df[(df['date'] >= start_date) & (df['date'] <= end_date)]
    else:
        # Explicit timestamps (e.g. the observation dates): exact matching, whatever the count.
        dates = pd.to_datetime(pd.Series(list(dates)))
        requested_dates = pd.DatetimeIndex(dates.dropna().drop_duplicates().sort_values())
        target_precision = target_precision_override or _infer_target_precision(dates)
        if target_precision != simu_precision:
            raise ValueError(
                f"Temporal resolution mismatch between observation dates ({target_precision}) "
                f"and simulation file ({simu_precision}) in {file_path}. "
                "Please make both resolutions identical before comparison."
            )
        # Exact timestamp matching when explicit dates are provided.
        filtered_df = df[df['date'].isin(requested_dates)]
        available_dates = pd.DatetimeIndex(filtered_df["date"].dropna().drop_duplicates().sort_values())
        missing_dates = requested_dates.difference(available_dates)
        if len(missing_dates) > 0:
            preview = ", ".join(d.strftime("%Y-%m-%d") for d in missing_dates[:10])
            raise ValueError(
                f"Simulation file '{file_path}' is missing {len(missing_dates)} requested timestamp(s). "
                f"Missing dates (first up to 10): {preview}."
            )

    # Filter by months if specified
    if months is not None:
        filtered_df = filtered_df[filtered_df['date'].dt.month.isin(months)]

    return_col = returnvalue.strip().lower()
    if return_col not in filtered_df.columns:
        raise ValueError(f"The column '{returnvalue}' is not in the DataFrame. Available columns: {filtered_df.columns.tolist()}")

    # Sort the filtered dataframe by date
    filtered_df = filtered_df.sort_values('date')

    # Standardized output schema expected by calibration workflows.
    result_columns = ['date', return_col]
    output_columns = ['date', 'value']
    if include_period and "period" in filtered_df.columns:
        result_columns.append("period")
        output_columns.append("period")
    result_df = filtered_df[result_columns].copy()
    result_df.columns = output_columns
    return result_df

def _require_unique_observation_dates(obs_name, date_range, obs_df):
    """Every TSS line needs its own date; periods are dated on their first day, so two periods may not share a start."""
    dates = pd.to_datetime(obs_df['date'])
    duplicated = sorted({d.strftime('%Y-%m-%d') for d in dates[dates.duplicated()]})
    if not duplicated:
        return
    if _is_period_selector(date_range):
        raise ValueError(
            f"Observation '{obs_name}': the periods {list(date_range)} share a start date "
            f"({', '.join(duplicated)}); each period is written to the TSS under its first day. "
            "Use periods that do not start in the same year (e.g. 2000-2005, 2005-2010, "
            "2010-2015 instead of 2000-2010 with 2000-2020) in observation_sheetname_date."
        )
    raise ValueError(
        f"Observation '{obs_name}' has duplicated dates in the selected window: "
        f"{', '.join(duplicated)}. Remove the duplicate rows from the observation sheet."
    )


def extract_and_save_obs_tss(obs_file, observation_sheetname_date, output_folder, remove_empty=True, prefix=''):
    """Write one TSS file per observation group (<prefix><name>.tss, lines "<site> dd/mm/YYYY 00:00:00 <value>").

    remove_empty: drop empty values, else write -999. Returns {name: path}.
    """
    os.makedirs(output_folder, exist_ok=True)
    
    tss_files = {}
    
    for obs_name, date_range in observation_sheetname_date.items():
        # Extract observation data
        obs_df = extract_obs_data(obs_file, {obs_name: date_range}, [1])
        
        if remove_empty:
            # Remove rows with empty values
            before_drop = len(obs_df)
            obs_df = obs_df.dropna(subset=['value'])
            removed_count = before_drop - len(obs_df)
            if removed_count > 0:
                print(
                    f"Warning: removed {removed_count} empty rows from observation "
                    f"'{obs_name}' while creating TSS."
                )
            if obs_df.empty:
                raise ValueError(
                    f"Observation '{obs_name}' has no valid values after removing empty rows. "
                    "Please fill values in the source sheet or adjust the date range."
                )
        else:
            # Fill empty values with -999
            obs_df['value'] = obs_df['value'].fillna(-999)

        _require_unique_observation_dates(obs_name, date_range, obs_df)

        # Create TSS content
        tss_content = ""
        for _, row in obs_df.iterrows():
            date = pd.to_datetime(row['date'])
            tss_content += f"{prefix}{obs_name} {date.strftime('%d/%m/%Y')} 00:00:00 {row['value']:.7f}\n"
        
        # Save one TSS file per observation name:
        # e.g., output_folder/TR1.tss or output_folder/fTR1.tss (when prefix='f').
        tss_file_path = os.path.join(output_folder, f"{prefix}{obs_name}.tss")
        with open(tss_file_path, 'w') as f:
            f.write(tss_content)
        
        # Remove the CSV of a previous run
        previous_csv = os.path.join(output_folder, f"{prefix}{obs_name}.csv")
        if os.path.exists(previous_csv):
            try:
                os.remove(previous_csv)
            except OSError as e:
                print(f"Error removing file {previous_csv}: {e}")
        
        tss_files[f"{prefix}{obs_name}"] = tss_file_path
    
    return tss_files


def _read_tss_frame(tss_file):
    df = pd.read_csv(
        tss_file,
        sep=r'\s+',
        header=None,
        names=['site', 'date', 'time', 'value'],
        dtype={'date': str},
    )
    df['date'] = pd.to_datetime(df['date'], format='%d/%m/%Y')
    return df


def _format_tsproc_file_path(tss_file, out_file):
    """Path of a series file relative to the TSPROC control file when inside its folder (TSPROC truncates long paths)."""
    tss_abs = os.path.abspath(str(tss_file))
    out_folder = os.path.dirname(os.path.abspath(str(out_file)))
    try:
        relative = os.path.relpath(tss_abs, out_folder)
    except ValueError:
        return str(tss_file).replace(os.sep, "/")

    if relative == "." or relative.startswith(".." + os.sep) or os.path.isabs(relative):
        return str(tss_file).replace(os.sep, "/")
    return relative.replace(os.sep, "/")


def _tsproc_import_block(file, site, start, end):
    """TSPROC GET_MUL_SERIES_SSF block: series site of file from start to end (dates dd/mm/yyyy)."""
    return f"""START GET_MUL_SERIES_SSF
  CONTEXT all
  FILE {file}
  SITE {site}
  NEW_SERIES_NAME {site}
  DATE_1 {start.strftime('%d/%m/%Y')}
  TIME_1 00:00:00
  DATE_2 {end.strftime('%d/%m/%Y')}
  TIME_2 00:00:00
END GET_MUL_SERIES_SSF

"""


def generate_tsprocpest(tss_files, fake_simu_tss_files, observation_sheetname_date, observation_weight, out_file):
    """Write tsprocpest.dat, the TSPROC input that builds pest.pst.

    fake_simu_tss_files: gap-free series derived from the observations ('f' prefix), the time base of the model series.
    """
    # Initialize the content with settings
    content = """START SETTINGS
  CONTEXT pest_input
  DATE_FORMAT dd/mm/yyyy
END SETTINGS

"""
    
    # Create a dictionary to map sheet names to weights.
    # Accept both list-like and dict-like input to avoid fragile positional mismatches.
    if isinstance(observation_weight, dict):
        weight_dict = observation_weight
    else:
        weight_dict = dict(zip(observation_sheetname_date.keys(), observation_weight))
    missing_weight_names = [
        obs_name for obs_name in observation_sheetname_date.keys()
        if obs_name not in weight_dict
    ]
    if missing_weight_names:
        raise ValueError(
            "Missing observation weights for: "
            + ", ".join(missing_weight_names)
            + ". Please verify [Calibration].observation_sheetname_date and calculated weights."
        )
    
    # Process each observation
    for obs_name, tss_file in tss_files.items():
        tsproc_tss_file = _format_tsproc_file_path(tss_file, out_file)
        # Read original TSS file
        df = _read_tss_frame(tss_file)
        
        # Extract first and last dates for original TSS
        start_date = pd.to_datetime(df['date'].iloc[0])
        end_date = pd.to_datetime(df['date'].iloc[-1])
        import_end_date = _tsproc_import_end_date(start_date, end_date)
        
        content += _tsproc_import_block(tsproc_tss_file, obs_name, start_date, import_end_date)
        # Add GET_MUL_SERIES_SSF block for fake-simu no-gap TSS if it exists.
        fake_simu_tss_file = fake_simu_tss_files.get(f"f{obs_name}")
        if fake_simu_tss_file:
            tsproc_fake_simu_tss_file = _format_tsproc_file_path(fake_simu_tss_file, out_file)
            # Read fake-simu (observation-derived) no-gap TSS file.
            fake_simu_df = _read_tss_frame(fake_simu_tss_file)
            
            # Extract first and last dates for fake-simu TSS
            fake_simu_start_date = pd.to_datetime(fake_simu_df['date'].iloc[0])
            fake_simu_end_date = pd.to_datetime(fake_simu_df['date'].iloc[-1])
            fake_simu_import_end_date = _tsproc_import_end_date(fake_simu_start_date, fake_simu_end_date)

            content += _tsproc_import_block(tsproc_fake_simu_tss_file, f"f{obs_name}", fake_simu_start_date,
                                            fake_simu_import_end_date)

        # Add NEW_TIME_BASE block
        content += f"""START NEW_TIME_BASE
  CONTEXT all
  SERIES_NAME f{obs_name}
  TB_SERIES_NAME {obs_name}
  NEW_SERIES_NAME S_{obs_name}
END NEW_TIME_BASE

"""

    # Add LIST_OUTPUT section
    content += """START LIST_OUTPUT
  CONTEXT all
  FILE SIMU.OUT
"""
    for obs_name in observation_sheetname_date.keys():
        content += f"  SERIES_NAME S_{obs_name}\n"
    content += "  SERIES_FORMAT short\nEND LIST_OUTPUT\n\n"

    # Add WRITE_PEST_FILES section
    content += """START WRITE_PEST_FILES
  CONTEXT pest_input
  NEW_PEST_CONTROL_FILE pest.pst
  AUTOMATIC_USER_INTERVENTION yes
  TEMPLATE_FILE standard_global.tpl
  MODEL_INPUT_FILE standard_global.cfg
  NEW_INSTRUCTION_FILE pest.ins
  PARAMETER_DATA_FILE  parameter.txt
  PARAMETER_GROUP_FILE group.txt 
  MODEL_COMMAND_LINE ./run_model-linux.sh

"""

    # Add observation series and weights
    for obs_name in observation_sheetname_date.keys():
        weight = weight_dict[obs_name]
        content += f"""  OBSERVATION_SERIES_NAME   {obs_name}
  MODEL_SERIES_NAME   S_{obs_name}
  SERIES_WEIGHTS_EQUATION {weight}

"""

    content += "END WRITE_PEST_FILES\n"

    # Write the content to the output file
    with open(out_file, 'w') as f:
        f.write(content)

    print(f"tsprocpest.dat file has been generated and saved to {out_file}")


# Observation family -> substring the paired simulation file name must contain.
_SIMUFILE_FAMILY_RULES = (
    (re.compile(r"^(tr|r)\d*$", re.IGNORECASE), ("qall",), "a QAllDTS* file"),
    (re.compile(r"^wbr\d*$", re.IGNORECASE), ("wbrdts",), "a WBRDTS* file"),
    (re.compile(r"^wr\d*$", re.IGNORECASE), ("wrdts",), "a WRDTS* file"),
    (re.compile(r"^gmb", re.IGNORECASE), ("gmb",), "a simu_GMB* file"),
    (re.compile(r"^scf\d*$", re.IGNORECASE), ("scf",), "an SCF_TSS* file"),
    (RECESSION_OBSERVATION_RE, ("simu_recession",), "simu_recession.csv"),
)


def pair_observations_with_simufiles(observation_sheetname_date, simufiles_to_compare):
    """[(obs_name, date_range, simufile, column)] from the two cfg lists.

    The lists are paired by position (that is the cfg contract), but each pair is
    checked by name: TR/R <-> QAllDTS*, WR <-> WRDTS*, WBR <-> WBRDTS*, gmb* <-> *GMB*,
    scf* <-> SCF*, rec<i> <-> simu_recession.csv. A mismatch (one list reordered or a sheet
    dropped) raises ValueError.
    """
    if len(simufiles_to_compare) != len(observation_sheetname_date):
        raise ValueError(
            "Length mismatch: simufiles_to_compare has {} item(s) but observation_sheetname_date has {}.".format(
                len(simufiles_to_compare), len(observation_sheetname_date)))
    pairs = []
    for (obs_name, date_range), item in zip(observation_sheetname_date.items(), simufiles_to_compare):
        simufile, returncolname = item
        base = os.path.basename(str(simufile)).lower()
        for pattern, tokens, label in _SIMUFILE_FAMILY_RULES:
            if pattern.match(str(obs_name).strip()):
                if not any(token in base for token in tokens):
                    raise ValueError(
                        f"Observation '{obs_name}' is paired with simulation file '{simufile}', "
                        f"expected {label}. observation_sheetname_date and simufiles_to_compare "
                        "must list the same groups in the same order."
                    )
                break
        pairs.append((obs_name, date_range, simufile, returncolname))
    return pairs


def extract_and_save_simu_tss(
    simufiles_to_compare,
    observation_sheetname_date,
    input_folder,
    output_folder,
    obs_file=None,
    remove_empty_obs=True,
):
    """Write one TSS file of simulated values per observation group (M<name>.tss); returns {name: path}.

    With obs_file the values are taken at the observation dates (remove_empty_obs drops empty observations first).
    """
    os.makedirs(output_folder, exist_ok=True)
    tss_files = {}
    
    obs_pairs = pair_observations_with_simufiles(observation_sheetname_date, simufiles_to_compare)

    for obs_name, date_range, simufile, returncolname in obs_pairs:
        # Determine intended precision from date selector format.
        if _is_period_selector(date_range):
            selector_precision = _period_selector_precision(date_range)
        elif isinstance(date_range, (list, tuple)) and len(date_range) == 2:
            start_raw = str(date_range[0]).strip().replace("_", "-")
            parts = [p for p in start_raw.split("-") if p != ""]
            if len(parts) == 1:
                selector_precision = "year"
            elif len(parts) == 2:
                selector_precision = "month"
            elif len(parts) == 3:
                selector_precision = "day"
            else:
                raise ValueError(f"Unsupported date selector format for '{obs_name}': {date_range}")
        else:
            selector_precision = None

        # Prefer obs-driven date selection when observation file is available.
        if obs_file:
            obs_df = extract_obs_data(obs_file, {obs_name: date_range}, [1])
            if remove_empty_obs:
                obs_df = obs_df.dropna(subset=["value"])
            if obs_df.empty:
                raise ValueError(
                    f"Observation '{obs_name}' has no valid dates after empty-value handling. "
                    "Cannot extract matching simulation timestamps."
                )
            if _is_period_selector(date_range):
                date_selector, selector_kind = list(date_range), "period"
            else:
                target_dates = pd.to_datetime(obs_df["date"]).dropna().drop_duplicates().sort_values()
                date_selector, selector_kind = pd.DatetimeIndex(target_dates), "explicit"
        else:
            if _is_period_selector(date_range):
                date_selector, selector_kind = list(date_range), "period"
            else:
                start_date, end_date = _parse_date_range(date_range)
                date_selector, selector_kind = [start_date, end_date], "range"

        # Extract simulation data
        simu_file_path = os.path.join(input_folder, simufile)
        simu_df = extract_simu_data(
            simu_file_path,
            date_selector,
            returncolname,
            target_precision_override=selector_precision,
            selector_kind=selector_kind,
        )
        
        # Create TSS content
        tss_content = ""
        for _, row in simu_df.iterrows():
            date = pd.to_datetime(row['date'])
            tss_content += f"M{obs_name} {date.strftime('%d/%m/%Y')} 00:00:00 {row['value']:.7f}\n"
        
        # Save TSS file
        tss_file_path = os.path.join(output_folder, f"M{obs_name}.tss")
        # remove the CSV of a previous run
        with contextlib.suppress(OSError):
            os.remove(os.path.join(output_folder, f"M{obs_name}.csv"))
        with open(tss_file_path, 'w') as f:
            f.write(tss_content)

        tss_files[obs_name] = tss_file_path
    
    return tss_files

def generate_tsprocmodel(obs_tss_files, simu_tss_files, observation_sheetname_date, out_file):
    """Write tsprocmodel.dat, the TSPROC input that writes SIMU.OUT from the simulated series."""
    content = """START SETTINGS
  CONTEXT pest_input
  DATE_FORMAT dd/mm/yyyy
END SETTINGS

"""
    
    def _read_tss_dates(tss_file):
        """
        Read a TSS file and return sorted unique timestamps from its date column.
        """
        df = pd.read_csv(
            tss_file,
            sep=r"\s+",
            header=None,
            names=["site", "date", "time", "value"],
            usecols=["date"],
            dtype={"date": str},
        )
        date_series = (
            pd.to_datetime(df["date"], format="%d/%m/%Y", errors="coerce")
            .dropna()
            .drop_duplicates()
            .sort_values()
        )
        if date_series.empty:
            raise ValueError(f"TSS file has no valid dates: {tss_file}")
        return pd.DatetimeIndex(date_series)

    for obs_name, date_range in observation_sheetname_date.items():
        obs_tss_file = obs_tss_files[obs_name]
        simu_tss_file = simu_tss_files[obs_name]
        tsproc_obs_tss_file = _format_tsproc_file_path(obs_tss_file, out_file)
        tsproc_simu_tss_file = _format_tsproc_file_path(simu_tss_file, out_file)
        
        obs_dates = _read_tss_dates(obs_tss_file)
        simu_dates = _read_tss_dates(simu_tss_file)
        if _is_period_selector(date_range):
            requested_start_date = pd.to_datetime(obs_dates.min())
            requested_end_date = pd.to_datetime(obs_dates.max())
        else:
            # Same parser as the observation extraction: accepts [2001, 2005],
            # ['2001_01_01', '2005_12_31'], '2001_01-2005_12' and ISO dates.
            requested_start_date, requested_end_date = _parse_date_range(date_range)

        obs_dates_in_window = obs_dates[(obs_dates >= requested_start_date) & (obs_dates <= requested_end_date)]
        if obs_dates_in_window.empty:
            raise ValueError(
                f"No observation dates remain in requested window for '{obs_name}': "
                f"[{requested_start_date.date()} - {requested_end_date.date()}]."
            )

        missing_in_simu = obs_dates_in_window.difference(simu_dates)
        if len(missing_in_simu) > 0:
            preview = ", ".join(d.strftime("%Y-%m-%d") for d in missing_in_simu[:10])
            raise ValueError(
                f"Simulation series for '{obs_name}' is missing {len(missing_in_simu)} observation date(s). "
                f"Missing dates (first up to 10): {preview}. "
                "Please ensure simulation output contains all observation timestamps."
            )

        # Keep start/end for TSPROC import window aligned to observation dates.
        obs_start_date = pd.to_datetime(obs_dates_in_window[0])
        obs_end_date = pd.to_datetime(obs_dates_in_window[-1])
        simu_start_date = pd.to_datetime(simu_dates[0])
        simu_end_date = pd.to_datetime(simu_dates[-1])

        start_date = max(requested_start_date, obs_start_date, simu_start_date)
        end_date = min(requested_end_date, obs_end_date, simu_end_date)

        if start_date > end_date:
            raise ValueError(
                f"No overlapping time span for '{obs_name}': "
                f"requested [{requested_start_date.date()} - {requested_end_date.date()}], "
                f"obs [{obs_start_date.date()} - {obs_end_date.date()}], "
                f"simu [{simu_start_date.date()} - {simu_end_date.date()}]."
            )
        import_end_date = _tsproc_import_end_date(start_date, end_date)

        content += _tsproc_import_block(tsproc_obs_tss_file, obs_name, start_date, import_end_date)
        content += _tsproc_import_block(tsproc_simu_tss_file, f"M{obs_name}", start_date, import_end_date)
        content += f"""START NEW_TIME_BASE
  CONTEXT all
  SERIES_NAME M{obs_name}
  TB_SERIES_NAME {obs_name}
  NEW_SERIES_NAME S_{obs_name}
END NEW_TIME_BASE

"""

    # Add LIST_OUTPUT section
    content += """START LIST_OUTPUT
  CONTEXT all
  FILE SIMU.OUT
"""
    for site in observation_sheetname_date.keys():
        content += f"  SERIES_NAME S_{site}\n"
    content += "  SERIES_FORMAT short\nEND LIST_OUTPUT"

    # Write the content to the output file
    with open(out_file, 'w') as f:
        f.write(content)

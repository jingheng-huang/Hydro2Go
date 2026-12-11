#!/usr/bin/env python3
"""Rank the parameter sets of a calibration report: best NSE per observation and likely best runs.

    python src/rank_calibration_runs.py <path> [--top 5] [--exclude SCF*] [--update-parameter]
    python src/rank_calibration_runs.py <path> --write-config [N | runID] [--output <cfg>]

--update-parameter writes the model-space values of a likely-best set to parameter.csv "initial"
in PEST space ((value - offset) / scale). --write-config writes Runmodel/standard_global.cfg with
the parameter values of a likely-best set or of one run, as the package launcher does.
"""

import argparse
import ast
import csv
import fnmatch
import importlib.util
import math
import re
import sys
import types
from pathlib import Path


_SCRIPT = Path(__file__).resolve()
# In the repository (src/) or in a result package (model/, next to Runmodel/, for the launcher's menu 4).
UTILITIES_DIR = _SCRIPT.parent / "Runmodel" / "utilities"
if not UTILITIES_DIR.is_dir():
    UTILITIES_DIR = _SCRIPT.parents[1] / "mother_template" / "sphymodel" / "utilities"
_UTILITY_MODULES = {}
# The package launcher writes calibrated values into a model cfg: next to this file in a result
# package, under website/ in the repository.
LAUNCHER_PATHS = (
    _SCRIPT.parent / "hydro2go.py",
    _SCRIPT.parents[1] / "website" / "package_templates" / "launcher" / "hydro2go.py",
)


def load_utility(name):
    """Import a model utility (smart_tune_defaults, smart_tune_weight) from this repository."""
    if name not in _UTILITY_MODULES:
        path = UTILITIES_DIR / "{}.py".format(name)
        if not path.is_file():
            raise ImportError("{} not found; rank_calibration_runs.py must stay in the Hydro2Go repository "
                              "(src/) next to mother_template/, or in a result package next to Runmodel/.".format(path))
        spec = importlib.util.spec_from_file_location("rank_calibration_runs_{}".format(name), path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _UTILITY_MODULES[name] = module
    return _UTILITY_MODULES[name]


def load_launcher():
    """The package launcher (hydro2go.py), executed from its source so no __pycache__ is written next to it."""
    if "launcher" not in _UTILITY_MODULES:
        path = next((path for path in LAUNCHER_PATHS if path.is_file()), None)
        if path is None:
            raise ImportError("hydro2go.py not found in: {}".format(", ".join(str(path) for path in LAUNCHER_PATHS)))
        module = types.ModuleType("rank_calibration_runs_launcher")
        module.__file__ = str(path)
        exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), module.__dict__)
        _UTILITY_MODULES["launcher"] = module
    return _UTILITY_MODULES["launcher"]


CALIBRATION_NAMES = load_utility("calibration_names")
DEFAULT_REPORT_NAME = CALIBRATION_NAMES.REPORT_FILE
CALIBRATION_DIR = CALIBRATION_NAMES.CALIBRATION_DIR
PARAMETER_NAME = "parameter.csv"
TPL_NAME = "standard_global.tpl"
MODEL_CFG_NAME = "standard_global.cfg"
MODEL_CFG_BACKUP_NAME = "standard_global.before_calibration.cfg"
WRITE_CONFIG_RE = re.compile(r"(run)?([1-9][0-9]*)", re.IGNORECASE)
TOP_N = 20
DEFAULT_PARAMETER_RELATIVE = Path("mother_template") / "sphymodel" / "fixed_csv" / "default_parameter.csv"
MISSING_PARAMETER_PRINT_LIMIT = 50
SIMPLE_USAGE = """Usage:
  python src/rank_calibration_runs.py <path>
  python src/rank_calibration_runs.py <path> --top 5 --exclude SCF*
  python src/rank_calibration_runs.py <path> --min-tr-nse 0.8 --max-gmb-mae 0.2
  python src/rank_calibration_runs.py <path> --update-parameter
  python src/rank_calibration_runs.py <path> --update-parameter --likely-best 2
  python src/rank_calibration_runs.py <path> --update-parameter --targetpath <path>
  python src/rank_calibration_runs.py <input_root> --update-parameter --targetpath <target_root>
  python src/rank_calibration_runs.py <path> --write-config
  python src/rank_calibration_runs.py <path> --write-config 2
  python src/rank_calibration_runs.py <path> --write-config run628 --output <cfg>

Update behavior:
  --update-parameter uses likely-best candidate #1 by default.
  --likely-best N selects another printed likely-best candidate.
  Threshold options screen rows first. If no candidate is found, screening is
  relaxed in this order: drop WR, drop GMB, drop SCF, keep TR only, then fall
  back to the original Likely Best ranking. WR is also dropped from the start
  when fewer than --min-wr-pass-share (default 0.25) of the sets that pass the
  TR, GMB and SCF thresholds reach the WR threshold (WR not calibrated).
  --targetpath may be a parameter.csv file, Run_calibration folder, Runmodel folder,
  or a root folder containing matching Runmodel folders.
  When both input and target are root folders, each report matches by relative
  folder first, then by the same subbasin folder name under --targetpath.
  Without --targetpath, the script updates parameter.csv found from the input path.

Model configuration:
  --write-config N writes Runmodel/standard_global.cfg with the parameter values of likely-best
  candidate N (default 1), --write-config runID those of the run RunRecordRow = ID. All other
  settings are kept. Output: Runmodel/standard_global_run<ID>.cfg, or --output (one report only);
  writing over standard_global.cfg keeps the previous file once as standard_global.before_calibration.cfg.
  Run it from Runmodel/ with: bash run_model-linux.sh standard_global_run<ID>.cfg"""

# Variables to ignore when ranking/printing. Names are case-insensitive and
# accept wildcards. Examples: ("TR3", "SCF*", "gmb_mean")
EXCLUDE_VARIABLES = ()

NSE_SUFFIX_RE = re.compile(r"^(?P<obs>.+)_NSE$", re.IGNORECASE)
# GMB / SCF report columns <obs>_raw_bias, <obs>_adjusted_bias (signed mean, sim - obs)
# and <obs>_raw_mae, <obs>_adjusted_mae (mean absolute error). Ranking and screening use
# <obs>_adjusted_mae; <obs>_adjusted_bias is printed for the direction of the misfit.
ERROR_SUFFIX_RE = re.compile(
    r"^(?P<obs>.+?)_(?P<kind>raw|adjusted)_(?P<stat>bias|mae)$",
    re.IGNORECASE,
)
# rec<i>_bias / rec<i>_z: winter recession coefficient k_sim - k_obs and its z-score.
# val_<metric>: the validation windows (outlet *_val_yrs) are reported only, never screened or ranked.
VALIDATION_COLUMN_PREFIX = "val_"
DIAGNOSTIC_COLUMN_RE = re.compile(r"^((rainc|snowc|glac|basec|icec)\d*|rec\d+_(bias|z)|val_.+)$", re.IGNORECASE)
# Report columns that are not model parameters: the run counter and the observation
# weights of the Smart Tune round. They must not enter parameter matching or the
# duplicate-parameter signature (RunRecordRow is unique per row, weights change per round).
NON_PARAMETER_COLUMN_RE = re.compile(r"^(RunRecordRow|Remark|.+_weight|.+_obs_uncertainty)$", re.IGNORECASE)
DDF_SOURCE_NAMES = {
    "ddfg",
    "ddfdg",
    "ddfs",
    "ddfsnow",
    "iceratio",
    "debratio",
}
GROUP_ORDER = (
    "TR_NSE_sum",
    "WR_NSE_sum",
    "GMB_mae_sum",
    "SCF_mae_sum",
)
HIGHER_IS_BETTER = {
    "TR_NSE_sum": True,
    "WR_NSE_sum": True,
    "GMB_mae_sum": False,
    "SCF_mae_sum": False,
}
GROUP_WEIGHTS = {
    "TR_NSE_sum": 1.0,
    "WR_NSE_sum": 1.0,
    "GMB_mae_sum": 1.0,
    "SCF_mae_sum": 1.0,
}
# Default screening (smart_tune_defaults.rank_screen_thresholds): NSE floors of TR / WR (two decimals),
# GMB adjusted MAE [m w.e. yr-1] after the deadband, SCF raw MAE [percentage points], and the minimum
# share of sets reaching the WR floor below which WR is dropped. MAE, as signed errors cancel.
DEFAULT_SCREEN_THRESHOLDS = dict(load_utility("smart_tune_defaults").rank_screen_thresholds())
# Not a per-row criterion: it decides whether the WR criterion is applied at all.
WR_PASS_SHARE_KEY = "min_wr_pass_share"
SCREEN_RELAXATION_STEPS = (
    ("Threshold Best", ()),
    ("Threshold Best (WR relaxed)", ("min_wr_nse",)),
    ("Threshold Best (WR/GMB relaxed)", ("min_wr_nse", "max_gmb_mae")),
    (
        "Threshold Best (WR/GMB/SCF relaxed)",
        ("min_wr_nse", "max_gmb_mae", "max_scf_raw_mae"),
    ),
    (
        "TR-only Best",
        (
            "min_wr_nse",
            "max_gmb_mae",
            "max_scf_raw_mae",
        ),
    ),
)
# A relaxed threshold also drops its group from the combined ranking: a basin that cannot
# reach the WR floor is ranked without WR at all. A threshold that was never active (None,
# e.g. GMB without a deadband) is not relaxed and keeps its group in the ranking.
RELAXED_THRESHOLD_GROUPS = {
    "min_wr_nse": "WR_NSE_sum",
    "max_gmb_mae": "GMB_mae_sum",
    "max_scf_raw_mae": "SCF_mae_sum",
}


def find_report_files(path):
    path = Path(path).expanduser().resolve()
    if path.is_file():
        return path.parent, [path]
    if not path.is_dir():
        raise FileNotFoundError("Path does not exist: {}".format(path))

    if path.name == CALIBRATION_DIR and (path.parent / DEFAULT_REPORT_NAME).is_file():
        return path.parent, [path.parent / DEFAULT_REPORT_NAME]

    direct = path / DEFAULT_REPORT_NAME
    if direct.is_file():
        return path, [direct]

    return path, sorted(path.rglob(DEFAULT_REPORT_NAME))


def natural_key(text):
    parts = re.split(r"(\d+)", text)
    return [int(part) if part.isdigit() else part.lower() for part in parts]


def parse_float(value):
    text = str(value).strip()
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    if not math.isfinite(number):
        return None
    return number


def parse_numeric_expression(value):
    text = str(value).strip()
    if not text:
        return None

    operators = {
        ast.Add: lambda left, right: left + right,
        ast.Sub: lambda left, right: left - right,
        ast.Mult: lambda left, right: left * right,
        ast.Div: lambda left, right: left / right,
        ast.Pow: lambda left, right: left**right,
        ast.USub: lambda item: -item,
        ast.UAdd: lambda item: item,
    }

    def evaluate(node):
        if isinstance(node, ast.Expression):
            return evaluate(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if hasattr(ast, "Num") and isinstance(node, ast.Num):
            return float(node.n)
        if isinstance(node, ast.BinOp) and type(node.op) in operators:
            right = evaluate(node.right)
            if isinstance(node.op, ast.Div) and right == 0:
                raise ZeroDivisionError
            return operators[type(node.op)](evaluate(node.left), right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in operators:
            return operators[type(node.op)](evaluate(node.operand))
        raise ValueError

    try:
        number = evaluate(ast.parse(text, mode="eval"))
    except (SyntaxError, ValueError, TypeError, ZeroDivisionError, OverflowError):
        return None
    if not math.isfinite(number):
        return None
    return number


def parse_report_number(value, allow_expression=False):
    number = parse_float(value)
    if number is not None:
        return number
    if allow_expression:
        return parse_numeric_expression(value)
    return None


def normalize_name(name):
    return re.sub(r"[^a-z0-9]+", "", str(name).lower())


def is_ddf_source_name(name):
    return normalize_name(name) in DDF_SOURCE_NAMES


def is_report_diagnostic_column(name):
    name = str(name).strip()
    return DIAGNOSTIC_COLUMN_RE.match(name) is not None or NON_PARAMETER_COLUMN_RE.match(name) is not None


def add_alias_pair(alias_map, left, right):
    left_key = normalize_name(left)
    right_key = normalize_name(right)
    if not left_key or not right_key:
        return
    alias_map.setdefault(left_key, set()).add(right_key)
    alias_map.setdefault(right_key, set()).add(left_key)


def default_parameter_alias_paths(parameter_csv=None):
    paths = []
    try:
        paths.append(Path(__file__).resolve().parents[1] / DEFAULT_PARAMETER_RELATIVE)
    except IndexError:
        pass
    paths.append(Path.cwd() / DEFAULT_PARAMETER_RELATIVE)
    if parameter_csv is not None:
        parameter_csv = Path(parameter_csv)
        for parent in parameter_csv.resolve().parents:
            paths.append(parent / DEFAULT_PARAMETER_RELATIVE)

    unique_paths = []
    seen_paths = set()
    for path in paths:
        path = path.resolve()
        if path in seen_paths:
            continue
        seen_paths.add(path)
        unique_paths.append(path)
    return unique_paths


def load_default_parameter_aliases(parameter_csv=None):
    alias_map = {}
    for path in default_parameter_alias_paths(parameter_csv):
        if not path.is_file():
            continue
        with path.open("r", newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames or "names" not in reader.fieldnames or "NAME" not in reader.fieldnames:
                continue
            for row in reader:
                add_alias_pair(alias_map, row.get("names", ""), row.get("NAME", ""))
    return alias_map


def candidate_tpl_paths(parameter_csv):
    parameter_csv = Path(parameter_csv).resolve()
    paths = [
        parameter_csv.with_name(TPL_NAME),
        parameter_csv.parent / TPL_NAME,
    ]
    if parameter_csv.parent.name == CALIBRATION_DIR:
        paths.append(parameter_csv.parent / TPL_NAME)

    unique_paths = []
    seen_paths = set()
    for path in paths:
        path = path.resolve()
        if path in seen_paths:
            continue
        seen_paths.add(path)
        unique_paths.append(path)
    return unique_paths


def load_tpl_aliases(parameter_csv):
    alias_map = {}
    assignment_re = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=")
    placeholder_re = re.compile(r"@+\s*([A-Za-z0-9_]+)\s*@+")

    for path in candidate_tpl_paths(parameter_csv):
        if not path.is_file():
            continue
        with path.open("r", encoding="utf-8-sig") as f:
            for line in f:
                if line.lstrip().startswith(("#", ";")):
                    continue
                assignment = assignment_re.match(line)
                if not assignment:
                    continue
                parameter_name = assignment.group(1)
                placeholders = placeholder_re.findall(line)
                if len(placeholders) != 1:
                    continue
                add_alias_pair(alias_map, parameter_name, placeholders[0])
    return alias_map


def merge_alias_maps(*alias_maps):
    merged = {}
    for alias_map in alias_maps:
        for key, values in alias_map.items():
            merged.setdefault(key, set()).update(values)
    return merged


def load_parameter_aliases(parameter_csv=None):
    return merge_alias_maps(
        load_default_parameter_aliases(parameter_csv),
        load_tpl_aliases(parameter_csv) if parameter_csv is not None else {},
    )


def report_parameter_aliases(name, alias_map=None):
    aliases = {normalize_name(name)}
    normalized = normalize_name(name)
    if alias_map and normalized in alias_map:
        aliases.update(alias_map[normalized])
    upper_name = str(name).upper()
    match = re.fullmatch(r"PF(\d+)", upper_name)
    if match:
        aliases.add(normalize_name("PCF{}".format(match.group(1))))
    match = re.fullmatch(r"T(\d+)", upper_name)
    if match:
        aliases.add(normalize_name("TEM{}".format(match.group(1))))
    return aliases


def collect_exclude_patterns(cli_excludes):
    patterns = []
    for value in list(EXCLUDE_VARIABLES) + list(cli_excludes or []):
        for item in str(value).split(","):
            item = item.strip()
            if item:
                patterns.append(item)
    return patterns


def is_excluded(obs_name, column_name, exclude_patterns):
    values = [obs_name.lower(), column_name.lower()]
    for pattern in exclude_patterns:
        lowered = pattern.lower()
        for value in values:
            if value == lowered or fnmatch.fnmatch(value, lowered):
                return True
    return False


def nse_group(obs_name):
    # Same total/winter spellings as calibration/post-processing; retain the
    # supported named-station form (TR_station, WR-station).
    if re.fullmatch(r'(?:tr|r)(?:\d*|[_-].+)', str(obs_name).strip(), re.IGNORECASE):
        return "TR"
    if re.fullmatch(r'(?:wr|wbr)(?:\d*|[_-].+)', str(obs_name).strip(), re.IGNORECASE):
        return "WR"
    return None


def error_group(obs_name):
    upper_obs = obs_name.upper()
    if "GMB" in upper_obs:
        return "GMB"
    if "SCF" in upper_obs:
        return "SCF"
    return None


def is_scf_name(obs_name):
    return error_group(obs_name) == "SCF"


def mean(values):
    values = list(values)
    if not values:
        return None
    return sum(values) / float(len(values))


def mean_abs(values):
    return mean(abs(value) for value in values)


def is_error_metric_column(column_name):
    """True for any GMB/SCF <obs>_{raw,adjusted}_{bias,mae} report column."""
    return ERROR_SUFFIX_RE.match(str(column_name).strip()) is not None


def is_validation_column(column_name):
    return str(column_name).strip().lower().startswith(VALIDATION_COLUMN_PREFIX)


def is_target_nse_column(column_name, exclude_patterns):
    if str(column_name).strip().lower().endswith('_raw_nse') or is_validation_column(column_name):
        return None
    match = NSE_SUFFIX_RE.match(column_name.strip())
    if not match:
        return None
    obs_name = match.group("obs").strip()
    if is_excluded(obs_name, column_name, exclude_patterns):
        return None
    if nse_group(obs_name):
        return obs_name
    return None


def is_target_error_column(column_name, exclude_patterns, stat="mae", kind="adjusted"):
    """Observation name of an <obs>_<kind>_<stat> GMB/SCF column, else None (val_ columns: None)."""
    if is_validation_column(column_name):
        return None
    match = ERROR_SUFFIX_RE.match(column_name.strip())
    if not match:
        return None
    if match.group("kind").lower() != kind or match.group("stat").lower() != stat:
        return None
    obs_name = match.group("obs").strip()
    if is_excluded(obs_name, column_name, exclude_patterns):
        return None
    if error_group(obs_name):
        return obs_name
    return None


def format_metric(value):
    if value is None:
        return "NA"
    return "{:.2f}".format(value)


def format_precise_metric(value):
    if value is None:
        return "NA"
    return "{:.6g}".format(value)


def print_table(headers, rows):
    if not rows:
        print("  None")
        return

    widths = []
    for index, header in enumerate(headers):
        max_width = len(str(header))
        for row in rows:
            max_width = max(max_width, len(str(row[index])))
        widths.append(max_width)

    def format_row(row):
        return "  " + " | ".join(str(value).ljust(widths[index]) for index, value in enumerate(row))

    print(format_row(headers))
    print("  " + "-+-".join("-" * width for width in widths))
    for row in rows:
        print(format_row(row))


def find_case_insensitive_field(fieldnames, target_name):
    target = target_name.lower()
    for fieldname in fieldnames:
        if fieldname.lower() == target:
            return fieldname
    return None


def read_report_metrics(report_file, exclude_patterns, allow_changes=(), check_model=True):
    """Metrics of every report row; check_model=False skips the model-identity check (result package)."""
    report_file = Path(report_file)
    if check_model:
        load_utility('model_identity').assert_current_model(report_file.parent, allow=allow_changes)
    best_nse = {}
    rows = []
    row_count = 0

    with report_file.open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise ValueError("CSV has no header: {}".format(report_file))
        fieldnames = reader.fieldnames

        nse_columns = []
        error_columns = []
        signed_columns = []
        raw_scf_columns = []
        bias_columns = {}
        for column in fieldnames:
            obs_name = is_target_nse_column(column, exclude_patterns)
            if obs_name:
                nse_columns.append((column, obs_name, nse_group(obs_name)))
                bias_columns[obs_name] = find_case_insensitive_field(
                    fieldnames,
                    "{}_Bias".format(obs_name),
                )
            error_obs_name = is_target_error_column(column, exclude_patterns)
            if error_obs_name:
                error_columns.append((column, error_obs_name, error_group(error_obs_name)))
            signed_obs_name = is_target_error_column(column, exclude_patterns, stat="bias")
            if signed_obs_name:
                signed_columns.append((column, signed_obs_name))
            raw_obs_name = is_target_error_column(column, exclude_patterns, kind="raw")
            if raw_obs_name and error_group(raw_obs_name) == "SCF":
                raw_scf_columns.append((column, raw_obs_name))
        # <gmb obs>_obs_uncertainty: the mean GMB deadband of the run (0 = a period has no deadband).
        deadband_columns = [(column, obs) for column, obs, group in error_columns if group == "GMB"]
        deadband_columns = [(find_case_insensitive_field(fieldnames, "{}_obs_uncertainty".format(obs)), obs)
                            for column, obs in deadband_columns]

        run_record_column = find_case_insensitive_field(fieldnames, RUN_RECORD_COLUMN)
        # <obs>_weight = 0 marks a group that is not calibrated (excluded_observation_groups, e.g. the
        # winter runoff of a regulated basin): it is left out of the screening and the ranking.
        weight_columns = {}
        for obs in [obs for _, obs, _ in nse_columns] + [obs for _, obs, _ in error_columns]:
            column = find_case_insensitive_field(fieldnames, "{}_weight".format(obs))
            if column:
                weight_columns[obs] = column
        schema_metrics = {'nse': tuple(obs for _, obs, _ in nse_columns),
                          'errors': tuple(obs for _, obs, _ in error_columns)}
        for row_number, row in enumerate(reader, start=2):
            row_count += 1
            parameter_values = {}
            nse_values = {}
            bias_values = {}
            error_values = {}
            signed_values = {}
            raw_scf_values = {}
            group_scores = {}
            nse_group_values = {}
            error_group_values = {}
            uncalibrated = {obs for obs, column in weight_columns.items()
                            if parse_report_number(row.get(column, "")) == 0}
            required_metrics = {kind: tuple(obs for obs in names if obs not in uncalibrated)
                                for kind, names in schema_metrics.items()}

            for error_column, error_obs_name, group in error_columns:
                if error_obs_name in uncalibrated:
                    continue
                error_value = parse_report_number(row.get(error_column, ""))
                if error_value is not None:
                    error_values[error_obs_name] = error_value
                    error_group_values.setdefault(group, []).append(abs(error_value))
            for signed_column, signed_obs_name in signed_columns:
                signed_value = parse_report_number(row.get(signed_column, ""))
                if signed_value is not None:
                    signed_values[signed_obs_name] = signed_value
            for raw_column, raw_obs_name in raw_scf_columns:
                raw_value = parse_report_number(row.get(raw_column, ""))
                if raw_value is not None:
                    raw_scf_values[raw_obs_name] = raw_value
            gmb_deadbands = {obs: parse_report_number(row.get(column, "")) if column else None
                             for column, obs in deadband_columns if obs not in uncalibrated}

            for column, raw_value in row.items():
                value = parse_report_number(raw_value, allow_expression=is_ddf_source_name(column))
                if value is None:
                    continue
                if any(
                    column == metric_column
                    for metric_column, _, _ in nse_columns + error_columns
                ):
                    continue
                if NSE_SUFFIX_RE.match(column.strip()) or column.lower().endswith("_bias") or is_error_metric_column(column):
                    continue
                if is_report_diagnostic_column(column):
                    continue
                parameter_values[column] = raw_value

            for column, obs_name, group in nse_columns:
                if obs_name in uncalibrated:
                    continue
                value = parse_report_number(row.get(column, ""))
                if value is None:
                    continue
                nse_values[obs_name] = value
                nse_group_values.setdefault(group, []).append(value)
                bias_column = bias_columns.get(obs_name)
                bias_values[obs_name] = parse_report_number(row.get(bias_column, ""))

            if nse_group_values.get("TR"):
                group_scores["TR_NSE_sum"] = sum(nse_group_values["TR"])
            if nse_group_values.get("WR"):
                group_scores["WR_NSE_sum"] = sum(nse_group_values["WR"])
            if error_group_values.get("GMB"):
                group_scores["GMB_mae_sum"] = sum(error_group_values["GMB"])
            if error_group_values.get("SCF"):
                group_scores["SCF_mae_sum"] = sum(error_group_values["SCF"])

            rows.append(
                {
                    "row": row_number,
                    "run_record": str(row.get(run_record_column, "") or "").strip() if run_record_column else "",
                    "nse": nse_values,
                    "bias": bias_values,
                    "errors": error_values,
                    "signed_errors": signed_values,
                    "scf_raw_mae": raw_scf_values,
                    "gmb_deadband": gmb_deadbands,
                    "parameters": parameter_values,
                    "group_scores": group_scores,
                    "required_metrics": required_metrics,
                }
            )

            if row_metrics_complete(rows[-1]):
                for column, obs_name, _ in nse_columns:
                    if obs_name not in nse_values:
                        continue
                    value = nse_values[obs_name]
                    previous = best_nse.get(obs_name)
                    if previous is None or value > previous["value"]:
                        best_nse[obs_name] = {
                            "value": value, "bias": bias_values[obs_name],
                            "errors": dict(error_values), "column": column,
                            "bias_column": bias_columns.get(obs_name), "row": row_number,
                        }

    return row_count, best_nse, rows


def row_metrics_complete(row):
    """Every enabled metric of the report schema is finite in this row (never relaxed)."""
    required = row.get('required_metrics')
    if required is None:
        required = {kind: tuple(row.get(kind, {})) for kind in ('nse', 'errors')}
    if not any(required.values()):
        return False
    for kind, names in required.items():
        values = row.get(kind, {})
        for name in names:
            try:
                if not math.isfinite(float(values[name])):
                    return False
            except (KeyError, TypeError, ValueError):
                return False
    return True


def rank_rows(rows, group_name):
    values = []
    for index, row in enumerate(rows):
        if group_name in row["group_scores"]:
            values.append((index, row["group_scores"][group_name]))

    if not values:
        return None

    reverse = HIGHER_IS_BETTER[group_name]
    values.sort(key=lambda item: item[1], reverse=reverse)
    ranks = {}
    previous_value = None
    current_rank = 0
    for position, (index, value) in enumerate(values, start=1):
        if previous_value is None or value != previous_value:
            current_rank = position
            previous_value = value
        ranks[index] = current_rank
    return ranks, len(values) + 1


def overall_candidates(rows, top_n, dropped_groups=()):
    """Combined ranking; `dropped_groups` (relaxed thresholds) take no part in it."""
    rows = [row for row in rows if row_metrics_complete(row)]
    active_groups = [group for group in GROUP_ORDER
                     if group not in dropped_groups and any(group in row["group_scores"] for row in rows)]
    group_ranks = {}
    worst_ranks = {}
    for group in active_groups:
        ranked = rank_rows(rows, group)
        if ranked is None:
            continue
        group_ranks[group], worst_ranks[group] = ranked

    candidates = []
    for index, row in enumerate(rows):
        if not group_ranks:
            continue
        ranks = {}
        for group in active_groups:
            ranks[group] = group_ranks[group].get(index, worst_ranks[group])
        weight_sum = sum(GROUP_WEIGHTS.get(group, 1.0) for group in ranks) or 1.0
        rank_sum = sum(ranks[group] * GROUP_WEIGHTS.get(group, 1.0) for group in ranks)
        candidates.append(
            {
                "row": row,
                "ranks": ranks,
                "rank_sum": rank_sum,
                "rank_mean": rank_sum / float(weight_sum),
            }
        )

    def tie_break(item, group):
        if group in dropped_groups:
            return 0
        default = -999999 if HIGHER_IS_BETTER[group] else 999999
        value = item["row"]["group_scores"].get(group, default)
        return -value if HIGHER_IS_BETTER[group] else value

    candidates.sort(
        key=lambda item: (item["rank_sum"], item["rank_mean"], *(tie_break(item, group) for group in GROUP_ORDER))
    )
    return candidates[:top_n], active_groups


def relative_folder(report_file, search_root):
    folder = Path(report_file).parent
    try:
        rel = folder.relative_to(search_root)
    except ValueError:
        rel = folder
    if str(rel) == ".":
        return folder.name
    return rel.as_posix()


RUN_RECORD_COLUMN = "RunRecordRow"
ROW_LEGEND = ("  RunRecordRow = the run number: the file prefix in Runmodel/calibration_simu_files/<Run_calibration>/ "
              "(<RunRecordRow>_QAllDTS.csv, <RunRecordRow>_parameters.cfg).\n"
              "  csv_line = the line of that run in calibration_run_report.csv, counting the header as line 1 "
              "(one more than RunRecordRow in a report that was never reset).")


def run_record_label(row):
    """RunRecordRow of a report row as text; '-' when the report has no such column or value."""
    return str(row.get("run_record", "") or "").strip() or "-"


def print_best_nse_table(best_nse):
    headers = ["obs", "NSE", "Bias"]
    rows = []
    for obs_name in sorted(best_nse, key=natural_key):
        item = best_nse[obs_name]
        rows.append(
            [
                obs_name,
                format_metric(item["value"]),
                format_metric(item["bias"]),
            ]
        )
    print("Best NSE by observation:")
    print_table(headers, rows)


def normalized_parameter_value(name, value):
    number = parse_report_number(value, allow_expression=is_ddf_source_name(name))
    if number is None:
        return str(value).strip()
    return "{:.12g}".format(number)


def parameter_signature(row):
    parameters = row.get("parameters", {})
    if not parameters:
        return (("__row__", row["row"]),)
    return tuple(
        sorted(
            (normalize_name(name), normalized_parameter_value(name, value))
            for name, value in parameters.items()
        )
    )


def row_quality_key(row):
    scores = row["group_scores"]
    return (
        0 if row_metrics_complete(row) else 1,
        -scores["TR_NSE_sum"] if "TR_NSE_sum" in scores else math.inf,
        -scores["WR_NSE_sum"] if "WR_NSE_sum" in scores else math.inf,
        scores.get("GMB_mae_sum", math.inf),
        scores.get("SCF_mae_sum", math.inf),
        row["row"],
    )


def deduplicate_rows_by_parameters(rows):
    best_by_signature = {}
    duplicate_count = 0

    for row in rows:
        signature = parameter_signature(row)
        existing = best_by_signature.get(signature)
        if existing is None:
            best_by_signature[signature] = row
            continue

        duplicate_count += 1
        if row_quality_key(row) < row_quality_key(existing):
            best_by_signature[signature] = row

    return sorted(best_by_signature.values(), key=lambda row: row["row"]), duplicate_count


def best_nse_from_rows(rows):
    best_nse = {}
    for row in rows:
        if not row_metrics_complete(row):
            continue
        for obs_name, value in row["nse"].items():
            old = best_nse.get(obs_name)
            if old is None or value > old["value"]:
                best_nse[obs_name] = {
                    "value": value,
                    "bias": row["bias"].get(obs_name),
                    "row": row["row"],
                }
    return best_nse


def screen_thresholds_from_args(args):
    thresholds = dict(DEFAULT_SCREEN_THRESHOLDS)
    if args.no_thresholds:
        return {key: None for key in thresholds}
    for key in thresholds:
        value = getattr(args, key, None)
        if value is not None:
            thresholds[key] = None if value == "none" else value
    return thresholds


def has_screen_thresholds(thresholds):
    return any(value is not None for key, value in thresholds.items() if key != WR_PASS_SHARE_KEY)


def format_share(value):
    return "{:.1f} %".format(100.0 * value)


def format_thresholds(thresholds):
    parts = []
    if thresholds.get("min_tr_nse") is not None:
        parts.append("TR_NSE >= {}".format(format_precise_metric(thresholds["min_tr_nse"])))
    if thresholds.get("min_wr_nse") is not None:
        parts.append("WR_NSE >= {}".format(format_precise_metric(thresholds["min_wr_nse"])))
    if thresholds.get("max_gmb_mae") is not None:
        parts.append("GMB_mae <= {}".format(format_precise_metric(thresholds["max_gmb_mae"])))
    if thresholds.get("max_scf_raw_mae") is not None:
        parts.append("SCF_raw_mae <= {} (every band)".format(format_precise_metric(thresholds["max_scf_raw_mae"])))
    return ", ".join(parts)


NSE_SCREEN_DECIMALS = 2


def row_passes_screen_thresholds(row, thresholds):
    if not row_metrics_complete(row):
        return False
    min_tr_nse = thresholds.get("min_tr_nse")
    min_wr_nse = thresholds.get("min_wr_nse")
    max_gmb_mae = thresholds.get("max_gmb_mae")
    max_scf_raw_mae = thresholds.get("max_scf_raw_mae")

    for obs_name, value in row["nse"].items():
        group = nse_group(obs_name)
        # NSE is judged at two decimals (rounded): 0.499 counts as 0.50.
        value = round(value, NSE_SCREEN_DECIMALS)
        if group == "TR" and min_tr_nse is not None and value < min_tr_nse:
            return False
        if group == "WR" and min_wr_nse is not None and value < min_wr_nse:
            return False

    for obs_name, value in row["errors"].items():
        group = error_group(obs_name)
        # A group without a deadband (own table with blank err) fits no set exactly: it only ranks.
        if (group == "GMB" and max_gmb_mae is not None and value > max_gmb_mae
                and row.get("gmb_deadband", {}).get(obs_name) != 0):
            return False

    if max_scf_raw_mae is not None:
        scf_groups = [obs for obs in row["errors"] if error_group(obs) == "SCF"]
        raw = row.get("scf_raw_mae", {})
        # A band without its raw MAE column cannot be checked: the run does not pass.
        if any(raw.get(obs) is None or raw[obs] > max_scf_raw_mae for obs in scf_groups):
            return False

    return True


def screen_rows_by_thresholds(rows, thresholds):
    if not has_screen_thresholds(thresholds):
        return [row for row in rows if row_metrics_complete(row)]
    return [row for row in rows if row_passes_screen_thresholds(row, thresholds)]


def relaxed_screen_thresholds(thresholds, disabled_keys):
    relaxed = dict(thresholds)
    for key in disabled_keys:
        if key in relaxed:
            relaxed[key] = None
    return relaxed


def threshold_config_key(thresholds):
    return tuple(sorted((key, thresholds.get(key)) for key in DEFAULT_SCREEN_THRESHOLDS))


def wr_pass_share(rows, thresholds):
    """Share of the sets passing every other criterion that also reach min_wr_nse; None when WR is off."""
    if thresholds.get("min_wr_nse") is None:
        return None
    with_wr = [row for row in rows if any(nse_group(obs) == "WR" for obs in row["nse"])]
    if not with_wr:
        return None
    base = screen_rows_by_thresholds(with_wr, relaxed_screen_thresholds(thresholds, ("min_wr_nse",)))
    passed = sum(row_passes_screen_thresholds(row, thresholds) for row in base)
    minimum = thresholds.get(WR_PASS_SHARE_KEY)
    share = passed / float(len(base)) if base else None
    return {
        "screened": len(base),
        "passed": passed,
        "share": share,
        "min_share": minimum,
        "relaxed": minimum is not None and share is not None and share < minimum,
    }


def wr_relaxation_reason(selection):
    """Why WR was not used for the selection: 'pass_share', 'no_set_passed', or '' (WR used / no WR)."""
    info = selection.get("wr_pass_share")
    if selection.get("thresholds", {}).get("min_wr_nse") is not None or info is None:
        return ""
    if info["relaxed"] and info["passed"]:
        return "pass_share"
    return "no_set_passed"


def wr_relaxation_text(selection):
    info = selection.get("wr_pass_share")
    if not info:
        return "WR used for screening and ranking: no WR objective"
    counts = "{}/{} sets passing TR/GMB/SCF reach WR ({})".format(
        info["passed"], info["screened"], "n/a" if info["share"] is None else format_share(info["share"]))
    reason = selection.get("wr_relaxed_reason", "")
    if reason == "pass_share":
        return ("WR used for screening and ranking: no, WR not calibrated (pass share below {}); {}"
                .format(format_share(info["min_share"]), counts))
    if reason == "no_set_passed":
        return "WR used for screening and ranking: no, no set passed the thresholds with WR; {}".format(counts)
    return "WR used for screening and ranking: yes; {}".format(counts)


def gmb_without_deadband(rows):
    """True when every GMB group of every row has a deadband of 0: GMB then only ranks the sets."""
    deadbands = [value for row in rows for obs, value in row.get("gmb_deadband", {}).items()
                 if obs in row["errors"]]
    return bool(deadbands) and all(value == 0 for value in deadbands)


def gmb_screen_text(selection):
    if selection.get("gmb_without_deadband"):
        return "GMB threshold screen: skipped, GMB deadband 0; GMB_mae_sum still ranks the sets"
    return ""


def select_candidates_with_threshold_relaxation(rows, thresholds, top_n):
    without_deadband = gmb_without_deadband(rows) and thresholds.get("max_gmb_mae") is not None
    if without_deadband:
        thresholds = relaxed_screen_thresholds(thresholds, ("max_gmb_mae",))
    selection = _select_candidates_with_threshold_relaxation(rows, thresholds, top_n)
    selection["wr_relaxed_reason"] = wr_relaxation_reason(selection)
    selection["gmb_without_deadband"] = without_deadband
    return selection


def _select_candidates_with_threshold_relaxation(rows, thresholds, top_n):
    if not has_screen_thresholds(thresholds):
        candidates, _ = overall_candidates(rows, top_n)
        return {
            "candidates": candidates,
            "title": "Likely Best",
            "matched_count": None,
            "thresholds": {key: None for key in DEFAULT_SCREEN_THRESHOLDS},
            "attempts": [],
            "wr_pass_share": None,
        }

    share = wr_pass_share(rows, thresholds)
    attempts = []
    seen_configs = set()
    for title, disabled_keys in SCREEN_RELAXATION_STEPS:
        active_thresholds = relaxed_screen_thresholds(thresholds, disabled_keys)
        if not has_screen_thresholds(active_thresholds):
            continue
        config_key = threshold_config_key(active_thresholds)
        if config_key in seen_configs:
            continue
        seen_configs.add(config_key)
        if share and share["relaxed"] and active_thresholds.get("min_wr_nse") is not None:
            # WR not calibrated: too few of the otherwise acceptable sets reach the WR floor.
            attempts.append({
                "title": title,
                "thresholds": active_thresholds,
                "matched_count": share["passed"],
                "candidate_count": 0,
                "note": "skipped: WR pass share {} < {}".format(format_share(share["share"]),
                                                               format_share(share["min_share"])),
            })
            continue

        screened_rows = screen_rows_by_thresholds(rows, active_thresholds)
        dropped = tuple(RELAXED_THRESHOLD_GROUPS[key] for key in disabled_keys
                        if key in RELAXED_THRESHOLD_GROUPS and thresholds.get(key) is not None)
        candidates, _ = overall_candidates(screened_rows, top_n, dropped)
        attempt = {
            "title": title,
            "thresholds": active_thresholds,
            "matched_count": len(screened_rows),
            "candidate_count": len(candidates),
        }
        attempts.append(attempt)
        if candidates:
            return {
                "candidates": candidates,
                "title": title,
                "matched_count": len(screened_rows),
                "thresholds": active_thresholds,
                "attempts": attempts,
                "wr_pass_share": share,
            }

    candidates, _ = overall_candidates(rows, top_n)
    attempts.append(
        {
            "title": "Likely Best",
            "thresholds": {key: None for key in DEFAULT_SCREEN_THRESHOLDS},
            "matched_count": 0,
            "candidate_count": len(candidates),
        }
    )
    return {
        "candidates": candidates,
        "title": "Likely Best",
        "matched_count": 0,
        "thresholds": {key: None for key in DEFAULT_SCREEN_THRESHOLDS},
        "attempts": attempts,
        "wr_pass_share": share,
    }


def min_error_rows(rows):
    """Rows with the smallest GMB adjusted MAE and the smallest mean SCF adjusted MAE."""
    best_gmb = None
    best_scf_mean = None

    for row in rows:
        if not row_metrics_complete(row):
            continue
        scf_values = []
        scf_signed = []
        signed = row.get("signed_errors", {})
        for obs_name, value in row["errors"].items():
            group = error_group(obs_name)
            if group == "GMB":
                item = {
                    "metric": "GMB_mae",
                    "row": row["row"],
                    "run_record": run_record_label(row),
                    "source": obs_name,
                    "mae": value,
                    "bias": signed.get(obs_name),
                }
                if best_gmb is None or item["mae"] < best_gmb["mae"]:
                    best_gmb = item
            elif group == "SCF":
                scf_values.append(value)
                if obs_name in signed:
                    scf_signed.append(signed[obs_name])

        scf_mae = mean(scf_values)
        if scf_mae is not None:
            item = {
                "metric": "SCF_mae_mean",
                "row": row["row"],
                "run_record": run_record_label(row),
                "source": "{} SCF columns".format(len(scf_values)),
                "mae": scf_mae,
                "bias": mean(scf_signed),
            }
            if best_scf_mean is None or item["mae"] < best_scf_mean["mae"]:
                best_scf_mean = item

    return [item for item in (best_gmb, best_scf_mean) if item is not None]


def print_min_error_table(rows):
    table_rows = []
    for item in min_error_rows(rows):
        table_rows.append(
            [
                item["metric"],
                item.get("run_record", "-"),
                item["row"],
                item["source"],
                format_precise_metric(item["mae"]),
                format_precise_metric(item["bias"]),
            ]
        )

    print("Minimum GMB/SCF adjusted mean absolute errors (bias = signed mean, sim - obs, of the same row):")
    print_table(["metric", RUN_RECORD_COLUMN, "csv_line", "source", "mae", "bias"], table_rows)


def candidate_metric_headers(candidates, printall):
    nse_names = set()
    error_names = set()
    for candidate in candidates:
        row = candidate["row"]
        nse_names.update(row["nse"].keys())
        error_names.update(row["errors"].keys())

    headers = ["candidate", RUN_RECORD_COLUMN, "csv_line"]
    for obs_name in sorted(nse_names, key=natural_key):
        headers.append("{}_NSE".format(obs_name))

    sorted_error_names = sorted(error_names, key=natural_key)
    for obs_name in sorted_error_names:
        if is_scf_name(obs_name) and not printall:
            continue
        headers.append("{}_mae".format(obs_name))
    if not printall and any(is_scf_name(obs_name) for obs_name in sorted_error_names):
        headers.append("SCF_mae_mean")
    return headers, sorted(nse_names, key=natural_key), sorted_error_names


def print_candidate_table(title, candidates, printall):
    headers, nse_names, error_names = candidate_metric_headers(candidates, printall)
    rows = []
    for candidate_number, candidate in enumerate(candidates, start=1):
        source_row = candidate["row"]
        row = [candidate_number, run_record_label(source_row), source_row["row"]]
        for obs_name in nse_names:
            row.append(format_metric(source_row["nse"].get(obs_name)))

        scf_values = []
        for obs_name in error_names:
            value = source_row["errors"].get(obs_name)
            if is_scf_name(obs_name) and not printall:
                if value is not None:
                    scf_values.append(value)
                continue
            row.append(format_metric(value))
        if not printall and any(is_scf_name(obs_name) for obs_name in error_names):
            row.append(format_metric(mean_abs(scf_values)))
        rows.append(row)

    print(title)
    print_table(headers, rows)
    print(ROW_LEGEND)


def parameter_csv_candidates(folder):
    folder = Path(folder)
    if folder.name == CALIBRATION_DIR:
        return [folder / PARAMETER_NAME]
    return [
        folder / CALIBRATION_DIR / PARAMETER_NAME,
        folder / PARAMETER_NAME,
    ]


def report_model_folder(report_file):
    folder = Path(report_file).parent
    if folder.name == CALIBRATION_DIR:
        return folder.parent
    return folder


def report_basin_folder_name(report_file):
    folder = report_model_folder(report_file)
    if folder.name == "Runmodel" and folder.parent.name:
        return folder.parent.name
    return folder.name


def unique_folders(folders):
    unique = []
    seen = set()
    for folder in folders:
        resolved = Path(folder).resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        unique.append(Path(folder))
    return unique


def matching_target_folder_groups(report_file, search_root, target_root):
    report_folder = report_model_folder(report_file)
    target_root = Path(target_root)
    exact_folders = []
    basin_folders = []
    broad_folders = []

    try:
        relative_report_folder = report_folder.relative_to(search_root)
    except ValueError:
        relative_report_folder = None

    if relative_report_folder and str(relative_report_folder) != ".":
        exact_folders.append(target_root / relative_report_folder)

    basin_name = report_basin_folder_name(report_file)
    if basin_name:
        basin_folders.append(target_root / basin_name / report_folder.name)
        basin_folders.append(target_root / basin_name)
        if target_root.name == basin_name:
            basin_folders.append(target_root / report_folder.name)
            basin_folders.append(target_root)

        if target_root.is_dir():
            for basin_folder in target_root.rglob(basin_name):
                if basin_folder.is_dir():
                    basin_folders.append(basin_folder / report_folder.name)
                    basin_folders.append(basin_folder)

    basin_folders.append(target_root / report_folder.name)
    if target_root.is_dir():
        broad_folders.extend(path for path in target_root.rglob(report_folder.name) if path.is_dir())

    return [
        unique_folders(exact_folders),
        unique_folders(basin_folders),
        unique_folders(broad_folders),
    ]


def first_existing_path(paths):
    for path in paths:
        if path.is_file():
            return path
    return None


def unique_existing_paths(paths):
    existing = []
    seen = set()
    for path in paths:
        if not path.is_file():
            continue
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        existing.append(path)
    return existing


def resolve_parameter_csv_path(path, report_file=None, search_root=None):
    path = Path(path).expanduser().resolve()
    if not path.is_dir():
        return path

    direct_candidates = parameter_csv_candidates(path)
    direct_match = first_existing_path(direct_candidates)

    matched_candidates = []
    if report_file is not None and search_root is not None:
        for folder_group in matching_target_folder_groups(report_file, search_root, path):
            group_candidates = []
            for folder in folder_group:
                group_candidates.extend(parameter_csv_candidates(folder))
            matched_candidates.extend(group_candidates)

            matched = unique_existing_paths(group_candidates)
            if len(matched) == 1:
                return matched[0]
            if len(matched) > 1:
                raise ValueError(
                    "Multiple matching parameter.csv files under --targetpath for {}: {}. "
                    "Use a more specific --targetpath.".format(
                        report_basin_folder_name(report_file),
                        ", ".join(str(path) for path in matched),
                    )
                )

    if direct_match:
        return direct_match
    if matched_candidates:
        return matched_candidates[0]
    return direct_candidates[0]


def locate_parameter_csv(report_file, search_root, targetpath=None):
    if targetpath:
        return resolve_parameter_csv_path(targetpath, report_file, search_root)

    report_file = Path(report_file)
    candidates = [
        report_file.parent / CALIBRATION_DIR / PARAMETER_NAME,
        report_file.parent / PARAMETER_NAME,
    ]
    if report_file.parent.name == CALIBRATION_DIR:
        candidates.insert(0, report_file.parent / PARAMETER_NAME)

    for path in candidates:
        if path.is_file():
            return path
    return candidates[0]


def report_parameter_lookup(parameter_values, alias_map=None):
    exact_lookup = {}
    alias_lookup = {}
    for name, value in parameter_values.items():
        exact_lookup.setdefault(normalize_name(name), (name, value))
        for alias in report_parameter_aliases(name, alias_map):
            alias_lookup.setdefault(alias, (name, value))
    return {
        "exact": exact_lookup,
        "alias": alias_lookup,
    }


def ordered_unique(items):
    unique = []
    seen = set()
    for item in items:
        if not item or item in seen:
            continue
        seen.add(item)
        unique.append(item)
    return unique


def row_parameter_alias_candidates(row, alias_map=None):
    names = []
    for column in ("names", "NAME"):
        if column in row and row[column]:
            names.append(row[column])

    direct_aliases = ordered_unique(normalize_name(name) for name in names)
    aliases = list(direct_aliases)
    if alias_map:
        for alias in direct_aliases:
            aliases.extend(sorted(alias_map.get(alias, set())))
    return ordered_unique(aliases)


def find_report_parameter_match(alias_candidates, lookup):
    for alias in alias_candidates:
        if alias in lookup["exact"]:
            return lookup["exact"][alias]
    for alias in alias_candidates:
        if alias in lookup["alias"]:
            return lookup["alias"][alias]
    return None


def exact_numeric_report_value(parameter_values, names):
    wanted = {normalize_name(name) for name in names}
    for name, value in parameter_values.items():
        if normalize_name(name) not in wanted:
            continue
        number = parse_report_number(value, allow_expression=is_ddf_source_name(name))
        if number is not None:
            return name, number
    return None


def format_derived_parameter_value(value):
    return "{:.12g}".format(value)


def derived_ratio_parameter(row_aliases):
    """PEST parameters whose report value is derived from other report columns."""
    for name in ("ice_ratio", "deb_ratio"):
        if normalize_name(name) in row_aliases:
            return name
    return None


def derive_ratio_parameter_value(parameter_values, parameter_name):
    if parameter_name == "ice_ratio":
        direct = exact_numeric_report_value(parameter_values, ("ICE_RATIO", "ice_ratio"))
        if direct is not None:
            report_name, value = direct
            return report_name, format_derived_parameter_value(value)

        ddfg = exact_numeric_report_value(parameter_values, ("DDFG", "ddfg"))
        ddfs = exact_numeric_report_value(parameter_values, ("DDFS", "DDF_SNOW", "ddf_snow"))
        if ddfg is not None and ddfs is not None and ddfs[1] != 0:
            return (
                "{}/{}".format(ddfg[0], ddfs[0]),
                format_derived_parameter_value(ddfg[1] / ddfs[1]),
            )

    if parameter_name == "deb_ratio":
        direct = exact_numeric_report_value(parameter_values, ("DEB_RATIO", "deb_ratio"))
        if direct is not None:
            report_name, value = direct
            return report_name, format_derived_parameter_value(value)

        ddfdg = exact_numeric_report_value(parameter_values, ("DDFDG", "ddfdg"))
        ddfg = exact_numeric_report_value(parameter_values, ("DDFG", "ddfg"))
        if ddfdg is not None and ddfg is not None and ddfg[1] != 0:
            return (
                "{}/{}".format(ddfdg[0], ddfg[0]),
                format_derived_parameter_value(ddfdg[1] / ddfg[1]),
            )

    return None


def format_aliases(aliases):
    return ", ".join(sorted(aliases))


def append_parameter_map(parameter_map, label, aliases, status, report_name="", value=""):
    parameter_map.append(
        {
            "parameter": label,
            "aliases": format_aliases(aliases),
            "status": status,
            "report": report_name,
            "value": value,
        }
    )


def print_parameter_map(parameter_map, missing_only=False):
    rows = []
    for item in parameter_map:
        if missing_only and item["status"] != "missing":
            continue
        rows.append(
            [
                item["parameter"],
                item["status"],
                item["report"],
                item["value"],
                item["aliases"],
            ]
        )
    if not rows:
        return
    title = "Missing parameter map" if missing_only else "Parameter map"
    print(title)
    print_table(["parameter", "status", "report column", "value", "aliases tried"], rows)


def print_derived_parameters(parameter_map):
    rows = []
    for item in parameter_map:
        if item["status"] != "derived":
            continue
        rows.append([item["parameter"], item["value"], item["report"]])
    if not rows:
        return
    print("  derived parameter values:")
    for parameter, value, source in rows:
        print("    {} = {}  ({})".format(parameter, value, source))


def is_adjustable_row(row):
    return str(row.get("PARTRANS", "")).strip().lower() not in ("fixed", "tied")


def report_to_pest_initial(row, label, model_value):
    """(raw, clamped) PEST-space initial (value - offset) / scale of a model-space report value."""
    tune = load_utility("smart_tune_weight")
    scale = tune.to_float(row.get("scale"))
    offset = tune.to_float(row.get("offset"))
    scale = scale if math.isfinite(scale) and scale != 0 else 1.0
    offset = offset if math.isfinite(offset) else 0.0
    raw = (model_value - offset) / scale
    if not math.isfinite(raw):
        raise ValueError("{}: report value {} gives a non-finite PEST value".format(label, model_value))
    if "log" in str(row.get("PARTRANS", "")).lower() and raw <= 0:
        raise ValueError(
            "{}: report value {} is PEST value {:.12g} (= (value - {}) / {}), which is <= 0 for a "
            "log-transformed parameter.".format(label, model_value, raw, offset, scale))
    return raw, tune.model_value_to_pest_initial(row, model_value)


def update_parameter_csv(parameter_csv, candidate, dry_run=False):
    """Write a candidate's parameter values into parameter.csv "initial" (PEST space, clamped to bounds)."""
    parameter_csv = Path(parameter_csv)
    if not parameter_csv.is_file():
        raise FileNotFoundError("parameter.csv not found: {}".format(parameter_csv))

    with parameter_csv.open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames or []
        rows = list(reader)

    required = {"initial"}
    missing = required.difference(set(fieldnames))
    if missing:
        raise ValueError("parameter.csv missing column(s): {}".format(", ".join(sorted(missing))))

    alias_map = load_parameter_aliases(parameter_csv)
    lookup = report_parameter_lookup(candidate["row"]["parameters"], alias_map)
    changed = []
    missing_in_report = []
    parameter_map = []
    clamped = []
    errors = []

    for row in rows:
        aliases = row_parameter_alias_candidates(row, alias_map)
        label = row.get("NAME") or row.get("names") or ""

        ratio_parameter = derived_ratio_parameter(aliases)
        if ratio_parameter:
            match = derive_ratio_parameter_value(candidate["row"]["parameters"], ratio_parameter)
            status = "derived"
        else:
            match = find_report_parameter_match(aliases, lookup)
            status = "matched"
        if match is None:
            missing_in_report.append(label)
            append_parameter_map(parameter_map, label, aliases, "missing")
            continue

        report_name, value = match
        model_value = parse_report_number(value, allow_expression=True)
        if model_value is None:
            errors.append("{}: report column {} has no numeric value ({!r})".format(label, report_name, value))
            continue
        try:
            raw, initial = report_to_pest_initial(row, label, model_value)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        if not math.isclose(raw, initial, rel_tol=1e-12, abs_tol=1e-15):
            clamped.append((label, raw, initial, row.get("low", ""), row.get("up", "")))
        new_value = "{:.12g}".format(initial)
        append_parameter_map(parameter_map, label, aliases, status, report_name,
                             "{} -> initial {}".format(value, new_value))
        old_value = row.get("initial", "")
        old_number = parse_float(old_value)
        if old_number is None or not math.isclose(old_number, initial, rel_tol=1e-12, abs_tol=0.0):
            row["initial"] = new_value
            changed.append((label, old_value, new_value, "{} = {}".format(report_name, value)))

    missing_adjustable = [row.get("NAME") or row.get("names") or "" for row in rows
                          if is_adjustable_row(row) and (row.get("NAME") or row.get("names") or "") in missing_in_report]
    if missing_adjustable:
        errors.append("adjustable parameter(s) not found in report row {}: {}".format(
            candidate["row"]["row"], ", ".join(missing_adjustable)))
    if errors:
        raise ValueError("parameter.csv {} not updated: {}".format(parameter_csv, "; ".join(errors)))

    if not dry_run and changed:
        with parameter_csv.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

    return changed, missing_in_report, parameter_map, clamped


def maybe_update_parameter(
    report_file,
    search_root,
    candidates,
    candidate_index,
    candidate_table_name,
    parameter_targetpath,
    print_missing_parameters,
    print_full_parameter_map,
    dry_run,
):
    """Update parameter.csv from one candidate; returns False when the update failed."""
    if not candidates:
        print("Parameter update skipped: no likely-best candidates.")
        return True
    if candidate_index < 1 or candidate_index > len(candidates):
        print(
            "Parameter update skipped: candidate {} is outside available 1-{}.".format(
                candidate_index,
                len(candidates),
            )
        )
        return True

    candidate = candidates[candidate_index - 1]
    parameter_csv = locate_parameter_csv(report_file, search_root, parameter_targetpath)
    try:
        changed, missing_in_report, parameter_map, clamped = update_parameter_csv(
            parameter_csv,
            candidate,
            dry_run=dry_run,
        )
    except (ValueError, FileNotFoundError) as exc:
        print("Parameter update FAILED (nothing written): {}".format(exc))
        return False

    print("Parameter update{}:".format(" (dry run)" if dry_run else ""))
    print("  parameter.csv: {}".format(parameter_csv))
    print("  source candidate: #{} in {}".format(candidate_index, candidate_table_name))
    print("  {} initial values: {}".format("would update" if dry_run else "updated", len(changed)))
    if changed:
        for label, old_value, new_value, report_name in changed[:20]:
            print("    {}: {} -> {}  ({})".format(label, old_value, new_value, report_name))
        if len(changed) > 20:
            print("    ... {} more".format(len(changed) - 20))
    print_derived_parameters(parameter_map)
    if clamped:
        print("  WARNING: {} value(s) outside the parameter.csv bounds were clamped:".format(len(clamped)))
        for label, raw, initial, low, up in clamped:
            print("    {}: PEST value {:.12g} outside [{}, {}] -> {:.12g}".format(label, raw, low, up, initial))
    if missing_in_report:
        print("  fixed/tied parameter rows without report value (kept): {}".format(len(missing_in_report)))
        if not print_missing_parameters and not print_full_parameter_map:
            preview = ", ".join(missing_in_report[:MISSING_PARAMETER_PRINT_LIMIT])
            if preview:
                print("  missing parameter rows: {}".format(preview))
            if len(missing_in_report) > MISSING_PARAMETER_PRINT_LIMIT:
                print("  ... {} more missing rows".format(len(missing_in_report) - MISSING_PARAMETER_PRINT_LIMIT))
            print("  use --print-missing-parameters to show aliases tried for missing rows")

    if print_full_parameter_map:
        print_parameter_map(parameter_map, missing_only=False)
    elif print_missing_parameters:
        print_parameter_map(parameter_map, missing_only=True)
    return True


def parse_write_config(text):
    """('rank', N) or ('run', RunRecordRow) of a --write-config value (N or runID)."""
    match = WRITE_CONFIG_RE.fullmatch(str(text).strip())
    if not match:
        raise argparse.ArgumentTypeError("expected a rank N (1 = likely best) or run<RunRecordRow>, e.g. 2 or run628")
    return ("run" if match.group(1) else "rank", int(match.group(2)))


def write_calibrated_config(report_file, run_record, output=None, dry_run=False):
    """Runmodel/standard_global.cfg with the parameter values of report row RunRecordRow = run_record.

    The values come from standard_global.tpl filled with the row (smart_tune_weight.render_report_row_config)
    and are written by the launcher's settings_with_calibrated. Returns (target path, [(option, old, new)]).
    """
    report_file = Path(report_file)
    runmodel = report_file.parent
    base = runmodel / MODEL_CFG_NAME
    calibration_dir = runmodel / CALIBRATION_DIR
    template = calibration_dir / TPL_NAME
    for path in (base, template):
        if not path.is_file():
            raise FileNotFoundError("Missing {}".format(path))
    with report_file.open("r", newline="", encoding="utf-8-sig") as handle:
        rows = [row for row in csv.DictReader(handle)
                if str(row.get(RUN_RECORD_COLUMN) or "").strip() == str(run_record)]
    if len(rows) != 1:
        raise ValueError("{} has {} rows for run {}, not one.".format(report_file.name, len(rows), run_record))
    tune = load_utility("smart_tune_weight")
    launcher = load_launcher()
    try:
        source = tune.render_report_row_config(calibration_dir, rows[0])
        text, changes = launcher.settings_with_calibrated(base.read_text(encoding="utf-8"), source, template)
    except (tune.SmartTuneError, launcher.LauncherError) as exc:
        raise ValueError(str(exc)) from exc
    target = Path(output) if output else runmodel / "standard_global_run{}.cfg".format(run_record)
    if not dry_run:
        backup = runmodel / MODEL_CFG_BACKUP_NAME
        if target.resolve() == base.resolve() and not backup.exists():
            backup.write_bytes(base.read_bytes())
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return target, changes


def maybe_write_config(report_file, candidates, candidate_table_name, choice, output, dry_run):
    """--write-config for one report; returns False when nothing could be written."""
    kind, number = choice
    if kind == "rank":
        if number > len(candidates):
            print("Model configuration FAILED: candidate {} is outside the {} printed {} candidates "
                  "(raise --top).".format(number, len(candidates), candidate_table_name))
            return False
        run_record = str(candidates[number - 1]["row"].get("run_record") or "").strip()
        if not run_record:
            print("Model configuration FAILED: candidate {} has no RunRecordRow.".format(number))
            return False
        origin = "candidate #{} in {}".format(number, candidate_table_name)
    else:
        run_record = str(number)
        origin = "run {}".format(number)
    try:
        target, changes = write_calibrated_config(report_file, run_record, output, dry_run)
    except (ValueError, FileNotFoundError, ImportError) as exc:
        print("Model configuration FAILED (nothing written): {}".format(exc))
        return False
    print("Model configuration{}:".format(" (dry run)" if dry_run else ""))
    print("  source: {}, RunRecordRow {}".format(origin, run_record))
    print("  {}: {}".format("would write" if dry_run else "written", target))
    width = max([len(name) for name, _, _ in changes] or [0])
    for name, old, new in changes:
        print("    {:<{}}  {}  ->  {}".format(name, width, old, new))
    print("  {} value(s) differ from {}; all other settings are kept.".format(len(changes), MODEL_CFG_NAME))
    if not dry_run and target.parent.resolve() == report_file.parent.resolve():
        print("  Run it in {}: bash run_model-linux.sh {}".format(target.parent, target.name))
    return True


def print_report(
    report_file,
    search_root,
    exclude_patterns,
    top_n,
    printall,
    update_parameter,
    parameter_targetpath,
    candidate_index,
    print_missing_parameters,
    print_full_parameter_map,
    dry_run,
    screen_thresholds,
    write_config=None,
    output=None,
):
    row_count, _, rows = read_report_metrics(report_file, exclude_patterns)
    rows, duplicate_count = deduplicate_rows_by_parameters(rows)
    best_nse = best_nse_from_rows(rows)
    threshold_enabled = has_screen_thresholds(screen_thresholds)
    threshold_matched_count = None
    candidate_title = "Likely Best"
    folder_label = relative_folder(report_file, search_root)

    print("=" * 72)
    print("Folder: {}".format(folder_label))
    print("File: {}".format(report_file))
    print("Rows: {}".format(row_count))
    if duplicate_count:
        print("Duplicate parameter rows removed: {}".format(duplicate_count))
    if exclude_patterns:
        print("Excluded: {}".format(", ".join(exclude_patterns)))

    if not best_nse:
        print("No TR/WR/WBR *_NSE columns with valid values found.")
    else:
        print_best_nse_table(best_nse)

    print_min_error_table(rows)

    if threshold_enabled:
        selection = select_candidates_with_threshold_relaxation(rows, screen_thresholds, top_n)
        candidates = selection["candidates"]
        candidate_title = selection["title"]
        threshold_matched_count = selection["matched_count"]
        print("Threshold screening fallback:")
        for attempt in selection["attempts"]:
            thresholds_label = format_thresholds(attempt["thresholds"]) or "none"
            print(
                "  {}: {}/{} rows, {} candidates; {}{}".format(
                    attempt["title"],
                    attempt["matched_count"],
                    len(rows),
                    attempt["candidate_count"],
                    thresholds_label,
                    " ({})".format(attempt["note"]) if attempt.get("note") else "",
                )
            )
        print("  {}".format(wr_relaxation_text(selection)))
        if gmb_screen_text(selection):
            print("  {}".format(gmb_screen_text(selection)))
    else:
        candidates, _ = overall_candidates(rows, top_n)

    update_ok = True
    if not candidates:
        print("No overall candidates found.")
    else:
        print_candidate_table(candidate_title, candidates, printall)
    if update_parameter and candidates:
        update_ok = maybe_update_parameter(
            report_file,
            search_root,
            candidates,
            candidate_index,
            candidate_title,
            parameter_targetpath,
            print_missing_parameters,
            print_full_parameter_map,
            dry_run,
        )
    if write_config:
        update_ok = maybe_write_config(report_file, candidates, candidate_title, write_config,
                                       output, dry_run) and update_ok
    return {
        "file": str(report_file),
        "folder": folder_label,
        "threshold_enabled": threshold_enabled,
        "threshold_matched_count": threshold_matched_count,
        "deduped_rows": len(rows),
        "candidate_title": candidate_title,
        "candidate_count": len(candidates),
        "update_failed": not update_ok,
    }


def print_threshold_summary(report_summaries, screen_thresholds):
    if not has_screen_thresholds(screen_thresholds):
        return

    matched = []
    unmatched = []
    for item in report_summaries:
        if not item or not item.get("threshold_enabled"):
            continue
        row = [
            item["folder"],
            "{}/{}".format(item["threshold_matched_count"], item["deduped_rows"]),
            item["candidate_title"],
            item["file"],
        ]
        if item["threshold_matched_count"]:
            matched.append(row)
        else:
            unmatched.append(row)

    print("=" * 72)
    print("Threshold Summary")
    print("Threshold screening: {}".format(format_thresholds(screen_thresholds)))
    print("Files with threshold matches:")
    print_table(["folder", "matched rows", "ranking used", "file"], matched)
    print("Files without threshold matches:")
    print_table(["folder", "matched rows", "ranking used", "file"], unmatched)


class _UsageOnErrorParser(argparse.ArgumentParser):
    """argparse parser that prints the examples (SIMPLE_USAGE) before an argument error."""

    def error(self, message):
        print(SIMPLE_USAGE, file=sys.stderr)
        print(file=sys.stderr)
        super().error(message)


def build_parser():
    parser = _UsageOnErrorParser(
        description="Print per-observation best NSE and likely overall-best PEST runs.",
        epilog=SIMPLE_USAGE,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "path",
        help="A calibration_run_report.csv file, a Runmodel folder, or a folder containing many Runmodel folders.",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="Variable to ignore, supports comma-separated names and wildcards. Example: --exclude SCF* --exclude TR3",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=TOP_N,
        help="Number of likely-best candidate rows to print.",
    )
    parser.add_argument(
        "--printall",
        action="store_true",
        help="Print every SCF adjusted MAE column. Default prints SCF_mae_mean only.",
    )
    parser.add_argument(
        "--min-tr-nse",
        type=float,
        default=None,
        help="Screen rows before ranking: require every TR *_NSE value to be at least this value "
        "(default {} = Smart Tune TR floor).".format(DEFAULT_SCREEN_THRESHOLDS["min_tr_nse"]),
    )
    parser.add_argument(
        "--min-wr-nse",
        type=float,
        default=None,
        help="Screen rows before ranking: require every WR/WBR *_NSE value to be at least this value "
        "(default {} = Smart Tune WR floor).".format(DEFAULT_SCREEN_THRESHOLDS["min_wr_nse"]),
    )
    parser.add_argument(
        "--max-gmb-mae",
        type=float,
        default=None,
        help="Screen rows before ranking: require every GMB adjusted MAE (mean absolute error after "
        "the err deadband, m w.e./yr) to be at most this value (default {}: every period inside its "
        "deadband, for Hugonnet obs +/- 2.58 err, the 99 %% interval).".format(DEFAULT_SCREEN_THRESHOLDS["max_gmb_mae"]),
    )
    parser.add_argument(
        "--max-scf-raw-mae",
        type=float,
        default=None,
        help="Screen rows before ranking: the raw monthly mean absolute error (before the SCF deadband, "
        "percentage points) of every scf* band must be at most this value "
        "(default {}).".format(DEFAULT_SCREEN_THRESHOLDS["max_scf_raw_mae"]),
    )
    parser.add_argument(
        "--min-wr-pass-share",
        type=lambda text: "none" if text.strip().lower() == "none" else float(text),
        default=None,
        help="WR counts as not calibrated (dropped from screening and ranking) when fewer than this "
        "share of the sets passing the TR, GMB and SCF thresholds reach --min-wr-nse; none disables "
        "the rule (default {}).".format(DEFAULT_SCREEN_THRESHOLDS[WR_PASS_SHARE_KEY]),
    )
    parser.add_argument(
        "--no-thresholds",
        action="store_true",
        help="Disable threshold screening even when DEFAULT_SCREEN_THRESHOLDS is set in the script.",
    )
    parser.add_argument(
        "--update-parameter",
        action="store_true",
        help="Update target parameter.csv initial values from a likely-best candidate.",
    )
    parser.add_argument(
        "--likely-best",
        "--candidate",
        dest="candidate",
        type=int,
        default=1,
        metavar="N",
        help="Likely Best candidate number used by --update-parameter. Default: 1.",
    )
    parser.add_argument(
        "--targetpath",
        "--parameter-csv",
        dest="targetpath",
        default=None,
        metavar="PATH",
        help=(
            "Optional update target: parameter.csv file, Run_calibration folder, Runmodel folder, "
            "or a root folder containing matching Runmodel folders. "
            "Default: find parameter.csv from the input path."
        ),
    )
    parser.add_argument(
        "--write-config",
        nargs="?",
        const="1",
        type=parse_write_config,
        metavar="N|runID",
        help="Write Runmodel/standard_global.cfg with the parameter values of likely-best candidate N "
        "(default 1) or of run RunRecordRow = ID (e.g. run628) to Runmodel/standard_global_run<ID>.cfg.",
    )
    parser.add_argument(
        "--output",
        default=None,
        metavar="CFG",
        help="File written by --write-config (one report only).",
    )
    parser.add_argument(
        "--print-missing-parameters",
        action="store_true",
        help="Print parameter.csv rows that do not map to any report parameter column.",
    )
    parser.add_argument(
        "--print-parameter-map",
        action="store_true",
        help="Print the full parameter.csv row to report column mapping used by --update-parameter.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show the parameter.csv or --write-config changes without writing.",
    )
    return parser


def main(argv=None):
    # The usage text is printed by --help and after an argument error, not on every run.
    args = build_parser().parse_args(argv)
    exclude_patterns = collect_exclude_patterns(args.exclude)
    screen_thresholds = screen_thresholds_from_args(args)
    search_root, report_files = find_report_files(args.path)
    if not report_files:
        print("No {} found under: {}".format(DEFAULT_REPORT_NAME, Path(args.path).resolve()))
        return 1
    if args.output and (not args.write_config or len(report_files) > 1):
        print("--output needs --write-config and a single report ({} found).".format(len(report_files)))
        return 2

    report_summaries = []
    for report_file in report_files:
        report_summaries.append(
            print_report(
                report_file,
                search_root,
                exclude_patterns,
                args.top,
                args.printall,
                args.update_parameter,
                args.targetpath,
                args.candidate,
                args.print_missing_parameters,
                args.print_parameter_map,
                args.dry_run,
                screen_thresholds,
                args.write_config,
                args.output,
            )
        )
    print_threshold_summary(report_summaries, screen_thresholds)
    failed = [item["file"] for item in report_summaries if item and item.get("update_failed")]
    if failed:
        print("Parameter update or model configuration failed for: {}".format(", ".join(failed)))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

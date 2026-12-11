#!/usr/bin/env python3
"""Checks of a Run_calibration folder before PEST++ starts (run_calibration-*: preflight).

Format repairs are applied and printed as FIXED: the simulation years are widened to
cover the observations (checked against the forcing NetCDF time axis), obstss and
tsprocpest.dat are regenerated, missing or zero weights of calibrated groups are
recalculated and exact duplicate parameter rows are dropped. Anything that changes the
meaning of the calibration (low > up, low == up, a log parameter with low <= 0, a
calibrated pg*/tlapse without the matching downscale flag, calculate_components_period
outside the output years, simulation years outside the forcing) is an ERROR.
"""

import argparse
import ast
import csv
import datetime as _dt
import math
import re
import sys
import time
from pathlib import Path

ENCODINGS = ("utf-8", "utf-8-sig", "cp1252")
OBSERVATION_KEY = "observation_sheetname_date"
SIMUFILES_KEY = "simufiles_to_compare"
COMPONENT_PERIOD_KEY = "calculate_components_period"
GRADIENT_DOWNSCALE_FLAG_KEY = "gradient_downscale_flag"
TEMPERATURE_DOWNSCALE_FLAG_KEY = "temperature_downscale_flag"
YEAR_RE = re.compile(r"(?<!\d)((?:18|19|20|21)\d{2})(?!\d)")
PEST_PARAM_RE = re.compile(r"@([^@\r\n]+)@")
PG_PARAMETER_RE = re.compile(r"^pg\d+$", re.IGNORECASE)
TLAPSE_PARAMETER_NAME = "tlapse"
GRADIENT_FLAG_RE = re.compile(
    r"^(?P<indent>\s*)"
    r"(?P<key>gradient_downscale_flag)"
    r"(?P<separator>\s*=\s*)"
    r"(?P<value>[^#\r\n]*)"
    r"(?P<suffix>\s*(?:#.*)?)$",
    re.IGNORECASE,
)
TEMPERATURE_FLAG_RE = re.compile(
    r"^(?P<indent>\s*)"
    r"(?P<key>temperature_downscale_flag)"
    r"(?P<separator>\s*=\s*)"
    r"(?P<value>[^#\r\n]*)"
    r"(?P<suffix>\s*(?:#.*)?)$",
    re.IGNORECASE,
)
YEAR_KEY_PAIRS = (("startyear", "endyear"),)
SPINUP_KEY = "spinupyears"
SMART_TUNE_STATE_FILE = "smart_tune_state.json"
def load_calibration_module():
    """utilities/calibration.py, the one implementation of the observation weights."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import calibration
    return calibration


class RuntimeCheckSummary:
    def __init__(self):
        self.changed = []
        self.unchanged = []
        self.warnings = []
        self.errors = []

    @property
    def ok(self):
        return len(self.errors) == 0

    def add_changed(self, message):
        self.changed.append(message)

    def add_unchanged(self, message):
        self.unchanged.append(message)

    def add_error(self, message):
        self.errors.append(message)

    def add_warning(self, message):
        """A repair the user must know about (printed separately and logged)."""
        self.warnings.append(message)

    def changed_count(self):
        return len(self.changed)


def print_banner(title):
    line = "=" * 84
    print(line)
    print("== {}".format(title))
    print(line)


def read_text(path):
    data = Path(path).read_bytes()
    for encoding in ENCODINGS:
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise UnicodeDecodeError("utf-8", data, 0, min(1, len(data)), "cannot decode file")


def split_line_ending(line):
    if line.endswith("\r\n"):
        return line[:-2], "\r\n"
    if line.endswith("\n"):
        return line[:-1], "\n"
    if line.endswith("\r"):
        return line[:-1], "\r"
    return line, ""


def assignment_pattern(key, value_pattern=r".*"):
    return re.compile(
        r"^(?P<prefix>\s*{}\s*=\s*)".format(re.escape(key))
        + r"(?P<value>{})".format(value_pattern)
        + r"(?P<suffix>.*)$",
        re.IGNORECASE,
    )


def has_assignment(text, key):
    return bool(re.search(r"^\s*{}\s*=".format(re.escape(key)), text, re.IGNORECASE | re.MULTILINE))


def parse_assignment_literal(text, key):
    lines = text.splitlines()
    start_re = re.compile(r"^\s*{}\s*=\s*(?P<value>.*)$".format(re.escape(key)), re.IGNORECASE)

    for start_index, line in enumerate(lines):
        match = start_re.match(line)
        if not match:
            continue

        value_lines = [match.group("value")]
        for next_index in range(start_index, len(lines)):
            candidate = "\n".join(value_lines).strip()
            try:
                return ast.literal_eval(candidate)
            except (SyntaxError, ValueError):
                if next_index + 1 >= len(lines):
                    raise
                value_lines.append(lines[next_index + 1])

    raise KeyError(key)


def parse_excluded_observation_groups(tpl_text):
    """Lower-case set of [Calibration] excluded_observation_groups (weight 0, not calibrated)."""
    try:
        excluded_raw = parse_assignment_string(tpl_text, "excluded_observation_groups") or "[]"
    except KeyError:
        excluded_raw = "[]"
    excluded = ast.literal_eval(excluded_raw)
    if not isinstance(excluded, (list, tuple)) or not all(isinstance(x, str) for x in excluded):
        raise ValueError("excluded_observation_groups must be a list of observation names")
    return {name.lower() for name in excluded}


# Same levels as utilities/post_processing.SAVE_SIMU_LEVELS.
SAVE_SIMU_LEVELS = ("no", "compact", "full")


def check_save_simu_level(tpl_text, summary):
    """[Calibration] calibration_save_simu must be no, compact or full before PEST starts (every model
    run reads it after its simulation)."""
    try:
        raw = parse_assignment_string(tpl_text, "calibration_save_simu")
    except KeyError:
        raw = "no"  # template default
    level = re.split(r"\s[#;]", " " + str(raw))[0].strip().lower() or "no"
    if level not in SAVE_SIMU_LEVELS:
        summary.add_error("standard_global.tpl: calibration_save_simu must be no, compact or full, got {!r}".format(raw))
    else:
        summary.add_unchanged("calibration_save_simu = {}".format(level))


def apply_observation_exclusions(tpl_text, observation, weights):
    excluded = parse_excluded_observation_groups(tpl_text)
    weights = [0.0 if name.lower() in excluded else weight for name, weight in zip(observation, weights)]
    return weights


def parse_assignment_string(text, key):
    pattern = assignment_pattern(key)
    for line in text.splitlines():
        body, _ = split_line_ending(line)
        match = pattern.match(body)
        if not match:
            continue
        raw_value = match.group("value").strip()
        try:
            value = ast.literal_eval(raw_value)
            return str(value)
        except Exception:
            return raw_value
    raise KeyError(key)


def iter_years(value):
    if isinstance(value, dict):
        for child in value.values():
            for year in iter_years(child):
                yield year
    elif isinstance(value, (list, tuple, set)):
        for child in value:
            for year in iter_years(child):
                yield year
    elif isinstance(value, bool):
        return
    elif isinstance(value, int):
        if 1800 <= value <= 2199:
            yield value
    elif isinstance(value, float):
        int_value = int(value)
        if value == int_value and 1800 <= int_value <= 2199:
            yield int_value
    elif isinstance(value, str):
        for match in YEAR_RE.finditer(value):
            yield int(match.group(1))


GMB_YEAR_LABEL_RE = re.compile(r"^\s*(\d{4})\s*-\s*(\d{4})\s*$")


def observation_years(observation):
    """Model years the observations need; a GMB period Y0-Y1 needs the years Y0 .. Y1-1."""
    years = []
    for name, selector in observation.items():
        labels = selector if isinstance(selector, (list, tuple)) else [selector]
        is_gmb_periods = (str(name).strip().lower().startswith("gmb") and labels
                          and all(isinstance(label, str) and GMB_YEAR_LABEL_RE.match(label) for label in labels))
        if is_gmb_periods:
            for label in labels:
                start, end = (int(value) for value in GMB_YEAR_LABEL_RE.match(label).groups())
                years.extend([start, max(start, end - 1)])
        else:
            years.extend(iter_years(selector))
    return sorted(set(years))


def find_int_assignment(lines, key):
    pattern = assignment_pattern(key, r"[+-]?\d+")
    for index, line in enumerate(lines):
        body, _ = split_line_ending(line)
        match = pattern.match(body)
        if match:
            return index, int(match.group("value"))
    return None


def replace_int_assignment(lines, key, new_value):
    pattern = assignment_pattern(key, r"[+-]?\d+")
    for index, line in enumerate(lines):
        body, ending = split_line_ending(line)
        match = pattern.match(body)
        if not match:
            continue

        old_value = int(match.group("value"))
        if old_value == new_value:
            return False

        lines[index] = "{}{}{}{}".format(
            match.group("prefix"),
            new_value,
            match.group("suffix"),
            ending,
        )
        return True
    return False


def find_component_period(lines):
    pattern = assignment_pattern(COMPONENT_PERIOD_KEY, r"\[[^\]]*\]")
    for index, line in enumerate(lines):
        body, _ = split_line_ending(line)
        match = pattern.match(body)
        if not match:
            continue

        value = ast.literal_eval(match.group("value"))
        if not isinstance(value, (list, tuple)) or len(value) < 2:
            raise ValueError("{} must be a 2-item list".format(COMPONENT_PERIOD_KEY))

        start_years = list(iter_years(value[0]))
        end_years = list(iter_years(value[1]))
        if not start_years or not end_years:
            raise ValueError("{} must contain valid years".format(COMPONENT_PERIOD_KEY))

        return index, start_years[0], end_years[-1]
    return None


def replace_component_period(lines, line_index, start_year, end_year):
    pattern = assignment_pattern(COMPONENT_PERIOD_KEY, r"\[[^\]]*\]")
    body, ending = split_line_ending(lines[line_index])
    match = pattern.match(body)
    if not match:
        return False

    new_value = "[{}, {}]".format(start_year, end_year)
    if match.group("value") == new_value:
        return False

    lines[line_index] = "{}{}{}{}".format(
        match.group("prefix"),
        new_value,
        match.group("suffix"),
        ending,
    )
    return True


def clamp(value, lower, upper):
    return min(max(value, lower), upper)


def parse_simufiles_to_compare(text):
    value = parse_assignment_literal(text, SIMUFILES_KEY)
    if not isinstance(value, (list, tuple)):
        raise ValueError("{} must be a list/tuple of (file, col) pairs".format(SIMUFILES_KEY))

    normalized = []
    for item in value:
        if not (isinstance(item, (list, tuple)) and len(item) == 2):
            raise ValueError("Each {} item must be a 2-item pair".format(SIMUFILES_KEY))
        normalized.append((str(item[0]), str(item[1])))
    return normalized


def normalize_parameter_name(name):
    return str(name).strip().lower()


def extract_tpl_parameters(tpl_text):
    names = set()
    for match in PEST_PARAM_RE.finditer(tpl_text):
        name = match.group(1).strip()
        if name:
            names.add(normalize_parameter_name(name))
    return names


def to_float(value, field_name, parameter_name):
    try:
        number = float(str(value).strip())
    except Exception:
        raise ValueError(
            "Parameter '{}' has non-numeric {} value: {}".format(
                parameter_name,
                field_name,
                value,
            )
        )
    if not math.isfinite(number):
        raise ValueError(
            "Parameter '{}' has non-finite {} value: {}".format(
                parameter_name,
                field_name,
                value,
            )
        )
    return number


def format_number_like(original, value):
    text = str(original).strip()
    if re.fullmatch(r"[+-]?\d+", text) and abs(value - round(value)) < 1e-12:
        return str(int(round(value)))
    return "{:.12g}".format(value)


def read_parameter_csv(parameter_csv):
    with Path(parameter_csv).open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        fieldnames = reader.fieldnames or []
    return fieldnames, rows


def write_parameter_csv(parameter_csv, fieldnames, rows):
    with Path(parameter_csv).open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def check_and_fix_parameters(pest_path, tpl_text, summary):
    parameter_csv = Path(pest_path) / "parameter.csv"
    if not parameter_csv.is_file():
        summary.add_error("Missing parameter.csv: {}".format(parameter_csv))
        return tpl_text

    fieldnames, rows = read_parameter_csv(parameter_csv)
    required_columns = {"NAME", "initial", "low", "up"}
    missing_columns = required_columns.difference(set(fieldnames))
    if missing_columns:
        summary.add_error(
            "parameter.csv missing required column(s): {}".format(
                ", ".join(sorted(missing_columns))
            )
        )
        return tpl_text

    seen = {}
    unique_rows = []
    changed = False
    messages = []

    for row in rows:
        raw_name = row.get("NAME", "")
        name = normalize_parameter_name(raw_name)
        if not name:
            summary.add_error("parameter.csv contains a row with empty NAME")
            continue

        if name in seen:
            if row == seen[name]:
                changed = True
                messages.append("removed exact duplicate parameter row '{}'".format(raw_name))
                continue
            summary.add_error("parameter.csv contains conflicting duplicate NAME '{}'".format(raw_name))
            continue

        seen[name] = dict(row)
        unique_rows.append(row)

    for row in unique_rows:
        raw_name = row.get("NAME", "")
        name = normalize_parameter_name(raw_name)
        try:
            initial = to_float(row.get("initial", ""), "initial", raw_name)
            low = to_float(row.get("low", ""), "low", raw_name)
            up = to_float(row.get("up", ""), "up", raw_name)
        except ValueError as exc:
            summary.add_error(str(exc))
            continue

        original = (initial, low, up)
        partrans = str(row.get("PARTRANS", "")).strip().lower()
        # Range problems change what PEST may search: they are reported, not repaired.
        if low > up:
            summary.add_error(
                "parameter.csv {}: low {} > up {}; swap the two values in parameter.csv".format(
                    raw_name, low, up))
            continue
        if abs(low - up) < 1e-15 and partrans != "fixed":
            summary.add_error(
                "parameter.csv {}: low == up == {} but PARTRANS is '{}'; widen the range or set "
                "PARTRANS = fixed to keep the parameter constant".format(
                    raw_name, low, row.get("PARTRANS", "")))
            continue
        if "log" in partrans and low <= 0:
            summary.add_error(
                "parameter.csv {}: PARTRANS = {} needs low > 0 (log transform), got low = {}; "
                "set a positive lower bound or PARTRANS = none".format(
                    raw_name, row.get("PARTRANS", ""), low))
            continue

        clamped = low if initial < low else up if initial > up else None
        if clamped is not None:
            # PEST refuses an initial value outside its bounds, so it is clamped, but
            # loudly: an out-of-range start value usually means parameter.csv was edited
            # in the wrong space (model vs PEST: value = initial * scale + offset).
            summary.add_warning(
                "parameter.csv {}: initial {} is outside [{}, {}] (PEST space, model value = "
                "initial * scale + offset); PEST starts from {} instead".format(
                    raw_name, initial, low, up, clamped))
            initial = clamped

        if (initial, low, up) != original:
            row["initial"] = format_number_like(row.get("initial", ""), initial)
            row["low"] = format_number_like(row.get("low", ""), low)
            row["up"] = format_number_like(row.get("up", ""), up)
            changed = True
            messages.append(
                "{} bounds/initial fixed: initial {} -> {}, low {} -> {}, up {} -> {}".format(
                    raw_name,
                    original[0],
                    row["initial"],
                    original[1],
                    row["low"],
                    original[2],
                    row["up"],
                )
            )

    if changed:
        write_parameter_csv(parameter_csv, fieldnames, unique_rows)
        for message in messages:
            summary.add_changed("parameter.csv: " + message)
    else:
        summary.add_unchanged("parameter.csv bounds and duplicate checks passed")

    tpl_names_before_fix = extract_tpl_parameters(tpl_text)
    check_pg_gradient_flag(unique_rows, tpl_text, summary, tpl_names_before_fix)
    check_tlapse_temperature_flag(unique_rows, tpl_text, summary, tpl_names_before_fix)

    parameter_names = set(seen.keys())
    tpl_names = extract_tpl_parameters(tpl_text)

    missing_in_tpl = sorted(parameter_names.difference(tpl_names))
    missing_in_parameter = sorted(tpl_names.difference(parameter_names))

    if missing_in_tpl:
        summary.add_error(
            "parameter.csv NAME(s) missing in standard_global.tpl: {}".format(
                ", ".join(missing_in_tpl)
            )
        )
    if missing_in_parameter:
        summary.add_error(
            "standard_global.tpl PEST parameter(s) missing in parameter.csv: {}".format(
                ", ".join(missing_in_parameter)
            )
        )
    if not missing_in_tpl and not missing_in_parameter:
        summary.add_unchanged("parameter.csv NAMEs match standard_global.tpl PEST parameters")

    return tpl_text


def read_flag_value(tpl_text, flag_re):
    """(found, value text) of the first assignment matching flag_re."""
    for line in tpl_text.splitlines():
        match = flag_re.match(line)
        if match:
            return True, match.group("value").strip()
    return False, None


def _calibrated_names(rows, tpl_names, predicate):
    names = []
    for row in rows:
        name = normalize_parameter_name(row.get("NAME", ""))
        partrans = str(row.get("PARTRANS", "")).strip().lower()
        if predicate(name) and name in tpl_names and partrans not in ("", "fixed"):
            names.append(str(row.get("NAME", "")).strip())
    return names


def check_pg_gradient_flag(rows, tpl_text, summary, tpl_names=None):
    """Calibrated pg* parameters only act when gradient_downscale_flag = 1 (an error otherwise)."""
    if tpl_names is None:
        tpl_names = extract_tpl_parameters(tpl_text)
    pg_names = _calibrated_names(rows, tpl_names, lambda name: bool(PG_PARAMETER_RE.fullmatch(name)))
    if not pg_names:
        summary.add_unchanged("no calibrated PG tpl parameters require precipitation-gradient downscaling")
        return
    found, value = read_flag_value(tpl_text, GRADIENT_FLAG_RE)
    if not found:
        summary.add_error(
            "{} is missing in standard_global.tpl but PG parameter(s) {} are calibrated; add "
            "'{} = 1' to [PGRADIENT] or set their PARTRANS = fixed".format(
                GRADIENT_DOWNSCALE_FLAG_KEY, ", ".join(pg_names), GRADIENT_DOWNSCALE_FLAG_KEY))
        return
    if value != "1":
        summary.add_error(
            "standard_global.tpl {} = {} but PG parameter(s) {} are calibrated (PARTRANS not fixed): "
            "the gradients would have no effect. Set {} = 1 in [PGRADIENT] or set their "
            "PARTRANS = fixed in parameter.csv".format(
                GRADIENT_DOWNSCALE_FLAG_KEY, value or "(empty)", ", ".join(pg_names),
                GRADIENT_DOWNSCALE_FLAG_KEY))
        return
    summary.add_unchanged("calibrated PG parameters are consistent with gradient_downscale_flag=1")


def check_tlapse_temperature_flag(rows, tpl_text, summary, tpl_names=None):
    """A calibrated TLAPSE only acts when temperature_downscale_flag = 1 (an error otherwise)."""
    if tpl_names is None:
        tpl_names = extract_tpl_parameters(tpl_text)
    tlapse_names = _calibrated_names(rows, tpl_names, lambda name: name == TLAPSE_PARAMETER_NAME)
    if not tlapse_names:
        summary.add_unchanged("no calibrated TLAPSE tpl parameter requires temperature downscaling")
        return
    found, value = read_flag_value(tpl_text, TEMPERATURE_FLAG_RE)
    if not found:
        summary.add_error(
            "{} is missing in standard_global.tpl but TLAPSE is calibrated; add '{} = 1' to "
            "[TGRADIENT] or set its PARTRANS = fixed".format(
                TEMPERATURE_DOWNSCALE_FLAG_KEY, TEMPERATURE_DOWNSCALE_FLAG_KEY))
        return
    if value != "1":
        summary.add_error(
            "standard_global.tpl {} = {} but TLAPSE is calibrated (PARTRANS not fixed): the lapse "
            "rate would have no effect. Set {} = 1 in [TGRADIENT] or set PARTRANS = fixed in "
            "parameter.csv".format(TEMPERATURE_DOWNSCALE_FLAG_KEY, value or "(empty)",
                                   TEMPERATURE_DOWNSCALE_FLAG_KEY))
        return
    summary.add_unchanged("calibrated TLAPSE parameter is consistent with temperature_downscale_flag=1")


FORCING_NETCDF_KEYS = ("precnetcdf", "tempnetcdf", "tminnetcdf", "tmaxnetcdf")
FORCING_NETCDF_RE = re.compile(
    r"^\s*(?P<key>precnetcdf|tempnetcdf|tminnetcdf|tmaxnetcdf)(?P<flag>flag)?\s*=\s*(?P<value>[^#\r\n]*)",
    re.IGNORECASE,
)


def forcing_netcdf_paths(tpl_text):
    """Enabled forcing NetCDF paths of the tpl: [(key, relative path)]; <key>flag = 0 disables one."""
    paths = {}
    flags = {}
    for line in tpl_text.splitlines():
        match = FORCING_NETCDF_RE.match(line)
        if not match:
            continue
        key = match.group("key").lower()
        value = match.group("value").strip()
        if match.group("flag"):
            flags[key] = value
        else:
            paths[key] = value
    result = []
    for key in FORCING_NETCDF_KEYS:
        if key not in paths or not paths[key]:
            continue
        if flags.get(key, "1").strip() in ("0", "false", "no"):
            continue
        result.append((key, paths[key]))
    return result


def resolve_forcing_path(raw_path, tpl_path):
    """The model runs in Runmodel (tpl is Runmodel/Run_calibration/standard_global.tpl)."""
    candidate = Path(str(raw_path).strip().strip('"').strip("'"))
    if candidate.is_absolute():
        return candidate
    pest_path = Path(tpl_path).resolve().parent
    for base in (pest_path.parent, pest_path):
        if (base / candidate).is_file():
            return base / candidate
    return pest_path.parent / candidate


def netcdf_time_span(path):
    """(first date, last date) of the NetCDF time axis as datetime.date."""
    import netCDF4  # part of the model environment; imported lazily for tests without it

    with netCDF4.Dataset(str(path), "r") as dataset:
        time_var = None
        for name, variable in dataset.variables.items():
            if name.lower() == "time" or "since" in str(getattr(variable, "units", "")).lower():
                time_var = variable
                if name.lower() == "time":
                    break
        if time_var is None or len(time_var) == 0:
            raise ValueError("no time axis in {}".format(path))
        calendar = getattr(time_var, "calendar", "standard")
        first, last = netCDF4.num2date([time_var[0], time_var[-1]], time_var.units, calendar)
    to_date = lambda value: _dt.date(int(value.year), int(value.month), int(value.day))
    return to_date(first), to_date(last)


def check_forcing_coverage(tpl_path, tpl_text, start_year, end_year, summary, start_note=""):
    """ERROR when the simulation years fall outside a forcing NetCDF time axis; True when all are covered."""
    paths = forcing_netcdf_paths(tpl_text)
    if not paths:
        summary.add_unchanged("no forcing NetCDF paths in standard_global.tpl; forcing coverage not checked")
        return True
    needed_start = _dt.date(int(start_year), 1, 1)
    needed_end = _dt.date(int(end_year), 12, 31)
    covered = True
    checked = []
    for key, raw_path in paths:
        path = resolve_forcing_path(raw_path, tpl_path)
        if not path.is_file():
            summary.add_warning("forcing coverage not checked: {} = {} not found ({})".format(key, raw_path, path))
            continue
        try:
            first, last = netcdf_time_span(path)
        except Exception as exc:
            summary.add_warning("forcing coverage not checked: cannot read the time axis of {} ({})".format(path, exc))
            continue
        checked.append("{} {}..{}".format(raw_path, first, last))
        hints = []
        if needed_start < first:
            hints.append(
                "startyear {}{} is before the forcing start {}: reduce spinupyears (or move the first "
                "observation year later so that first observation year - spinupyears >= {}), or extend "
                "the forcing".format(start_year, start_note, first, first.year))
        if needed_end > last:
            hints.append(
                "endyear {} needs data to {} but the forcing ends {}: shorten the observation window "
                "(last observation year <= {}) or extend the forcing".format(
                    end_year, needed_end, last, last.year))
        if hints:
            covered = False
            summary.add_error("forcing {} = {} covers {}..{} but the simulation needs {}..{}: {}".format(
                key, raw_path, first, last, needed_start, needed_end, "; ".join(hints)))
    if covered and checked:
        summary.add_unchanged("forcing NetCDF time axis covers {}..{} ({})".format(
            needed_start, needed_end, "; ".join(checked)))
    return covered


def check_and_fix_tpl_years(tpl_path, summary):
    original, encoding = read_text(tpl_path)

    if not has_assignment(original, OBSERVATION_KEY):
        raise ValueError("{} missing {}".format(tpl_path, OBSERVATION_KEY))

    observation = parse_assignment_literal(original, OBSERVATION_KEY)
    if not isinstance(observation, dict):
        raise ValueError("{} must be a dict in {}".format(OBSERVATION_KEY, tpl_path))

    simufiles_to_compare = parse_simufiles_to_compare(original)
    if len(observation) != len(simufiles_to_compare):
        raise ValueError(
            "{} has {} item(s), but {} has {} item(s)".format(
                OBSERVATION_KEY,
                len(observation),
                SIMUFILES_KEY,
                len(simufiles_to_compare),
            )
        )
    # Same pairing check as the model run (TR<->QAll, WR<->WRDTS, gmb<->GMB, scf<->SCF).
    load_calibration_module().pair_observations_with_simufiles(observation, simufiles_to_compare)

    needed_years = observation_years(observation)
    # The validation windows (reported, not calibrated) must be simulated too.
    if needed_years and has_assignment(original, "validation_sheetname_date"):
        validation = parse_assignment_literal(original, "validation_sheetname_date")
        if isinstance(validation, dict) and validation:
            needed_years = sorted(set(needed_years) | set(observation_years(validation)))
    if not needed_years:
        raise ValueError("No usable observation years found in {}".format(OBSERVATION_KEY))

    required_ys = needed_years[0]
    required_ye = needed_years[-1]
    lines = original.splitlines(keepends=True)
    messages = []
    preferred_bounds = None
    spinup = find_int_assignment(lines, SPINUP_KEY)
    spinup_years = max(0, spinup[1]) if spinup else 0
    coverage_ok = True

    for start_key, end_key in YEAR_KEY_PAIRS:
        start_assignment = find_int_assignment(lines, start_key)
        end_assignment = find_int_assignment(lines, end_key)
        if not start_assignment and not end_assignment:
            continue
        if not start_assignment or not end_assignment:
            raise ValueError("Found only one of {}/{} in {}".format(start_key, end_key, tpl_path))

        _, current_ys = start_assignment
        _, current_ye = end_assignment
        # The simulation writes output from startyear + spinupyears on, so the
        # first observation year must not fall into the spin-up years.
        lead = spinup_years if start_key == "startyear" else 0
        new_ys = min(current_ys, required_ys - lead)
        new_ye = max(current_ye, required_ye)
        start_note = (" (first observation year {} minus {} spin-up year(s))".format(required_ys, lead)
                      if new_ys != current_ys and lead else "")

        # The simulation years must lie inside the forcing NetCDF time axis; otherwise
        # the model only fails inside the first agent run (one wasted submission).
        if not check_forcing_coverage(tpl_path, original, new_ys, new_ye, summary, start_note):
            coverage_ok = False
            continue

        if replace_int_assignment(lines, start_key, new_ys):
            messages.append("{}: {} -> {}{}".format(start_key, current_ys, new_ys, start_note))
        if replace_int_assignment(lines, end_key, new_ye):
            messages.append("{}: {} -> {}".format(end_key, current_ye, new_ye))

        if preferred_bounds is None:
            preferred_bounds = (new_ys + lead, new_ye)

    if not coverage_ok:
        # Leave the tpl untouched so the user's corrected years are checked afresh.
        return original, observation

    if preferred_bounds is None:
        raise ValueError("No numeric ys/ye or startyear/endyear in {}".format(tpl_path))

    final_ys, final_ye = preferred_bounds
    component_period = find_component_period(lines)
    if component_period is not None:
        _, period_ys, period_ye = component_period
        if period_ys < final_ys or period_ye > final_ye or period_ys > period_ye:
            summary.add_error(
                "{} = [{}, {}] is outside the output years [{}, {}] (startyear + spinupyears .. "
                "endyear); set it inside that range in standard_global.tpl".format(
                    COMPONENT_PERIOD_KEY, period_ys, period_ye, final_ys, final_ye))
        else:
            summary.add_unchanged("{} [{}, {}] lies inside the output years [{}, {}]".format(
                COMPONENT_PERIOD_KEY, period_ys, period_ye, final_ys, final_ye))

    updated = "".join(lines)
    if updated != original:
        Path(tpl_path).write_bytes(updated.encode(encoding))
        summary.add_changed("standard_global.tpl year range fixed: " + "; ".join(messages))
        original = updated
    else:
        summary.add_unchanged("standard_global.tpl years already match observations")

    return original, observation


def snapshot_tss_folder(folder):
    folder = Path(folder)
    snapshot = {}
    if not folder.is_dir():
        return snapshot
    for path in sorted(folder.glob("*.tss")):
        snapshot[path.name] = path.read_bytes()
    return snapshot


def clear_obstss_generated_files(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for pattern in ("*.tss", "*.csv"):
        for path in folder.glob(pattern):
            path.unlink()


def resolve_observation_file(raw_value, pest_path, runmodel_root=None):
    path = Path(raw_value).expanduser()
    if not path.is_absolute():
        base = Path(runmodel_root) if runmodel_root is not None else Path(pest_path).parent
        path = base / path
    return path.resolve()


def parse_existing_tsproc_weights(tsprocpest_path):
    weights = {}
    path = Path(tsprocpest_path)
    if not path.is_file():
        return weights

    text, _ = read_text(path)
    in_write_block = False
    current_obs = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped == "START WRITE_PEST_FILES":
            in_write_block = True
            current_obs = None
            continue
        if stripped == "END WRITE_PEST_FILES":
            in_write_block = False
            current_obs = None
            continue
        if not in_write_block:
            continue

        parts = stripped.split(None, 1)
        if len(parts) != 2:
            continue
        key, value = parts
        if key == "OBSERVATION_SERIES_NAME":
            current_obs = value.strip()
        elif key == "SERIES_WEIGHTS_EQUATION" and current_obs:
            weights[current_obs] = value.strip()
            current_obs = None

    return weights


def decode_text_bytes(data):
    for encoding in ENCODINGS:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def parse_tsprocpest_content_summary(text):
    files = {}
    dates = {}
    weights = {}

    current_ssf = None
    in_write_block = False
    current_obs = None

    for line in text.splitlines():
        stripped = line.strip()
        upper_stripped = stripped.upper()

        if upper_stripped == "START GET_MUL_SERIES_SSF":
            current_ssf = {}
            continue
        if upper_stripped == "END GET_MUL_SERIES_SSF":
            if current_ssf is not None:
                series_name = current_ssf.get("NEW_SERIES_NAME") or current_ssf.get("SITE")
                if series_name:
                    files[series_name] = current_ssf.get("FILE")
                    dates[series_name] = (
                        current_ssf.get("DATE_1"),
                        current_ssf.get("DATE_2"),
                    )
            current_ssf = None
            continue

        if upper_stripped == "START WRITE_PEST_FILES":
            in_write_block = True
            current_obs = None
            continue
        if upper_stripped == "END WRITE_PEST_FILES":
            in_write_block = False
            current_obs = None
            continue

        parts = stripped.split(None, 1)
        if len(parts) != 2:
            continue
        key, value = parts[0].upper(), parts[1].strip()

        if current_ssf is not None:
            current_ssf[key] = value
            continue

        if in_write_block:
            if key == "OBSERVATION_SERIES_NAME":
                current_obs = value
            elif key == "SERIES_WEIGHTS_EQUATION" and current_obs:
                weights[current_obs] = value
                current_obs = None

    return {
        "files": files,
        "dates": dates,
        "weights": weights,
    }


def changed_mapping_count(old_values, new_values):
    keys = set(old_values) | set(new_values)
    return sum(1 for key in keys if old_values.get(key) != new_values.get(key))


def describe_tsprocpest_regeneration(old_bytes, new_bytes):
    if not old_bytes:
        return "tsprocpest.dat created with latest dates, weights, and local FILE paths"

    old_summary = parse_tsprocpest_content_summary(decode_text_bytes(old_bytes))
    new_summary = parse_tsprocpest_content_summary(decode_text_bytes(new_bytes))

    file_changes = changed_mapping_count(old_summary["files"], new_summary["files"])
    date_changes = changed_mapping_count(old_summary["dates"], new_summary["dates"])
    weight_changes = changed_mapping_count(old_summary["weights"], new_summary["weights"])

    parts = []
    if file_changes:
        parts.append("FILE paths updated ({})".format(file_changes))
    if date_changes:
        parts.append("import dates updated ({})".format(date_changes))
    if weight_changes:
        parts.append("weights updated ({})".format(weight_changes))

    if not parts:
        parts.append("non-data formatting/content refreshed")

    return "tsprocpest.dat regenerated: {}".format(", ".join(parts))


def parse_nonnegative_weight(raw_value):
    if raw_value is None:
        return None
    text = str(raw_value).strip()
    if not text:
        return None
    token = text.split()[0].replace("D", "E").replace("d", "e")
    try:
        value = float(token)
    except Exception:
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return text


def count_scf_observations(observation, calibration=None):
    calibration = calibration or load_calibration_module()
    return calibration._count_scf_observations(observation)


def observation_weight_multiplier(obs_name, scf_count, observation=None, calibration=None, winter_month_count=None):
    """Weak-constraint multiplier of an observation group (calibration._observation_weight_multiplier)."""
    calibration = calibration or load_calibration_module()
    return calibration._observation_weight_multiplier(str(obs_name).strip(), scf_count, observation,
                                                      winter_month_count=winter_month_count)


def describe_default_weight_scaling(scf_count, calibration=None):
    calibration = calibration or load_calibration_module()
    return (
        "default observation weight calculation (utilities/calibration.py): "
        "GMB sigma_floor={:g} yr^-1, n_eff_min={}, no extra GMB scaling; "
        "SCF x {:g}/sqrt(n_scf_groups), n_scf_groups={}; "
        "WR/WBR x sqrt(n_winter_months/{}) x sqrt(WR_years/TR_years), n_winter_months = distinct months "
        "of the WR sheet in its window; rec (winter recession k) = {:g}/max(se, {:g} x k_obs); "
        "other runoff groups unchanged"
    ).format(
        calibration.GMB_OBSERVATION_SIGMA_FLOOR,
        calibration.GMB_OBSERVATION_MIN_EFFECTIVE_COUNT,
        calibration.SCF_OBSERVATION_WEIGHT_SCALE,
        scf_count,
        calibration.FULL_YEAR_MONTHS,
        calibration.RECESSION_WEIGHT_SCALE,
        calibration.RECESSION_SE_FLOOR_FRACTION,
    )


def calculate_observation_weight(
    calibration,
    obs_file,
    obs_name,
    date_range,
    observation=None,
):
    """(weight, reason) of one group (calibration.calculate_observation_weight); ValueError when it cannot be computed."""
    observation = observation or {obs_name: date_range}
    try:
        weight, detail = calibration.calculate_observation_weight(
            str(obs_file), obs_name, date_range, observation)
    except Exception as exc:
        raise ValueError("Cannot recalculate the weight of observation group '{}' from {}: {}".format(
            obs_name, obs_file, exc)) from exc
    return weight, "recalculated from observations: {}".format(detail)


def safe_observation_weights(
    calibration,
    obs_file,
    observation,
    summary,
    existing_weights=None,
    recalculate=False,
    excluded=None,
):
    """Weights per observation group: kept from tsprocpest.dat when valid, else recalculated.

    A weight of 0 is valid only for a group of excluded_observation_groups.
    """
    weights = []
    kept = []
    existing_weights = existing_weights or {}
    excluded = {str(name).lower() for name in (excluded or ())}
    scf_count = count_scf_observations(observation, calibration)
    summary.add_unchanged(describe_default_weight_scaling(scf_count, calibration))

    for obs_name, date_range in observation.items():
        if recalculate:
            reason = "recalculate_weights=yes"
        else:
            existing_raw = existing_weights.get(obs_name)
            existing_valid = parse_nonnegative_weight(existing_raw)
            existing_value = float(existing_valid.split()[0].replace("D", "E").replace("d", "e")) \
                if existing_valid is not None else None
            if existing_valid is not None and (existing_value > 0 or obs_name.lower() in excluded):
                weights.append(existing_valid)
                kept.append("{}={}".format(obs_name, existing_valid))
                continue

            if existing_raw is None:
                reason = "missing existing weight"
            elif existing_value == 0:
                reason = ("existing weight 0.0 but '{}' is not in excluded_observation_groups "
                          "(a stale exclusion)".format(obs_name))
            else:
                reason = "invalid existing weight '{}'".format(existing_raw)

        weight, calculation_reason = calculate_observation_weight(
            calibration,
            obs_file,
            obs_name,
            date_range,
            observation,
        )
        weights.append(weight)
        summary.add_changed(
            "weight {} {} -> {} ({})".format(
                obs_name,
                reason,
                weight,
                calculation_reason,
            )
        )

    if kept:
        summary.add_unchanged(
            "kept existing non-negative weight(s): {}".format(", ".join(kept))
        )
    if recalculate:
        summary.add_changed("weights recalculated because recalculate_weights=yes")

    return weights


def read_tss_dates_and_values(path):
    dates = []
    values = []
    with Path(path).open("r", encoding="utf-8", errors="replace") as f:
        for raw_line in f:
            parts = raw_line.split()
            if len(parts) < 4:
                continue
            try:
                date = time.strptime(parts[1], "%d/%m/%Y")
                value = float(parts[3])
            except Exception:
                continue
            dates.append(date)
            values.append(value)
    return dates, values


def parse_tsproc_blocks(path):
    lines, encoding = read_text(path)
    line_list = lines.splitlines(keepends=True)
    blocks = []
    current = None
    for index, line in enumerate(line_list):
        stripped = line.strip()
        if stripped == "START GET_MUL_SERIES_SSF":
            current = {"start": index, "fields": {}, "field_lines": {}}
            continue
        if current is None:
            continue
        if stripped == "END GET_MUL_SERIES_SSF":
            current["end"] = index
            blocks.append(current)
            current = None
            continue
        parts = stripped.split(None, 1)
        if len(parts) == 2:
            key = parts[0].upper()
            current["fields"][key] = parts[1]
            current["field_lines"][key] = index
    return line_list, encoding, blocks


def set_tsproc_field(lines, block, field, value):
    line_index = block["field_lines"].get(field.upper())
    if line_index is None:
        return False
    body, ending = split_line_ending(lines[line_index])
    indent = body[: len(body) - len(body.lstrip())]
    new_line = "{}{} {}{}".format(indent, field.upper(), value, ending)
    if lines[line_index] == new_line:
        return False
    lines[line_index] = new_line
    return True


def path_is_under(path, folder):
    try:
        Path(path).resolve().relative_to(Path(folder).resolve())
    except (OSError, ValueError):
        return False
    return True


def find_tss_case_insensitive(folder, file_name):
    folder = Path(folder)
    candidate = folder / file_name
    if candidate.is_file():
        return candidate.resolve()

    if not folder.is_dir():
        return None
    wanted = file_name.lower()
    for path in folder.glob("*.tss"):
        if path.name.lower() == wanted:
            return path.resolve()
    return None


def format_tsproc_file_path(tss_path, pest_path):
    tss_path = Path(tss_path).resolve()
    pest_path = Path(pest_path).resolve()
    try:
        return tss_path.relative_to(pest_path).as_posix()
    except ValueError:
        return tss_path.as_posix()


def resolve_tsproc_tss_path(tss_file, pest_path, series_name):
    pest_path = Path(pest_path)
    obstss_path = pest_path / "obstss"
    raw_path = Path(str(tss_file).strip())
    candidates = []

    if series_name:
        found = find_tss_case_insensitive(obstss_path, "{}.tss".format(series_name))
        if found is not None:
            candidates.append(found)

    if raw_path.is_absolute():
        if path_is_under(raw_path, pest_path):
            candidates.insert(0, raw_path)
        elif raw_path.name:
            found = find_tss_case_insensitive(obstss_path, raw_path.name)
            if found is not None:
                candidates.append(found)
    else:
        candidates.insert(0, pest_path / raw_path)
        if raw_path.name:
            found = find_tss_case_insensitive(obstss_path, raw_path.name)
            if found is not None:
                candidates.append(found)

    for candidate in candidates:
        if Path(candidate).is_file():
            return Path(candidate).resolve()
    return None


def format_struct_date(date_value):
    return "{:02d}/{:02d}/{:04d}".format(date_value.tm_mday, date_value.tm_mon, date_value.tm_year)


def struct_date_key(date_value):
    return date_value.tm_year, date_value.tm_mon, date_value.tm_mday


def add_one_day_struct(date_value):
    date = _dt.date(date_value.tm_year, date_value.tm_mon, date_value.tm_mday)
    return (date + _dt.timedelta(days=1)).timetuple()


def validate_and_fix_tsprocpest(pest_path, observation, summary):
    tsprocpest_path = Path(pest_path) / "tsprocpest.dat"
    if not tsprocpest_path.is_file():
        summary.add_error("Missing tsprocpest.dat after regeneration")
        return

    lines, encoding, blocks = parse_tsproc_blocks(tsprocpest_path)
    blocks_by_series = {}
    for block in blocks:
        series = block["fields"].get("NEW_SERIES_NAME")
        if series:
            blocks_by_series[series] = block
            blocks_by_series[str(series).lower()] = block
    changed = False

    for obs_name in observation.keys():
        for series_name in (obs_name, "f{}".format(obs_name)):
            block = blocks_by_series.get(series_name) or blocks_by_series.get(str(series_name).lower())
            if block is None:
                summary.add_error("tsprocpest.dat missing GET_MUL_SERIES_SSF block for {}".format(series_name))
                continue

            tss_file = block["fields"].get("FILE")
            if not tss_file:
                summary.add_error("tsprocpest.dat block {} missing FILE".format(series_name))
                continue

            tss_path = resolve_tsproc_tss_path(tss_file, pest_path, series_name)
            if tss_path is None:
                summary.add_error("TSS file for {} not found: {}".format(series_name, tss_file))
                continue
            tsproc_file = format_tsproc_file_path(tss_path, pest_path)
            if set_tsproc_field(lines, block, "FILE", tsproc_file):
                changed = True

            dates, values = read_tss_dates_and_values(tss_path)
            if not dates:
                summary.add_error("TSS file for {} is empty or has no valid dates: {}".format(series_name, tss_path))
                continue
            if values and all(value == -999 for value in values):
                summary.add_error("TSS file for {} contains only -999 values: {}".format(series_name, tss_path))
                continue

            first_date = min(dates, key=struct_date_key)
            last_date = max(dates, key=struct_date_key)
            import_end = last_date
            if struct_date_key(import_end) <= struct_date_key(first_date):
                import_end = add_one_day_struct(first_date)

            if set_tsproc_field(lines, block, "DATE_1", format_struct_date(first_date)):
                changed = True
            if set_tsproc_field(lines, block, "DATE_2", format_struct_date(import_end)):
                changed = True

    if changed:
        tsprocpest_path.write_bytes("".join(lines).encode(encoding))
        summary.add_changed("tsprocpest.dat import windows/file paths repaired from obstss")
    else:
        summary.add_unchanged("tsprocpest.dat import windows match obstss dates")


def weight_number(raw_value):
    value = parse_nonnegative_weight(raw_value)
    if value is None:
        raise ValueError("Invalid observation weight: {!r}".format(raw_value))
    return float(value.split()[0].replace("D", "E").replace("d", "e"))


def replace_calibration_observation_weight(text, values):
    """Replace [Calibration] observation_weight (incl. continuation lines) by `values`."""
    lines = text.splitlines(keepends=True)
    newline = "\r\n" if "\r\n" in text else "\n"
    section_re = re.compile(r"^\s*\[([^\]]+)\]\s*$")
    option_re = re.compile(r"^(\s*observation_weight)\s*[=:]", re.IGNORECASE)
    start = next((i for i, line in enumerate(lines)
                  if section_re.match(line) and section_re.match(line).group(1).strip() == "Calibration"), None)
    if start is None:
        raise ValueError("standard_global.tpl has no [Calibration] section")
    end = next((i for i in range(start + 1, len(lines)) if section_re.match(lines[i])), len(lines))
    hit = next((i for i in range(start + 1, end) if option_re.match(lines[i])), None)
    new_line = "observation_weight = {}{}".format(repr([float("{:.12g}".format(v)) for v in values]), newline)
    if hit is None:
        lines.insert(end, new_line)
    else:
        stop = hit + 1
        while stop < end and lines[stop][:1] in (" ", "\t") and lines[stop].strip():
            stop += 1
        lines[hit:stop] = [option_re.match(lines[hit]).group(1).strip() + new_line[len("observation_weight"):]]
    return "".join(lines)


def sync_tpl_observation_weights(tpl_path, observation, weights, summary, smart_tune_state=False):
    """Keep observation_weight of standard_global.tpl equal to the tsprocpest.dat weights.

    With a Smart Tune state a difference is an error instead of a repair.
    """
    text, encoding = read_text(tpl_path)
    names = list(observation.keys())
    wanted = [weight_number(weight) for weight in weights]
    try:
        current = parse_assignment_literal(text, "observation_weight")
    except (KeyError, SyntaxError, ValueError):
        current = None
    if isinstance(current, dict):
        current = [current.get(name) for name in names]
    same = (isinstance(current, (list, tuple)) and len(current) == len(wanted) and all(
        value is not None and math.isclose(float(value), target, rel_tol=1e-9, abs_tol=1e-12)
        for value, target in zip(current, wanted)))
    if same:
        summary.add_unchanged("standard_global.tpl observation_weight matches tsprocpest.dat")
        return
    if smart_tune_state:
        raise ValueError(
            "standard_global.tpl observation_weight {} differs from the tsprocpest.dat weights {} while "
            "{} exists. Run clean-linux.sh (restores the pre-Smart-Tune weights) before changing weights.".format(
                current, wanted, SMART_TUNE_STATE_FILE))
    Path(tpl_path).write_bytes(replace_calibration_observation_weight(text, wanted).encode(encoding))
    summary.add_changed("standard_global.tpl observation_weight {} -> {} (synchronised with tsprocpest.dat)".format(
        current, wanted))


def regenerate_obstss_and_tsprocpest(
    pest_path,
    tpl_text,
    observation,
    summary,
    recalculate_weights=False,
):
    calibration = load_calibration_module()
    pest_path = Path(pest_path)
    smart_tune_state = (pest_path / SMART_TUNE_STATE_FILE).is_file()
    if recalculate_weights and smart_tune_state:
        raise ValueError(
            "recalculate_weights=yes, but {} exists: Smart Tune has tuned the weights of this Run_calibration "
            "and keeps their base values in its state, so recalculating would put standard_global.tpl, "
            "tsprocpest.dat and the Smart Tune state out of step. Run clean-linux.sh first (it restores "
            "the base weights and parameter initials and removes the state), or use "
            "recalculate_weights=no.".format(pest_path / SMART_TUNE_STATE_FILE))
    obs_file = resolve_observation_file(
        parse_assignment_string(tpl_text, "observation_file"),
        pest_path,
        runmodel_root=Path(pest_path).parent,
    )
    if not obs_file.is_file():
        raise FileNotFoundError("Observation file not found: {}".format(obs_file))

    obstss_path = pest_path / "obstss"
    tsprocpest_path = pest_path / "tsprocpest.dat"
    old_tsprocpest = tsprocpest_path.read_bytes() if tsprocpest_path.exists() else b""
    existing_weights = parse_existing_tsproc_weights(tsprocpest_path)
    old_tss_snapshot = snapshot_tss_folder(obstss_path)

    clear_obstss_generated_files(obstss_path)
    weights = safe_observation_weights(
        calibration,
        obs_file,
        observation,
        summary,
        existing_weights,
        recalculate_weights,
        excluded=parse_excluded_observation_groups(tpl_text),
    )
    weights = apply_observation_exclusions(tpl_text, observation, weights)
    sync_tpl_observation_weights(pest_path / "standard_global.tpl", observation, weights, summary, smart_tune_state)
    obs_tss_files = calibration.extract_and_save_obs_tss(str(obs_file), observation, str(obstss_path))
    fake_tss_files = calibration.extract_and_save_obs_tss(
        str(obs_file),
        observation,
        str(obstss_path),
        remove_empty=True,
        prefix="f",
    )
    calibration.generate_tsprocpest(
        obs_tss_files,
        fake_tss_files,
        observation,
        weights,
        str(tsprocpest_path),
    )

    new_tsprocpest = tsprocpest_path.read_bytes() if tsprocpest_path.exists() else b""
    new_tss_snapshot = snapshot_tss_folder(obstss_path)
    if old_tss_snapshot != new_tss_snapshot:
        summary.add_changed("obstss regenerated from latest standard_global.tpl dates")
    else:
        summary.add_unchanged("obstss already matches latest standard_global.tpl dates")

    if old_tsprocpest != new_tsprocpest:
        summary.add_changed(describe_tsprocpest_regeneration(old_tsprocpest, new_tsprocpest))
    else:
        summary.add_unchanged("tsprocpest.dat FILE paths, dates, and weights already match")

    validate_and_fix_tsprocpest(pest_path, observation, summary)


def countdown(seconds):
    if seconds <= 0:
        return
    print("== Continuing automatically after countdown. Press Ctrl+C to stop.")
    for remaining in range(seconds, 0, -1):
        print("== {}".format(remaining))
        time.sleep(1)


def run_preflight(args):
    pest_path = Path(args.pest_path).expanduser().resolve()
    summary = RuntimeCheckSummary()

    print_banner("PEST RUNTIME CHECK")
    print("== Run_calibration folder: {}".format(pest_path))
    print("== Recalculate weights: {}".format(args.recalculate_weights))

    try:
        if not pest_path.is_dir():
            raise FileNotFoundError("Run_calibration folder not found: {}".format(pest_path))
        tpl_path = pest_path / "standard_global.tpl"
        if not tpl_path.is_file():
            raise FileNotFoundError("Missing standard_global.tpl: {}".format(tpl_path))

        tpl_text, observation = check_and_fix_tpl_years(tpl_path, summary)
        check_save_simu_level(tpl_text, summary)
        tpl_text = check_and_fix_parameters(pest_path, tpl_text, summary)
        regenerate_obstss_and_tsprocpest(
            pest_path,
            tpl_text,
            observation,
            summary,
            args.recalculate_weights == "yes",
        )
    except Exception as exc:
        summary.add_error(str(exc))

    print_banner("PEST RUNTIME CHECK SUMMARY")
    for message in summary.changed:
        print("== FIXED: {}".format(message))
    for message in summary.unchanged:
        print("== OK: {}".format(message))
    if summary.warnings:
        print("!" * 84)
        for message in summary.warnings:
            print("!! WARNING: {}".format(message))
        print("!" * 84)
    for message in summary.errors:
        print("== ERROR: {}".format(message))
    print(
        "== Result: {} fix(es), {} warning(s), {} unchanged check(s), {} error(s)".format(
            len(summary.changed),
            len(summary.warnings),
            len(summary.unchanged),
            len(summary.errors),
        )
    )
    print("=" * 84)
    # Persist every automatic repair in the Run_calibration folder so it can be audited later.
    log_path = Path(pest_path) / "calibration_runtime_checks.log"
    try:
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write("[{}] PEST runtime check (recalculate_weights={})\n".format(
                time.strftime("%Y-%m-%d %H:%M:%S"), args.recalculate_weights))
            for label, items in (("FIXED", summary.changed), ("OK", summary.unchanged),
                                 ("WARNING", summary.warnings), ("ERROR", summary.errors)):
                for message in items:
                    handle.write("  {}: {}\n".format(label, message))
    except OSError as exc:
        print("== WARNING: could not write {}: {}".format(log_path, exc))
    else:
        print("== Log: {}".format(log_path))

    if not summary.ok:
        return 1

    countdown(args.countdown)
    return 0


def build_arg_parser():
    parser = argparse.ArgumentParser(description="Runtime checks for generated Run_calibration folders.")
    subparsers = parser.add_subparsers(dest="command")

    preflight = subparsers.add_parser("preflight", help="Check and repair a Run_calibration folder before PEST starts.")
    preflight.add_argument("--pest-path", required=True, help="Path to the generated Run_calibration folder.")
    preflight.add_argument("--countdown", type=int, default=5, help="Seconds to pause after successful checks.")
    preflight.add_argument(
        "--recalculate-weights",
        choices=("yes", "no"),
        default="no",
        help="Use yes to recalculate all weights; use no to keep existing valid weights.",
    )
    preflight.set_defaults(func=run_preflight)

    return parser


def main(argv=None):
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

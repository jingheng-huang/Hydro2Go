#!/usr/bin/env python3
"""Pre-run checks of preprocess cfg and model cfg/tpl files.

- A preprocess cfg is validated against the template (funcs.load_configure.validate_cfg).
- ys/ye (or startyear/endyear) are widened to cover every observation and validation window plus the spin-up;
  calculate_components_period and forcing_cut follow the final years.
- statistic_bands_number must equal the number of scf observation groups (never rewritten).
- A PEST tpl enables the downscaling flags when PG / TLAPSE parameters are calibrated in parameter.csv.
"""

import argparse
import ast
import csv
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, List, Optional, Sequence, Tuple

_SRC_DIR = str(Path(__file__).resolve().parents[1])
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)
_REPO_DIR = str(Path(__file__).resolve().parents[2])
if _REPO_DIR not in sys.path:
    sys.path.insert(0, _REPO_DIR)
from funcs import load_configure  # noqa: E402
from funcs.config_values import read_cfg  # noqa: E402


FILE_SUFFIXES = {".cfg", ".tpl"}
ENCODINGS = ("utf-8", "utf-8-sig", "cp1252")
YEAR_RE = re.compile(r"(?<!\d)((?:18|19|20|21)\d{2})(?!\d)")
OBSERVATION_KEY = "observation_sheetname_date"
VALIDATION_KEY = "validation_sheetname_date"
SIMUFILES_KEY = "simufiles_to_compare"
COMPONENT_PERIOD_KEY = "calculate_components_period"
STATISTIC_BANDS_NUMBER_KEY = "statistic_bands_number"
GRADIENT_DOWNSCALE_FLAG_KEY = "gradient_downscale_flag"
TEMPERATURE_DOWNSCALE_FLAG_KEY = "temperature_downscale_flag"
PREPARE_CALIBRATION_FILES_KEY = "prepare_calibration_files"
SCF_KEY_RE = re.compile(r"^scf(\d+)$", re.IGNORECASE)
PEST_PARAM_RE = re.compile(r"@([^@\r\n]+)@")
PG_PARAMETER_RE = re.compile(r"^pg\d+$", re.IGNORECASE)
TLAPSE_PARAMETER_NAME = "tlapse"

# The first pair found gives the years of the component period check; every pair found is widened.
YEAR_KEY_PAIRS = (
    ("ys", "ye"),
    ("startyear", "endyear"),
)


class CheckResult:
    def __init__(
        self,
        path: Path,
        changed: bool,
        skipped: bool,
        errors: List[str],
        messages: List[str],
    ):
        self.path = path
        self.changed = changed
        self.skipped = skipped
        self.errors = errors
        self.messages = messages

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self) -> str:
        if self.errors:
            summary = "error: " + "; ".join(self.errors)
            if self.messages:
                summary += "; pending fixes: " + "; ".join(self.messages)
            return summary
        if self.skipped:
            return "skip: " + "; ".join(self.messages)
        if self.changed:
            return "updated: " + "; ".join(self.messages)
        return "ok: unchanged"


def read_text(path: Path) -> Tuple[str, str]:
    data = path.read_bytes()
    for encoding in ENCODINGS:
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise UnicodeDecodeError("utf-8", data, 0, min(1, len(data)), "cannot decode file")


def split_line_ending(line: str) -> Tuple[str, str]:
    if line.endswith("\r\n"):
        return line[:-2], "\r\n"
    if line.endswith("\n"):
        return line[:-1], "\n"
    if line.endswith("\r"):
        return line[:-1], "\r"
    return line, ""


def assignment_pattern(key: str, value_pattern: str = r".*"):
    return re.compile(
        rf"^(?P<prefix>\s*{re.escape(key)}\s*=\s*)"
        rf"(?P<value>{value_pattern})"
        rf"(?P<suffix>.*)$",
        re.IGNORECASE,
    )


def has_assignment(text: str, key: str) -> bool:
    return bool(re.search(rf"^\s*{re.escape(key)}\s*=", text, re.IGNORECASE | re.MULTILINE))


def raw_assignment_value(text: str, key: str) -> Optional[str]:
    pattern = re.compile(
        rf"^\s*{re.escape(key)}\s*=\s*(?P<value>.*?)\s*(?:#.*)?$",
        re.IGNORECASE | re.MULTILINE,
    )
    match = pattern.search(text)
    if not match:
        return None
    return match.group("value").strip().strip('"').strip("'").strip()


def cfg_yes_no_value(text: str, key: str, default: Optional[bool] = None) -> Optional[bool]:
    value = raw_assignment_value(text, key)
    if value is None:
        return default
    normalized = value.lower()
    if normalized in {"y", "yes", "true", "1"}:
        return True
    if normalized in {"n", "no", "false", "0"}:
        return False
    return default


def parse_assignment_literal(text: str, key: str) -> Any:
    lines = text.splitlines()
    start_re = re.compile(rf"^\s*{re.escape(key)}\s*=\s*(?P<value>.*)$", re.IGNORECASE)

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


def normalize_parameter_name(name: Any) -> str:
    return str(name).strip().lower()


def extract_tpl_parameters(text: str) -> set[str]:
    names = set()
    for match in PEST_PARAM_RE.finditer(text):
        name = normalize_parameter_name(match.group(1))
        if name:
            names.add(name)
    return names


def pest_adjusts_parameter(partrans: Any) -> bool:
    """True for PARTRANS log, none or tied (PEST changes the parameter)."""
    return str(partrans).strip().lower() not in {"", "fixed"}


def log_downscale_parameters_in_tpl(path: Path, text: str) -> Tuple[List[str], List[str]]:
    """(PG names, TLAPSE names) of the tpl that PEST calibrates according to the sibling parameter.csv."""
    if path.suffix.lower() != ".tpl":
        return [], []

    parameter_csv = path.parent / "parameter.csv"
    if not parameter_csv.is_file():
        return [], []

    tpl_names = extract_tpl_parameters(text)
    if not tpl_names:
        return [], []

    try:
        with parameter_csv.open("r", newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if not {"NAME", "PARTRANS"}.issubset(set(reader.fieldnames or [])):
                return [], []

            pg_names = []
            tlapse_names = []
            for row in reader:
                name = normalize_parameter_name(row.get("NAME", ""))
                if name not in tpl_names or not pest_adjusts_parameter(row.get("PARTRANS", "")):
                    continue
                raw_name = str(row.get("NAME", "")).strip()
                if PG_PARAMETER_RE.fullmatch(name):
                    pg_names.append(raw_name)
                elif name == TLAPSE_PARAMETER_NAME:
                    tlapse_names.append(raw_name)
            return pg_names, tlapse_names
    except OSError:
        return [], []


def iter_years(value: Any) -> Iterable[int]:
    if isinstance(value, dict):
        for child in value.values():
            yield from iter_years(child)
    elif isinstance(value, (list, tuple, set)):
        for child in value:
            yield from iter_years(child)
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


GMB_GROUP_RE = re.compile(r"^gmb", re.IGNORECASE)
PERIOD_LABEL_RE = re.compile(r"^\s*((?:18|19|20|21)\d{2})\s*-\s*((?:18|19|20|21)\d{2})\s*$")


def observation_window_years(observation: dict) -> Iterable[int]:
    """Years a model must cover for the observation windows; GMB periods such as "2015-2020" end on 1 January."""
    for key, value in observation.items():
        if GMB_GROUP_RE.match(str(key).strip()):
            labels = value if isinstance(value, (list, tuple, set)) else [value]
            for label in labels:
                match = PERIOD_LABEL_RE.match(str(label))
                if match:
                    start, end = int(match.group(1)), int(match.group(2))
                    yield start
                    yield max(start, end - 1)
                else:
                    yield from iter_years(label)
        else:
            yield from iter_years(value)


def find_int_assignment(lines: Sequence[str], key: str) -> Optional[Tuple[int, int]]:
    pattern = assignment_pattern(key, r"[+-]?\d+")
    for index, line in enumerate(lines):
        body, _ = split_line_ending(line)
        match = pattern.match(body)
        if match:
            return index, int(match.group("value"))
    return None


def replace_int_assignment(lines: List[str], key: str, new_value: int) -> bool:
    pattern = assignment_pattern(key, r"[+-]?\d+")
    for index, line in enumerate(lines):
        body, ending = split_line_ending(line)
        match = pattern.match(body)
        if not match:
            continue

        old_value = int(match.group("value"))
        if old_value == new_value:
            return False

        lines[index] = f"{match.group('prefix')}{new_value}{match.group('suffix')}{ending}"
        return True
    return False


def set_assignment_value(lines: List[str], key: str, new_value: Any) -> bool:
    pattern = assignment_pattern(key, r"[^#\r\n]*")
    for index, line in enumerate(lines):
        body, ending = split_line_ending(line)
        match = pattern.match(body)
        if not match:
            continue

        if match.group("value").strip() == str(new_value):
            return False

        lines[index] = f"{match.group('prefix')}{new_value}{match.group('suffix')}{ending}"
        return True
    return False


def statistic_bands_number_error(lines: Sequence[str], scf_count: int) -> Optional[str]:
    """Error text when statistic_bands_number differs from the number of scf groups of the observation."""
    assignment = find_int_assignment(lines, STATISTIC_BANDS_NUMBER_KEY)
    if not assignment:
        return (f"{STATISTIC_BANDS_NUMBER_KEY} is missing but the observation windows have {scf_count} scf "
                "group(s); set [Statistic] statistic_bands_number to that number")
    _, current_count = assignment
    if current_count == scf_count:
        return None
    return (f"{STATISTIC_BANDS_NUMBER_KEY} = {current_count} but the observation windows have {scf_count} scf "
            f"group(s) (scf1..scf{scf_count}). The SCF bands are fixed by the observations: to change the band "
            "number set GEE_SNOW_ELEV_BANDS in hydromodel_config.py and rebuild the observations with "
            "build_hydromodel.py; otherwise restore the value")


def preprocess_cfg_schema_errors(path: Path) -> Tuple[List[str], List[str]]:
    """(errors, notes) of the template check for a preprocess cfg; ([], []) for other files."""
    if path.suffix.lower() != ".cfg":
        return [], []
    try:
        config = read_cfg(path)
    except Exception as exc:  # noqa: BLE001 - reported as a check error
        return [f"cannot parse cfg ({exc})"], []
    if not load_configure.looks_like_preprocess_cfg(config):
        return [], []
    try:
        notes = load_configure.validate_cfg(config, cfg_name=path.name, fill_defaults=False)
    except load_configure.CfgValidationError as exc:
        return [str(exc)], []
    return [], list(notes)


def find_component_period(lines: Sequence[str]) -> Optional[Tuple[int, int, int]]:
    pattern = assignment_pattern(COMPONENT_PERIOD_KEY, r"\[[^\]]*\]")
    for index, line in enumerate(lines):
        body, _ = split_line_ending(line)
        match = pattern.match(body)
        if not match:
            continue

        value = ast.literal_eval(match.group("value"))
        if not isinstance(value, (list, tuple)) or len(value) < 2:
            raise ValueError(f"{COMPONENT_PERIOD_KEY} must be a 2-item list")

        start_years = list(iter_years(value[0]))
        end_years = list(iter_years(value[1]))
        if not start_years or not end_years:
            raise ValueError(f"{COMPONENT_PERIOD_KEY} must contain valid years")

        return index, start_years[0], end_years[-1]
    return None


def replace_component_period(lines: List[str], line_index: int, start_year: int, end_year: int) -> bool:
    pattern = assignment_pattern(COMPONENT_PERIOD_KEY, r"\[[^\]]*\]")
    body, ending = split_line_ending(lines[line_index])
    match = pattern.match(body)
    if not match:
        return False

    new_value = f"[{start_year}, {end_year}]"
    if match.group("value") == new_value:
        return False

    lines[line_index] = f"{match.group('prefix')}{new_value}{match.group('suffix')}{ending}"
    return True


def clamp(value: int, lower: int, upper: int) -> int:
    return min(max(value, lower), upper)


def simufiles_to_compare_length(value: Any) -> int:
    if isinstance(value, (list, tuple)):
        return len(value)
    raise ValueError(f"{SIMUFILES_KEY} must be a list/tuple of (file, col) pairs")


def scf_count_from_observation(observation: Any) -> Tuple[int, Optional[str]]:
    if not isinstance(observation, dict):
        return 0, f"{OBSERVATION_KEY} must be a dict"

    scf_numbers = []
    for key in observation:
        match = SCF_KEY_RE.match(str(key).strip())
        if match:
            scf_numbers.append(int(match.group(1)))

    if not scf_numbers:
        return 0, None

    scf_numbers = sorted(set(scf_numbers))
    expected = list(range(1, scf_numbers[-1] + 1))
    if scf_numbers != expected:
        return 0, "SCF keys must be continuous from scf1 to scfN; found {}".format(
            ", ".join("scf{}".format(number) for number in scf_numbers)
        )

    return len(scf_numbers), None


def check_year_ranges(path: Path, write: bool = True) -> CheckResult:
    path = Path(path)
    messages: List[str] = []
    errors: List[str] = []

    try:
        original, encoding = read_text(path)
    except Exception as exc:
        return CheckResult(path, False, False, [f"cannot read file ({exc})"], [])

    original_before_fixes = original
    lines = original.splitlines(keepends=True)
    schema_errors, schema_notes = preprocess_cfg_schema_errors(path)
    if schema_errors:
        return CheckResult(path, False, False, schema_errors, [])
    messages.extend(schema_notes)
    pg_log_names, tlapse_log_names = log_downscale_parameters_in_tpl(path, original)
    if pg_log_names:
        if not has_assignment(original, GRADIENT_DOWNSCALE_FLAG_KEY):
            errors.append(
                f"missing {GRADIENT_DOWNSCALE_FLAG_KEY} while calibrated PG parameter(s) exist: "
                + ", ".join(pg_log_names)
            )
        elif set_assignment_value(lines, GRADIENT_DOWNSCALE_FLAG_KEY, 1):
            messages.append(
                f"{GRADIENT_DOWNSCALE_FLAG_KEY}: set to 1 for calibrated PG parameter(s) "
                + ", ".join(pg_log_names)
            )
            original = "".join(lines)
            if write:
                path.write_bytes(original.encode(encoding))
    if tlapse_log_names:
        if not has_assignment(original, TEMPERATURE_DOWNSCALE_FLAG_KEY):
            errors.append(
                f"missing {TEMPERATURE_DOWNSCALE_FLAG_KEY} while calibrated TLAPSE parameter exists: "
                + ", ".join(tlapse_log_names)
            )
        elif set_assignment_value(lines, TEMPERATURE_DOWNSCALE_FLAG_KEY, 1):
            messages.append(
                f"{TEMPERATURE_DOWNSCALE_FLAG_KEY}: set to 1 for calibrated TLAPSE parameter "
                + ", ".join(tlapse_log_names)
            )
            original = "".join(lines)
            if write:
                path.write_bytes(original.encode(encoding))

    if cfg_yes_no_value(original, PREPARE_CALIBRATION_FILES_KEY, default=True) is False:
        updated = "".join(lines)
        changed = updated != original_before_fixes
        if changed and write and not errors:
            path.write_bytes(updated.encode(encoding))
        messages.append(f"{PREPARE_CALIBRATION_FILES_KEY}=no")
        return CheckResult(path, changed, True, errors, messages)

    if not has_assignment(original, OBSERVATION_KEY):
        updated = "".join(lines)
        changed = updated != original_before_fixes
        if changed and write and not errors:
            path.write_bytes(updated.encode(encoding))
        if not changed:
            messages.append(f"no {OBSERVATION_KEY}")
        return CheckResult(path, changed, not changed, errors, messages)

    try:
        observation = parse_assignment_literal(original, OBSERVATION_KEY)
    except Exception as exc:
        return CheckResult(path, False, False, [f"cannot parse {OBSERVATION_KEY} ({exc})"], [])

    if not isinstance(observation, dict):
        return CheckResult(path, False, False, [f"{OBSERVATION_KEY} must be a dict"], [])

    observation_years = sorted(set(observation_window_years(observation)))
    # The validation windows (reported, not calibrated) must be simulated too.
    if observation_years and has_assignment(original, VALIDATION_KEY):
        try:
            validation = parse_assignment_literal(original, VALIDATION_KEY)
        except Exception as exc:
            return CheckResult(path, False, False, [f"cannot parse {VALIDATION_KEY} ({exc})"], [])
        if isinstance(validation, dict) and validation:
            observation_years = sorted(set(observation_years) | set(observation_window_years(validation)))
    if not observation_years:
        return CheckResult(path, False, False, [f"no valid years in {OBSERVATION_KEY}"], [])

    try:
        simufiles_to_compare = parse_assignment_literal(original, SIMUFILES_KEY)
        observation_count = len(observation)
        simufiles_count = simufiles_to_compare_length(simufiles_to_compare)
        if observation_count != simufiles_count:
            errors.append(
                f"{OBSERVATION_KEY} has {observation_count} item(s), "
                f"but {SIMUFILES_KEY} has {simufiles_count} item(s)"
            )
    except KeyError:
        errors.append(f"missing {SIMUFILES_KEY}")
    except Exception as exc:
        errors.append(f"cannot parse {SIMUFILES_KEY} ({exc})")

    required_ys = observation_years[0]
    required_ye = observation_years[-1]
    preferred_bounds: Optional[Tuple[int, int]] = None

    scf_count, scf_error = scf_count_from_observation(observation)
    if scf_error:
        errors.append(scf_error)
    elif scf_count:
        bands_error = statistic_bands_number_error(lines, scf_count)
        if bands_error:
            errors.append(bands_error)

    # Outputs start spinupyears after the start year and must cover every observation window.
    spinup_assignment = find_int_assignment(lines, "spinupyears")
    spinup_years = max(0, spinup_assignment[1]) if spinup_assignment else 0

    for start_key, end_key in YEAR_KEY_PAIRS:
        start_assignment = find_int_assignment(lines, start_key)
        end_assignment = find_int_assignment(lines, end_key)
        if not start_assignment and not end_assignment:
            continue
        if not start_assignment or not end_assignment:
            errors.append(f"found only one of {start_key}/{end_key}")
            continue

        _, current_ys = start_assignment
        _, current_ye = end_assignment
        new_ys = min(current_ys, required_ys - spinup_years)
        new_ye = max(current_ye, required_ye)

        if replace_int_assignment(lines, start_key, new_ys):
            messages.append(f"{start_key}: {current_ys} -> {new_ys}")
        if replace_int_assignment(lines, end_key, new_ye):
            messages.append(f"{end_key}: {current_ye} -> {new_ye}")

        if preferred_bounds is None:
            preferred_bounds = (new_ys, new_ye)

    if preferred_bounds is None:
        errors.append("no numeric ys/ye or startyear/endyear")

    if preferred_bounds is not None:
        final_ys, final_ye = preferred_bounds
        try:
            component_period = find_component_period(lines)
        except Exception as exc:
            errors.append(str(exc))
        else:
            if component_period is not None:
                line_index, period_ys, period_ye = component_period
                output_ys = final_ys + spinup_years
                new_period_ys = clamp(period_ys, output_ys, final_ye)
                new_period_ye = clamp(period_ye, output_ys, final_ye)
                if new_period_ys > new_period_ye:
                    new_period_ys, new_period_ye = output_ys, final_ye

                if replace_component_period(lines, line_index, new_period_ys, new_period_ye):
                    messages.append(
                        f"{COMPONENT_PERIOD_KEY}: "
                        f"[{period_ys}, {period_ye}] -> [{new_period_ys}, {new_period_ye}]"
                    )

        # forcing_cut must cover the final simulation years.
        try:
            forcing_cut = parse_assignment_literal("".join(lines), "forcing_cut")
        except KeyError:
            forcing_cut = None
        except Exception as exc:
            errors.append(f"cannot parse forcing_cut ({exc})")
            forcing_cut = None
        if isinstance(forcing_cut, (list, tuple)) and len(forcing_cut) == 2:
            cut_ys, cut_ye = int(forcing_cut[0]), int(forcing_cut[1])
            new_cut = [min(cut_ys, final_ys), max(cut_ye, final_ye)]
            if new_cut != [cut_ys, cut_ye] and set_assignment_value(lines, "forcing_cut", new_cut):
                messages.append(f"forcing_cut: [{cut_ys}, {cut_ye}] -> {new_cut}")

    updated = "".join(lines)
    changed = updated != original_before_fixes
    if changed and write and not errors:
        path.write_bytes(updated.encode(encoding))

    return CheckResult(path, changed, False, errors, messages)


def iter_cfg_tpl_files(root: Path, recursive: bool = True) -> Iterable[Path]:
    candidates = root.rglob("*") if recursive else root.glob("*")
    for path in sorted(candidates):
        if path.is_file() and path.suffix.lower() in FILE_SUFFIXES:
            yield path


def check_path(target: Path, write: bool = True, recursive: bool = True) -> List[CheckResult]:
    target = Path(target)
    if target.is_file():
        return [check_year_ranges(target, write=write)]
    if target.is_dir():
        return [check_year_ranges(path, write=write) for path in iter_cfg_tpl_files(target, recursive)]
    return [CheckResult(target, False, False, [f"path does not exist: {target}"], [])]


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run SPHY preprocess preflight checks.")
    parser.add_argument("target", help="A .cfg/.tpl file or a folder containing .cfg/.tpl files.")
    parser.add_argument("--dry-run", action="store_true", help="Show fixes without writing files.")
    parser.add_argument("--no-recursive", action="store_true", help="Do not scan subfolders.")
    return parser


def print_banner(title: str) -> None:
    line = "=" * 84
    print(line)
    print(f"== {title}")
    print(line)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    results = check_path(
        Path(args.target),
        write=not args.dry_run,
        recursive=not args.no_recursive,
    )

    mode = "DRY RUN - no files will be changed" if args.dry_run else "AUTO FIX ENABLED"
    print_banner(f"PRE-RUN CFG/TPL CHECK ({mode})")
    print(f"== Target: {Path(args.target)}")

    if not results:
        print("== No .cfg or .tpl files found.")
        print_banner("PRE-RUN CFG/TPL CHECK FINISHED")
        return 0

    changed_count = 0
    error_count = 0
    for result in results:
        if result.changed:
            changed_count += 1
        if not result.ok:
            error_count += 1
        print(f"== CHECK: {result.path}")
        print(f"== RESULT: {result.summary()}")

    action = "would update" if args.dry_run else "updated"
    print_banner(
        f"PRE-RUN CFG/TPL CHECK FINISHED: "
        f"{len(results)} file(s) checked, {changed_count} file(s) {action}, "
        f"{error_count} error(s)"
    )
    if not args.dry_run:
        # Log next to the checked files.
        target = Path(args.target)
        log_dir = target if target.is_dir() else target.parent
        log_path = log_dir / "preflight_cfg_check.log"
        try:
            with log_path.open("a", encoding="utf-8") as handle:
                handle.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] preflight cfg/tpl check ({mode})\n")
                for result in results:
                    handle.write(f"  {result.path}: {result.summary()}\n")
                handle.write(f"  {len(results)} file(s) checked, {changed_count} {action}, {error_count} error(s)\n")
        except OSError as exc:
            print(f"== WARNING: could not write {log_path}: {exc}")
        else:
            print(f"== Log: {log_path}")
    return 1 if error_count else 0


if __name__ == "__main__":
    raise SystemExit(main())

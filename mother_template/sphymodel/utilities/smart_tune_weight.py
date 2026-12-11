#!/usr/bin/env python3
"""Smart Tune: observation-weight controller between PEST++ GLM rounds.

After a round it reads the calibration run report, selects the row that best meets
the [Calibration] smart-tune targets, raises the weight of an unmet observation
group and can submit the next round.
"""

from __future__ import annotations

import argparse
import ast
import base64
import configparser
import contextlib
import copy
import csv
import getpass
try:
    import fcntl
except ImportError:  # Windows local calibration
    fcntl = None
    import msvcrt
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

# Sibling modules of Runmodel/utilities, whatever the working directory.
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import smart_tune_defaults  # noqa: E402  (single source of the [Calibration] smart-tune-* defaults)
import calibration_names  # noqa: E402  (calibration file and folder names)


def _default_text(option: str) -> str:
    return smart_tune_defaults.default(option)


def _default_number(option: str) -> float:
    text = _default_text(option).strip().lower()
    return math.sqrt(2.0) if text == "sqrt2" else float(text)


STATE_FILE = "smart_tune_state.json"
SUMMARY_FILE = "smart_tune_summary.json"
NEXT_ROUND_SCRIPT = "smart_tune_next_round.sh"
# Seconds before each further sbatch of the next round: a busy Slurm controller can stop answering for minutes.
NEXT_ROUND_SUBMIT_DELAYS = (30, 60, 120, 240)
NEXT_ROUND_SLURM_TIMEOUT = 120
NEXT_ROUND_LOG_DIR = "slurm_logs"
BEST_CANDIDATE_FILE = "smart_tune_best_candidate.json"
BEST_PARAMETERS_FILE = "smart_tune_best_parameters.csv"
RUNOFF_PARAMETERS_FILE = "smart_tune_runoff_parameters.csv"
COMPROMISE_PARAMETERS_FILE = "smart_tune_compromise_parameters.csv"
FINAL_CONFIG_FILE = "smart_tune_final_config.cfg"
FINAL_CONFIG_MANIFEST_FILE = "smart_tune_final_config.json"
FINAL_CONFIG_BACKUP_FILE = "standard_global.before_smart_tune.cfg"
ADAPTIVE_VERSION = 3
# Defaults of smart-tune-wr-search-floor and smart-tune-wr-repair-reserved-rounds (smart_tune_defaults.py).
WR_SEARCH_FLOOR = _default_number("smart-tune-wr-search-floor")
WR_REPAIR_RESERVED_ROUNDS = int(_default_number("smart-tune-wr-repair-reserved-rounds"))
TRANSACTION_FILE = "smart_tune_transaction.json"
ROUND_FILES = ("standard_global.tpl", "tsprocpest.dat", "parameter.csv", STATE_FILE, SUMMARY_FILE, BEST_CANDIDATE_FILE, BEST_PARAMETERS_FILE, RUNOFF_PARAMETERS_FILE, COMPROMISE_PARAMETERS_FILE, FINAL_CONFIG_FILE, FINAL_CONFIG_MANIFEST_FILE)

YES_VALUES = {"1", "true", "yes", "y", "on"}
NO_VALUES = {"0", "false", "no", "n", "off", ""}

TARGET_RE = re.compile(
    r"^\s*(?:(abs)\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)|"
    r"([A-Za-z_][A-Za-z0-9_]*))\s*(>=|<=|==|>|<)\s*"
    r"([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s*$",
    re.IGNORECASE,
)


class SmartTuneError(RuntimeError):
    pass


def read_text(path: Path) -> Tuple[str, str]:
    data = path.read_bytes()
    for encoding in ("utf-8", "utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise UnicodeDecodeError("utf-8", data, 0, min(1, len(data)), "Cannot decode file")


def write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    path.write_bytes(text.encode(encoding))


def load_run_config(pest_path: Path) -> Tuple[configparser.RawConfigParser, Path, str]:
    cfg_path = pest_path / "standard_global.tpl"
    if not cfg_path.is_file():
        raise SmartTuneError("Missing standard_global.tpl: {}".format(cfg_path))
    text, encoding = read_text(cfg_path)
    lines = text.splitlines(keepends=True)
    if lines and lines[0].strip().lower().startswith("ptf"):
        text = "".join(lines[1:])
    parser = configparser.RawConfigParser()
    parser.optionxform = str
    parser.read_string(text)
    return parser, cfg_path, encoding


def get_option(
    config: configparser.RawConfigParser,
    section: str,
    names: Sequence[str],
    default: Optional[str] = None,
) -> Optional[str]:
    if not config.has_section(section):
        return default
    for name in names:
        if config.has_option(section, name):
            return config.get(section, name)
    lower_names = {name.lower() for name in names}
    for key, value in config.items(section):
        if key.lower() in lower_names:
            return value
    return default


def parse_bool(value: Optional[str], default: bool = False) -> bool:
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in YES_VALUES:
        return True
    if text in NO_VALUES:
        return False
    raise SmartTuneError("Invalid boolean value: {}".format(value))


def parse_literal_list(value: Optional[str], option_name: str) -> List[str]:
    if value is None or not str(value).strip():
        raise SmartTuneError("{} is required when smart-tune-weight is enabled.".format(option_name))
    text = str(value).strip()
    try:
        parsed = json.loads(text)
    except Exception:
        try:
            parsed = ast.literal_eval(text)
        except Exception as exc:
            raise SmartTuneError("{} must be a list: {}".format(option_name, text)) from exc
    if not isinstance(parsed, (list, tuple)):
        raise SmartTuneError("{} must be a list.".format(option_name))
    return [str(item).strip() for item in parsed if str(item).strip()]


def parse_literal_float_map(
    value: Optional[str],
    option_name: str,
    targets: Sequence[Dict[str, object]],
    default: object,
) -> Dict[str, float]:
    fields = [str(target["field"]) for target in targets]
    defaults = default if isinstance(default, dict) else {field: float(default) for field in fields}
    if value is None or not str(value).strip():
        return dict(defaults)
    text = str(value).strip()
    try:
        parsed = json.loads(text)
    except Exception:
        try:
            parsed = ast.literal_eval(text)
        except Exception as exc:
            raise SmartTuneError("{} must be a dict or list: {}".format(option_name, text)) from exc
    if isinstance(parsed, dict):
        lookup = {str(key): float(val) for key, val in parsed.items()}
        return {
            field: float(lookup.get(field, lookup.get(str(target["text"]), defaults[field])))
            for field, target in zip(fields, targets)
        }
    if isinstance(parsed, (list, tuple)):
        if len(parsed) != len(fields):
            raise SmartTuneError(
                "{} length ({}) does not match target count ({}).".format(
                    option_name,
                    len(parsed),
                    len(fields),
                )
            )
        return {field: float(val) for field, val in zip(fields, parsed)}
    raise SmartTuneError("{} must be a dict or list.".format(option_name))


def parse_float_option(
    config: configparser.RawConfigParser,
    names: Sequence[str],
    default: float,
) -> float:
    value = get_option(config, "Calibration", names, None)
    if value is None:
        return default
    text = str(value).strip().lower()
    if text == "sqrt2":
        return math.sqrt(2.0)
    try:
        return float(text)
    except ValueError as exc:
        raise SmartTuneError("Invalid numeric option {}: {}".format(names[0], value)) from exc


def parse_int_option(
    config: configparser.RawConfigParser,
    names: Sequence[str],
    default: int,
) -> int:
    value = get_option(config, "Calibration", names, None)
    if value is None:
        return default
    try:
        return int(str(value).strip())
    except ValueError as exc:
        raise SmartTuneError("Invalid integer option {}: {}".format(names[0], value)) from exc


def parse_observation_windows(config: configparser.RawConfigParser) -> Dict[str, object]:
    raw = get_option(config, "Calibration", ["observation_sheetname_date"])
    if raw is None:
        raise SmartTuneError("[Calibration].observation_sheetname_date is missing.")
    try:
        parsed = ast.literal_eval(raw)
    except Exception as exc:
        raise SmartTuneError("Invalid observation_sheetname_date: {}".format(raw)) from exc
    if not isinstance(parsed, dict):
        raise SmartTuneError("observation_sheetname_date must be a dictionary.")
    return {str(key): value for key, value in parsed.items()}


def parse_observation_weights(config: configparser.RawConfigParser, names: Sequence[str]) -> Dict[str, float]:
    raw = get_option(config, "Calibration", ["observation_weight"])
    if raw is None:
        raise SmartTuneError("[Calibration].observation_weight is missing.")
    try:
        parsed = ast.literal_eval(raw)
    except Exception as exc:
        raise SmartTuneError("Invalid observation_weight: {}".format(raw)) from exc
    if isinstance(parsed, dict):
        weights = {str(key): float(value) for key, value in parsed.items()}
    elif isinstance(parsed, (list, tuple)):
        if len(parsed) != len(names):
            raise SmartTuneError(
                "observation_weight length ({}) does not match observation count ({}).".format(
                    len(parsed), len(names)
                )
            )
        weights = {name: float(value) for name, value in zip(names, parsed)}
    else:
        raise SmartTuneError("observation_weight must be a list or dictionary.")
    return weights


def format_float(value: float) -> str:
    return "{:.12g}".format(float(value))


def update_config_observation_weights(
    cfg_path: Path,
    observation_names: Sequence[str],
    weights: Dict[str, float],
) -> None:
    # Rewrite only the weight line so template comments and key case survive.
    text, encoding = read_text(cfg_path)
    lines = text.splitlines(keepends=True)
    newline = "\r\n" if "\r\n" in text else "\n"
    if lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += newline
    ordered = [float(weights[name]) for name in observation_names]
    value = repr([float(format_float(value)) for value in ordered])
    section_re = re.compile(r"^\s*\[([^\]]+)\]\s*$")
    option_re = re.compile(r"^(\s*observation_weight)\s*[=:]", re.IGNORECASE)
    headers = [(i, section_re.match(line)) for i, line in enumerate(lines)]
    start = next((i for i, match in headers if match and match.group(1).strip() == "Calibration"), None)
    if start is None:
        lines += [newline, "[Calibration]" + newline, "observation_weight = " + value + newline]
    else:
        end = next((i for i in range(start + 1, len(lines)) if section_re.match(lines[i])), len(lines))
        hit = next((i for i in range(start + 1, end) if option_re.match(lines[i])), None)
        if hit is None:
            lines.insert(end, "observation_weight = " + value + newline)
        else:
            stop = hit + 1
            while stop < end and lines[stop][:1] in (" ", "\t") and lines[stop].strip():
                stop += 1
            lines[hit:stop] = [option_re.match(lines[hit]).group(1).strip() + " = " + value + newline]
    write_text(cfg_path, "".join(lines), encoding)


def update_tsprocpest_weights(tsprocpest_path: Path, weights: Dict[str, float]) -> None:
    if not tsprocpest_path.is_file():
        raise SmartTuneError("Missing tsprocpest.dat: {}".format(tsprocpest_path))
    text, encoding = read_text(tsprocpest_path)
    lines = text.splitlines(keepends=True)
    updated: List[str] = []
    current_obs: Optional[str] = None
    changed = 0
    obs_re = re.compile(r"^(\s*OBSERVATION_SERIES_NAME\s+)(\S+)(.*)$", re.IGNORECASE)
    weight_re = re.compile(r"^(\s*SERIES_WEIGHTS_EQUATION\s+)(\S+)(.*)$", re.IGNORECASE)
    for line in lines:
        obs_match = obs_re.match(line.rstrip("\r\n"))
        if obs_match:
            current_obs = obs_match.group(2)
            updated.append(line)
            continue
        weight_match = weight_re.match(line.rstrip("\r\n"))
        if weight_match and current_obs in weights:
            line_end = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
            updated.append(
                "{}{}{}{}".format(
                    weight_match.group(1),
                    format_float(weights[current_obs]),
                    weight_match.group(3),
                    line_end,
                )
            )
            changed += 1
            continue
        updated.append(line)
    if changed == 0:
        raise SmartTuneError("No SERIES_WEIGHTS_EQUATION entries were updated in tsprocpest.dat.")
    write_text(tsprocpest_path, "".join(updated), encoding)


def read_report(report_path: Path) -> Tuple[List[str], List[Dict[str, str]]]:
    if not report_path.is_file():
        raise SmartTuneError("Report file not found: {}".format(report_path))
    with report_path.open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames or []
        rows = list(reader)
    if not fieldnames:
        raise SmartTuneError("Report has no header: {}".format(report_path))
    if not rows:
        raise SmartTuneError("Report has no rows: {}".format(report_path))
    return fieldnames, rows


def parse_target(text: str) -> Dict[str, object]:
    match = TARGET_RE.match(text)
    if not match:
        raise SmartTuneError(
            "Invalid smart tune target '{}'. Expected format like TR1_NSE >= 0.85 "
            "or gmb_mean_adjusted_mae <= 0.2.".format(text)
        )
    transform = "abs" if match.group(1) else ""
    field = match.group(2) or match.group(3)
    return {
        "text": text,
        "field": field,
        "transform": transform,
        "op": match.group(4),
        "threshold": float(match.group(5)),
    }


def expand_scf_targets(
    targets: List[Dict[str, object]],
    priority: List[str],
    active_names: Sequence[str],
) -> Tuple[List[Dict[str, object]], List[str]]:
    """Copy the scf1 targets/priority to every other calibrated SCF band that has none."""
    scf_names = smart_tune_defaults.scf_group_names(active_names)
    if len(scf_names) <= 1 or "scf1" not in scf_names:
        return targets, priority
    fields = {str(target["field"]) for target in targets}
    added_targets: List[Dict[str, object]] = []
    added_groups: List[str] = []
    for target in list(targets):
        text = str(target["text"])
        if not smart_tune_defaults._SCF1_TOKEN_RE.search(str(target["field"])):
            continue
        for name in scf_names[1:]:
            clone_text = smart_tune_defaults._SCF1_TOKEN_RE.sub(name, text)
            clone = parse_target(clone_text)
            if str(clone["field"]) in fields:
                continue
            added_targets.append(clone)
            fields.add(str(clone["field"]))
            if name not in added_groups:
                added_groups.append(name)
    if not added_targets:
        return targets, priority
    expanded_priority = list(priority)
    if "scf1" in expanded_priority:
        position = expanded_priority.index("scf1") + 1
        for name in scf_names[1:]:
            if name not in expanded_priority:
                expanded_priority.insert(position, name)
                position += 1
    print("Smart Tune: the scf1 target(s) were copied to {} (SCF bands in observation_sheetname_date "
          "without a target). Write them into [Calibration] smart-tune-targets to make this explicit."
          .format(", ".join(added_groups)))
    return list(targets) + added_targets, expanded_priority


def expand_gmb_targets(targets, priority, active_names):
    """gmb_mean targets/priority -> every glacier group gmb1..gmbN of a user GMB table."""
    texts = smart_tune_defaults.expand_gmb_entries(
        "smart-tune-targets", json.dumps([str(t["text"]) for t in targets]), active_names)
    order = smart_tune_defaults.expand_gmb_entries("smart-tune-priority", json.dumps(list(priority)), active_names)
    return [parse_target(text) for text in json.loads(texts)], json.loads(order)


def target_group(field: str, priority: Sequence[str], observation_names: Sequence[str]) -> str:
    lower = field.lower()
    candidates = list(priority) + [name for name in observation_names if name not in priority]
    for name in sorted(candidates, key=lambda item: -len(str(item))):
        if lower.startswith(str(name).lower()):
            return str(name)
    return field.split("_", 1)[0]


def expand_runoff_targets(targets, priority, active_names):
    """Copy station-1 targets to every positive-weight runoff station without its own."""
    fields = {str(t['field']) for t in targets}
    expanded, ordering = list(targets), list(priority)
    for family in ('TR', 'WR'):
        names = sorted((name for name in active_names if re.fullmatch(family + r'\d+', name)),
                       key=lambda name: int(name[2:]))
        for target in targets:
            if not str(target['field']).startswith(family + '1_'):
                continue
            for name in names:
                clone = parse_target(re.sub(r'\b' + family + r'1_', name + '_', str(target['text'])))
                if clone['field'] not in fields:
                    expanded.append(clone)
                    fields.add(clone['field'])
        for name in names:
            if name not in ordering:
                ordering.append(name)
    return expanded, ordering


def to_float(value: object) -> float:
    if value is None:
        return float("nan")
    try:
        return float(str(value).strip())
    except Exception:
        return float("nan")


def violation(value: float, op: str, threshold: float, equality_tolerance: float) -> float:
    if not math.isfinite(value):
        return float("inf")
    if op == ">=":
        return max(0.0, threshold - value)
    if op == ">":
        return max(0.0, threshold - value + equality_tolerance)
    if op == "<=":
        return max(0.0, value - threshold)
    if op == "<":
        return max(0.0, value - threshold + equality_tolerance)
    if op == "==":
        return max(0.0, abs(value - threshold) - equality_tolerance)
    raise SmartTuneError("Unsupported operator: {}".format(op))


def target_score(
    row: Dict[str, str],
    targets: Sequence[Dict[str, object]],
    equality_tolerance: float,
) -> Tuple[float, ...]:
    scores = []
    for target in targets:
        value = to_float(row.get(str(target["field"])))
        if str(target.get("transform", "")).lower() == "abs" and math.isfinite(value):
            value = abs(value)
        scores.append(
            violation(
                value,
                str(target["op"]),
                float(target["threshold"]),
                equality_tolerance,
            )
        )
    return tuple(scores)


def default_target_scale(target: Dict[str, object]) -> float:
    field = str(target["field"]).lower()
    op = str(target["op"])
    threshold = abs(float(target["threshold"]))
    if "nse" in field or "kge" in field:
        return 0.05
    if "bias" in field or field.endswith("_mae"):
        if "scf" in field or "snow" in field:
            return 5.0
        if "gmb" in field or "glacier" in field:
            return 0.05
        return max(1.0, 0.1 * threshold)
    if op == "==" and threshold == 0.0:
        return 1.0
    return max(1.0e-6, 0.1 * max(1.0, threshold))


def target_scales_from_config(
    config: configparser.RawConfigParser,
    targets: Sequence[Dict[str, object]],
) -> Dict[str, float]:
    default_scales = json.loads(_default_text("smart-tune-target-scales"))
    defaults = {str(target["field"]): float(default_scales.get(str(target["field"]), default_target_scale(target)))
                for target in targets}
    raw = get_option(config, "Calibration", ["smart-tune-target-scales"])
    if raw is None or not str(raw).strip():
        return defaults
    parsed = parse_literal_float_map(raw, "smart-tune-target-scales", targets, defaults)
    for field, value in parsed.items():
        if value <= 0.0 or not math.isfinite(value):
            raise SmartTuneError("smart-tune-target-scales values must be positive finite numbers.")
        defaults[field] = value
    return defaults


def target_weights_from_config(
    config: configparser.RawConfigParser,
    targets: Sequence[Dict[str, object]],
) -> Dict[str, float]:
    weights = parse_literal_float_map(
        get_option(config, "Calibration", ["smart-tune-target-weights"]),
        "smart-tune-target-weights",
        targets,
        1.0,
    )
    for value in weights.values():
        if value < 0.0 or not math.isfinite(value):
            raise SmartTuneError("smart-tune-target-weights values must be non-negative finite numbers.")
    return weights


def scale_score(
    score: Sequence[float],
    targets: Sequence[Dict[str, object]],
    target_scales: Dict[str, float],
    target_weights: Dict[str, float],
) -> Tuple[float, ...]:
    scaled = []
    for item, target in zip(score, targets):
        field = str(target["field"])
        if not math.isfinite(item):
            scaled.append(float("inf"))
            continue
        scale = max(float(target_scales[field]), 1.0e-12)
        weight = float(target_weights.get(field, 1.0))
        scaled.append(weight * item / scale)
    return tuple(scaled)


def find_best_candidate(
    rows: Sequence[Dict[str, str]],
    targets: Sequence[Dict[str, object]],
    equality_tolerance: float,
    target_scales: Dict[str, float],
    target_weights: Dict[str, float],
) -> Tuple[int, Dict[str, str], Tuple[float, ...], Tuple[float, ...], float]:
    best_index = -1
    best_row: Optional[Dict[str, str]] = None
    best_score: Optional[Tuple[float, ...]] = None
    best_scaled_score: Optional[Tuple[float, ...]] = None
    best_total_score = float("inf")
    for index, row in enumerate(rows):
        score = target_score(row, targets, equality_tolerance)
        scaled_score = scale_score(score, targets, target_scales, target_weights)
        total_score = sum(scaled_score)
        record = to_float(row.get("RunRecordRow"))
        tie_breaker = int(record) if math.isfinite(record) else index + 1
        comparable = (
            total_score,
            max(scaled_score) if scaled_score else 0.0,
            *scaled_score,
            float(tie_breaker),
        )
        if best_score is None:
            best_index, best_row, best_score = index, row, score
            best_scaled_score = scaled_score
            best_total_score = total_score
            best_comparable = comparable
            continue
        if comparable < best_comparable:  # type: ignore[name-defined]
            best_index, best_row, best_score = index, row, score
            best_scaled_score = scaled_score
            best_total_score = total_score
            best_comparable = comparable
    if best_row is None or best_score is None or best_scaled_score is None:
        raise SmartTuneError("No report row could be evaluated.")
    return best_index, best_row, best_score, best_scaled_score, best_total_score


def target_satisfied(score: Sequence[float], equality_tolerance: float) -> bool:
    return all(math.isfinite(item) and item <= equality_tolerance for item in score)


def worst_failed_target(
    targets: Sequence[Dict[str, object]],
    score: Sequence[float],
    scaled_score: Sequence[float],
    equality_tolerance: float,
) -> Optional[Dict[str, object]]:
    candidates = []
    for index, (target, raw, scaled) in enumerate(zip(targets, score, scaled_score)):
        if not math.isfinite(raw) or raw > equality_tolerance:
            candidates.append((scaled if math.isfinite(scaled) else float("inf"), -index, target))
    if not candidates:
        return None
    return max(candidates, key=lambda item: (item[0], item[1]))[2]


def resolve_report_path(config: configparser.RawConfigParser, pest_path: Path) -> Path:
    raw = get_option(config, "Calibration", ["report_file"])
    if raw is None:
        raise SmartTuneError("[Calibration].report_file is missing.")
    report_path = Path(raw)
    if not report_path.is_absolute():
        report_path = pest_path / report_path
        if not report_path.is_file():
            report_path = pest_path.parent / raw
    return report_path


def read_parameter_initials(parameter_csv: Path) -> Optional[Dict[str, str]]:
    """{NAME: initial text} of parameter.csv, or None when the file is absent."""
    if not parameter_csv.is_file():
        return None
    with parameter_csv.open("r", newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    return {str(row.get("NAME", "")).strip(): str(row.get("initial", "")).strip()
            for row in rows if str(row.get("NAME", "")).strip()}


def file_sha256(path: Path) -> Optional[str]:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def load_state(pest_path: Path, weights: Dict[str, float]) -> Dict[str, object]:
    path = pest_path / STATE_FILE
    if path.is_file():
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    # Inputs of the regular calibration, restored by restore-base (clean scripts).
    return {
        "round": 0,
        "base_weights": {key: float(value) for key, value in weights.items()},
        "base_parameter_initials": read_parameter_initials(pest_path / "parameter.csv"),
        "attempts": {},
        "history": [],
    }


def save_state(pest_path: Path, state: Dict[str, object]) -> None:
    # Digest of parameter.csv as Smart Tune left it: restore-base keeps a file replaced afterwards.
    state["parameter_csv_sha256"] = file_sha256(pest_path / "parameter.csv")
    atomic_json(pest_path / STATE_FILE, state)


def atomic_bytes(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".smart_tune_", dir=str(path.parent))
    try:
        # mkstemp creates a private file; keep the permissions of the replaced file.
        mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def atomic_json(path: Path, value: object) -> None:
    atomic_bytes(path, json.dumps(value, indent=2, sort_keys=True).encode("utf-8"))


def begin_round_transaction(pest_path: Path) -> None:
    # Snapshot of the round inputs, restored after a failure or a killed process.
    snapshot = {
        name: base64.b64encode((pest_path / name).read_bytes()).decode("ascii")
        if (pest_path / name).is_file() else None
        for name in ROUND_FILES
    }
    atomic_json(pest_path / TRANSACTION_FILE, snapshot)


def recover_round_transaction(pest_path: Path) -> None:
    journal = pest_path / TRANSACTION_FILE
    if not journal.is_file():
        return
    snapshot = json.loads(journal.read_text(encoding="utf-8"))
    for name in ROUND_FILES:
        if name not in snapshot:
            continue
        data = snapshot[name]
        path = pest_path / name
        if data is None:
            if path.exists():
                path.unlink()
        else:
            atomic_bytes(path, base64.b64decode(data))
    journal.unlink()


from parameter_aliases import aliases_for as _aliases_for  # noqa: E402  (utilities/ is on sys.path)


def candidate_aliases(parameter_row: Dict[str, str]) -> Iterable[str]:
    """Report column names under which a parameter.csv row may appear."""
    name = (parameter_row.get("NAME") or "").strip()
    display = (parameter_row.get("names") or "").strip()
    return _aliases_for(name, display)


def row_value_case_insensitive(row: Dict[str, str], aliases: Iterable[str]) -> Optional[Tuple[str, float]]:
    lookup = {key.lower(): key for key in row}
    for alias in aliases:
        key = lookup.get(str(alias).lower())
        if key is None:
            continue
        value = to_float(row.get(key))
        if math.isfinite(value):
            return key, value
    return None


def derived_parameter_value(row: Dict[str, str], parameter_name: str) -> Optional[Tuple[str, float]]:
    lower = parameter_name.lower()
    if lower in ("ice_ratio", "deb_ratio"):
        direct = row_value_case_insensitive(row, [lower])
        if direct:
            return direct
    if lower == "ice_ratio":
        ddfg = row_value_case_insensitive(row, ["DDFG"])
        ddfs = row_value_case_insensitive(row, ["DDFS"])
        if ddfg and ddfs and ddfs[1] != 0:
            return "DDFG/DDFS", ddfg[1] / ddfs[1]
    if lower == "deb_ratio":
        ddfdg = row_value_case_insensitive(row, ["DDFDG"])
        ddfg = row_value_case_insensitive(row, ["DDFG"])
        if ddfdg and ddfg and ddfg[1] != 0:
            return "DDFDG/DDFG", ddfdg[1] / ddfg[1]
    return None


# PEST ratios whose report column holds the product (DDFG = DDFS * ice_ratio, DDFDG = DDFG * deb_ratio).
DERIVED_PARAMETERS = {"ice_ratio", "deb_ratio"}


def report_model_value(row: Dict[str, str], parameter_row: Dict[str, str]) -> Optional[Tuple[str, float]]:
    """(source column, model-space value) of one parameter.csv row in a report row."""
    name = (parameter_row.get("NAME") or parameter_row.get("names") or "").strip()
    match = derived_parameter_value(row, name)
    if match is None and name.lower() not in DERIVED_PARAMETERS:
        match = row_value_case_insensitive(row, candidate_aliases(parameter_row))
    return match


def model_value_to_pest_initial(parameter_row: Dict[str, str], model_value: float) -> float:
    scale = to_float(parameter_row.get("scale"))
    offset = to_float(parameter_row.get("offset"))
    if not math.isfinite(scale) or scale == 0:
        scale = 1.0
    if not math.isfinite(offset):
        offset = 0.0
    value = (model_value - offset) / scale
    low = to_float(parameter_row.get("low"))
    up = to_float(parameter_row.get("up"))
    if math.isfinite(low):
        value = max(value, low)
    if math.isfinite(up):
        value = min(value, up)
    return value


def update_parameter_csv_from_candidate(
    pest_path: Path, candidate: Dict[str, str], output_path: Optional[Path] = None,
) -> Dict[str, object]:
    parameter_csv = pest_path / "parameter.csv"
    if not parameter_csv.is_file():
        return {"updated": 0, "missing": [], "path": str(parameter_csv)}
    with parameter_csv.open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames or []
        rows = list(reader)
    if "initial" not in fieldnames:
        raise SmartTuneError("parameter.csv missing initial column: {}".format(parameter_csv))

    updated = 0
    missing: List[str] = []
    for parameter_row in rows:
        partrans = str(parameter_row.get("PARTRANS", "")).strip().lower()
        if partrans == "tied" or (partrans == "fixed" and output_path is None):
            continue
        label = (parameter_row.get("NAME") or parameter_row.get("names") or "").strip()
        if not label:
            continue
        match = report_model_value(candidate, parameter_row)
        if match is None:
            if partrans != "fixed":
                missing.append(label)
            continue
        _, model_value = match
        new_initial = model_value_to_pest_initial(parameter_row, model_value)
        old = str(parameter_row.get("initial", "")).strip()
        new = format_float(new_initial)
        if old != new:
            parameter_row["initial"] = new
            updated += 1

    if updated or output_path is not None:
        with (output_path or parameter_csv).open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
    return {"updated": updated, "missing": missing, "path": str(output_path or parameter_csv)}


def render_report_row_config(pest_path: Path, row: Dict[str, str]) -> str:
    """standard_global.tpl (without the ptf header) filled with the model values of one report row.

    Fixed and tied parameters missing from the row keep their parameter.csv value.
    """
    template_path = pest_path / "standard_global.tpl"
    parameter_csv = pest_path / "parameter.csv"
    for path in (template_path, parameter_csv):
        if not path.is_file():
            raise SmartTuneError("Missing {}".format(path))
    with parameter_csv.open("r", newline="", encoding="utf-8-sig") as stream:
        parameter_rows = list(csv.DictReader(stream))
    values: Dict[str, str] = {}
    missing = []
    for parameter_row in parameter_rows:
        name = (parameter_row.get("NAME") or parameter_row.get("names") or "").strip()
        if not name:
            continue
        match = report_model_value(row, parameter_row)
        if match is not None:
            value = match[1]
        elif str(parameter_row.get("PARTRANS", "")).strip().lower() in ("fixed", "tied"):
            scale = to_float(parameter_row.get("scale"))
            offset = to_float(parameter_row.get("offset"))
            value = (to_float(parameter_row.get("initial")) * (scale if math.isfinite(scale) else 1.0)
                     + (offset if math.isfinite(offset) else 0.0))
        else:
            missing.append(name)
            continue
        if not math.isfinite(value):
            raise SmartTuneError("Non-finite value for parameter {}".format(name))
        values[name.upper()] = format_float(value)
    if missing:
        raise SmartTuneError("Report row {} lacks the adjustable parameters: {}".format(
            row.get("RunRecordRow", "?"), ", ".join(missing)))
    lines = read_text(template_path)[0].splitlines(keepends=True)
    if not lines or not lines[0].strip().lower().startswith("ptf"):
        raise SmartTuneError("standard_global.tpl is missing its PEST template header")
    header = lines.pop(0).strip().split()
    delimiter = header[1] if len(header) > 1 else "@"
    token_re = re.compile(re.escape(delimiter) + r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*" + re.escape(delimiter))
    text = "".join(lines)
    unresolved = sorted({match.group(1) for match in token_re.finditer(text) if match.group(1).upper() not in values})
    if unresolved:
        raise SmartTuneError("parameter.csv cannot resolve template tokens: {}".format(", ".join(unresolved)))
    return token_re.sub(lambda match: values[match.group(1).upper()], text)


def render_final_model_config(pest_path: Path, parameter_path: Path, selected_row: object, install: bool = False) -> Dict[str, object]:
    """Write the selected candidate as smart_tune_final_config.cfg.

    install=True (smart-tune-install-final = yes) also replaces Runmodel/standard_global.cfg,
    after a one-time backup standard_global.before_smart_tune.cfg.
    """
    pest_path = pest_path.resolve()
    parameter_path = parameter_path.resolve()
    template_path = pest_path / "standard_global.tpl"
    if not template_path.is_file():
        raise SmartTuneError("Missing standard_global.tpl: {}".format(template_path))
    if not parameter_path.is_file():
        raise SmartTuneError("Missing selected parameter file: {}".format(parameter_path))

    with parameter_path.open("r", newline="", encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream))
    values: Dict[str, str] = {}
    for row in rows:
        name = (row.get("NAME") or row.get("names") or "").strip()
        if not name:
            continue
        initial = to_float(row.get("initial"))
        scale = to_float(row.get("scale"))
        offset = to_float(row.get("offset"))
        if not math.isfinite(initial):
            raise SmartTuneError("Non-finite selected value for parameter {}".format(name))
        if not math.isfinite(scale):
            scale = 1.0
        if not math.isfinite(offset):
            offset = 0.0
        model_value = initial * scale + offset
        if not math.isfinite(model_value):
            raise SmartTuneError("Non-finite model value for parameter {}".format(name))
        values[name.upper()] = format_float(model_value)

    template_text, _ = read_text(template_path)
    lines = template_text.splitlines(keepends=True)
    if not lines or not lines[0].strip().lower().startswith("ptf"):
        raise SmartTuneError("standard_global.tpl is missing its PEST template header")
    header = lines.pop(0).strip().split()
    delimiter = header[1] if len(header) > 1 else "@"
    token_re = re.compile(re.escape(delimiter) + r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*" + re.escape(delimiter))
    missing = sorted({match.group(1) for match in token_re.finditer("".join(lines))
                      if match.group(1).upper() not in values})
    if missing:
        raise SmartTuneError("Selected parameters cannot resolve template tokens: {}".format(", ".join(missing)))
    rendered_lines = [token_re.sub(lambda match: values[match.group(1).upper()], line) for line in lines]
    captured_path = (pest_path.parent / calibration_names.SIMU_DIR / pest_path.name
                     / (str(int(selected_row)) + "_parameters.cfg"))
    captured: Optional[configparser.RawConfigParser] = None
    if captured_path.is_file():
        # The captured cfg has lower-case keys (default optionxform).
        captured = configparser.RawConfigParser()
        captured.read(captured_path, encoding="utf-8")
        section = ""
        for index, template_line in enumerate(lines):
            stripped = template_line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                section = stripped[1:-1]
                continue
            if not token_re.search(template_line) or "=" not in template_line or not section:
                continue
            option = template_line.split("=", 1)[0].strip()
            if captured.has_option(section, option):
                prefix = rendered_lines[index].split("=", 1)[0]
                newline = "\n" if rendered_lines[index].endswith("\n") else ""
                rendered_lines[index] = "{}= {}{}".format(prefix, captured.get(section, option), newline)
    rendered = "".join(rendered_lines)
    model_path = pest_path.parent / "standard_global.cfg"
    backup_path = pest_path.parent / FINAL_CONFIG_BACKUP_FILE
    baseline_path = backup_path if backup_path.is_file() else model_path
    if baseline_path.is_file():
        candidate_config = configparser.RawConfigParser()
        candidate_config.optionxform = str
        candidate_config.read_string(rendered)
        parameter_options: Dict[Tuple[str, str], str] = {}
        section = ""
        for template_line in lines:
            stripped = template_line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                section = stripped[1:-1]
            elif token_re.search(template_line) and "=" in template_line and section:
                option = template_line.split("=", 1)[0].strip()
                if candidate_config.has_option(section, option):
                    parameter_options[(section.lower(), option.lower())] = candidate_config.get(section, option)
        baseline_text, _ = read_text(baseline_path)
        portable_lines = baseline_text.splitlines(keepends=True)
        section = ""
        replaced: set[Tuple[str, str]] = set()
        for index, baseline_line in enumerate(portable_lines):
            stripped = baseline_line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                section = stripped[1:-1].lower()
                continue
            if "=" not in baseline_line or not section:
                continue
            option = baseline_line.split("=", 1)[0].strip().lower()
            key = (section, option)
            if key in parameter_options:
                prefix = baseline_line.split("=", 1)[0]
                newline = "\n" if baseline_line.endswith("\n") else ""
                portable_lines[index] = "{}= {}{}".format(prefix, parameter_options[key], newline)
                replaced.add(key)
        missing_options = sorted(set(parameter_options) - replaced)
        if missing_options:
            raise SmartTuneError("Ordinary model config lacks calibrated options: {}".format(missing_options))
        rendered = "".join(portable_lines)
    if token_re.search(rendered):
        raise SmartTuneError("Unresolved PEST template token remains in final model config")

    final_path = pest_path / FINAL_CONFIG_FILE
    atomic_bytes(final_path, rendered.encode("utf-8"))
    if install:
        if model_path.is_file() and not backup_path.exists():
            atomic_bytes(backup_path, model_path.read_bytes())
        atomic_bytes(model_path, rendered.encode("utf-8"))
    manifest = {
        "selected_run_record_row": int(selected_row),
        "parameter_file": parameter_path.name,
        "final_config_file": final_path.name,
        "installed_model_config": model_path.name if install else None,
        "backup_file": backup_path.name if backup_path.is_file() else None,
        "sha256": hashlib.sha256(rendered.encode("utf-8")).hexdigest(),
        "parameter_count": len(values),
        "captured_candidate_config": str(captured_path.name) if captured is not None else None,
    }
    atomic_json(pest_path / FINAL_CONFIG_MANIFEST_FILE, manifest)
    return manifest


# Continuation round: rebuild pest.pst from the tuned weights and seed initials, never recalculate the weights.
CONTINUATION_ENV = {"PEST_RECALCULATE_WEIGHTS": "no", "PEST_CREATE_PESTPST": "yes"}


def submit_next_round(
    pest_path: Path,
    current_job_id: Optional[str],
    python_bin: str,
    noptmax_override: Optional[int] = None,
) -> Dict[str, object]:
    # Local backend: the caller runs the launcher after the Smart Tune lock is released.
    if os.environ.get("PEST_SUBMIT_BACKEND", "").lower() == "local":
        launcher = pest_path / (calibration_names.LAUNCHER_WINDOWS if os.name == "nt"
                                else calibration_names.LAUNCHER_LINUX)
        if not launcher.is_file():
            raise FileNotFoundError("Missing local calibration launcher: {}".format(launcher))
        command = (["cmd.exe", "/c", str(launcher)] if os.name == "nt"
                   else ["bash", str(launcher)])
        return {"submitted": True, "backend": "local", "cmd": command,
                "noptmax_override": noptmax_override, "python_bin": python_bin}
    script = pest_path / NEXT_ROUND_SCRIPT
    log_dir = pest_path / NEXT_ROUND_LOG_DIR
    log_dir.mkdir(exist_ok=True)
    log_pattern = log_dir / "smart_tune_next_round-%j.out"
    partition = next_round_partition(pest_path)
    noptmax_line = ""
    if noptmax_override is not None and int(noptmax_override) > 0:
        noptmax_line = "export PEST_NOPTMAX_OVERRIDE={}\n".format(int(noptmax_override))
    body_lines = [
        "cd {}\n".format(sh_quote(str(pest_path))),
        "".join("export {}={}\n".format(key, value) for key, value in CONTINUATION_ENV.items()),
        noptmax_line,
        "bash {}\n".format(calibration_names.LAUNCHER_LINUX),
    ]
    write_next_round_script(script, pest_path, body_lines, partition, log_pattern)
    script.chmod(0o755)
    if shutil.which("sbatch") is None:
        return {
            "submitted": False,
            "script": str(script),
            "log_pattern": str(log_pattern),
            "noptmax_override": noptmax_override,
            "reason": "sbatch not found",
        }
    cmd = [
        "sbatch",
        "--parsable",
        "--chdir",
        str(pest_path),
        "--output",
        str(log_pattern),
        "--error",
        str(log_pattern),
    ]
    if partition:
        cmd.extend(["--partition", partition])
    if current_job_id:
        cmd.append("--dependency=afterok:{}".format(current_job_id))
    cmd.append(str(script))
    job_id = submit_next_round_job(cmd, pest_path)
    return {
        "submitted": True,
        "script": str(script),
        "job_id": job_id,
        "cmd": cmd,
        "log_pattern": str(log_pattern),
        "noptmax_override": noptmax_override,
    }


def queued_next_round_job(pest_path: Path) -> Optional[str]:
    """Slurm id of the next-round job of this calibration folder already in the queue, else None."""
    output = subprocess.check_output(
        ["squeue", "-h", "-u", getpass.getuser(), "-o", "%i|%j|%Z"],
        text=True, timeout=NEXT_ROUND_SLURM_TIMEOUT)
    name = "smart_tune_{}".format(pest_path.name)
    for line in output.splitlines():
        parts = [part.strip() for part in line.split("|", 2)]
        if (len(parts) == 3 and parts[1].endswith(name)
                and os.path.realpath(parts[2]) == os.path.realpath(str(pest_path))):
            return parts[0]
    return None


def submit_next_round_job(cmd: List[str], pest_path: Path) -> str:
    """sbatch with retries; a retry first asks the queue whether a timed-out sbatch was accepted."""
    last_error: Optional[Exception] = None
    for delay in (0,) + tuple(NEXT_ROUND_SUBMIT_DELAYS):
        if delay:
            print("sbatch of the next round failed ({}); trying again in {} s.".format(last_error, delay), flush=True)
            time.sleep(delay)
            try:
                queued = queued_next_round_job(pest_path)
            except (OSError, subprocess.SubprocessError) as exc:
                last_error = exc
                continue
            if queued:
                print("The next round is already queued as job {}.".format(queued), flush=True)
                return queued
        try:
            return subprocess.check_output(cmd, text=True, timeout=NEXT_ROUND_SLURM_TIMEOUT).strip()
        except (OSError, subprocess.SubprocessError) as exc:
            last_error = exc
    raise RuntimeError("Could not submit the next Smart Tune round: {}".format(last_error))


def write_next_round_script(script: Path, pest_path: Path, body_lines: List[str], partition: str,
                            log_pattern: Path) -> None:
    """smart_tune_next_round.sh with the Slurm header of the manager and agent jobs."""
    import parallel  # sibling module in Runmodel/utilities
    parallel.write_sbatch_script(
        str(script),
        "smart_tune_{}".format(pest_path.name),
        ["#SBATCH --chdir={}\n".format(pest_path)] + body_lines,
        partition,
        output_pattern=str(log_pattern),
    )
    # An #SBATCH line in the body is ignored: move --chdir up into the header.
    text = script.read_text(encoding="utf-8")
    chdir_line = "#SBATCH --chdir={}\n".format(pest_path)
    if chdir_line in text:
        text = text.replace(chdir_line, "", 1)
        text = text.replace("#SBATCH --output=", chdir_line + "#SBATCH --output=", 1)
    script.write_text(text, encoding="utf-8")


def next_round_partition(pest_path: Path) -> str:
    manifest_path = pest_path / "submission_manifest.json"
    if manifest_path.is_file():
        try:
            with manifest_path.open("r", encoding="utf-8") as f:
                manifest = json.load(f)
            partition = str(manifest.get("partition", "")).strip()
            if partition and partition.lower() != "auto":
                return partition
        except Exception:
            pass
    for name in ("PEST_PARTITION", "SLURM_JOB_PARTITION", "SBATCH_PARTITION"):
        partition = os.environ.get(name, "").strip()
        if partition and partition.lower() != "auto":
            return partition
    return ""


def sh_quote(value: str) -> str:
    return "'" + value.replace("'", "'\"'\"'") + "'"


def stable_digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def adaptive_options(config, targets):
    if any(re.match(r'^(TR|WR)(?!1_)\d+_', str(t['field'])) for t in targets):
        raise SmartTuneError(
            "Smart Tune supports the runoff of station 1 only: give the runoff groups of the other "
            "stations weight zero, or calibrate without Smart Tune (smart-tune-weight = no).")
    by_field = {target["field"]: target for target in targets}
    if len(by_field) != len(targets):
        raise SmartTuneError("Adaptive targets must have unique fields.")
    runoff = []
    for field in ("TR1_NSE", "WR1_NSE"):
        if field not in by_field:
            continue
        if by_field[field]["op"] != ">=" or by_field[field]["transform"]:
            raise SmartTuneError("Smart Tune requires TR1_NSE and WR1_NSE >= targets.")
        runoff.append(by_field[field])
    default_floors = smart_tune_defaults.runoff_floors()
    floors = parse_literal_float_map(
        get_option(config, "Calibration", ["smart-tune-runoff-floors"]),
        "smart-tune-runoff-floors", runoff, {t["field"]: default_floors[t["field"]] for t in runoff},
    )
    improvement = parse_float_option(config, ["smart-tune-min-improvement"],
                                     _default_number("smart-tune-min-improvement"))
    nse_gains = {field: parse_float_option(config, [name], _default_number(name))
                 for field, name in [("TR1_NSE", "smart-tune-tr-min-gain"),
                                     ("WR1_NSE", "smart-tune-wr-min-gain")]}
    if any(not math.isfinite(v) or v <= 0 for v in nse_gains.values()):
        raise SmartTuneError("NSE minimum gains must be positive finite numbers.")
    failures = parse_int_option(config, ["smart-tune-max-consecutive-failures"],
                                int(_default_number("smart-tune-max-consecutive-failures")))
    retry_step = parse_float_option(config, ["smart-tune-retry-weight-step"],
                                    _default_number("smart-tune-retry-weight-step"))
    for field in floors:
        if not math.isfinite(floors[field]) or floors[field] > by_field[field]["threshold"]:
            raise SmartTuneError("Runoff floors must be finite and no higher than their aspiration targets.")
    if not math.isfinite(improvement) or improvement <= 0 or failures < 1:
        raise SmartTuneError("Minimum improvement must be positive finite; consecutive failures must be >= 1.")
    if not math.isfinite(retry_step) or retry_step <= 1:
        raise SmartTuneError("Retry weight step must be finite and > 1.")
    wr_search_floor = parse_float_option(config, ["smart-tune-wr-search-floor"], WR_SEARCH_FLOOR)
    wr_reserved = parse_int_option(config, ["smart-tune-wr-repair-reserved-rounds"],
                                   WR_REPAIR_RESERVED_ROUNDS)
    if not math.isfinite(wr_search_floor) or wr_search_floor < 0 or wr_reserved < 0:
        raise SmartTuneError("smart-tune-wr-search-floor must be finite and >= 0; reserved rounds must be >= 0.")
    return {"runoff_floors": floors,
            "nse_min_gains": nse_gains, "min_improvement": improvement, "max_consecutive_failures": failures,
            "retry_weight_step": retry_step, "wr_search_floor": wr_search_floor,
            "wr_repair_reserved_rounds": wr_reserved}


def candidate_parameters(row, parameter_rows):
    """Return reproducible active PEST initials, or reject incomplete/out-of-bounds seeds."""
    values = {}
    for parameter in parameter_rows:
        if str(parameter.get("PARTRANS", "")).lower() in {"fixed", "tied"}:
            continue
        name = (parameter.get("NAME") or parameter.get("names") or "").strip()
        if not name:
            return None
        match = report_model_value(row, parameter)
        if match is None:
            return None
        scale, offset = to_float(parameter.get("scale")), to_float(parameter.get("offset"))
        scale = scale if math.isfinite(scale) and scale != 0 else 1.0
        offset = offset if math.isfinite(offset) else 0.0
        original = (match[1] - offset) / scale
        initial = model_value_to_pest_initial(parameter, match[1])
        if not math.isclose(original, initial, rel_tol=1e-8, abs_tol=1e-10):
            return None
        if parameter.get("PARTRANS", "").lower() == "log" and initial <= 0:
            return None
        values[name] = format_float(initial)
    return values or None


def adaptive_candidates(result, rows, parameter_rows):
    candidates = []
    options = result["options"]
    for index, row in enumerate(rows):
        score = target_score(row, result["targets"], options["equality_tolerance"])
        if not all(math.isfinite(value) for value in score):
            continue
        parameters = candidate_parameters(row, parameter_rows)
        if parameters is None:
            continue
        scaled = scale_score(score, result["targets"], options["target_scales"], options["target_weights"])
        candidates.append({"row": row, "index": index + 1, "record": row.get("RunRecordRow") or str(index + 1),
                           "score": list(score), "scaled": list(scaled), "total": sum(scaled),
                           "seed_key": stable_digest(parameters)})
    return candidates


def meets_runoff(candidate, limits, tolerance):
    return all((target_score(candidate["row"], [limit], tolerance)[0] <= tolerance
                if isinstance(limit, dict) else to_float(candidate["row"].get(field)) >= limit - tolerance)
               for field, limit in limits.items())


def pareto_candidates(candidates):
    # Group identical gap vectors: retain different parameter seeds without quadratic
    # comparisons between all the rows of a large flat, deadband-adjusted plateau.
    by_score = {}
    for candidate in candidates:
        by_score.setdefault(tuple(candidate["score"]), []).append(candidate)
    frontier = []
    for score in sorted(by_score):
        if any(all(a <= b for a, b in zip(other, score)) for other in frontier):
            continue
        frontier.append(score)
    return [candidate for score in frontier for candidate in by_score[score]]


def set_best_candidate(result, candidate):
    result.update({"best_row": candidate["row"], "best_row_index": candidate["index"],
                   "best_run_record_row": candidate["record"], "best_score": candidate["score"],
                   "best_scaled_score": candidate["scaled"], "best_total_score": candidate["total"]})
    tolerance = result["options"]["equality_tolerance"]
    result["status"] = "satisfied" if target_satisfied(candidate["score"], tolerance) else "not_satisfied"
    failed = worst_failed_target(result["targets"], candidate["score"], candidate["scaled"], tolerance)
    result["failed_target"] = failed
    result["failed_group"] = target_group(failed["field"], result["priority"], result["observation_names"]) if failed else None


def runoff_priority_key(candidate):
    return (-to_float(candidate["row"].get("TR1_NSE", 0)) if candidate.get("tr_active", True) else 0,
            -to_float(candidate["row"].get("WR1_NSE", 0)) if candidate.get("wr_active", True) else 0, candidate["total"], candidate["index"])


def auxiliary_score(candidate, result):
    return sum(value for target, value in zip(result["targets"], candidate["scaled"])
               if target["field"] != "TR1_NSE")


def runoff_search_context(candidates, floors, tolerance, allow_near_wr=False, wr_search_floor=WR_SEARCH_FLOOR):
    """Protect jointly feasible floors, or a floor already met by the seed pool.

    Do not combine individually achieved floors from incompatible parameter rows.
    When TR alone has reached its floor, WR gets the next turn to establish joint
    feasibility. When TR is still below its floor, it takes priority.
    """
    joint = [c for c in candidates if meets_runoff(c, floors, tolerance)]
    if joint:
        return "tr_priority", dict(floors), joint
    if "WR1_NSE" not in floors:
        return "tr_floor", {}, candidates
    if "TR1_NSE" not in floors:
        return "wr_floor", {}, candidates
    tr_limits = {"TR1_NSE": floors["TR1_NSE"]}
    tr_feasible = [c for c in candidates if meets_runoff(c, tr_limits, tolerance)]
    if tr_feasible:
        search_limits = dict(tr_limits, WR1_NSE=min(float(wr_search_floor), floors["WR1_NSE"]))
        near = [c for c in tr_feasible if meets_runoff(c, search_limits, tolerance)]
        if allow_near_wr and near:
            return "tr_near_wr_floor", search_limits, near
        return "wr_floor", tr_limits, tr_feasible
    wr_limits = {"WR1_NSE": floors["WR1_NSE"]}
    wr_feasible = [c for c in candidates if meets_runoff(c, wr_limits, tolerance)]
    return "tr_floor", wr_limits if wr_feasible else {}, wr_feasible or candidates


def maybe_resume_tr(result, session, candidates, protection, joint_feasible):
    if "TR1_NSE" not in result["options"]["runoff_floors"]:
        return
    control = session.get("targets", {}).get("TR1_NSE", {})
    context = control.get("pause_context")
    if not control.get("paused") or not context:
        return
    options = result["options"]
    tolerance = options["equality_tolerance"]
    minimum_gain = options["nse_min_gains"]["TR1_NSE"]
    seeds_used = set(session.get("trial_seeds", []))
    promising = []
    for candidate in candidates:
        if candidate["index"] <= context["report_count"] or candidate["seed_key"] in seeds_used:
            continue
        if not meets_runoff(candidate, protection, tolerance):
            continue
        nse = to_float(candidate["row"]["TR1_NSE"])
        new_feasible = joint_feasible and not context["joint_feasible"]
        better_tr = nse - context["nse"] + 1e-12 >= minimum_gain
        better_aux = (nse >= context["nse"] - minimum_gain - tolerance and
                      context["aux_score"] - auxiliary_score(candidate, result) + 1e-12 >= options["min_improvement"])
        if new_feasible or better_tr or better_aux:
            promising.append(candidate)
    if promising:
        seed = min(promising, key=runoff_priority_key)
        control.update({"paused": False, "failures": 0, "resume_seed": seed["seed_key"]})
        result["tr_reactivated"] = {"record": seed["record"], "previous_pause": copy.deepcopy(context)}


def candidate_summary(candidate, floors, tolerance):
    return {"record": candidate["record"], "row": candidate["row"],
            "total_score": candidate["total"], "runoff_acceptable": meets_runoff(candidate, floors, tolerance)}


def adaptive_feedback(result, candidates, rows, session):
    trial = session.get("active_trial")
    if not trial:
        return None
    count = trial["report_count"]
    if len(rows) < count or stable_digest(rows[:count]) != trial["report_prefix_digest"]:
        raise SmartTuneError("Report was truncated or rewritten during an adaptive trial; cannot identify new runs.")
    if len(rows) == count:
        return {"outcome": "awaiting_new_results", "field": trial["target"]["field"]}
    if any(not math.isclose(float(result["weights"].get(k, float('nan'))), v, rel_tol=1e-9, abs_tol=1e-12)
           for k, v in trial["weights_after"].items()):
        raise SmartTuneError("Observation weights changed outside the active adaptive trial.")
    options = result["options"]
    tolerance = options["equality_tolerance"]
    field = trial["target"]["field"]
    scale = options["target_scales"][field]
    required_gain = trial.get("required_nse_gain", options["min_improvement"] * scale) / scale
    new_candidates = [c for c in candidates if c["index"] > count]
    # Parameter sets evaluated before this round (the seed included) are no search result.
    earlier_keys = {c["seed_key"] for c in candidates if c["index"] <= count} | {trial["seed_key"]}
    tr_gain = options["nse_min_gains"].get("TR1_NSE", 0.0)
    improved = []
    out_of_band = set()
    for candidate in new_candidates:
        miss = target_score(candidate["row"], [trial["target"]], tolerance)[0]
        if field == "TR1_NSE":
            value = to_float(candidate["row"][field])
            baseline = trial["baseline_nse"]
            first_met = any(baseline < milestone - tolerance and value >= milestone - tolerance
                            for milestone in trial["milestones"])
            # Same criterion that reactivates a paused TR: TR within the minimum
            # gain of the baseline and the auxiliary gap clearly smaller.
            if trial.get("baseline_aux_score") is not None:
                tr_min_gain = trial.get("required_nse_gain", tr_gain)
                first_met = first_met or (
                    value >= baseline - tr_min_gain - tolerance
                    and trial["baseline_aux_score"] - auxiliary_score(candidate, result) + 1e-12
                    >= options["min_improvement"])
            gain = (value - baseline) / scale
        else:
            # export_tr is None before both runoff floors are met: no TR band then.
            export_tr = trial["export_tr"]
            export_miss = trial["export_miss"]
            new_tr = to_float(candidate["row"].get("TR1_NSE"))
            first_met = trial["baseline_miss"] > tolerance and miss <= tolerance
            gain = (trial["baseline_miss"] - miss) / scale
            if export_tr is not None:
                # A clearly higher TR without a larger miss also improves the exported row.
                if new_tr >= export_tr + trial["tr_band_gain"] - tolerance and miss <= export_miss + tolerance:
                    first_met = True
                # A row that would replace the exported row (runoff-first order) and
                # meets the target it missed, or shrinks its gap by the minimum gain.
                if tuple(runoff_priority_key(candidate)) < tuple(trial["export_key"]) and (
                        (export_miss > tolerance and miss <= tolerance)
                        or (export_miss - miss) / scale + 1e-12 >= required_gain):
                    first_met = True
                # A gain bought with TR more than the TR minimum gain below the exported
                # row does not improve the exported result: a trade-off, not effective.
                if not new_tr >= export_tr - trial["tr_band_gain"] - tolerance:
                    out_of_band.add(candidate["index"])
        if first_met or gain + 1e-12 >= required_gain:
            improved.append((candidate, miss))
    acceptable = [(c, miss) for c, miss in improved
                  if meets_runoff(c, trial["protection"], tolerance) and c["index"] not in out_of_band]
    control = session.setdefault("targets", {}).setdefault(field, {"failures": 0, "blocked_seeds": []})
    control.pop("retry_weight_base", None)
    control.pop("retry_seed_miss", None)
    # The reduced step after a runoff trade-off applies to the next trial only.
    control.pop("step", None)
    # A resumed TR search starts from its resume seed once.
    control.pop("resume_seed", None)
    if acceptable:
        control["paused"] = False
        outcome = "effective"
        control["failures"] = 0
        result["planned_weights"] = dict(trial["weights_after"])
    else:
        outcome = "runoff_tradeoff" if improved else "no_improvement"
        result["planned_weights"] = dict(trial["weights_before"])
        control["failures"] = control.get("failures", 0) + 1
        if improved:
            control["step"] = min(trial["step"], options["retry_weight_step"])
        elif (trial.get("retry_policy") == "escalate_with_best_seed"
              and any(meets_runoff(c, trial["protection"], tolerance) and c["seed_key"] not in earlier_keys
                      for c in new_candidates)):
            # Only the next trial uses this larger base; failed weights are never committed.
            control["retry_weight_base"] = trial["weights_after"][trial["group"]]
            control["retry_seed_miss"] = target_score(trial["seed_row"], [trial["target"]], tolerance)[0]
        elif trial["seed_key"] not in control.setdefault("blocked_seeds", []):
            control["blocked_seeds"].append(trial["seed_key"])
        if control["failures"] >= options["max_consecutive_failures"]:
            control["paused"] = True
            control.pop("retry_weight_base", None)
            control.pop("retry_seed_miss", None)
            if field == "TR1_NSE":
                admissible = [c for c in candidates if meets_runoff(c, trial["protection"], tolerance)]
                best = min(admissible, key=runoff_priority_key)
                control["pause_context"] = {
                    "report_count": len(rows), "nse": to_float(best["row"][field]),
                    "aux_score": auxiliary_score(best, result),
                    "joint_feasible": any(meets_runoff(c, options["runoff_floors"], tolerance) for c in candidates),
                }
    evaluated = acceptable or improved
    round_best = min(new_candidates, key=lambda c: (c["total"], c["index"])) if new_candidates else None
    target_best = min(evaluated, key=lambda item: (item[1], item[0]["total"], item[0]["index"])) if evaluated else None
    feedback = {"outcome": outcome, "field": field, "round": trial["round"],
                "seed_record": trial["seed_record"], "seed_key": trial["seed_key"],
                "new_rows": len(rows) - count, "valid_new_candidates": len(new_candidates),
                "baseline_miss": trial["baseline_miss"], "baseline_nse": trial.get("baseline_nse"),
                "comparison": ("historical_best_acceptable" if field == "TR1_NSE"
                               else "exported_row_tr_band" if trial.get("export_tr") is not None
                               else "best_protected_row"),
                "export_record": trial.get("export_record"), "export_tr": trial.get("export_tr"),
                "failures": control["failures"],
                "paused": control.get("paused", False),
                "round_best_record": round_best["record"] if round_best else None,
                "round_best_total_score": round_best["total"] if round_best else None,
                "seed_total_score": trial["seed_total_score"],
                "improved_record": target_best[0]["record"] if target_best else None,
                "improved_miss": target_best[1] if target_best else None,
                "improved_nse": to_float(target_best[0]["row"][field]) if target_best and field == "TR1_NSE" else None,
                "weights_retained": outcome == "effective"}
    if field == "WR1_NSE":
        feedback["required_nse_gain"] = required_gain * scale
    if field == "TR1_NSE":
        new_acceptable = [c for c in new_candidates if meets_runoff(c, trial["protection"], tolerance)]
        best_new_nse = max((to_float(c["row"][field]) for c in new_acceptable), default=None)
        feedback.update({"baseline_record": trial["baseline_record"],
                         "best_new_acceptable_nse": best_new_nse,
                         "nse_gain": best_new_nse - trial["baseline_nse"] if best_new_nse is not None else None,
                         "required_nse_gain": trial.get("required_nse_gain", options["min_improvement"] * scale)})
    session.setdefault("feedback", []).append(feedback)
    del session["active_trial"]
    return feedback


def _adaptive_session(result):
    """(adaptive session of the state, parameter.csv rows); the session is tied to the policy signature."""
    options, state = result["options"], result["state"]
    with (Path(result["pest_path"]) / "parameter.csv").open(newline="", encoding="utf-8-sig") as handle:
        parameter_rows = list(csv.DictReader(handle))
    # Freeze comparisons and parameter meaning across rounds; initials themselves evolve.
    signature = stable_digest({"targets": result["targets"], "priority": result["priority"],
        "observation_names": result["observation_names"], "options": {
        key: options[key] for key in ("runoff_floors", "target_scales", "target_weights",
                                    "min_improvement", "max_consecutive_failures", "weight_step",
                                    "retry_weight_step", "equality_tolerance", "max_multiplier")},
        "parameters": [{key: val for key, val in row.items() if key != "initial"} for row in parameter_rows]})
    session = state.setdefault("adaptive", {"version": ADAPTIVE_VERSION, "policy_signature": signature, "targets": {}, "tried": []})
    if session.get("version") != ADAPTIVE_VERSION:
        raise SmartTuneError("Adaptive state has another policy version; start a separate search.")
    if session.get("policy_signature") != signature:
        raise SmartTuneError("Adaptive policy or parameter definitions changed; start a separate search instead of changing the comparison rules/scales.")
    return session, parameter_rows


def _target_order(result, best, feedback, phase, joint_feasible, tolerance):
    """Indices of the unmet targets in the order a round tries them."""
    by_field = {target["field"]: i for i, target in enumerate(result["targets"])}
    tr_index, wr_index = by_field.get("TR1_NSE"), by_field.get("WR1_NSE")
    # Unmet targets are those of the row Smart Tune exports (best), so every
    # auxiliary round works on the final result rather than on another row.
    if not joint_feasible:
        # No snow/ice-specific rounds before simultaneous runoff feasibility.
        indices = [tr_index, wr_index] if phase in {"tr_floor", "tr_near_wr_floor"} else [wr_index, tr_index]
        return [i for i in indices if i is not None and best["score"][i] > tolerance]
    # Total runoff has first call on the budget until its aspiration is met
    # or feedback/seed availability tells us to yield. No auxiliary quota.
    auxiliary = [i for i in range(len(result["targets"]))
                 if i != tr_index and best["score"][i] > tolerance]
    auxiliary.sort(key=lambda i: (-best["scaled"][i], i))
    if feedback and feedback["outcome"] in {"effective", "runoff_tradeoff"}:
        auxiliary.sort(key=lambda i: result["targets"][i]["field"] != feedback["field"])
    return ([tr_index] if tr_index is not None and best["score"][tr_index] > tolerance else []) + auxiliary


def plan_adaptive_round(result, rows):
    """Pure preview: mutate only the loaded in-memory state; persist in after-round."""
    options, state = result["options"], result["state"]
    if not math.isfinite(options["equality_tolerance"]) or options["equality_tolerance"] < 0:
        raise SmartTuneError("Equality tolerance must be finite and non-negative.")
    if options["weight_step"] <= 1 or options["retry_weight_step"] > options["weight_step"]:
        raise SmartTuneError("Adaptive weight step must be > 1 and no smaller than retry step.")
    session, parameter_rows = _adaptive_session(result)
    candidates = adaptive_candidates(result, rows, parameter_rows)
    if not candidates:
        raise SmartTuneError("No complete finite report candidate can reproduce the active parameter set within current bounds.")
    for candidate in candidates:
        candidate["tr_active"] = "TR1_NSE" in options["runoff_floors"]
        candidate["wr_active"] = "WR1_NSE" in options["runoff_floors"]
    result["planned_weights"] = dict(result["weights"])
    feedback = adaptive_feedback(result, candidates, rows, session)
    if feedback:
        result["feedback"] = feedback
    tolerance = options["equality_tolerance"]
    floors = options["runoff_floors"]
    if feedback and feedback["field"] == "TR1_NSE" and feedback["outcome"] == "runoff_tradeoff":
        session["repair_wr_before_tr"] = True
    if any(meets_runoff(c, floors, tolerance) for c in candidates):
        session.pop("repair_wr_before_tr", None)
    allow_near_wr = (
        options["max_rounds"] - int(state.get("round", 0)) > int(options["wr_repair_reserved_rounds"])
        and not session.get("repair_wr_before_tr")
        and not session.get("targets", {}).get("TR1_NSE", {}).get("paused"))
    auxiliary_protection = session.setdefault("auxiliary_protection", {})
    protected_candidates = [c for c in candidates if meets_runoff(c, auxiliary_protection, tolerance)]
    if not protected_candidates:
        raise SmartTuneError("No candidate satisfies saved auxiliary protection; check report integrity.")
    phase, protection, eligible = runoff_search_context(protected_candidates, floors, tolerance, allow_near_wr,
                                  wr_search_floor=options["wr_search_floor"])
    protection = dict(protection, **auxiliary_protection)
    joint_feasible = phase == "tr_priority"
    primary = min(eligible, key=runoff_priority_key)
    satisfied = [c for c in eligible if target_satisfied(c["score"], tolerance)]
    # Preserve the highest-TR solution even when a lower-TR compromise meets all goals.
    if satisfied:
        best = min(satisfied, key=runoff_priority_key)
    elif phase == "wr_floor":
        best = min(eligible, key=lambda c: (-to_float(c["row"]["WR1_NSE"]), *runoff_priority_key(c)))
    else:
        best = primary
    # Latch only targets attained together by the selected admissible candidate.
    # Separate historical rows must never create an infeasible combined lock.
    for target, miss in zip(result["targets"], best["score"]):
        if re.fullmatch(r"(gmb_mean|gmb\d+|scf\d+)_adjusted_mae", str(target["field"])) and miss <= tolerance:
            auxiliary_protection[target["field"]] = dict(target)
    protection.update(auxiliary_protection)
    eligible = [c for c in eligible if meets_runoff(c, protection, tolerance)]
    primary = min(eligible, key=runoff_priority_key)
    # Ties of the combined gap (e.g. a plateau of zero gaps) go to the runoff-first order.
    compromise = min(eligible, key=lambda c: (c["total"], *runoff_priority_key(c)))
    set_best_candidate(result, best)
    frontier = pareto_candidates(eligible)
    # A gap plateau must not discard the highest actual TR candidate.
    if primary not in frontier:
        frontier.append(primary)
    maybe_resume_tr(result, session, candidates, protection, joint_feasible)
    result["adaptive"] = {"phase": phase, "protection": protection,
                          "runoff_acceptable": joint_feasible,
                          "runoff_priority_candidate": candidate_summary(primary, floors, tolerance),
                          "compromise_candidate": candidate_summary(compromise, floors, tolerance),
                          "valid_candidates": len(candidates), "eligible_candidates": len(eligible),
                          "pareto_records": [c["record"] for c in frontier], "skipped_targets": [],
                          "runoff_floor_gaps": {field: max(0.0, floor - to_float(best["row"][field]))
                                                for field, floor in floors.items()}}
    result["unmet_targets"] = [dict(target, miss=miss, normalized_miss=miss / options["target_scales"][target["field"]])
                              for target, miss in zip(result["targets"], best["score"]) if miss > tolerance]
    result["next_trial"] = None
    if feedback and feedback["outcome"] == "awaiting_new_results":
        result["decision"] = "awaiting_new_results"
        return
    if result["status"] == "satisfied":
        result["decision"] = "stop_satisfied"
        return
    if int(state.get("round", 0)) >= options["max_rounds"]:
        result["decision"] = "stop_max_rounds"
        return
    tr_index = {target["field"]: i for i, target in enumerate(result["targets"])}.get("TR1_NSE")
    indices = _target_order(result, best, feedback, phase, joint_feasible, tolerance)
    tried = set(session.get("tried", []))
    tr_gain = options["nse_min_gains"].get("TR1_NSE", 0.0)
    # The exported row is chosen by TR except during WR floor repair (by WR).
    # The TR band applies once both runoff floors are met; before, reaching a floor
    # (e.g. the WR floor in the near-floor phase) matters more than keeping TR.
    export_tr = to_float(best["row"].get("TR1_NSE")) if joint_feasible and "TR1_NSE" in floors else None

    def plan_target(i):
        target = dict(result["targets"][i])
        field = target["field"]
        if (phase == "tr_floor" and field == "TR1_NSE") or (phase in {"wr_floor", "tr_near_wr_floor"} and field == "WR1_NSE"):
            target["threshold"] = floors[field]
            target["text"] = "{} >= {} (floor)".format(field, floors[field])
        control = session.get("targets", {}).get(field, {})
        group = target_group(field, result["priority"], result["observation_names"])
        if group not in result["weights"]:
            raise SmartTuneError("Target group '{}' is not an observation group.".format(group))
        before = dict(result["planned_weights"])
        old = before[group]
        step = control.get("step", options["weight_step"])
        new = min(state.get("base_weights", before).get(group, old) * options["max_multiplier"], max(old, control.get("retry_weight_base", old)) * step)
        retrying = "retry_weight_base" in control
        reason = ("paused_after_failures" if control.get("paused")
                  else "max_multiplier" if new <= max(old, control.get("retry_weight_base", old)) else None)
        if reason:
            result["adaptive"]["skipped_targets"].append({"field": field, "reason": reason})
            return None
        after = dict(before, **{group: new})
        if field == "TR1_NSE":
            seed_candidates = sorted(eligible if retrying else frontier, key=lambda c: (
                False if retrying else c["seed_key"] != control.get("resume_seed", c["seed_key"]),
                -to_float(c["row"][field]), c["total"], c["index"]))
        else:
            # Auxiliary rounds start from the exported row; other Pareto rows
            # (highest TR first) are only used by a retry.
            if phase in {"wr_floor", "tr_near_wr_floor"}:
                fallback_key = lambda c: (target_score(c["row"], [target], tolerance)[0], *runoff_priority_key(c))
            else:
                fallback_key = runoff_priority_key
            seed_candidates = [best] + (sorted((c for c in frontier if c is not best), key=fallback_key)
                                        if retrying else [])
        for seed in seed_candidates:
            miss = target_score(seed["row"], [target], tolerance)[0]
            # Already-met seeds have nothing to improve for this target. Their
            # remaining unmet targets can be selected on a later iteration.
            if retrying and miss > control["retry_seed_miss"] + tolerance:
                continue
            if miss <= tolerance or (not retrying and seed["seed_key"] in control.get("blocked_seeds", [])):
                continue
            combination = stable_digest({"seed": seed["seed_key"], "weights": {k: format_float(v) for k, v in after.items()}})
            if combination in tried:
                continue
            trial = {"round": int(state.get("round", 0)) + 1, "target": target, "group": group,
                     "seed_row": seed["row"], "seed_record": seed["record"], "seed_key": seed["seed_key"],
                     "seed_total_score": seed["total"], "baseline_miss": miss, "combination": combination,
                     "weights_before": before, "weights_after": after, "step": step, "protection": protection,
                     "report_count": len(rows), "report_prefix_digest": stable_digest(rows),
                     "retry_policy": "escalate_with_best_seed",
                     "retry_weight_base": control.get("retry_weight_base"),
                     "seed_changed": bool(feedback and seed["seed_key"] != feedback.get("seed_key"))}
            if field in options["nse_min_gains"]:
                trial["required_nse_gain"] = options["nse_min_gains"][field]
            if field == "TR1_NSE":
                trial["baseline_nse"] = to_float(primary["row"][field])
                trial["baseline_record"] = primary["record"]
                trial["baseline_miss"] = target_score(primary["row"], [target], tolerance)[0]
                trial["milestones"] = [floors[field], result["targets"][tr_index]["threshold"]]
                # Same criterion as the reactivation of a paused TR (both floors met).
                trial["baseline_aux_score"] = auxiliary_score(primary, result) if joint_feasible else None
                control.pop("resume_seed", None)
            else:
                # Historical best miss of the rows comparable to the exported row
                # (TR within the TR minimum gain of it), not the miss of the seed.
                band = [c for c in eligible if export_tr is None
                        or to_float(c["row"].get("TR1_NSE")) >= export_tr - tr_gain - tolerance]
                trial.update({"export_record": best["record"], "export_tr": export_tr, "tr_band_gain": tr_gain,
                              "export_key": list(runoff_priority_key(best)),
                              "export_miss": target_score(best["row"], [target], tolerance)[0],
                              "baseline_miss": min(target_score(c["row"], [target], tolerance)[0]
                                                   for c in band + [best])})
            return trial
        result["adaptive"]["skipped_targets"].append({"field": field, "reason": "no_untried_seed"})
        return None

    def start(trial, field):
        result["adaptive"]["phase"] = phase if not joint_feasible else "tr_priority" if field == "TR1_NSE" else "auxiliary"
        result["next_trial"] = trial
        result["decision"] = "increase_weight"

    for i in indices:
        trial = plan_target(i)
        if trial:
            start(trial, trial["target"]["field"])
            return
    tr_control = session.get("targets", {}).get("TR1_NSE", {})
    if tr_index is not None and tr_index in indices and tr_control.get("paused"):
        # TR is still unmet on the exported row, its gains stayed below the TR minimum
        # gain (paused) and nothing else can be adjusted: stop, labelled as a TR stall.
        result["decision"] = "stop_tr_stalled"
        return
    result["decision"] = "stop_no_adjustable_groups"


def apply_adaptive_plan(pest_path, result, submit_next, current_job_id, python_bin):
    state = result["state"]
    trial = result["next_trial"]
    weights = trial["weights_after"] if trial else result["planned_weights"]
    begin_round_transaction(pest_path)
    try:
        if weights != result["weights"]:
            config, cfg_path, _ = load_run_config(pest_path)
            update_config_observation_weights(cfg_path, result["observation_names"], weights)
            update_tsprocpest_weights(pest_path / "tsprocpest.dat", weights)
        result["action"] = result["decision"]
        if trial:
            parameter_update = update_parameter_csv_from_candidate(pest_path, trial["seed_row"])
            if parameter_update["missing"]:
                raise SmartTuneError("Selected seed does not supply all adjustable parameters.")
            session = state["adaptive"]
            session["active_trial"] = copy.deepcopy(trial)
            session.setdefault("tried", []).append(trial["combination"])
            session.setdefault("trial_seeds", []).append(trial["seed_key"])
            state["round"] = trial["round"]
            group = trial["group"]
            attempts = state.setdefault("attempts", {})
            attempts[group] = attempts.get(group, 0) + 1
            result.update({"updated_group": group, "updated_target": trial["target"],
                           "seed_run_record_row": trial["seed_record"], "old_weight": trial["weights_before"][group],
                           "new_weight": trial["weights_after"][group], "parameter_update": parameter_update})
            state.setdefault("history", []).append({"round": trial["round"], "failed_group": group,
                "failed_target": trial["target"], "seed_run_record_row": trial["seed_record"],
                "best_run_record_row": result["best_run_record_row"], "step": trial["step"],
                # old_weight: weight in force before this round (after any rollback).
                # escalated_from_weight: weight the failed previous trial actually ran
                # with, when this round escalates from it (None otherwise).
                "old_weight": result["old_weight"], "new_weight": result["new_weight"],
                "escalated_from_weight": trial.get("retry_weight_base"),
                "report_digest": result["report_digest"], "total_score": result["best_total_score"]})
            if submit_next:
                state["pending_submission"] = {"status": "ready", "result": copy.deepcopy({
                    key: value for key, value in result.items() if key != "state"})}
        if result["action"].startswith("stop_"):
            export = {"action": result["action"], "best_run_record_row": result["best_run_record_row"],
                      "best_row": result["best_row"], "unmet_targets": result["unmet_targets"],
                      "protection": result["adaptive"]["protection"],
                      "runoff_acceptable": result["adaptive"]["runoff_acceptable"],
                      "runoff_priority_candidate": result["adaptive"]["runoff_priority_candidate"],
                      "compromise_candidate": result["adaptive"]["compromise_candidate"],
                      "pareto_records": result["adaptive"]["pareto_records"],
                      "phase": result["adaptive"]["phase"], "runoff_floor_gaps": result["adaptive"]["runoff_floor_gaps"],
                      "skipped_targets": result["adaptive"]["skipped_targets"],
                      "saved_outputs_directory": str(pest_path.parent / calibration_names.SIMU_DIR / pest_path.name),
                      "saved_outputs_prefix": str(result["best_run_record_row"]) + "_"}
            update_parameter_csv_from_candidate(pest_path, result["best_row"], pest_path / BEST_PARAMETERS_FILE)
            result["best_parameters_file"] = str(pest_path / BEST_PARAMETERS_FILE)
            for label, filename in (("runoff_priority_candidate", RUNOFF_PARAMETERS_FILE),
                                    ("compromise_candidate", COMPROMISE_PARAMETERS_FILE)):
                update_parameter_csv_from_candidate(pest_path, result["adaptive"][label]["row"], pest_path / filename)
            final_config = render_final_model_config(
                pest_path, pest_path / BEST_PARAMETERS_FILE, result["best_run_record_row"],
                install=bool(result["options"].get("install_final", False)),
            )
            export["final_model_config"] = final_config
            atomic_json(pest_path / BEST_CANDIDATE_FILE, export)
            result["best_candidate_file"] = str(pest_path / BEST_CANDIDATE_FILE)
            result["final_model_config"] = final_config
        state["last_report_digest"] = result["report_digest"]
        save_state(pest_path, state)
        atomic_json(pest_path / SUMMARY_FILE, result)
        (pest_path / TRANSACTION_FILE).unlink()
    except Exception:
        recover_round_transaction(pest_path)
        raise
    if trial and submit_next:
        return finish_pending_submission(pest_path, state, True, current_job_id, python_bin)
    return result


def evaluate(pest_path: Path) -> Dict[str, object]:
    config, cfg_path, _ = load_run_config(pest_path)
    # Missing keys take the defaults of smart_tune_defaults.py.
    enabled = parse_bool(
        get_option(config, "Calibration", ["smart-tune-weight"],
                   _default_text("smart-tune-weight"))
    )
    observation_windows = parse_observation_windows(config)
    observation_names = list(observation_windows.keys())
    weights = parse_observation_weights(config, observation_names)
    if not enabled:
        return {"enabled": False, "status": "disabled"}

    targets = [
        parse_target(item)
        for item in parse_literal_list(
            get_option(config, "Calibration", ["smart-tune-targets"],
                       _default_text("smart-tune-targets")),
            "smart-tune-targets",
        )
    ]
    priority = parse_literal_list(
        get_option(
            config,
            "Calibration",
            ["smart-tune-priority"],
            _default_text("smart-tune-priority"),
        ),
        "smart-tune-priority",
    )
    active_names = [name for name in observation_names if weights.get(name, 0) > 0]
    targets, priority = expand_scf_targets(targets, priority, active_names)
    targets, priority = expand_gmb_targets(targets, priority, active_names)
    targets, priority = expand_runoff_targets(targets, priority, active_names)
    # Keep only targets and priorities of observation groups that are actually
    # calibrated: a known group can be absent from the run (e.g. no runoff for
    # an SCF/GMB-only job) or present with zero weight. Targets of unknown
    # groups are kept so a misspelled field still fails loudly.
    known_groups = set(priority) | set(observation_names)
    targets = [target for target in targets
               if target_group(str(target["field"]), priority, observation_names) in active_names
               or target_group(str(target["field"]), priority, observation_names) not in known_groups]
    priority = [name for name in priority if name in active_names]
    if not targets:
        return {"enabled": False, "status": "disabled", "reason": "No positive-weight targets"}
    if len(active_names) < 2:
        # Re-weighting a single observation group cannot move the optimum.
        return {"enabled": False, "status": "disabled",
                "reason": "Smart Tune needs at least two calibrated observation groups."}
    equality_tolerance = parse_float_option(
        config,
        ["smart-tune-equality-tolerance"],
        _default_number("smart-tune-equality-tolerance"),
    )
    target_scales = target_scales_from_config(config, targets)
    target_weights = target_weights_from_config(config, targets)
    report_path = resolve_report_path(config, pest_path)
    report_digest = hashlib.sha256(report_path.read_bytes()).hexdigest()
    fieldnames, rows = read_report(report_path)
    if hashlib.sha256(report_path.read_bytes()).hexdigest() != report_digest:
        raise SmartTuneError("Report changed while being read; retry after the PEST round finishes.")
    missing_fields = [str(target["field"]) for target in targets if str(target["field"]) not in fieldnames]
    if missing_fields:
        raise SmartTuneError(
            "Smart tune target field(s) not found in calibration_run_report.csv: {}.".format(
                ", ".join(missing_fields)))
    best_index, best_row, score, scaled_score, total_score = find_best_candidate(
        rows,
        targets,
        equality_tolerance,
        target_scales,
        target_weights,
    )
    satisfied = target_satisfied(score, equality_tolerance)
    failed = worst_failed_target(targets, score, scaled_score, equality_tolerance)
    state = load_state(pest_path, weights)
    max_rounds = parse_int_option(
        config,
        ["smart-tune-max-rounds"],
        int(_default_number("smart-tune-max-rounds")),
    )
    result = {
        "enabled": True,
        "status": "satisfied" if satisfied else "not_satisfied",
        "pest_path": str(pest_path),
        "config_path": str(cfg_path),
        "report_path": str(report_path),
        "report_digest": report_digest,
        "row_count": len(rows),
        "best_row_index": best_index + 1,
        "best_run_record_row": best_row.get("RunRecordRow", str(best_index + 1)),
        "best_score": list(score),
        "best_scaled_score": list(scaled_score),
        "best_total_score": total_score,
        "best_row": best_row,
        "failed_target": failed,
        "failed_group": target_group(str(failed["field"]), priority, observation_names) if failed else None,
        "targets": targets,
        "priority": priority,
        "weights": weights,
        "observation_names": observation_names,
        "state": state,
        "options": {
            "equality_tolerance": equality_tolerance,
            "weight_step": parse_float_option(config, ["smart-tune-weight-step"],
                                              _default_number("smart-tune-weight-step")),
            "max_rounds": max_rounds,
            "smart_tune_noptmax": parse_int_option(
                config,
                ["smart-tune-noptmax"],
                int(_default_number("smart-tune-noptmax")),
            ),
            "max_multiplier": parse_float_option(
                config,
                ["smart-tune-max-multiplier"],
                _default_number("smart-tune-max-multiplier"),
            ),
            "target_scales": target_scales,
            "target_weights": target_weights,
            # Install the final config into Runmodel/standard_global.cfg only on request.
            "install_final": parse_bool(
                get_option(config, "Calibration", ["smart-tune-install-final"],
                           _default_text("smart-tune-install-final"))
            ),
        },
    }
    result["options"].update(adaptive_options(config, targets))
    if not state.get("pending_submission"):
        plan_adaptive_round(result, rows)
    return result


def finish_pending_submission(pest_path: Path, state: Dict[str, object],
                              submit_next: bool, current_job_id: Optional[str],
                              python_bin: str) -> Dict[str, object]:
    pending = state["pending_submission"]
    result = dict(pending["result"])
    result["state"] = state
    if pending["status"] == "submitting":
        # A crash after sbatch acceptance cannot safely be retried automatically.
        result["action"] = "submission_uncertain"
        result["error"] = "Previous sbatch outcome is unknown; check Slurm before resolving pending_submission."
    elif not submit_next:
        result["action"] = "awaiting_submission"
    else:
        pending["status"] = "submitting"
        save_state(pest_path, state)
        try:
            submission = submit_next_round(
                pest_path, current_job_id, python_bin,
                noptmax_override=result["options"]["smart_tune_noptmax"] or None,
            )
        except (subprocess.CalledProcessError, OSError) as exc:
            submission = {"submitted": False, "reason": str(exc)}
        except Exception as exc:
            result["action"] = "submission_uncertain"
            result["error"] = str(exc)
            atomic_json(pest_path / SUMMARY_FILE, result)
            return result
        result["submission"] = submission
        if submission.get("submitted"):
            state["last_submission"] = submission
            del state["pending_submission"]
            result["action"] = pending["result"]["action"]
        else:
            pending["status"] = "ready"
            result["action"] = "submission_failed"
        save_state(pest_path, state)
    atomic_json(pest_path / SUMMARY_FILE, result)
    return result


def apply_after_round(
    pest_path: Path,
    submit_next: bool,
    current_job_id: Optional[str],
    python_bin: str,
) -> Dict[str, object]:
    with run_lock(pest_path):
        recover_round_transaction(pest_path)
        return _apply_after_round(pest_path, submit_next, current_job_id, python_bin)


@contextlib.contextmanager
def run_lock(pest_path: Path):
    # Lock survives process crashes without leaving a stale ownership marker.
    with (pest_path / "smart_tune.lock").open("a") as lock:
        try:
            if fcntl is not None:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                # msvcrt locks a byte range; ensure a byte exists and seek to it.
                if lock.tell() == 0:
                    lock.write(" ")
                    lock.flush()
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except BlockingIOError as exc:
            raise SmartTuneError("Another smart-tune process is handling this run.") from exc
        except OSError as exc:
            raise SmartTuneError("Cannot acquire the smart-tune run lock: {}".format(exc)) from exc
        yield


def restore_base_inputs(pest_path: Path) -> Dict[str, object]:
    """Restore the base observation weights (tpl and tsprocpest.dat) and parameter.csv initials.

    An interrupted round is rolled back first; the Smart Tune state is removed afterwards.
    """
    pest_path = pest_path.resolve()
    with run_lock(pest_path):
        recovered = (pest_path / TRANSACTION_FILE).is_file()
        recover_round_transaction(pest_path)
        state_path = pest_path / STATE_FILE
        if not state_path.is_file():
            return {"status": "no_state", "recovered_transaction": recovered,
                    "message": restore_message("no_state", recovered, None)}
        with state_path.open("r", encoding="utf-8") as handle:
            state = json.load(handle)
        base_weights = state.get("base_weights")
        if not isinstance(base_weights, dict) or not base_weights:
            raise SmartTuneError("{} has no base_weights; the original observation weights cannot be "
                                 "restored.".format(state_path))
        config, cfg_path, _ = load_run_config(pest_path)
        names = list(parse_observation_windows(config).keys())
        missing = [name for name in names if name not in base_weights]
        if missing:
            raise SmartTuneError("base_weights lacks observation group(s) {}; the observation set changed "
                                 "after Smart Tune started.".format(", ".join(missing)))
        weights = {name: float(base_weights[name]) for name in names}

        parameter_csv = pest_path / "parameter.csv"
        base_initials = state.get("base_parameter_initials")
        recorded_digest = state.get("parameter_csv_sha256")
        parameter_action = "not_present"
        begin_round_transaction(pest_path)
        try:
            update_config_observation_weights(cfg_path, names, weights)
            tsprocpest = pest_path / "tsprocpest.dat"
            if tsprocpest.is_file():
                update_tsprocpest_weights(tsprocpest, weights)
            if parameter_csv.is_file():
                if base_initials is None:
                    raise SmartTuneError("parameter.csv exists but its original initials were not recorded.")
                if recorded_digest and file_sha256(parameter_csv) != recorded_digest:
                    # Replaced after the last Smart Tune round: keep the newer table.
                    parameter_action = "kept_replaced_file"
                else:
                    with parameter_csv.open("r", newline="", encoding="utf-8-sig") as handle:
                        reader = csv.DictReader(handle)
                        fieldnames = reader.fieldnames or []
                        rows = list(reader)
                    unknown = [row.get("NAME", "") for row in rows
                               if str(row.get("NAME", "")).strip() not in base_initials]
                    if unknown or "initial" not in fieldnames:
                        raise SmartTuneError("parameter.csv rows {} have no recorded original initial.".format(unknown))
                    for row in rows:
                        row["initial"] = base_initials[str(row["NAME"]).strip()]
                    buffer = io.StringIO()
                    writer = csv.DictWriter(buffer, fieldnames=fieldnames, lineterminator="\n")
                    writer.writeheader()
                    writer.writerows(rows)
                    atomic_bytes(parameter_csv, buffer.getvalue().encode("utf-8"))
                    parameter_action = "restored"
            state_path.unlink()
            (pest_path / TRANSACTION_FILE).unlink()
        except Exception:
            recover_round_transaction(pest_path)
            raise
    return {"status": "restored", "recovered_transaction": recovered, "weights": weights,
            "parameter_csv": parameter_action,
            "message": restore_message("restored", recovered, parameter_action)}


def restore_message(status: str, recovered: bool, parameter_action: Optional[str]) -> str:
    """One-line account of what restore-base actually changed (printed by clean-*)."""
    parts = ["Rolled back an interrupted Smart Tune round."] if recovered else []
    if status == "no_state":
        parts.append("No Smart Tune state: nothing to restore.")
    else:
        parts.append("Restored the pre-Smart-Tune observation weights in standard_global.tpl and tsprocpest.dat.")
        parts.append({
            "restored": "Restored the pre-Smart-Tune parameter.csv initials.",
            "kept_replaced_file": "Kept parameter.csv: it was replaced after the last Smart Tune round.",
            "not_present": "No parameter.csv to restore.",
        }[parameter_action])
        parts.append("Removed the Smart Tune state.")
    return " ".join(parts)


def _apply_after_round(pest_path: Path, submit_next: bool,
                       current_job_id: Optional[str], python_bin: str) -> Dict[str, object]:
    result = evaluate(pest_path)
    if not result.get("enabled"):
        return result
    state, options = result["state"], result["options"]
    if state.get("adaptive", {}).get("version") != ADAPTIVE_VERSION:
        raise SmartTuneError("Queued adaptive trial has another policy version.")
    if state.get("pending_submission"):
        return finish_pending_submission(pest_path, state, submit_next, current_job_id, python_bin)
    if state.get("last_report_digest") == result["report_digest"]:
        result["action"] = "already_processed"
        return result

    if options["smart_tune_noptmax"] < 0 or options["max_rounds"] < 0:
        raise SmartTuneError("Round and NOPTMAX limits must be non-negative.")
    for key in ("weight_step", "max_multiplier"):
        if not math.isfinite(options[key]) or options[key] < 1:
            raise SmartTuneError("{} must be finite and at least 1.".format(key))
    for value in result["weights"].values():
        if not math.isfinite(value) or value < 0:
            raise SmartTuneError("Observation weights must be finite and non-negative.")

    return apply_adaptive_plan(pest_path, result, submit_next, current_job_id, python_bin)


def run_local_continuation(result, pest_path):
    """Wait for the prepared local round, outside the Smart Tune transaction lock."""
    submission = result.get("submission") or {}
    if not submission.get("submitted") or submission.get("backend") != "local":
        return 0
    env = os.environ.copy()
    env["PEST_SUBMIT_BACKEND"] = "local"
    env["PYTHON"] = str(submission["python_bin"])
    # No "pause" at the end of run_calibration-windows.cmd in an unattended round.
    env["HYDRO2GO_SUPPRESS_PEST_PAUSE"] = "1"
    env.update(CONTINUATION_ENV)
    noptmax = submission.get("noptmax_override")
    if noptmax is not None:
        env["PEST_NOPTMAX_OVERRIDE"] = str(noptmax)
    # The handoff is saved: a failure is reported, not retried.
    completed = subprocess.run(submission["cmd"], cwd=str(pest_path), env=env)
    return completed.returncode


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Smart tune PEST observation weights.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    for name in ("status", "after-round"):
        sub = subparsers.add_parser(name)
        sub.add_argument("--pest-path", default=".", help="Run_calibration folder.")
        if name == "after-round":
            sub.add_argument("--submit-next", action="store_true", help="Submit the next round via sbatch.")
            sub.add_argument("--current-job-id", default=os.environ.get("SLURM_JOB_ID", ""))
            sub.add_argument("--python-bin", default=sys.executable)
    restore = subparsers.add_parser(
        "restore-base",
        help="Restore the pre-Smart-Tune observation weights (tpl + tsprocpest.dat) and parameter.csv "
             "initials, then remove the Smart Tune state (used by the clean-* scripts).")
    restore.add_argument("--pest-path", default=".", help="Run_calibration folder.")
    restore.add_argument("--message", action="store_true",
                         help="Print only a one-line summary of the result (or of the error).")

    args = parser.parse_args(argv)
    pest_path = Path(args.pest_path).resolve()
    try:
        if args.command == "status":
            result = evaluate(pest_path)
        elif args.command == "restore-base":
            try:
                result = restore_base_inputs(pest_path)
            except Exception as exc:
                if args.message:
                    print("Smart Tune restore failed: {}".format(exc))
                    return 1
                raise
            print(result["message"] if args.message else json.dumps(result, indent=2, sort_keys=True))
            return 0
        else:
            result = apply_after_round(
                pest_path,
                submit_next=bool(args.submit_next),
                current_job_id=args.current_job_id or None,
                python_bin=args.python_bin,
            )
    except Exception as exc:
        payload = {"status": "error", "error": str(exc)}
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 1

    print(json.dumps(result, indent=2, sort_keys=True))
    if result.get("action") in {"submission_failed", "submission_uncertain"}:
        return 1
    return run_local_continuation(result, pest_path)


if __name__ == "__main__":
    raise SystemExit(main())

"""Parsing of configuration values (hydromodel_config.py, outlet table, cfg files), without heavy imports."""

from __future__ import annotations

import configparser
import math
import os
import re
import sys
from pathlib import Path

TRUE_WORDS = frozenset({"yes", "y", "true", "1"})
FALSE_WORDS = frozenset({"no", "n", "false", "0"})
ACCEPTED_WORDS = "yes/no, true/false, y/n or 1/0"

# Inline comments in preprocess cfg files ("key = value  # comment"); "a#b" stays a value.
CFG_INLINE_COMMENT_PREFIXES = ("#", ";")

# Environment variable of the database folder; default: TP_database_hydro2go in the repository root.
DATABASE_DIR_ENV = "HYDRO2GO_TP_DATABASE_DIR"
DEFAULT_DATABASE_DIRNAME = "TP_database_hydro2go"


def _is_blank(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    text = str(value).strip()
    return text == "" or text.lower() in {"nan", "none", "<na>", "null"}


def parse_bool(value: object, name: str = "value", default: bool | None = None) -> bool:
    """yes/no, true/false, y/n, 1/0 or a bool as bool; blank gives ``default`` (error without one)."""
    if isinstance(value, bool):
        return value
    if _is_blank(value):
        if default is None:
            raise ValueError(f"{name} is blank; use {ACCEPTED_WORDS}.")
        return bool(default)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value in (0, 1):
            return bool(value)
        raise ValueError(f"{name} must be {ACCEPTED_WORDS}, got {value!r}.")
    text = str(value).strip().strip('"').strip("'").strip().lower()
    if text in TRUE_WORDS:
        return True
    if text in FALSE_WORDS:
        return False
    try:
        number = float(text)
    except ValueError:
        number = None
    if number in (0.0, 1.0):
        return bool(number)
    raise ValueError(f"{name} must be {ACCEPTED_WORDS}, got {value!r}.")


def validation_enabled() -> bool:
    """Build setting VALIDATION of the loaded config module (default True)."""
    config = sys.modules.get("config")
    return parse_bool(getattr(config, "VALIDATION", True), "VALIDATION")


def clone_cover_decision(requested: bool, weighting_on: bool, polygon_count: int) -> tuple[bool, str]:
    """(used, reason) of the clone cover: only for one basin polygon and basin-fraction weighting."""
    if not requested:
        return False, "clone_cover_polygon = no"
    if not weighting_on:
        return False, "basin-fraction weighting is off"
    if int(polygon_count) > 1:
        return False, (f"the model has {int(polygon_count)} basin polygons (grouped or nested model); "
                       "it is used only for an independent single-basin model")
    return True, "independent single-basin model, basin-fraction weighting on"


def clone_cover_message(enabled: bool, reason: str) -> str:
    """The one log line of the clone cover decision."""
    return f"Clone cover: applied ({reason})." if enabled else f"Clone cover: not applied: {reason}."


def running_under_linux() -> bool:
    """True on Linux (including WSL), where Windows drive paths live under /mnt/<drive>."""
    return sys.platform.startswith("linux")


def normalize_path_text(value: object) -> str:
    """Strip quotes and spaces, use forward slashes, map C:/... to /mnt/c/... on Linux (WSL) only."""
    text = str(value).strip().strip('"').strip("'").strip().replace("\\", "/")
    match = re.match(r"^([A-Za-z]):/(.*)$", text)
    if match and running_under_linux():
        text = f"/mnt/{match.group(1).lower()}/{match.group(2)}"
    return text


def absolute_path_text(value: object) -> str:
    """normalize_path_text as an absolute path with forward slashes; a drive path (C:/...) is kept."""
    text = normalize_path_text(value)
    if re.match(r"^[A-Za-z]:/", text):
        return text
    return os.path.abspath(os.path.expanduser(text)).replace("\\", "/")


def database_dir_from_env() -> str:
    """Absolute HYDRO2GO_TP_DATABASE_DIR; "" when unset or blank."""
    text = normalize_path_text(os.environ.get(DATABASE_DIR_ENV, ""))
    return os.path.abspath(os.path.expanduser(text)) if text else ""


def default_database_root() -> str:
    """Database root when no config sets one: HYDRO2GO_TP_DATABASE_DIR, else the folder in the repository root."""
    return database_dir_from_env() or str(Path(__file__).resolve().parents[2] / DEFAULT_DATABASE_DIRNAME)


def new_cfg_parser() -> configparser.RawConfigParser:
    """RawConfigParser for preprocess cfg files with inline # / ; comments removed."""
    return configparser.RawConfigParser(inline_comment_prefixes=CFG_INLINE_COMMENT_PREFIXES)


def read_cfg(path) -> configparser.RawConfigParser:
    """Read a preprocess cfg as UTF-8 with inline comments stripped."""
    parser = new_cfg_parser()
    with open(path, "r", encoding="utf-8") as handle:
        parser.read_file(handle, source=str(path))
    return parser

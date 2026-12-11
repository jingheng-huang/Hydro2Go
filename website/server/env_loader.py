"""Loader of the website .env file."""

from __future__ import annotations

import os
import shlex
from pathlib import Path


def parse_env_line(line: str) -> tuple[str, str] | None:
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    if stripped.startswith("export "):
        stripped = stripped[len("export "):].lstrip()
    if "=" not in stripped:
        return None
    key, raw_value = stripped.split("=", 1)
    key = key.strip()
    if not key or not key.replace("_", "").isalnum() or key[0].isdigit():
        return None
    value = raw_value.strip()
    if value:
        try:
            parts = shlex.split(value, comments=False, posix=True)
        except ValueError:
            parts = [value]
        value = " ".join(parts) if parts else ""
    return key, value


def load_env_file(path: str | Path, override: bool = False) -> dict[str, str]:
    env_path = Path(path)
    if not env_path.is_file():
        return {}
    loaded: dict[str, str] = {}
    for line in env_path.read_text(encoding="utf-8").splitlines():
        parsed = parse_env_line(line)
        if parsed is None:
            continue
        key, value = parsed
        if override or key not in os.environ:
            os.environ[key] = value
            loaded[key] = value
    return loaded


def env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def env_flag(name: str) -> bool:
    """True for 1/true/yes/on (any case); unset or anything else is False."""
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}

"""Configuration file handling of the scripts.

The scripts resolve their data paths at import time, so --env-file and --no-env
are read from sys.argv first; HYDRO2GO_SKIP_ENV_FILE=1 also skips website/.env."""

from __future__ import annotations

import argparse
import os
import socket
import sys
from pathlib import Path

from server import env_loader

_LOADED_ENV_FILE: Path | None = None


def skip_env_file() -> bool:
    return os.environ.get("HYDRO2GO_SKIP_ENV_FILE", "").strip().lower() in {"1", "true", "yes"}


def env_file_from_argv(root: Path, argv: list[str] | None = None) -> Path | None:
    """The .env file the script should load, or None for --no-env / HYDRO2GO_SKIP_ENV_FILE."""
    args = list(sys.argv[1:] if argv is None else argv)
    if skip_env_file() or "--no-env" in args:
        return None
    for index, item in enumerate(args):
        if item == "--env-file" and index + 1 < len(args):
            return Path(args[index + 1]).expanduser()
        if item.startswith("--env-file="):
            return Path(item.split("=", 1)[1]).expanduser()
    return root / ".env"


def load_env_from_argv(root: Path, argv: list[str] | None = None) -> dict[str, str]:
    global _LOADED_ENV_FILE
    path = env_file_from_argv(root, argv)
    _LOADED_ENV_FILE = path
    if path is None:
        return {}
    return env_loader.load_env_file(path)


def add_env_arguments(parser: argparse.ArgumentParser, root: Path) -> None:
    """Document --env-file/--no-env (they are read from sys.argv before the paths are resolved)."""
    parser.add_argument("--env-file", default=str(root / ".env"),
                        help="Local .env file to load before resolving paths (default: website/.env).")
    parser.add_argument("--no-env", action="store_true",
                        help="Do not load a .env file (same as HYDRO2GO_SKIP_ENV_FILE=1).")


def env_file_values(path: Path | None) -> dict[str, str]:
    if path is None or not path.is_file():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parsed = env_loader.parse_env_line(line)
        if parsed:
            values[parsed[0]] = parsed[1]
    return values


def remote_action_mismatch(root: Path) -> str:
    """Why an action on the HPC must be refused on this machine, or ''.

    Allowed only when the data directory in use is the one the loaded .env names and,
    with HYDRO2GO_SERVER_HOSTNAME, on that host."""
    from server import data_paths

    values = env_file_values(_LOADED_ENV_FILE)
    if not values:
        return "no .env file was loaded (remote settings must come from the server's .env)."
    configured = values.get("HYDRO2GO_DATA_DIR", "").strip()
    if not configured:
        return "HYDRO2GO_DATA_DIR is not set in the .env file."
    effective = data_paths.data_dir(root)
    try:
        configured_path = data_paths._platform_path(configured).resolve()
    except OSError:
        configured_path = Path(configured)
    if configured_path != effective:
        return (f"the data directory in use ({effective}) is not the one configured in the .env "
                f"({configured_path}).")
    expected_host = values.get("HYDRO2GO_SERVER_HOSTNAME", "").strip()
    if expected_host and expected_host != socket.gethostname():
        return f"this host is {socket.gethostname()}, the .env expects {expected_host}."
    return ""

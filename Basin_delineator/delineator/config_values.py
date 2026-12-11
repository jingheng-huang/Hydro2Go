"""Re-export of src/funcs/config_values.py for the Basin_delineator modules."""

from __future__ import annotations

import sys
from pathlib import Path

_SRC_DIR = str(Path(__file__).resolve().parents[2] / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from funcs.config_values import (  # noqa: E402,F401
    ACCEPTED_WORDS,
    absolute_path_text,
    clone_cover_decision,
    clone_cover_message,
    default_database_root,
    new_cfg_parser,
    normalize_path_text,
    parse_bool,
    read_cfg,
    running_under_linux,
    validation_enabled,
)

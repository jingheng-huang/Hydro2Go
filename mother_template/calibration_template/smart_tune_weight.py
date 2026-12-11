#!/usr/bin/env python3
"""Run_calibration launcher for the Smart Tune controller.

The implementation lives in Runmodel/utilities/smart_tune_weight.py (one copy
per model, updated together with the other utilities). This file only locates
that module and runs its command line.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path


def _controller_path() -> Path:
    here = Path(__file__).resolve().parent
    candidates = []
    root = os.environ.get("SPHY_RUNMODEL_ROOT", "").strip()
    if root:
        candidates.append(Path(root) / "utilities" / "smart_tune_weight.py")
    candidates += [
        here.parent / "utilities" / "smart_tune_weight.py",        # Runmodel/Run_calibration -> Runmodel/utilities
        here / "utilities" / "smart_tune_weight.py",               # manager/agent copies
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise SystemExit("smart_tune_weight.py controller not found; looked in:\n  " + "\n  ".join(str(c) for c in candidates))


def main(argv=None) -> int:
    path = _controller_path()
    spec = importlib.util.spec_from_file_location("smart_tune_weight_controller", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())

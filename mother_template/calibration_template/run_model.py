#!/usr/bin/env python3
"""Cross-platform PEST model command for generated Run_calibration folders."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def find_runmodel_root(script_dir: Path) -> Path:
    env_root = os.environ.get("SPHY_RUNMODEL_ROOT", "").strip()
    if env_root:
        return Path(env_root).resolve()

    for candidate in (script_dir, script_dir.parent, script_dir.parent.parent):
        if (candidate / "input").is_dir() and (candidate / "sphy.py").is_file():
            return candidate.resolve()

    return script_dir.resolve()


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    script_dir = Path(__file__).resolve().parent
    cfg_file = Path(argv[0]) if argv else script_dir / "standard_global.cfg"
    if not cfg_file.is_absolute():
        cfg_file = script_dir / cfg_file

    sphy_file = script_dir / "sphy.py"
    if not sphy_file.is_file():
        print(f"Error: sphy.py not found: {sphy_file}", file=sys.stderr)
        return 1
    if not cfg_file.is_file():
        print(f"Error: config file not found: {cfg_file}", file=sys.stderr)
        return 1

    runmodel_root = find_runmodel_root(script_dir)
    env = os.environ.copy()
    env["SPHY_RUNMODEL_ROOT"] = str(runmodel_root)
    env["PYTHONPATH"] = str(script_dir) + os.pathsep + env.get("PYTHONPATH", "")

    simu_out = script_dir / "SIMU.OUT"
    try:
        simu_out.unlink()
    except FileNotFoundError:
        pass

    command = [sys.executable, str(sphy_file), str(cfg_file)]
    return subprocess.call(command, cwd=str(script_dir), env=env)


if __name__ == "__main__":
    raise SystemExit(main())

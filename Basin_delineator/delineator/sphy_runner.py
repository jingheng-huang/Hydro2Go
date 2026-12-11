"""Run generated SPHY preprocess cfg files."""

from __future__ import annotations

import re
import os
import subprocess
import sys
from pathlib import Path


def to_bash_path(path_like) -> str:
    """Convert Windows drive paths to WSL-style paths for bash commands."""
    text = str(path_like).replace("\\", "/")
    match = re.match(r"^([A-Za-z]):/(.*)$", text)
    if match:
        return f"/mnt/{match.group(1).lower()}/{match.group(2)}"
    return text


BOOTSTRAP_ENV = "SPHY_PREPROCESS_BOOTSTRAP"


def run_generated_preprocess_cfgs(cfg_paths: list[str], bootstrap: bool = False) -> None:
    """Run run_preprocess.sh for every cfg; bootstrap=True marks the observation bootstrap pass (no forcing stage)."""
    unique_cfg_paths = []
    seen = set()
    for cfg_path in cfg_paths:
        normalized = str(cfg_path)
        if normalized in seen:
            continue
        seen.add(normalized)
        unique_cfg_paths.append(cfg_path)

    if not unique_cfg_paths:
        print("No SPHY preprocess cfg files generated; skipping run_preprocess.sh.")
        return

    run_script = Path(__file__).resolve().parents[2] / "run_preprocess.sh"
    if not run_script.exists():
        raise FileNotFoundError(f"run_preprocess.sh not found: {run_script}")

    failed = []
    env = os.environ.copy()
    env["PYTHON"] = sys.executable
    env.setdefault("SPHY_EXISTING_OUTPUT_ACTION", "o")
    if bootstrap:
        env[BOOTSTRAP_ENV] = "1"
    else:
        env.pop(BOOTSTRAP_ENV, None)

    for cfg_path in unique_cfg_paths:
        cmd = ["bash", to_bash_path(run_script), to_bash_path(cfg_path)]
        print("=" * 100)
        print(f"Running SPHY preprocess cfg: {cfg_path}")
        print(f"Command: {' '.join(cmd)}")
        print("=" * 100)

        completed = subprocess.run(
            cmd,
            check=False,
            universal_newlines=True,
            stdin=subprocess.DEVNULL,
            env=env,
        )

        if completed.returncode == 0:
            print(f"SUCCESS | {cfg_path}")
        elif completed.returncode == 139:
            failed.append((cfg_path, completed.returncode))
            print(f"FAILED | segmentation fault (returncode=139) | {cfg_path}")
        else:
            failed.append((cfg_path, completed.returncode))
            print(f"FAILED | returncode={completed.returncode} | {cfg_path}")

    if failed:
        details = ", ".join(f"{path} (returncode={code})" for path, code in failed)
        raise RuntimeError(f"run_preprocess.sh failed for: {details}")

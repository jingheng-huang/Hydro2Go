#!/usr/bin/env python3
"""Run a Runmodel folder with this Python and compare its output with a reference.

    <runtime python> check_model_run.py --model Runmodel [--reference output_ref] [--rtol 1e-6]

The model runs in a copy of the folder (the original stays untouched). Every
CSV and NetCDF output file is compared with the file of the same name in the
reference folder: numbers within the relative tolerance (1e-6 by default;
other operating systems and math libraries round differently), everything
else exactly. run_summary.json is skipped (time stamps and paths). Exit code 1
when a file is missing or differs.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def runtime_environment(run_dir: Path | None = None, prefix: Path | None = None) -> dict[str, str]:
    """What the package launcher (model/hydro2go.py) sets for a runtime at ``prefix``."""
    prefix = Path(prefix or sys.prefix)
    env = os.environ.copy()
    if os.name == "nt":
        paths, share = [prefix, prefix / "Library" / "bin", prefix / "Scripts"], prefix / "Library" / "share"
        plugins = prefix / "Library" / "lib" / "gdalplugins"
    else:
        paths, share, plugins = [prefix / "bin"], prefix / "share", prefix / "lib" / "gdalplugins"
    env["PATH"] = os.pathsep.join(map(str, paths)) + os.pathsep + env.get("PATH", "")
    env.update({"PYTHONNOUSERSITE": "1", "GDAL_DATA": str(share / "gdal"), "PROJ_DATA": str(share / "proj"),
                "PROJ_LIB": str(share / "proj"), "GDAL_DRIVER_PATH": str(plugins)})
    if run_dir is not None:
        env.update({"PYTHONPATH": str(run_dir), "SPHY_RUNMODEL_ROOT": str(run_dir)})
    return env


RESIDUAL_ATOL = 1e-4


def _differences(pairs, rtol: float) -> tuple[float, str]:
    """Worst difference of (name, new, reference) arrays relative to each column's largest reference value.

    Error and residual columns only have to stay below RESIDUAL_ATOL."""
    import numpy as np
    worst, where = 0.0, ""
    for name, x, y in pairs:
        if x.shape != y.shape:
            return float("inf"), f"{name} (shape)"
        if not np.array_equal(np.isnan(x), np.isnan(y)):
            return float("inf"), f"{name} (missing values)"
        scale = np.nanmax(np.abs(y)) if np.isfinite(y).any() else 0.0
        if "error" in name or "residual" in name or scale < RESIDUAL_ATOL:
            scale = max(scale, RESIDUAL_ATOL / rtol)
        diff = np.nanmax(np.abs(x - y)) if x.size and np.isfinite(y).any() else 0.0
        score = diff / scale if scale > 0 else (0.0 if diff == 0 else float("inf"))
        if score > worst:
            worst, where = float(score), name
    return worst, where


def compare(output: Path, reference: Path, rtol: float, keep: Path | None = None) -> list[str]:
    """Compare every CSV and NetCDF file of ``reference`` with ``output``.

    ``keep``: folder to copy the differing output files to (for inspection).
    """
    import numpy as np
    import pandas as pd
    problems = []
    for ref in sorted(reference.rglob("*")):
        if not ref.is_file() or ref.name == "run_summary.json":
            continue
        rel = ref.relative_to(reference)
        new = output / rel
        if not new.is_file():
            problems.append(f"missing: {rel}")
            continue
        if new.read_bytes() == ref.read_bytes():
            continue
        if ref.suffix == ".csv":
            a, b = pd.read_csv(new), pd.read_csv(ref)
            if list(a.columns) != list(b.columns) or a.shape != b.shape:
                problems.append(f"shape/columns differ: {rel}")
                continue
            num = list(b.select_dtypes("number").columns)
            other = [c for c in b.columns if c not in num]
            if not a[other].equals(b[other]):
                problems.append(f"text columns differ: {rel}")
                continue
            pairs = [(c, a[c].to_numpy(float), b[c].to_numpy(float)) for c in num]
        elif ref.suffix == ".nc":
            import netCDF4
            with netCDF4.Dataset(new) as A, netCDF4.Dataset(ref) as B:
                if set(A.variables) != set(B.variables):
                    problems.append(f"variables differ: {rel}")
                    continue
                pairs = [(v, np.ravel(A[v][:].filled(np.nan)).astype(float),
                          np.ravel(B[v][:].filled(np.nan)).astype(float))
                         for v in B.variables if B[v].dtype.kind in "fiu"]
        else:
            continue
        worst, where = _differences(pairs, rtol)
        if worst > rtol:
            problems.append(f"values differ: {rel} column {where} (difference {worst:.3g} of the column's largest value)")
            if keep is not None:
                (keep / rel).parent.mkdir(parents=True, exist_ok=True)
                (keep / rel).write_bytes(new.read_bytes())
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--rtol", type=float, default=1e-6)
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix="hydro2go model check "))
    run_dir = work / "Runmodel"
    shutil.copytree(args.model, run_dir, ignore=shutil.ignore_patterns("output", "diagnostics", "__pycache__"))
    (run_dir / "output").mkdir()
    result = subprocess.run([sys.executable, "sphy.py", "standard_global.cfg"], cwd=run_dir,
                            env=runtime_environment(run_dir))
    if result.returncode != 0:
        print(f"model run failed (exit code {result.returncode})")
        return 1
    print(f"model run OK: {run_dir / 'output'}")
    if not args.reference:
        return 0
    problems = compare(run_dir / "output", args.reference, args.rtol)
    for problem in problems:
        print(problem)
    print("output matches the reference" if not problems else f"{len(problems)} file(s) differ")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())

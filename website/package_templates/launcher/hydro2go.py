#!/usr/bin/env python3
"""Hydro2Go package launcher: one program for Windows, macOS and Linux.

The double-click files next to the model folder (Run-Windows.bat,
Run-macOS.command, run-linux.sh) only prepare the shared Python runtime and
then start this file with it. Everything else happens here:

  python hydro2go.py            menu
  python hydro2go.py run        (menu 1) run the model with ../model_settings.cfg
  python hydro2go.py calibrate [N]  (menu 2) local automatic calibration (PEST++), N model runs at a time
  python hydro2go.py notebooks [ARGS]  (menu 3) course notebooks in Jupyter; ARGS go to Jupyter
  python hydro2go.py parameters (menu 4) copy the calibrated parameters into ../model_settings.cfg
  python hydro2go.py check      test the runtime (imports only)

Package layout:
  <package>/model_settings.cfg   model configuration (the user edits this one)
  <package>/results/             model_output/ and calibration/ (copies)
  <package>/notebooks/           the course notebooks (Day*.ipynb) and h2g.py
  <package>/model/               this file, Runmodel/, observations/, ...
"""

from __future__ import annotations

import configparser
import csv
import filecmp
import importlib.util
import json
import math
import re
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MODEL_DIR = Path(__file__).resolve().parent
PACKAGE_DIR = MODEL_DIR.parent
RUN_DIR = MODEL_DIR / "Runmodel"
CALIBRATION_DIR = RUN_DIR / "Run_calibration"
SETTINGS = PACKAGE_DIR / "model_settings.cfg"
MODEL_CFG = RUN_DIR / "standard_global.cfg"
RESULTS_DIR = PACKAGE_DIR / "results"
NOTEBOOK_DIR = PACKAGE_DIR / "notebooks"
IS_WINDOWS = os.name == "nt"
IS_MACOS = sys.platform == "darwin"

# Smart Tune files that summarise a calibration (same set as the website's
# Autocalibration_Result for HPC calibrations).
CALIBRATION_RESULT_FILES = (
    "smart_tune_summary.json", "smart_tune_state.json", "smart_tune_best_candidate.json",
    "smart_tune_best_parameters.csv", "smart_tune_runoff_parameters.csv",
    "smart_tune_compromise_parameters.csv",
    "smart_tune_final_config.cfg", "smart_tune_final_config.json",
)


class LauncherError(Exception):
    pass


def say(text: str = "") -> None:
    print(text, flush=True)


def banner(title: str) -> None:
    say("=" * 60)
    say(title)
    say("=" * 60)


# ---------------------------------------------------------------- environment

def runtime_environment() -> dict[str, str]:
    """Environment for the model and PEST: this Python's runtime first on PATH."""
    prefix = Path(sys.prefix)
    env = os.environ.copy()
    if IS_WINDOWS:
        paths = [prefix, prefix / "Library" / "bin", prefix / "Scripts"]
        share = prefix / "Library" / "share"
        plugins = prefix / "Library" / "lib" / "gdalplugins"
    else:
        paths = [prefix / "bin"]
        share = prefix / "share"
        plugins = prefix / "lib" / "gdalplugins"
        lib = str(prefix / "lib")
        key = "DYLD_FALLBACK_LIBRARY_PATH" if IS_MACOS else "LD_LIBRARY_PATH"
        env[key] = lib + (os.pathsep + env[key] if env.get(key) else "")
    paths.append(RUN_DIR / "utilities")
    env["PATH"] = os.pathsep.join(str(p) for p in paths) + os.pathsep + env.get("PATH", "")
    env["CONDA_PREFIX"] = str(prefix)
    env["PYTHON"] = sys.executable
    env["SPHY_PYTHON"] = sys.executable
    env["PYTHONPATH"] = str(RUN_DIR) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PYTHONNOUSERSITE"] = "1"
    env["SPHY_RUNMODEL_ROOT"] = str(RUN_DIR)
    if (share / "gdal").is_dir():
        env["GDAL_DATA"] = str(share / "gdal")
    if (share / "proj").is_dir():
        env["PROJ_DATA"] = env["PROJ_LIB"] = str(share / "proj")
    # GDAL's format plugins (netCDF, HDF5, GRIB); conda only sets this on activation.
    if plugins.is_dir():
        env["GDAL_DRIVER_PATH"] = str(plugins)
    return env


def notebook_environment() -> dict[str, str]:
    """Environment for Jupyter and its kernels: the runtime's, with its own kernelspec before the user's."""
    env = runtime_environment()
    env.pop("PYTHONPATH", None)
    env.pop("MPLBACKEND", None)  # inline figures
    env["JUPYTER_PREFER_ENV_PATH"] = "1"
    return env


def can_open_browser() -> bool:
    if os.environ.get("HYDRO2GO_NO_OPEN"):
        return False
    # Linux without a desktop: a text browser would take over the terminal.
    return IS_WINDOWS or IS_MACOS or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


# Longest path inside a package [characters] (Run_calibration/agentN/utilities/__pycache__/...) and the Windows
# path limit without LongPathsEnabled.
DEEPEST_PACKAGE_PATH = 110
WINDOWS_MAX_PATH = 260
SUGGESTED_FOLDER = "C:\\Hydro2Go\\" if IS_WINDOWS else "~/Hydro2Go/"
CLOUD_FOLDERS = ("onedrive", "dropbox", "google drive", "googledrive", "mobile documents", "clouddocs", "cloudstorage",
                 "icloud drive", "box sync")


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.relative_to(folder)
        return True
    except ValueError:
        return False


def location_warnings(package: Path = PACKAGE_DIR) -> list[str]:
    """Warnings for a package in a temporary folder, in a cloud-synced folder or, on Windows, in a too long path."""
    warnings = []
    move = f"Unzip the whole package into a short folder of your own, e.g. {SUGGESTED_FOLDER}<package name>."
    if _inside(package, Path(tempfile.gettempdir()).resolve()):
        warnings.append(f"This package is in a temporary folder, which the system may delete. {move}")
    synced = [part for part in package.parts if part.lower().startswith(CLOUD_FOLDERS)]
    for key in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer"):
        if os.environ.get(key) and _inside(package, Path(os.environ[key])):
            synced.append(Path(os.environ[key]).name)
    icloud = Path.home() / "Library" / "Mobile Documents" / "com~apple~CloudDocs"
    if IS_MACOS and any(_inside(package, Path.home() / name) and (icloud / name).is_dir()
                        for name in ("Desktop", "Documents")):
        synced.append("iCloud Drive (Desktop & Documents)")
    if synced:
        warnings.append(f"This package is in a folder that a cloud service syncs ({synced[0]}). The model and the "
                        f"calibration write many files, which the sync can lock or duplicate. {move}")
    if IS_WINDOWS and len(str(package)) + 1 + DEEPEST_PACKAGE_PATH > WINDOWS_MAX_PATH - 10:
        warnings.append(f"The folder of this package has a long path ({len(str(package))} characters): the deepest "
                        f"files of a calibration would pass Windows' limit of {WINDOWS_MAX_PATH} characters. {move}")
    return warnings


def open_folder(path: Path) -> None:
    if os.environ.get("HYDRO2GO_NO_OPEN"):
        return
    try:
        if IS_WINDOWS:
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif IS_MACOS:
            subprocess.run(["open", str(path)], check=False)
        elif shutil.which("xdg-open") and os.environ.get("DISPLAY"):
            subprocess.run(["xdg-open", str(path)], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


# ------------------------------------------------------------- configuration

def settings_to_model() -> None:
    """Copy ../model_settings.cfg over Runmodel/standard_global.cfg before a run."""
    if not SETTINGS.is_file():
        if MODEL_CFG.is_file():
            shutil.copy2(MODEL_CFG, SETTINGS)
            say(f"Created {SETTINGS.name} from the model configuration.")
            return
        raise LauncherError(f"Configuration not found: {SETTINGS}")
    if not MODEL_CFG.is_file() or not filecmp.cmp(SETTINGS, MODEL_CFG, shallow=False):
        shutil.copy2(SETTINGS, MODEL_CFG)


def model_to_settings(before: float | None) -> None:
    """A calibration may install its final configuration into the model: show it at the top too."""
    if before is None or not MODEL_CFG.is_file():
        return
    if MODEL_CFG.stat().st_mtime > before and not filecmp.cmp(SETTINGS, MODEL_CFG, shallow=False):
        backup = SETTINGS.with_name("model_settings.before_calibration.cfg")
        shutil.copy2(SETTINGS, backup)
        shutil.copy2(MODEL_CFG, SETTINGS)
        template = CALIBRATION_DIR / "standard_global.tpl"
        if template.is_file():
            # The installed file holds ddfg/ddfdg as products of factors: write numbers as menu 4 does.
            text, _ = settings_with_calibrated(SETTINGS.read_text(encoding="utf-8"),
                                               MODEL_CFG.read_text(encoding="utf-8"), template)
            SETTINGS.write_text(text, encoding="utf-8")
        say(f"The calibration installed its final configuration into {SETTINGS.name}")
        say(f"(the previous one is kept as {backup.name}).")


def mirror(source: Path, target: Path) -> None:
    if not source.is_dir():
        return
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target)


# ------------------------------------------------------------------- actions

def action_check() -> int:
    banner("Hydro2Go runtime check")
    say(f"Python: {sys.executable}")
    say(f"Version: {platform.python_version()} on {platform.system()} {platform.machine()}")
    code = ("import pcraster, numpy, pandas, scipy, netCDF4, xarray, rasterio, fiona, "
            "geopandas, rioxarray, rasterstats, openpyxl, pyproj\n"
            "from osgeo import gdal\n"
            "assert gdal.GetDriverByName('PCRaster') and gdal.GetDriverByName('netCDF'), 'GDAL drivers missing'\n"
            "print('GDAL', gdal.__version__, '| numpy', numpy.__version__, '| pandas', pandas.__version__)\n")
    result = subprocess.run([sys.executable, "-c", code], env=runtime_environment())
    if result.returncode != 0:
        raise LauncherError("The runtime could not import the model libraries.")
    code = ("import notebook, nbconvert, ipykernel, matplotlib\n"
            "print('Course notebooks: Jupyter Notebook', notebook.__version__, '| matplotlib', matplotlib.__version__)\n")
    if subprocess.run([sys.executable, "-c", code], env=notebook_environment()).returncode != 0:
        raise LauncherError("The runtime could not import Jupyter and matplotlib (course notebooks, menu 3).")
    say("Runtime OK.")
    return 0


def action_run() -> int:
    banner("Run the SPHY model")
    if not (RUN_DIR / "sphy.py").is_file():
        raise LauncherError(f"sphy.py not found in {RUN_DIR}")
    settings_to_model()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    log_dir = RUN_DIR / "diagnostics" / f"run-{stamp}"
    log_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(MODEL_CFG, log_dir / "config_used.cfg")
    (RUN_DIR / "output").mkdir(exist_ok=True)
    say(f"Configuration: {SETTINGS}")
    say(f"Configuration backup: {log_dir / 'config_used.cfg'}")
    say()
    result = subprocess.run([sys.executable, str(RUN_DIR / "sphy.py"), str(MODEL_CFG)],
                            cwd=str(RUN_DIR), env=runtime_environment())
    if result.returncode != 0:
        raise LauncherError(f"The model run failed (exit code {result.returncode}).")
    target = RESULTS_DIR / "model_output"
    mirror(RUN_DIR / "output", target)
    say()
    banner("Model run completed")
    say(f"Results: {target}")
    open_folder(target)
    return 0


NOTEBOOK_MODULES = ("notebook", "ipykernel", "matplotlib")


def action_notebooks(extra: list[str] | None = None) -> int:
    """Jupyter Notebook of this runtime in ../notebooks, bound to 127.0.0.1 without a token; extra arguments go to it."""
    banner("Course notebooks")
    if not (NOTEBOOK_DIR / "h2g.py").is_file():
        raise LauncherError(f"The course notebooks were not found in {NOTEBOOK_DIR}. "
                            "Download the package again from the website.")
    missing = [name for name in NOTEBOOK_MODULES if importlib.util.find_spec(name) is None]
    if missing:
        raise LauncherError(f"This Python has no {', '.join(missing)}: {sys.executable}. The Hydro2Go runtime has "
                            "them: start the launcher without HYDRO2GO_PYTHON, or install them into that Python.")
    browser = can_open_browser()
    command = [sys.executable, "-m", "notebook", "--ServerApp.ip=127.0.0.1", "--IdentityProvider.token=",
               "--ServerApp.terminals_enabled=False", f"--ServerApp.open_browser={browser}", *(extra or [])]
    say(f"Notebooks: {NOTEBOOK_DIR}")
    say("Jupyter opens them in your web browser." if browser else
        "Open the address http://127.0.0.1:.../tree that Jupyter prints below in a web browser.")
    say("Open the notebook of the day and run its cells from top to bottom with Shift + Enter.")
    say("Keep this window open while you work. To stop Jupyter: press Ctrl+C in this window")
    say("(twice on macOS and Linux), or close the window.")
    say()
    process = subprocess.Popen(command, cwd=str(NOTEBOOK_DIR), env=notebook_environment())
    interrupted = False
    while True:
        try:
            code = process.wait()
            break
        except KeyboardInterrupt:
            interrupted = True  # Jupyter handles Ctrl+C itself
    if code != 0 and not interrupted:
        raise LauncherError(f"Jupyter stopped with exit code {code}.")
    say("Jupyter stopped.")
    return 0


def calibrated_parameter_count() -> int:
    """Rows of Run_calibration/parameter.csv that PEST adjusts (PARTRANS not fixed or tied)."""
    table = CALIBRATION_DIR / "parameter.csv"
    if not table.is_file():
        return 0
    with table.open(newline="", encoding="utf-8-sig") as handle:
        return sum(str(row.get("PARTRANS") or "").strip().lower() not in ("", "fixed", "tied")
                   for row in csv.DictReader(handle))


def calibration_agents(requested: str | None = None) -> str:
    """Number of parallel model runs: from the command line, PEST_AGENTS_NUM or asked; default parameters + 1."""
    cores = os.cpu_count() or 2
    parameters = calibrated_parameter_count()
    default = max(1, min(parameters + 1, cores - 1))
    value = requested or os.environ.get("PEST_AGENTS_NUM", "").strip()
    if not value and sys.stdin.isatty():
        say(f"This computer has {cores} CPU cores. Each model run in parallel uses one core and some memory.")
        say(f"{parameters} parameters are calibrated: one PEST step runs {parameters + 1} models.")
        try:
            value = input(f"How many model runs at a time? (1-{cores}, Enter = {default}): ").strip()
        except EOFError:
            value = ""
    if not value:
        return str(default)
    if not value.isdigit() or not 1 <= int(value) <= cores:
        raise LauncherError(f"The number of model runs at a time must be between 1 and {cores}, not '{value}'.")
    return value


def prepare_pest_binaries() -> None:
    if IS_WINDOWS:
        return
    for path in CALIBRATION_DIR.iterdir():
        if path.is_file() and (path.name.startswith(("pestpp-", "tsproc")) or path.suffix == ".sh"):
            path.chmod(path.stat().st_mode | 0o755)
            if IS_MACOS:
                subprocess.run(["xattr", "-d", "com.apple.quarantine", str(path)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def ensure_pyemu() -> None:
    """pyemu ships in the runtime; a self-installed environment may still lack it."""
    env = runtime_environment()
    if subprocess.run([sys.executable, "-c", "import pyemu"], env=env,
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
        return
    say("Installing pyemu 1.4.0 for the calibration ...")
    if subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", "pyemu==1.4.0"], env=env).returncode != 0:
        raise LauncherError("pyemu could not be installed.")


def action_calibrate(requested: str | None = None) -> int:
    banner("Automatic calibration (PEST++)")
    if not CALIBRATION_DIR.is_dir():
        raise LauncherError("This package has no local calibration folder (model/Runmodel/Run_calibration).")
    if IS_MACOS and platform.machine() != "arm64":
        raise LauncherError("The PEST++ and TSPROC programs in this package are built for Apple Silicon Macs. "
                            "On an Intel Mac use a Linux machine or the Hydro2Go HPC for the calibration.")
    entry = CALIBRATION_DIR / ("run_calibration-windows.cmd" if IS_WINDOWS else "run_calibration-linux.sh")
    if not entry.is_file():
        raise LauncherError(f"PEST entry point not found: {entry}")
    settings_to_model()
    prepare_pest_binaries()
    ensure_pyemu()
    env = runtime_environment()
    env["PEST_AGENTS_NUM"] = calibration_agents(requested)
    env.setdefault("PEST_MAX_AUTO_AGENTS", env["PEST_AGENTS_NUM"])
    env.setdefault("PEST_SUBMIT_BACKEND", "local")
    env.setdefault("PEST_SENDING_JOBS", "yes")
    if IS_WINDOWS:
        env.setdefault("PEST_WINDOWS_QUICK_DEFAULTS", "no")
        env["HYDRO2GO_SUPPRESS_PEST_PAUSE"] = "1"
        command = ["cmd", "/c", entry.name]
    else:
        command = ["bash", entry.name]
        # Keep the Mac awake: a calibration runs for hours (several Smart Tune rounds).
        if IS_MACOS and shutil.which("caffeinate"):
            command = ["caffeinate", "-i"] + command
    say(f"Model runs at a time: {env['PEST_AGENTS_NUM']}")
    say("A calibration takes hours. Do not close this window until it has finished.")
    say()
    before = MODEL_CFG.stat().st_mtime if MODEL_CFG.is_file() else None
    result = subprocess.run(command, cwd=str(CALIBRATION_DIR), env=env)
    if result.returncode != 0:
        raise LauncherError(f"The calibration failed (exit code {result.returncode}).")
    model_to_settings(before)
    target = RESULTS_DIR / "calibration"
    target.mkdir(parents=True, exist_ok=True)
    for source in [RUN_DIR / "calibration_run_report.csv"] + [CALIBRATION_DIR / name for name in CALIBRATION_RESULT_FILES]:
        if source.is_file():
            shutil.copy2(source, target / source.name)
    say()
    banner("Automatic calibration completed")
    say(f"Summary: {target}")
    say(f"All calibration files: {CALIBRATION_DIR}")
    open_folder(target)
    return 0


def model_utility(name: str):
    """A module of model/Runmodel/utilities (e.g. smart_tune_weight), loaded from its file."""
    path = RUN_DIR / "utilities" / f"{name}.py"
    if not path.is_file():
        raise LauncherError(f"Model utility not found: {path}")
    spec = importlib.util.spec_from_file_location(f"hydro2go_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def report_rows(report: Path) -> list[dict]:
    if not report.is_file():
        raise LauncherError(f"Calibration report not found: {report}")
    with report.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def report_row_config(rows: list[dict], run: str) -> str:
    """The model configuration lines PEST changes, filled with the values of report row RunRecordRow = run."""
    matches = [row for row in rows if str(row.get("RunRecordRow") or "").strip() == run]
    if len(matches) != 1:
        raise LauncherError(f"The calibration report has {len(matches)} rows for run {run}, not one.")
    tune = model_utility("smart_tune_weight")
    try:
        return tune.render_report_row_config(CALIBRATION_DIR, matches[0])
    except tune.SmartTuneError as exc:
        raise LauncherError(str(exc)) from exc


def load_rank_module():
    """rank_calibration_runs.py, packaged next to this file: the website's combined ranking."""
    path = MODEL_DIR / "rank_calibration_runs.py"
    if not path.is_file():
        raise LauncherError(f"Ranking program not found: {path}")
    spec = importlib.util.spec_from_file_location("hydro2go_rank_calibration_runs", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def best_ranked_run(report: Path) -> tuple[str, str]:
    """(RunRecordRow, title) of the run the combined ranking puts first: the same rule as the
    website's selection of an HPC calibration without Smart Tune (hpc_service._rank_likely_best)."""
    rank = load_rank_module()
    try:
        _, _, rows = rank.read_report_metrics(report, rank.collect_exclude_patterns(()), check_model=False)
    except ValueError as exc:
        raise LauncherError(f"Cannot read {report}: {exc}") from exc
    rows, _ = rank.deduplicate_rows_by_parameters(rows)
    selection = rank.select_candidates_with_threshold_relaxation(rows, dict(rank.DEFAULT_SCREEN_THRESHOLDS), 1)
    candidates = selection.get("candidates") or []
    if not candidates:
        raise LauncherError(f"No run of {report} has all its calibration metrics, so none can be ranked. "
                            "Let the calibration finish, then use this option again.")
    run = str(candidates[0]["row"].get("run_record") or "").strip()
    if not re.fullmatch(r"[1-9][0-9]*", run):
        raise LauncherError(f"The best ranked row of {report} has no valid RunRecordRow.")
    return run, str(selection.get("title") or "Likely Best")


def calibrated_source() -> tuple[str, str]:
    """(cfg text with the calibrated values, their source): the newest Smart Tune, HPC or local calibration result."""
    candidates = []
    for path in (CALIBRATION_DIR / "smart_tune_final_config.cfg",
                 RESULTS_DIR / "calibration" / "smart_tune_final_config.cfg"):
        if path.is_file():
            candidates.append((path.stat().st_mtime, 3, "smart_tune", path))
    hpc_summary = RESULTS_DIR / "calibration" / "selected_run_summary.json"
    if hpc_summary.is_file():
        candidates.append((hpc_summary.stat().st_mtime, 2, "hpc", hpc_summary))
    local_report = RUN_DIR / "calibration_run_report.csv"
    if (CALIBRATION_DIR / "pest.pst").is_file() and local_report.is_file():
        candidates.append((local_report.stat().st_mtime, 1, "local", local_report))
    if not candidates:
        raise LauncherError("No calibrated parameters yet: run the automatic calibration (menu 2) until it has "
                            "finished, then use this option.")
    _, _, kind, path = max(candidates, key=lambda item: item[:2])
    where = path.relative_to(PACKAGE_DIR)
    if kind == "smart_tune":
        row = ""
        try:
            row = str(json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
                      .get("selected_run_record_row") or "")
        except (OSError, ValueError):
            pass
        return (path.read_text(encoding="utf-8"),
                f"Smart Tune final configuration {where}" + (f" (PEST run {row})" if row else ""))
    if kind == "hpc":
        try:
            summary = json.loads(path.read_text(encoding="utf-8"))
            run = str(int(summary["row_number"]))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise LauncherError(f"Cannot read {where}: {exc}") from exc
        report = path.with_name("calibration_run_report.csv")
        title = summary.get("title") or "selected run"
        return (report_row_config(report_rows(report), run),
                f"HPC calibration, PEST run {run} ({title}) of {report.relative_to(PACKAGE_DIR)}")
    rows = report_rows(path)
    run, title = best_ranked_run(path)
    return (report_row_config(rows, run),
            f"local calibration, PEST run {run} ({title}, combined ranking) of {where}")


def calibrated_templates(template: Path) -> dict[tuple[str, str], str]:
    """{(section, option): template value without the delimiters} of the lines PEST changes,
    e.g. ('GLACIER', 'ddfg'): 'DDF_SNOW * ICE_RATIO'."""
    lines = template.read_text(encoding="utf-8").splitlines()
    header = lines[0].split() if lines else []
    if len(header) < 2 or header[0].lower() != "ptf":
        raise LauncherError(f"{template} is not a PEST template.")
    delimiter, section, options = header[1], "", {}
    for line in lines[1:]:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1]
        elif delimiter in line and "=" in line and section and not stripped.startswith("#"):
            option, value = (part.strip() for part in line.split("=", 1))
            options[(section, option)] = re.sub(r"\s+", " ", value.replace(delimiter, " ")).strip()
    return options


_NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_PRODUCT = re.compile(r"^\s*{0}(?:\s*\*\s*{0})*\s*$".format(_NUMBER.pattern))


def same_value(old: str, new: str) -> bool:
    """True when two cfg values only differ in how the numbers are written.

    "1.0" = "1.00000000", "[0.0002]" = "[2.00e-04]", "6.0" = "4.0 * 1.5" (the
    template writes some parameters as products of factors).
    """
    if old.strip() == new.strip():
        return True
    if _PRODUCT.match(old) and _PRODUCT.match(new):
        values = [math.prod(float(x) for x in _NUMBER.findall(v)) for v in (old, new)]
        return math.isclose(values[0], values[1], rel_tol=1e-9, abs_tol=1e-12)
    old_numbers, new_numbers = _NUMBER.findall(old), _NUMBER.findall(new)
    skeleton = lambda value: re.sub(r"\s+", "", _NUMBER.sub("#", value))
    return (skeleton(old) == skeleton(new) and len(old_numbers) == len(new_numbers)
            and all(math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-12)
                    for a, b in zip(old_numbers, new_numbers)))


def calibrated_values(source: str, template: Path) -> tuple[dict, dict]:
    """({(section, option): value in the cfg text source}, {(section, option): relation}) of the lines
    PEST changes; the keys are lower case."""
    calibrated = configparser.RawConfigParser(inline_comment_prefixes=("#", ";"), strict=False)
    calibrated.optionxform = str
    calibrated.read_string(source)
    values, relations = {}, {}
    for (section, option), relation in calibrated_templates(template).items():
        if not calibrated.has_option(section, option):
            raise LauncherError(f"The calibrated configuration has no value for [{section}] {option}.")
        values[(section.lower(), option.lower())] = calibrated.get(section, option).strip()
        relations[(section.lower(), option.lower())] = relation
    return values, relations


def settings_with_values(text: str, values: dict, relations: dict) -> tuple[str, list, set]:
    """(new text, [(option, old, new)], found keys): the cfg text with the given values, other lines kept."""
    lines = text.splitlines(keepends=True)
    section, changes, found, notes = "", [], set(), {}
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].lower()
            continue
        if "=" not in line or stripped.startswith(("#", ";")):
            continue
        prefix, old = line.split("=", 1)
        key = (section, prefix.strip().lower())
        if key not in values:
            continue
        found.add(key)
        old = old.split("#", 1)[0].strip()
        new = values[key]
        if same_value(old, new) and not ("*" in old and _PRODUCT.match(old)):
            continue
        if "*" in new and _PRODUCT.match(new):
            factors = _NUMBER.findall(new)
            note = f"# {prefix.strip()} = {relations[key]} = {' * '.join(factors)} (calibrated)\n"
            new = f"{math.prod(float(x) for x in factors):.10g}"
            if index and lines[index - 1].startswith(f"# {prefix.strip()} = ") \
                    and lines[index - 1].rstrip().endswith("(calibrated)"):
                lines[index - 1] = note
            else:
                notes[index] = note
        newline = "\n" if line.endswith("\n") else ""
        lines[index] = f"{prefix}= {new}{newline}"
        changes.append((prefix.strip(), old, new))
    return "".join(notes.get(index, "") + line for index, line in enumerate(lines)), changes, found


def settings_with_calibrated(text: str, source: str, template: Path) -> tuple[str, list]:
    """(settings text with the calibrated values of the cfg text source, [(option, old, new)]).
    Also used by the website to install an HPC calibration's parameters into the package."""
    values, relations = calibrated_values(source, template)
    new_text, changes, found = settings_with_values(text, values, relations)
    missing = sorted(option for (_, option) in set(values) - found)
    if missing:
        raise LauncherError(f"The model settings lack the calibrated options: {', '.join(missing)}")
    return new_text, changes


def action_parameters() -> int:
    """Copy the calibrated parameter values into ../model_settings.cfg; all other settings stay as they are."""
    banner("Use the calibrated parameters")
    source, origin = calibrated_source()
    template = CALIBRATION_DIR / "standard_global.tpl"
    if not template.is_file():
        raise LauncherError(f"PEST template not found: {template}")
    if not SETTINGS.is_file():
        settings_to_model()
    text, changes = settings_with_calibrated(SETTINGS.read_text(encoding="utf-8"), source, template)
    say(f"Calibrated parameters: {origin}")
    if not changes:
        say(f"{SETTINGS.name} already has these parameter values.")
    else:
        backup = RUN_DIR / "diagnostics" / f"model_settings-before-parameters-{time.strftime('%Y%m%d-%H%M%S')}.cfg"
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SETTINGS, backup)
        SETTINGS.write_text(text, encoding="utf-8")
        width = max(len(name) for name, _, _ in changes)
        for name, old, new in changes:
            say(f"  {name:<{width}}  {old}  ->  {new}")
        say(f"{len(changes)} value(s) changed in {SETTINGS.name}; all other settings are unchanged.")
        say(f"Previous settings: {backup.relative_to(PACKAGE_DIR)}")
    settings_to_model()
    if sys.stdin.isatty():
        try:
            answer = input("Run the model now with these parameters? (Y/n): ").strip().lower()
        except EOFError:
            answer = "n"
        if answer in ("", "y", "yes"):
            say()
            return action_run()
    say("Type 1 in the menu (or use the 'run' option) to run the model with these parameters.")
    return 0


ACTIONS = {
    "run": ("Run the model", action_run),
    "calibrate": ("Automatic calibration", action_calibrate),
    "notebooks": ("Open the course notebooks", action_notebooks),
    "parameters": ("Use the calibrated parameters in model_settings.cfg", action_parameters),
    "check": ("Check the runtime", action_check),
}
# Fixed menu numbers (README.txt and the notebooks use them); options a package lacks are not shown.
MENU = {"1": "run", "2": "calibrate", "3": "notebooks", "4": "parameters"}


def menu_choices() -> dict[str, str]:
    available = {"calibrate": CALIBRATION_DIR.is_dir(), "parameters": CALIBRATION_DIR.is_dir(),
                 "notebooks": NOTEBOOK_DIR.is_dir()}
    return {number: key for number, key in MENU.items() if available.get(key, True)}


def menu() -> str | None:
    choices = menu_choices()
    banner(f"Hydro2Go - {PACKAGE_DIR.name}")
    for number, key in choices.items():
        say(f"  {number}  {ACTIONS[key][0]}")
    say("  q  Quit")
    say()
    say(f"Model settings: {SETTINGS.name}    Results: results{os.sep}")
    say()
    try:
        answer = input("Type a number and press Enter: ").strip().lower()
    except EOFError:
        return None
    if answer in choices:
        return choices[answer]
    if answer in ACTIONS:
        return answer
    return None


def main(argv: list[str]) -> int:
    for warning in location_warnings():
        say(f"WARNING: {warning}")
    action = argv[0].lower() if argv else menu()
    if action is None:
        return 0
    if action not in ACTIONS:
        say(f"Unknown action: {action}. Use one of: {', '.join(ACTIONS)}")
        return 2
    try:
        if action == "calibrate":
            return action_calibrate(argv[1] if len(argv) > 1 else None)
        if action == "notebooks":
            return action_notebooks(argv[1:])
        return ACTIONS[action][1]()
    except LauncherError as exc:
        say()
        say(f"ERROR: {exc}")
        return 1
    except KeyboardInterrupt:
        say()
        say("Stopped.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

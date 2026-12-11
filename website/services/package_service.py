"""Result package of a job: model, launcher and runtime description."""

from __future__ import annotations

import json
import os
import re
import secrets
import stat
import zipfile
from pathlib import Path
from typing import Any

from services import shapefile_service

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
README_TEMPLATE = ROOT / "package_templates" / "README.txt.template"
# Launcher: three double-click files at the top of the package and the program
# they start (model/hydro2go.py).
LAUNCHER_DIR = ROOT / "package_templates" / "launcher"
# Combined ranking of calibration runs: the launcher's menu 4 uses it for a local calibration.
RANK_SCRIPT = ROOT.parent / "src" / "rank_calibration_runs.py"
# Python runtime: environment.yml (Linux / Intel Mac users build it from this
# file, build_runtime.py builds the Windows and Apple Silicon archives from it)
# and release.json (version, file names and sha256 of the published archives).
RUNTIME_DIR = ROOT / "package_templates" / "runtime"
RUNTIME_ENV_FILE = RUNTIME_DIR / "environment.yml"
RUNTIME_RELEASE_FILE = RUNTIME_DIR / "release.json"
# Course notebooks (Day*.ipynb) and their functions (h2g.py): packaged in notebooks/, opened by launcher menu 3.
COURSE_DIR = REPO_ROOT / "teaching" / "notebooks"
COURSE_NOTEBOOK_PATTERN = "Day*.ipynb"
COURSE_HELPER = "h2g.py"
NOTEBOOK_FOLDER = "notebooks"
DEFAULT_RUNTIME_BASE_URL = "https://hydro2go.org/runtime"
# Everything except the launchers, model_settings.cfg, README.txt and results/
# goes into this folder of the package.
MODEL_FOLDER = "model"
SETTINGS_FILE_NAME = "model_settings.cfg"
# Timeline of the observation windows, drawn by the build in the model folder; packaged in results/.
CALIBRATION_WINDOWS_FILES = ("calibration_windows.html", "calibration_windows.jpg")
PORTABLE_TEXT_SUFFIXES = {
    ".cfg",
    ".tpl",
    ".pst",
    ".dat",
    ".ins",
}
PORTABLE_SCRIPT_SUFFIXES = {".sh", ".cmd", ".bat", ".command"}
DISALLOWED_USER_PATH_RE = re.compile(
    r"(?i)(^|[\s='\"(])("
    r"/mnt/|"
    r"/users/|"
    r"/home/|"
    r"/public/home/|"
    r"/volumes/|"
    r"[a-z]:[\\/]"
    r")"
)


# Build diagnostics that record absolute server paths (RGI file, MERIT tiles,
# basin polygon, pixel cache). Neither the model nor the calibration reads
# them at run time (the model reads scf_bands.tif / scf_weights.tif and
# basin_fraction.map), so they stay on the server.
SERVER_DIAGNOSTIC_FILES = {
    "scf_support.json",
    "glacier_clip_summary.json",
    "flow_direction_quality.json",
    # Copy of the server's preprocess cfg (absolute database and job paths).
    "build_preprocess.cfg",
}
# Run-time helpers of calibration_run_report.csv on the server: its lock file and the row index of
# the appends (only valid for that exact file; a copy is ignored and rebuilt anyway).
REPORT_HELPER_FILES = {"calibration_run_report.csv.lock", "calibration_run_report.csv.index.json"}
# Observation definition records the user needs to document and check the
# calibration (SCF scope/bands/pixel counts, GMB weighting, RGI signature).
# They hold no server paths and are packaged as they are.
OBSERVATION_MANIFEST_NAMES = {"observation_boundary_manifest.json", "snowcoverfraction.manifest.json"}
OBSERVATION_MANIFEST_PREFIXES = ("glacier_gmb_",)
# Run and build records that name server (or HPC) folders: packaged with every
# absolute path reduced to its file name. File names with a row prefix
# (e.g. 873_run_summary.json) are matched by their ending. Every
# other .json/.txt/.log in the package gets the same treatment when it
# contains an absolute path (observation manifests are packaged as they are).
SANITIZED_JSON_FILES = {
    "scf_pixel_check.json", "build_info.json", "preprocess_summary.json",
    "run_summary.json", "water_balance_metadata.json",
    "climate_metadata.json", "scf_metadata.json", "glacier_outputs_metadata.json",
}
SANITIZED_TEXT_SUFFIXES = {".txt", ".log"}
_ABSOLUTE_PATH_VALUE_RE = re.compile(r"^(?:file:/+|[A-Za-z]:[\\/]|[\\/]|~[\\/]|\\\\)")
# An absolute path inside a longer text: a root (/, C:\, ~/, \\server,
# file:///) and at least one folder; "mm/yr", "m3/s" or a URL do not match. A
# folder name may contain single spaces ("/Users/ana maria/My Folder/f.txt"
# is one path); the file name has none.
_EMBEDDED_ABSOLUTE_PATH_RE = re.compile(
    r"(?<![\w/\\.:<])(?:file:/+|[A-Za-z]:[\\/]|\\\\|~[\\/]|/)"
    r"(?:[\w.\-~+@]+(?: [\w.\-~+@]+)*[\\/])+([\w.\-~+@]*)")


def is_observation_manifest(path: Path) -> bool:
    name = path.name
    if name in OBSERVATION_MANIFEST_NAMES:
        return True
    return name.startswith(OBSERVATION_MANIFEST_PREFIXES) and name.endswith(".manifest.json")


def _skip_package_path(path: Path) -> bool:
    parts = set(path.parts)
    name = path.name
    # The build's own .<stage>_manifest.json files record server paths and are
    # only read by a new preprocessing run, which the package does not support.
    is_build_manifest = (name.endswith("_manifest.json") or name.endswith(".manifest.json")) \
        and not is_observation_manifest(path)
    return (
        bool(parts & {"__pycache__", "calibration_simu_files", "_env", "_downloads"})
        or path.suffix in {".pyc", ".pyo"}
        or is_build_manifest
        or name in SERVER_DIAGNOSTIC_FILES
        or name in REPORT_HELPER_FILES
    )


def is_sanitized_json(path: Path) -> bool:
    name = path.name
    return any(name == known or name.endswith("_" + known) for known in SANITIZED_JSON_FILES)


def strip_path_prefix(text: str) -> str:
    """``text`` with every absolute path reduced to its last component."""
    stripped = text.strip()
    if _ABSOLUTE_PATH_VALUE_RE.match(stripped) and "\n" not in stripped \
            and not _EMBEDDED_ABSOLUTE_PATH_RE.search(stripped[1:]):
        # The whole value is one path (folder names may contain spaces).
        return re.split(r"[\\/]", stripped.rstrip("\\/"))[-1]
    return _EMBEDDED_ABSOLUTE_PATH_RE.sub(lambda match: match.group(1), text)


def strip_path_fields(value: Any) -> Any:
    """``value`` with the folder prefix of every absolute path removed (recursively):
    "/srv/jobs/Gunt/Runmodel/input/dem.map" becomes "dem.map"."""
    if isinstance(value, dict):
        return {key: strip_path_fields(item) for key, item in value.items()}
    if isinstance(value, list):
        return [strip_path_fields(item) for item in value]
    if isinstance(value, str):
        return strip_path_prefix(value)
    return value


def sanitized_json_bytes(data: bytes) -> bytes:
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return sanitized_text_bytes(data)
    cleaned = strip_path_fields(payload)
    if cleaned == payload:
        return data
    return (json.dumps(cleaned, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")


def sanitized_text_bytes(data: bytes) -> bytes:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    cleaned = _EMBEDDED_ABSOLUTE_PATH_RE.sub(lambda match: match.group(1), text)
    return data if cleaned == text else cleaned.encode("utf-8")


def _is_user_portable_text(path: Path, normalized_arcname: str) -> bool:
    if normalized_arcname.endswith("/" + SETTINGS_FILE_NAME):
        return True
    if "/Runmodel/" not in f"/{normalized_arcname}":
        return False
    suffix = path.suffix.lower()
    if suffix in PORTABLE_TEXT_SUFFIXES:
        return True
    if suffix not in PORTABLE_SCRIPT_SUFFIXES:
        return False
    name = path.name
    return name.startswith(("run_", "Run-", "clean-")) or name in {
        "run_model-linux.sh",
        "run_model.cmd",
        "run_model.bat",
        "run_model.command",
    }


def _validate_user_portable_text(data: bytes, path: Path, normalized_arcname: str) -> None:
    if not _is_user_portable_text(path, normalized_arcname):
        return
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return
    for line_number, line in enumerate(text.splitlines(), start=1):
        if DISALLOWED_USER_PATH_RE.search(line):
            raise ValueError(
                "Refusing to package user config with a developer absolute path: "
                f"{normalized_arcname}:{line_number}: {line.strip()}"
            )


def _zip_info(normalized_arcname: str, unix_mode: int) -> zipfile.ZipInfo:
    """Entry with a fixed 1980-01-01 time; a name ending in "/" is a directory."""
    info = zipfile.ZipInfo(normalized_arcname)
    info.create_system = 3
    if normalized_arcname.endswith("/"):
        info.external_attr = (stat.S_IFDIR | (unix_mode & 0o777)) << 16 | 0x10  # 0x10: MS-DOS directory
        info.compress_type = zipfile.ZIP_STORED
    else:
        info.external_attr = (stat.S_IFREG | (unix_mode & 0o777)) << 16
        info.compress_type = zipfile.ZIP_DEFLATED
    return info


def _package_unix_mode(path: Path) -> int:
    suffix = path.suffix.lower()
    name = path.name
    if suffix in {".sh", ".command"} or name.startswith("pestpp-") or name.startswith("tsproc"):
        return 0o755
    try:
        existing = stat.S_IMODE(path.stat().st_mode)
    except OSError:
        return 0o644
    return 0o755 if existing & stat.S_IXUSR else 0o644


def _write_directory(zf: zipfile.ZipFile, arcname: str, written: set[str]) -> None:
    normalized = arcname.rstrip("/") + "/"
    if normalized in written:
        return
    zf.writestr(_zip_info(normalized, 0o755), "")
    written.add(normalized)


def _write_file(zf: zipfile.ZipFile, path: Path, arcname: str, written: set[str]) -> None:
    normalized = arcname.replace("\\", "/")
    if normalized in written or _skip_package_path(path):
        return
    # Files are packaged exactly as the job's build produced them (from the
    # current mother_template); nothing is replaced or patched here, except
    # that run/build records and reports lose the folder part of absolute
    # server paths. Model and PEST inputs (_is_user_portable_text) are never
    # rewritten: an absolute path in them stops the packaging instead.
    data = path.read_bytes()
    suffix = path.suffix.lower()
    if is_sanitized_json(path) or (suffix == ".json" and not is_observation_manifest(path)):
        data = sanitized_json_bytes(data)
    elif suffix in SANITIZED_TEXT_SUFFIXES and not _is_user_portable_text(path, normalized):
        data = sanitized_text_bytes(data)
    if _is_user_portable_text(path, normalized):
        _validate_user_portable_text(data, path, normalized)
    zf.writestr(_zip_info(normalized, _package_unix_mode(path)), data)
    written.add(normalized)


def _write_text(
    zf: zipfile.ZipFile,
    text: str,
    arcname: str,
    written: set[str],
    crlf: bool = False,
    unix_mode: int = 0o644,
) -> None:
    normalized = arcname.replace("\\", "/")
    if normalized in written:
        return
    if crlf:
        text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    _validate_user_portable_text(text.encode("utf-8"), Path(normalized), normalized)
    zf.writestr(_zip_info(normalized, unix_mode), text)
    written.add(normalized)


def _write_bytes(
    zf: zipfile.ZipFile,
    data: bytes,
    arcname: str,
    written: set[str],
    unix_mode: int = 0o644,
) -> None:
    normalized = arcname.replace("\\", "/")
    if normalized in written:
        return
    _validate_user_portable_text(data, Path(normalized), normalized)
    zf.writestr(_zip_info(normalized, unix_mode), data)
    written.add(normalized)


def _write_tree(zf: zipfile.ZipFile, source_dir: Path, arc_root: str, written: set[str],
                skip: frozenset[str] = frozenset()) -> None:
    """Write source_dir under arc_root; ``skip`` names top-level entries to leave out."""
    _write_directory(zf, arc_root, written)
    if not source_dir.is_dir():
        return
    for path in sorted(source_dir.rglob("*")):
        if path.relative_to(source_dir).parts[0] in skip:
            continue
        if path.is_dir():
            if not _skip_package_path(path):
                rel = path.relative_to(source_dir).as_posix()
                _write_directory(zf, f"{arc_root.rstrip('/')}/{rel}", written)
            continue
        rel = path.relative_to(source_dir).as_posix()
        _write_file(zf, path, f"{arc_root.rstrip('/')}/{rel}", written)


def _write_observations(zf: zipfile.ZipFile, job: dict[str, Any], job_dir: Path, package_root: str, written: set[str]) -> None:
    if not job.get("enable_auto_calibration"):
        return
    observations_root = f"{package_root}/{MODEL_FOLDER}/observations"
    _write_tree(zf, job_dir / "observations", observations_root, written)

    runoff_upload = (job.get("metadata") or {}).get("runoff_upload") or {}
    runoff_path = Path(str(runoff_upload.get("runoff_file_path") or ""))
    if runoff_path.is_file():
        filename = runoff_upload.get("runoff_file_name") or runoff_path.name
        _write_file(zf, runoff_path, f"{observations_root}/{filename}", written)

    if not any(name.startswith(f"{observations_root}/") and not name.endswith("/") for name in written):
        _write_text(
            zf,
            "# Observations\n\n"
            "No observation file was uploaded or generated for this job. "
            "The model can still be run with the launcher.\n",
            f"{observations_root}/README.md",
            written,
        )


def is_local_autocalibration_package(job: dict[str, Any]) -> bool:
    metadata = job.get("metadata") or {}
    if not job.get("enable_auto_calibration"):
        return False
    target = (
        metadata.get("calibration_run_target")
        or (metadata.get("job_input") or {}).get("calibration_run_target")
        or job.get("calibration_run_target")
        or "hpc"
    )
    return str(target).strip().lower() == "local"


def boundary_geojson_path(job: dict[str, Any]) -> Path | None:
    metadata = job.get("metadata") or {}
    paths = metadata.get("paths") or {}
    job_dir_value = paths.get("job_dir")
    if not job_dir_value:
        return None
    job_dir = Path(str(job_dir_value))
    storage_name = str(job.get("storage_name") or metadata.get("storage_name") or job.get("job_name") or "")
    job_name = str(job.get("job_name") or storage_name)
    boundary_dir_value = paths.get("boundary_dir")
    boundary_dir = Path(str(boundary_dir_value)) if boundary_dir_value else job_dir / "boundary"

    candidates: list[Path] = []
    for name in (storage_name, job_name):
        if name:
            candidates.append(boundary_dir / f"{name}.geojson")
            candidates.append(job_dir / "boundary" / f"{name}.geojson")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def basinboundary_entry_names(job: dict[str, Any]) -> set[str]:
    if boundary_geojson_path(job) is None:
        return set()
    package_root = str(job["job_name"])
    return {f"{package_root}/{MODEL_FOLDER}/basinboundary/{package_root}.{ext}" for ext in ("shp", "shx", "dbf", "prj")}


def _write_basin_boundary(zf: zipfile.ZipFile, job: dict[str, Any], package_root: str, written: set[str]) -> None:
    geojson_path = boundary_geojson_path(job)
    if geojson_path is None:
        return
    try:
        members = shapefile_service.geojson_to_shp_members(geojson_path, package_root)
    except shapefile_service.ShapefileError:
        return
    boundary_root = f"{package_root}/{MODEL_FOLDER}/basinboundary"
    _write_directory(zf, boundary_root, written)
    for filename, data in members.items():
        _write_bytes(zf, data, f"{boundary_root}/{filename}", written)


def _render_template(path: Path, values: dict[str, str]) -> str:
    text = path.read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def runtime_release() -> dict[str, Any]:
    """The published runtime (package_templates/runtime/release.json).

    HYDRO2GO_RUNTIME_BASE_URL replaces its base_url (local tests serve the
    runtime files themselves).
    """
    try:
        release = json.loads(RUNTIME_RELEASE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        release = {}
    base_url = os.environ.get("HYDRO2GO_RUNTIME_BASE_URL", "").strip() or str(release.get("base_url") or DEFAULT_RUNTIME_BASE_URL)
    platforms = release.get("platforms") if isinstance(release.get("platforms"), dict) else {}
    return {"version": str(release.get("version") or ""), "base_url": base_url.rstrip("/"), "platforms": platforms}


def runtime_env_text(release: dict[str, Any] | None = None) -> str:
    """model/runtime.env: KEY=value lines the launchers read without Python."""
    release = release or runtime_release()
    lines = [
        "# Hydro2Go runtime of this package, read by Run-Windows.bat, Run-macOS.command and run-linux.sh.",
        "# A platform without a FILE builds its runtime from environment.yml instead.",
        f"RUNTIME_VERSION={release['version']}",
        f"RUNTIME_BASE_URL={release['base_url']}",
    ]
    for platform_key, prefix in (("windows-x64", "WINDOWS_X64"), ("macos-arm64", "MACOS_ARM64")):
        entry = release["platforms"].get(platform_key) or {}
        lines.append(f"{prefix}_FILE={entry.get('file') or ''}")
        lines.append(f"{prefix}_SHA256={entry.get('sha256') or ''}")
    return "\n".join(lines) + "\n"


def runtime_env_version(text: str) -> str:
    match = re.search(r"(?m)^RUNTIME_VERSION=(.*?)\r?$", text)
    return match.group(1).strip() if match else ""


def _runtime_download_size(release: dict[str, Any]) -> str:
    sizes = [int(entry.get("size") or 0) for entry in release["platforms"].values() if isinstance(entry, dict)]
    sizes = [size for size in sizes if size > 0]
    if not sizes:
        return "150 MB"
    low, high = min(sizes) / 1e6, max(sizes) / 1e6
    return f"{low:.0f} MB" if round(low, -1) == round(high, -1) else f"{low:.0f}-{high:.0f} MB"


def course_notebook_files() -> list[Path]:
    """The course notebooks and h2g.py of teaching/notebooks/."""
    files = sorted(COURSE_DIR.glob(COURSE_NOTEBOOK_PATTERN)) + [COURSE_DIR / COURSE_HELPER]
    missing = [path.name for path in files if not path.is_file()]
    if missing or len(files) < 2:
        raise FileNotFoundError(f"Course notebooks missing in {COURSE_DIR}: {', '.join(missing) or COURSE_NOTEBOOK_PATTERN}")
    return files


def notebook_entry_names(package_root: str) -> set[str]:
    return {f"{package_root}/{NOTEBOOK_FOLDER}/{path.name}" for path in course_notebook_files()}


def _write_notebooks(zf: zipfile.ZipFile, package_root: str, written: set[str]) -> None:
    """notebooks/: the course notebooks and h2g.py."""
    _write_directory(zf, f"{package_root}/{NOTEBOOK_FOLDER}", written)
    for path in course_notebook_files():
        _write_file(zf, path, f"{package_root}/{NOTEBOOK_FOLDER}/{path.name}", written)


def _write_launchers(zf: zipfile.ZipFile, package_root: str, written: set[str]) -> None:
    """The three double-click files at the top and the launcher program in model/."""
    unix = (LAUNCHER_DIR / "run-unix.sh").read_text(encoding="utf-8")
    _write_text(zf, unix, f"{package_root}/Run-macOS.command", written, unix_mode=0o755)
    _write_text(zf, unix, f"{package_root}/run-linux.sh", written, unix_mode=0o755)
    _write_text(zf, (LAUNCHER_DIR / "Run-Windows.bat").read_text(encoding="utf-8"),
                f"{package_root}/Run-Windows.bat", written, crlf=True, unix_mode=0o755)
    _write_file(zf, LAUNCHER_DIR / "hydro2go.py", f"{package_root}/{MODEL_FOLDER}/hydro2go.py", written)
    _write_file(zf, RANK_SCRIPT, f"{package_root}/{MODEL_FOLDER}/rank_calibration_runs.py", written)
    _write_text(zf, runtime_env_text(), f"{package_root}/{MODEL_FOLDER}/runtime.env", written)
    _write_file(zf, RUNTIME_ENV_FILE, f"{package_root}/{MODEL_FOLDER}/environment.yml", written)


PACKAGE_SCOPE_TEXT = (
    "What this package can do\n"
    "============================================================\n"
    "- Run the model and, for calibration packages, run the automatic calibration.\n"
    "- It cannot be preprocessed again: the build inputs and the server-side stage records\n"
    "  (.*_manifest.json, scf_support.json, the preprocess cfg) are not included. To change the\n"
    "  basin, resolution, years or observation windows, submit a new Hydro2Go job.\n"
    "- The website does no validation. After the calibration, run the full model with the\n"
    "  calibrated parameters (launcher: type 4, then 1; change startyear/endyear in [TIMING] of\n"
    "  model_settings.cfg first if needed, inside the forcing years of the package) and compare\n"
    "  the results with your own observations."
)
CALIBRATION_SECTION_TEXT = (
    "\n"
    "============================================================\n"
    "Automatic calibration\n"
    "============================================================\n"
    "Start the launcher and type 2. It asks how many model runs to start at a time\n"
    "(one CPU core each; press Enter for the calibrated parameters + 1, 11 with the\n"
    "default parameter table, or fewer on a small computer). In a terminal you can\n"
    "also give the number directly, e.g. ./run-linux.sh calibrate 8 or\n"
    "Run-Windows.bat calibrate 8. A calibration takes hours: it runs several PEST\n"
    "rounds in a row (Smart Tune) and must not be interrupted (on a Mac the launcher\n"
    "keeps the computer awake).\n"
    "The summary is copied to results/calibration; all calibration files are in\n"
    "model/Runmodel/Run_calibration. On Macs the calibration programs need Apple Silicon.\n"
    "The calibration settings (Smart Tune rounds, NOPTMAX, ...) are in [Calibration] of\n"
    "model/Runmodel/Run_calibration/standard_global.tpl, not in model_settings.cfg; the\n"
    "calibration runs use that file, so a change in model_settings.cfg does not reach them.\n"
    "Run_calibration grows during a calibration (one working copy of the model per model\n"
    "run at a time; several hundred MB for a small basin). When you have copied the\n"
    "parameters (type 4), run clean-macos.sh, clean-linux.sh or clean-windows.cmd in that\n"
    "folder to delete the working files. results/calibration stays.\n"
    "When the calibration has finished, type 4 to copy the calibrated parameters\n"
    "into model_settings.cfg (only the calibrated values change; your other settings,\n"
    "e.g. extra output maps, stay), then run the model with them.\n"
)


def _package_readme_text(job_name: str, include_observations: bool = False, include_local_autocalibration: bool = False,
                         include_calibration_results: bool = False, include_calibration_windows: bool = False) -> str:
    release = runtime_release()
    values = {
        "JOB_NAME": job_name,
        "CALIBRATION_MENU_LINE": (
            "\n   Type 2 to run the automatic calibration (see below)." if include_local_autocalibration else ""),
        "CALIBRATION_SECTION": CALIBRATION_SECTION_TEXT if include_local_autocalibration else "",
        "CALIBRATION_RESULTS_LINE": (
            "\n                     calibration: the automatic calibration summary"
            + ("\n                     (model_settings.cfg already holds the parameters of the\n"
               "                     selected run; calibration/readme.txt says which run and\n"
               "                     where they come from)" if include_calibration_results else "")
            if include_local_autocalibration or include_calibration_results else ""),
        "CALIBRATION_WINDOWS_LINE": (
            "\n                     calibration_windows.html/.jpg: the calibration windows of\n"
            "                     the observations (open the .html in a browser)"
            if include_calibration_windows else ""),
        "OBSERVATIONS_LINE": (
            "\n                     observations (the observations used by the calibration\n"
            "                     and how each one was built),"
            if include_observations else ""),
        "RUNTIME_DOWNLOAD_SIZE": _runtime_download_size(release),
        "RUNTIME_URL": f"{release['base_url']}/{release['version']}/",
        "PACKAGE_SCOPE_LINE": PACKAGE_SCOPE_TEXT,
    }
    text = _render_template(README_TEMPLATE, values)
    return text.replace("\n\n\n", "\n\n").rstrip() + "\n"



def build_job_package(job: dict[str, Any], result_zip_path: Path, job_dir: Path) -> str:
    """Result package of a job folder: its Runmodel and, when present, the downloaded HPC output."""
    downloaded_output_dir = job_dir / "downloaded_output"
    return build_result_package(
        job,
        result_zip_path,
        runmodel_dir=job_dir / "Runmodel",
        downloaded_output_dir=downloaded_output_dir if downloaded_output_dir.is_dir() else None,
    )


def build_result_package(
    job: dict[str, Any],
    result_zip_path: Path,
    runmodel_dir: Path | None = None,
    downloaded_output_dir: Path | None = None,
) -> str:
    """Write the result package of a job: <job name>/ with README.txt, launchers, model_settings.cfg, notebooks/,
    results/ and model/."""
    result_zip_path.parent.mkdir(parents=True, exist_ok=True)
    # Build next to the target and os.replace() it: a download that is already
    # streaming the old package keeps a complete file, and nobody sees a
    # half-written ZIP.
    temp_path = result_zip_path.with_name(f"{result_zip_path.name}.tmp-{secrets.token_hex(4)}")
    try:
        _build_result_package(job, temp_path, runmodel_dir, downloaded_output_dir)
        os.replace(temp_path, result_zip_path)
    finally:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass
    return str(result_zip_path)


def _build_result_package(
    job: dict[str, Any],
    result_zip_path: Path,
    runmodel_dir: Path | None,
    downloaded_output_dir: Path | None,
) -> None:
    job_name = str(job["job_name"])
    metadata = job.get("metadata") or {}
    job_dir = Path(metadata["paths"]["job_dir"])
    runmodel_dir = runmodel_dir or job_dir / "Runmodel"
    package_root = job_name
    model_root = f"{package_root}/{MODEL_FOLDER}"
    written: set[str] = set()

    with zipfile.ZipFile(result_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        _write_directory(zf, package_root, written)
        include_observations = bool(job.get("enable_auto_calibration"))
        include_local_autocalibration = is_local_autocalibration_package(job)
        autocalibration_dir = job_dir / "Autocalibration_Result"
        # The build draws the figure in the model's own folder (CALIBRATION_WINDOWS_PER_MODEL): only this job.
        windows_figures = [runmodel_dir.parent / name for name in CALIBRATION_WINDOWS_FILES
                           if (runmodel_dir.parent / name).is_file()]
        _write_text(
            zf,
            _package_readme_text(job_name, include_observations, include_local_autocalibration,
                                 autocalibration_dir.is_dir(), bool(windows_figures)),
            f"{package_root}/README.txt",
            written,
            crlf=True,
        )
        _write_launchers(zf, package_root, written)
        _write_notebooks(zf, package_root, written)
        settings = runmodel_dir / "standard_global.cfg"
        if settings.is_file():
            _write_file(zf, settings, f"{package_root}/{SETTINGS_FILE_NAME}", written)

        _write_directory(zf, f"{package_root}/results", written)
        model_output = f"{package_root}/results/model_output"
        _write_tree(zf, runmodel_dir / "output", model_output, written)
        if downloaded_output_dir and downloaded_output_dir.is_dir():
            _write_tree(zf, downloaded_output_dir, model_output, written)
        if not any(name.startswith(f"{model_output}/") and not name.endswith("/") for name in written):
            # No run on the server (preprocessing only): say so, the folder must not look unfinished.
            _write_text(zf, "No model output yet: start the launcher and type 1 to run the model.\n"
                        "The output of the latest run then appears in this folder.\n",
                        f"{model_output}/README.txt", written, crlf=True)
        if autocalibration_dir.is_dir():
            _write_tree(zf, autocalibration_dir, f"{package_root}/results/calibration", written)
        for figure in windows_figures:
            _write_file(zf, figure, f"{package_root}/results/{figure.name}", written)

        from hydroforcing.dem import resolve as resolve_dem
        from dataclasses import asdict
        dem_product = resolve_dem((metadata.get("job_input") or {}).get("dem_source") or "srtm90")
        if dem_product:
            record = asdict(dem_product)
            manifest = job_dir / "dem" / (dem_product.key + ".json")
            if manifest.is_file():
                record["download"] = json.loads(manifest.read_text(encoding="utf-8"))
            _write_text(zf, json.dumps(record, indent=2, ensure_ascii=False),
                        f"{model_root}/dem_source.json", written)
        uploads = {kind: {key: value for key, value in item.items() if key in
                          ("file_name", "size", "sha256", "uploaded_at", "status", "report")}
                   for kind, item in (metadata.get("data_uploads") or {}).items() if isinstance(item, dict)}
        if uploads:
            # Reproducibility record of the user's own input files (the files themselves are not packaged).
            _write_text(zf, json.dumps({"source": "user_upload", "inputs": uploads}, indent=2, ensure_ascii=False),
                        f"{model_root}/user_uploads.json", written)

        _write_basin_boundary(zf, job, package_root, written)
        _write_tree(zf, runmodel_dir, f"{model_root}/Runmodel", written, skip=frozenset({"output"}))
        _write_directory(zf, f"{model_root}/Runmodel/output", written)
        observations_job_dir = job_dir
        if not (observations_job_dir / "observations").is_dir() and runmodel_dir is not None:
            basin_dir = runmodel_dir.parent
            if (basin_dir / "observations").is_dir():
                observations_job_dir = basin_dir
        _write_observations(zf, job, observations_job_dir, package_root, written)

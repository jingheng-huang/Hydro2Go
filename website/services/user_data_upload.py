"""User-uploaded input data of a job (DEM, precipitation, temperature, debris cover, ice thickness).

Files are received into a staging folder (whole or in parts), checked by a
sandboxed hydroforcing.user_inputs subprocess and published to <kind>/current of
the upload storage. Accepted uploads are deleted once the job has completed or
after HYDRO2GO_UPLOAD_IDLE_SECONDS without activity."""
from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from http import HTTPStatus
from pathlib import Path
from threading import BoundedSemaphore, Lock
from threading import Thread as _HelperThread  # not replaced by the tests' inline thread
from typing import Any

UPLOAD_SOURCE = "upload"
MiB = 1024 ** 2
GiB = 1024 ** 3


def _env_bytes(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, "") or default))
    except ValueError:
        return default


KINDS: dict[str, dict[str, Any]] = {
    "dem": {"field": "dem_source", "suffixes": (".tif", ".tiff"), "limit_env": "HYDRO2GO_MAX_DEM_UPLOAD_BYTES",
            "limit": 2 * GiB, "label": "DEM"},
    "prcp": {"field": "precipitation_source", "suffixes": (".nc", ".nc4"),
             "limit_env": "HYDRO2GO_MAX_PRECIPITATION_UPLOAD_BYTES", "limit": 2 * GiB, "label": "precipitation"},
    "temperature": {"field": "temperature_source", "suffixes": (".nc", ".nc4"),
                    "limit_env": "HYDRO2GO_MAX_TEMPERATURE_UPLOAD_BYTES", "limit": 2 * GiB,
                    "label": "temperature"},
    # A shapefile is several files, so it comes as one .zip (or a GeoPackage); hydroforcing.user_inputs.process_debris.
    "debris": {"field": "debris_source", "suffixes": (".zip", ".gpkg"),
               "limit_env": "HYDRO2GO_MAX_DEBRIS_UPLOAD_BYTES", "limit": 200 * MiB, "label": "debris cover"},
    # hydroforcing.user_inputs.process_thickness. Kinds are letters only: the /inputs/<kind> routes of server.py.
    "thickness": {"field": "ice_thickness", "suffixes": (".tif", ".tiff"),
                  "limit_env": "HYDRO2GO_MAX_THICKNESS_UPLOAD_BYTES", "limit": 200 * MiB, "label": "ice thickness"},
}
# cfg [Database] keys written from the files of an accepted upload (report "outputs").
CFG_KEYS = {"dem": ("dem",), "prcp": ("prcp_file",), "temperature": ("tem_file", "tmin_file", "tmax_file"),
            "debris": ("dbcovershp",), "thickness": ("ice_depth_file",)}
# Normalised files a revalidation passes to the validator (CFG_KEYS plus these, when present).
REVALIDATION_EXTRA = ("orography_file", "debris_clip_box", "thickness_clip_box")
FORCING_KINDS = ("prcp", "temperature")
IO_BYTES = 1024 * 1024
DISK_CHECK_BYTES = 16 * MiB
STALE_SECONDS = 2 * 3600
IDLE_SECONDS = 15 * 60
HEARTBEAT_SECONDS = 30
CANCEL_WAIT_SECONDS = 10          # a cancel waits this long for the part in progress to stop
SIDECAR = "upload_source.json"
TOKEN_RE = re.compile(r"[0-9a-f]{32}")
LEFTOVER_RE = re.compile(r"(incoming|old)-([0-9a-f]{32})")


def kind_limit(kind: str) -> int:
    spec = KINDS[kind]
    return _env_bytes(spec["limit_env"], spec["limit"])


def job_limit() -> int:
    return _env_bytes("HYDRO2GO_MAX_JOB_UPLOAD_BYTES", 5 * GiB)


def user_limit() -> int:
    return _env_bytes("HYDRO2GO_MAX_USER_UPLOAD_BYTES", 20 * GiB)


def site_limit() -> int:
    return _env_bytes("HYDRO2GO_MAX_SITE_UPLOAD_BYTES", 300 * GiB)


def min_free_bytes() -> int:
    return _env_bytes("HYDRO2GO_UPLOAD_MIN_FREE_BYTES", 50 * GiB)


MAX_CHUNK_MB = 95


def chunk_bytes() -> int:
    """Part size of a chunked upload [bytes], at most 95 MiB (below a 100 MB proxy body limit)."""
    return min(_env_bytes("HYDRO2GO_UPLOAD_CHUNK_MB", 90), MAX_CHUNK_MB) * MiB


def idle_seconds() -> int:
    """HYDRO2GO_UPLOAD_IDLE_SECONDS (3 days): accepted uploads of a job without activity for this long are deleted."""
    return max(3600, _env_bytes("HYDRO2GO_UPLOAD_IDLE_SECONDS", 3 * 86400))


def session_ttl() -> int:
    """Seconds without progress after which an upload session expires (default 15 min)."""
    return _env_bytes("HYDRO2GO_UPLOAD_SESSION_TTL_SECONDS", IDLE_SECONDS)


def max_sessions_per_user() -> int:
    return _env_bytes("HYDRO2GO_UPLOAD_SESSIONS_PER_USER", 2)


def max_sessions_per_site() -> int:
    return _env_bytes("HYDRO2GO_UPLOAD_SESSIONS_PER_SITE", 10)


def validation_timeout() -> int:
    return _env_bytes("HYDRO2GO_UPLOAD_VALIDATION_TIMEOUT_SECONDS", 3600)


def public_limits() -> dict[str, Any]:
    """Limits the browser needs: file sizes, part size and the quotas (bytes)."""
    return {"file_bytes": {kind: kind_limit(kind) for kind in KINDS}, "chunk_bytes": chunk_bytes(),
            "job_bytes": job_limit(), "user_bytes": user_limit(), "idle_seconds": idle_seconds()}


def _error(status: HTTPStatus, code: str, message: str, **params: Any):
    from server.core import AppError
    return AppError(status, message, {"reason": code, **params})


def _job_input(job: dict[str, Any]) -> dict[str, Any]:
    return ((job.get("metadata") or {}).get("job_input") or {})


def required_kinds(job: dict[str, Any]) -> list[str]:
    """Inputs for which the job chose "Upload my own data"."""
    inputs = _job_input(job)
    return [kind for kind, spec in KINDS.items() if inputs.get(spec["field"]) == UPLOAD_SOURCE]


def display_name(name: str) -> str:
    """Original file name for display: base name only, safe characters, at most 120 characters."""
    base = re.split(r"[\\/]", str(name or ""))[-1]
    cleaned = re.sub(r"[^A-Za-z0-9_. ()+-]+", "_", base).strip(" ._") or "upload"
    return cleaned[:120]


# ---------------------------------------------------------------------------
# Locations
# ---------------------------------------------------------------------------

STORAGE_SUBDIR = "hydro2go_uploads"
STORAGE_MARKER = ".hydro2go-uploads"


def configured_storage_dir() -> Path | None:
    """HYDRO2GO_UPLOAD_STORAGE_DIR as configured (e.g. a mounted network share) or None (job folder)."""
    raw = os.environ.get("HYDRO2GO_UPLOAD_STORAGE_DIR", "").strip()
    return Path(raw).expanduser().resolve() if raw else None


def require_mount() -> bool:
    """HYDRO2GO_UPLOAD_STORAGE_REQUIRE_MOUNT (default yes): the storage must lie on a mounted filesystem."""
    raw = os.environ.get("HYDRO2GO_UPLOAD_STORAGE_REQUIRE_MOUNT", "yes").strip().lower()
    return raw not in {"0", "no", "false", "off"}


def storage_mount_root() -> Path | None:
    """HYDRO2GO_UPLOAD_STORAGE_MOUNT_ROOT (the mount point the storage lies under), default the storage folder."""
    configured = configured_storage_dir()
    if configured is None:
        return None
    raw = os.environ.get("HYDRO2GO_UPLOAD_STORAGE_MOUNT_ROOT", "").strip()
    return Path(raw).expanduser().resolve() if raw else configured


def _is_mount(path: Path) -> bool:
    return os.path.ismount(str(path))


MARKER_SETTING = "data_upload_storage_marker"


def _known_marker(configured: Path) -> str | None:
    """Id of the marker the website wrote into the storage configured as ``configured`` (system setting)."""
    from server.core import setting_value
    try:
        known = json.loads(setting_value(MARKER_SETTING, "") or "{}")
    except ValueError:
        return None
    if isinstance(known, dict) and known.get("configured") == str(configured):
        return str(known.get("id") or "") or None
    return None


def _remember_marker(configured: Path, base: Path, marker_id: str) -> None:
    from server.core import set_setting_value
    set_setting_value(MARKER_SETTING, json.dumps({"configured": str(configured), "base": str(base),
                                                  "id": marker_id}))


def _marker_id(base: Path) -> str | None:
    try:
        return str(json.loads((base / STORAGE_MARKER).read_text(encoding="utf-8")).get("id") or "") or None
    except (OSError, ValueError, AttributeError):
        return None


def storage_problem() -> str | None:
    """Why the upload storage cannot be used now (missing, not_mounted, marker_missing), or None."""
    configured = configured_storage_dir()
    if configured is None:
        return None
    try:
        if not configured.is_dir():
            return "missing"
        if require_mount():
            root = storage_mount_root()
            if (root != configured and root not in configured.parents) or not _is_mount(root):
                return "not_mounted"
        known = _known_marker(configured)
        if known is not None and _marker_id(storage_base()) != known:
            return "marker_missing"
    except OSError:
        return "missing"
    return None


def storage_base() -> Path | None:
    """Folder of accepted uploads under HYDRO2GO_UPLOAD_STORAGE_DIR (the folder with the marker file), or None."""
    configured = configured_storage_dir()
    if configured is None:
        return None
    if (configured / STORAGE_MARKER).is_file():
        return configured
    sub = configured / STORAGE_SUBDIR
    if (sub / STORAGE_MARKER).is_file():
        return sub
    try:
        empty = configured.is_dir() and not any(configured.iterdir())
    except OSError:
        empty = False
    return configured if empty else sub


def owned_storage_base() -> Path | None:
    """storage_base() when the storage is available and carries the marker (set up by ensure_storage), else None."""
    if configured_storage_dir() is None or storage_problem() is not None:
        return None
    base = storage_base()
    return base if (base / STORAGE_MARKER).is_file() else None


def _storage_unavailable(reason: str, where: Path | None):
    sys.stderr.write(f"[data_upload_storage] {where}: {reason}; uploads are refused\n")
    return _error(HTTPStatus.SERVICE_UNAVAILABLE, "storage_unavailable",
                  "The upload storage is not available now; try again later.")


def ensure_storage() -> None:
    """Set up the upload storage before an upload is stored there; raises AppError when it cannot be used.

    The folder must exist, lie under a mounted root and be empty or carry the marker file."""
    configured = configured_storage_dir()
    if configured is None:
        return
    problem = storage_problem()
    if problem is not None:
        raise _storage_unavailable(problem, configured)
    base = storage_base()
    if (base / STORAGE_MARKER).is_file():
        marker_id = _marker_id(base)
        if marker_id and _known_marker(configured) is None:
            _remember_marker(configured, base, marker_id)  # set up before the id was kept
        return
    try:
        if base.exists() and any(base.iterdir()):
            raise _storage_unavailable(f"not empty and has no {STORAGE_MARKER} (use a dedicated folder)", base)
        base.mkdir(exist_ok=True)
        marker = {"id": uuid.uuid4().hex, "created_at": int(time.time()),
                  "purpose": "Hydro2Go accepted user uploads (one folder per job); managed by the website, "
                             "keep other data out of this folder"}
        tmp = base / (STORAGE_MARKER + ".tmp")
        tmp.write_text(json.dumps(marker, indent=2), encoding="utf-8")
        os.replace(tmp, base / STORAGE_MARKER)
        _remember_marker(configured, base, marker["id"])
    except OSError as exc:
        raise _storage_unavailable(f"cannot set up: {exc}", base) from exc


def _jobs_dir() -> Path:
    from server import jobs
    return Path(jobs.JOBS_DIR).resolve()


def _storage_name(job: dict[str, Any]) -> str:
    from server.core import job_storage_name
    return job_storage_name(job)


def _inside(root: Path, path: Path) -> Path:
    path = path.resolve()
    if root not in path.parents:
        raise _error(HTTPStatus.BAD_REQUEST, "invalid_location", "Invalid job directory.")
    return path


def _stored_root_for(storage: str) -> Path:
    base = storage_base()
    if base is not None:
        return _inside(base, base / storage)
    jobs_dir = _jobs_dir()
    return _inside(jobs_dir, jobs_dir / storage / "uploads" / "inputs")


def _staging_root_for(storage: str) -> Path:
    jobs_dir = _jobs_dir()
    return _inside(jobs_dir, jobs_dir / storage / "uploads" / "staging")


def _uploads_root(job: dict[str, Any]) -> Path:
    """Folder of the accepted uploads of a job (<kind>/current)."""
    return _stored_root_for(_storage_name(job))


def staging_root(job: dict[str, Any]) -> Path:
    """Local folder where uploads are received and checked (<kind>/<token>)."""
    return _staging_root_for(_storage_name(job))


def _existing(path: Path) -> Path:
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def _device(path: Path) -> int:
    return os.stat(_existing(path)).st_dev


def _free(path: Path) -> int:
    return shutil.disk_usage(_existing(path)).free


def current_upload(job: dict[str, Any], kind: str) -> dict[str, Any] | None:
    record = ((job.get("metadata") or {}).get("data_uploads") or {}).get(kind)
    return record if isinstance(record, dict) else None


def lock_active(metadata: dict[str, Any]) -> bool:
    """True while an upload of the job is received or checked (not stale)."""
    from server.core import now_ts
    lock = metadata.get("data_upload_in_progress")
    if not lock:
        return False
    if not isinstance(lock, dict):
        return False
    now = now_ts()
    if lock.get("phase") == "receiving":
        return now - int(lock.get("touched_at") or lock.get("started_at") or 0) < session_ttl()
    last = max(int(lock.get("started_at") or 0), int(lock.get("touched_at") or 0))
    return now - last < validation_timeout() + 3600


def _boundary_revision(metadata: dict[str, Any]) -> Any:
    return (metadata.get("boundary") or {}).get("uploaded_revision")


def upload_problems(job: dict[str, Any]) -> list[str]:
    """Why the job cannot be built with its uploads yet (empty when every chosen upload is valid)."""
    metadata = job.get("metadata") or {}
    problems = []
    if lock_active(metadata):
        problems.append("An input data upload is still being checked.")
    for kind in required_kinds(job):
        label = KINDS[kind]["label"]
        record = current_upload(job, kind)
        if not record:
            problems.append(f"Upload the {label} file (you chose 'Upload my own data').")
        elif record.get("status") != "valid":
            problems.append(f"The uploaded {label} file must be checked again because the boundary changed.")
        elif not all(Path(path).is_file() for path in (record.get("files") or {}).values()):
            problems.append(f"The uploaded {label} file is missing on the server; upload it again.")
    return problems


def cfg_updates(job: dict[str, Any], shared_dem: str | Path | None = None) -> dict[str, str]:
    """[Database] keys for the uploaded inputs of a job (empty without uploads).

    The forcing reference elevation is the uploaded orography, else the shared DEM."""
    from services.preprocess_service import PreprocessError
    updates: dict[str, str] = {}
    for kind in required_kinds(job):
        record = current_upload(job, kind)
        files = (record or {}).get("files") or {}
        if not record or record.get("status") != "valid" or any(key not in files for key in CFG_KEYS[kind]):
            raise PreprocessError(f"The uploaded {KINDS[kind]['label']} file is missing or not validated.",
                                  {"reason": "data_upload_missing", "kind": kind})
        for key in CFG_KEYS[kind]:
            updates[key] = str(files[key])
        if kind == "dem":
            updates["high_dem"] = str(files["dem"])
        elif kind in FORCING_KINDS:
            key = "prcp_product_dem_file" if kind == "prcp" else "tem_product_dem_file"
            if files.get("reference_elevation"):
                updates[key] = str(files["reference_elevation"])
            elif shared_dem is not None:
                updates[key] = str(shared_dem)
    return updates


def public_view(metadata: dict[str, Any]) -> dict[str, Any]:
    """Upload state for the job owner: names, sizes, hashes, report text; no server paths."""
    out: dict[str, Any] = {}
    for key in ("data_uploads", "data_upload_attempts"):
        records = metadata.get(key)
        if not isinstance(records, dict):
            continue
        view = {}
        for kind, record in records.items():
            if kind in KINDS and isinstance(record, dict):
                view[kind] = {field: record[field] for field in
                              ("status", "file_name", "size", "sha256", "uploaded_at", "finished_at", "report")
                              if field in record}
        out[key] = view
    lock = metadata.get("data_upload_in_progress")
    if lock:
        out["data_upload_in_progress"] = True
        if isinstance(lock, dict) and lock.get("phase") == "receiving":
            out["data_upload_session"] = {"kind": lock.get("kind"), "session": lock.get("token"),
                                          "size": lock.get("size"), "offset": lock.get("received", 0),
                                          "file_name": lock.get("file_name") or "",
                                          "fingerprint": lock.get("fingerprint") or ""}
    removed = metadata.get("data_uploads_removed")
    if isinstance(removed, dict):
        out["data_uploads_removed"] = {
            kind: {field: record[field] for field in ("file_name", "removed_at", "reason") if field in record}
            for kind, record in removed.items() if kind in KINDS and isinstance(record, dict)}
    out["data_upload_limits"] = public_limits()
    return out


# ---------------------------------------------------------------------------
# Validation subprocess
# ---------------------------------------------------------------------------

# Environment variables of the website passed on to the validator (no secrets:
# the validator parses files from the public and must not see tokens or keys).
VALIDATOR_ENV_KEEP = ("PATH", "LANG", "LC_ALL", "TZ", "SYSTEMROOT", "PROJ_DATA", "PROJ_LIB", "GDAL_DATA",
                      "HDF5_USE_FILE_LOCKING")
VALIDATOR_LIMIT_ENV = {
    # website setting -> validator variable (hydroforcing.user_inputs.LIMIT_ENV), default
    "HYDRO2GO_UPLOAD_VALIDATION_CPU_SECONDS": ("HYDRO2GO_VALIDATOR_CPU_SECONDS", 1800),
    "HYDRO2GO_UPLOAD_VALIDATION_MEMORY_MB": ("HYDRO2GO_VALIDATOR_MEMORY_MB", 4096),
}
POLL_SECONDS = 2.0
_slots_lock = Lock()
_slots: BoundedSemaphore | None = None
_slots_size = 0


def validation_concurrency() -> int:
    return _env_bytes("HYDRO2GO_UPLOAD_VALIDATION_CONCURRENCY", 1)


_user_gates_lock = Lock()
_user_gates: dict[str, Lock] = {}


def user_check_gate(user: str) -> Lock:
    """One check per user at a time: the next one of the same user waits here, outside the global queue."""
    with _user_gates_lock:
        return _user_gates.setdefault(str(user or ""), Lock())


def validation_slots() -> BoundedSemaphore:
    """Global limit of validator processes running at the same time (the rest wait, status "queued")."""
    global _slots, _slots_size
    with _slots_lock:
        size = validation_concurrency()
        if _slots is None or size != _slots_size:
            _slots, _slots_size = BoundedSemaphore(size), size
        return _slots


def validator_env(stage: Path) -> dict[str, str]:
    """Minimal environment of the validator: no site secrets; HOME and TMPDIR inside the staging folder."""
    from hydroforcing.user_inputs_contract import SAFE_GDAL_ENV
    env = {key: os.environ[key] for key in VALIDATOR_ENV_KEEP if os.environ.get(key)}
    tmp = stage / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    env.update(SAFE_GDAL_ENV)
    env.update(HOME=str(stage), TMPDIR=str(tmp), TEMP=str(tmp), TMP=str(tmp), PYTHONUNBUFFERED="1",
               PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1", MALLOC_ARENA_MAX="2", OPENBLAS_NUM_THREADS="1",
               OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", NUMEXPR_MAX_THREADS="1",
               # no HDF5 filter plugins: only the filters built into the library (checked by the validator)
               HDF5_PLUGIN_PATH=str(stage / "no-hdf5-plugins"))
    for setting, (name, default) in VALIDATOR_LIMIT_ENV.items():
        env[name] = str(_env_bytes(setting, default))
    env["HYDRO2GO_VALIDATOR_FILE_MB"] = str(max(1, job_limit() // (1024 * 1024)))
    return env


def _kill_group(proc: subprocess.Popen) -> None:
    import signal
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:  # pragma: no cover - Windows
            proc.kill()
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:  # pragma: no cover
        pass


def _still_wanted(job_id: str, token: str) -> bool:
    """False when the job was deleted, left the boundary review or another check took its lock."""
    from server.jobs import get_job
    try:
        job = get_job(job_id)
    except Exception:  # noqa: BLE001 - deleted job
        return False
    lock = (job.get("metadata") or {}).get("data_upload_in_progress") or {}
    return job.get("user_status") == "boundary_confirmation_required" and lock.get("token") == token


def _record_pid(job_id: str, token: str, pid: int | None) -> None:
    from server.core import update_job_record

    def record(metadata: dict[str, Any]) -> None:
        lock = metadata.get("data_upload_in_progress")
        if isinstance(lock, dict) and lock.get("token") == token:
            if pid is None:
                lock.pop("validator_pid", None)
            else:
                lock["validator_pid"] = int(pid)

    update_job_record(job_id, record)


def _failure(text: str, code: str) -> dict:
    return {"accepted": False, "errors": [text], "error_details": [{"code": code, "params": {}, "text": text}],
            "warnings": [], "summary": {}, "outputs": {}}


def glacier_outlines_path(job: dict[str, Any]) -> str:
    """Outlines the job chose: the coverage of an ice thickness file is measured on them."""
    from services import preprocess_service
    from src.funcs import glacier_catalog
    outlines, thickness = preprocess_service.glacier_choice_for_job(job)
    return glacier_catalog.database_paths(outlines, thickness, root=str(preprocess_service.tp_database_dir()))["glaciershp"]


def run_validator(job: dict[str, Any], kind: str, sources: list[Path], stage: Path, file_name: str, sha256: str,
                  token: str = "") -> dict:
    """Run hydroforcing.user_inputs in a sandboxed subprocess; returns report.json (an error report on failure)."""
    from services import preprocess_service
    from hydroforcing.user_inputs_contract import REPORT_NAME
    boundary = preprocess_service._find_boundary_vector(job)
    command = [preprocess_service.preprocess_python(), "-m", "hydroforcing.user_inputs", "validate",
               "--kind", kind, "--boundary", str(boundary),
               "--model-res", str(int(job["model_res"])),
               "--glacier-res", str(preprocess_service.glacier_resolution_for(int(job["model_res"]))),
               "--ys", str(int(job["simulation_start_year"])), "--ye", str(int(job["simulation_end_year"])),
               "--output", str(stage), "--original-name", file_name, "--sha256", sha256]
    for source in sources:
        command += ["--upload", str(source)]
    if kind == "thickness":
        command += ["--glaciers", glacier_outlines_path(job)]
    log_path = stage / "validation.log"
    deadline = time.monotonic() + validation_timeout()
    beat = time.monotonic()
    with log_path.open("w") as log:
        proc = subprocess.Popen(command, cwd=str(preprocess_service.REPO_ROOT), stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT, env=validator_env(stage),
                                start_new_session=os.name == "posix")
        if token:
            _record_pid(job["id"], token, proc.pid)
        try:
            while True:
                try:
                    proc.wait(timeout=POLL_SECONDS)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if time.monotonic() > deadline:
                    _kill_group(proc)
                    return _failure("Checking the file took too long.", "timeout")
                if token and not _still_wanted(job["id"], token):
                    _kill_group(proc)
                    return _failure("The job changed while the file was checked.", "job_changed")
                if token and time.monotonic() - beat > HEARTBEAT_SECONDS:  # the lock stays alive however long
                    beat = time.monotonic()
                    _update_lock(job["id"], token)
        except BaseException:
            _kill_group(proc)
            raise
    if token:
        _record_pid(job["id"], token, None)
    report_path = stage / REPORT_NAME
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        tail = log_path.read_text(errors="replace")[-1500:] if log_path.is_file() else ""
        sys.stderr.write(f"[data_upload_validation_failed] {job.get('id')} {kind} rc={proc.returncode}\n{tail}\n")
        return _failure("The file could not be checked (validator failed).", "validator_failed")
    return report


_window_locks_lock = Lock()
_window_locks: dict[str, Lock] = {}
_window_slots = BoundedSemaphore(2)


def crop_window(job: dict[str, Any]) -> dict[str, Any]:
    """Windows an upload must cover and ready-made crop commands (hydroforcing.user_inputs window),
    cached per boundary revision and model resolution. One computation per job at a time (the
    others wait for its result) and at most two in the whole site."""
    from server.jobs import get_job
    metadata = job.get("metadata") or {}
    key = f"{_boundary_revision(metadata)}|{int(job['model_res'])}"
    cached = metadata.get("data_upload_window")
    if isinstance(cached, dict) and cached.get("key") == key:
        return cached["window"]
    with _window_locks_lock:
        lock = _window_locks.setdefault(str(job["id"]), Lock())
    with lock:
        job = get_job(job["id"])  # a request before this one may have filled the cache
        metadata = job.get("metadata") or {}
        key = f"{_boundary_revision(metadata)}|{int(job['model_res'])}"
        cached = metadata.get("data_upload_window")
        if isinstance(cached, dict) and cached.get("key") == key:
            return cached["window"]
        if not _window_slots.acquire(timeout=60):
            raise _error(HTTPStatus.SERVICE_UNAVAILABLE, "window_failed",
                         "The window around the basin could not be computed now.")
        try:
            return _compute_crop_window(job, key)
        finally:
            _window_slots.release()


def _compute_crop_window(job: dict[str, Any], key: str) -> dict[str, Any]:
    from services import preprocess_service
    from server.core import update_job_record
    boundary = preprocess_service._find_boundary_vector(job)
    command = [preprocess_service.preprocess_python(), "-m", "hydroforcing.user_inputs", "window",
               "--boundary", str(boundary), "--model-res", str(int(job["model_res"]))]
    env = {name: os.environ[name] for name in VALIDATOR_ENV_KEEP if os.environ.get(name)}
    env.update(PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
    try:
        done = subprocess.run(command, cwd=str(preprocess_service.REPO_ROOT), capture_output=True, text=True,
                              timeout=120, env=env, check=True)
        window = json.loads(done.stdout.strip().splitlines()[-1])
    except (subprocess.SubprocessError, OSError, ValueError, IndexError) as exc:
        raise _error(HTTPStatus.SERVICE_UNAVAILABLE, "window_failed",
                     "The window around the basin could not be computed now.") from exc
    update_job_record(job["id"], lambda m: m.__setitem__("data_upload_window", {"key": key, "window": window}),
                      touch=False)
    return window


# ---------------------------------------------------------------------------
# Space accounting: what is on disk plus what the uploads in flight reserve
# ---------------------------------------------------------------------------

@dataclass
class InFlight:
    """An upload being received or checked, or a revalidation (one per job: the job lock)."""
    token: str
    job_id: str
    kind: str
    storage: str
    user: str
    size: int                      # bytes announced (upload) or read (revalidation)
    stage: Path
    file_name: str = ""
    received: int = 0
    hasher: Any = None
    receiving: bool = True
    touched: float = field(default_factory=time.monotonic)
    part_lock: Any = field(default_factory=Lock)
    stage_device: int = 0
    cancelled: bool = False        # the owner cancelled the check: never published
    publishing: bool = False       # the checked files are being renamed into place: too late to cancel
    state_lock: Any = field(default_factory=Lock)

    def quota_bytes(self) -> int:
        """Quota bytes held: what arrived plus the next part while receiving, the whole file once checked."""
        if self.receiving:
            return min(self.size, self.received + chunk_bytes())
        return self.size

    def local_bytes(self) -> int:
        """Bytes this upload may still write to the staging disk: the next part, or the normalised copy."""
        if self.receiving:
            return min(chunk_bytes(), max(0, self.size - self.received))
        return self.size

    def storage_bytes(self) -> int:
        """Bytes still to be published to the upload storage (the normalised copy)."""
        return 0 if self.receiving else self.size


_registry_lock = Lock()
_in_flight: dict[str, InFlight] = {}


def _all_storages() -> list[str]:
    """Storage names of every job in the database (never other folders of a shared storage)."""
    from server.core import db, job_storage_name
    with db() as conn:
        rows = conn.execute("SELECT id, job_name, storage_name, metadata_json FROM jobs").fetchall()
    return sorted({job_storage_name(row) for row in rows})


def _record_bytes(record: Any) -> int:
    try:
        return max(0, int((record or {}).get("stored_bytes") or 0)) if isinstance(record, dict) else 0
    except (TypeError, ValueError):
        return 0


def _stored_usage(user: str | None = None) -> int:
    """Bytes of accepted uploads of one user or the site, from the database records."""
    from server.core import db
    sql = ("SELECT COALESCE(SUM(MAX(0, CAST(COALESCE(json_extract(u.value, '$.stored_bytes'), 0) AS INTEGER))), 0) "
           "FROM jobs, json_each(CASE WHEN json_valid(jobs.metadata_json) THEN jobs.metadata_json ELSE '{}' END, "
           "'$.data_uploads') AS u WHERE json_type(u.value) = 'object'")
    params: tuple = ()
    if user is not None:
        sql += " AND jobs.user_email = ?"
        params = (user,)
    with db() as conn:
        return int(conn.execute(sql, params).fetchone()[0] or 0)


def _job_usage(job_id: str, exclude_kind: str | None = None) -> int:
    """Bytes of the accepted uploads of one job (the kind about to be replaced left out)."""
    from server.jobs import get_job
    try:
        records = (get_job(job_id).get("metadata") or {}).get("data_uploads") or {}
    except Exception:  # noqa: BLE001 - deleted job
        return 0
    return sum(_record_bytes(record) for kind, record in records.items() if kind != exclude_kind)


def _replaced_bytes(item: InFlight) -> int:
    """Stored bytes of the upload of the same kind this one replaces (they leave on publication)."""
    from server.jobs import get_job
    try:
        record = ((get_job(item.job_id).get("metadata") or {}).get("data_uploads") or {}).get(item.kind)
    except Exception:  # noqa: BLE001
        return 0
    return _record_bytes(record)


def _quota_error(code: str, limit: int):
    gb = f"{limit / GiB:.1f} GB"
    message = {
        "job_quota": f"The uploads of one job may use at most {gb}.",
        "user_quota": f"The uploads of all your jobs may use at most {gb}; delete old jobs or uploads first.",
        "site_quota": f"The server holds the maximum amount of uploaded data now ({gb}); try again later.",
    }[code]
    return _error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, code, message, limit_bytes=limit)


def _check_quota(item: InFlight, others: list[InFlight], need: int) -> None:
    """Job, user and site quota for ``need`` more bytes; the upload this one replaces is left out."""
    replaced = _replaced_bytes(item)
    checks = (
        ("job_quota", job_limit(), _job_usage(item.job_id, exclude_kind=item.kind),
         [o for o in others if o.storage == item.storage]),
        ("user_quota", user_limit(), _stored_usage(item.user) - replaced if item.user else 0,
         [o for o in others if o.user == item.user]),
        ("site_quota", site_limit(), _stored_usage() - replaced, others),
    )
    for code, limit, used, sharing in checks:
        if max(0, used) + sum(o.quota_bytes() for o in sharing) + need > limit:
            raise _quota_error(code, limit)


def _disk_facts(item: InFlight) -> dict[str, Any]:
    """Filesystem facts measured outside the registry lock (a hung network mount blocks only this request)."""
    stage_device = _device(item.stage)
    stored = _stored_root_for(item.storage)
    stored_device = _device(stored)
    return {"stage_device": stage_device, "stage_free": _free(item.stage),
            "stored_device": stored_device,
            "stored_free": _free(stored) if stored_device != stage_device else None}


def _check_space(item: InFlight, others: list[InFlight], facts: dict[str, Any]) -> None:
    """Session count, quota and free-space checks before an upload or a revalidation starts (raises AppError).

    Uploads in flight hold only what they received plus their next part, so an
    idle session cannot block the others; the new file must fit as a whole.
    """
    if item.receiving:
        sessions = [o for o in others if o.receiving]
        if item.user and sum(1 for o in sessions if o.user == item.user) >= max_sessions_per_user():
            raise _error(HTTPStatus.TOO_MANY_REQUESTS, "too_many_sessions",
                         "Finish or cancel your other uploads first.", limit=max_sessions_per_user())
        if len(sessions) >= max_sessions_per_site():
            raise _error(HTTPStatus.SERVICE_UNAVAILABLE, "server_busy",
                         "The server receives too many uploads now; try again in a few minutes.")
    _check_quota(item, others, item.size)
    floor = min_free_bytes()
    local_others = sum(o.local_bytes() for o in others if o.stage_device == facts["stage_device"])
    # source plus normalised copy on the staging disk
    if facts["stage_free"] - local_others - 2 * item.size < floor:
        raise _error(HTTPStatus.INSUFFICIENT_STORAGE, "disk_full",
                     "The server does not have enough free disk space for this file now.")
    if facts["stored_free"] is not None:
        pending = sum(o.storage_bytes() for o in others)  # normalised copies not yet published
        if facts["stored_free"] - pending - item.size < floor:
            raise _error(HTTPStatus.INSUFFICIENT_STORAGE, "disk_full",
                         "The upload storage does not have enough free space for this file now.")


def _register(item: InFlight) -> None:
    facts = _disk_facts(item)
    item.stage_device = facts["stage_device"]
    with _registry_lock:
        others = [other for other in _in_flight.values() if other.token != item.token]
        _check_space(item, others, facts)
        _in_flight[item.token] = item


def _unregister(token: str) -> None:
    with _registry_lock:
        _in_flight.pop(token, None)


def _check_part(item: InFlight, length: int) -> None:
    """Quota for the next part (other uploads may have grown since the session opened)."""
    with _registry_lock:
        others = [o for o in _in_flight.values() if o.token != item.token]
        _check_quota(item, others, item.received + length)


def _check_disk_while_receiving(item: InFlight) -> None:
    free = _free(item.stage)
    with _registry_lock:
        outstanding = sum(o.local_bytes() for o in _in_flight.values()
                          if o.token != item.token and o.stage_device == item.stage_device)
    if free - outstanding < min_free_bytes():
        raise _error(HTTPStatus.INSUFFICIENT_STORAGE, "disk_full",
                     "The server ran short of free disk space during the upload.")


_reconcile_thread: _HelperThread | None = None


def _record_identity(record: dict[str, Any]) -> tuple:
    """Which upload a data_uploads record describes (its file hash, publication time and files)."""
    files = record.get("files") if isinstance(record.get("files"), dict) else {}
    return (record.get("sha256"), record.get("finished_at"), tuple(sorted((str(k), str(v)) for k, v in files.items())))


def reconcile_usage(timeout: float = 60.0) -> dict[str, int] | None:
    """Correct data_uploads[*].stored_bytes from the stored files in a helper thread; None on timeout."""
    global _reconcile_thread
    if _reconcile_thread is not None and _reconcile_thread.is_alive():
        return None
    result: dict[str, int] = {}

    def work() -> None:
        from server.core import db, update_job_record
        if storage_problem() is not None:  # an unmounted storage is not "every file deleted"
            result.update(records=0, corrected=0, skipped=1)
            return
        with db() as conn:
            rows = conn.execute("SELECT id, metadata_json FROM jobs "
                                "WHERE json_extract(metadata_json, '$.data_uploads') IS NOT NULL").fetchall()
        records = corrected = 0
        for row in rows:
            try:
                uploads = (json.loads(row["metadata_json"] or "{}").get("data_uploads") or {})
            except ValueError:
                continue
            sizes = {}
            for kind, record in uploads.items():
                files = (record or {}).get("files") if isinstance(record, dict) else None
                if not isinstance(files, dict) or kind not in CFG_KEYS:
                    continue
                records += 1
                names = {Path(str(path)) for path in files.values()}  # the normalised files (stored_bytes)
                try:
                    # a missing file keeps the recorded size (upload_problems reports it; it may be
                    # a storage that went away during the walk)
                    size = sum(path.stat().st_size for path in names)
                except OSError:
                    continue
                if size != _record_bytes(record):
                    sizes[kind] = (size, _record_identity(record))

            def fix(metadata: dict[str, Any], sizes=sizes) -> None:
                for kind, (size, identity) in sizes.items():
                    record = (metadata.get("data_uploads") or {}).get(kind)
                    # only the record that was measured: a newer upload of the kind published meanwhile
                    # (or a walk that hung for minutes) does not get the size of other files
                    if isinstance(record, dict) and _record_identity(record) == identity:
                        record["stored_bytes"] = size
            if sizes and update_job_record(str(row["id"]), fix, touch=False):
                corrected += len(sizes)
        result.update(records=records, corrected=corrected)

    _reconcile_thread = _HelperThread(target=work, name="data-upload-reconcile", daemon=True)
    _reconcile_thread.start()
    _reconcile_thread.join(timeout)
    return result or None


# ---------------------------------------------------------------------------
# Upload sessions
# ---------------------------------------------------------------------------

UPLOAD_STATE_GUARD = (
    "AND user_status = 'boundary_confirmation_required'"
    " AND COALESCE(json_extract(metadata_json, '$.boundary_upload_in_progress'), 0) = 0"
)


def _claim(job_id: str, kind: str, token: str, file_name: str, size: int, phase: str,
           fingerprint: str = "") -> None:
    from server.core import update_job_record, now_ts

    def claim(metadata: dict[str, Any]) -> None:
        if lock_active(metadata):
            raise _error(HTTPStatus.CONFLICT, "upload_in_progress",
                         "Another input data upload of this job is still in progress.")
        metadata["data_upload_in_progress"] = {"token": token, "kind": kind, "started_at": now_ts(),
                                               "touched_at": now_ts(), "phase": phase, "size": size,
                                               "received": 0, "boundary_revision": _boundary_revision(metadata),
                                               "file_name": file_name, "fingerprint": fingerprint}
        metadata.setdefault("data_upload_attempts", {})[kind] = {
            "status": "receiving" if phase == "receiving" else "validating", "file_name": file_name, "size": size,
            "uploaded_at": now_ts()}

    if not update_job_record(job_id, claim, where=UPLOAD_STATE_GUARD):
        raise _error(HTTPStatus.CONFLICT, "not_in_review",
                     "Input data can only be uploaded while the job's boundary is waiting for confirmation.")


def _update_lock(job_id: str, token: str, **values: Any) -> None:
    from server.core import update_job_record, now_ts

    def update(metadata: dict[str, Any]) -> None:
        lock = metadata.get("data_upload_in_progress")
        if isinstance(lock, dict) and lock.get("token") == token:
            lock.update(values, touched_at=now_ts())

    # touch=False: parts must not keep an unconfirmed draft alive (draft expiry uses updated_at)
    update_job_record(job_id, update, touch=False)


def _release(job_id: str, token: str) -> None:
    from server.core import update_job_record

    def release(metadata: dict[str, Any]) -> None:
        current = metadata.get("data_upload_in_progress")
        if isinstance(current, dict) and current.get("token") == token:
            metadata.pop("data_upload_in_progress", None)

    update_job_record(job_id, release, touch=False)


def _set_attempt(job_id: str, kind: str, record: dict[str, Any], owner: "InFlight | None" = None) -> None:
    """The latest attempt of ``kind``; with ``owner`` only while that upload holds the job's lock (or no
    upload does) and was not cancelled, so a stopped check never overwrites the attempt of a newer one."""
    from server.core import update_job_record
    if owner is not None and owner.cancelled:
        return

    def write(metadata: dict[str, Any]) -> None:
        lock = metadata.get("data_upload_in_progress")
        if owner is not None and isinstance(lock, dict) and lock.get("token") != owner.token:
            return
        metadata.setdefault("data_upload_attempts", {})[kind] = record

    update_job_record(job_id, write, touch=False)


class _LockLost(Exception):
    """The job's upload lock is no longer held by this upload."""


def _begin_publishing(item: InFlight) -> bool:
    """Mark the upload as publishing when it still holds the lock and was not cancelled (then cancel is refused)."""
    from server.core import update_job_record, now_ts
    with item.state_lock:
        if item.cancelled:
            return False
        item.publishing = True
    held = []

    def mark(metadata: dict[str, Any]) -> None:
        lock = metadata.get("data_upload_in_progress")
        if isinstance(lock, dict) and lock.get("token") == item.token:
            lock.update(phase="publishing", touched_at=now_ts())
            held.append(True)

    update_job_record(item.job_id, mark, where="AND user_status = 'boundary_confirmation_required'", touch=False)
    if not held:
        item.publishing = False
    return bool(held)


def _fail(item: InFlight, text: str, code: str) -> None:
    """End an upload that did not reach validation: staging removed, attempt failed, lock and space released."""
    from server.core import now_ts
    shutil.rmtree(item.stage, ignore_errors=True)
    _set_attempt(item.job_id, item.kind, {
        "status": "failed", "file_name": item.file_name, "size": item.size, "finished_at": now_ts(),
        "report": {"errors": [text], "warnings": [], "error_details": [{"code": code, "params": {}, "text": text}]}})
    _release(item.job_id, item.token)
    _unregister(item.token)


def _content_length(handler: Any) -> int:
    if (handler.headers.get("transfer-encoding") or "").strip():
        raise _error(HTTPStatus.LENGTH_REQUIRED, "length_required",
                     "Send the file with a Content-Length header (no chunked transfer encoding).")
    raw = handler.headers.get("content-length")
    if raw is None or not str(raw).strip().isdigit():
        raise _error(HTTPStatus.LENGTH_REQUIRED, "length_required", "A Content-Length header is required.")
    return int(raw)


def start_session(job_id: str, kind: str, filename: str, size: Any, *, phase: str = "receiving",
                  fingerprint: Any = "") -> InFlight:
    """Check kind, name, size and every limit, take the job's upload lock and open the staging folder.

    ``fingerprint`` (optional, 64 hex digits): the browser's SHA-256 of the file's first and last MiB and
    size; it is returned with the open session so a resume after a reload checks it is the same file."""
    from server.jobs import get_job
    expire_sessions()
    if kind not in KINDS:
        raise _error(HTTPStatus.NOT_FOUND, "unknown_kind", "Unknown input data kind.")
    spec = KINDS[kind]
    suffix = Path(display_name(filename)).suffix.lower()
    if suffix not in spec["suffixes"]:
        raise _error(HTTPStatus.BAD_REQUEST, "bad_extension", f"The {spec['label']} upload must be a "
                     + " or ".join(spec["suffixes"]) + " file.", kind=kind)
    try:
        size = int(size)
    except (TypeError, ValueError):
        raise _error(HTTPStatus.BAD_REQUEST, "bad_size", "The file size is missing.") from None
    if size <= 0:
        raise _error(HTTPStatus.BAD_REQUEST, "empty_file", "The uploaded file is empty.")
    fingerprint = str(fingerprint or "").strip().lower()
    if fingerprint and not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        raise _error(HTTPStatus.BAD_REQUEST, "bad_fingerprint", "The file fingerprint must be 64 hex digits.")
    limit = kind_limit(kind)
    if size > limit:
        shown = f"{limit / GiB:.1f} GB" if limit >= GiB else f"{limit / MiB:.0f} MB"
        raise _error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "file_too_large",
                     f"The {spec['label']} file exceeds {shown}.", limit_bytes=limit)
    job = get_job(job_id)
    if _job_input(job).get(spec["field"]) != UPLOAD_SOURCE:
        raise _error(HTTPStatus.CONFLICT, "not_chosen", f"This job does not use an uploaded {spec['label']} file.",
                     kind=kind)
    ensure_storage()
    token = uuid.uuid4().hex
    stage = staging_root(job) / kind / token
    item = InFlight(token=token, job_id=job_id, kind=kind, storage=_storage_name(job),
                    user=str(job.get("user_email") or ""), size=size, stage=stage,
                    file_name=display_name(filename), hasher=hashlib.sha256())
    _register(item)
    try:
        _claim(job_id, kind, token, item.file_name, size, phase, fingerprint)
    except BaseException:
        _unregister(token)
        raise
    try:
        stage.mkdir(parents=True)
        (stage / ("source" + suffix)).touch()
        get_job(job_id)  # deleted between the claim and the folder: no orphan folder
    except BaseException:
        _fail(item, "The upload could not be started.", "upload_failed")
        raise
    return item


def _cut_back(item: InFlight, source: Path, snapshot: Any, offset: int) -> None:
    """Undo a failed part: hash and file back to ``offset``."""
    item.hasher = snapshot
    try:
        with source.open("r+b") as out:
            out.truncate(offset)
    except OSError:
        pass


def _source_path(item: InFlight) -> Path:
    return next(item.stage.glob("source.*"))


def _session(job_id: str, kind: str, token: str) -> InFlight:
    item = _in_flight.get(str(token))
    if item is None or item.job_id != job_id or item.kind != kind or not item.receiving:
        raise _error(HTTPStatus.NOT_FOUND, "session_unknown",
                     "The upload session is unknown or expired; start the upload again.")
    return item


def receive_part(handler: Any, job_id: str, kind: str, token: str, offset: Any, *, background: bool = True,
                 whole_file: bool = False) -> dict[str, Any]:
    """Append one part at ``offset`` (must equal the confirmed size) and start the check after the last part.

    Returns {"offset", "size", "complete", "job"}. A failed part is cut off
    again, so the browser can resume from the confirmed offset.
    """
    from server.core import now_ts
    from server.jobs import get_job
    item = _session(job_id, kind, token)
    if not item.part_lock.acquire(blocking=False):
        raise _error(HTTPStatus.CONFLICT, "part_in_progress", "Another part of this upload is still being received.",
                     offset=item.received)
    try:
        length = _content_length(handler)
        try:
            offset = int(offset)
        except (TypeError, ValueError):
            raise _error(HTTPStatus.BAD_REQUEST, "bad_offset", "The part offset is missing.") from None
        if offset != item.received:
            raise _error(HTTPStatus.CONFLICT, "wrong_offset",
                         f"The server has {item.received} bytes of this file; send the part from that offset.",
                         offset=item.received)
        if length <= 0 or (not whole_file and length > chunk_bytes()):
            raise _error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE if length > 0 else HTTPStatus.BAD_REQUEST, "bad_part",
                         f"A part must have 1 to {chunk_bytes()} bytes.", limit_bytes=chunk_bytes())
        if offset + length > item.size:
            raise _error(HTTPStatus.BAD_REQUEST, "size_mismatch",
                         "The parts are larger than the announced file size.", size=item.size)
        content_range = (handler.headers.get("content-range") or "").strip()
        if content_range and content_range != f"bytes {offset}-{offset + length - 1}/{item.size}":
            raise _error(HTTPStatus.BAD_REQUEST, "bad_range", "Content-Range does not match the offset and size.")
        snapshot = item.hasher.copy()
        source = _source_path(item)
        written = 0
        try:
            _check_part(item, length)
            item.touched = time.monotonic()
            with source.open("r+b") as out:
                out.seek(offset)
                since_check = 0
                while written < length:
                    if item.cancelled:  # the job was deleted meanwhile
                        raise _error(HTTPStatus.CONFLICT, "cancelled", "The upload was cancelled.")
                    chunk = handler.rfile.read(min(IO_BYTES, length - written))
                    if not chunk:
                        raise _error(HTTPStatus.BAD_REQUEST, "upload_incomplete",
                                     "The upload ended before the whole part arrived.", offset=offset)
                    out.write(chunk)
                    item.hasher.update(chunk)
                    written += len(chunk)
                    since_check += len(chunk)
                    if since_check >= DISK_CHECK_BYTES:
                        since_check = 0
                        out.flush()
                        _check_disk_while_receiving(item)
                        if time.monotonic() - item.touched > HEARTBEAT_SECONDS:  # a slow part keeps the lock
                            item.touched = time.monotonic()
                            _update_lock(job_id, token)
                out.truncate(offset + length)
        except BaseException as exc:
            _cut_back(item, source, snapshot, offset)
            if isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)):
                # the disk filled up although the checks passed (another program): end the session
                _fail(item, "The server ran short of free disk space during the upload.", "disk_full")
                raise _error(HTTPStatus.INSUFFICIENT_STORAGE, "disk_full",
                             "The server ran short of free disk space during the upload.") from exc
            reason = getattr(exc, "details", {}).get("reason")
            if reason == "cancelled":
                _fail(item, "The upload was cancelled.", "cancelled")
            elif whole_file or reason in ("disk_full", "job_quota", "user_quota", "site_quota") \
                    or not isinstance(exc, Exception):
                _fail(item, "The upload did not complete.", "upload_incomplete")
            raise
        item.received = offset + length
        item.touched = time.monotonic()
        if item.received < item.size:
            _update_lock(job_id, token, received=item.received)
            return {"offset": item.received, "size": item.size, "complete": False}
        # Last part: hand over to the check.
        item.receiving = False
        record = {"file_name": item.file_name, "size": item.size, "sha256": item.hasher.hexdigest(),
                  "uploaded_at": now_ts()}
        _update_lock(job_id, token, received=item.received, phase="validating", started_at=now_ts())
        _set_attempt(job_id, kind, dict(record, status="validating"))
        work = lambda: _validate_and_publish(item, [source], record, original=True)  # noqa: E731
        if background:
            threading.Thread(target=work, name=f"data-upload-{job_id}-{kind}", daemon=True).start()
        else:
            work()
        return {"offset": item.received, "size": item.size, "complete": True, "job": get_job(job_id)}
    finally:
        item.part_lock.release()


def session_status(job_id: str, kind: str, token: str) -> dict[str, Any]:
    item = _session(job_id, kind, token)
    return {"session": item.token, "offset": item.received, "size": item.size, "chunk_bytes": chunk_bytes()}


def cancel_upload(job_id: str, kind: str, token: str) -> None:
    """Owner cancels an upload: a session in progress is removed; a running check is stopped."""
    item = _in_flight.get(str(token))
    if item is not None and item.job_id == job_id and item.kind == kind:
        with item.state_lock:
            if item.publishing:
                raise _error(HTTPStatus.CONFLICT, "upload_publishing",
                             "The checked file is being stored now; remove it afterwards if you do not want it.")
            item.cancelled = True  # a part in progress stops at its next block, a check does not publish
        if item.receiving and item.part_lock.acquire(timeout=CANCEL_WAIT_SECONDS):
            try:
                # the phase is read again under the lock: the last part may have handed over to the check
                if item.receiving:
                    if item.token in _in_flight:
                        _fail(item, "The upload was cancelled.", "cancelled")
                    return
            finally:
                item.part_lock.release()
        from server.core import now_ts
        text = "The upload was cancelled."
        _set_attempt(job_id, kind, {"status": "failed", "file_name": item.file_name, "size": item.size,
                                    "finished_at": now_ts(), "report": {
                                        "errors": [text], "warnings": [],
                                        "error_details": [{"code": "cancelled", "params": {}, "text": text}]}})
        _release(job_id, token)  # the validator monitor sees the lock gone and kills the check
        return
    raise _error(HTTPStatus.NOT_FOUND, "session_unknown", "The upload session is unknown or expired.")


def cancel_job_uploads(job_id: str) -> int:
    """The job is being deleted: end its sessions and checks now and free their reservation."""
    count = 0
    for item in [i for i in list(_in_flight.values()) if i.job_id == job_id]:
        count += 1
        with item.state_lock:
            item.cancelled = True  # a part in progress stops at its next block; a check is killed
        if item.receiving and item.part_lock.acquire(blocking=False):
            try:
                _fail(item, "The job was deleted.", "cancelled")
            finally:
                item.part_lock.release()
    return count


def expire_sessions() -> list[str]:
    """Remove sessions without a part for session_ttl(); returns their tokens."""
    ttl = session_ttl()
    idle = lambda item: item.receiving and time.monotonic() - item.touched > ttl  # noqa: E731
    expired = []
    for item in [item for item in list(_in_flight.values()) if idle(item)]:
        if item.part_lock.acquire(blocking=False):
            try:
                # checked again under the lock: a last part may have arrived and handed over to the check
                if idle(item) and item.token in _in_flight:
                    _fail(item, "The upload was not finished in time and expired.", "session_expired")
                    expired.append(item)
            finally:
                item.part_lock.release()
    return [item.token for item in expired]


def receive_upload(handler: Any, job_id: str, kind: str, filename: str, *, background: bool = True) -> dict:
    """The whole file in one request (small files); returns the job."""
    from server.jobs import get_job
    length = _content_length(handler)
    item = start_session(job_id, kind, filename, length)
    try:
        receive_part(handler, job_id, kind, item.token, 0, background=background, whole_file=True)
    except BaseException:
        if item.token in _in_flight and item.receiving:
            _fail(item, "The upload did not complete.", "upload_incomplete")
        raise
    return get_job(job_id)


# ---------------------------------------------------------------------------
# Validation and publication
# ---------------------------------------------------------------------------

def _public_report(report: dict[str, Any]) -> dict[str, Any]:
    return {key: report.get(key) for key in ("accepted", "errors", "warnings", "error_details", "warning_details",
                                             "summary")}


def _drop_cache(path: Path) -> None:
    """Ask the kernel to forget the cached pages of ``path`` (Linux; a no-op elsewhere)."""
    advise = getattr(os, "posix_fadvise", None)
    if advise is None:
        return
    try:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
            advise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        finally:
            os.close(fd)
    except OSError:
        pass


def _sha256(path: Path, uncached: bool = False) -> str:
    """SHA-256 of a file; ``uncached`` drops its page cache first and reads it with a fresh handle, so the
    copy on a network filesystem is read back from the server where the kernel allows it (Linux). sshfs
    mounted with cache=yes may still answer from its own cache: mount with -o cache=no for a strict check."""
    if uncached:
        _drop_cache(path)
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(IO_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _publish_files(stage: Path, names: list[str], kind_dir: Path, token: str) -> Path:
    """Move the kept files of ``stage`` to kind_dir/incoming-<token> (rename, or copy with SHA-256 check)."""
    if not kind_dir.parents[1].is_dir():
        raise OSError(f"{kind_dir.parents[1]} does not exist (job deleted or storage gone)")
    kind_dir.parent.mkdir(exist_ok=True)
    kind_dir.mkdir(exist_ok=True)
    incoming = kind_dir / f"incoming-{token}"
    if _device(stage) == _device(kind_dir):
        for child in list(stage.iterdir()):
            if child.name not in names:
                shutil.rmtree(child) if child.is_dir() else child.unlink()
        os.replace(stage, incoming)
        return incoming
    incoming.mkdir()
    for name in names:
        source = stage / name
        part = incoming / (name + ".part")
        shutil.copyfile(source, part)
        if _sha256(part, uncached=True) != _sha256(source):
            raise OSError(f"Copy of {name} to the upload storage is corrupt.")
        os.replace(part, incoming / name)
    shutil.rmtree(stage, ignore_errors=True)
    return incoming


def _prune_empty(kind_dir: Path) -> None:
    """Remove <storage>/<kind> and <storage> again when a failed publication left them empty."""
    for folder in (kind_dir, kind_dir.parent):
        try:
            folder.rmdir()
        except OSError:
            return


def _validate_and_publish(item: InFlight, sources: list[Path], record: dict[str, Any], original: bool) -> None:
    """Validate the staged file; publish the normalised files to <kind>/current on success.
    Always releases the job lock and the reserved space."""
    from server.core import update_job_record, now_ts
    from server.jobs import get_job
    from hydroforcing.user_inputs_contract import REPORT_NAME
    job_id, kind, token, stage = item.job_id, item.kind, item.token, item.stage
    published = False
    boundary_changed: list[str] = []

    def wanted() -> bool:
        return not item.cancelled and _still_wanted(job_id, token)

    def _set_attempt(job_id: str, kind: str, record: dict[str, Any]) -> None:
        # this upload's attempt only while it owns the lock (module function, patched by tests)
        globals()["_set_attempt"](job_id, kind, record, owner=item)

    def wait_for(gate: Any) -> bool:
        """Acquire ``gate`` (queued meanwhile, the lock kept alive); False when the upload is no longer wanted."""
        if gate.acquire(blocking=False):
            return True
        _set_attempt(job_id, kind, dict(record, status="queued"))
        while not gate.acquire(timeout=HEARTBEAT_SECONDS):
            if not wanted():
                return False
            _update_lock(job_id, token)
        return True

    try:
        job = get_job(job_id)
        user_gate = user_check_gate(item.user)  # fairness: one queued or running check per user
        if not wait_for(user_gate):
            return
        try:
            slots = validation_slots()
            if not wait_for(slots):
                return
            try:
                if not wanted():
                    return
                _update_lock(job_id, token, started_at=now_ts())
                _set_attempt(job_id, kind, dict(record, status="validating"))
                report = run_validator(job, kind, sources, stage, record["file_name"], record["sha256"], token)
            except Exception as exc:  # noqa: BLE001 - reported to the user as a failed check
                sys.stderr.write(f"[data_upload_validation_error] {job_id} {kind}: {exc}\n")
                report = _failure("The file could not be checked.", "validator_failed")
            finally:
                slots.release()
        finally:
            user_gate.release()
        outputs = report.get("outputs") or {}
        accepted = bool(report.get("accepted")) and set(CFG_KEYS[kind]) <= set(outputs)
        if not accepted:
            _set_attempt(job_id, kind, dict(record, status="rejected", finished_at=now_ts(),
                                            report=_public_report(report)))
            return
        if original:  # only the normalised files are kept; a revalidation checks them
            for source in sources:
                source.unlink(missing_ok=True)
        shutil.rmtree(stage / "tmp", ignore_errors=True)
        kept = sorted(set(outputs.values()) | {SIDECAR, REPORT_NAME})
        try:
            ensure_storage()
        except Exception as exc:  # noqa: BLE001 - the storage was not set up or is not mounted
            sys.stderr.write(f"[data_upload_store_error] {job_id} {kind}: {exc}\n")
            _set_attempt(job_id, kind, dict(record, status="failed", finished_at=now_ts(), report=_public_report(
                _failure("The accepted file could not be stored; upload it again.", "storage_failed"))))
            return
        kind_dir = _uploads_root(job) / kind
        current = kind_dir / "current"
        new_bytes = sum((stage / name).stat().st_size for name in outputs.values())
        reference = (report.get("summary") or {}).get("reference_elevation")
        if kind in FORCING_KINDS:
            reference = dict(reference or {"source": "srtm_cell_average"})
            reference.setdefault("file", outputs.get("reference_elevation")
                                 or "shared SRTM DEM averaged onto the forcing grid")
        sidecar = dict(record, kind=kind, source="user_upload", report_summary=report.get("summary") or {},
                       reference_elevation=reference)
        (stage / SIDECAR).write_text(json.dumps(sidecar, indent=2, default=str), encoding="utf-8")
        # The normalised files must fit the job quota (the reservation counted them as large as the source).
        with _registry_lock:
            others = [o for o in _in_flight.values() if o.token != token and o.storage == item.storage]
        used = _job_usage(job_id, exclude_kind=kind) + new_bytes + sum(o.quota_bytes() for o in others)
        if used > job_limit():
            _set_attempt(job_id, kind, dict(record, status="rejected", finished_at=now_ts(), report=_public_report(
                _failure(f"The normalised files ({new_bytes / GiB:.2f} GB) do not fit the job's upload limit.",
                         "job_quota"))))
            return
        if _device(stage) != _device(kind_dir) and _free(kind_dir) - new_bytes < min_free_bytes():
            _set_attempt(job_id, kind, dict(record, status="failed", finished_at=now_ts(), report=_public_report(
                _failure("The upload storage does not have enough free space now.", "disk_full"))))
            return
        changed_text = _failure("The job changed while the file was checked.", "job_changed")
        if not wanted():
            _set_attempt(job_id, kind, dict(record, status="failed", finished_at=now_ts(),
                                            report=_public_report(changed_text)))
            return
        lock = (get_job(job_id).get("metadata") or {}).get("data_upload_in_progress") or {}
        try:
            incoming = _publish_files(stage, kept, kind_dir, token)
        except OSError as exc:
            sys.stderr.write(f"[data_upload_store_error] {job_id} {kind}: {exc}\n")
            shutil.rmtree(kind_dir / f"incoming-{token}", ignore_errors=True)
            _prune_empty(kind_dir)
            _set_attempt(job_id, kind, dict(record, status="failed", finished_at=now_ts(), report=_public_report(
                _failure("The accepted file could not be stored; upload it again.", "storage_failed"))))
            return
        # The copy may take minutes: the owner may have cancelled or the lock may be gone meanwhile.
        if not _begin_publishing(item):
            shutil.rmtree(incoming, ignore_errors=True)
            _prune_empty(kind_dir)
            _set_attempt(job_id, kind, dict(record, status="failed", finished_at=now_ts(),
                                            report=_public_report(changed_text)))
            return
        old = kind_dir / f"old-{token}"
        if current.exists():
            current.replace(old)
        incoming.replace(current)
        files = {key: str(current / name) for key, name in outputs.items()}

        def complete(metadata: dict[str, Any]) -> None:
            held = metadata.get("data_upload_in_progress")
            if not isinstance(held, dict) or held.get("token") != token:
                raise _LockLost()
            # A boundary replaced during the check: publish, but check again against the new basin.
            changed = _boundary_revision(metadata) != lock.get("boundary_revision")
            if changed:
                boundary_changed.append(kind)
            (metadata.get("data_uploads_removed") or {}).pop(kind, None)
            metadata.setdefault("data_uploads", {})[kind] = dict(
                record, status="needs_revalidation" if changed else "valid", finished_at=now_ts(), files=files,
                stored_bytes=new_bytes, checked_revision=lock.get("boundary_revision"),
                report=_public_report(report))
            metadata.setdefault("data_upload_attempts", {})[kind] = dict(
                record, status="accepted", finished_at=now_ts(), report=_public_report(report))

        try:
            done = update_job_record(job_id, complete, where="AND user_status = 'boundary_confirmation_required'")
        except _LockLost:
            done = 0
        if not done:
            shutil.rmtree(current, ignore_errors=True)
            if old.exists():
                old.replace(current)
            else:
                _prune_empty(kind_dir)  # the first upload of this kind: no empty folders are left
            return
        published = True
        shutil.rmtree(old, ignore_errors=True)
    finally:
        if not published:
            shutil.rmtree(stage, ignore_errors=True)
        _release(job_id, token)
        _unregister(token)
    if published and boundary_changed:
        revalidate_after_boundary_change(job_id, boundary_changed)


def revalidation_needed(job: dict[str, Any], kind: str) -> bool:
    """False for an upload that is valid and was checked against the current boundary."""
    record = current_upload(job, kind)
    if not record or record.get("status") != "valid":
        return True
    current = _boundary_revision(job.get("metadata") or {})
    return "checked_revision" in record and record.get("checked_revision") != current


def request_revalidation(job_id: str, kind: str) -> tuple[dict, bool]:
    """Owner's "check again": (job, started). An upload that is valid for the current boundary is not checked
    again; a user waits for their own running or queued check first."""
    from server.jobs import get_job
    if kind not in KINDS:
        raise _error(HTTPStatus.NOT_FOUND, "unknown_kind", "Unknown input data kind.")
    job = get_job(job_id)
    if not revalidation_needed(job, kind):
        return job, False
    user = str(job.get("user_email") or "")
    if any(o.user == user and not o.receiving for o in list(_in_flight.values())):
        raise _error(HTTPStatus.CONFLICT, "check_in_progress",
                     "Another of your uploads is being checked; try again when it has finished.")
    return revalidate(job_id, kind), True


def revalidate(job_id: str, kind: str, *, background: bool = True) -> dict:
    """Check the stored (normalised) upload of ``kind`` again, after the boundary changed; returns the job."""
    from server.jobs import get_job
    if kind not in KINDS:
        raise _error(HTTPStatus.NOT_FOUND, "unknown_kind", "Unknown input data kind.")
    job = get_job(job_id)
    record = current_upload(job, kind)
    files = (record or {}).get("files") or {}
    names = [key for key in CFG_KEYS[kind] + REVALIDATION_EXTRA if key in files]
    sources = [Path(str(files[key])) for key in names]
    problem = storage_problem()
    if record and problem is not None:
        raise _storage_unavailable(problem, configured_storage_dir())
    if not record or not sources or not all(path.is_file() for path in sources):
        raise _error(HTTPStatus.NOT_FOUND, "nothing_to_check", f"No uploaded {KINDS[kind]['label']} file to check.")
    root = _uploads_root(job)
    if any(root not in path.resolve().parents for path in sources):
        raise _error(HTTPStatus.BAD_REQUEST, "invalid_location", "Invalid upload location.")
    size = sum(path.stat().st_size for path in sources)
    token = uuid.uuid4().hex
    item = InFlight(token=token, job_id=job_id, kind=kind, storage=_storage_name(job),
                    user=str(job.get("user_email") or ""), size=size,
                    stage=staging_root(job) / kind / token, file_name=str(record.get("file_name") or ""),
                    receiving=False)
    _register(item)
    try:
        _claim(job_id, kind, token, item.file_name, int(record.get("size") or 0), "validating")
    except BaseException:
        _unregister(token)
        raise
    handed_over = False
    try:
        item.stage.mkdir(parents=True)
        base = {key: record[key] for key in ("file_name", "size", "sha256", "uploaded_at") if key in record}
        _set_attempt(job_id, kind, dict(base, status="validating"))
        work = lambda: _validate_and_publish(item, sources, base, original=False)  # noqa: E731
        handed_over = True
        if background:
            threading.Thread(target=work, name=f"data-revalidate-{job_id}-{kind}", daemon=True).start()
        else:
            work()
        return get_job(job_id)
    finally:
        if not handed_over:
            shutil.rmtree(item.stage, ignore_errors=True)
            _release(job_id, token)
            _unregister(token)


def mark_boundary_changed(metadata: dict[str, Any]) -> list[str]:
    """Called inside the boundary replacement: every upload must be checked against the new basin."""
    kinds = []
    for kind, record in (metadata.get("data_uploads") or {}).items():
        if isinstance(record, dict) and record.get("status") == "valid":
            record["status"] = "needs_revalidation"
            kinds.append(kind)
    return kinds


def revalidate_after_boundary_change(job_id: str, kinds: list[str]) -> None:
    """Re-check the uploads one after another in a background thread (best effort; confirm stays blocked)."""
    def work() -> None:
        for kind in kinds:
            problem = None
            for _ in range(600):  # wait for a running check of another kind (one upload lock per job)
                try:
                    revalidate(job_id, kind, background=False)
                    problem = None
                    break
                except Exception as exc:  # noqa: BLE001
                    problem = exc
                    if getattr(exc, "status", None) != HTTPStatus.CONFLICT:
                        sys.stderr.write(f"[data_upload_revalidate_error] {job_id} {kind}: {exc}\n")
                        break
                    time.sleep(2)
            if problem is not None:
                _revalidation_failed(job_id, kind)
    if kinds:
        threading.Thread(target=work, name=f"data-revalidate-{job_id}", daemon=True).start()


def _revalidation_failed(job_id: str, kind: str) -> None:
    """The automatic check after a boundary change could not run: tell the owner (attempt failed)."""
    from server.core import update_job_record, now_ts
    text = "The automatic check against the new boundary could not run; press \"Check again\"."

    def write(metadata: dict[str, Any]) -> None:
        record = (metadata.get("data_uploads") or {}).get(kind)
        if not isinstance(record, dict) or record.get("status") != "needs_revalidation":
            return
        base = {key: record[key] for key in ("file_name", "size", "sha256", "uploaded_at") if key in record}
        metadata.setdefault("data_upload_attempts", {})[kind] = dict(base, status="failed", finished_at=now_ts(), report={
            "errors": [text], "warnings": [],
            "error_details": [{"code": "revalidation_failed", "params": {}, "text": text}]})

    update_job_record(job_id, write, touch=False)


def delete_upload(job_id: str, kind: str) -> dict:
    """Remove the stored upload of ``kind`` (owner action while the boundary waits for confirmation)."""
    from server.core import update_job_record
    from server.jobs import get_job
    if kind not in KINDS:
        raise _error(HTTPStatus.NOT_FOUND, "unknown_kind", "Unknown input data kind.")
    job = get_job(job_id)
    root = _uploads_root(job)

    def drop(metadata: dict[str, Any]) -> None:
        if lock_active(metadata):
            raise _error(HTTPStatus.CONFLICT, "upload_in_progress", "Wait for the running upload check to finish.")
        (metadata.get("data_uploads") or {}).pop(kind, None)
        (metadata.get("data_upload_attempts") or {}).pop(kind, None)

    if not update_job_record(job_id, drop, where=UPLOAD_STATE_GUARD):
        raise _error(HTTPStatus.CONFLICT, "not_in_review",
                     "Uploads can only be removed while the boundary waits for confirmation.")
    shutil.rmtree(root / kind, ignore_errors=True)
    return get_job(job_id)


# ---------------------------------------------------------------------------
# Recovery: after a restart and periodically (cleanup loop)
# ---------------------------------------------------------------------------

def _kill_stale_validator(pid: Any) -> bool:
    """Kill the process group of a validator left by an earlier server process (checked by its command line)."""
    import signal
    try:
        pid = int(pid)
        command = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True,
                                 timeout=10).stdout
    except (TypeError, ValueError, OSError, subprocess.SubprocessError):
        return False
    if "hydroforcing.user_inputs" not in command:
        return False
    try:
        os.killpg(pid, signal.SIGKILL)
        return True
    except (ProcessLookupError, PermissionError, OSError):
        return False


def recover_uploads(startup: bool = False) -> dict[str, int]:
    """Clear upload locks no live upload of this process holds, kill their validators and remove
    staging folders and unfinished publications older than two hours (all of them at startup)."""
    from server.core import db, now_ts, update_job_record
    expire_sessions()
    cleared = removed = 0
    with db() as conn:
        rows = conn.execute("SELECT id, job_name, storage_name, metadata_json FROM jobs "
                            "WHERE json_extract(metadata_json, '$.data_upload_in_progress') IS NOT NULL").fetchall()
    for row in rows:
        metadata = json.loads(row["metadata_json"] or "{}")
        lock = metadata.get("data_upload_in_progress") or {}
        token = lock.get("token") if isinstance(lock, dict) else None
        if not startup and token in _in_flight:
            continue  # a live upload or check of this process ends by itself (session expiry, wall time)
        if isinstance(lock, dict) and lock.get("validator_pid"):
            _kill_stale_validator(lock["validator_pid"])
        reason = "The server restarted during the upload; upload the file again." if startup else \
            "The upload was interrupted; upload the file again."

        def clear(meta: dict[str, Any], token=token, kind=lock.get("kind") if isinstance(lock, dict) else None):
            current = meta.get("data_upload_in_progress")
            if not isinstance(current, dict) or current.get("token") != token:
                return
            meta.pop("data_upload_in_progress", None)
            attempt = (meta.get("data_upload_attempts") or {}).get(kind)
            if isinstance(attempt, dict) and attempt.get("status") in ("receiving", "queued", "validating"):
                attempt.update(status="failed", finished_at=now_ts(), report={
                    "errors": [reason], "warnings": [],
                    "error_details": [{"code": "interrupted", "params": {}, "text": reason}]})

        if update_job_record(str(row["id"]), clear, touch=False):
            cleared += 1
    active = {item.token for item in _in_flight.values()}
    cutoff = time.time() - STALE_SECONDS
    stored_base = owned_storage_base() if configured_storage_dir() is not None else None
    for storage in _all_storages():
        # Only folders of jobs in the database, only names this module creates:
        # staging/<kind>/<token>, <kind>/incoming-<token>, <kind>/old-<token>.
        candidates: list[tuple[Path, str]] = []
        try:
            staging = _staging_root_for(storage)
            stored = None
            if configured_storage_dir() is None:
                stored = _stored_root_for(storage)
            elif stored_base is not None:
                stored = _inside(stored_base, stored_base / storage)
        except Exception:  # noqa: BLE001 - a storage name that is not a valid folder name
            continue
        for kind in KINDS:
            folder = staging / kind
            if folder.is_dir():
                candidates += [(child, child.name) for child in folder.iterdir() if TOKEN_RE.fullmatch(child.name)]
            folder = stored / kind if stored is not None else None
            if folder is not None and folder.is_dir():
                for child in folder.iterdir():
                    match = LEFTOVER_RE.fullmatch(child.name)
                    if match:
                        candidates.append((child, match.group(2)))
        for child, token in candidates:
            if token in active or not child.is_dir() or child.is_symlink():
                continue
            if startup or child.stat().st_mtime < cutoff:
                shutil.rmtree(child, ignore_errors=True)
                removed += 1
    return {"locks_cleared": cleared, "folders_removed": removed}


# ---------------------------------------------------------------------------
# Clean-up: completed jobs, idle uploads, administrator delete
# ---------------------------------------------------------------------------

REMOVED_COMPLETED = "job_completed"
REMOVED_IDLE = "idle"
REMOVED_ADMIN = "admin"
# Reasons of cleanup_decision that keep the data even for an administrator: the job needs it or may need it now.
IN_USE_REASONS = frozenset(("upload_in_progress", "local_build_unconfirmed", "job_active"))
ORPHAN_WALK_LIMIT = 200_000


class _RemovalRefused(Exception):
    """A folder on the way to the data is not what this module creates (symbolic link, file, odd name)."""


def _checked_storage_name(storage: str) -> str:
    if (not storage or storage != os.path.basename(storage) or storage in {".", ".."} or storage.startswith(".")
            or "\\" in storage or "\0" in storage):
        raise _RemovalRefused(f"invalid storage name {storage!r}")
    return storage


def _real_folder(root: Path, parts: tuple[str, ...]) -> Path | None:
    """root/parts when every level is a real folder, None when one is missing; a link or file is refused.

    Each level is checked with lstat, so a symbolic link never leads out of the root (Path.resolve in
    _inside would follow it and then judge the place it points to).
    """
    path = root
    for part in parts:
        path = path / part
        try:
            mode = os.lstat(path).st_mode
        except FileNotFoundError:
            return None
        if not stat.S_ISDIR(mode):
            raise _RemovalRefused(f"{path} is not a folder")
    if root not in Path(os.path.realpath(path)).parents:
        raise _RemovalRefused(f"{path} lies outside {root}")
    return path


def _storage_folders(storage: str) -> list[tuple[Path, tuple[str, ...]]]:
    """Where a job's accepted uploads can lie: (root that may not be left, folders below it down to <storage>)."""
    storage = _checked_storage_name(storage)
    places = [(Path(os.path.realpath(_jobs_dir())), (storage, "uploads", "inputs"))]
    base = owned_storage_base()
    if base is not None:
        places.insert(0, (Path(os.path.realpath(base)), (storage,)))
    return places


def _current_folders(storage: str, kinds: list[str]) -> list[tuple[Path, Path]]:
    """(<kind>/current folder, its root) of the kinds; raises _RemovalRefused before anything is removed."""
    found = []
    for root, parts in _storage_folders(storage):
        for kind in kinds:
            if kind not in KINDS:
                raise _RemovalRefused(f"unknown kind {kind!r}")
            folder = _real_folder(root, (*parts, kind, "current"))
            if folder is not None:
                found.append((folder, root))
    return found


def _remove_folders(folders: list[tuple[Path, Path]]) -> list[str]:
    """rmtree of checked folders (it removes a link inside as the link, not what it points to); returns errors."""
    errors = []
    for folder, _root in folders:
        try:
            shutil.rmtree(folder)
        except FileNotFoundError:
            pass
        except OSError as exc:
            errors.append(f"{folder}: {exc}")
        _prune_empty(folder.parent)
    return errors


def last_activity(job: dict[str, Any]) -> int:
    """Newest of: job change, upload accepted or attempted, upload lock heartbeat."""
    metadata = job.get("metadata") or {}
    times = [job.get("updated_at"), job.get("created_at")]
    for key in ("data_uploads", "data_upload_attempts"):
        records = metadata.get(key)
        for record in (records.values() if isinstance(records, dict) else ()):
            if isinstance(record, dict):
                times += [record.get("uploaded_at"), record.get("finished_at"), record.get("started_at")]
    lock = metadata.get("data_upload_in_progress")
    if isinstance(lock, dict):
        times += [lock.get("started_at"), lock.get("touched_at")]
    numbers = []
    for value in times:
        try:
            numbers.append(int(value))
        except (TypeError, ValueError):
            pass
    return max(numbers, default=0)


def cleanup_decision(job: dict[str, Any], now: int | None = None) -> tuple[bool, str]:
    """(delete now, why) of a job's accepted uploads. A status not named here keeps the data."""
    from server.core import now_ts
    from server.job_lifecycle import has_unconfirmed_local_build
    from server.job_state import remote_may_still_run
    now = now_ts() if now is None else now
    metadata = job.get("metadata") or {}
    job_id = str(job.get("id"))
    with _registry_lock:
        receiving = any(item.job_id == job_id for item in _in_flight.values())
    if metadata.get("data_upload_in_progress") or metadata.get("boundary_upload_in_progress") or receiving:
        return False, "upload_in_progress"
    if has_unconfirmed_local_build(metadata):
        return False, "local_build_unconfirmed"
    user_status = job.get("user_status")
    if user_status == "completed":
        return True, REMOVED_COMPLETED
    if user_status not in ("rejected", "boundary_confirmation_required"):
        return False, "job_active"  # waiting for approval, queued, running
    if user_status == "rejected" and remote_may_still_run(str(job.get("status") or ""), metadata):
        return False, "hpc_may_still_run"
    if now - last_activity(job) >= idle_seconds():
        return True, REMOVED_IDLE
    return False, "recently_active"


def _remove_job_uploads(job_id: str, decide) -> dict[str, Any]:
    """Drop the records of a job's accepted uploads and remove their folders when decide(job) says so.

    decide(job) gives (delete, reason). Under the job's lifecycle lock (a retry cannot start meanwhile) and
    guarded by the user status it was judged in, so a job confirmed in between keeps its data.
    """
    from server.core import now_ts, update_job_record
    from server.job_lifecycle import job_lifecycle_lock
    from server.jobs import get_job
    with job_lifecycle_lock(job_id) as acquired:
        if not acquired:
            return {"removed": [], "skipped": "job_busy"}
        job = get_job(job_id)
        delete, reason = decide(job)
        if not delete:
            return {"removed": [], "skipped": reason}
        if storage_problem() is not None:  # an unmounted storage is not "already deleted"
            return {"removed": [], "skipped": "storage_unavailable"}
        records = (job.get("metadata") or {}).get("data_uploads") or {}
        kinds = [kind for kind, record in records.items() if kind in KINDS and isinstance(record, dict)]
        if not kinds:
            return {"removed": [], "skipped": "nothing_stored"}
        try:
            folders = _current_folders(_storage_name(job), kinds)
        except _RemovalRefused as exc:
            sys.stderr.write(f"[data_upload_cleanup] {job_id}: {exc}; nothing removed\n")
            return {"removed": [], "skipped": "unsafe_location"}
        freed = sum(_record_bytes(records[kind]) for kind in kinds)
        now = now_ts()

        def drop(metadata: dict[str, Any]) -> None:
            if metadata.get("data_upload_in_progress") or metadata.get("boundary_upload_in_progress"):
                raise _error(HTTPStatus.CONFLICT, "upload_in_progress", "An upload of this job is being received or checked.")
            uploads = metadata.get("data_uploads") or {}
            removed = metadata.setdefault("data_uploads_removed", {})
            for kind in kinds:
                record = uploads.pop(kind, None)
                (metadata.get("data_upload_attempts") or {}).pop(kind, None)
                if isinstance(record, dict):
                    removed[kind] = {"file_name": record.get("file_name") or "", "stored_bytes": _record_bytes(record),
                                     "removed_at": now, "reason": reason}

        # touch=False: the removal itself is no activity, and updated_at drives the job retention.
        if not update_job_record(job_id, drop, where="AND user_status = ?", where_params=(job.get("user_status"),),
                                 touch=False):
            return {"removed": [], "skipped": "job_changed"}
        errors = _remove_folders(folders)
        for error in errors:
            sys.stderr.write(f"[data_upload_cleanup] {job_id}: {error}\n")
        return {"removed": kinds, "freed_bytes": freed, "errors": errors}


def _jobs_with_uploads() -> list[str]:
    from server.core import db
    with db() as conn:
        rows = conn.execute("SELECT id, metadata_json FROM jobs "
                            "WHERE json_extract(metadata_json, '$.data_uploads') IS NOT NULL").fetchall()
    return [str(row["id"]) for row in rows if json.loads(row["metadata_json"] or "{}").get("data_uploads")]


def sweep_uploads(now: int | None = None) -> dict[str, Any]:
    """Delete the accepted uploads whose job completed or stayed idle (cleanup loop)."""
    summary: dict[str, Any] = {"jobs": 0, "kinds": 0, "freed_bytes": 0, "errors": []}
    if storage_problem() is not None:
        summary["skipped"] = "storage_unavailable"
        return summary
    for job_id in _jobs_with_uploads():
        try:
            result = _remove_job_uploads(job_id, lambda job: cleanup_decision(job, now))
        except Exception as exc:  # noqa: BLE001 - one job must not stop the sweep (deleted meanwhile, upload started)
            summary["errors"].append(f"{job_id}: {exc}")
            continue
        if result.get("removed"):
            summary["jobs"] += 1
            summary["kinds"] += len(result["removed"])
            summary["freed_bytes"] += int(result.get("freed_bytes") or 0)
        summary["errors"] += [f"{job_id}: {error}" for error in result.get("errors") or []]
    return summary


def _tree_bytes(folder: Path) -> int:
    """Bytes below a folder without following links (at most ORPHAN_WALK_LIMIT entries: a network filesystem)."""
    total = seen = 0
    for path, _dirs, files in os.walk(folder, followlinks=False):
        for name in files:
            seen += 1
            if seen > ORPHAN_WALK_LIMIT:
                return total
            try:
                total += os.lstat(os.path.join(path, name)).st_size
            except OSError:
                pass
    return total


def _orphan_names() -> list[str]:
    """Folders of the marked upload storage that belong to no job (a job deleted while the storage was away)."""
    base = owned_storage_base()
    if base is None:
        return []
    known = set(_all_storages())
    with os.scandir(base) as entries:
        return sorted(entry.name for entry in entries if not entry.name.startswith(".")
                      and entry.is_dir(follow_symlinks=False) and entry.name not in known)


def admin_list(now: int | None = None) -> dict[str, Any]:
    """The administrator's view: stored uploads with size, owner, last activity and what the clean-up will do."""
    from server.jobs import get_job
    idle = idle_seconds()
    uploads = []
    for job_id in _jobs_with_uploads():
        try:
            job = get_job(job_id)
        except Exception:  # noqa: BLE001 - deleted meanwhile
            continue
        records = (job.get("metadata") or {}).get("data_uploads") or {}
        kinds = [{"kind": kind, "file_name": record.get("file_name") or "", "bytes": _record_bytes(record),
                  "status": record.get("status") or ""}
                 for kind, record in records.items() if kind in KINDS and isinstance(record, dict)]
        delete, why = cleanup_decision(job, now)
        active = last_activity(job)
        uploads.append({"job_id": job_id, "job_name": job.get("job_name"), "owner": job.get("user_email") or "",
                        "user_status": job.get("user_status"), "kinds": kinds, "bytes": sum(k["bytes"] for k in kinds),
                        "last_activity": active, "cleanup": "next_sweep" if delete else why,
                        "deletes_at": active + idle if why == "recently_active" else None,
                        "can_delete": why not in IN_USE_REASONS})
    uploads.sort(key=lambda item: (-item["bytes"], str(item["job_name"])))
    problem = storage_problem()
    orphans = []
    if problem is None:
        try:
            names = _orphan_names()
            base = owned_storage_base()
            orphans = [{"storage": name, "bytes": _tree_bytes(base / name)} for name in names]
        except OSError as exc:
            problem = str(exc)
    return {"uploads": uploads, "orphans": orphans, "idle_seconds": idle, "storage_problem": problem,
            "stored_bytes": sum(item["bytes"] for item in uploads), "site_limit_bytes": site_limit()}


def admin_delete_job_uploads(job_id: str) -> dict[str, Any]:
    """Administrator delete; refused while the job needs the data."""
    def decide(job: dict[str, Any]) -> tuple[bool, str]:
        why = cleanup_decision(job)[1]
        return (False, why) if why in IN_USE_REASONS else (True, REMOVED_ADMIN)

    result = _remove_job_uploads(job_id, decide)
    if not result.get("removed"):
        raise _error(HTTPStatus.CONFLICT, str(result.get("skipped") or "not_removed"),
                     "The uploaded data of this job cannot be deleted now.")
    return result


def admin_delete_orphan(storage: str) -> dict[str, Any]:
    """Administrator delete of a folder of the marked upload storage that belongs to no job."""
    base = owned_storage_base()
    if base is None:
        raise _error(HTTPStatus.CONFLICT, "storage_unavailable", "The upload storage is not available now.")
    root = Path(os.path.realpath(base))
    try:
        folder = _real_folder(root, (_checked_storage_name(str(storage or "")),))
    except _RemovalRefused:
        raise _error(HTTPStatus.BAD_REQUEST, "invalid_location", "Invalid upload folder.") from None
    if folder is None:
        raise _error(HTTPStatus.NOT_FOUND, "not_found", "This upload folder does not exist.")
    if folder.name in set(_all_storages()):
        raise _error(HTTPStatus.CONFLICT, "not_orphan", "This upload folder belongs to a job.")
    freed = _tree_bytes(folder)
    shutil.rmtree(folder)
    return {"removed": [folder.name], "freed_bytes": freed}

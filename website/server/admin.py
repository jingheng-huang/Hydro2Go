"""Administrator views, cleanup and retry actions."""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
from http import HTTPStatus
from pathlib import Path
from typing import Any
from server import data_paths
from services import hpc_service
from server import job_state
from server.job_lifecycle import job_lifecycle_lock, has_unconfirmed_local_build
from server.core import (
    ARTIFACT_TTL_SECONDS,
    AppError,
    DATA_DIR,
    HARD_GRID_LIMIT,
    JOBS_DIR,
    JOB_RECORD_TTL_SECONDS,
    PENDING_UPLOAD_DIR,
    PUBLIC_PREVIEW_DIR,
    RESULTS_DIR,
    ROOT,
    db,
    env_int,
    job_storage_name,
    now_ts,
    update_job_record,
)
from server.jobs import (
    calibration_run_target_for_job,
    get_job,
    job_artifact_candidates,
    list_jobs,
    notify_admin_approval_needed,
    queue_remote_job_cleanup,
    remove_job_artifacts,
    remove_path_inside_base,
)
from server.workers import (
    _can_resume_existing_hpc_monitor,
    _resume_existing_hpc_monitor,
    execution_queue_record,
    confirm_job_build_stopped,
    UNCONFIRMED_ORPHAN_BUILD,
    notify_boundary_ready,
    queue_boundary,
    queue_execution,
)


def cleanup_pycache_dirs(root: Path) -> int:
    removed = 0
    if not root.is_dir():
        return removed
    for path in sorted(root.rglob("__pycache__"), key=lambda item: len(item.parts), reverse=True):
        try:
            if remove_path_inside_base(path, root):
                removed += 1
        except OSError:
            continue
    return removed


# Files younger than this are never treated as orphans: a job created while the
# sweep runs may not be in the job list the sweep read.
ORPHAN_GRACE_SECONDS = 60 * 60
TERMINAL_USER_STATUSES = {"completed", "rejected"}


def _recently_modified(path: Path, grace_seconds: int = ORPHAN_GRACE_SECONDS) -> bool:
    try:
        return time.time() - path.stat().st_mtime < grace_seconds
    except OSError:
        return True


def remove_orphan_children(base: Path, keep: set[Path], keep_prefixes: tuple[str, ...] = ()) -> int:
    removed = 0
    if not base.is_dir():
        return removed
    keep_resolved = {path.resolve() for path in keep}
    for child in sorted(base.iterdir()):
        try:
            resolved = child.resolve()
        except OSError:
            continue
        if (any(resolved == kept or resolved in kept.parents or kept in resolved.parents
                for kept in keep_resolved)
                or (keep_prefixes and child.name.startswith(keep_prefixes))):
            continue
        if _recently_modified(child):
            continue
        if remove_path_inside_base(resolved, base):
            removed += 1
    return removed


def job_is_resumable(job: dict[str, Any]) -> bool:
    """An hpc_failed job whose Slurm jobs may still be alive can be resumed; keep it intact."""
    return _can_resume_existing_hpc_monitor(job)


def _mark_local_files_removed(job_id: str, reason: str) -> None:
    def record(metadata: dict[str, Any]) -> None:
        cleanup = metadata.get("artifact_cleanup") or {}
        cleanup.update({"local_completed_at": now_ts(), "reason": reason})
        metadata["artifact_cleanup"] = cleanup

    # updated_at is left alone: it drives the record retention period.
    update_job_record(job_id, record, touch=False, result_zip_path=None,
                      public_preview_url="", public_preview_path="")


def admin_cleanup_generated_files(scope: str = "expired") -> dict[str, Any]:
    """Remove generated files of finished jobs, then orphan files and caches.

    ``scope="expired"`` only touches jobs whose download period has passed, ``"all"`` every
    finished job. Records stay until their retention ends; active and resumable jobs are skipped."""
    if scope not in {"expired", "all"}:
        raise AppError(HTTPStatus.BAD_REQUEST, "scope must be expired or all.")
    record_cutoff = now_ts() - JOB_RECORD_TTL_SECONDS
    artifact_cutoff = now_ts() - ARTIFACT_TTL_SECONDS
    deleted: list[dict[str, Any]] = []
    cleaned: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    removed_path_count = 0

    for job in list_jobs():
        with job_lifecycle_lock(str(job['id'])) as acquired:
            if not acquired:
                skipped.append({'job_id': job['id'], 'job_name': job['job_name'], 'reason': 'job_busy'})
                continue
            job = get_job(str(job['id']))
            reason = ""
            if job.get("user_status") not in TERMINAL_USER_STATUSES:
                reason = str(job.get("user_status") or "")
            elif job_is_resumable(job):
                reason = "resumable_hpc_job"
            elif has_unconfirmed_local_build(job.get('metadata') or {}):
                reason = "unconfirmed_local_build"
            elif scope == "expired" and int(job.get("updated_at") or 0) >= artifact_cutoff:
                reason = "within_retention"
            if reason:
                skipped.append({"job_id": job["id"], "job_name": job["job_name"], "reason": reason})
                continue
            removed_paths = remove_job_artifacts(job, include_remote=False)
            removed_path_count += len(removed_paths)
            if int(job.get("updated_at") or 0) < record_cutoff:
                with db() as conn:
                    conn.execute(
                        "DELETE FROM jobs WHERE id = ? AND user_status IN ('completed', 'rejected')",
                        (job["id"],),
                    )
                deleted.append({"job_id": job["id"], "job_name": job["job_name"], "removed_paths": removed_paths})
            else:
                _mark_local_files_removed(job["id"], "Generated files were removed by the administrator.")
                cleaned.append({"job_id": job["id"], "job_name": job["job_name"], "removed_paths": removed_paths})

    # Orphan sweeps re-read the job list right before each directory so a job
    # created meanwhile is kept; very recent entries are skipped as well.
    def remaining_jobs() -> list[dict[str, Any]]:
        return list_jobs()

    def job_prefixes(jobs: list[dict[str, Any]]) -> tuple[str, ...]:
        return tuple(sorted({job_storage_name(job) for job in jobs}))

    jobs_now = remaining_jobs()
    # A recorded job folder outside the storage name is not an orphan either.
    orphan_job_dirs = remove_orphan_children(
        JOBS_DIR,
        {path for job in jobs_now for path, base in job_artifact_candidates(job) if base == JOBS_DIR},
    )
    jobs_now = remaining_jobs()
    orphan_pending_dirs = remove_orphan_children(
        PENDING_UPLOAD_DIR, {PENDING_UPLOAD_DIR / str(job["id"]) for job in jobs_now})
    jobs_now = remaining_jobs()
    orphan_previews = remove_orphan_children(
        PUBLIC_PREVIEW_DIR,
        {path for job in jobs_now for path, base in job_artifact_candidates(job) if base == PUBLIC_PREVIEW_DIR},
    )
    jobs_now = remaining_jobs()
    has_processing_jobs = any(job.get("user_status") == "processing" for job in jobs_now)
    orphan_results = 0 if has_processing_jobs else remove_orphan_children(
        RESULTS_DIR,
        {Path(str(job["result_zip_path"])) for job in jobs_now if job.get("result_zip_path")},
        keep_prefixes=job_prefixes(jobs_now),
    )
    pycache_dirs = cleanup_pycache_dirs(ROOT)
    invalidate_size_cache()

    with db() as conn:
        deleted_verification_codes = conn.execute(
            "DELETE FROM verification_codes WHERE expires_at < ? OR used_at IS NOT NULL",
            (now_ts(),),
        ).rowcount
        deleted_sessions = conn.execute(
            "DELETE FROM sessions WHERE expires_at < ?",
            (now_ts(),),
        ).rowcount

    return {
        "scope": scope,
        "artifact_ttl_seconds": ARTIFACT_TTL_SECONDS,
        "deleted": deleted,
        "cleaned": cleaned,
        "skipped": skipped,
        "deleted_count": len(deleted),
        "cleaned_count": len(cleaned),
        "finished_count": len(deleted) + len(cleaned),
        "skipped_count": len(skipped),
        "removed_path_count": removed_path_count,
        "orphan_job_dirs": orphan_job_dirs,
        "orphan_pending_dirs": orphan_pending_dirs,
        "orphan_previews": orphan_previews,
        "orphan_results": orphan_results,
        "orphan_results_skipped": has_processing_jobs,
        "pycache_dirs": pycache_dirs,
        "deleted_verification_codes": deleted_verification_codes,
        "deleted_sessions": deleted_sessions,
    }


CACHE_TARGETS = ("glacier_vector", "numba", "modis", "boundary")
# MODIS pixel counts are expensive to fetch again from Earth Engine and the boundary
# cache has no age limit: both are only cleared when the request names them.
DEFAULT_CACHE_TARGETS = ("glacier_vector", "numba")


def cache_dirs() -> dict[str, Path | None]:
    """{target: folder} of the caches the admin can clear; None when not configured."""
    return {
        "glacier_vector": data_paths.glacier_vector_cache_dir(),
        "numba": data_paths.numba_cache_dir(),
        "modis": data_paths.modis_pixel_cache_dir(),
        "boundary": data_paths.boundary_cache_dir(),
    }


def _protected_dirs() -> list[Path]:
    return [Path(path).expanduser().resolve() for path in (DATA_DIR, ROOT, data_paths.REPO_ROOT, Path.home())]


def checked_clear_target(path: Path | None, label: str) -> Path:
    """``path`` resolved, when it is an existing folder whose children may be removed.

    Refused: a missing folder, a filesystem root, the data dir, the website or
    repository root, the home dir, and any folder that contains one of them.
    """
    if path is None:
        raise AppError(HTTPStatus.NOT_FOUND, f"The {label} folder is not configured.")
    target = Path(path).expanduser().resolve()
    if not target.is_dir():
        raise AppError(HTTPStatus.NOT_FOUND, f"The {label} folder {target} does not exist.")
    if target == Path(target.anchor) or any(target == kept or target in kept.parents for kept in _protected_dirs()):
        raise AppError(HTTPStatus.BAD_REQUEST, f"Refusing to clear {target}: it is not a dedicated {label} folder.")
    return target


def clear_children(base: Path) -> dict[str, Any]:
    """Remove every child of ``base``; the folder itself is kept."""
    removed = failed = freed = 0
    for child in sorted(base.iterdir()):
        try:
            if child.is_symlink():  # the link only, never what it points to
                child.unlink()
                removed += 1
                continue
            size = directory_size(child)
            if remove_path_inside_base(child, base):
                removed += 1
                freed += size
        except OSError:
            failed += 1
    return {"path": str(base), "removed_count": removed, "failed_count": failed, "freed_bytes": freed}


def _cache_readers() -> list[str]:
    """Ids of jobs that may be reading the caches right now."""
    return [str(job["id"]) for job in list_jobs()
            if job.get("user_status") == "processing" or job.get("status") == "boundary_generating"]


def admin_cleanup_caches(targets: Any = None) -> dict[str, Any]:
    """Empty the selected cache folders (default: glacier vectors and numba); refused while jobs run."""
    if targets is None:
        targets = list(DEFAULT_CACHE_TARGETS)
    if not isinstance(targets, list) or not targets or not all(isinstance(item, str) for item in targets):
        raise AppError(HTTPStatus.BAD_REQUEST, "targets must be a list of cache names.")
    names = list(dict.fromkeys(item.strip().lower() for item in targets))
    unknown = [name for name in names if name not in CACHE_TARGETS]
    if unknown:
        raise AppError(HTTPStatus.BAD_REQUEST, f"Unknown cache target(s): {', '.join(unknown)}. "
                       f"Allowed: {', '.join(CACHE_TARGETS)}.")
    busy = _cache_readers()
    if busy:
        raise AppError(HTTPStatus.CONFLICT, "Caches cannot be cleared while jobs are running.",
                       {"running_job_ids": busy})
    folders = cache_dirs()
    checked: dict[str, Path] = {}
    skipped: list[dict[str, str]] = []
    for name in names:  # check every target before anything is removed
        path = folders.get(name)
        if path is None or not Path(path).exists():
            skipped.append({"target": name, "path": str(path or ""),
                            "reason": "not_configured" if path is None else "missing"})
            continue
        checked[name] = checked_clear_target(path, f"{name} cache")
    cleared = {name: clear_children(path) for name, path in checked.items()}
    invalidate_size_cache()
    return {
        "targets": names,
        "cleared": cleared,
        "skipped": skipped,
        "removed_count": sum(item["removed_count"] for item in cleared.values()),
        "freed_bytes": sum(item["freed_bytes"] for item in cleared.values()),
    }


SIZE_CACHE_SECONDS = max(0, env_int("HYDRO2GO_ADMIN_SIZE_CACHE_SECONDS", 300))
_SIZE_CACHE: dict[str, tuple[float, int]] = {}
_SIZE_CACHE_LOCK = threading.Lock()


def invalidate_size_cache() -> None:
    with _SIZE_CACHE_LOCK:
        _SIZE_CACHE.clear()
        _BOUNDARY_STATS.clear()


def cached_directory_size(path: Path) -> int:
    """directory_size() cached for SIZE_CACHE_SECONDS; the overview is polled often."""
    key = str(path)
    now = time.monotonic()
    with _SIZE_CACHE_LOCK:
        cached = _SIZE_CACHE.get(key)
        if cached and now - cached[0] < SIZE_CACHE_SECONDS:
            return cached[1]
    size = directory_size(path)
    with _SIZE_CACHE_LOCK:
        _SIZE_CACHE[key] = (now, size)
        if len(_SIZE_CACHE) > 5000:  # bound memory; entries are cheap to recompute
            _SIZE_CACHE.clear()
    return size


_BOUNDARY_STATS: dict[str, tuple[float, dict[str, Any]]] = {}


def boundary_cache_statistics() -> dict[str, Any]:
    """Boundary cache entries per level, cached like the folder sizes."""
    path = data_paths.boundary_cache_dir()
    key = str(path)
    now = time.monotonic()
    with _SIZE_CACHE_LOCK:
        cached = _BOUNDARY_STATS.get(key)
        if cached and now - cached[0] < SIZE_CACHE_SECONDS:
            return cached[1]
    try:
        from src.funcs import boundary_cache
        stats = boundary_cache.statistics(path)
    except Exception as exc:  # the overview must not fail on a damaged cache folder
        stats = {"error": f"{type(exc).__name__}: {exc}"}
    with _SIZE_CACHE_LOCK:
        _BOUNDARY_STATS[key] = (now, stats)
    return stats


def directory_size(path: Path) -> int:
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    if not path.is_dir():
        return 0
    total = 0
    for root, _, files in os.walk(path):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                continue
    return total


def _existing_parent(path: Path) -> Path:
    """``path`` or its nearest existing ancestor (the data directory may not exist yet)."""
    candidate = Path(path)
    while not candidate.exists() and candidate.parent != candidate:
        candidate = candidate.parent
    return candidate


def admin_overview() -> dict[str, Any]:
    jobs = list_jobs()
    counts = {
        "waiting_approval": 0,
        "queued": 0,
        "running": 0,
        "completed": 0,
        "failed": 0,
    }
    queued_statuses = {"boundary_queued", "execution_queued"}
    running_statuses = {"boundary_generating", "processing", "hpc_monitoring", "hpc_finalizing"}
    user_usage: dict[str, dict[str, Any]] = {}
    for job in jobs:
        if job["user_status"] == "waiting_admin_approval":
            counts["waiting_approval"] += 1
        elif job["status"] in queued_statuses:
            counts["queued"] += 1
        elif job["status"] in running_statuses and job["user_status"] == "processing":
            counts["running"] += 1
        elif job["user_status"] == "completed":
            counts["completed"] += 1
        elif job["user_status"] == "rejected":
            counts["failed"] += 1

        email = str(job.get("user_email") or "unknown")
        usage = user_usage.setdefault(email, {"email": email, "jobs": 0, "active_jobs": 0, "bytes": 0})
        usage["jobs"] += 1
        if job["user_status"] in {"boundary_confirmation_required", "waiting_admin_approval", "processing"}:
            usage["active_jobs"] += 1
        usage["bytes"] += cached_directory_size(JOBS_DIR / job_storage_name(job))
        if job.get("result_zip_path"):
            usage["bytes"] += cached_directory_size(Path(str(job["result_zip_path"])))

    disk = shutil.disk_usage(_existing_parent(DATA_DIR))
    caches = cache_dirs()
    boundary_stats = boundary_cache_statistics()
    return {
        "counts": counts,
        "queues": {
            "boundary": sum(1 for job in jobs if job["status"] == "boundary_queued"),
            "execution": sum(1 for job in jobs if job["status"] == "execution_queued"),
            "hpc_monitoring": sum(1 for job in jobs if job["status"] in {"hpc_monitoring", "hpc_finalizing"}),
        },
        "disk": {
            "total": disk.total,
            "used": disk.used,
            "free": disk.free,
            "runtime_bytes": cached_directory_size(DATA_DIR),
            "jobs_bytes": cached_directory_size(JOBS_DIR),
            "results_bytes": cached_directory_size(RESULTS_DIR),
            "previews_bytes": cached_directory_size(PUBLIC_PREVIEW_DIR),
            "glacier_cache_bytes": cached_directory_size(caches["glacier_vector"]) if caches["glacier_vector"] else 0,
            "numba_cache_bytes": cached_directory_size(caches["numba"]) if caches["numba"] else 0,
            "modis_cache_bytes": cached_directory_size(caches["modis"]) if caches["modis"] else 0,
            "boundary_cache_bytes": cached_directory_size(caches["boundary"]),
            "boundary_cache_entries": sum(int((boundary_stats.get(kind) or {}).get("entries", 0))
                                          for kind in ("exact", "outlet")),
            "boundary_cache": boundary_stats,
            "glacier_cache_dir": str(caches["glacier_vector"] or ""),
            "numba_cache_dir": str(caches["numba"] or ""),
            "modis_cache_dir": str(caches["modis"] or ""),
            "boundary_cache_dir": str(caches["boundary"]),
            "sizes_cache_seconds": SIZE_CACHE_SECONDS,
        },
        "retention": {
            "artifact_seconds": ARTIFACT_TTL_SECONDS,
            "record_seconds": JOB_RECORD_TTL_SECONDS,
            "remote_cleanup_enabled": os.environ.get("HYDRO2GO_REMOTE_CLEANUP_ENABLED", "false").strip().lower()
            in {"1", "true", "yes", "on"},
        },
        "users": sorted(user_usage.values(), key=lambda item: (-int(item["bytes"]), str(item["email"]))),
        "generated_at": now_ts(),
    }


def read_log_tail(path: Path, max_bytes: int = 20_000) -> str:
    if not path.is_file():
        return ""
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - max_bytes))
            return handle.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def preprocess_summary_warnings(job_dir: Path, limit: int = 200) -> list[str] | None:
    """WARNING lines the preprocessing run recorded in
    Runmodel/input/preprocess_summary.json; None when the job has no summary."""
    summary_path = job_dir / "Runmodel" / "input" / "preprocess_summary.json"
    if not summary_path.is_file():
        return None
    try:
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    warnings = summary.get("warnings") if isinstance(summary, dict) else None
    if not isinstance(warnings, list):
        return []
    return [" ".join(str(item).split()) for item in warnings if str(item).strip()][:limit]


def admin_job_details(job_id: str) -> dict[str, Any]:
    job = get_job(job_id)
    job_dir = JOBS_DIR / job_storage_name(job)
    logs = {
        "preprocess": read_log_tail(job_dir / "logs" / "preprocess.log"),
        "hpc": read_log_tail(job_dir / "logs" / "hpc_submission.log"),
        "boundary": read_log_tail(job_dir / "logs" / "boundary.log"),
    }
    warnings = preprocess_summary_warnings(job_dir)
    return {"job": job, "logs": logs, "local_bytes": directory_size(job_dir),
            "preprocess_warnings": warnings or [], "preprocess_summary_available": warnings is not None}


def normalize_admin_job_ids(job_ids: Any) -> list[str]:
    if not isinstance(job_ids, list):
        raise AppError(HTTPStatus.BAD_REQUEST, "No job records were selected.")
    normalized = list(dict.fromkeys(str(job_id).strip() for job_id in job_ids if str(job_id).strip()))
    if not normalized:
        raise AppError(HTTPStatus.BAD_REQUEST, "No job records were selected.")
    return normalized


def cleanup_admin_local_files(job_ids: Any) -> dict[str, Any]:
    cleaned: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for job_id in normalize_admin_job_ids(job_ids):
        with job_lifecycle_lock(job_id) as acquired:
            if not acquired:
                skipped.append({'job_id': job_id, 'reason': 'This job is being cleaned or retried.'})
                continue
            job = get_job(job_id)
            if (job["user_status"] in {"processing", "waiting_admin_approval", "boundary_confirmation_required"}
                    or has_unconfirmed_local_build(job.get('metadata') or {})):
                skipped.append({"job_id": job_id, "reason": "Active jobs cannot be cleaned."})
                continue
            removed_paths = remove_job_artifacts(job, include_remote=False)
            _mark_local_files_removed(job_id, "Generated files were removed by the administrator before download.")
            cleaned.append({"job_id": job_id, "removed_paths": removed_paths})
    if cleaned:
        invalidate_size_cache()
    return {"cleaned": cleaned, "skipped": skipped, "cleaned_count": len(cleaned), "skipped_count": len(skipped)}


def cleanup_admin_remote_files(job_ids: Any) -> dict[str, Any]:
    queued: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []
    normalized_ids = normalize_admin_job_ids(job_ids)
    if not hpc_service.remote_control_configured():
        return {
            "queued": queued,
            "skipped": [
                {"job_id": job_id, "reason": "HPC SSH target is not configured."}
                for job_id in normalized_ids
            ],
            "queued_count": 0,
            "skipped_count": len(normalized_ids),
        }
    for job_id in normalized_ids:
        job = get_job(job_id)
        if job["user_status"] in {"processing", "waiting_admin_approval", "boundary_confirmation_required"}:
            skipped.append({"job_id": job_id, "reason": "Active HPC jobs cannot be removed."})
            continue
        remote_dir = queue_remote_job_cleanup(job, "remove")
        if not remote_dir:
            skipped.append({"job_id": job_id, "reason": "No safe remote project directory was found."})
            continue
        queued.append({"job_id": job_id, "remote_project_dir": remote_dir})
    return {"queued": queued, "skipped": skipped, "queued_count": len(queued), "skipped_count": len(skipped)}


def retry_admin_job(job_id: str) -> dict[str, Any]:
    with job_lifecycle_lock(job_id) as acquired:
        if not acquired:
            raise AppError(HTTPStatus.CONFLICT, "This job is being cleaned or retried. Try again later.")
        return _retry_admin_job_locked(job_id)


def _retry_admin_job_locked(job_id: str) -> dict[str, Any]:
    job = get_job(job_id)
    if job["user_status"] != "rejected":
        raise AppError(HTTPStatus.CONFLICT, "Only failed or rejected jobs can be retried.")
    metadata = job["metadata"]
    if any((metadata.get('artifact_cleanup') or {}).get(key) for key in ('local_started_at', 'local_completed_at')):
        raise AppError(HTTPStatus.CONFLICT, "This job's inputs have been cleaned. Create a new job to run it again.")
    declared_job_dir = (metadata.get('paths') or {}).get('job_dir')
    if declared_job_dir and not Path(str(declared_job_dir)).is_dir():
        raise AppError(HTTPStatus.CONFLICT, "This job's input directory is missing. Create a new job to run it again.")
    build_stop = confirm_job_build_stopped(job)
    if build_stop in UNCONFIRMED_ORPHAN_BUILD:
        raise AppError(HTTPStatus.CONFLICT,
                       "The previous local build could not be confirmed stopped. Retry is blocked until it ends.")
    # Stopping a tree can take time; refresh the metadata before reusing it.
    job = get_job(job_id)
    metadata = job['metadata']
    attempts = metadata.get("retry_history")
    if not isinstance(attempts, list):
        attempts = []
    attempts.append({
        "retried_at": now_ts(),
        "previous_status": job["status"],
        "preprocess_error": metadata.get("preprocess_error"),
        "hpc_error": metadata.get("hpc_error"),
        "worker_error": metadata.get("worker_error"),
        "hpc": metadata.get("hpc"),
    })
    metadata["retry_history"] = attempts[-10:]
    if _can_resume_existing_hpc_monitor(job):
        return _resume_existing_hpc_monitor(job, metadata)
    retry_history = metadata["retry_history"]

    job_dir = JOBS_DIR / job_storage_name(job)
    preprocess = metadata.get("preprocess") or {}
    runmodel_dir = str(preprocess.get("runmodel_dir") or "").strip()
    reuse_preprocess = (
        job.get("enable_auto_calibration")
        and calibration_run_target_for_job(job) == "hpc"
        and preprocess.get("returncode") == 0
        and bool(runmodel_dir)
        and Path(runmodel_dir).is_dir()
        and (job_dir / "Runmodel" / "Run_calibration").is_dir()
    )
    boundary_dir = job_dir / "boundary"
    has_boundary = boundary_dir.is_dir() and any(boundary_dir.glob("*.geojson"))
    previous_status = str(job.get("status") or "")
    # A boundary that failed, timed out or was interrupted is generated again.
    if previous_status in {"boundary_failed", "draft_expired"} or (metadata.get("boundary_error") and not has_boundary):
        has_boundary = False
    action, next_status, next_user_status = _retry_target(job, has_boundary)
    if not reuse_preprocess and action in {"execution_queued", "waiting_admin_approval"}:
        # Back at the boundary confirmation the owner can upload again; a direct build cannot.
        from services import user_data_upload
        if user_data_upload.upload_problems(job):
            raise AppError(HTTPStatus.CONFLICT, "This job's uploaded input data is gone. Create a new job to run it again.",
                           {"reason": "data_upload_missing"})
    if job_state.remote_may_still_run(str(job.get("status") or ""), metadata) \
            and not hpc_service.cancel_remote_project(job):
        raise AppError(
            HTTPStatus.CONFLICT,
            "Slurm jobs of this job may still be running on the HPC and could not be stopped. Try again later.",
        )
    if reuse_preprocess:
        hpc_service.remove_remote_project(job)
    else:
        for path in (
            job_dir / "Runmodel",
            job_dir / "observations",
            job_dir / "config",
            job_dir / "logs",
        ):
            remove_path_inside_base(path, job_dir)

    mode = "auto_calibration" if job.get("enable_auto_calibration") else "preprocess"
    queue_record = execution_queue_record(mode)
    warning: dict[str, Any] | None = None
    if action == "boundary_confirmation_required" and previous_status == "resource_limited":
        limit = metadata.get("resource_limit") or {}
        warning = {
            "type": "resource_limit_override",
            "message": (
                "The administrator retried this job although it was rejected by a resource limit "
                f"({limit.get('message') or 'resource limit'}). Estimated grid cells: "
                f"{int(job.get('estimated_grid_cells') or 0):,} (hard limit {int(limit.get('hard_grid_limit') or HARD_GRID_LIMIT):,})."
            ),
        }

    def record(fresh: dict[str, Any]) -> None:
        fresh["retry_history"] = retry_history
        fresh["execution"] = fresh.get("execution") or {}
        fresh["execution"].pop("hpc_submission_started_at", None)
        if reuse_preprocess:
            fresh["execution"]["reuse_preprocess"] = True
        else:
            fresh.pop("preprocess", None)
        fresh.pop("hpc", None)
        # A retried job gets a new completion/failure notice.
        for key in ("preprocess_error", "hpc_error", "worker_error", "boundary_error", "cancel",
                    "reject_reason", "draft_expired", "notifications"):
            fresh.pop(key, None)
        if action == "boundary_confirmation_required":
            fresh.pop("resource_limit", None)
        fresh["retry_action"] = {"action": action, "retried_at": now_ts()}
        if warning:
            warnings = fresh.get("admin_review_warnings") or []
            warnings.append({"created_at": now_ts(), **warning})
            fresh["admin_review_warnings"] = warnings
        if action == "execution_queued":
            queue_record(fresh)
        elif action == "boundary_queued":
            fresh["boundary"] = fresh.get("boundary") or {}
            fresh["boundary"]["queued_at"] = now_ts()

    # One write puts the job straight into its queue state, so a restart right
    # after it is picked up by the normal startup re-queueing.
    if not update_job_record(job_id, record, where="AND user_status = 'rejected'",
                             status=next_status, user_status=next_user_status, result_zip_path=None):
        raise AppError(HTTPStatus.CONFLICT, "Only failed or rejected jobs can be retried.")
    if action == "execution_queued":
        queue_execution(job_id)
    elif action == "boundary_queued":
        queue_boundary(job_id)
    elif action == "waiting_admin_approval":
        notify_admin_approval_needed(job_id)
    elif action == "boundary_confirmation_required":
        # The owner has to confirm the boundary again: tell them (the earlier
        # notice record was cleared with the other notifications above).
        notify_boundary_ready(job_id)
    return get_job(job_id)


def _user_confirmed_boundary(metadata: dict[str, Any]) -> bool:
    """Whether the owner confirmed the generated boundary (jobs before the
    confirmed_at stamp count as confirmed once they were queued or approved)."""
    boundary = metadata.get("boundary") or {}
    if boundary.get("confirmed_at"):
        return True
    execution = metadata.get("execution") or {}
    if execution.get("queued_at") or execution.get("started_at"):
        return True
    return bool((metadata.get("preprocess") or {}).get("queued_at") or metadata.get("smart_tune_policy"))


def _retry_target(job: dict[str, Any], has_boundary: bool) -> tuple[str, str, str]:
    """(retry_action, status, user_status) of an administrator retry; no step of the workflow is skipped."""
    metadata = job.get("metadata") or {}
    if not has_boundary:
        return "boundary_queued", "boundary_queued", "processing"
    if str(job.get("status") or "") == "resource_limited" or not _user_confirmed_boundary(metadata):
        return "boundary_confirmation_required", "waiting_boundary_confirmation", "boundary_confirmation_required"
    if job.get("enable_auto_calibration") and calibration_run_target_for_job(job) == "hpc" \
            and not isinstance(metadata.get("smart_tune_policy"), dict):
        return "waiting_admin_approval", "waiting_admin_approval", "waiting_admin_approval"
    return "execution_queued", "execution_queued", "processing"


def delete_admin_job_records(job_ids: list[str]) -> dict[str, Any]:
    deleted: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    normalized_ids = [str(job_id).strip() for job_id in job_ids if str(job_id).strip()]
    if not normalized_ids:
        raise AppError(HTTPStatus.BAD_REQUEST, "No job records were selected.")
    for job_id in dict.fromkeys(normalized_ids):
        try:
            with job_lifecycle_lock(job_id) as acquired:
                if not acquired:
                    raise AppError(HTTPStatus.CONFLICT, 'This job is being cleaned or retried.')
                job = get_job(job_id)
                if job["user_status"] in {
                    "processing",
                    "waiting_admin_approval",
                    "boundary_confirmation_required",
                } or has_unconfirmed_local_build(job.get('metadata') or {}):
                    skipped.append({"job_id": job_id, "reason": "Active job records cannot be deleted."})
                    continue
                # Like the per-user delete: local files, result packages, previews
                # and the safely identified HPC project directory go with the record.
                removed_paths = remove_job_artifacts(job, include_remote=True)
                with db() as conn:
                    conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
                deleted.append({"job_id": job_id, "job_name": job["job_name"], "removed_paths": removed_paths})
        except AppError as exc:
            skipped.append({"job_id": job_id, "reason": exc.message})
    if deleted:
        invalidate_size_cache()
    return {"deleted": deleted, "skipped": skipped, "deleted_count": len(deleted), "skipped_count": len(skipped)}

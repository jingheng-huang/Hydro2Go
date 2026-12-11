"""Background workers: boundary delineation, model build, HPC monitoring and cleanup."""

from __future__ import annotations

import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from http import HTTPStatus
from pathlib import Path
from typing import Any
from services import boundary_service
from services import hpc_service
from server import job_state
from services import preprocess_service
from server import process_control
from server.core import (
    ACTIVE_LIMITER,
    ADMIN_EMAIL,
    AUTO_CAL_GRID_LIMIT,
    AppError,
    BOUNDARY_DRAFT_TTL_SECONDS,
    BOUNDARY_LIMITER,
    BOUNDARY_QUEUE,
    BOUNDARY_TIMEOUT_SECONDS,
    BOUNDARY_WORKER_LOCK,
    BOUNDARY_WORKER_STARTED,
    CLEANUP_INTERVAL_SECONDS,
    CLEANUP_LOCK,
    CLEANUP_STARTED,
    DATA_DIR,
    HPC_MONITOR_ACTIVE,
    HPC_MONITOR_INTERVAL_SECONDS,
    HPC_MONITOR_LOCK,
    HPC_MONITOR_MAX_WORKERS,
    HPC_MONITOR_THREAD,
    JOBS_DIR,
    JOB_LIMITER,
    JOB_QUEUE,
    MIN_GRID_CELLS,
    PUBLIC_PREVIEW_DIR,
    RESULTS_DIR,
    ROOT,
    WORKER_LOCK,
    WORKER_STARTED,
    WORKER_THREAD_CAP,
    auto_cal_grid_warning_message,
    db,
    grid_limit_for,
    hard_grid_limit_message,
    job_storage_name,
    now_ts,
    suggested_model_resolution,
    update_job_record,
    worker_limits,
)
from server.notifications import notify_admin_hpc_unreachable, notify_boundary_ready, retry_failed_notifications
from server.jobs import (
    add_admin_review_warning,
    boundary_queue_position,
    complete_boundary_generation,
    get_job,
    is_hpc_auto_calibration,
    is_local_auto_calibration,
    job_input_from_row,
    mark_boundary_failed,
    move_pending_runoff_upload,
    notify_job_finished,
    reject_resource_limited_job,
    update_job_status,
)


def _can_resume_existing_hpc_monitor(job: dict[str, Any]) -> bool:
    if job.get("status") != "hpc_failed":
        return False
    metadata = job.get("metadata") or {}
    hpc = metadata.get("hpc") or {}
    job_ids = [str(hpc.get(key) or "").strip() for key in ("manager_job_id", "agent_array_job_id")]
    if not all(value and re.fullmatch(r"[0-9_.-]+", value) for value in job_ids):
        return False
    error = metadata.get("hpc_error") or {}
    # The monitoring limit cancelled the Slurm jobs: nothing is left to monitor.
    if error.get("cancel_confirmed"):
        return False
    if error.get("transient") is True:
        return True
    message = str(error.get("message") or "").lower()
    return any(
        marker in message
        for marker in (
            "timed out after",
            "status query timed out",
            "status query was interrupted",
            "could not connect",
            "connection timed out",
            "connection reset",
            "network is unreachable",
            "no route to host",
        )
    )


def _resume_existing_hpc_monitor(job: dict[str, Any], metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    """Put an hpc_failed job with live Slurm IDs back into monitoring.

    ``metadata`` may carry keys the caller added (e.g. retry_history); they are
    merged into the freshly read metadata.
    """
    extra = dict(metadata or {})

    def record(fresh: dict[str, Any]) -> None:
        for key in ("retry_history",):
            if key in extra:
                fresh[key] = extra[key]
        hpc = fresh.get("hpc") or {}
        monitor = hpc.get("monitor") or {}
        monitor.update({
            "state": "reconnecting",
            "terminal": False,
            "successful": False,
            "last_checked_at": now_ts(),
            "error": "Previous HPC status timeout cleared. Monitoring will retry automatically.",
            "consecutive_errors": 0,
        })
        monitor.pop("first_error_at", None)  # the unreachable period starts afresh
        hpc["monitor"] = monitor
        hpc["monitor_resumed_at"] = now_ts()
        fresh["hpc"] = hpc
        recoveries = fresh.get("hpc_monitor_recovery_history")
        if not isinstance(recoveries, list):
            recoveries = []
        recoveries.append({
            "resumed_at": now_ts(),
            "previous_status": job.get("status"),
            "previous_error": fresh.get("hpc_error"),
            "manager_job_id": hpc.get("manager_job_id"),
            "agent_array_job_id": hpc.get("agent_array_job_id"),
        })
        fresh["hpc_monitor_recovery_history"] = recoveries[-10:]
        fresh.pop("hpc_error", None)
        # Monitoring runs again: a later unreachable period (and a later final
        # hpc_failed) is a new event, so the administrator and the owner are
        # told again instead of the earlier notice counting as "already sent".
        notices = fresh.get("notifications")
        if isinstance(notices, dict):
            notices.pop("admin_hpc_unreachable", None)
            notices.pop("hpc_failed", None)

    update_job_record(
        job["id"], record, where="AND status = 'hpc_failed'",
        status="hpc_monitoring", user_status="processing", result_zip_path=None,
    )
    ensure_hpc_monitor_started()
    return get_job(job["id"])


def resume_transient_hpc_monitor_failures() -> int:
    with db() as conn:
        rows = conn.execute(
            "SELECT id FROM jobs WHERE status = 'hpc_failed' AND user_status = 'rejected' ORDER BY updated_at ASC"
        ).fetchall()
    resumed = 0
    for row in rows:
        job = get_job(str(row["id"]))
        if not _can_resume_existing_hpc_monitor(job):
            continue
        _resume_existing_hpc_monitor(job, job["metadata"])
        resumed += 1
    return resumed


def _record_build_process(job_id: str, info: dict[str, Any] | None) -> None:
    """preprocess_service.PROCESS_HOOK: keep the running build's pid/pgid in the job metadata."""
    def record(metadata: dict[str, Any]) -> None:
        if info is None:
            metadata.pop("build_process", None)
        else:
            metadata["build_process"] = {
                **info,
                "process_started_at": process_control.process_started_at(int(info['pid'])),
                "job_dir": str((metadata.get('paths') or {}).get('job_dir') or ''),
            }

    update_job_record(job_id, record, touch=False)


preprocess_service.PROCESS_HOOK = _record_build_process
boundary_service.PROCESS_HOOK = _record_build_process
ORPHAN_BUILD_STOP_SECONDS = 20
# stop_orphan_build results after which the old build may still be running:
# the job is not re-run automatically (two builds would write the same folder).
UNCONFIRMED_ORPHAN_BUILD = {"unsupported", "unknown", "other_host", "pid_reused"}
ORPHAN_BUILD_WARNING = (
    "The server restarted while this job was being built, and the previous build process could not be "
    "confirmed stopped on this machine ({build_stop}). Check that no build_hydromodel.py / run_preprocess.sh "
    "of this job is still running, then approve (re-run) or reject the job."
)


def _process_command_line(pid: int) -> str | None:
    proc = Path(f"/proc/{pid}/cmdline")
    try:
        if proc.is_file():
            return proc.read_bytes().replace(b"\0", b" ").decode("utf-8", "replace").strip() or None
    except OSError:
        return None
    try:
        result = subprocess.run(["ps", "-o", "command=", "-p", str(pid)],
                                capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None


def stop_orphan_build(job: dict[str, Any]) -> str:
    """Stop a build that outlived a server crash; returns what happened (none, not_running, stopped, killed, ...)."""
    metadata = job.get("metadata") or {}
    info = metadata.get("build_process") or metadata.get("orphan_build_process") or {}
    if not isinstance(info, dict):
        return 'unknown'
    try:
        pid = int(info.get("pid"))
        pgid = int(info.get("pgid") or pid)
    except (TypeError, ValueError):
        return "unknown" if info else "none"
    if os.name == "nt" or not hasattr(os, "killpg"):
        return "unsupported"
    if info.get("host") and info["host"] != socket.gethostname():
        return "other_host"
    token = str(info.get('ownership_token') or '')
    if token:
        return process_control.stop_owned_group(pgid, token, ORPHAN_BUILD_STOP_SECONDS)
    if pgid <= 1 or pgid != pid or pgid == os.getpgrp():
        return 'unknown'
    try:
        if os.getpgid(pid) != pgid:
            return "pid_reused"
    except ProcessLookupError:
        members = process_control.group_members(pgid)
        return "not_running" if members == [] else "unknown"
    except OSError:
        return "unknown"
    marker = str((info.get("command") or [""])[-1])
    command = _process_command_line(pid)
    if (not marker or not command or not command.endswith(marker)
            or (len(command) > len(marker) and not command[-len(marker) - 1].isspace())):
        return "pid_reused"
    birth = process_control.process_started_at(pid)
    expected_birth = info.get('process_started_at')
    if birth is None:
        return 'unknown'
    if expected_birth is not None:
        if birth != expected_birth:
            return 'pid_reused'
    else:
        # Existing records only have the wall-clock timestamp of the hook.
        # A newly reused pid cannot have been created after that record.
        try:
            recorded_at = float(info['started_at'])
        except (KeyError, TypeError, ValueError):
            return 'unknown'
        if birth >= recorded_at + 1 or recorded_at - birth > 5:
            return 'pid_reused'
    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        return "not_running"
    except OSError:
        return 'unknown'
    deadline = time.monotonic() + ORPHAN_BUILD_STOP_SECONDS
    while time.monotonic() < deadline:
        try:
            members = process_control.group_members(pgid)
        except OSError:
            return 'unknown'
        if members == []:
            return "stopped"
        if members is None:
            return 'unknown'
        time.sleep(0.2)
    # Without a token, escalation is only safe while the original parent can
    # still establish group ownership. An unverified surviving child is kept.
    try:
        if (os.getpgid(pid) != pgid or process_control.process_started_at(pid) != birth
                or _process_command_line(pid) != command):
            return 'unknown'
    except ProcessLookupError:
        return 'unknown'
    except OSError:
        return 'unknown'
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        return "stopped"
    except OSError:
        return 'unknown'
    return "killed"


def confirm_job_build_stopped(job: dict[str, Any]) -> str:
    """Used under the lifecycle lock before deleting inputs or retrying a job."""
    job_id = str(job['id'])
    for service in (preprocess_service, boundary_service):
        with service.ACTIVE_LOCK:
            process = service.ACTIVE_PROCESSES.get(job_id)
        if process is not None:
            if not process_control.finish_process_tree(process):
                return 'unknown'
            with service.ACTIVE_LOCK:
                if service.ACTIVE_PROCESSES.get(job_id) is process:
                    service.ACTIVE_PROCESSES.pop(job_id, None)
    result = stop_orphan_build(job)
    if result not in UNCONFIRMED_ORPHAN_BUILD:
        def clear(metadata: dict[str, Any]) -> None:
            metadata.pop('build_process', None)
            metadata.pop('orphan_build_process', None)
        update_job_record(job_id, clear, touch=False)
    return result


def _mark_preprocess_failed(job_id: str, exc: preprocess_service.PreprocessError) -> None:
    def record(metadata: dict[str, Any]) -> None:
        metadata["preprocess_error"] = exc.details | {"message": exc.message, "failed_at": now_ts()}

    # A cancel/reject that landed while preprocessing ran must not be overwritten.
    if update_job_record(job_id, record, where="AND user_status != 'rejected'",
                         status="preprocess_failed", user_status="rejected"):
        notify_job_finished(job_id)


def _preprocess_metadata(preprocess: preprocess_service.PreprocessResult) -> dict[str, Any]:
    return {
        "mode": preprocess.mode,
        "cfg_path": preprocess.cfg_path,
        "log_path": preprocess.log_path,
        "runmodel_dir": preprocess.runmodel_dir,
        "returncode": preprocess.returncode,
        "completed_at": now_ts(),
        "glacier_area_notice": preprocess_service.glacier_area_notice(preprocess.runmodel_dir),
        "glacier_fill_notice": preprocess_service.glacier_fill_notice(preprocess.runmodel_dir),
    }


def _mark_preprocess_completed(job_id: str, preprocess: preprocess_service.PreprocessResult) -> dict[str, Any]:
    fresh_job = get_job(job_id)
    next_status = "waiting_admin_approval" if is_hpc_auto_calibration(fresh_job) else "completed"

    def record(metadata: dict[str, Any]) -> None:
        metadata["preprocess"] = _preprocess_metadata(preprocess)

    changed = update_job_record(
        job_id, record, where="AND user_status != 'rejected'",
        status=next_status, user_status=next_status, result_zip_path=preprocess.result_zip_path,
    )
    if changed and next_status == "completed":
        notify_job_finished(job_id)
    return get_job(job_id)


def run_preprocess_for_job(job_id: str) -> dict[str, Any]:
    job = get_job(job_id)
    try:
        preprocess = preprocess_service.run_preprocess(job, RESULTS_DIR)
    except preprocess_service.PreprocessError as exc:
        _mark_preprocess_failed(job_id, exc)
        raise AppError(HTTPStatus.INTERNAL_SERVER_ERROR, f"Preprocess failed: {exc.message}", exc.details) from exc
    return _mark_preprocess_completed(job_id, preprocess)


def run_approved_job(job_id: str) -> dict[str, Any]:
    fresh_job = get_job(job_id)
    if fresh_job["user_status"] in {"completed", "rejected"}:
        return fresh_job
    if fresh_job["user_status"] != "processing":
        fresh_job = update_job_status(job_id, "processing", "processing")
    if not fresh_job["enable_auto_calibration"] or is_local_auto_calibration(fresh_job):
        return run_preprocess_for_job(job_id)

    metadata = fresh_job["metadata"]
    execution = metadata.get("execution") or {}
    preprocess_metadata = metadata.get("preprocess") or {}
    runmodel_dir = str(preprocess_metadata.get("runmodel_dir") or "").strip()
    reuse_preprocess = (
        bool(execution.get("reuse_preprocess", False))
        and preprocess_metadata.get("returncode") == 0
        and bool(runmodel_dir)
        and Path(runmodel_dir).is_dir()
    )
    preprocess = None
    if not reuse_preprocess:
        try:
            preprocess = preprocess_service.run_preprocess(fresh_job, RESULTS_DIR)
        except preprocess_service.PreprocessError as exc:
            _mark_preprocess_failed(job_id, exc)
            raise AppError(HTTPStatus.INTERNAL_SERVER_ERROR, f"Preprocess failed: {exc.message}", exc.details) from exc

    # An earlier submission of this job was interrupted by a server restart
    # (upload or sbatch without recorded Slurm IDs): stop whatever it started in
    # the project folder before submitting there again.
    if execution.get("interrupted_hpc_submission") and hpc_service.hpc_mode() == "run" \
            and not hpc_service.cancel_remote_project(fresh_job):
        stop_error = {
            "message": "An earlier HPC submission of this job was interrupted, and its Slurm jobs could not be "
                       "confirmed stopped. Check the HPC project folder, then retry the job.",
            "failed_at": now_ts(),
        }

        def record_stop_error(fresh: dict[str, Any]) -> None:
            fresh["hpc_error"] = stop_error

        if update_job_record(job_id, record_stop_error, where="AND user_status = 'processing'",
                             status="hpc_submission_failed", user_status="rejected"):
            notify_job_finished(job_id)
        return get_job(job_id)

    def record_preprocess(fresh: dict[str, Any]) -> None:
        fresh_execution = fresh.get("execution") or {}
        fresh_execution.pop("reuse_preprocess", None)
        fresh_execution.pop("interrupted_hpc_submission", None)
        # Marks the upload/sbatch phase: a restart from here on must not simply
        # submit again (see recover_interrupted_jobs).
        fresh_execution["hpc_submission_started_at"] = now_ts()
        fresh["execution"] = fresh_execution
        if preprocess is not None:
            fresh["preprocess"] = _preprocess_metadata(preprocess)

    # Guarded so a cancel during preprocessing is kept and nothing is submitted.
    still_running = update_job_record(
        job_id, record_preprocess, where="AND user_status = 'processing'",
        status="processing", user_status="processing",
        result_zip_path=fresh_job.get("result_zip_path") if preprocess is None else preprocess.result_zip_path,
    )
    if still_running != 1:
        return get_job(job_id)
    fresh_job = get_job(job_id)
    try:
        submission = hpc_service.submit_auto_calibration(fresh_job, RESULTS_DIR)
    except hpc_service.HpcError as exc:
        hpc_error = exc.details | {"message": exc.message, "failed_at": now_ts()}

        def record_error(fresh: dict[str, Any]) -> None:
            fresh["hpc_error"] = hpc_error

        if update_job_record(job_id, record_error, where="AND user_status = 'processing'",
                             status="hpc_submission_failed", user_status="rejected"):
            notify_job_finished(job_id)
        raise AppError(HTTPStatus.INTERNAL_SERVER_ERROR, f"HPC submission failed: {exc.message}", exc.details) from exc
    hpc_metadata = {
        "mode": submission.mode,
        "upload_method": submission.upload_method,
        "plan_path": submission.plan_path,
        "log_path": submission.log_path,
        "remote_project_dir": submission.remote_project_dir,
        "remote_pest_dir": submission.remote_pest_dir,
        "downloaded_output_dir": submission.downloaded_output_dir,
        "autocalibration_result": submission.autocalibration_result,
        "returncodes": submission.returncodes,
        "commands": submission.commands,
        "manager_job_id": submission.manager_job_id,
        "agent_array_job_id": submission.agent_array_job_id,
        "submitted_at": submission.submitted_at,
        "monitor": {
            "state": "submitted" if submission.pending else "completed",
            "last_checked_at": None,
        },
    }
    if not submission.pending:
        hpc_metadata["completed_at"] = now_ts()

    def record_submission(fresh: dict[str, Any]) -> None:
        fresh["hpc"] = hpc_metadata

    if submission.pending:
        if update_job_record(
            job_id, record_submission, where="AND user_status = 'processing'",
            status="hpc_monitoring", user_status="processing", result_zip_path=None,
        ):
            ensure_hpc_monitor_started()
        else:
            _cancel_submission_after_cancel(job_id, fresh_job, hpc_metadata, submission.log_path)
        return get_job(job_id)

    if update_job_record(
        job_id, record_submission, where="AND user_status = 'processing'",
        status="completed", user_status="completed", result_zip_path=submission.result_zip_path,
    ):
        notify_job_finished(job_id)
    else:
        # Cancelled while a synchronous run finished: keep the submission record.
        update_job_record(job_id, record_submission, touch=False)
    return get_job(job_id)


def _cancel_submission_after_cancel(
    job_id: str, job: dict[str, Any], hpc_metadata: dict[str, Any], log_path: str | None,
) -> None:
    """The job was cancelled while sbatch ran: stop the new Slurm jobs and keep their IDs.

    cancel_job queued its remote cleanup before the submission had job IDs, so
    the jobs submitted afterwards would otherwise run on unmonitored.
    """
    snapshot = json.loads(json.dumps(job, ensure_ascii=False))
    snapshot.setdefault("metadata", {})["hpc"] = hpc_metadata
    try:
        confirmed = bool(hpc_service.cancel_remote_project(snapshot))
        error = "" if confirmed else "HPC cancellation could not be confirmed."
    except Exception as exc:  # pragma: no cover
        confirmed, error = False, f"{type(exc).__name__}: {exc}"
    note = {
        "attempted_at": now_ts(),
        "confirmed": confirmed,
        "manager_job_id": hpc_metadata.get("manager_job_id"),
        "agent_array_job_id": hpc_metadata.get("agent_array_job_id"),
        "remote_project_dir": hpc_metadata.get("remote_project_dir"),
    }
    if error:
        note["error"] = error

    def record(metadata: dict[str, Any]) -> None:
        metadata["hpc"] = hpc_metadata
        metadata["post_submission_cancel"] = note

    update_job_record(job_id, record, touch=False)
    message = (
        f"[post_submission_cancel] job {job_id} was cancelled during HPC submission; "
        f"scancel of manager={note['manager_job_id']} agents={note['agent_array_job_id']} "
        f"{'confirmed' if confirmed else 'NOT confirmed: ' + error}\n"
    )
    sys.stderr.write(message)
    if log_path:
        try:
            with Path(log_path).open("a", encoding="utf-8") as handle:
                handle.write(message)
        except OSError:
            pass


MAX_CONSECUTIVE_MONITOR_ERRORS = 10_000


def _update_hpc_monitor_metadata(job_id: str, monitor: hpc_service.HpcMonitorResult) -> dict[str, Any]:
    def record(metadata: dict[str, Any]) -> None:
        hpc = metadata.get("hpc") or {}
        previous_monitor = hpc.get("monitor") or {}
        monitor_data = asdict(monitor)
        if monitor.error:
            monitor_data["consecutive_errors"] = min(
                MAX_CONSECUTIVE_MONITOR_ERRORS, int(previous_monitor.get("consecutive_errors") or 0) + 1)
            monitor_data["first_error_at"] = int(previous_monitor.get("first_error_at") or monitor.last_checked_at or now_ts())
        else:
            monitor_data["consecutive_errors"] = 0
        for key in ("manager_job_id", "agent_array_job_id"):
            if monitor_data.get(key):
                hpc[key] = monitor_data[key]
        hpc["monitor"] = monitor_data
        metadata["hpc"] = hpc

    update_job_record(job_id, record)
    return get_job(job_id)


def _mark_hpc_monitor_failed(job_id: str, message: str, details: dict[str, Any] | None = None) -> None:
    def record(metadata: dict[str, Any]) -> None:
        metadata["hpc_error"] = (details or {}) | {"message": message, "failed_at": now_ts()}

    # A cancel that landed while the monitor polled Slurm is kept.
    if update_job_record(job_id, record, where="AND user_status != 'rejected'",
                         status="hpc_failed", user_status="rejected"):
        notify_job_finished(job_id)


def _record_transient_hpc_monitor_error(job_id: str, message: str) -> None:
    job = get_job(job_id)
    hpc = job.get("metadata", {}).get("hpc") or {}
    previous = hpc.get("monitor") or {}
    monitor = hpc_service.HpcMonitorResult(
        "unreachable",
        False,
        False,
        previous.get("queue") if isinstance(previous.get("queue"), list) else [],
        previous.get("accounting") if isinstance(previous.get("accounting"), list) else [],
        str(previous.get("manager_state") or "unknown"),
        str(previous.get("agent_state") or "unknown"),
        str(previous.get("elapsed") or ""),
        bool(previous.get("report_ready")),
        now_ts(),
        message,
    )
    _update_hpc_monitor_metadata(job_id, monitor)


def _fail_if_unreachable_too_long(job_id: str, job: dict[str, Any], submitted_at: int,
                                  monitoring_limit_reached: bool) -> None:
    """HPC unreachable for longer than HYDRO2GO_HPC_UNREACHABLE_TIMEOUT_SECONDS (or
    past the Slurm wait limit): stop polling, keep the job resumable, tell the admin."""
    monitor = (job.get("metadata", {}).get("hpc") or {}).get("monitor") or {}
    first_error_at = int(monitor.get("first_error_at") or monitor.get("last_checked_at") or now_ts())
    unreachable_seconds = max(0, now_ts() - first_error_at)
    limit = hpc_service.hpc_unreachable_timeout_seconds()
    if unreachable_seconds < limit and not monitoring_limit_reached:
        return
    hours = unreachable_seconds / 3600
    message = (
        f"The HPC could not be reached for {hours:.1f} hours "
        f"({int(monitor.get('consecutive_errors') or 0)} failed status queries). Monitoring stopped; "
        "the Slurm jobs may still be running. An administrator can resume monitoring (retry) once the "
        "connection works again."
    )
    _mark_hpc_monitor_failed(job_id, message, {
        "transient": True,
        "unreachable_since": first_error_at,
        "unreachable_seconds": unreachable_seconds,
        "submitted_at": submitted_at,
        "last_error": monitor.get("error"),
    })
    notify_admin_hpc_unreachable(job_id, message)


def monitor_hpc_job(job_id: str) -> None:
    with HPC_MONITOR_LOCK:
        if job_id in HPC_MONITOR_ACTIVE:
            return
        HPC_MONITOR_ACTIVE.add(job_id)
    try:
        job = get_job(job_id)
        if job["status"] not in {"hpc_monitoring", "hpc_finalizing"} or job["user_status"] != "processing":
            return
        hpc = job.get("metadata", {}).get("hpc") or {}
        submitted_at = int(hpc.get("submitted_at") or job["updated_at"] or now_ts())
        monitoring_limit_reached = now_ts() - submitted_at >= hpc_service.hpc_slurm_wait_timeout_seconds()

        if job["status"] == "hpc_finalizing":
            monitor = hpc_service.HpcMonitorResult(
                "completed", True, True, [], [],
                str((hpc.get("monitor") or {}).get("manager_state") or "COMPLETED"),
                str((hpc.get("monitor") or {}).get("agent_state") or "COMPLETED"),
                str((hpc.get("monitor") or {}).get("elapsed") or ""),
                True, now_ts(),
            )
            fresh_job = job
        else:
            monitor = hpc_service.poll_auto_calibration(job)
            fresh_job = _update_hpc_monitor_metadata(job_id, monitor)
        if not monitor.terminal:
            if job["status"] == "hpc_monitoring" and monitor.state == "unreachable":
                _fail_if_unreachable_too_long(job_id, fresh_job, submitted_at, monitoring_limit_reached)
                return
            if monitoring_limit_reached and job["status"] == "hpc_monitoring":
                limit_hours = hpc_service.hpc_slurm_wait_timeout_seconds() / 3600
                limit_text = f"{limit_hours:g}-hour"
                if hpc_service.cancel_remote_project(fresh_job):
                    _mark_hpc_monitor_failed(
                        job_id,
                        f"HPC calibration exceeded the {limit_text} monitoring limit and was cancelled.",
                        {"submitted_at": submitted_at, "cancel_confirmed": True},
                    )
                else:
                    _record_transient_hpc_monitor_error(
                        job_id,
                        f"The {limit_text} monitoring limit was reached, but HPC cancellation could not be confirmed. Monitoring will retry automatically.",
                    )
            return
        if not monitor.successful:
            _mark_hpc_monitor_failed(job_id, monitor.error or "One or more Slurm jobs failed.")
            return

        def record_downloading(metadata: dict[str, Any]) -> None:
            hpc = metadata.get("hpc") or {}
            monitor_data = hpc.get("monitor") or {}
            monitor_data["state"] = "downloading_results"
            hpc["monitor"] = monitor_data
            metadata["hpc"] = hpc

        if not update_job_record(job_id, record_downloading, where="AND user_status = 'processing'",
                                 status="hpc_finalizing"):
            return
        final_job = get_job(job_id)
        submission = hpc_service.finalize_auto_calibration(final_job, RESULTS_DIR)

        def record_completed(metadata: dict[str, Any]) -> None:
            hpc = metadata.get("hpc") or {}
            hpc.update({
                "plan_path": submission.plan_path,
                "log_path": submission.log_path,
                "autocalibration_result": submission.autocalibration_result,
                "returncodes": submission.returncodes,
                "commands": submission.commands,
                "completed_at": now_ts(),
            })
            monitor_data = hpc.get("monitor") or {}
            monitor_data["state"] = "completed"
            hpc["monitor"] = monitor_data
            metadata["hpc"] = hpc

        if update_job_record(
            job_id, record_completed, where="AND user_status = 'processing'",
            status="completed", user_status="completed", result_zip_path=submission.result_zip_path,
        ):
            notify_job_finished(job_id)
    except hpc_service.HpcError as exc:
        _mark_hpc_monitor_failed(job_id, exc.message, exc.details)
    except (OSError, subprocess.SubprocessError):
        try:
            _record_transient_hpc_monitor_error(
                job_id,
                "HPC status query was interrupted. Monitoring will retry automatically.",
            )
        except AppError:
            pass
    except AppError as exc:
        try:
            _mark_hpc_monitor_failed(job_id, str(exc))
        except AppError:
            pass
    finally:
        with HPC_MONITOR_LOCK:
            HPC_MONITOR_ACTIVE.discard(job_id)


def hpc_monitor_once() -> None:
    with db() as conn:
        rows = conn.execute(
            """
            SELECT id FROM jobs
            WHERE status IN ('hpc_monitoring', 'hpc_finalizing')
              AND user_status = 'processing'
            ORDER BY created_at ASC
            """
        ).fetchall()
    job_ids = [str(row["id"]) for row in rows]
    if job_ids:
        with ThreadPoolExecutor(max_workers=HPC_MONITOR_MAX_WORKERS) as executor:
            list(executor.map(monitor_hpc_job, job_ids))


def hpc_monitor_loop(stop_event: threading.Event | None = None) -> None:
    while stop_event is None or not stop_event.is_set():
        try:
            hpc_monitor_once()
        except Exception as exc:  # pragma: no cover
            sys.stderr.write(f"[hpc_monitor_error] {type(exc).__name__}: {exc}\n")
        try:
            retry_failed_notifications()
        except Exception as exc:  # pragma: no cover
            sys.stderr.write(f"[notification_retry_error] {type(exc).__name__}: {exc}\n")
        interval = max(5, HPC_MONITOR_INTERVAL_SECONDS)
        if stop_event is None:
            time.sleep(interval)
        else:
            stop_event.wait(interval)


def ensure_hpc_monitor_started() -> None:
    global HPC_MONITOR_THREAD
    with HPC_MONITOR_LOCK:
        if HPC_MONITOR_THREAD is not None and HPC_MONITOR_THREAD.is_alive():
            return
        thread = threading.Thread(target=hpc_monitor_loop, name="hydro2go-hpc-monitor", daemon=True)
        thread.start()
        HPC_MONITOR_THREAD = thread


def run_boundary_generation_for_job(job_id: str) -> dict[str, Any]:
    job = get_job(job_id)
    if job["user_status"] in {"completed", "rejected"}:
        return job
    if job["status"] not in {"boundary_queued", "boundary_generating"}:
        return job

    max_boundary_workers = worker_limits()["max_boundary_workers"]

    def record_started(metadata: dict[str, Any]) -> None:
        metadata["boundary"] = metadata.get("boundary", {})
        metadata["boundary"]["started_at"] = now_ts()
        metadata["boundary"]["max_workers"] = max_boundary_workers

    # Claim only a job that is still queued (not cancelled meanwhile).
    if not update_job_record(
        job_id, record_started,
        where="AND status IN ('boundary_queued', 'boundary_generating') AND user_status = 'processing'",
        status="boundary_generating", user_status="processing",
    ):
        return get_job(job_id)

    fresh_job = get_job(job_id)
    job_input = job_input_from_row(fresh_job)
    boundary_request = boundary_service.BoundaryRequest(
        job_id=job_id,
        job_name=job_storage_name(fresh_job),
        share_token=fresh_job["share_token"],
        model_resolution_100m=job_input.model_resolution_100m,
        outlet_longitude=job_input.outlet_longitude,
        outlet_latitude=job_input.outlet_latitude,
        simulation_start_year=job_input.simulation_start_year,
        simulation_end_year=job_input.simulation_end_year,
        public_preview_url=fresh_job["public_preview_url"],
        delineation=job_input.delineation,
        small_basin_delineation=job_input.small_basin_delineation,
    )
    try:
        started_at = time.monotonic()
        boundary = boundary_service.generate_boundary(
            boundary_request,
            jobs_dir=JOBS_DIR,
            public_preview_dir=PUBLIC_PREVIEW_DIR,
        )
    except boundary_service.BoundaryGenerationError as exc:
        if exc.details.get("reason") == "boundary_timeout":
            return reject_resource_limited_job(
                job_id,
                exc.message,
                {"boundary_timeout_seconds": BOUNDARY_TIMEOUT_SECONDS, **exc.details, "admin_email": ADMIN_EMAIL},
            )
        mark_boundary_failed(job_id, f"Boundary generation failed: {exc.message}", exc.details)
        raise AppError(HTTPStatus.INTERNAL_SERVER_ERROR, f"Boundary generation failed: {exc.message}", exc.details) from exc
    except Exception as exc:
        mark_boundary_failed(job_id, f"Boundary generation failed: {exc}")
        raise AppError(HTTPStatus.INTERNAL_SERVER_ERROR, f"Boundary generation failed: {exc}") from exc
    elapsed_seconds = time.monotonic() - started_at
    if elapsed_seconds > BOUNDARY_TIMEOUT_SECONDS:
        return reject_resource_limited_job(
            job_id,
            boundary_service.boundary_timeout_message(BOUNDARY_TIMEOUT_SECONDS),
            {
                "elapsed_seconds": round(elapsed_seconds, 2),
                "boundary_timeout_seconds": BOUNDARY_TIMEOUT_SECONDS,
                "admin_email": ADMIN_EMAIL,
            },
        )

    grid_limit = grid_limit_for(job_input, job_input.model_resolution_100m * 100,
                                boundary.boundary_dir, boundary_request.job_name)
    if boundary.estimated_grid_cells > grid_limit:
        return reject_resource_limited_job(
            job_id,
            hard_grid_limit_message(grid_limit),
            {
                "basin_area_km2": boundary.basin_area_km2,
                "estimated_grid_cells": boundary.estimated_grid_cells,
                "hard_grid_limit": grid_limit,
                "model_resolution_m": round(job_input.model_resolution_100m * 100),
                "suggested_model_resolution_m": suggested_model_resolution(
                    job_input.model_resolution_100m * 100, boundary.estimated_grid_cells, grid_limit),
                "admin_email": ADMIN_EMAIL,
            },
        )

    if boundary.estimated_grid_cells < MIN_GRID_CELLS:
        return reject_resource_limited_job(
            job_id,
            "This basin is smaller than one model grid cell at the selected resolution. Please choose a downstream outlet with a larger drainage area or select a finer model resolution.",
            {
                "basin_area_km2": boundary.basin_area_km2,
                "estimated_grid_cells": boundary.estimated_grid_cells,
                "minimum_grid_cells": MIN_GRID_CELLS,
                "model_resolution_100m": job_input.model_resolution_100m,
                "admin_email": ADMIN_EMAIL,
            },
        )

    pending_upload = (fresh_job.get("metadata") or {}).get("pending_runoff_upload")
    runoff_upload = move_pending_runoff_upload(job_input, boundary.job_dir, pending_upload)
    completed = complete_boundary_generation(job_id, boundary, runoff_upload)
    if completed["user_status"] == "boundary_confirmation_required":
        notify_boundary_ready(job_id)
    if job_input.enable_auto_calibration and job_input.calibration_run_target == "hpc" and boundary.estimated_grid_cells > AUTO_CAL_GRID_LIMIT:
        completed = add_admin_review_warning(
            job_id,
            {
                "type": "large_auto_calibration",
                "message": auto_cal_grid_warning_message(),
                "estimated_grid_cells": boundary.estimated_grid_cells,
                "auto_calibration_grid_limit": AUTO_CAL_GRID_LIMIT,
            },
        )
    return completed


def boundary_worker_loop() -> None:
    while True:
        job_id = BOUNDARY_QUEUE.get()
        try:
            with BOUNDARY_LIMITER, ACTIVE_LIMITER:
                run_boundary_generation_for_job(job_id)
        except Exception as exc:  # pragma: no cover
            try:
                job = get_job(job_id)
                if job["user_status"] != "rejected":
                    mark_boundary_failed(job_id, str(exc))
            except Exception as inner:
                sys.stderr.write(f"[boundary_worker_error] job {job_id}: {type(exc).__name__}: {exc}; "
                                 f"could not record it: {type(inner).__name__}: {inner}\n")
        finally:
            BOUNDARY_QUEUE.task_done()


def ensure_boundary_worker_started() -> None:
    global BOUNDARY_WORKER_STARTED
    with BOUNDARY_WORKER_LOCK:
        if BOUNDARY_WORKER_STARTED:
            return
        # Threads up to the cap; the limiters decide how many run at once.
        for index in range(WORKER_THREAD_CAP):
            thread = threading.Thread(
                target=boundary_worker_loop,
                name=f"hydro2go-boundary-worker-{index + 1}",
                daemon=True,
            )
            thread.start()
        BOUNDARY_WORKER_STARTED = True


def enqueue_boundary_generation(job_id: str) -> dict[str, Any]:
    get_job(job_id)  # 404 for unknown jobs
    queue_position = boundary_queue_position(job_id)
    max_boundary_workers = worker_limits()["max_boundary_workers"]

    def record_queued(metadata: dict[str, Any]) -> None:
        metadata["boundary"] = metadata.get("boundary", {})
        metadata["boundary"]["queued_at"] = metadata["boundary"].get("queued_at") or now_ts()
        metadata["boundary"]["max_workers"] = max_boundary_workers
        metadata["boundary"]["queue_position"] = queue_position
        metadata["boundary"]["estimated_wait_seconds"] = max(1, queue_position - 1) * 3 * 60

    update_job_record(job_id, record_queued, status="boundary_queued", user_status="processing")
    ensure_boundary_worker_started()
    BOUNDARY_QUEUE.put(job_id)
    return get_job(job_id)


def enqueue_pending_boundary_jobs() -> None:
    """Startup: re-queue boundary jobs; a delineation that outlived a crash is stopped first."""
    with db() as conn:
        rows = conn.execute(
            """
            SELECT id FROM jobs
            WHERE status IN ('boundary_queued', 'boundary_generating')
              AND user_status = 'processing'
            ORDER BY created_at ASC
            """
        ).fetchall()
    if not rows:
        return
    ensure_boundary_worker_started()
    for row in rows:
        job_id = str(row["id"])
        job = get_job(job_id)
        build_stop = stop_orphan_build(job) if job["metadata"].get("build_process") else "none"
        if build_stop in UNCONFIRMED_ORPHAN_BUILD:
            # The old delineation may still write into boundary/: do not start a second one.
            mark_boundary_failed(
                job_id,
                "Boundary generation was interrupted by a server restart and the previous delineation "
                f"process could not be confirmed stopped ({build_stop}). An administrator can retry the job.",
                {"reason": "orphan_boundary_build", "orphan_build": build_stop},
            )
            sys.stderr.write(f"[startup_recovery] boundary job {job_id} -> boundary_failed (orphan build: {build_stop})\n")
            continue
        if build_stop != "none":
            update_job_record(job_id, lambda metadata: metadata.pop("build_process", None), touch=False)
            sys.stderr.write(f"[startup_recovery] boundary job {job_id} re-queued (orphan build: {build_stop})\n")
        BOUNDARY_QUEUE.put(job_id)


def worker_loop() -> None:
    while True:
        job_id = JOB_QUEUE.get()
        try:
            job = get_job(job_id)
            if job["user_status"] in {"completed", "rejected"}:
                continue
            with JOB_LIMITER, ACTIVE_LIMITER:
                # Re-read after waiting for a slot: the job may have been cancelled
                # meanwhile. Only a still-queued job is claimed.
                def record_started(metadata: dict[str, Any]) -> None:
                    metadata["execution"] = metadata.get("execution") or {}
                    metadata["execution"]["started_at"] = now_ts()
                    metadata["execution"].pop("hpc_submission_started_at", None)

                claimed = update_job_record(
                    job_id, record_started,
                    where="AND status = 'execution_queued' AND user_status = 'processing'",
                    status="processing",
                )
                if claimed != 1:
                    continue
                job = get_job(job_id)
                if job["user_status"] != "processing":
                    continue  # cancelled between the claim and this read
                run_approved_job(job_id)
        except Exception as exc:  # pragma: no cover
            worker_error = {"message": str(exc), "failed_at": now_ts()}
            try:
                def record_error(metadata: dict[str, Any]) -> None:
                    metadata["worker_error"] = worker_error

                # Jobs already marked failed/cancelled keep their own error.
                if update_job_record(job_id, record_error, where="AND user_status = 'processing'",
                                     status="worker_failed", user_status="rejected"):
                    notify_job_finished(job_id)
            except Exception as inner:
                sys.stderr.write(f"[worker_error] job {job_id}: {type(exc).__name__}: {exc}; "
                                 f"could not record it: {type(inner).__name__}: {inner}\n")
        finally:
            JOB_QUEUE.task_done()


def ensure_worker_started() -> None:
    global WORKER_STARTED
    with WORKER_LOCK:
        if WORKER_STARTED:
            return
        for index in range(WORKER_THREAD_CAP):
            thread = threading.Thread(
                target=worker_loop,
                name=f"hydro2go-job-worker-{index + 1}",
                daemon=True,
            )
            thread.start()
        WORKER_STARTED = True


def queue_execution(job_id: str) -> None:
    ensure_worker_started()
    JOB_QUEUE.put(job_id)


def queue_boundary(job_id: str) -> None:
    ensure_boundary_worker_started()
    BOUNDARY_QUEUE.put(job_id)


def enqueue_preprocess(job_id: str, from_user_status: str = "boundary_confirmation_required",
                       mutate: Any = None) -> dict[str, Any]:
    """Queue preprocessing of a job that is still in ``from_user_status``."""
    mode = preprocess_service.preprocess_mode()

    def record(metadata: dict[str, Any]) -> None:
        metadata["preprocess"] = metadata.get("preprocess", {})
        metadata["preprocess"]["queued_at"] = now_ts()
        metadata["preprocess"]["mode"] = mode
        if mutate is not None:
            mutate(metadata)

    if not update_job_record(job_id, record, where="AND user_status = ?", where_params=(from_user_status,),
                             status="execution_queued", user_status="processing"):
        return get_job(job_id)
    queue_execution(job_id)
    return get_job(job_id)


def execution_queue_record(mode: str):
    def record(metadata: dict[str, Any]) -> None:
        metadata["execution"] = metadata.get("execution", {})
        metadata["execution"]["queued_at"] = now_ts()
        metadata["execution"]["mode"] = mode
    return record


def enqueue_approved_job(job_id: str) -> dict[str, Any]:
    """Queue an approved (or retried) job; it must still be 'processing' (not cancelled)."""
    job = get_job(job_id)
    mode = "auto_calibration" if job["enable_auto_calibration"] else "preprocess"
    if not update_job_record(job_id, execution_queue_record(mode), where="AND user_status = 'processing'",
                             status="execution_queued", user_status="processing"):
        return get_job(job_id)
    queue_execution(job_id)
    return get_job(job_id)


def enqueue_pending_execution_jobs() -> None:
    with db() as conn:
        rows = conn.execute(
            """
            SELECT id FROM jobs
            WHERE status = 'execution_queued' AND user_status = 'processing'
            ORDER BY updated_at ASC, created_at ASC
            """
        ).fetchall()
    if not rows:
        return
    ensure_worker_started()
    for row in rows:
        JOB_QUEUE.put(str(row["id"]))


INTERRUPTED_SUBMISSION_WARNING = (
    "The server restarted while this job was being submitted to the HPC. Slurm jobs of that submission "
    "may exist; they are cancelled (by project folder) before the job is submitted again after approval."
)


def recover_interrupted_jobs() -> int:
    """Recover the jobs a restart interrupted (startup only, with the instance lock held).

    Orphan builds are stopped, jobs with Slurm ids go back to monitoring, HPC jobs
    interrupted before submission go back to approval, the rest is queued again."""
    with db() as conn:
        rows = conn.execute(
            "SELECT id FROM jobs WHERE status = 'processing' AND user_status = 'processing' ORDER BY updated_at ASC"
        ).fetchall()
    recovered = 0
    for row in rows:
        job = get_job(str(row["id"]))
        build_stop = stop_orphan_build(job) if job["metadata"].get("build_process") else "none"
        submitted = len(job_state.slurm_job_ids(job["metadata"])) == 2
        execution = job["metadata"].get("execution") or {}
        interrupted_submission = (
            not submitted and is_hpc_auto_calibration(job) and bool(execution.get("hpc_submission_started_at"))
        )
        unconfirmed_orphan = build_stop in UNCONFIRMED_ORPHAN_BUILD
        if submitted:
            next_status, next_user_status = "hpc_monitoring", "processing"
        elif interrupted_submission or unconfirmed_orphan:
            # Not re-run automatically: the previous build may still write the
            # job folder (Windows / another host cannot stop it), or Slurm jobs
            # of the interrupted submission may exist. An administrator decides.
            next_status = next_user_status = "waiting_admin_approval"
        else:
            next_status, next_user_status = "execution_queued", "processing"

        def record(metadata: dict[str, Any], next_status: str = next_status, submitted: bool = submitted,
                   interrupted_submission: bool = interrupted_submission, build_stop: str = build_stop,
                   unconfirmed_orphan: bool = unconfirmed_orphan) -> None:
            if unconfirmed_orphan and metadata.get('build_process'):
                metadata['orphan_build_process'] = {
                    **metadata['build_process'], 'last_stop_result': build_stop, 'checked_at': now_ts(),
                }
            metadata.pop("build_process", None)
            if not submitted:
                execution = metadata.get("execution") or {}
                execution.pop("reuse_preprocess", None)
                execution.pop("started_at", None)
                execution.pop("hpc_submission_started_at", None)
                execution["queued_at"] = now_ts()
                warnings = metadata.get("admin_review_warnings") or []
                if interrupted_submission:
                    execution["interrupted_hpc_submission"] = True
                    warnings.append({"created_at": now_ts(), "type": "interrupted_hpc_submission",
                                     "message": INTERRUPTED_SUBMISSION_WARNING})
                if unconfirmed_orphan:
                    warnings.append({"created_at": now_ts(), "type": "orphan_build_unconfirmed",
                                     "orphan_build": build_stop,
                                     "message": ORPHAN_BUILD_WARNING.format(build_stop=build_stop)})
                if warnings:
                    metadata["admin_review_warnings"] = warnings
                metadata["execution"] = execution
            history = metadata.get("restart_recovery_history")
            if not isinstance(history, list):
                history = []
            history.append({
                "recovered_at": now_ts(),
                "previous_status": "processing",
                "requeued_status": next_status,
                "orphan_build": build_stop,
                "message": (INTERRUPTED_SUBMISSION_WARNING if interrupted_submission else
                            ORPHAN_BUILD_WARNING.format(build_stop=build_stop) if unconfirmed_orphan else
                            "Job was interrupted by a service restart and was re-queued automatically."),
            })
            metadata["restart_recovery_history"] = history[-10:]

        changed = update_job_record(
            job["id"], record, where="AND status = 'processing' AND user_status = 'processing'",
            status=next_status, user_status=next_user_status,
        )
        if changed == 1:
            recovered += 1
            sys.stderr.write(
                f"[startup_recovery] job {job['id']} -> {next_status} (orphan build: {build_stop})\n"
            )
    return recovered


def append_cleanup_log(message: str) -> None:
    try:
        log_path = DATA_DIR / "cleanup.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(message.rstrip() + "\n")
    except Exception:
        pass


def run_cleanup_once() -> None:
    script = ROOT / "scripts" / "cleanup_expired.py"
    if not script.is_file():
        return
    # --allow-remote: the server runs with the .env it loaded, so expired HPC
    # folders may be removed (HYDRO2GO_REMOTE_CLEANUP_ENABLED still decides).
    completed = subprocess.run(
        [sys.executable, str(script), "--allow-remote"],
        cwd=str(ROOT.parent),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=900,
        check=False,
    )
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    append_cleanup_log(f"[{stamp}] returncode={completed.returncode} {completed.stdout.strip()}")
    if completed.returncode != 0:
        # Also on stderr (service journal): a failing cleanup must not go unnoticed.
        tail = " | ".join(completed.stdout.strip().splitlines()[-3:])
        sys.stderr.write(f"[cleanup] cleanup_expired.py exited with returncode={completed.returncode}: {tail}\n")
    elif "WARNING:" in completed.stdout:
        warnings = " | ".join(line for line in completed.stdout.splitlines() if line.startswith("WARNING:"))
        sys.stderr.write(f"[cleanup] {warnings}\n")


def expire_boundary_drafts(now: int | None = None) -> list[str]:
    """Reject boundaries that waited for confirmation longer than HYDRO2GO_BOUNDARY_DRAFT_TTL_SECONDS."""
    if BOUNDARY_DRAFT_TTL_SECONDS <= 0:
        return []
    now = now or now_ts()
    cutoff = now - BOUNDARY_DRAFT_TTL_SECONDS
    with db() as conn:
        rows = conn.execute(
            "SELECT id FROM jobs WHERE user_status = 'boundary_confirmation_required' AND updated_at < ?",
            (cutoff,),
        ).fetchall()
    expired: list[str] = []
    days = BOUNDARY_DRAFT_TTL_SECONDS / 86400
    message = (f"The basin boundary was not confirmed within {days:g} day(s), so the job was closed. "
               "Submit the job again when you want to continue.")

    def record(metadata: dict[str, Any]) -> None:
        metadata["reject_reason"] = message
        metadata["draft_expired"] = {"expired_at": now, "draft_ttl_seconds": BOUNDARY_DRAFT_TTL_SECONDS}

    for row in rows:
        job_id = str(row["id"])
        if update_job_record(job_id, record, where="AND user_status = 'boundary_confirmation_required'",
                             status="draft_expired", user_status="rejected"):
            expired.append(job_id)
            notify_job_finished(job_id)
    return expired


def cleanup_loop() -> None:
    while True:
        try:
            expired = expire_boundary_drafts()
            if expired:
                append_cleanup_log(f"[draft_expiry] rejected unconfirmed boundaries: {', '.join(expired)}")
        except Exception as exc:  # pragma: no cover
            append_cleanup_log(f"[draft_expiry_error] {exc}")
        try:
            from services import user_data_upload
            recovered = user_data_upload.recover_uploads()
            if any(recovered.values()):
                append_cleanup_log(f"[upload_recovery] {recovered}")
            # stored_bytes of the accepted uploads against the files (outside every upload lock, bounded)
            reconciled = user_data_upload.reconcile_usage(timeout=60)
            if reconciled is None:
                append_cleanup_log("[upload_reconcile] skipped or still running (upload storage slow?)")
            elif reconciled.get("corrected"):
                append_cleanup_log(f"[upload_reconcile] {reconciled}")
            swept = user_data_upload.sweep_uploads()
            if swept.get("jobs") or swept.get("errors") or swept.get("skipped"):
                append_cleanup_log(f"[upload_cleanup] {swept}")
        except Exception as exc:  # pragma: no cover
            append_cleanup_log(f"[upload_recovery_error] {exc}")
        try:
            retry_failed_notifications()
        except Exception as exc:  # pragma: no cover
            append_cleanup_log(f"[notification_retry_error] {exc}")
        try:
            run_cleanup_once()
        except Exception as exc:  # pragma: no cover
            append_cleanup_log(f"[cleanup_error] {exc}")
        time.sleep(max(60, CLEANUP_INTERVAL_SECONDS))


def ensure_cleanup_started() -> None:
    global CLEANUP_STARTED
    if CLEANUP_INTERVAL_SECONDS <= 0:
        return
    with CLEANUP_LOCK:
        if CLEANUP_STARTED:
            return
        thread = threading.Thread(target=cleanup_loop, name="hydro2go-cleanup-worker", daemon=True)
        thread.start()
        CLEANUP_STARTED = True

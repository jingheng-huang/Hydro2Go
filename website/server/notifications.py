"""E-mail notices about jobs to their owner and to the administrator.

Each notice is sent at most once per event (metadata["notifications"][<event>]);
failed deliveries are retried by retry_failed_notifications(). Notices need
HYDRO2GO_EMAIL_MODE=smtp and HYDRO2GO_JOB_NOTIFICATION_EMAILS on.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
from typing import Any

from server import email_service
from server.core import (
    ADMIN_EMAIL,
    NOTIFICATION_MAX_ATTEMPTS,
    NOTIFICATION_RETRY_SECONDS,
    ARTIFACT_TTL_SECONDS,
    db,
    now_ts,
    public_base_url,
    retention_days,
    update_job_record,
)

# Status values that end a job from the user's point of view.
FINISHED_USER_STATUSES = {"completed", "rejected"}
EVENT_BOUNDARY_READY = "boundary_ready"
EVENT_ADMIN_APPROVAL = "admin_approval"
EVENT_ADMIN_HPC_UNREACHABLE = "admin_hpc_unreachable"
# A claim older than this without a result is treated as abandoned (crash while sending).
STALE_CLAIM_SECONDS = 60 * 60


def notifications_enabled() -> bool:
    raw = os.environ.get("HYDRO2GO_JOB_NOTIFICATION_EMAILS", "true").strip().lower()
    if raw in {"0", "false", "no", "off"}:
        return False
    return email_service.email_mode() == "smtp"


# ---------------------------------------------------------------------------
# Failure category and one-line reason shown in the e-mail
# ---------------------------------------------------------------------------

FAILURE_CATEGORIES = {
    "boundary": "Basin boundary generation",
    "preprocess": "Model preprocessing",
    "hpc": "HPC automatic calibration",
    "review": "Administrator review",
    "draft": "Boundary confirmation",
    "server": "Server",
}
STATUS_CATEGORY = {
    "boundary_failed": "boundary",
    "resource_limited": "boundary",
    "preprocess_failed": "preprocess",
    "worker_failed": "server",
    "hpc_submission_failed": "hpc",
    "hpc_failed": "hpc",
    "admin_rejected": "review",
    "admin_cancelled": "review",
    "user_cancelled": "review",
    "draft_expired": "draft",
}
_ABSOLUTE_PATH_RE = re.compile(r"(?:[A-Za-z]:)?(?:[\\/][\w.\-~ ]+){2,}")
_INTERNAL_MESSAGES = (
    (re.compile(r"^run_preprocess\.sh failed with return code (\d+)\.?$"),
     "The preprocessing run ended with an error (exit code {0})."),
    (re.compile(r"^Autocalibration build workflow failed with return code (\d+)\.?$"),
     "The observation and model build ended with an error (exit code {0})."),
    (re.compile(r"^build_hydromodel\.py failed with return code (\d+)\..*$"),
     "The basin delineation ended with an error (exit code {0})."),
    (re.compile(r"^HPC submission command failed\.?$"),
     "Uploading or starting the calibration on the HPC failed."),
)


def failure_category(job: dict[str, Any]) -> str:
    status = str(job.get("status") or "")
    if status in STATUS_CATEGORY:
        return STATUS_CATEGORY[status]
    metadata = job.get("metadata") or {}
    for key, category in (("boundary_error", "boundary"), ("preprocess_error", "preprocess"),
                          ("hpc_error", "hpc"), ("worker_error", "server")):
        if metadata.get(key):
            return category
    return "server"


def user_readable_reason(message: str) -> str:
    """One line a user can act on: internal script names/exit codes reworded, server paths removed."""
    text = " ".join(str(message or "").split())
    if not text:
        return ""
    for pattern, replacement in _INTERNAL_MESSAGES:
        match = pattern.match(text)
        if match:
            return replacement.format(*match.groups())
    text = _ABSOLUTE_PATH_RE.sub("<path>", text)
    return text


def _stop_reason(job: dict[str, Any]) -> str:
    """User-facing reason for a stopped job, else ''."""
    metadata = job.get("metadata") or {}
    for key, field in (("cancel", "reason"), ("resource_limit", "message")):
        value = metadata.get(key)
        if isinstance(value, dict) and value.get(field):
            return user_readable_reason(str(value[field]))
    if metadata.get("reject_reason"):
        return user_readable_reason(str(metadata["reject_reason"]))
    for key in ("boundary_error", "preprocess_error", "hpc_error", "worker_error"):
        value = metadata.get(key)
        if isinstance(value, dict) and value.get("message"):
            return user_readable_reason(str(value["message"]))
    return ""


def _job_link() -> str:
    base = public_base_url()
    return f"{base}/" if base else ""


# ---------------------------------------------------------------------------
# Message texts
# ---------------------------------------------------------------------------

def build_notice(job: dict[str, Any]) -> tuple[str, str]:
    """Completion/stop notice to the owner (subject, body)."""
    name = str(job.get("job_name") or job.get("id"))
    days = retention_days(ARTIFACT_TTL_SECONDS)
    if job.get("user_status") == "completed":
        subject = f"Hydro2Go job {name} is complete"
        lines = [f"Your Hydro2Go job \"{name}\" has finished.",
                 "Sign in to Hydro2Go and open My Jobs to download the result package. "
                 f"The package is kept for about {days} day(s) and then deleted automatically."]
    else:
        subject = f"Hydro2Go job {name} did not complete"
        lines = [f"Your Hydro2Go job \"{name}\" stopped before it completed.",
                 f"Stage: {FAILURE_CATEGORIES[failure_category(job)]}"]
        reason = _stop_reason(job)
        if reason:
            lines.append(f"Reason: {reason}")
        lines.append("Sign in to Hydro2Go and open My Jobs for details. Contact the administrator if you need help.")
    return subject, _body(lines)


def build_boundary_ready_notice(job: dict[str, Any]) -> tuple[str, str]:
    name = str(job.get("job_name") or job.get("id"))
    area = job.get("basin_area_km2")
    cells = job.get("estimated_grid_cells")
    size = ""
    if isinstance(area, (int, float)) and area > 0:
        size = f"{area:,.0f} km2, {int(cells or 0):,} grid cells" if isinstance(cells, (int, float)) else f"{area:,.0f} km2"
    subject = f"Hydro2Go job {name}: basin boundary is ready"
    lines = [f"The basin boundary of your Hydro2Go job \"{name}\" is ready" + (f" ({size})" if size else "") + ".",
             "Sign in to Hydro2Go, open My Jobs, check the boundary and confirm it; the job only continues after "
             "your confirmation. An unconfirmed boundary is closed automatically after the retention period."]
    return subject, _body(lines)


def build_admin_approval_notice(job: dict[str, Any]) -> tuple[str, str]:
    name = str(job.get("job_name") or job.get("id"))
    owner = str(job.get("user_email") or "-")
    cells = job.get("estimated_grid_cells")
    cells_text = f"{int(cells):,}" if isinstance(cells, (int, float)) else "-"
    subject = f"Hydro2Go: job {name} is waiting for approval"
    lines = [f"The HPC automatic-calibration job \"{name}\" of {owner} (about {cells_text} grid cells) has a confirmed "
             "boundary and is waiting for administrator approval.",
             "Sign in to the Hydro2Go administrator page to approve or reject it."]
    return subject, _body(lines)


def build_admin_hpc_unreachable_notice(job: dict[str, Any], message: str) -> tuple[str, str]:
    name = str(job.get("job_name") or job.get("id"))
    owner = str(job.get("user_email") or "-")
    subject = f"Hydro2Go: HPC monitoring of job {name} stopped (unreachable)"
    lines = [f"Job \"{name}\" of {owner}: {message}",
             "Check the SSH connection and credentials of the HPC; once it works again, retry the job on the "
             "administrator page to resume monitoring."]
    return subject, _body(lines)


def _body(lines: list[str]) -> str:
    """Message lines, the site link and the automatic-message note."""
    link = _job_link()
    return "\n\n".join(lines + ([link] if link else []) + ["\nThis is an automatic message."]) + "\n"


# ---------------------------------------------------------------------------
# Delivery bookkeeping
# ---------------------------------------------------------------------------

def _entry(notices: dict[str, Any], key: str) -> dict[str, Any]:
    value = notices.get(key)
    return value if isinstance(value, dict) else {}


def _claim(job_id: str, key: str, where: str = "", where_params: tuple[Any, ...] = (),
           payload: dict[str, Any] | None = None) -> bool:
    """Reserve the notice ``key`` for sending; False when sent, in progress or given up."""
    claimed = False
    now = now_ts()

    def record(metadata: dict[str, Any]) -> None:
        nonlocal claimed
        notices = metadata.get("notifications")
        if not isinstance(notices, dict):
            notices = {}
        entry = _entry(notices, key)
        if entry.get("sent_at"):
            return
        if entry.get("sending") and now - int(entry.get("claimed_at") or 0) < STALE_CLAIM_SECONDS:
            return
        attempts = int(entry.get("attempts") or 0)
        if attempts >= NOTIFICATION_MAX_ATTEMPTS:
            return
        entry.update({"sending": True, "claimed_at": now, "attempts": attempts + 1, "last_attempt_at": now})
        if payload:
            entry.update(payload)
        notices[key] = entry
        metadata["notifications"] = notices
        claimed = True

    update_job_record(job_id, record, where=where, where_params=where_params, touch=False)
    return claimed


def _record_result(job_id: str, key: str, error: str) -> None:
    def record(metadata: dict[str, Any]) -> None:
        notices = metadata.get("notifications")
        if not isinstance(notices, dict):
            notices = {}
        entry = _entry(notices, key)
        entry["sending"] = False
        if error:
            entry["error"] = error
        else:
            entry["sent_at"] = now_ts()
            entry.pop("error", None)
        notices[key] = entry
        metadata["notifications"] = notices

    try:
        update_job_record(job_id, record, touch=False)
    except Exception as exc:  # the record may be gone; delivery bookkeeping must not raise
        sys.stderr.write(f"[job_notification_error] {job_id}: could not record the result: {exc}\n")


def _deliver(job_id: str, key: str, recipient: str, subject: str, body: str) -> bool:
    try:
        email_service.send_email(recipient, subject, body)
    except Exception as exc:  # delivery problems must never affect the job
        error = f"{type(exc).__name__}: {exc}"
        sys.stderr.write(f"[job_notification_error] {job_id} {key}: {error}\n")
        _record_result(job_id, key, error)
        return False
    _record_result(job_id, key, "")
    return True


def _send(job_id: str, key: str, recipient: str, subject: str, body: str, background: bool) -> bool:
    if background:
        threading.Thread(
            target=_deliver, args=(job_id, key, recipient, subject, body),
            name=f"hydro2go-notify-{job_id}", daemon=True,
        ).start()
        return True
    return _deliver(job_id, key, recipient, subject, body)


def _load_job(job_id: str) -> dict[str, Any] | None:
    from server.jobs import get_job  # bound at call time so the modules stay acyclic

    try:
        return get_job(job_id)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------

def notify_job_finished(job_id: str, background: bool = True) -> bool:
    """Send the owner a completion/stop notice once per final status; True when queued/sent."""
    if not notifications_enabled():
        return False
    job = _load_job(job_id)
    if job is None:
        return False
    recipient = str(job.get("user_email") or "").strip()
    status = str(job.get("status") or "")
    if not recipient or job.get("user_status") not in FINISHED_USER_STATUSES:
        return False
    if status == "hpc_failed":
        from server.workers import _can_resume_existing_hpc_monitor

        if _can_resume_existing_hpc_monitor(job):
            return False  # transient Slurm/network problem; monitoring resumes later
    if not _claim(job_id, status, where="AND status = ?", where_params=(status,)):
        return False
    subject, body = build_notice(job)
    return _send(job_id, status, recipient, subject, body, background)


def notify_boundary_ready(job_id: str, background: bool = True) -> bool:
    """Tell the owner that the basin boundary waits for confirmation (once per job)."""
    if not notifications_enabled():
        return False
    job = _load_job(job_id)
    if job is None:
        return False
    recipient = str(job.get("user_email") or "").strip()
    if not recipient or job.get("user_status") != "boundary_confirmation_required":
        return False
    if not _claim(job_id, EVENT_BOUNDARY_READY, where="AND user_status = 'boundary_confirmation_required'"):
        return False
    subject, body = build_boundary_ready_notice(job)
    return _send(job_id, EVENT_BOUNDARY_READY, recipient, subject, body, background)


def notify_admin_approval_needed(job_id: str, background: bool = True) -> bool:
    """Tell HYDRO2GO_ADMIN_EMAIL that a job waits for approval (once per job)."""
    if not notifications_enabled() or not ADMIN_EMAIL:
        return False
    job = _load_job(job_id)
    if job is None or job.get("user_status") != "waiting_admin_approval":
        return False
    if not _claim(job_id, EVENT_ADMIN_APPROVAL, where="AND user_status = 'waiting_admin_approval'"):
        return False
    subject, body = build_admin_approval_notice(job)
    return _send(job_id, EVENT_ADMIN_APPROVAL, ADMIN_EMAIL, subject, body, background)


def notify_admin_hpc_unreachable(job_id: str, message: str, background: bool = True) -> bool:
    """Tell HYDRO2GO_ADMIN_EMAIL that HPC monitoring of a job stopped because the HPC is unreachable."""
    if not notifications_enabled() or not ADMIN_EMAIL:
        return False
    job = _load_job(job_id)
    if job is None:
        return False
    if not _claim(job_id, EVENT_ADMIN_HPC_UNREACHABLE, where="AND status = 'hpc_failed'", payload={"message": message}):
        return False
    subject, body = build_admin_hpc_unreachable_notice(job, message)
    return _send(job_id, EVENT_ADMIN_HPC_UNREACHABLE, ADMIN_EMAIL, subject, body, background)


def pending_notifications(now: int | None = None) -> list[tuple[str, str, dict[str, Any]]]:
    """(job_id, event, entry) of notices whose delivery failed or was interrupted and may be retried now."""
    now = now or now_ts()
    pending: list[tuple[str, str, dict[str, Any]]] = []
    with db() as conn:
        rows = conn.execute(
            "SELECT id, metadata_json FROM jobs WHERE metadata_json LIKE '%\"notifications\"%'"
        ).fetchall()
    for row in rows:
        try:
            metadata = json.loads(row["metadata_json"] or "{}")
        except json.JSONDecodeError:
            continue
        notices = metadata.get("notifications") if isinstance(metadata, dict) else None
        if not isinstance(notices, dict):
            continue
        for key in notices:
            entry = _entry(notices, key)
            if entry.get("sent_at"):
                continue
            # Retried: a failed delivery (error recorded), and a claim that was
            # never finished (the server stopped while sending: sending=True,
            # no error) once the claim is stale.
            if not entry.get("error") and not entry.get("sending"):
                continue
            if int(entry.get("attempts") or 0) >= NOTIFICATION_MAX_ATTEMPTS:
                continue
            if entry.get("sending") and now - int(entry.get("claimed_at") or 0) < STALE_CLAIM_SECONDS:
                continue
            if now - int(entry.get("last_attempt_at") or 0) < NOTIFICATION_RETRY_SECONDS:
                continue
            pending.append((str(row["id"]), key, entry))
    return pending


def retry_failed_notifications(now: int | None = None, background: bool = False) -> int:
    """Send notices whose delivery failed earlier; returns how many were attempted."""
    if not notifications_enabled():
        return 0
    attempted = 0
    for job_id, key, entry in pending_notifications(now):
        if key == EVENT_BOUNDARY_READY:
            sent = notify_boundary_ready(job_id, background=background)
        elif key == EVENT_ADMIN_APPROVAL:
            sent = notify_admin_approval_needed(job_id, background=background)
        elif key == EVENT_ADMIN_HPC_UNREACHABLE:
            sent = notify_admin_hpc_unreachable(job_id, str(entry.get("message") or ""), background=background)
        else:
            job = _load_job(job_id)
            if job is None or str(job.get("status") or "") != key:
                continue  # the job moved on; the old notice is obsolete
            sent = notify_job_finished(job_id, background=background)
        attempted += int(bool(sent))
    return attempted

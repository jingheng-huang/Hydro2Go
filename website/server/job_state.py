"""Job-state helpers shared by the server and scripts/cleanup_expired.py (no server imports)."""

from __future__ import annotations

import re
from typing import Any


def slurm_job_ids(metadata: dict[str, Any]) -> list[str]:
    hpc = metadata.get("hpc") or {}
    ids = []
    for key in ("manager_job_id", "agent_array_job_id"):
        value = str(hpc.get(key) or "").strip()
        if value and re.fullmatch(r"[0-9_.-]+", value):
            ids.append(value)
    return ids


def remote_may_still_run(status: str, metadata: dict[str, Any]) -> bool:
    """True when Slurm jobs of this job may still run: submitted, not completed, no confirmed cancel or terminal state."""
    if not slurm_job_ids(metadata) or status == "completed":
        return False
    if (metadata.get("hpc_error") or {}).get("cancel_confirmed"):
        return False
    if (metadata.get("post_submission_cancel") or {}).get("confirmed"):
        return False
    if (metadata.get("cancel") or {}).get("remote_cancel_confirmed"):
        return False
    monitor = (metadata.get("hpc") or {}).get("monitor") or {}
    if monitor.get("terminal"):
        return False
    return True

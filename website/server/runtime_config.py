"""Configuration status for /health, without secret values."""

from __future__ import annotations

import os
from typing import Any


def _present(name: str) -> bool:
    return bool(os.environ.get(name, "").strip())


def email_status() -> dict[str, Any]:
    from server import email_service

    mode = email_service.email_mode()
    missing: list[str] = []
    if mode == "smtp":
        for name in ("HYDRO2GO_SMTP_HOST", "HYDRO2GO_EMAIL_FROM"):
            if not _present(name):
                missing.append(name)
    elif mode != "dryrun":
        missing.append("valid HYDRO2GO_EMAIL_MODE")
    return {
        "mode": mode,
        "ok": not missing,
        "real_delivery": mode == "smtp" and not missing,
        "missing": missing,
    }


def hpc_status() -> dict[str, Any]:
    from services import hpc_service

    mode = hpc_service.hpc_mode()
    method = hpc_service.upload_method()
    missing: list[str] = []
    if mode == "run":
        if not _present("HYDRO2GO_HPC_REMOTE_ROOT"):
            missing.append("HYDRO2GO_HPC_REMOTE_ROOT")
        if method in {"rsync", "scp"}:
            if not (_present("HYDRO2GO_HPC_SSH_TARGET") or _present("HYDRO2GO_HPC_HOST")):
                missing.append("HYDRO2GO_HPC_SSH_TARGET or HYDRO2GO_HPC_HOST")
        else:
            missing.append("valid HYDRO2GO_HPC_UPLOAD_METHOD")
    elif mode != "dryrun":
        missing.append("valid HYDRO2GO_HPC_MODE")
    partition_problem = hpc_service.hpc_partition_problem()
    if partition_problem:
        missing.append("valid HYDRO2GO_HPC_PARTITION" if hpc_service.hpc_partition() else "HYDRO2GO_HPC_PARTITION")
    return {
        "mode": mode,
        "upload_method": method,
        "partition": hpc_service.hpc_partition(),
        "partition_error": partition_problem,
        "ok": not missing,
        "real_submission": mode == "run" and not missing,
        "remote_root": os.environ.get("HYDRO2GO_HPC_REMOTE_ROOT", ""),
        "rsync_delete": os.environ.get("HYDRO2GO_HPC_RSYNC_DELETE", "").strip().lower() in {"1", "true", "yes"},
        "smart_tune_mode": "per_job_admin_approval",
        "smart_tune_default_enabled": True,
        "slurm_wait_timeout_seconds": int(os.environ.get("HYDRO2GO_HPC_SLURM_WAIT_TIMEOUT_SECONDS", "86400")),
        "slurm_poll_seconds": int(os.environ.get("HYDRO2GO_HPC_SLURM_POLL_SECONDS", "30")),
        "missing": missing,
    }


REAL_MODES = {
    "boundary": {"delineate"},
    "preprocess": {"run"},
    "hpc": {"run"},
}


def runtime_modes() -> dict[str, Any]:
    """Boundary, preprocessing and HPC modes and which of them only simulate the work (shown as a banner)."""
    from services import boundary_service
    from services import hpc_service
    from services import preprocess_service

    modes = {
        "boundary": boundary_service.boundary_mode(),
        "preprocess": preprocess_service.preprocess_mode(),
        "hpc": hpc_service.hpc_mode(),
    }
    simulated = [name for name, mode in modes.items() if mode not in REAL_MODES[name]]
    return {**modes, "simulated": simulated, "all_real": not simulated}


def collect_runtime_config() -> dict[str, Any]:
    return {
        "email": email_status(),
        "hpc": hpc_status(),
        "modes": runtime_modes(),
    }

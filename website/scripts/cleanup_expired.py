#!/usr/bin/env python3
"""Remove expired website files and job records."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT))
from server import ops_env

# website/.env is loaded unless HYDRO2GO_SKIP_ENV_FILE is set or --env-file/--no-env
# say otherwise (parsed before the paths below are resolved).
ops_env.load_env_from_argv(ROOT)

from server import data_paths
from server import job_state
from server.env_loader import env_flag, env_int
from server.job_lifecycle import job_lifecycle_lock, has_unconfirmed_local_build  # noqa: E402
from server.jobs import artifact_owner_records, owned_job_artifact_paths  # noqa: E402

DATA_DIR = data_paths.data_dir(ROOT)
JOBS_DIR = data_paths.jobs_dir(ROOT)
PUBLIC_PREVIEW_DIR = data_paths.public_previews_dir(ROOT)
RESULTS_DIR = data_paths.results_dir(ROOT)
DB_PATH = data_paths.db_path(ROOT)


# Retention of generated files [s], as core.ARTIFACT_TTL_SECONDS.
ARTIFACT_TTL_SECONDS = env_int("HYDRO2GO_ARTIFACT_TTL_SECONDS", 3 * 24 * 60 * 60)
JOB_RECORD_TTL_SECONDS = env_int("HYDRO2GO_JOB_RECORD_TTL_SECONDS", 30 * 24 * 60 * 60)
# Remote (HPC) folders are only removed with --allow-remote; the server's own
# cleanup thread passes it. Without it the script never runs ssh.
ALLOW_REMOTE = False


def remote_cleanup_enabled() -> bool:
    return ALLOW_REMOTE and env_flag("HYDRO2GO_REMOTE_CLEANUP_ENABLED")


def remote_cleanup_root() -> str:
    return (
        os.environ.get("HYDRO2GO_REMOTE_CLEANUP_ROOT")
        or os.environ.get("HYDRO2GO_HPC_REMOTE_ROOT")
        or ""
    ).rstrip("/")


def remote_cleanup_target() -> str:
    return (
        os.environ.get("HYDRO2GO_REMOTE_CLEANUP_SSH_TARGET")
        or os.environ.get("HYDRO2GO_HPC_SSH_TARGET")
        or ""
    ).strip()


def ssh_command(remote_shell: str) -> list[str]:
    target = remote_cleanup_target()
    if not target:
        return []
    command = ["ssh", "-o", "BatchMode=yes"]
    port = os.environ.get("HYDRO2GO_HPC_SSH_PORT", "").strip()
    if port:
        command += ["-p", port]
    command += [target, remote_shell]
    return command


def remove_path(path: Path, root: Path, dry_run: bool = False) -> bool:
    target = path.resolve()
    root_resolved = root.resolve()
    if target == root_resolved or root_resolved not in target.parents:
        return False
    if target.is_dir():
        if dry_run:
            return True
        shutil.rmtree(target)
        return True
    if target.is_file():
        if dry_run:
            return True
        target.unlink()
        return True
    return False


def metadata_for_row(row: sqlite3.Row) -> dict[str, object]:
    try:
        metadata = json.loads(row["metadata_json"] or "{}")
    except json.JSONDecodeError:
        metadata = {}
    return metadata if isinstance(metadata, dict) else {}


def storage_name_for_row(row: sqlite3.Row) -> str:
    metadata = metadata_for_row(row)
    try:
        value = row["storage_name"]
    except (KeyError, IndexError):
        value = ""
    return str(value or metadata.get("storage_name") or row["job_name"])


def remote_dir_candidates(row: sqlite3.Row) -> list[str]:
    if not remote_cleanup_enabled():
        return []
    metadata = metadata_for_row(row)
    candidates: list[str] = []
    hpc = metadata.get("hpc")
    if isinstance(hpc, dict) and hpc.get("remote_project_dir"):
        candidates.append(str(hpc["remote_project_dir"]).rstrip("/"))
    root = remote_cleanup_root()
    if root:
        candidates.append(f"{root}/{storage_name_for_row(row)}".rstrip("/"))
    unique: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        if candidate and candidate not in seen:
            unique.append(candidate)
            seen.add(candidate)
    return unique


def safe_remote_dir(remote_dir: str, job_name: str) -> bool:
    root = remote_cleanup_root()
    if not root or not remote_dir:
        return False
    if remote_dir == root or not remote_dir.startswith(root + "/"):
        return False
    return remote_dir.rsplit("/", 1)[-1] == job_name


def remove_remote_dir(remote_dir: str, job_name: str, dry_run: bool = False) -> bool:
    if not remote_cleanup_enabled() or not remote_cleanup_target():
        return False
    if not safe_remote_dir(remote_dir, job_name):
        return False
    if dry_run:
        return True
    remote_shell = (
        "target="
        + shlex.quote(remote_dir)
        + "; "
        + "if [ -e \"$target\" ]; then rm -rf -- \"$target\" && echo removed; else echo missing; fi"
    )
    command = ssh_command(remote_shell)
    if not command:
        return False
    completed = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=300,
        check=False,
    )
    return completed.returncode == 0 and any(marker in completed.stdout for marker in ("removed", "missing"))


def cleanup(now: int | None = None, dry_run: bool = False) -> dict[str, int]:
    now = now or int(time.time())
    removed_previews = 0
    removed_results = 0
    removed_job_dirs = 0
    removed_remote_dirs = 0
    deleted_job_records = 0
    deleted_verification_codes = 0
    deleted_sessions = 0
    if not DB_PATH.is_file():
        return {
            "removed_previews": 0,
            "removed_results": 0,
            "removed_job_dirs": 0,
            "removed_remote_dirs": 0,
            "deleted_job_records": 0,
            "deleted_verification_codes": 0,
            "deleted_sessions": 0,
        }

    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        # Previews of jobs that still wait for the user's confirmation or the
        # administrator's approval (or are running) are kept: the card shows them.
        preview_rows = conn.execute(
            """
            SELECT id, job_name, storage_name, status, share_token, public_preview_path,
                   result_zip_path, metadata_json
            FROM jobs
            WHERE public_preview_expires_at < ?
              AND user_status IN ('completed', 'rejected')
            """,
            (now,),
        ).fetchall()
        artifact_rows = conn.execute(
            """
            SELECT id, job_name, storage_name, status, share_token, public_preview_path,
                   result_zip_path, metadata_json
            FROM jobs
            WHERE user_status IN ('completed', 'rejected')
              AND updated_at < ?
            """,
            (now - ARTIFACT_TTL_SECONDS,),
        ).fetchall()
        job_rows = conn.execute(
            """
            SELECT id, job_name, storage_name, status, share_token, public_preview_path, result_zip_path, metadata_json
            FROM jobs
            WHERE user_status IN ('completed', 'rejected')
              AND updated_at < ?
            """,
            (now - JOB_RECORD_TTL_SECONDS,),
        ).fetchall()
        from services import user_data_upload
        upload_storage = user_data_upload.owned_storage_base()  # marked folder under HYDRO2GO_UPLOAD_STORAGE_DIR or None
        roots = {'jobs': JOBS_DIR, 'pending': DATA_DIR / 'pending_uploads',
                 'previews': PUBLIC_PREVIEW_DIR, 'results': RESULTS_DIR, 'uploads': upload_storage}

        def local_paths(row):
            return owned_job_artifact_paths(row, owners=artifact_owner_records(conn), roots=roots)

        def fresh_terminal_row(row, time_column, cutoff):
            # The stable per-job lock is held by the caller, including while
            # files/remote artifacts are removed; no DB transaction spans SSH.
            fresh = conn.execute('SELECT * FROM jobs WHERE id = ?', (row['id'],)).fetchone()
            if (fresh is None or fresh['user_status'] not in {'completed', 'rejected'}
                    or int(fresh[time_column] or 0) >= cutoff
                    or job_state.remote_may_still_run(str(fresh['status'] or ''), metadata_for_row(fresh))
                    or has_unconfirmed_local_build(metadata_for_row(fresh))):
                return None
            return fresh

        for row in preview_rows:
            with job_lifecycle_lock(str(row['id']), DB_PATH) as acquired:
                if not acquired:
                    continue
                row = fresh_terminal_row(row, 'public_preview_expires_at', now)
                if row is None:
                    continue
                if job_state.remote_may_still_run(str(row["status"] or ""), metadata_for_row(row)):
                    continue
                for path, base in local_paths(row):
                    if base == PUBLIC_PREVIEW_DIR:
                        removed_previews += int(remove_path(path, base, dry_run))

        for row in artifact_rows:
            with job_lifecycle_lock(str(row['id']), DB_PATH) as acquired:
                if not acquired:
                    continue
                row = fresh_terminal_row(row, 'updated_at', now - ARTIFACT_TTL_SECONDS)
                if row is None:
                    continue
                metadata = metadata_for_row(row)
                if job_state.remote_may_still_run(str(row["status"] or ""), metadata):
                    # Slurm jobs may still run (e.g. an HPC monitor failure that can
                    # be resumed): keep local and remote files for the administrator.
                    continue
                artifact_cleanup = metadata.get("artifact_cleanup")
                if not isinstance(artifact_cleanup, dict):
                    artifact_cleanup = {}

                local_complete = bool(artifact_cleanup.get("local_completed_at"))
                remote_complete = bool(artifact_cleanup.get("remote_completed_at"))

                if not local_complete:
                    if not dry_run:
                        # Persist destructive intent before the first unlink:
                        # a crash releases the file lock but must not let retry
                        # assume missing uploads/config are still usable.
                        conn.commit()
                        conn.execute('BEGIN IMMEDIATE')
                        fresh = conn.execute('SELECT metadata_json FROM jobs WHERE id = ?', (row['id'],)).fetchone()
                        current_metadata = metadata_for_row(fresh)
                        current_cleanup = current_metadata.get('artifact_cleanup') or {}
                        artifact_cleanup['local_started_at'] = now
                        current_metadata['artifact_cleanup'] = {**current_cleanup, **artifact_cleanup}
                        conn.execute('UPDATE jobs SET metadata_json = ? WHERE id = ?',
                                     (json.dumps(current_metadata, ensure_ascii=False), row['id']))
                        conn.commit()
                    for path, base in local_paths(row):
                        if base == RESULTS_DIR:
                            removed_results += int(remove_path(path, base, dry_run))
                        elif base == PUBLIC_PREVIEW_DIR:
                            removed_previews += int(remove_path(path, base, dry_run))
                        elif base == JOBS_DIR or (upload_storage is not None and base == upload_storage):
                            removed_job_dirs += int(remove_path(path, base, dry_run))
                    if not dry_run:
                        artifact_cleanup["local_completed_at"] = now

                remote_candidates = remote_dir_candidates(row)
                if remote_candidates and not remote_complete:
                    remote_ok = True
                    for remote_dir in remote_candidates:
                        removed = remove_remote_dir(remote_dir, storage_name_for_row(row), dry_run)
                        removed_remote_dirs += int(removed)
                        remote_ok = remote_ok and removed
                    if remote_ok and not dry_run:
                        artifact_cleanup["remote_completed_at"] = now
                        remote_complete = True
                elif not remote_candidates:
                    remote_complete = True

                if not dry_run:
                    artifact_cleanup["retention_seconds"] = ARTIFACT_TTL_SECONDS
                    artifact_cleanup["reason"] = "Download period expired before the result package was downloaded."
                    if artifact_cleanup.get("local_completed_at") and remote_complete:
                        artifact_cleanup["completed_at"] = now
                    # The website server may have changed this job's metadata since
                    # the rows were read (the file removal above can take a while):
                    # re-read it in a short write transaction and merge only the
                    # artifact_cleanup key, so no other key is lost. A job that was
                    # retried meanwhile (no longer completed/rejected) is left alone.
                    conn.commit()
                    conn.execute("BEGIN IMMEDIATE")
                    fresh = conn.execute(
                        "SELECT metadata_json FROM jobs WHERE id = ? AND user_status IN ('completed', 'rejected')",
                        (row["id"],),
                    ).fetchone()
                    if fresh is not None:
                        fresh_metadata = metadata_for_row(fresh)
                        fresh_metadata["artifact_cleanup"] = {
                            **(fresh_metadata.get("artifact_cleanup") or {}),
                            **artifact_cleanup,
                        }
                        conn.execute(
                            """
                            UPDATE jobs
                            SET result_zip_path = NULL, public_preview_url = '', public_preview_path = '',
                                metadata_json = ?
                            WHERE id = ? AND user_status IN ('completed', 'rejected')
                            """,
                            (json.dumps(fresh_metadata, ensure_ascii=False), row["id"]),
                        )
                    conn.commit()

        for row in job_rows:
            with job_lifecycle_lock(str(row['id']), DB_PATH) as acquired:
                if not acquired:
                    continue
                row = fresh_terminal_row(row, 'updated_at', now - JOB_RECORD_TTL_SECONDS)
                if row is None:
                    continue
                # Re-read after file cleanup: a failed HPC monitor may be resumable,
                # or the server may have retried the job since the initial query.
                if not dry_run:
                    conn.commit()
                    conn.execute("BEGIN IMMEDIATE")
                fresh = conn.execute(
                    "SELECT status, metadata_json, user_status, updated_at FROM jobs WHERE id = ?",
                    (row["id"],),
                ).fetchone()
                if (fresh is None or fresh["user_status"] not in {"completed", "rejected"}
                        or int(fresh["updated_at"]) >= now - JOB_RECORD_TTL_SECONDS
                        or job_state.remote_may_still_run(str(fresh["status"] or ""), metadata_for_row(fresh))):
                    if not dry_run:
                        conn.commit()
                    continue
                if dry_run:
                    deleted_job_records += 1
                else:
                    deleted_job_records += conn.execute(
                        "DELETE FROM jobs WHERE id = ? AND user_status IN ('completed', 'rejected') AND updated_at < ?",
                        (row["id"], now - JOB_RECORD_TTL_SECONDS),
                    ).rowcount
                    conn.commit()

        if not dry_run:
            deleted_verification_codes = conn.execute(
                "DELETE FROM verification_codes WHERE expires_at < ? OR used_at IS NOT NULL",
                (now,),
            ).rowcount
            deleted_sessions = conn.execute(
                "DELETE FROM sessions WHERE expires_at < ?",
                (now,),
            ).rowcount

    return {
        "removed_previews": removed_previews,
        "removed_results": removed_results,
        "removed_job_dirs": removed_job_dirs,
        "removed_remote_dirs": removed_remote_dirs,
        "deleted_job_records": deleted_job_records,
        "deleted_verification_codes": deleted_verification_codes,
        "deleted_sessions": deleted_sessions,
    }


def cleanup_boundary_cache(dry_run: bool = False) -> dict[str, int]:
    """Remove boundary cache entries of an old code, database or package generation; never fails the run."""
    if not data_paths.boundary_cache_dir().is_dir():
        return {"entries": 0, "bytes": 0, "temporary": 0}
    try:
        from src.funcs import boundary_cache
        return boundary_cache.remove_stale_entries(data_paths.boundary_cache_dir(), dry_run=dry_run)
    except Exception as exc:
        print(f"WARNING: boundary cache cleanup failed: {type(exc).__name__}: {exc}")
        return {"entries": 0, "bytes": 0, "temporary": 0}


def main(argv: list[str] | None = None) -> int:
    global ALLOW_REMOTE
    # allow_abbrev=False: --env-file/--no-env are read from sys.argv before
    # argparse runs, so abbreviations of them must not be accepted here.
    parser = argparse.ArgumentParser(description="Remove expired website files and old job records.",
                                     allow_abbrev=False)
    parser.add_argument("--now", type=int, help="Unix timestamp override for tests.")
    parser.add_argument("--dry-run", action="store_true", help="Report what would be removed without deleting anything.")
    parser.add_argument("--allow-remote", action="store_true",
                        help="Also remove expired job folders on the HPC (HYDRO2GO_REMOTE_CLEANUP_ENABLED must be true). "
                             "Switched off with a warning (local cleanup still runs) when this host or data "
                             "directory does not match the .env of the server.")
    ops_env.add_env_arguments(parser, ROOT)
    args = parser.parse_args(argv)
    if args.allow_remote:
        mismatch = ops_env.remote_action_mismatch(ROOT)
        if mismatch:
            # Degrade instead of stopping: expired local files must still be
            # removed, only the HPC side is left alone.
            print(f"WARNING: remote cleanup is switched off for this run: {mismatch} "
                  "Local cleanup continues.", file=sys.stderr)
            ALLOW_REMOTE = False
        else:
            ALLOW_REMOTE = True
    else:
        ALLOW_REMOTE = False
    result = cleanup(args.now, dry_run=args.dry_run)
    stale_boundaries = cleanup_boundary_cache(dry_run=args.dry_run)
    prefix = "would_" if args.dry_run else ""
    print(
        f"{prefix}removed_previews={result['removed_previews']} "
        f"{prefix}removed_results={result['removed_results']} "
        f"{prefix}removed_job_dirs={result['removed_job_dirs']} "
        f"{prefix}removed_remote_dirs={result['removed_remote_dirs']} "
        f"{prefix}deleted_job_records={result['deleted_job_records']} "
        f"deleted_verification_codes={result['deleted_verification_codes']} "
        f"deleted_sessions={result['deleted_sessions']} "
        f"{prefix}removed_stale_boundary_cache_entries={stale_boundaries['entries']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

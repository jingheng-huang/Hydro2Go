"""Submission and monitoring of automatic calibrations on a Slurm cluster."""

from __future__ import annotations

import json
import csv
import hashlib
import importlib.util
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
import types
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from services import package_service
from server import process_control
from server.env_loader import env_int

ACTIVE_PROCESSES: dict[str, subprocess.Popen[str]] = {}
ACTIVE_LOCK = threading.Lock()
PROJECT_ROOT = Path(__file__).resolve().parents[2]
RANK_SCRIPT = PROJECT_ROOT / "src" / "rank_calibration_runs.py"
HPC_AUTOCAL_RUNNER_NAME = "hydro2go_hpc_autocalibration.sh"
# Calibration folder, run report, saved-simulation folder and launcher of a job's Runmodel.
CALIBRATION_DIR = "Run_calibration"
REPORT_FILE = "calibration_run_report.csv"
SIMU_DIR = "calibration_simu_files"
LAUNCHER = "run_calibration-linux.sh"

# Shared by the SSH monitor and the generated runner's Python wait loop. Without
# sacct --array (some Slurm releases), each task is requested explicitly so that
# compressed array records cannot hide a failed or missing worker.
SLURM_ACCOUNTING_QUERY = r'''
def query_accounting(manager, array, launcher, manifest, fields):
    ids = manager + ',' + array + (',' + launcher if launcher else '')
    arguments = ['sacct', '--array', '-n', '-X', '-P', '-j', ids, '--format=' + fields]
    result = subprocess.run(arguments, capture_output=True, text=True, timeout=30)
    unsupported = ('--array' in result.stderr and any(word in result.stderr.lower()
                   for word in ('unrecognized option', 'unknown option', 'invalid option')))
    if result.returncode and unsupported:
        match = re.fullmatch(r'([0-9]+)-([0-9]+)', str(manifest.get('agent_array_range', '')))
        first, last = map(int, match.groups()) if match else (1, 0)
        if not match:
            try:
                last = int(manifest.get('agents_num', 0))
            except (TypeError, ValueError):
                last = 0
        tasks = [array + '_' + str(i) for i in range(first, last + 1)]
        # With no usable manifest, retain the array query; completion still
        # requires the manifest and complete task accounting in the caller.
        explicit = [manager] + (tasks or [array]) + ([launcher] if launcher else [])
        arguments = ['sacct', '-n', '-X', '-P', '-j', ','.join(explicit), '--format=' + fields]
        result = subprocess.run(arguments, capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError('Slurm accounting query failed: ' + result.stderr.strip())
    return result.stdout
'''


REMOTE_CONTROL_TIMEOUT_SECONDS = max(2, env_int("HYDRO2GO_HPC_REMOTE_CONTROL_TIMEOUT_SECONDS", 60))


def storage_name(job: dict[str, Any]) -> str:
    return str(job.get("storage_name") or job.get("metadata", {}).get("storage_name") or job["job_name"])


class HpcError(RuntimeError):
    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


@dataclass
class HpcSubmissionResult:
    mode: str
    upload_method: str
    plan_path: str
    log_path: str
    result_zip_path: str | None
    remote_project_dir: str
    remote_pest_dir: str
    downloaded_output_dir: str | None
    commands: list[list[str]]
    returncodes: list[int]
    autocalibration_result: dict[str, Any] | None = None
    pending: bool = False
    manager_job_id: str | None = None
    agent_array_job_id: str | None = None
    submitted_at: int | None = None


@dataclass
class HpcMonitorResult:
    state: str
    terminal: bool
    successful: bool
    queue: list[dict[str, str]]
    accounting: list[dict[str, str]]
    manager_state: str
    agent_state: str
    elapsed: str
    report_ready: bool
    last_checked_at: int
    error: str = ""
    manager_job_id: str = ""
    agent_array_job_id: str = ""


def hpc_mode() -> str:
    return os.environ.get("HYDRO2GO_HPC_MODE", "dryrun").strip().lower() or "dryrun"


def upload_method() -> str:
    return os.environ.get("HYDRO2GO_HPC_UPLOAD_METHOD", "rsync").strip().lower() or "rsync"


def hpc_run_mode() -> str:
    return os.environ.get("HYDRO2GO_HPC_RUN_MODE", "autocali").strip().lower() or "autocali"


def smoke_run() -> bool:
    """HYDRO2GO_HPC_RUN_MODE=sphy_smoke: one SPHY run on the cluster instead of the calibration."""
    return hpc_run_mode() == "sphy_smoke"


def hpc_partition() -> str:
    return os.environ.get("HYDRO2GO_HPC_PARTITION", "").strip()


def hpc_partition_problem() -> str:
    """Real calibration needs an explicit site partition; smoke runs use no Slurm."""
    if hpc_mode() != "run" or smoke_run():
        return ""
    partition = hpc_partition()
    if not partition:
        return ("HYDRO2GO_HPC_PARTITION is not set. Configure the Slurm partition in the website .env "
                "before submitting HPC automatic calibration.")
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(?:,[A-Za-z0-9_][A-Za-z0-9_.-]*)*", partition):
        return ("HYDRO2GO_HPC_PARTITION must be a Slurm partition name or a comma-separated list of names "
                "(letters, digits, underscores, dots and hyphens; no spaces).")
    return ""


def hpc_slurm_wait_timeout_seconds() -> int:
    return max(60, env_int("HYDRO2GO_HPC_SLURM_WAIT_TIMEOUT_SECONDS", 86400))


def hpc_slurm_poll_seconds() -> int:
    return max(1, env_int("HYDRO2GO_HPC_SLURM_POLL_SECONDS", 30))


def hpc_unreachable_timeout_seconds() -> int:
    """How long the HPC may stay unreachable before monitoring stops (job -> hpc_failed, resumable)."""
    return max(60, env_int("HYDRO2GO_HPC_UNREACHABLE_TIMEOUT_SECONDS", 2 * 3600))


def smoke_timeout_seconds() -> int:
    return int(os.environ.get("HYDRO2GO_HPC_SMOKE_TIMEOUT_SECONDS", "1800"))


def cancel_job(job_id: str) -> bool:
    with ACTIVE_LOCK:
        process = ACTIVE_PROCESSES.get(job_id)
    if process is None or process.poll() is not None:
        return False
    return process_control.stop_process_tree(process)


def cancel_remote_project(job: dict[str, Any]) -> bool:
    hpc = job.get("metadata", {}).get("hpc") or {}
    remote_dir = str(hpc.get("remote_project_dir") or "").rstrip("/")
    project = storage_name(job)
    if not remote_dir:
        root = remote_root()
        if root:
            remote_dir = f"{root}/{project}"
    if not remote_dir:
        return False
    root = remote_root()
    if remote_dir == root or not remote_dir.startswith(root + "/") or remote_dir.rsplit("/", 1)[-1] != project:
        return False
    target = _ssh_target()
    if not target:
        return False
    job_ids: list[str] = []
    for key in ("manager_job_id", "agent_array_job_id"):
        value = str(hpc.get(key) or "").strip()
        if value and re.fullmatch(r"[0-9_.-]+", value):
            job_ids.append(value)
    cancel_slurm = f"scancel {' '.join(job_ids)} >/dev/null 2>&1 || true; " if job_ids else ""
    remote = ("set -o pipefail; " +
        f"project_dir={shlex.quote(remote_dir)}; " +
        r'''active_ids=$(squeue -h -u "$USER" -o '%i|%Z' | awk -F '|' -v p="$project_dir" '$2 == p || index($2,p"/") == 1 {print $1}') || exit 1; ''' +
        'if [ -n "$active_ids" ]; then scancel $active_ids || exit 1; fi; ' +
        cancel_slurm + f"pkill -TERM -f {shlex.quote(remote_dir)} || true")
    command = ["ssh", "-o", "BatchMode=yes"]
    port = os.environ.get("HYDRO2GO_HPC_SSH_PORT", "").strip()
    if port:
        command += ["-p", port]
    command += [target, remote]
    try:
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=REMOTE_CONTROL_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def remove_remote_project(job: dict[str, Any]) -> bool:
    hpc = job.get("metadata", {}).get("hpc") or {}
    remote_dir = str(hpc.get("remote_project_dir") or "").rstrip("/")
    project = storage_name(job)
    if not remote_dir:
        root = remote_root()
        if root:
            remote_dir = f"{root}/{project}"
    if not remote_dir:
        return False
    root = remote_root()
    if remote_dir == root or not remote_dir.startswith(root + "/") or remote_dir.rsplit("/", 1)[-1] != project:
        return False
    target = _ssh_target()
    if not target:
        return False
    remote = (
        f"target={shlex.quote(remote_dir)}; "
        f"pkill -TERM -f \"$target\" >/dev/null 2>&1 || true; "
        "if [ -e \"$target\" ]; then rm -rf -- \"$target\" && echo removed; else echo missing; fi"
    )
    command = ["ssh", "-o", "BatchMode=yes"]
    port = os.environ.get("HYDRO2GO_HPC_SSH_PORT", "").strip()
    if port:
        command += ["-p", port]
    command += [target, remote]
    try:
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=REMOTE_CONTROL_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def remote_root() -> str:
    # No built-in account: HYDRO2GO_HPC_REMOTE_ROOT must be set for real submissions.
    return os.environ.get("HYDRO2GO_HPC_REMOTE_ROOT", "").strip().rstrip("/")


def _ssh_target() -> str:
    target = os.environ.get("HYDRO2GO_HPC_SSH_TARGET", "").strip()
    if target:
        return target
    host = os.environ.get("HYDRO2GO_HPC_HOST", "").strip()
    user = os.environ.get("HYDRO2GO_HPC_USER", "").strip()
    if not host:
        return ""
    return f"{user}@{host}" if user else host


def remote_control_configured() -> bool:
    return bool(_ssh_target() and remote_root())


def _ssh_base_command() -> list[str]:
    target = _ssh_target()
    if not target:
        raise HpcError("HYDRO2GO_HPC_HOST or HYDRO2GO_HPC_SSH_TARGET is required for real HPC submission.")
    port = os.environ.get("HYDRO2GO_HPC_SSH_PORT", "").strip()
    command = ["ssh"]
    if port:
        command += ["-p", port]
    command.append(target)
    return command


def _remote_mkdir_command(remote_project_dir: str) -> list[str]:
    command = _ssh_base_command()
    command.append(f"mkdir -p {shlex.quote(remote_project_dir)}")
    return command


def _ssh_command(remote_project_dir: str, submit_only: bool = False, smart_tune_enabled: bool | None = None) -> list[str]:
    command = _ssh_base_command()
    if smoke_run():
        timeout = smoke_timeout_seconds()
        remote = (
            f"cd {shlex.quote(remote_project_dir)} && "
            f"HYDRO2GO_SMOKE_TIMEOUT_SECONDS={timeout} "
            f"SPHY_CONDA_ENV={shlex.quote(os.environ.get('HYDRO2GO_HPC_CONDA_ENV', 'hydro2go'))} "
            "bash hydro2go_sphy_smoke.sh"
        )
    else:
        project = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(remote_project_dir).name)[:48]
        job_prefix = os.environ.get("HYDRO2GO_HPC_JOB_NAME_PREFIX", f"Hydro2Go_{project}_").strip()
        remote_runner = f"{remote_project_dir}/{HPC_AUTOCAL_RUNNER_NAME}"
        submit_next = "yes" if smart_tune_enabled is None or smart_tune_enabled else "no"
        partition_env = f"PEST_PARTITION={shlex.quote(hpc_partition())} " if hpc_partition() else ""
        remote = (
            f"cd {shlex.quote(remote_project_dir)} && "
            f"{partition_env}"
            f"PEST_SMART_TUNE_SUBMIT_NEXT={shlex.quote(submit_next)} "
            f"PEST_JOB_NAME_PREFIX={shlex.quote(job_prefix)} "
            f"HYDRO2GO_SUBMIT_ONLY={'yes' if submit_only else 'no'} "
            f"HYDRO2GO_SLURM_WAIT_TIMEOUT_SECONDS={hpc_slurm_wait_timeout_seconds()} "
            f"HYDRO2GO_SLURM_POLL_SECONDS={hpc_slurm_poll_seconds()} "
            f"bash {shlex.quote(remote_runner)}"
        )
    command.append(remote)
    return command


# Platform binaries the Linux cluster never runs (the result packages for users
# keep them): skipped by the rsync upload, about 80 MB per job.
HPC_UPLOAD_EXCLUDES = ("*_mac", "*_mac_source.zip", "*_windows*.exe")


def _upload_command(method: str, source_dir: Path, remote_project_dir: str) -> list[str]:
    if method == "rsync":
        target = _ssh_target()
        if not target:
            target = "<HYDRO2GO_HPC_SSH_TARGET>"
        port = os.environ.get("HYDRO2GO_HPC_SSH_PORT", "").strip()
        command = ["rsync", "-az"]
        if os.environ.get("HYDRO2GO_HPC_RSYNC_DELETE", "").strip().lower() in {"1", "true", "yes"}:
            command.append("--delete")
        if port:
            command += ["-e", f"ssh -p {port}"]
        command += [f"--exclude={pattern}" for pattern in HPC_UPLOAD_EXCLUDES]
        command += [str(source_dir) + "/", f"{target}:{remote_project_dir}/"]
        return command
    if method == "scp":
        target = _ssh_target()
        if not target:
            target = "<HYDRO2GO_HPC_SSH_TARGET>"
        port = os.environ.get("HYDRO2GO_HPC_SSH_PORT", "").strip()
        command = ["scp", "-r"]
        if port:
            command += ["-P", port]
        command += [str(source_dir), f"{target}:{remote_project_dir}"]
        return command
    raise HpcError("Unsupported HYDRO2GO_HPC_UPLOAD_METHOD.", {"method": method})


def _download_output_command(method: str, remote_project_dir: str, local_output_dir: Path) -> list[str]:
    target = _ssh_target()
    if not target:
        raise HpcError("HYDRO2GO_HPC_HOST or HYDRO2GO_HPC_SSH_TARGET is required for real HPC output download.")
    remote_output_dir = f"{remote_project_dir}/Runmodel/output"
    port = os.environ.get("HYDRO2GO_HPC_SSH_PORT", "").strip()
    if method == "rsync":
        command = ["rsync", "-az"]
        if port:
            command += ["-e", f"ssh -p {port}"]
        command += [f"{target}:{remote_output_dir}/", str(local_output_dir) + "/"]
        return command
    if method == "scp":
        command = ["scp", "-r"]
        if port:
            command += ["-P", port]
        command += [f"{target}:{remote_output_dir}", str(local_output_dir)]
        return command
    raise HpcError("Output download currently supports rsync or scp.", {"method": method})


def _download_remote_file_command(method: str, remote_file: str, local_dir: Path) -> list[str]:
    target = _ssh_target()
    if not target:
        raise HpcError("HYDRO2GO_HPC_HOST or HYDRO2GO_HPC_SSH_TARGET is required for real HPC file download.")
    local_dir.mkdir(parents=True, exist_ok=True)
    port = os.environ.get("HYDRO2GO_HPC_SSH_PORT", "").strip()
    if method == "rsync":
        command = ["rsync", "-az"]
        if port:
            command += ["-e", f"ssh -p {port}"]
        command += [f"{target}:{remote_file}", str(local_dir) + "/"]
        return command
    if method == "scp":
        command = ["scp"]
        if port:
            command += ["-P", port]
        command += [f"{target}:{remote_file}", str(local_dir)]
        return command
    raise HpcError("HPC result download currently supports rsync or scp.", {"method": method})


def _download_selected_simulation_csvs_command(method: str, remote_dir: str, local_dir: Path, row_number: int) -> list[str]:
    target = _ssh_target()
    if not target:
        raise HpcError("HYDRO2GO_HPC_HOST or HYDRO2GO_HPC_SSH_TARGET is required for real HPC result download.")
    local_dir.mkdir(parents=True, exist_ok=True)
    row_text = str(row_number)
    port = os.environ.get("HYDRO2GO_HPC_SSH_PORT", "").strip()
    if method == "rsync":
        command = [
            "rsync",
            "-az",
            "--include",
            "*/",
            "--include",
            f"{row_text}_*.csv",
            "--include",
            f"{row_text}-*.csv",
            "--include",
            f"{row_text}.csv",
            "--exclude",
            "*",
        ]
        if port:
            command += ["-e", f"ssh -p {port}"]
        command += [f"{target}:{remote_dir}/", str(local_dir) + "/"]
        return command
    if method == "scp":
        ssh = ["ssh"]
        if port:
            ssh += ["-p", port]
        remote_find = (
            f"cd {shlex.quote(remote_dir)} && "
            "find . -type f "
            f"\\( -name {shlex.quote(row_text + '_*.csv')} "
            f"-o -name {shlex.quote(row_text + '-*.csv')} "
            f"-o -name {shlex.quote(row_text + '.csv')} \\) "
            "-print0 | tar --null -T - -czf -"
        )
        ssh += [target, remote_find]
        return ["bash", "-lc", f"mkdir -p {shlex.quote(str(local_dir))} && {shlex.join(ssh)} | tar -xzf - -C {shlex.quote(str(local_dir))}"]
    raise HpcError("Selected HPC result download currently supports rsync or scp.", {"method": method})


def _load_rank_module() -> Any:
    if not RANK_SCRIPT.is_file():
        raise HpcError("Rank script was not found.", {"rank_script": str(RANK_SCRIPT)})
    spec = importlib.util.spec_from_file_location("hydro2go_rank_calibration_runs", RANK_SCRIPT)
    if spec is None or spec.loader is None:
        raise HpcError("Rank script could not be loaded.", {"rank_script": str(RANK_SCRIPT)})
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SMART_TUNE_RESULT_FILES = (
    "smart_tune_summary.json", "smart_tune_state.json", "smart_tune_best_candidate.json",
    "smart_tune_best_parameters.csv", "smart_tune_runoff_parameters.csv",
    "smart_tune_compromise_parameters.csv",
    "smart_tune_final_config.cfg", "smart_tune_final_config.json",
)


def _load_launcher_module() -> Any:
    """The package launcher (package_templates/launcher/hydro2go.py): it writes calibrated values into
    model settings (ddfg/ddfdg as numbers with the relation in a comment line)."""
    path = package_service.LAUNCHER_DIR / "hydro2go.py"
    # Executed from its source: no __pycache__ may appear among the package templates.
    module = types.ModuleType("hydro2go_package_launcher")
    module.__file__ = str(path)
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), module.__dict__)
    return module


def _smart_tune_final_config(job_dir: Path, expected_row: int) -> str | None:
    """The validated text of Smart Tune's final model config, None when Smart Tune did not run."""
    source = job_dir / "Runmodel" / CALIBRATION_DIR / "smart_tune_final_config.cfg"
    if not source.is_file():
        return None
    data = source.read_bytes()
    if not data.strip() or re.search(rb"@\s*[A-Za-z_][A-Za-z0-9_]*\s*@", data):
        raise HpcError("Smart Tune final model config is empty or contains unresolved parameters.")
    manifest_path = source.with_name("smart_tune_final_config.json")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        digest = hashlib.sha256(data).hexdigest()
        if manifest["sha256"] != digest:
            raise ValueError("config checksum does not match its manifest")
        if int(manifest["selected_run_record_row"]) != int(expected_row):
            raise ValueError("config belongs to a different selected run")
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise HpcError("Cannot validate Smart Tune final model config: {}".format(exc)) from exc
    return data.decode("utf-8")


def _report_row_config(job_dir: Path, report_path: Path, row_number: int) -> str:
    """The template filled with the values of the report row RunRecordRow = row_number."""
    with report_path.open(newline="", encoding="utf-8-sig") as stream:
        rows = [row for row in csv.DictReader(stream)
                if str(row.get("RunRecordRow") or "").strip() == str(row_number)]
    if len(rows) != 1:
        raise HpcError("The calibration report has {} rows for run {}, not one.".format(len(rows), row_number))
    tune = _load_rank_module().load_utility("smart_tune_weight")
    try:
        return tune.render_report_row_config(job_dir / "Runmodel" / CALIBRATION_DIR, rows[0])
    except tune.SmartTuneError as exc:
        raise HpcError("Cannot rebuild the parameters of run {}: {}".format(row_number, exc)) from exc


def _install_selected_parameters(job_dir: Path, report_path: Path, row_number: int) -> dict[str, Any]:
    """Write the selected run's parameter values into Runmodel/standard_global.cfg (the package's
    model_settings.cfg), all other settings kept: from Smart Tune's final config when Smart Tune
    ran, otherwise from the run's row of the calibration report."""
    text = _smart_tune_final_config(job_dir, row_number)
    source = "smart_tune_final_config.cfg" if text is not None else REPORT_FILE
    if text is None:
        text = _report_row_config(job_dir, report_path, row_number)
    runmodel = job_dir / "Runmodel"
    target = runmodel / "standard_global.cfg"
    template = runmodel / CALIBRATION_DIR / "standard_global.tpl"
    if not target.is_file() or not template.is_file():
        raise HpcError("Cannot install the calibrated parameters: standard_global.cfg or standard_global.tpl is missing.")
    launcher = _load_launcher_module()
    try:
        new_text, changes = launcher.settings_with_calibrated(target.read_text(encoding="utf-8"), text, template)
    except launcher.LauncherError as exc:
        raise HpcError("Cannot install the calibrated parameters: {}".format(exc)) from exc
    backup = runmodel / "standard_global.before_calibration.cfg"
    if not backup.exists():
        shutil.copy2(target, backup)
    temporary = target.with_name("." + target.name + ".calibrated")
    temporary.write_text(new_text, encoding="utf-8")
    os.replace(temporary, target)
    return {"run_record_row": int(row_number), "source": source,
            "model_config": "Runmodel/standard_global.cfg", "backup": "Runmodel/" + backup.name,
            "changed": [{"option": name, "before": old, "after": new} for name, old, new in changes]}


def _smart_tune_selection(report_path: Path) -> dict[str, Any] | None:
    pest = report_path.parent / CALIBRATION_DIR
    candidate_file = pest / "smart_tune_best_candidate.json"
    if not candidate_file.is_file():
        return None  # Smart Tune did not run: rank the report instead.
    try:
        candidate = json.loads(candidate_file.read_text())
        summary = json.loads((pest / "smart_tune_summary.json").read_text())
        row_number = int(candidate["best_run_record_row"])
        if summary["report_digest"] != hashlib.sha256(report_path.read_bytes()).hexdigest():
            raise ValueError("Smart Tune summary belongs to a different report")
        if int(summary["best_run_record_row"]) != row_number:
            raise ValueError("Smart Tune candidate and summary disagree")
        with report_path.open(newline="", encoding="utf-8-sig") as stream:
            rows = list(csv.DictReader(stream))
        if not any(int(row["RunRecordRow"]) == row_number for row in rows):
            raise ValueError("Smart Tune candidate is absent from the report")
        if not (pest / "smart_tune_best_parameters.csv").is_file():
            raise ValueError("Smart Tune candidate parameters are missing")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise HpcError("Cannot validate Smart Tune result: {}".format(exc)) from exc
    return {"report_path": str(report_path), "row_number": row_number,
            "title": "Smart Tune selected candidate", "selection_source": "smart_tune",
            "runoff_acceptable": candidate.get("runoff_acceptable"),
            "unmet_targets": candidate.get("unmet_targets", []),
            "stop_action": summary.get("action")}


def _smart_tune_download_command(remote_pest_dir: str) -> list[str]:
    # One read-only request; missing files are left out of the bundle.
    code = ("import json,pathlib; p=pathlib.Path(" + repr(remote_pest_dir) + "); "
            "names=" + repr(SMART_TUNE_RESULT_FILES) + "; "
            "print('[hydro2go-smart-tune] '+json.dumps({n:(p/n).read_text() for n in names if (p/n).is_file()}))")
    return _ssh_base_command() + ["python3 -c " + shlex.quote(code)]


def _parse_smart_tune_bundle(stdout: str) -> dict[str, str]:
    prefix = "[hydro2go-smart-tune] "
    for line in reversed(stdout.splitlines()):
        if line.startswith(prefix):
            try:
                bundle = json.loads(line[len(prefix):])
            except json.JSONDecodeError as exc:
                raise HpcError("Invalid HPC Smart Tune JSON result.") from exc
            if (not isinstance(bundle, dict)
                    or any(name not in SMART_TUNE_RESULT_FILES or not isinstance(value, str)
                           for name, value in bundle.items())):
                raise HpcError("Invalid HPC Smart Tune result bundle.")
            return bundle
    raise HpcError("HPC Smart Tune result marker is missing.", {"output_tail": stdout[-1000:]})


def _rank_likely_best(report_path: Path) -> dict[str, Any]:
    selected = _smart_tune_selection(report_path)
    if selected is not None:
        return selected
    rank_module = _load_rank_module()
    _, reports = rank_module.find_report_files(report_path)
    if not reports:
        raise HpcError("No calibration_run_report.csv was found for ranking.", {"report_path": str(report_path)})
    report = Path(reports[0])
    _, _, rows = rank_module.read_report_metrics(report, rank_module.collect_exclude_patterns(()))
    rows, duplicate_count = rank_module.deduplicate_rows_by_parameters(rows)
    selection = rank_module.select_candidates_with_threshold_relaxation(
        rows,
        dict(rank_module.DEFAULT_SCREEN_THRESHOLDS),
        1,
    )
    candidates = selection.get("candidates") or []
    if not candidates:
        raise HpcError("Rank script did not return a likely-best candidate.", {"report_path": str(report)})
    candidate = candidates[0]
    row = candidate["row"]
    run_record = str(row.get("run_record") or "").strip()
    if not re.fullmatch(r"[1-9][0-9]*", run_record):
        raise HpcError(
            "Selected calibration run has no valid RunRecordRow; rebuild the report before selecting outputs.",
            {"report_path": str(report), "report_row": row["row"]},
        )
    return {
        "report_path": str(report),
        "row_number": int(run_record),
        "report_row": int(row["row"]),
        "title": selection.get("title") or "Likely Best",
        "matched_count": selection.get("matched_count"),
        "duplicate_count": duplicate_count,
        "rank_sum": candidate.get("rank_sum"),
        "rank_mean": candidate.get("rank_mean"),
        "thresholds": selection.get("thresholds"),
    }


def _calibration_simulation_dir(job_dir: Path) -> Path | None:
    direct = job_dir / "Runmodel" / SIMU_DIR / CALIBRATION_DIR
    if direct.is_dir():
        return direct
    root = job_dir / "Runmodel" / SIMU_DIR
    if not root.is_dir():
        return None
    matches = sorted(path for path in root.rglob(CALIBRATION_DIR) if path.is_dir())
    return matches[0] if matches else None


def _selected_csv_files(simu_dir: Path, row_number: int) -> list[Path]:
    row_text = str(row_number)
    pattern = re.compile(rf"^{re.escape(row_text)}(?:[_-]|$)")
    files = []
    for path in sorted(simu_dir.rglob("*.csv")):
        stem = path.stem
        if pattern.match(stem):
            files.append(path)
    return files


def _prepare_autocalibration_result(job: dict[str, Any]) -> dict[str, Any] | None:
    job_dir = Path(job["metadata"]["paths"]["job_dir"])
    report_path = job_dir / "Runmodel" / REPORT_FILE
    if not report_path.is_file():
        return None

    result_dir = job_dir / "Autocalibration_Result"
    selected_dir = result_dir / "results"
    if result_dir.exists():
        shutil.rmtree(result_dir)
    selected_dir.mkdir(parents=True, exist_ok=True)

    summary = _rank_likely_best(report_path)
    row_number = int(summary["row_number"])
    installed = _install_selected_parameters(job_dir, report_path, row_number)
    copied: list[str] = []
    missing_reason = ""
    simu_dir = _calibration_simulation_dir(job_dir)
    if simu_dir is None:
        missing_reason = f"Runmodel/{SIMU_DIR}/{CALIBRATION_DIR} was not found."
    else:
        for source in _selected_csv_files(simu_dir, row_number):
            target = selected_dir / source.name
            shutil.copy2(source, target)
            copied.append(str(target.relative_to(result_dir)))
        if not copied:
            missing_reason = f"No CSV file matched selected run row {row_number} in {simu_dir}."

    shutil.copy2(report_path, result_dir / REPORT_FILE)
    for name in SMART_TUNE_RESULT_FILES:
        source = report_path.parent / CALIBRATION_DIR / name
        if source.is_file():
            shutil.copy2(source, result_dir / name)
    summary.update(
        {
            "result_dir": str(result_dir),
            "selected_results": copied,
            "source_simulation_dir": str(simu_dir) if simu_dir else None,
            "missing_reason": missing_reason,
            "installed_parameters": installed,
        }
    )
    (result_dir / "selected_run_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (result_dir / "readme.txt").write_text(
        (
            "results/calibration\n"
            "===================\n\n"
            f"model_settings.cfg at the top of the package already holds the parameters of RunRecordRow "
            f"{row_number}: "
            + ("Smart Tune's final configuration (smart_tune_final_config.cfg in this folder).\n\n"
               if installed["source"] != REPORT_FILE else
               f"its row of {REPORT_FILE} (the calibration ran without Smart Tune).\n\n")
            + "results/\n"
            f"  CSV simulation result file(s) copied from the first {summary['title']} ranked PEST run "
            f"(RunRecordRow {row_number}).\n\n"
            f"{REPORT_FILE}\n"
            "  Full calibration run report used by the ranking program.\n\n"
            "selected_run_summary.json\n"
            "  Machine-readable summary of the selected row, ranking mode, and copied files.\n"
            + (f"\nNo simulation files copied: {missing_reason}\n" if missing_reason else "")
        ),
        encoding="utf-8",
    )
    return summary


def _write_sphy_smoke_script(job: dict[str, Any], job_dir: Path) -> Path:
    script_path = job_dir / "hydro2go_sphy_smoke.sh"
    script_path.write_text(
        f"""#!/bin/bash
set -u

ROOT="$(cd "$(dirname "${{BASH_SOURCE[0]}}")" && pwd)"
RUNMODEL="${{ROOT}}/Runmodel"
LOG_DIR="${{ROOT}}/logs"
mkdir -p "${{LOG_DIR}}"
LOG_FILE="${{LOG_DIR}}/hydro2go_sphy_smoke_remote.log"
exec > >(tee -a "${{LOG_FILE}}") 2>&1

echo "[hydro2go] job={job['job_name']} start=$(date -Is)"
echo "[hydro2go] target simulation years: {job['simulation_start_year']}-{job['simulation_end_year']}"

if [ ! -d "${{RUNMODEL}}" ]; then
  echo "[hydro2go] Runmodel folder not found: ${{RUNMODEL}}"
  exit 2
fi

cd "${{RUNMODEL}}"
export SPHY_RUNMODEL_ROOT="${{RUNMODEL}}"
export PYTHONPATH="${{RUNMODEL}}${{PYTHONPATH:+:${{PYTHONPATH}}}}"

if [ -f "standard_global.cfg" ]; then
  CFG_FILE="standard_global.cfg"
else
  CFG_FILE="$(find . -maxdepth 2 -type f -name 'standard_global.cfg' | head -n 1)"
fi

if [ -z "${{CFG_FILE}}" ] || [ ! -f "${{CFG_FILE}}" ]; then
  echo "[hydro2go] standard_global.cfg was not found."
  exit 3
fi

if [ ! -f "sphy.py" ]; then
  echo "[hydro2go] sphy.py was not found in ${{RUNMODEL}}."
  exit 4
fi

timeout_seconds="${{HYDRO2GO_SMOKE_TIMEOUT_SECONDS:-1800}}"
conda_env="${{SPHY_CONDA_ENV:-hydro2go}}"

if command -v conda >/dev/null 2>&1; then
  RUNNER=(conda run -n "${{conda_env}}" python sphy.py "${{CFG_FILE}}")
elif command -v python3 >/dev/null 2>&1; then
  RUNNER=(python3 sphy.py "${{CFG_FILE}}")
else
  RUNNER=(python sphy.py "${{CFG_FILE}}")
fi

echo "[hydro2go] command: ${{RUNNER[*]}}"
echo "[hydro2go] timeout seconds: ${{timeout_seconds}}"

if command -v timeout >/dev/null 2>&1; then
  timeout "${{timeout_seconds}}" "${{RUNNER[@]}}"
  rc=$?
else
  "${{RUNNER[@]}}"
  rc=$?
fi

if [ "$rc" -eq 124 ]; then
  echo "[hydro2go] stopped by timeout after ${{timeout_seconds}} seconds; partial output will be collected."
  exit 0
fi

echo "[hydro2go] finished with return code $rc"
exit "$rc"
""",
        encoding="utf-8",
    )
    script_path.chmod(0o755)
    return script_path


def _configure_remote_smart_tune(job_dir: Path, enabled: bool | None = None) -> Path:
    template_path = job_dir / "Runmodel" / CALIBRATION_DIR / "standard_global.tpl"
    if not template_path.is_file():
        raise HpcError(
            "HPC PEST configuration is missing.",
            {"template_path": str(template_path)},
        )
    if enabled is None:
        enabled = True

    text = template_path.read_text(encoding="utf-8", errors="replace")
    pattern = re.compile(r"(?im)^(\s*smart-tune-weight\s*=).*$")
    updated, count = pattern.subn(lambda match: match.group(1) + (" yes" if enabled else " no"), text)
    if count != 1:
        raise HpcError(
            "HPC PEST configuration must contain one smart-tune-weight option.",
            {"template_path": str(template_path), "match_count": count},
        )
    template_path.write_text(updated, encoding="utf-8")
    return template_path


def _write_hpc_autocalibration_runner(job_dir: Path) -> Path:
    script_path = job_dir / HPC_AUTOCAL_RUNNER_NAME
    script_path.write_text(
        r"""#!/bin/bash
set -euo pipefail

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
pest_dir="${project_dir}/Runmodel/Run_calibration"
manifest="${pest_dir}/submission_manifest.json"
report="${project_dir}/Runmodel/calibration_run_report.csv"

export PEST_SMART_TUNE_SUBMIT_NEXT="${PEST_SMART_TUNE_SUBMIT_NEXT:-no}"
cd "$pest_dir"
bash run_calibration-linux.sh

if [ ! -f "$manifest" ]; then
  echo "Error: Slurm submission manifest was not created: $manifest" >&2
  exit 1
fi

manager_job_id=$(sed -n 's/.*"manager_job_id": "\([^"]*\)".*/\1/p' "$manifest" | head -n 1)
agent_array_job_id=$(sed -n 's/.*"agent_array_job_id": "\([^"]*\)".*/\1/p' "$manifest" | head -n 1)
if [ -z "$manager_job_id" ] || [ -z "$agent_array_job_id" ]; then
  echo "Error: Slurm manager or agent-array job ID is missing from $manifest" >&2
  exit 1
fi

echo "[hydro2go] submitted Slurm jobs: ${manager_job_id},${agent_array_job_id}"
printf '[hydro2go-manifest] '
tr -d '\n' < "$manifest"
printf '\n'
if [ "${HYDRO2GO_SUBMIT_ONLY:-no}" = "yes" ]; then
  exit 0
fi

if ! command -v squeue >/dev/null 2>&1 || ! command -v sacct >/dev/null 2>&1; then
  echo "Error: squeue and sacct are required to monitor the remote calibration." >&2
  exit 1
fi

timeout_seconds="${HYDRO2GO_SLURM_WAIT_TIMEOUT_SECONDS:-86400}"
poll_seconds="${HYDRO2GO_SLURM_POLL_SECONDS:-30}"
if [ -n "${SPHY_PYTHON:-}" ]; then monitor_python="$SPHY_PYTHON"
elif [ -n "${PYTHON:-}" ]; then monitor_python="$PYTHON"
elif command -v python >/dev/null 2>&1; then monitor_python=python
elif command -v python3 >/dev/null 2>&1; then monitor_python=python3
else echo "Error: Python is required to monitor Slurm calibration." >&2; exit 1
fi
"$monitor_python" - "$project_dir" "$timeout_seconds" "$poll_seconds" <<'PY'
import getpass
import json
import re
import subprocess
import sys
import time
from pathlib import Path

project = Path(sys.argv[1])
pest = project / 'Runmodel' / 'Run_calibration'
timeout, interval = float(sys.argv[2]), max(0.01, float(sys.argv[3]))
started = time.monotonic()
terminal = {'COMPLETED', 'FAILED', 'CANCELLED', 'TIMEOUT', 'OUT_OF_MEMORY',
            'NODE_FAIL', 'PREEMPTED', 'BOOT_FAIL', 'DEADLINE'}

def load_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}

def query(arguments):
    result = subprocess.run(arguments, capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError('Slurm query failed: ' + result.stderr.strip())
    return result.stdout

# SLURM_ACCOUNTING_QUERY_HELPER

while True:
    manifest = load_json(pest / 'submission_manifest.json')
    summary = load_json(pest / 'smart_tune_summary.json')
    manager = str(manifest.get('manager_job_id', ''))
    array = str(manifest.get('agent_array_job_id', ''))
    if not all(re.fullmatch(r'[0-9]+', value) for value in (manager, array)):
        raise SystemExit('Error: current Slurm submission IDs are invalid.')
    ids = manager + ',' + array
    submission = summary.get('submission') or (summary.get('state') or {}).get('last_submission') or {}
    launcher = str(submission.get('job_id', ''))
    if re.fullmatch(r'[0-9]+', launcher):
        ids += ',' + launcher
    if time.monotonic() - started >= timeout:
        print('Error: Slurm calibration timed out after ' + str(timeout) + ' seconds.', file=sys.stderr)
        subprocess.run(['scancel', manager, array], check=False)
        raise SystemExit(124)
    match = re.fullmatch(r'1-([1-9][0-9]*)', str(manifest.get('agent_array_range', '')))
    count = int(match.group(1)) if match else int(manifest.get('agents_num', 0))
    if count < 1:
        raise SystemExit('Error: current Slurm manifest has no valid agent count.')
    expected = {manager} | {array + '_' + str(i) for i in range(1, count + 1)}
    if re.fullmatch(r'[0-9]+', launcher):
        expected.add(launcher)
    try:
        queued = query(['squeue', '-h', '-u', getpass.getuser(), '-o', '%i|%T|%Z'])
        rows = query_accounting(manager, array, launcher if re.fullmatch(r'[0-9]+', launcher) else '',
                                manifest, 'JobID,State,ExitCode')
    except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
        print('[hydro2go] accounting query will retry: ' + str(exc), flush=True)
        time.sleep(interval)
        continue
    shutdown = load_json(pest / 'agent_shutdown.json')
    if (load_json(pest / 'submission_manifest.json') != manifest
            or load_json(pest / 'smart_tune_summary.json') != summary):
        continue  # A newer Smart Tune round replaced the current manifest.
    active = []
    for line in queued.splitlines():
        parts = line.split('|', 2)
        if len(parts) == 3 and (parts[2] == str(project) or parts[2].startswith(str(project) + '/')):
            active.append(parts[0])
    if active:
        time.sleep(interval)
        continue
    accounting = {}
    for line in rows.splitlines():
        parts = [part.strip() for part in line.split('|')]
        if len(parts) >= 3 and parts[0] in expected:
            accounting[parts[0]] = (parts[1].split('+', 1)[0].split()[0], parts[2])
    claimed_stopped = set()
    report = project / 'Runmodel' / 'calibration_run_report.csv'
    round_record = (isinstance(shutdown, dict) and bool(manifest.get('round_token'))
                    and shutdown.get('manager_job_id') == manager
                    and shutdown.get('round_token') == manifest.get('round_token'))
    if not round_record and report.is_file() and report.stat().st_size:
        # The manager could not write its record (squeue did not answer): with its exit code 0 and
        # a report, the agents it cancelled do not fail the calibration.
        claimed_stopped = {value for value in expected if value.startswith(array + '_')}
    elif (round_record
            and shutdown.get('manager_exit_code') == 0
            and isinstance(shutdown.get('agent_job_ids'), list)
            and array in shutdown['agent_job_ids']
            and isinstance(shutdown.get('cancelled_job_ids'), list)):
        claimed_stopped = {value for value in shutdown['cancelled_job_ids']
                   if isinstance(value, str) and value in expected and value.startswith(array + '_')}
    manager_accounting = accounting.get(manager)
    stopped = claimed_stopped if manager_accounting == ('COMPLETED', '0:0') else set()
    for job_id, (state, code) in accounting.items():
        if (state == 'CANCELLED' and job_id in claimed_stopped
                and (manager_accounting is None or manager_accounting[0] not in terminal)):
            continue  # Wait for the successful manager's accounting to arrive.
        if state in terminal and not ((state == 'COMPLETED' and code == '0:0')
                                      or (state == 'CANCELLED' and job_id in stopped)):
            raise SystemExit('Error: Slurm job ' + job_id + ' ended as ' + state + ' (' + code + ').')
    if not expected <= accounting.keys():
        print('[hydro2go] waiting for complete Slurm accounting: ' + ids, flush=True)
        time.sleep(interval)
        continue
    if expected <= accounting.keys() and all(value[0] in terminal for value in accounting.values()):
        if not report.is_file() or not report.stat().st_size:
            raise SystemExit('Error: calibration report was not created: ' + str(report))
        break
    print('[hydro2go] waiting for complete Slurm accounting: ' + ids, flush=True)
    time.sleep(interval)
PY
echo "[hydro2go] remote calibration completed: $report"
""".replace('# SLURM_ACCOUNTING_QUERY_HELPER', SLURM_ACCOUNTING_QUERY),
        encoding="utf-8",
    )
    script_path.chmod(0o755)
    return script_path


def _write_submission_zip(job: dict[str, Any], result_zip_path: Path, plan_path: Path, log_path: Path) -> str:
    result_zip_path.parent.mkdir(parents=True, exist_ok=True)
    job_dir = Path(job["metadata"]["paths"]["job_dir"])
    with zipfile.ZipFile(result_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "README_hpc_submission.md",
            (
                f"HPC submission package for {job['job_name']}\n\n"
                "This package records the approval-time upload/run plan. In dryrun mode, "
                "no files are uploaded and run_calibration-linux.sh is not executed.\n"
            ),
        )
        for path in (plan_path, log_path):
            if path.is_file():
                zf.write(path, arcname=f"hpc/{path.name}")
        metadata_path = job_dir / "metadata" / "job_metadata.json"
        if metadata_path.is_file():
            zf.write(metadata_path, arcname="metadata/job_metadata.json")
        for rel in (
            "preprocess/" + f"{storage_name(job)}preprocess.cfg",
            "logs/preprocess.log",
            f"Runmodel/{CALIBRATION_DIR}/{LAUNCHER}",
            f"Runmodel/{CALIBRATION_DIR}/standard_global.tpl",
            f"Runmodel/{CALIBRATION_DIR}/parameter.csv",
        ):
            path = job_dir / rel
            if path.is_file():
                zf.write(path, arcname=rel)
    return str(result_zip_path)


def _write_full_job_zip(job: dict[str, Any], result_zip_path: Path) -> str:
    return package_service.build_job_package(job, result_zip_path, Path(job["metadata"]["paths"]["job_dir"]))


def _run_tracked_command(job_id: str, command: list[str], cwd: Path, timeout: int) -> subprocess.CompletedProcess[str]:
    process = subprocess.Popen(
        command,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        **process_control.popen_kwargs(),
    )
    with ACTIVE_LOCK:
        ACTIVE_PROCESSES[job_id] = process
    try:
        stdout, _ = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        cancel_job(job_id)
        stdout, _ = process.communicate(timeout=30)
        return subprocess.CompletedProcess(command, 124, stdout or "")
    finally:
        with ACTIVE_LOCK:
            if ACTIVE_PROCESSES.get(job_id) is process:
                ACTIVE_PROCESSES.pop(job_id, None)
    return subprocess.CompletedProcess(command, process.returncode, stdout or "")


def _submission_manifest_from_output(stdout: str) -> dict[str, str]:
    prefix = "[hydro2go-manifest] "
    for line in reversed(stdout.splitlines()):
        if not line.startswith(prefix):
            continue
        try:
            manifest = json.loads(line[len(prefix):])
        except json.JSONDecodeError as exc:
            raise HpcError("HPC submission manifest output was invalid.") from exc
        manager_job_id = str(manifest.get("manager_job_id") or "").strip()
        agent_array_job_id = str(manifest.get("agent_array_job_id") or "").strip()
        if manager_job_id and agent_array_job_id:
            return {
                "manager_job_id": manager_job_id,
                "agent_array_job_id": agent_array_job_id,
            }
    raise HpcError("HPC submission did not return Slurm manager and agent job IDs.")


def _safe_slurm_job_id(value: str) -> str:
    normalized = value.strip()
    if not normalized or not re.fullmatch(r"[0-9_.-]+", normalized):
        raise HpcError("Stored Slurm job ID is invalid.", {"job_id": value})
    return normalized


def _hpc_monitor_command(job: dict[str, Any]) -> list[str]:
    hpc = job.get("metadata", {}).get("hpc") or {}
    manager_job_id = _safe_slurm_job_id(str(hpc.get("manager_job_id") or ""))
    agent_array_job_id = _safe_slurm_job_id(str(hpc.get("agent_array_job_id") or ""))
    remote_project_dir = str(hpc.get("remote_project_dir") or "").rstrip("/")
    if not remote_project_dir:
        raise HpcError("Remote HPC project directory is missing from job metadata.")
    manifest = f"{remote_project_dir}/Runmodel/{CALIBRATION_DIR}/submission_manifest.json"
    summary = f"{remote_project_dir}/Runmodel/{CALIBRATION_DIR}/smart_tune_summary.json"
    shutdown = f"{remote_project_dir}/Runmodel/{CALIBRATION_DIR}/agent_shutdown.json"
    report = f"{remote_project_dir}/Runmodel/{REPORT_FILE}"
    accounting_query = "\n".join([
        'if command -v python3 >/dev/null 2>&1; then accounting_python=python3; else accounting_python=python; fi',
        '''"$accounting_python" - "$manifest" "$manager" "$agent" "$launcher" <<'ACCOUNTING_PY' ''',
        'import json, re, subprocess, sys',
        SLURM_ACCOUNTING_QUERY,
        'try:',
        '    with open(sys.argv[1]) as handle: manifest = json.load(handle)',
        '    if not isinstance(manifest, dict): manifest = {}',
        'except (OSError, ValueError): manifest = {}',
        "sys.stdout.write(query_accounting(sys.argv[2], sys.argv[3], sys.argv[4], manifest, 'JobID,State,ExitCode,Elapsed'))",
        'ACCOUNTING_PY',
    ])
    remote = "\n".join([
        "set -e -o pipefail",
        f"manifest={shlex.quote(manifest)}",
        f"summary={shlex.quote(summary)}",
        f"shutdown={shlex.quote(shutdown)}",
        f"report={shlex.quote(report)}",
        f"project_dir={shlex.quote(remote_project_dir)}",
        'before=$(cksum "$manifest" "$summary" "$shutdown" 2>/dev/null || true)',
        r'''manager=$(sed -n 's/.*"manager_job_id": "\([0-9]*\)".*/\1/p' "$manifest" 2>/dev/null | head -n 1 || true)''',
        r'''agent=$(sed -n 's/.*"agent_array_job_id": "\([0-9]*\)".*/\1/p' "$manifest" 2>/dev/null | head -n 1 || true)''',
        f'manager=${{manager:-{manager_job_id}}}',
        f'agent=${{agent:-{agent_array_job_id}}}',
        # Summary is sorted JSON: top-level submission (or last_submission in
        # state after stopping) contains the most recent launcher job ID.
        r'''launcher=$(sed -n 's/.*"job_id": "\([0-9]*\)".*/\1/p' "$summary" 2>/dev/null | tail -n 1 || true)''',
        'job_ids="$manager,$agent${launcher:+,$launcher}"',
        r'''printf '__IDS__\n%s|%s\n' "$manager" "$agent"''',
        'printf \'__LAUNCHER__\\n%s\\n\' "$launcher"',
        "printf '__ACCOUNTING__\\n'",
        # Keep ArrayJobID_TaskID, matching squeue and the manager shutdown record.
        accounting_query,
        "printf '__REPORT__\\n'",
        '''if [ -s "$report" ]; then printf 'ready\n'; else printf 'missing\n'; fi''',
        "printf '__AGENT_SHUTDOWN__\\n'",
        'cat "$shutdown" 2>/dev/null || true',
        "printf '\\n'",
        "printf '__MANIFEST__\\n'",
        'cat "$manifest" 2>/dev/null || true',
        "printf '\\n'",
        "printf '__QUEUE__\\n'",
        # Includes next-round launchers and agents, even before the manifest changes.
        'squeue -h -u "$USER" -o \'%i|%T|%M|%R|%Z\' | awk -F \'|\' -v p="$project_dir" \'$5 == p || index($5,p"/") == 1 {print $1"|"$2"|"$3"|"$4}\'',
        'after=$(cksum "$manifest" "$summary" "$shutdown" 2>/dev/null || true)',
        r'''if [ "$before" != "$after" ]; then printf '__TRANSITION__\nchanged\n'; fi''',
    ])
    command = _ssh_base_command()
    command.append(remote)
    return command


def _marked_sections(stdout: str) -> dict[str, list[str]]:
    sections = {"queue": [], "accounting": [], "report": [], "ids": [], "transition": [], "launcher": [], "agent_shutdown": [], "manifest": []}
    current = ""
    markers = {
        "__QUEUE__": "queue",
        "__ACCOUNTING__": "accounting",
        "__REPORT__": "report",
        "__IDS__": "ids",
        "__TRANSITION__": "transition",
        "__LAUNCHER__": "launcher",
        "__AGENT_SHUTDOWN__": "agent_shutdown",
        "__MANIFEST__": "manifest",
    }
    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if line in markers:
            current = markers[line]
        elif current and line:
            sections[current].append(line)
    return sections


def _unreachable_monitor_result(job: dict[str, Any], message: str) -> HpcMonitorResult:
    previous = (job.get("metadata", {}).get("hpc") or {}).get("monitor") or {}
    queue = previous.get("queue") if isinstance(previous.get("queue"), list) else []
    accounting = previous.get("accounting") if isinstance(previous.get("accounting"), list) else []
    return HpcMonitorResult(
        "unreachable",
        False,
        False,
        queue,
        accounting,
        str(previous.get("manager_state") or "unknown"),
        str(previous.get("agent_state") or "unknown"),
        str(previous.get("elapsed") or ""),
        bool(previous.get("report_ready")),
        int(time.time()),
        message,
    )


def poll_auto_calibration(job: dict[str, Any]) -> HpcMonitorResult:
    result = _poll_auto_calibration(job)
    # The remote query records the current manifest IDs, including later rounds.
    for row in result.accounting:
        if row.get("role") == "manager":
            result.manager_job_id = row["job_id"]
        elif row.get("role") == "agent":
            result.agent_array_job_id = row["job_id"]
    return result


def _poll_auto_calibration(job: dict[str, Any]) -> HpcMonitorResult:
    command = _hpc_monitor_command(job)
    try:
        result = subprocess.run(
            command,
            cwd=str(Path(job["metadata"]["paths"]["job_dir"])),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=REMOTE_CONTROL_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return _unreachable_monitor_result(
            job,
            f"HPC status query timed out after {REMOTE_CONTROL_TIMEOUT_SECONDS} seconds. Monitoring will retry automatically.",
        )
    except OSError:
        return _unreachable_monitor_result(
            job,
            "HPC status query could not connect. Monitoring will retry automatically.",
        )
    checked_at = int(time.time())
    if result.returncode != 0:
        return HpcMonitorResult(
            "unreachable", False, False, [], [], "unknown", "unknown", "", False,
            checked_at, "HPC status query returned a connection error. Monitoring will retry automatically.",
        )

    sections = _marked_sections(result.stdout or "")
    queue: list[dict[str, str]] = []
    for line in sections["queue"]:
        parts = line.split("|", 3)
        if len(parts) >= 2:
            queue.append({
                "job_id": parts[0].strip(),
                "state": parts[1].strip(),
                "elapsed": parts[2].strip() if len(parts) > 2 else "",
                "reason": parts[3].strip() if len(parts) > 3 else "",
            })
    accounting: list[dict[str, str]] = []
    for line in sections["accounting"]:
        parts = line.split("|", 3)
        if len(parts) >= 3:
            accounting.append({
                "job_id": parts[0].strip(),
                "state": parts[1].strip(),
                "exit_code": parts[2].strip(),
                "elapsed": parts[3].strip() if len(parts) > 3 else "",
            })

    hpc = job.get("metadata", {}).get("hpc") or {}
    manager_job_id = str(hpc.get("manager_job_id") or "")
    agent_array_job_id = str(hpc.get("agent_array_job_id") or "")
    if sections["ids"]:
        ids = sections["ids"][0].split("|")
        if len(ids) == 2 and all(re.fullmatch(r"[0-9]+", value) for value in ids):
            manager_job_id, agent_array_job_id = ids

    def snapshot(*args: Any) -> HpcMonitorResult:
        return HpcMonitorResult(*args, manager_job_id=manager_job_id,
                                agent_array_job_id=agent_array_job_id)
    for row in accounting:
        if row["job_id"] == manager_job_id:
            row["role"] = "manager"
        elif row["job_id"] == agent_array_job_id:
            row["role"] = "agent"

    def state_for(rows: list[dict[str, str]], job_id: str) -> str:
        states = [row["state"].split("+", 1)[0].split()[0] for row in rows if row["job_id"] == job_id or row["job_id"].startswith(job_id + "_")]
        if not states:
            return "unknown"
        if any(state == "RUNNING" for state in states):
            return "RUNNING"
        if any(state in {"PENDING", "CONFIGURING"} for state in states):
            return "PENDING"
        if all(state == "COMPLETED" for state in states):
            return "COMPLETED"
        return next((state for state in states if state != "COMPLETED"), states[0])

    active_rows = queue if queue else accounting
    manager_state = state_for(active_rows, manager_job_id)
    agent_state = state_for(active_rows, agent_array_job_id)
    elapsed = next((row.get("elapsed", "") for row in active_rows if row.get("elapsed")), "")
    report_ready = "ready" in sections["report"]
    if queue:
        states = {row["state"] for row in queue}
        state = "running" if states & {"RUNNING", "COMPLETING"} else "queued"
        return snapshot(
            state, False, False, queue, accounting, manager_state, agent_state,
            elapsed, report_ready, checked_at,
        )
    if sections["transition"]:
        return snapshot(
            "finishing", False, False, queue, accounting, manager_state,
            agent_state, elapsed, report_ready, checked_at,
        )
    if not accounting:
        return snapshot(
            "accounting_pending", False, False, queue, accounting, manager_state,
            agent_state, elapsed, report_ready, checked_at,
        )

    terminal_states = {
        "COMPLETED", "FAILED", "CANCELLED", "TIMEOUT", "OUT_OF_MEMORY",
        "NODE_FAIL", "PREEMPTED", "BOOT_FAIL", "DEADLINE",
    }
    normalized_states = [row["state"].split("+", 1)[0].split()[0] for row in accounting]
    all_terminal = all(state in terminal_states for state in normalized_states)
    # Only forgive agents the successful manager actually found still active
    # immediately before scancel. Earlier failures/cancellations remain failures.
    try:
        shutdown_record = json.loads("\n".join(sections["agent_shutdown"]))
    except (ValueError, TypeError):
        shutdown_record = {}
    if not isinstance(shutdown_record, dict):
        shutdown_record = {}
    try:
        manifest_record = json.loads("\n".join(sections["manifest"]))
    except (ValueError, TypeError):
        manifest_record = {}
    if not isinstance(manifest_record, dict):
        manifest_record = {}
    manager_succeeded = any(
        row["job_id"] == manager_job_id and state == "COMPLETED" and row["exit_code"] == "0:0"
        for state, row in zip(normalized_states, accounting)
    )
    expected_cancelled = set()
    round_record = (shutdown_record.get("manager_job_id") == manager_job_id and manifest_record.get("round_token")
                    and shutdown_record.get("round_token") == manifest_record["round_token"])
    if manager_succeeded and report_ready and not round_record:
        # The manager could not write its record (squeue did not answer): with its exit code 0 and
        # a report, the agents it cancelled do not fail the calibration.
        expected_cancelled = {row["job_id"] for row in accounting if row["job_id"].startswith(agent_array_job_id + "_")}
    elif (manager_succeeded and round_record
            and shutdown_record.get("manager_exit_code") == 0
            and isinstance(shutdown_record.get("agent_job_ids"), list)
            and agent_array_job_id in shutdown_record["agent_job_ids"]
            and isinstance(shutdown_record.get("cancelled_job_ids"), list)):
        expected_cancelled = {
            job_id for job_id in shutdown_record["cancelled_job_ids"]
            if isinstance(job_id, str) and (job_id == agent_array_job_id
                                           or job_id.startswith(agent_array_job_id + "_"))
        }

    def completed_or_stopped_agent(state: str, row: dict[str, str]) -> bool:
        if state == "COMPLETED" and row["exit_code"] == "0:0":
            return True
        return state == "CANCELLED" and row["job_id"] in expected_cancelled

    successful = all(
        completed_or_stopped_agent(state, row)
        for state, row in zip(normalized_states, accounting)
    )
    if all_terminal and not successful:
        failed = next(
            (row for state, row in zip(normalized_states, accounting) if not completed_or_stopped_agent(state, row)),
            {},
        )
        return snapshot(
            "failed", True, False, queue, accounting, manager_state, agent_state,
            elapsed, report_ready, checked_at,
            f"Slurm job {failed.get('job_id', '')} ended as {failed.get('state', 'failed')} ({failed.get('exit_code', '')}).",
        )
    required_agents = set(expected_cancelled)
    array_range = re.fullmatch(r"([0-9]+)-([0-9]+)", str(manifest_record.get("agent_array_range") or ""))
    first, last = map(int, array_range.groups()) if array_range else (1, 0)
    if last < first and re.fullmatch(r"[1-9][0-9]*", str(manifest_record.get("agents_num") or "")):
        first, last = 1, int(manifest_record["agents_num"])
    if (last < first or str(manifest_record.get("manager_job_id")) != manager_job_id
            or str(manifest_record.get("agent_array_job_id")) != agent_array_job_id):
        return snapshot(
            "accounting_pending", False, False, queue, accounting, manager_state,
            agent_state, elapsed, report_ready, checked_at,
            "Current submission manifest cannot verify all agent tasks.",
        )
    required_agents.update(f"{agent_array_job_id}_{task}" for task in range(first, last + 1))
    observed_agents = {row["job_id"] for row in accounting}
    if required_agents - observed_agents:
        return snapshot(
            "accounting_pending", False, False, queue, accounting, manager_state,
            agent_state, elapsed, report_ready, checked_at,
            "Waiting for Slurm accounting for all agent tasks.",
        )
    launcher_ready = not sections["launcher"] or any(
        row["job_id"] == sections["launcher"][0] and row["state"].split("+", 1)[0].split()[0] == "COMPLETED"
        for row in accounting
    )
    if (successful and report_ready and launcher_ready
            and manager_state == "COMPLETED" and agent_state in {"COMPLETED", "CANCELLED"}):
        return snapshot(
            "completed", True, True, queue, accounting, manager_state, agent_state,
            elapsed, report_ready, checked_at,
        )
    return snapshot(
        "finishing", False, False, queue, accounting, manager_state, agent_state,
        elapsed, report_ready, checked_at,
    )


def submit_auto_calibration(job: dict[str, Any], results_dir: Path) -> HpcSubmissionResult:
    smart_tune_enabled = job["metadata"].get("smart_tune_policy", {}).get("enabled")
    if smart_tune_enabled is None:
        smart_tune_enabled = True
    job_dir = Path(job["metadata"]["paths"]["job_dir"])
    method = upload_method()
    mode = hpc_mode()
    project = storage_name(job).replace("/", "")
    remote_project_dir = f"{remote_root()}/{project}"
    remote_pest_dir = f"{remote_project_dir}/Runmodel/{CALIBRATION_DIR}"
    run_mode = hpc_run_mode()
    smoke = run_mode == "sphy_smoke"
    log_dir = job_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    plan_path = job_dir / "metadata" / "hpc_submission_plan.json"
    log_path = log_dir / "hpc_submission.log"
    result_zip_name = (
        f"{project}_hpc_submission.zip"
        if mode == "dryrun" and not smoke
        else f"{project}.zip"
    )
    result_zip_path = results_dir / result_zip_name
    downloaded_output_dir = job_dir / "downloaded_output"
    local_report_dir = job_dir / "Runmodel"
    local_simu_dir = job_dir / "Runmodel" / SIMU_DIR / CALIBRATION_DIR
    dryrun_notes: list[str] = []
    if smoke:
        _write_sphy_smoke_script(job, job_dir)
        remote_smart_tune_template = None
        remote_runner_path = None
    else:
        template_path = job_dir / "Runmodel" / CALIBRATION_DIR / "standard_global.tpl"
        if mode == "dryrun" and not template_path.is_file():
            # Dry-run preprocessing writes no Runmodel: record the plan without
            # patching a template (a real submission would refuse here).
            remote_smart_tune_template = None
            dryrun_notes.append(
                f"Calibration template Runmodel/{CALIBRATION_DIR}/standard_global.tpl is missing (dry-run preprocessing); "
                f"the Smart Tune setting ({'yes' if smart_tune_enabled else 'no'}) was not written into it."
            )
        else:
            remote_smart_tune_template = _configure_remote_smart_tune(job_dir, smart_tune_enabled)
        remote_runner_path = _write_hpc_autocalibration_runner(job_dir)

    commands = [
        _remote_mkdir_command(remote_project_dir) if _ssh_target() else ["ssh", "<HYDRO2GO_HPC_SSH_TARGET>", f"mkdir -p {remote_project_dir!r}"],
        _upload_command(method, job_dir, remote_project_dir),
        _ssh_command(
            remote_project_dir,
            submit_only=not smoke,
            smart_tune_enabled=smart_tune_enabled,
        ) if _ssh_target() else ["ssh", "<HYDRO2GO_HPC_SSH_TARGET>", f"cd {remote_pest_dir!r} && bash {LAUNCHER}"],
    ]
    if smoke:
        commands.append(_download_output_command(method, remote_project_dir, downloaded_output_dir) if _ssh_target() else ["rsync", "-az", "<remote-output>", str(downloaded_output_dir)])
    pest_dir = job_dir / "Runmodel" / CALIBRATION_DIR
    runmodel_dir = job_dir / "Runmodel"
    plan = {
        "mode": mode,
        "run_mode": run_mode,
        "partition": hpc_partition() if remote_runner_path else None,
        "upload_method": method,
        "job_id": job["id"],
        "job_name": job["job_name"],
        "storage_name": storage_name(job),
        "local_job_dir": str(job_dir),
        "local_pest_dir": str(pest_dir),
        "local_pest_dir_exists": pest_dir.is_dir(),
        "local_runmodel_dir": str(runmodel_dir),
        "local_runmodel_dir_exists": runmodel_dir.is_dir(),
        "downloaded_output_dir": str(downloaded_output_dir) if smoke else None,
        "local_pest_report_path": str(local_report_dir / REPORT_FILE) if not smoke else None,
        "local_pest_simulation_dir": str(local_simu_dir) if not smoke else None,
        "selected_simulation_download": f"created after ranking {REPORT_FILE}" if not smoke else None,
        "remote_smart_tune_enabled": smart_tune_enabled if not smoke else None,
        "remote_smart_tune_submit_next": ("yes" if smart_tune_enabled else "no") if not smoke else None,
        "dryrun_notes": dryrun_notes,
        "remote_smart_tune_template": str(remote_smart_tune_template) if remote_smart_tune_template else None,
        "remote_runner_path": str(remote_runner_path) if remote_runner_path else None,
        "slurm_wait_timeout_seconds": hpc_slurm_wait_timeout_seconds() if remote_runner_path else None,
        "slurm_poll_seconds": hpc_slurm_poll_seconds() if remote_runner_path else None,
        "remote_project_dir": remote_project_dir,
        "remote_pest_dir": remote_pest_dir,
        "commands": commands,
        "created_at": int(time.time()),
    }
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    plan_path.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if mode == "dryrun":
        log_path.write_text(
            json.dumps(
                {
                    "mode": "dryrun",
                    "message": "HPC submission plan generated. Set HYDRO2GO_HPC_MODE=run and configure the SSH settings to execute it.",
                    "commands": commands,
                    "local_pest_dir_exists": pest_dir.is_dir(),
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        zip_path = _write_submission_zip(job, result_zip_path, plan_path, log_path)
        return HpcSubmissionResult(mode, method, str(plan_path), str(log_path), zip_path, remote_project_dir, remote_pest_dir, None, commands, [])

    if mode != "run":
        raise HpcError("Unsupported HYDRO2GO_HPC_MODE.", {"mode": mode})
    if method in {"rsync", "scp"} and not _ssh_target():
        raise HpcError("HYDRO2GO_HPC_HOST or HYDRO2GO_HPC_SSH_TARGET is required for real HPC submission.")
    if smoke:
        if not runmodel_dir.is_dir():
            raise HpcError("Runmodel is missing; run preprocessing before the SPHY smoke run.", {"runmodel_dir": str(runmodel_dir)})
        if not (runmodel_dir / "sphy.py").is_file() or not (runmodel_dir / "standard_global.cfg").is_file():
            raise HpcError(
                "Runmodel does not contain sphy.py and standard_global.cfg.",
                {"runmodel_dir": str(runmodel_dir)},
            )
    elif not pest_dir.is_dir():
        raise HpcError(f"Runmodel/{CALIBRATION_DIR} is missing; run auto-calibration preprocessing before approval.", {"pest_dir": str(pest_dir)})

    partition_problem = hpc_partition_problem()
    if partition_problem:
        raise HpcError(partition_problem, {"field": "HYDRO2GO_HPC_PARTITION"})

    completed: list[subprocess.CompletedProcess[str]] = []
    for command in commands:
        if command is commands[-1] and smoke:
            downloaded_output_dir.mkdir(parents=True, exist_ok=True)
        result = _run_tracked_command(
            job["id"],
            command,
            job_dir,
            int(os.environ.get("HYDRO2GO_HPC_TIMEOUT_SECONDS", "86400")),
        )
        completed.append(result)
        if result.returncode != 0:
            log_text = "\n\n".join("$ " + " ".join(item.args) + "\n" + (item.stdout or "") for item in completed)
            log_path.write_text(log_text, encoding="utf-8")
            raise HpcError("HPC submission command failed.", {"command": command, "returncode": result.returncode, "log_path": str(log_path)})

    log_path.write_text("\n\n".join("$ " + " ".join(item.args) + "\n" + (item.stdout or "") for item in completed), encoding="utf-8")
    if smoke:
        zip_path = _write_full_job_zip(job, result_zip_path)
        downloaded = str(downloaded_output_dir)
        autocalibration_result = None
        return HpcSubmissionResult(
            mode, method, str(plan_path), str(log_path), zip_path,
            remote_project_dir, remote_pest_dir, downloaded, commands,
            [item.returncode for item in completed], autocalibration_result,
        )

    manifest = _submission_manifest_from_output(completed[-1].stdout or "")
    submitted_at = int(time.time())
    plan["slurm"] = manifest | {"submitted_at": submitted_at}
    plan_path.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return HpcSubmissionResult(
        mode, method, str(plan_path), str(log_path), None,
        remote_project_dir, remote_pest_dir, None, commands,
        [item.returncode for item in completed], None, True,
        manifest["manager_job_id"], manifest["agent_array_job_id"], submitted_at,
    )


def finalize_auto_calibration(job: dict[str, Any], results_dir: Path) -> HpcSubmissionResult:
    job_dir = Path(job["metadata"]["paths"]["job_dir"])
    hpc = job.get("metadata", {}).get("hpc") or {}
    method = str(hpc.get("upload_method") or upload_method())
    remote_project_dir = str(hpc.get("remote_project_dir") or "").rstrip("/")
    remote_pest_dir = str(hpc.get("remote_pest_dir") or f"{remote_project_dir}/Runmodel/{CALIBRATION_DIR}")
    if not remote_project_dir:
        raise HpcError("Remote HPC project directory is missing during result finalization.")

    project = storage_name(job).replace("/", "")
    result_zip_path = results_dir / f"{project}.zip"
    local_report_dir = job_dir / "Runmodel"
    local_simu_dir = job_dir / "Runmodel" / SIMU_DIR / CALIBRATION_DIR
    plan_path = Path(str(hpc.get("plan_path") or job_dir / "metadata" / "hpc_submission_plan.json"))
    log_path = Path(str(hpc.get("log_path") or job_dir / "logs" / "hpc_submission.log"))
    remote_report = f"{remote_project_dir}/Runmodel/{REPORT_FILE}"
    report_command = _download_remote_file_command(method, remote_report, local_report_dir)
    completed: list[subprocess.CompletedProcess[str]] = []

    report_result = _run_tracked_command(
        job["id"], report_command, job_dir,
        int(os.environ.get("HYDRO2GO_HPC_TIMEOUT_SECONDS", "86400")),
    )
    completed.append(report_result)
    if report_result.returncode != 0:
        raise HpcError(
            "HPC calibration report download failed.",
            {"command": report_command, "returncode": report_result.returncode, "log_path": str(log_path)},
        )

    bundle_command = _smart_tune_download_command(remote_pest_dir)
    bundle_result = _run_tracked_command(
        job["id"], bundle_command, job_dir,
        int(os.environ.get("HYDRO2GO_HPC_TIMEOUT_SECONDS", "86400")),
    )
    completed.append(bundle_result)
    if bundle_result.returncode != 0:
        raise HpcError("HPC Smart Tune result download failed.")
    bundle = _parse_smart_tune_bundle(bundle_result.stdout)
    local_pest = local_report_dir / CALIBRATION_DIR
    local_pest.mkdir(parents=True, exist_ok=True)
    for name in SMART_TUNE_RESULT_FILES:
        target = local_pest / name
        if name in bundle:
            target.write_text(bundle[name], encoding="utf-8")
        elif target.exists():
            target.unlink()  # Do not reuse an earlier retry's candidate.

    ranked = _rank_likely_best(local_report_dir / REPORT_FILE)
    remote_simu_dir = f"{remote_project_dir}/Runmodel/{SIMU_DIR}/{CALIBRATION_DIR}"
    selected_command = _download_selected_simulation_csvs_command(
        method, remote_simu_dir, local_simu_dir, int(ranked["row_number"]),
    )
    selected_result = _run_tracked_command(
        job["id"], selected_command, job_dir,
        int(os.environ.get("HYDRO2GO_HPC_TIMEOUT_SECONDS", "86400")),
    )
    completed.append(selected_result)
    if selected_result.returncode != 0:
        raise HpcError(
            "HPC selected simulation result download failed.",
            {"command": selected_command, "returncode": selected_result.returncode, "log_path": str(log_path)},
        )

    prior_log = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""
    final_log = "\n\n".join(
        "$ " + " ".join(item.args) + "\n" + (item.stdout or "")
        for item in completed
    )
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text((prior_log.rstrip() + "\n\n" + final_log).strip() + "\n", encoding="utf-8")

    if plan_path.is_file():
        try:
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            plan = {}
    else:
        plan = {}
    commands = list(hpc.get("commands") or []) + [report_command, bundle_command, selected_command]
    plan["commands"] = commands
    plan["selected_simulation_download"] = {
        "row_number": ranked["row_number"],
        "remote_dir": remote_simu_dir,
        "local_dir": str(local_simu_dir),
        "command": selected_command,
    }
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    plan_path.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    autocalibration_result = _prepare_autocalibration_result(job)
    zip_path = (
        _write_full_job_zip(job, result_zip_path)
        if autocalibration_result
        else _write_submission_zip(job, result_zip_path, plan_path, log_path)
    )
    previous_returncodes = [int(code) for code in hpc.get("returncodes") or []]
    return HpcSubmissionResult(
        hpc_mode(), method, str(plan_path), str(log_path), zip_path,
        remote_project_dir, remote_pest_dir, None, commands,
        previous_returncodes + [item.returncode for item in completed],
        autocalibration_result,
    )

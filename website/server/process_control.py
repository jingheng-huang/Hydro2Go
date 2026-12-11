"""Build subprocesses in their own process group or session, stopped as a whole tree."""

from __future__ import annotations

import os
import re
import secrets
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

IS_WINDOWS = os.name == "nt"
# Private child-process marker, generated per build; never operator configuration.
PROCESS_TOKEN_ENV = "_HYDRO2GO_BUILD_PROCESS_TOKEN"


def start_process(command: Any, **kwargs: Any) -> subprocess.Popen[Any]:
    """Start a dedicated build group with an inherited, random ownership marker."""
    token = secrets.token_hex(32)
    environment = kwargs.get('env')
    kwargs['env'] = {**(os.environ if environment is None else environment), PROCESS_TOKEN_ENV: token}
    process = subprocess.Popen(command, **{**kwargs, **popen_kwargs()})
    process._hydro2go_ownership_token = token
    return process


def process_ownership_token(process: subprocess.Popen[Any]) -> str:
    token = getattr(process, '_hydro2go_ownership_token', '')
    return token if isinstance(token, str) and re.fullmatch(r'[a-f0-9]{64}', token) else ''


def process_started_at(pid: int) -> float | None:
    """Process creation time, rather than the reusable integer pid."""
    try:
        proc = Path(f'/proc/{pid}/stat')
        if proc.is_file():
            ticks = int(proc.read_text().rsplit(')', 1)[1].split()[19])
            boot = next(int(line.split()[1]) for line in Path('/proc/stat').read_text().splitlines()
                        if line.startswith('btime '))
            return boot + ticks / os.sysconf('SC_CLK_TCK')
        result = subprocess.run(['ps', '-o', 'lstart=', '-p', str(pid)],
                                capture_output=True, text=True, timeout=5, check=False,
                                env={**os.environ, 'LC_ALL': 'C'})
        return datetime.strptime(result.stdout.strip(), '%a %b %d %H:%M:%S %Y').timestamp()
    except (OSError, ValueError, IndexError, StopIteration, subprocess.SubprocessError):
        return None


def group_members(pgid: int) -> list[int] | None:
    """Return live group members; None means the inventory could not be read."""
    try:
        result = subprocess.run(['ps', '-axo', 'pid=,pgid=,stat='], capture_output=True,
                                text=True, timeout=5, check=False)
        if result.returncode:
            return None
        return [int(parts[0]) for line in result.stdout.splitlines()
                if len(parts := line.split()) >= 3 and int(parts[1]) == pgid
                and not parts[2].startswith('Z')]
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def process_has_token(pid: int, token: str) -> bool:
    if not re.fullmatch(r'[a-f0-9]{64}', token):
        return False
    proc = Path(f'/proc/{pid}/environ')
    try:
        if proc.is_file():
            return (PROCESS_TOKEN_ENV + '=' + token).encode() in proc.read_bytes().split(b'\0')
        # macOS exposes the environment through ps; never log this output.
        result = subprocess.run(['ps', 'eww', '-p', str(pid), '-o', 'command='],
                                capture_output=True, text=True, timeout=5, check=False)
        return result.returncode == 0 and bool(re.search(
            r'(?:^|\s)' + PROCESS_TOKEN_ENV + '=' + token + r'(?:\s|$)', result.stdout))
    except (OSError, subprocess.SubprocessError):
        return False


def owned_group_state(pgid: int, token: str) -> str:
    if pgid <= 1 or pgid == os.getpgrp():
        return 'unknown'
    members = group_members(pgid)
    if members is None:
        return 'unknown'
    if not members:
        return 'not_running'
    # A session cannot acquire unrelated processes from another session. One
    # matching member proves ownership even when other children scrub their env.
    return 'owned' if any(process_has_token(pid, token) for pid in members) else 'unknown'


def stop_owned_group(pgid: int, token: str, timeout: float) -> str:
    """Stop a token-verified group, checking ownership again before escalation.

    An empty group counts as stopped: members whose environment cannot be read may outlive the
    children that showed the token."""
    state = owned_group_state(pgid, token)
    if state != 'owned':
        return state
    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        return 'not_running'
    except OSError:
        return 'unknown'
    state = _wait_until_group_empty(pgid, timeout, 0.1)
    if state != 'running':
        return 'stopped' if state == 'empty' else 'unknown'
    # Members are left: SIGKILL only a group that still proves to be the build.
    state = owned_group_state(pgid, token)
    if state != 'owned':
        return 'stopped' if state == 'not_running' else 'unknown'
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        return 'stopped'
    except OSError:
        return 'unknown'
    state = _wait_until_group_empty(pgid, min(timeout, 1.0), 0.05)
    return 'killed' if state == 'empty' else 'unknown'


def _wait_until_group_empty(pgid: int, timeout: float, interval: float) -> str:
    """'empty', 'running' (members left at the deadline) or 'unreadable' (no inventory: the group
    was not followed without a gap, so it may no longer be the one that was signalled)."""
    deadline = time.monotonic() + timeout
    while True:
        members = group_members(pgid)
        if members is None:
            return 'unreadable'
        if not members:
            return 'empty'
        if time.monotonic() >= deadline:
            return 'running'
        time.sleep(min(interval, max(0, deadline - time.monotonic())))


def popen_kwargs() -> dict[str, Any]:
    """Extra ``subprocess.Popen`` arguments that detach the child into its own group."""
    if IS_WINDOWS:
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {"start_new_session": True}


def process_group_id(process: subprocess.Popen[Any]) -> int:
    """The id used to stop the child's tree: its pid (it leads its own group)."""
    return int(process.pid)


def stop_process_tree(process: subprocess.Popen[Any], timeout: float = 10.0) -> bool:
    """Stop ``process`` and its children (POSIX: SIGTERM then SIGKILL; Windows: taskkill /T); True when stopped."""
    if IS_WINDOWS:
        if process.poll() is not None:
            return False
        try:
            completed = subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(process.pid)],
                capture_output=True, text=True, timeout=timeout + 5, check=False,
            )
            if completed.returncode == 0:
                return True
        except (OSError, subprocess.SubprocessError) as exc:
            sys.stderr.write(f"[process_control] taskkill failed for pid {process.pid}: {exc}\n")
        try:
            process.terminate()
            return False  # Only the parent was stopped; its tree is unconfirmed.
        except Exception:
            return False
    token = process_ownership_token(process)
    if token:
        outcome = stop_owned_group(process_group_id(process), token, timeout)
        if outcome in {'stopped', 'killed'}:
            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                pass
        return outcome in {'not_running', 'stopped', 'killed'}
    # Processes not started by start_process (hpc_service transfers) carry no token: only a
    # live unreaped parent identifies its group; after it exits, ownership cannot be proven.
    if process.poll() is not None:
        return False
    try:
        if os.getpgid(process.pid) != process.pid or process.pid == os.getpgrp():
            return False
        os.killpg(process_group_id(process), signal.SIGTERM)
    except ProcessLookupError:
        return False
    except OSError:
        return False
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        members = group_members(process.pid)
        if members == []:
            process.wait(timeout=timeout)
            return True
        if members is None:
            return False
        time.sleep(min(0.1, max(0, deadline - time.monotonic())))
    # Parent exit alone does not mean its children stopped. Without a token,
    # do not escalate after losing that live parent's ownership evidence.
    if process.poll() is not None:
        return group_members(process.pid) == []
    try:
        if os.getpgid(process.pid) != process.pid:
            return False
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        return group_members(process.pid) == []
    except OSError:
        return False
    deadline = time.monotonic() + min(timeout, 1.0)
    while time.monotonic() < deadline:
        if group_members(process.pid) == []:
            process.wait(timeout=timeout)
            return True
        time.sleep(0.05)
    return False


def finish_process_tree(process: subprocess.Popen[Any], timeout: float = 10.0) -> bool:
    """Confirm the entire build ended, stopping owned leftover children if needed.

    A parent's return code alone is insufficient. An empty POSIX group can be
    confirmed even for a process without a token; any remaining group needs ownership proof.
    """
    if not IS_WINDOWS and group_members(process_group_id(process)) == []:
        return True
    return stop_process_tree(process, timeout=timeout)


_LOG_ERROR_LINE = re.compile(r"^\s*(?:\[[^\]]*\]\s*)?(?:ERROR|Error|error)\s*:\s*(\S.*)$")
_LOG_EXCEPTION_LINE = re.compile(r"^(?:[A-Za-z_][\w.]*\.)?[A-Z]\w*(?:Error|Exception)\s*:\s*(\S.*)$")
LOG_REASON_TAIL_BYTES = 200_000
LOG_REASON_MAX_CHARS = 300
# The wrapper a failed sub-step raises in the build; the line before it says what went wrong.
_LOG_WRAPPER_LINE = re.compile(r"run_preprocess\.sh failed|build workflow stopped")


# Build messages written for modellers (they name files of the build folder) and what a website user can
# change instead. The frontend translates these sentences (app.js localizeMessage).
USER_REASONS = (
    (re.compile(r"^IHU basin quality check failed"),
     "The model grid cannot follow this basin outline closely enough. Choose a finer Model Resolution or an "
     "outlet further downstream (a larger basin); with Small glacier basins set to Off, the default MERIT "
     "native flow directions may give an outline the grid can follow."),
)


def failure_reason_from_log(log_path: str | os.PathLike[str] | None) -> str:
    """One line saying why a build failed: the last ``Error:`` message of the log, else the last exception line."""
    if not log_path:
        return ""
    try:
        with Path(log_path).open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - LOG_REASON_TAIL_BYTES))
            lines = handle.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    reason = ""
    # Keep the actionable source/date instead of a later subprocess wrapper.
    precipitation_error = re.compile(r"^\w*(?:Error|Exception): ((?:GEE precipitation|Precipitation|CHELSA prec|GEE temperature|Temperature): .+)$")
    for pattern in (precipitation_error, _LOG_ERROR_LINE, _LOG_EXCEPTION_LINE):
        for line in reversed(lines):
            match = pattern.match(line)
            if match and not _LOG_WRAPPER_LINE.search(match.group(1)):
                reason = match.group(1).strip()
                break
        if reason:
            break
    reason = reason.rstrip(":;, ").strip()
    if reason == "Outlet table problems":
        # The problems (bad runoff dates, ...) are the lines under the heading.
        start = max(i for i, line in enumerate(lines) if reason in line) + 1
        problems = []
        for line in lines[start:]:
            if not line.startswith((" ", "\t")):
                break
            problems.append(re.sub(r"^outlet [^:]+: ", "", line.strip()))
        if problems:
            reason = " ".join(problems)
    reason = next((advice for pattern, advice in USER_REASONS if pattern.match(reason)), reason)
    if len(reason) > LOG_REASON_MAX_CHARS:
        reason = reason[:LOG_REASON_MAX_CHARS].rstrip() + "..."
    return reason


def failure_message(what: str, returncode: int, log_path: str | os.PathLike[str] | None) -> str:
    """Message of a failed build for the job owner: the reason from the log when there is one."""
    reason = failure_reason_from_log(log_path)
    if reason:
        return f"{reason} ({what} stopped with return code {returncode})."
    return f"{what} failed with return code {returncode}."

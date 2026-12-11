"""Create the manager and agent folders of a parallel PEST++ GLM run and start them.

Environment variables (all optional; defaults in brackets):
  SPHY_CONDA_ENV                        conda environment activated in Slurm jobs [hydro2go]
  PEST_PARTITION                        Slurm partition (also the launcher's `partition`) [launcher value]
  PEST_SUBMIT_BACKEND                   auto | slurm | local; local runs manager+agents on this machine [auto]
  PEST_MANAGER_SUBMIT                   sbatch | nohup: how the manager is started on Slurm [sbatch]
  PEST_SBATCH_TIME                      Slurm --time of manager/agent/next-round jobs [50:10:00]
  PEST_SBATCH_MEM                       Slurm --mem of those jobs, e.g. 8G (unset = cluster default) [unset]
  PEST_JOB_NAME_PREFIX                  prefix of the Slurm job names [empty]
  PEST_MAX_AUTO_AGENTS                  cap of agents_num=auto [unset]
  PEST_GLM_JACOBIAN_BATCH_FACTOR        agents_num=auto: multiple of the adjustable parameter count [1]
  PEST_GLM_LAMBDA_EDGE_BUFFER           agents_num=auto: spare agents for lambda batches [6]
  PEST_GLM_INCLUDE_LAMBDA_BATCH_IN_AUTO yes: size auto agents for the lambda batch too [no]
  PEST_AGENT_MANAGER_WAIT_SECONDS       how long an agent waits for the manager [1800]
  PEST_SUBMIT_RETRIES / PEST_SUBMIT_RETRY_SECONDS   sbatch retries and pause [3 / 5]
  PEST_LOCAL_MANAGER_STARTUP_SECONDS    local backend: wait before agents start [10]
  PEST_LOCAL_PROGRESS_INTERVAL_SECONDS  local backend: progress print interval [30]
  PEST_LOCAL_AGENT_EXIT_SECONDS         local backend: time the agents get to exit after the manager [120]
  PEST_SMART_TUNE_SUBMIT_NEXT           no: Smart Tune after-round does not submit the next round [yes]
  SPHY_RUNMODEL_ROOT                    set by the launcher: the Runmodel folder (model code, utilities)
"""

import shutil
import os
import csv
import json
import subprocess
import time
import sys
import socket
import platform
import re
import uuid

PCR_CONDA_ENV = os.environ.get('SPHY_CONDA_ENV', 'hydro2go')
MANAGER_SUBMIT_MODE = os.environ.get('PEST_MANAGER_SUBMIT', 'sbatch').strip().lower()
AGENT_MANAGER_WAIT_SECONDS = int(os.environ.get('PEST_AGENT_MANAGER_WAIT_SECONDS', '1800'))
MAX_AUTO_AGENTS = os.environ.get('PEST_MAX_AUTO_AGENTS', '').strip()
SUBMIT_RETRIES = int(os.environ.get('PEST_SUBMIT_RETRIES', '3'))
SUBMIT_RETRY_SECONDS = int(os.environ.get('PEST_SUBMIT_RETRY_SECONDS', '5'))
LOCAL_MANAGER_STARTUP_SECONDS = int(os.environ.get('PEST_LOCAL_MANAGER_STARTUP_SECONDS', '10'))
LOCAL_PROGRESS_INTERVAL_SECONDS = int(os.environ.get('PEST_LOCAL_PROGRESS_INTERVAL_SECONDS', '30'))
# After a manager that finished well the agents exit by themselves; this long they get for it.
LOCAL_AGENT_EXIT_SECONDS = int(os.environ.get('PEST_LOCAL_AGENT_EXIT_SECONDS', '120'))
GLM_LAMBDA_EDGE_BUFFER = int(os.environ.get('PEST_GLM_LAMBDA_EDGE_BUFFER', '6'))
GLM_JACOBIAN_BATCH_FACTOR = int(os.environ.get('PEST_GLM_JACOBIAN_BATCH_FACTOR', '1'))
GLM_INCLUDE_LAMBDA_BATCH = os.environ.get(
    'PEST_GLM_INCLUDE_LAMBDA_BATCH_IN_AUTO',
    'no',
).strip().lower() in ('1', 'true', 'yes', 'y', 'on')
JOB_NAME_PREFIX = re.sub(r'[^A-Za-z0-9_.-]+', '_', os.environ.get('PEST_JOB_NAME_PREFIX', '').strip())
SMART_TUNE_SUBMIT_NEXT = os.environ.get('PEST_SMART_TUNE_SUBMIT_NEXT', 'yes').strip().lower()
ROUND_TOKEN_FILE = 'round_token.txt'
# Slurm walltime for manager and agent jobs (sbatch --time format).
SBATCH_TIME = os.environ.get('PEST_SBATCH_TIME', '50:10:00').strip() or '50:10:00'
# Optional Slurm memory request (sbatch --mem format, e.g. 8G); unset = the cluster's default.
SBATCH_MEM = os.environ.get('PEST_SBATCH_MEM', '').strip()


def is_windows_platform():
    return os.name == 'nt'


def is_macos_platform():
    return platform.system().lower() == 'darwin'


def pestpp_program_candidates():
    """PEST++ GLM executable names, the one of this platform first."""
    win_name, linux_name, mac_name, plain_name = (
        'pestpp-glm_windows.exe', 'pestpp-glm_linux', 'pestpp-glm_mac', 'pestpp-glm')
    if is_windows_platform():
        return [win_name, plain_name, linux_name, mac_name]
    if is_macos_platform():
        return [mac_name, plain_name, linux_name, win_name]
    return [linux_name, plain_name, mac_name, win_name]


def resolve_pestpp_programme(pest_path):
    for candidate in pestpp_program_candidates():
        if os.path.isfile(os.path.join(pest_path, candidate)):
            return candidate
    raise FileNotFoundError('No PEST++ GLM executable found under {}'.format(pest_path))


def list_pestpp_files(pest_path):
    wanted = set(pestpp_program_candidates())
    return [f for f in os.listdir(pest_path) if f in wanted]


def list_tsproc_files(pest_path):
    wanted = ('tsproc_linux', 'tsproc_mac', 'tsproc', 'tsproc_windows64.exe', 'tsproc_windows32.exe')
    return [f for f in wanted if os.path.isfile(os.path.join(pest_path, f))]


def local_run_command(folder):
    if is_windows_platform():
        cmd_path = os.path.join(folder, 'runpest.cmd')
        if os.path.isfile(cmd_path):
            return ['cmd.exe', '/c', cmd_path]
    return ['./runpest.sh']


def clean_arg(value):
    return str(value).strip().strip('"').strip("'")


def is_adjustable_partrans(partrans):
    return str(partrans).strip().lower() not in ('fixed', 'tied')


def parse_external_parameter_csv(pst_path, filename):
    csv_path = filename.strip().strip('"').strip("'")
    if not os.path.isabs(csv_path):
        csv_path = os.path.join(os.path.dirname(pst_path), csv_path)
    count = 0
    with open(csv_path, newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        lower_names = {name.lower(): name for name in (reader.fieldnames or [])}
        partrans_field = lower_names.get('partrans')
        for row in reader:
            if partrans_field is None or is_adjustable_partrans(row.get(partrans_field, '')):
                count += 1
    return count


def count_adjustable_parameters(pst_path):
    with open(pst_path, 'r', encoding='utf-8', errors='replace') as f:
        lines = f.readlines()

    for index, line in enumerate(lines):
        stripped = line.strip()
        lower = stripped.lower()
        if not lower.startswith('* parameter data'):
            continue

        if 'external' in lower:
            for next_line in lines[index + 1:]:
                filename = next_line.strip()
                if filename and not filename.startswith('#'):
                    return parse_external_parameter_csv(pst_path, filename)
            raise ValueError('parameter data external section has no filename')

        count = 0
        for next_line in lines[index + 1:]:
            candidate = next_line.strip()
            if not candidate or candidate.startswith('#'):
                continue
            if candidate.startswith('*'):
                break
            parts = candidate.split()
            if not parts or parts[0].lower() == 'parnme':
                continue
            if len(parts) >= 2 and is_adjustable_partrans(parts[1]):
                count += 1
        return count

    raise ValueError('could not find * parameter data section in {}'.format(pst_path))


def parse_pestpp_int_option(pst_path, option_name, default=0):
    option_name = option_name.lower()
    with open(pst_path, 'r', encoding='utf-8', errors='replace') as f:
        for line in f:
            stripped = line.strip()
            if not stripped or stripped.startswith(('#', '*')):
                continue
            lower = stripped.lower()
            value = None
            if lower.startswith('++'):
                body = stripped[2:].strip()
                if body.lower().startswith(option_name):
                    value = body.split('(', 1)[1].split(')', 1)[0] if '(' in body else body.split(None, 1)[1]
            elif lower.startswith(option_name):
                parts = stripped.split(None, 1)
                if len(parts) > 1:
                    value = parts[1]
            if value is not None:
                return int(float(value.strip().split(',')[0]))
    return default


def parse_pestpp_list_option(pst_path, option_name, default):
    option_name = option_name.lower()
    with open(pst_path, 'r', encoding='utf-8', errors='replace') as f:
        for line in f:
            stripped = line.strip()
            if not stripped or stripped.startswith(('#', '*')):
                continue
            lower = stripped.lower()
            value = None
            if lower.startswith('++'):
                body = stripped[2:].strip()
                if body.lower().startswith(option_name):
                    value = body.split('(', 1)[1].split(')', 1)[0] if '(' in body else body.split(None, 1)[1]
            elif lower.startswith(option_name):
                parts = stripped.split(None, 1)
                if len(parts) > 1:
                    value = parts[1]
            if value is None:
                continue
            values = [item.strip() for item in value.strip().strip('()').split(',')]
            values = [item for item in values if item]
            return values or list(default)
    return list(default)


def resolve_agents_num(raw_agents_num, pst_path):
    """agents_num as a positive integer; auto = the GLM Jacobian batch size."""
    raw_agents_num = clean_arg(raw_agents_num)
    if raw_agents_num.lower() != 'auto':
        resolved = int(raw_agents_num)
        if resolved <= 0:
            raise ValueError('agents_num must be a positive integer or auto')
        return resolved

    parameter_count = count_adjustable_parameters(pst_path)
    if GLM_LAMBDA_EDGE_BUFFER < 0:
        raise ValueError('PEST_GLM_LAMBDA_EDGE_BUFFER must be zero or positive')
    if GLM_JACOBIAN_BATCH_FACTOR < 1:
        raise ValueError('PEST_GLM_JACOBIAN_BATCH_FACTOR must be one or greater')
    glm_num_reals = parse_pestpp_int_option(pst_path, 'glm_num_reals', 0)
    lambdas = parse_pestpp_list_option(pst_path, 'lambdas', ['0.1', '1', '10', '100', '1000'])
    scale_factors = parse_pestpp_list_option(pst_path, 'lambda_scale_fac', ['0.75', '1.0', '1.1'])
    base_jacobian_batch = parameter_count + max(1, glm_num_reals)
    finite_difference_batch = parameter_count * GLM_JACOBIAN_BATCH_FACTOR
    jacobian_batch = max(base_jacobian_batch, finite_difference_batch)
    lambda_count_with_edge_buffer = max(1, len(lambdas) + GLM_LAMBDA_EDGE_BUFFER)
    lambda_batch = lambda_count_with_edge_buffer * max(1, len(scale_factors))
    if GLM_INCLUDE_LAMBDA_BATCH:
        resolved = max(jacobian_batch, lambda_batch)
        lambda_policy = 'included in auto sizing'
    else:
        resolved = jacobian_batch
        lambda_policy = 'reported only; not included in default auto sizing'
    reason = 'jacobian batch {} = max(base {} = adjustable parameters ({}) + max(1, glm_num_reals {}), finite-difference {} = adjustable parameters * {}); lambda trial batch {} = ({} configured lambdas + {} edge buffer) * {} scale factors, {}'.format(
        jacobian_batch,
        base_jacobian_batch,
        parameter_count,
        glm_num_reals,
        finite_difference_batch,
        GLM_JACOBIAN_BATCH_FACTOR,
        lambda_batch,
        len(lambdas),
        GLM_LAMBDA_EDGE_BUFFER,
        len(scale_factors),
        lambda_policy,
    )

    if MAX_AUTO_AGENTS:
        max_auto = int(MAX_AUTO_AGENTS)
        if max_auto <= 0:
            raise ValueError('PEST_MAX_AUTO_AGENTS must be a positive integer')
        if resolved > max_auto:
            print('agents_num=auto resolved to {}, capped to PEST_MAX_AUTO_AGENTS={}'.format(resolved, max_auto))
            resolved = max_auto

    if resolved <= 0:
        raise ValueError('agents_num=auto resolved to a non-positive value')

    print('agents_num=auto resolved to {} ({})'.format(resolved, reason))
    print('Make sure the selected backend has at least {} available cores/jobs before submitting.'.format(resolved))
    return resolved


def shell_quote(value):
    return "'" + str(value).replace("'", "'\"'\"'") + "'"


def parse_sbatch_job_id(output):
    for line in reversed(output.splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith('submitted batch job '):
            return stripped.split()[-1]
        token = stripped.split(';', 1)[0].split()[0]
        if token and token.split('_', 1)[0].isdigit():
            return token
    raise RuntimeError('could not parse sbatch job id from output: {}'.format(output))


def submit_sbatch(command, label):
    last_output = ''
    for attempt in range(1, SUBMIT_RETRIES + 1):
        submit = subprocess.run(
            command,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        output = submit.stdout.strip()
        if output:
            print(output)
        if submit.returncode == 0:
            job_id = parse_sbatch_job_id(output)
            print('{} sent to cluster -- sbatch job id {} --'.format(label, job_id))
            return job_id

        last_output = output
        print(
            'sbatch submit failed for {} (attempt {}/{}).'.format(
                label,
                attempt,
                SUBMIT_RETRIES,
            ),
            file=sys.stderr,
        )
        if attempt < SUBMIT_RETRIES:
            time.sleep(SUBMIT_RETRY_SECONDS)

    raise RuntimeError(
        'failed to submit {} after {} attempt(s): {}'.format(
            label,
            SUBMIT_RETRIES,
            last_output,
        )
    )


def resolve_submit_backend(raw_backend, sending_jobs):
    backend = clean_arg(raw_backend or 'auto').lower()
    if backend in ('sbatch', 'cluster'):
        backend = 'slurm'
    if backend in ('wsl', 'linux-local', 'local'):
        backend = 'local'
    if backend not in ('auto', 'slurm', 'local'):
        raise ValueError('submit_backend must be auto, slurm, or local')

    if backend == 'auto':
        backend = 'slurm' if shutil.which('sbatch') else 'local'

    if clean_arg(sending_jobs).lower() == 'yes' and backend == 'slurm' and not shutil.which('sbatch'):
        raise RuntimeError('submit_backend=slurm requested, but sbatch was not found')

    return backend


def choose_local_port(base_port):
    base_port = clean_arg(base_port).lower()
    if base_port != 'auto':
        port = int(base_port)
        if port < 1024 or port > 65535:
            raise ValueError('port_number must be between 1024 and 65535, or auto')
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(('127.0.0.1', port))
        return port

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def terminate_processes(processes):
    for process, _label, _log_handle in processes:
        if process.poll() is None:
            if is_windows_platform():
                # cmd.exe /c runpest.cmd: terminate() would leave the PEST++ program running.
                subprocess.run(['taskkill', '/T', '/F', '/PID', str(process.pid)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                process.terminate()
    for process, _label, _log_handle in processes:
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()


def close_log_handles(processes):
    for _process, _label, log_handle in processes:
        try:
            log_handle.close()
        except Exception:
            pass


def read_log_tail(path, max_bytes=65536):
    if not os.path.isfile(path):
        return ''
    try:
        with open(path, 'rb') as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - max_bytes), os.SEEK_SET)
            return f.read().decode('utf-8', errors='replace')
    except OSError:
        return ''


def shorten_log_line(line, limit=120):
    text = ' '.join(str(line).strip().split())
    if len(text) <= limit:
        return text
    return text[:limit - 3] + '...'


def latest_manager_progress(manager_log_path):
    text = read_log_tail(manager_log_path)
    pattern = re.compile(
        r'runs\(C\s*(\d+)\s*\|F\s*(\d+)\s*\|T\s*(\d+)\s*\)\s*'
        r'agents\(R\s*(\d+)\s*\|W\s*(\d+)\s*\|U\s*(\d+)\s*\)'
    )
    for line in reversed(text.splitlines()):
        match = pattern.search(line)
        if match:
            c_runs, f_runs, t_runs, r_agents, w_agents, u_agents = match.groups()
            return 'runs C{}/F{}/T{}; agents R{}/W{}/U{}'.format(
                c_runs,
                f_runs,
                t_runs,
                r_agents,
                w_agents,
                u_agents,
            )
    return None


def latest_pest_log_message(manager_dir):
    text = read_log_tail(os.path.join(manager_dir, 'pest.log'))
    for line in reversed(text.splitlines()):
        if not line.strip() or line.lower().startswith('time,elapsed_seconds,message'):
            continue
        parts = line.split(',', 2)
        if len(parts) == 3:
            return shorten_log_line(parts[2], 90)
        return shorten_log_line(line, 90)
    return None


def latest_agent_activity(agent_log_paths):
    for label, log_path in agent_log_paths:
        text = read_log_tail(log_path, max_bytes=32768)
        for line in reversed(text.splitlines()):
            if 'received parameters' not in line:
                continue
            match = re.search(r'run_id=([^,\s]+).*info_txt=([^)]+)\)', line)
            if match:
                info = shorten_log_line(match.group(2), 55)
                return '{}: running run_id={} {}'.format(label, match.group(1), info)
            return '{}: {}'.format(label, shorten_log_line(line, 90))
    return None


def recent_error_hint(log_paths):
    markers = ('Traceback', 'RuntimeError', 'ValueError', 'FileNotFoundError', 'ERROR:', '== ERROR')
    for label, log_path in log_paths:
        text = read_log_tail(log_path, max_bytes=32768)
        for line in reversed(text.splitlines()):
            if any(marker in line for marker in markers):
                return '{} warning: {}'.format(label, shorten_log_line(line, 100))
    return None


def print_local_progress(manager_dir, manager_log_path, agent_log_paths):
    if LOCAL_PROGRESS_INTERVAL_SECONDS <= 0:
        return
    parts = []
    manager_progress = latest_manager_progress(manager_log_path)
    if manager_progress:
        parts.append('manager: {}'.format(manager_progress))
    else:
        parts.append('manager: waiting for progress log')

    pest_message = latest_pest_log_message(manager_dir)
    if pest_message:
        parts.append('pest: {}'.format(pest_message))

    agent_activity = latest_agent_activity(agent_log_paths)
    if agent_activity:
        parts.append(agent_activity)

    error_hint = recent_error_hint([('manager', manager_log_path)] + agent_log_paths)
    if error_hint:
        parts.append(error_hint)

    print('[PEST progress {}] {}'.format(time.strftime('%H:%M:%S'), ' | '.join(parts)), flush=True)


def run_local_submission(
    manager_dir,
    agent_dirs,
    manager_host_file,
    submission_manifest_file,
    submission_manifest,
    base_port_value,
):
    local_port = choose_local_port(base_port_value)
    manager_endpoint = '127.0.0.1:{}'.format(local_port)
    processes = []

    print('submit_backend=local: starting PEST++ manager and agents on this machine.')
    print('manager endpoint: {}'.format(manager_endpoint))

    try:
        env = os.environ.copy()
        env['PEST_PORT'] = str(local_port)
        manager_log_path = os.path.join(manager_dir, 'manager_local.log')
        manager_log = open(manager_log_path, 'w')
        manager_process = subprocess.Popen(
            local_run_command(manager_dir),
            cwd=manager_dir,
            env=env,
            stdout=manager_log,
            stderr=subprocess.STDOUT,
        )
        processes.append((manager_process, 'manager', manager_log))
        time.sleep(LOCAL_MANAGER_STARTUP_SECONDS)
        if manager_process.poll() is not None:
            raise RuntimeError(
                'local manager exited early with code {}. See {}'.format(
                    manager_process.returncode,
                    manager_log_path,
                )
            )

        with open(manager_host_file, 'w') as f:
            f.write(manager_endpoint + '\n')

        agent_processes = []
        agent_log_paths = []
        for index, agent_dir in enumerate(agent_dirs, start=1):
            agent_log_path = os.path.join(agent_dir, 'agent_local.log')
            agent_log = open(agent_log_path, 'w')
            process = subprocess.Popen(
                local_run_command(agent_dir),
                cwd=agent_dir,
                stdout=agent_log,
                stderr=subprocess.STDOUT,
            )
            label = 'agent{}'.format(index)
            processes.append((process, label, agent_log))
            agent_processes.append((process, label, agent_log_path))
            agent_log_paths.append((label, agent_log_path))
            time.sleep(0.2)

        failures = []
        reported_agents = set()
        reported_manager = False
        manager_done_time = None
        next_progress_time = 0
        progress_sleep_seconds = max(5, min(LOCAL_PROGRESS_INTERVAL_SECONDS, 30))

        while True:
            now = time.time()
            if LOCAL_PROGRESS_INTERVAL_SECONDS > 0 and now >= next_progress_time:
                print_local_progress(manager_dir, manager_log_path, agent_log_paths)
                next_progress_time = now + LOCAL_PROGRESS_INTERVAL_SECONDS

            all_agents_done = True
            for process, label, log_path in agent_processes:
                returncode = process.poll()
                if returncode is None:
                    all_agents_done = False
                    continue
                if label not in reported_agents:
                    print('local PEST++ {} finished with code {}. Log: {}'.format(
                        label,
                        returncode,
                        log_path,
                    ), flush=True)
                    reported_agents.add(label)
                    if returncode != 0:
                        failures.append('{}={} ({})'.format(label, returncode, log_path))

            manager_returncode = manager_process.poll()
            manager_done = manager_returncode is not None
            if manager_done and not reported_manager:
                print('local PEST++ manager finished with code {}. Log: {}'.format(
                    manager_returncode,
                    manager_log_path,
                ), flush=True)
                reported_manager = True
                if manager_returncode != 0:
                    failures.append('manager={} ({})'.format(manager_returncode, manager_log_path))

            if all_agents_done and manager_done:
                break
            # The agents of a manager that is gone poll for it for ever: never wait for them.
            if manager_done:
                manager_done_time = manager_done_time or now
                if manager_returncode != 0 or now - manager_done_time >= LOCAL_AGENT_EXIT_SECONDS:
                    terminate_processes([entry for entry in processes if entry[1] != 'manager'])
                    break

            time.sleep(progress_sleep_seconds)

        print_local_progress(manager_dir, manager_log_path, agent_log_paths)

        if failures:
            hint = recent_error_hint(agent_log_paths)
            raise RuntimeError('local PEST++ run failed: {}{}'.format(
                ', '.join(failures), '\n' + hint if hint else ''))

        submission_manifest['status'] = 'finished'
        submission_manifest['local_endpoint'] = manager_endpoint
        write_submission_manifest(submission_manifest_file, submission_manifest)
        print('local PEST++ run finished. Manifest: {}'.format(submission_manifest_file))
    except KeyboardInterrupt:
        terminate_processes(processes)
        raise
    except Exception:
        terminate_processes(processes)
        raise
    finally:
        close_log_handles(processes)


def write_submission_manifest(path, manifest):
    manifest['updated_at'] = time.strftime('%Y-%m-%dT%H:%M:%S%z')
    with open(path, 'w') as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
        f.write('\n')


def normalize_shell_scripts(paths):
    for path in paths:
        try:
            subprocess.run(['dos2unix', path], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except FileNotFoundError:
            pass
        try:
            subprocess.run(['chmod', '+x', path], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except FileNotFoundError:
            pass


def write_sbatch_script(path, job_name, body_lines, partition, array_range=None, output_pattern='%x-%j.out'):
    full_job_name = '{}{}'.format(JOB_NAME_PREFIX, job_name)
    with open(path, 'wt') as f:
        f.write('#!/bin/bash\n')
        f.write('#SBATCH --job-name={}\n'.format(full_job_name))
        f.write('#SBATCH --output={}\n'.format(output_pattern))
        f.write('#SBATCH --time={}\n'.format(SBATCH_TIME))
        if SBATCH_MEM:
            f.write('#SBATCH --mem={}\n'.format(SBATCH_MEM))
        f.write('#SBATCH --nodes=1\n')
        f.write('#SBATCH --ntasks-per-node=1\n')
        # A blank partition leaves the choice to the cluster's default partition;
        # an empty "--partition=" line would make sbatch reject the script.
        if str(partition or '').strip():
            f.write('#SBATCH --partition={}\n'.format(str(partition).strip()))
        if array_range is not None:
            f.write('#SBATCH --array={}\n'.format(array_range))
        f.write('\n')
        f.write('set -e\n')
        f.write('source ~/.bashrc\n')
        f.write('conda activate {}\n'.format(PCR_CONDA_ENV))
        f.write('if [ -n "${CONDA_PREFIX:-}" ] && [ -d "${CONDA_PREFIX}/lib" ]; then export LD_LIBRARY_PATH="${CONDA_PREFIX}/lib${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"; fi\n')
        f.write('\n')
        for line in body_lines:
            f.write(line)

def update_config(file_path, section, updates, skip_lines=0):
    """Set options in one section of a PEST template/cfg copy, keeping every other
    line (comments, blank lines, the `ptf @` header) byte for byte."""
    with open(file_path, 'r', encoding='utf-8', errors='replace') as handle:
        lines = handle.readlines()
    section_re = re.compile(r'^\s*\[([^\]]+)\]\s*$')
    pending = dict(updates)
    out = []
    current = None
    for index, line in enumerate(lines):
        match = section_re.match(line)
        if match:
            if current == section and pending:
                out.extend('{} = {}\n'.format(k, v) for k, v in pending.items())
                pending.clear()
            current = match.group(1).strip()
            out.append(line)
            continue
        if current == section and index >= skip_lines:
            key = line.split('=', 1)[0].strip() if '=' in line else None
            if key in pending:
                out.append('{} = {}\n'.format(key, pending.pop(key)))
                continue
        out.append(line)
    if pending:
        if current != section:
            out.append('\n[{}]\n'.format(section))
        out.extend('{} = {}\n'.format(k, v) for k, v in pending.items())
    with open(file_path, 'w', encoding='utf-8') as handle:
        handle.writelines(out)


def round_token_check_lines(round_token_file, round_token, task='agent'):
    """End a stale task before it touches another round's recreated folders."""
    return [
        'round_token={}\n'.format(shell_quote(round_token)),
        'current_round_token=$(head -n 1 {} 2>/dev/null | tr -d "[:space:]" || true)\n'.format(shell_quote(round_token_file)),
        'if [ "$current_round_token" != "$round_token" ]; then\n',
        '  echo "Stale {} task from an earlier PEST round (token $round_token, current ${{current_round_token:-none}}); exiting without running."\n'.format(task),
        '  exit 0\n',
        'fi\n',
    ]


def parse_args(argv=None):
    """Positional command line of run_calibration-*."""
    import argparse
    parser = argparse.ArgumentParser(description='Prepare and submit PEST++ manager/agent runs.')
    parser.add_argument('pest_path', help='Run_calibration folder')
    parser.add_argument('agents_num', help="positive integer or 'auto'")
    parser.add_argument('port_number', nargs='?', default='auto', help="base TCP port or 'auto'")
    parser.add_argument('sending_jobs', nargs='?', default='yes', help="'yes' submits, anything else only prepares")
    parser.add_argument('partition', nargs='?', default=os.environ.get('PEST_PARTITION', ''), help='Slurm partition')
    parser.add_argument('submit_backend', nargs='?', default=os.environ.get('PEST_SUBMIT_BACKEND', 'auto'),
                        help='auto, slurm or local')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    PEST_path = args.pest_path
    agents_num = args.agents_num
    port_number = args.port_number
    sending_jobs = args.sending_jobs
    partition = args.partition
    submit_backend = args.submit_backend
    agents_num = resolve_agents_num(agents_num, os.path.join(PEST_path, 'pest.pst'))
    submit_backend = resolve_submit_backend(submit_backend, sending_jobs)
    port_number = clean_arg(port_number).lower()
    if port_number == 'auto':
        base_port_value = 'auto'
    else:
        base_port_value = int(port_number)
        if base_port_value < 1024 or base_port_value > 65535:
            raise ValueError('port_number must be between 1024 and 65535, or auto')
    manager_host_file = os.path.join(PEST_path, 'manager_host.txt')
    manager_job_file = os.path.join(PEST_path, 'manager_job_id.txt')
    submission_manifest_file = os.path.join(PEST_path, 'submission_manifest.json')
    round_token_file = os.path.join(PEST_path, ROUND_TOKEN_FILE)
    for stale_file in (manager_host_file, manager_job_file, submission_manifest_file,
                       os.path.join(PEST_path, 'agent_shutdown.json')):
        if os.path.exists(stale_file):
            os.remove(stale_file)
    # Round token: a late agent task of an earlier round carries the old token and exits.
    round_token = uuid.uuid4().hex
    with open(round_token_file, 'w') as f:
        f.write(round_token + '\n')
    manager_dir = os.path.join(PEST_path, 'manager')
    shutil.rmtree(manager_dir, ignore_errors=True)
    os.mkdir(manager_dir)

    for i in range(1, agents_num + 1):
        agent_dir = os.path.join(PEST_path, 'agent'+str(i))
        shutil.rmtree(agent_dir, ignore_errors=True)
        os.mkdir(agent_dir)

    files = list_tsproc_files(PEST_path)
    files.extend(['run_model-linux.sh', 'run_model.cmd', 'run_model.py', 'pest.pst', 'sphy.py', 'standard_global.tpl'])
    # PEST++ executables and external PEST tables (pest.*.csv) go with pest.pst.
    pestpp_files = list_pestpp_files(PEST_path)
    pest_external_files = [
        f for f in os.listdir(PEST_path)
        if f.startswith('pest.') and f.endswith('.csv')
    ]
    files.extend(pestpp_files)
    files.extend(pest_external_files)
    files = list(dict.fromkeys(files))
    executable_files = set(pestpp_files + list_tsproc_files(PEST_path) + ['run_model-linux.sh'])

    runmodel_dir = os.path.dirname(os.path.normpath(PEST_path))
    runtime_files = ['ET.py', 'hargreaves.py', 'rootzone.py', 'subzone.py']
    runtime_dirs = ['modules', 'utilities']

    dirs = [manager_dir]
    for i in range(1, agents_num + 1):
        agent_dir = os.path.join(PEST_path, 'agent'+str(i))
        dirs.append(agent_dir)

    required_files = {'pest.pst', 'run_model.py', 'sphy.py', 'standard_global.tpl'}
    for dir in dirs:
        for f in files:
            src = os.path.join(PEST_path, f)
            dst = os.path.join(dir, f)
            if not os.path.isfile(src):
                if f in required_files:
                    raise FileNotFoundError('Required PEST file is missing: {}'.format(src))
                continue
            shutil.copy(src, dst)
            if f in executable_files:
                os.chmod(dst, os.stat(dst).st_mode | 0o755)
        for f in runtime_files:
            src = os.path.join(runmodel_dir, f)
            if os.path.exists(src):
                shutil.copy(src, os.path.join(dir, f))
        for runtime_dir in runtime_dirs:
            src = os.path.join(runmodel_dir, runtime_dir)
            dst = os.path.join(dir, runtime_dir)
            if os.path.isdir(src):
                shutil.copytree(src, dst, dirs_exist_ok=True)

    # pest.ins: the simulated value is in columns 1:15 of the fixed-width SIMU.OUT.
    pestins = 'pest.ins'
    for dir in dirs:
        with open(os.path.join(PEST_path, pestins), "r") as f:
            lines = f.readlines()
            df = open(os.path.join(dir, pestins), 'w')
            for line in lines:
                if ']' in line:
                   content = line.split(']')[0] + ']' + '1:15' + '\n'
                else:
                    content = line
                df.write(content)
        df.close()

    global_tpl = 'standard_global.tpl'
    for dir in dirs:
        update_config(os.path.join(dir, global_tpl), 'DIRS', {'outputdir': dir + '/'}, skip_lines=1)

    programme = resolve_pestpp_programme(PEST_path)
    with open(os.path.join(manager_dir, 'runpest.sh'), "w") as text_file:
        text_file.write('#!/bin/sh\n')
        text_file.write('set -e\n')
        text_file.write('if [ -n "${CONDA_PREFIX:-}" ] && [ -d "${CONDA_PREFIX}/lib" ]; then export LD_LIBRARY_PATH="${CONDA_PREFIX}/lib${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"; export DYLD_FALLBACK_LIBRARY_PATH="${CONDA_PREFIX}/lib${DYLD_FALLBACK_LIBRARY_PATH:+:${DYLD_FALLBACK_LIBRARY_PATH}}"; fi\n')
        text_file.write('exec ./' + programme +' pest.pst /h ":${PEST_PORT:?PEST_PORT is not set}"\n')
    if is_windows_platform():
        with open(os.path.join(manager_dir, 'runpest.cmd'), "w") as text_file:
            text_file.write('@echo off\n')
            text_file.write('setlocal EnableExtensions\n')
            text_file.write('if "%PEST_PORT%"=="" (\n')
            text_file.write('  echo PEST_PORT is not set.\n')
            text_file.write('  exit /b 1\n')
            text_file.write(')\n')
            text_file.write('"%~dp0{}" pest.pst /h ":%PEST_PORT%"\n'.format(programme))
    for agentdir in dirs[1:]:
        with open(os.path.join(agentdir, 'runpest.sh'), "w") as text_file:
            text_file.write('#!/bin/sh\n')
            text_file.write('set -e\n')
            text_file.write('if [ -n "${CONDA_PREFIX:-}" ] && [ -d "${CONDA_PREFIX}/lib" ]; then export LD_LIBRARY_PATH="${CONDA_PREFIX}/lib${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"; export DYLD_FALLBACK_LIBRARY_PATH="${CONDA_PREFIX}/lib${DYLD_FALLBACK_LIBRARY_PATH:+:${DYLD_FALLBACK_LIBRARY_PATH}}"; fi\n')
            text_file.write("manager_host_file={}\n".format(shell_quote(manager_host_file)))
            text_file.write("wait_seconds={}\n".format(AGENT_MANAGER_WAIT_SECONDS))
            text_file.write("elapsed=0\n")
            text_file.write('while [ ! -s "$manager_host_file" ]; do\n')
            text_file.write('  if [ "$elapsed" -ge "$wait_seconds" ]; then\n')
            text_file.write('    echo "Timed out waiting for manager host file: $manager_host_file"\n')
            text_file.write('    exit 1\n')
            text_file.write('  fi\n')
            text_file.write('  sleep 5\n')
            text_file.write('  elapsed=$((elapsed + 5))\n')
            text_file.write('done\n')
            text_file.write('manager_endpoint=$(head -n 1 "$manager_host_file" | tr -d "[:space:]")\n')
            text_file.write('if [ -z "$manager_endpoint" ]; then echo "Manager endpoint is empty: $manager_host_file"; exit 1; fi\n')
            text_file.write('exec ./'+ programme + ' pest.pst /h "$manager_endpoint"\n')
        if is_windows_platform():
            with open(os.path.join(agentdir, 'runpest.cmd'), "w") as text_file:
                text_file.write('@echo off\n')
                text_file.write('setlocal EnableExtensions EnableDelayedExpansion\n')
                text_file.write('set "MANAGER_HOST_FILE={}"\n'.format(manager_host_file))
                text_file.write('set "WAIT_SECONDS={}"\n'.format(AGENT_MANAGER_WAIT_SECONDS))
                text_file.write('set /a ELAPSED=0\n')
                text_file.write(':wait_loop\n')
                text_file.write('if exist "%MANAGER_HOST_FILE%" (\n')
                text_file.write('  for %%A in ("%MANAGER_HOST_FILE%") do if %%~zA GTR 0 goto have_manager\n')
                text_file.write(')\n')
                text_file.write('if !ELAPSED! GEQ !WAIT_SECONDS! (\n')
                text_file.write('  echo Timed out waiting for manager host file: "%MANAGER_HOST_FILE%"\n')
                text_file.write('  exit /b 1\n')
                text_file.write(')\n')
                text_file.write('timeout /t 5 /nobreak >nul\n')
                text_file.write('set /a ELAPSED+=5\n')
                text_file.write('goto wait_loop\n')
                text_file.write(':have_manager\n')
                text_file.write('set /p MANAGER_ENDPOINT=<"%MANAGER_HOST_FILE%"\n')
                text_file.write('if "%MANAGER_ENDPOINT%"=="" (\n')
                text_file.write('  echo Manager endpoint is empty: "%MANAGER_HOST_FILE%"\n')
                text_file.write('  exit /b 1\n')
                text_file.write(')\n')
                text_file.write('"%~dp0{}" pest.pst /h "%MANAGER_ENDPOINT%"\n'.format(programme))
    # Slurm scripts: one job array of agents; the single agent scripts serve the nohup manager mode.
    manager_run_pbs = os.path.join(manager_dir, 'run_pbs.sh')
    agent_array_run_pbs = os.path.join(PEST_path, 'agent_array_run_pbs.sh')
    after_manager_lines = [
        '      smart_tune_script={}\n'.format(shell_quote(os.path.join(PEST_path, 'smart_tune_weight.py'))),
        '      if [ -f "$smart_tune_script" ]; then\n',
        '        smart_tune_submit_next={}\n'.format(shell_quote(SMART_TUNE_SUBMIT_NEXT)),
        '        case "$smart_tune_submit_next" in\n',
        '          no|false|0|off)\n',
        '            "$port_python" "$smart_tune_script" after-round --pest-path {} --current-job-id "${{SLURM_JOB_ID:-}}"\n'.format(shell_quote(PEST_path.rstrip('/'))),
        '            ;;\n',
        '          *)\n',
        '            "$port_python" "$smart_tune_script" after-round --pest-path {} --submit-next --current-job-id "${{SLURM_JOB_ID:-}}"\n'.format(shell_quote(PEST_path.rstrip('/'))),
        '            ;;\n',
        '        esac\n',
        '      fi\n',
    ]
    agent_run_pbs_files = []

    write_sbatch_script(
        manager_run_pbs,
        'manager',
        round_token_check_lines(round_token_file, round_token, task='manager') + [
            "manager_host=$(hostname -I 2>/dev/null | awk '{print $1}')\n",
            'if [ -z "$manager_host" ]; then manager_host=$(hostname -f 2>/dev/null || hostname); fi\n',
            'echo "manager host: $manager_host"\n',
            'base_port={}\n'.format(shell_quote(base_port_value)),
            'port_span="${PEST_PORT_SPAN:-12000}"\n',
            'candidate_count="${PEST_PORT_CANDIDATES:-80}"\n',
            'startup_seconds="${PEST_MANAGER_STARTUP_SECONDS:-10}"\n',
            'rm -f {}\n'.format(shell_quote(manager_host_file)),
            'if command -v python >/dev/null 2>&1; then port_python=python; elif command -v python3 >/dev/null 2>&1; then port_python=python3; else echo "No python interpreter found for port selection."; exit 1; fi\n',
            # PEST has exited: cancel this round's agent jobs that are still queued or
            # running, so none starts later in the agent folders of the next round.
            'cancel_round_agents() {\n',
            '  if ! command -v scancel >/dev/null 2>&1; then return 0; fi\n',
            '  manager_status="${1:-1}"\n',
            "  agent_job_ids=$(\"$port_python\" - {} \"$manager_status\" <<'PY'\n".format(shell_quote(submission_manifest_file)),
            'import json, os, re, subprocess, sys, time\n',
            'from pathlib import Path\n',
            'try:\n',
            '    with open(sys.argv[1]) as handle:\n',
            '        manifest = json.load(handle)\n',
            'except Exception:\n',
            '    sys.exit(0)\n',
            'if manifest.get("round_token") != {!r}:\n'.format(round_token),
            '    sys.exit(0)  # manifest already belongs to a newer round\n',
            'ids = [manifest.get("agent_array_job_id")] + list(manifest.get("agent_job_ids") or [])\n',
            'ids = [str(i) for i in ids if i]\n',
            # Record only still-active tasks, not an already failed/cancelled
            # member of the array. This proves intentional successful shutdown.
            'manager_id = str(os.environ.get("SLURM_JOB_ID", ""))\n',
            'if sys.argv[2] == "0" and ids and manager_id == str(manifest.get("manager_job_id", "")):\n',
            '    try:\n',
            # A busy scheduler can take a minute to answer; without the record a finished
            # calibration would count as failed because of the agents cancelled here.
            '        for attempt in range(3):\n',
            '            try:\n',
            '                queued = subprocess.run(["squeue", "--array", "--noheader", "--jobs", ",".join(ids), "--format=%i|%T"], capture_output=True, text=True, timeout=60, check=True)\n',
            '                break\n',
            '            except subprocess.SubprocessError:\n',
            '                if attempt == 2:\n',
            '                    raise\n',
            '                time.sleep(5)\n',
            '        states = {"PENDING", "RUNNING", "CONFIGURING", "SUSPENDED", "RESIZING"}\n',
            '        active = [parts[0].strip() for line in queued.stdout.splitlines() for parts in [line.split("|", 1)] if len(parts) == 2 and parts[1].strip() in states and re.fullmatch(r"[0-9]+(?:_[0-9]+)?", parts[0].strip())]\n',
            '        active = [i for i in active if any(i == job or i.startswith(job + "_") for job in ids)]\n',
            '        record = {"manager_job_id": manager_id, "manager_exit_code": 0, "round_token": manifest["round_token"], "agent_job_ids": ids, "cancelled_job_ids": active}\n',
            '        target = Path(sys.argv[1]).with_name("agent_shutdown.json")\n',
            '        temporary = target.with_name(target.name + ".tmp." + str(os.getpid()))\n',
            '        temporary.write_text(json.dumps(record, indent=2) + "\\n")\n',
            '        os.replace(str(temporary), str(target))\n',
            '    except (OSError, subprocess.SubprocessError) as exc:\n',
            '        print("Warning: could not record normal agent shutdown: " + str(exc), file=sys.stderr)\n',
            'print(" ".join(str(i) for i in ids if i))\n',
            'PY\n',
            ')\n',
            '  if [ -n "$agent_job_ids" ]; then\n',
            '    echo "Cancelling remaining agent job(s) of this round: $agent_job_ids"\n',
            '    scancel $agent_job_ids || true\n',
            '  fi\n',
            '}\n',
            "port_candidates=$(\"$port_python\" - \"$base_port\" \"$port_span\" \"$candidate_count\" <<'PY'\n"
            "import os\n"
            "import random\n"
            "import socket\n"
            "import sys\n"
            "\n"
            "def to_int(value, name):\n"
            "    try:\n"
            "        return int(str(value).strip())\n"
            "    except ValueError as exc:\n"
            "        raise SystemExit('{} must be an integer: {}'.format(name, value)) from exc\n"
            "\n"
            "base_text = str(sys.argv[1]).strip().lower()\n"
            "span = max(1, to_int(sys.argv[2], 'port_span'))\n"
            "count = max(1, to_int(sys.argv[3], 'candidate_count'))\n"
            "if base_text == 'auto':\n"
            "    lower = 49152\n"
            "    upper = 65535\n"
            "else:\n"
            "    base = to_int(base_text, 'base_port')\n"
            "    lower = max(1024, min(65535, base))\n"
            "    upper = min(65535, lower + span)\n"
            "seed = '{}:{}:{}:{}'.format(os.environ.get('SLURM_JOB_ID', ''), os.environ.get('SLURM_ARRAY_JOB_ID', ''), os.getpid(), base_text)\n"
            "rng = random.Random(seed)\n"
            "ports = list(range(lower, upper + 1))\n"
            "rng.shuffle(ports)\n"
            "usable = []\n"
            "for port in ports:\n"
            "    if len(usable) >= count:\n"
            "        break\n"
            "    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:\n"
            "        try:\n"
            "            sock.bind(('0.0.0.0', port))\n"
            "        except OSError:\n"
            "            continue\n"
            "    usable.append(port)\n"
            "if not usable:\n"
            "    raise SystemExit('No free TCP port candidates found from {} to {}'.format(lower, upper))\n"
            "print('\\n'.join(str(port) for port in usable))\n"
            "PY\n"
            ")\n",
            'if [ -z "$port_candidates" ]; then echo "No candidate ports generated."; cancel_round_agents; exit 1; fi\n',
            'cd {}\n'.format(shell_quote(manager_dir)),
            'for pest_port in $port_candidates; do\n',
            '  export PEST_PORT="$pest_port"\n',
            '  log_file="manager_start_${PEST_PORT}.log"\n',
            '  rm -f "$log_file"\n',
            '  echo "trying manager endpoint: ${manager_host}:${PEST_PORT}"\n',
            '  ./runpest.sh > "$log_file" 2>&1 &\n',
            '  manager_pid=$!\n',
            '  sleep "$startup_seconds"\n',
            '  if kill -0 "$manager_pid" 2>/dev/null; then\n',
            '    printf "%s:%s\\n" "$manager_host" "$PEST_PORT" > {}\n'.format(shell_quote(manager_host_file)),
            '    echo "manager endpoint: ${manager_host}:${PEST_PORT}"\n',
            '    tail -n +1 -f "$log_file" &\n',
            '    tail_pid=$!\n',
            '    set +e\n',
            '    wait "$manager_pid"\n',
            '    status=$?\n',
            '    set -e\n',
            '    kill "$tail_pid" >/dev/null 2>&1 || true\n',
            '    wait "$tail_pid" 2>/dev/null || true\n',
            '    cancel_round_agents "$status"\n',
            '    if [ "$status" -eq 0 ]; then\n',
        ] + after_manager_lines + [
            '    fi\n',
            '    exit "$status"\n',
            '  fi\n',
            '  set +e\n',
            '  wait "$manager_pid"\n',
            '  status=$?\n',
            '  set -e\n',
            '  cat "$log_file"\n',
            '  if grep -qiE "port.*busy|Can not bind port|cannot bind|bind.*port|address already in use" "$log_file"; then\n',
            '    echo "Port ${PEST_PORT} was not usable; trying another candidate."\n',
            '    continue\n',
            '  fi\n',
            '  echo "PEST++ manager exited (status $status); cancelling this round\'s agents."\n',
            '  cancel_round_agents "$status"\n',
            '  if [ "$status" -eq 0 ]; then\n',
        ] + after_manager_lines + [
            '  fi\n',
            '  exit "$status"\n',
            'done\n',
            'echo "No usable PEST++ manager port found near base port ${base_port}."\n',
            'cancel_round_agents\n',
            'exit 1\n',
        ],
        partition,
    )

    for agentdir in dirs[1:]:
        name = os.path.basename(agentdir)
        run_pbs = os.path.join(agentdir, 'run_pbs.sh')
        agent_run_pbs_files.append(run_pbs)
        write_sbatch_script(
            run_pbs,
            name,
            round_token_check_lines(round_token_file, round_token) + [
                'cd {}\n'.format(shell_quote(agentdir)),
                './runpest.sh\n',
            ],
            partition,
        )

    write_sbatch_script(
        agent_array_run_pbs,
        'agent',
        [
            'PEST_PATH={}\n'.format(shell_quote(PEST_path.rstrip('/'))),
        ] + round_token_check_lines(round_token_file, round_token) + [
            'agent_index="${SLURM_ARRAY_TASK_ID:?SLURM_ARRAY_TASK_ID is not set}"\n',
            'agent_dir="${PEST_PATH}/agent${agent_index}"\n',
            'if [ ! -d "$agent_dir" ]; then echo "Missing agent directory: $agent_dir"; exit 1; fi\n',
            'cd "$agent_dir"\n',
            './runpest.sh\n',
        ],
        partition,
        array_range='1-{}'.format(agents_num),
        output_pattern='agent%a-%A.out',
    )

    script_files = [manager_run_pbs, agent_array_run_pbs] + agent_run_pbs_files
    for dir in dirs:
        script_files.extend(os.path.join(dir, a) for a in os.listdir(dir) if a.endswith('.sh'))
    normalize_shell_scripts(list(dict.fromkeys(script_files)))

    submission_manifest = {
        'created_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'pest_path': PEST_path,
        'programme': programme,
        'agents_num': agents_num,
        'base_port_number': base_port_value,
        'port_number': 'runtime-selected',
        'port_span_env': 'PEST_PORT_SPAN',
        'port_candidates_env': 'PEST_PORT_CANDIDATES',
        'partition': partition,
        'manager_submit_mode': MANAGER_SUBMIT_MODE,
        'submit_backend': submit_backend,
        'manager_host_file': manager_host_file,
        'manager_job_file': manager_job_file,
        'manager_script': manager_run_pbs,
        'agent_array_script': agent_array_run_pbs,
        'agent_array_range': '1-{}'.format(agents_num),
        'round_token': round_token,
        'status': 'prepared',
    }
    write_submission_manifest(submission_manifest_file, submission_manifest)

    manager_job_id = None
    agent_array_job_id = None

    if sending_jobs == 'yes':
        if submit_backend == 'local':
            run_local_submission(
                manager_dir,
                dirs[1:],
                manager_host_file,
                submission_manifest_file,
                submission_manifest,
                base_port_value,
            )
            # Smart Tune after the round (the manager job does this on Slurm).
            smart_tune_script = os.path.join(PEST_path, 'smart_tune_weight.py')
            if os.path.isfile(smart_tune_script):
                command = [sys.executable, smart_tune_script, 'after-round',
                           '--pest-path', PEST_path]
                if SMART_TUNE_SUBMIT_NEXT not in ('no', 'false', '0', 'off'):
                    command.append('--submit-next')
                local_env = os.environ.copy()
                local_env['PEST_SUBMIT_BACKEND'] = 'local'
                subprocess.run(command, env=local_env, check=True)
        elif MANAGER_SUBMIT_MODE == 'nohup':
            nohup_log = open(os.path.join(manager_dir, 'nohup.out'), 'ab')
            subprocess.Popen(['nohup', 'bash', manager_run_pbs], stdout=nohup_log, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, cwd=manager_dir, start_new_session=True)
            nohup_log.close()
            print('nohup bash {} (log: {})'.format(manager_run_pbs, os.path.join(manager_dir, 'nohup.out')))
            time.sleep(5)
            print('manager is in background -- nohup --')
            submission_manifest['manager_submit'] = 'nohup'
            submission_manifest['agent_job_ids'] = []
            write_submission_manifest(submission_manifest_file, submission_manifest)

            for run_pbs in agent_run_pbs_files:
                name = os.path.basename(os.path.dirname(run_pbs))
                job_id = submit_sbatch(['sbatch', '--parsable', run_pbs], name)
                submission_manifest['agent_job_ids'].append(job_id)
                write_submission_manifest(submission_manifest_file, submission_manifest)
                time.sleep(1)
        else:
            manager_job_id = submit_sbatch(['sbatch', '--parsable', manager_run_pbs], 'manager job')
            with open(manager_job_file, 'w') as f:
                f.write(manager_job_id + '\n')
            submission_manifest['manager_job_id'] = manager_job_id
            submission_manifest['status'] = 'manager_submitted'
            write_submission_manifest(submission_manifest_file, submission_manifest)

            agent_array_job_id = submit_sbatch(
                [
                    'sbatch',
                    '--parsable',
                    '--dependency=after:{}'.format(manager_job_id),
                    agent_array_run_pbs,
                ],
                'agent array',
            )
            submission_manifest['agent_array_job_id'] = agent_array_job_id
            submission_manifest['status'] = 'submitted'
            write_submission_manifest(submission_manifest_file, submission_manifest)
            print('manager + agent array submitted. Manifest: {}'.format(submission_manifest_file))
    else:
        print('Job scripts prepared but not submitted because sending_jobs is not yes.')
        print('Manifest: {}'.format(submission_manifest_file))


if __name__ == '__main__':
    main()

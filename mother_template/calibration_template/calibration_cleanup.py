#!/usr/bin/env python3
"""Refuse destructive cleanup while this calibration folder has Slurm work.

No job is cancelled here: jobs of another round/project are never stopped by
inference from stale IDs. Clean after explicitly stopping the listed jobs.
"""
import argparse
import getpass
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys


def ensure_slurm_stopped(pest_path):
    root = Path(pest_path).resolve()
    manifest_file = root / 'submission_manifest.json'
    token_file = root / 'round_token.txt'

    def snapshot():
        return tuple(path.read_bytes() if path.is_file() else b''
                     for path in (manifest_file, token_file))

    before = snapshot()
    manifest = json.loads(before[0]) if before[0] else {}
    if not isinstance(manifest, dict):
        raise ValueError('The Slurm submission manifest is invalid.')
    agents = manifest.get('agent_job_ids') or []
    if not isinstance(agents, list):
        raise ValueError('The Slurm submission agent IDs are invalid.')
    ids = [manifest.get('manager_job_id'), manifest.get('agent_array_job_id')] + agents
    ids = [str(value) for value in ids if value]
    if any(not re.fullmatch(r'[0-9]+', value) for value in ids):
        raise ValueError('The Slurm submission IDs are invalid.')
    if ids and (not manifest.get('round_token')
                or before[1].decode().strip() != manifest['round_token']):
        raise ValueError('The submission manifest does not match the current round token.')
    if not shutil.which('squeue'):
        if ids:
            raise ValueError('Slurm jobs were submitted but squeue is unavailable; '
                             'confirm they have stopped on the submission host before cleaning.')
        return
    result = subprocess.run(
        ['squeue', '--array', '--noheader', '--user', getpass.getuser(), '--format=%i|%Z'],
        capture_output=True, text=True, check=True, timeout=30)
    if snapshot() != before:
        raise ValueError('The calibration round changed during the Slurm check; retry cleanup.')
    active = []
    for line in result.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split('|', 1)
        if len(parts) != 2 or not parts[1].strip():
            raise ValueError('Cannot verify the working directories of queued Slurm jobs.')
        working_dir = Path(parts[1].strip())
        if not working_dir.is_absolute():
            raise ValueError('Cannot verify the working directories of queued Slurm jobs.')
        directory = working_dir.resolve()
        if directory == root or root in directory.parents:
            active.append(parts[0].strip())
    if active:
        raise ValueError('Slurm jobs still use this Run_calibration folder: ' + ', '.join(active)
                         + '. Stop them on the submission host before cleaning. '
                         'No jobs were cancelled and no files were deleted.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pest-path', required=True)
    args = parser.parse_args(argv)
    try:
        ensure_slurm_stopped(args.pest_path)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print('Refusing to clean: ' + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

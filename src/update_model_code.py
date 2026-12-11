"""Update the model code of existing models from mother_template (no preprocessing dependencies)."""
from __future__ import annotations

import ast
import hashlib
import json
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

EXTENSIONS = {'.py', '.sh', '.cmd'}
LAUNCHERS = {'run_calibration-linux.sh', 'run_calibration-windows.cmd'}
CALIBRATION_DIR = 'Run_calibration'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def settings(text, name):
    """Settings of the editable launcher preamble (never runtime assignments)."""
    if name.endswith('.sh'):
        head = text.split('resolve_paths()', 1)[0]
        pattern = r'^([A-Za-z_][A-Za-z_0-9]*)=(.*)$'
    else:
        head = text.split('if defined ', 1)[0]
        pattern = r'^set "([A-Za-z_][A-Za-z_0-9]*)=(.*)"\r?$'
    return {key: value.rstrip('\r') for key, value in re.findall(pattern, head, re.MULTILINE)}


def render(source, old, name):
    """Template code of a launcher with the settings of the existing launcher kept."""
    if name not in LAUNCHERS:
        return source
    previous = settings(old, name)
    current = settings(source, name)
    missing = set(previous) - set(current)
    if missing:
        raise ValueError(f'{name}: settings not in the current template: {sorted(missing)}')
    for key, value in previous.items():
        # The trailing \r of a CRLF line is kept, so .cmd launchers stay CRLF.
        if name.endswith('.sh'):
            pattern = rf'^{re.escape(key)}=.*?(\r?)$'
            replacement = f'{key}={value}'
        else:
            pattern = rf'^set "{re.escape(key)}=.*"(\r?)$'
            replacement = f'set "{key}={value}"'
        source = re.sub(pattern, lambda match: replacement + match.group(1), source, count=1, flags=re.MULTILINE)
    countdown = re.findall(r'--countdown\s+(\d+)', old)
    if countdown:
        if len(countdown) != 1 or len(re.findall(r'--countdown\s+\d+', source)) != 1:
            raise ValueError(f'{name}: ambiguous countdown setting')
        source = re.sub(r'--countdown\s+\d+', '--countdown ' + countdown[0], source)
    if re.search(r'@(modules_path|main_sphy|agents_num|partition)\b', source):
        raise ValueError(f'{name}: unresolved launcher settings; existing launcher required')
    return source


def normalized(data, name):
    """Code bytes with CRLF and launcher settings normalised, to compare models."""
    text = data.decode('utf-8').replace('\r\n', '\n')
    if name in LAUNCHERS:
        for key in settings(text, name):
            pattern = rf'^{re.escape(key)}=.*$' if name.endswith('.sh') else rf'^set "{re.escape(key)}=.*"$'
            text = re.sub(pattern, key + '=SETTING', text, count=1, flags=re.MULTILINE)
        text = re.sub(r'--countdown\s+\d+', '--countdown SETTING', text)
    return text.encode()


def code_sources(repo):
    """{relative model path: template file} of the model code."""
    mother = repo / 'mother_template'
    result = {}
    for path in (mother / 'sphymodel').rglob('*'):
        relative = path.relative_to(mother / 'sphymodel')
        if path.is_file() and path.suffix in EXTENSIONS and '__pycache__' not in path.parts:
            if len(relative.parts) == 1 or relative.parts[0] in {'modules', 'utilities'}:
                result[relative] = path
    for path in (mother / 'calibration_template').iterdir():
        if path.is_file() and path.suffix in EXTENSIONS:
            result[Path(CALIBRATION_DIR) / path.name] = path
    return result


def update_code(repo, root, dry_run=False, folder_contains=None):
    """Replace the code of every selected Runmodel by the template code; backed up and rolled back on error."""
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f'Model output directory does not exist: {root}')
    models = ([root] if root.name == 'Runmodel' else sorted(root.glob('*/Runmodel')))
    if not models and (root / 'Runmodel').is_dir():
        models = [root / 'Runmodel']
    if folder_contains:
        models = [p for p in models if folder_contains.casefold() in p.parent.name.casefold()]
    if not models:
        raise ValueError(f'No existing Runmodel folders selected under {root}')
    sources = code_sources(repo)
    if not sources or Path('sphy.py') not in sources:
        raise ValueError('Model code template is missing or incomplete')
    plan, variants, extras = [], {}, []
    for model in models:
        if not (model / 'sphy.py').is_file() or not (model / 'input').is_dir():
            raise ValueError(f'Not a complete model folder: {model}')
        for relative, source in sources.items():
            if relative.parts[0] == CALIBRATION_DIR and not (model / CALIBRATION_DIR).is_dir():
                continue
            target = model / relative
            if target.is_symlink() or any(p.is_symlink() for p in target.parents if p != root.parent):
                raise ValueError(f'Refusing symlink destination: {target}')
            old = target.read_bytes() if target.exists() else None
            if old is not None:
                signature = digest(normalized(old, target.name))
                variants.setdefault(str(relative), {}).setdefault(signature, []).append(model.parent.name)
            # Bytes in and out (no newline translation): CRLF templates stay CRLF.
            new = render(source.read_bytes().decode('utf-8'), old.decode('utf-8') if old is not None else '',
                         target.name).encode('utf-8')
            if target.suffix == '.py':
                ast.parse(new, filename=str(target))
            elif target.suffix == '.sh' and shutil.which('bash'):
                check = subprocess.run(['bash', '-n'], input=new, capture_output=True)
                if check.returncode:
                    raise ValueError(f'Invalid shell script {target}: {check.stderr.decode()}')
            if old != new:
                plan.append((target, source, old, new))
        candidates = list(model.glob('*.py')) + list(model.glob('*.sh')) + list(model.glob('*.cmd'))
        for sub in ['modules', 'utilities', CALIBRATION_DIR]:
            candidates += [p for p in (model / sub).glob('**/*') if p.is_file() and p.suffix in EXTENSIONS and '__pycache__' not in p.parts and '.code_updates' not in p.parts]
        extras += [str(p) for p in candidates if p.relative_to(model) not in sources]
    differences = {k: list(v.values()) for k, v in variants.items() if len(v) > 1}
    report = {'root': str(root), 'models': [str(p) for p in models], 'dry_run': dry_run,
              'changes': [{'path': str(t), 'source': str(s), 'old_sha256': digest(o) if o is not None else None,
                           'new_sha256': digest(n)} for t, s, o, n in plan],
              'basin_specific_code_variants': differences, 'unmanaged_code_preserved': extras}
    print(json.dumps(report, indent=2))
    if differences and not dry_run:
        raise ValueError('Basin-specific program differences found. Review --dry-run output before updating; no files changed.')
    if dry_run or not plan:
        return report
    backup = root / '.code_updates' / datetime.now().strftime('%Y%m%dT%H%M%S%f')
    backup.mkdir(parents=True)
    for i, (target, _source, old, _new) in enumerate(plan):
        if old is not None:
            shutil.copy2(target, backup / str(i))
        report['changes'][i]['backup'] = str(backup / str(i)) if old is not None else None
    manifest = backup / 'manifest.json'
    report['status'] = 'prepared'
    manifest.write_text(json.dumps(report, indent=2), encoding='utf-8')
    try:
        for target, source, old, new in plan:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(new)
            if old is None:
                shutil.copymode(source, target)
        report['status'] = 'complete'
    except Exception:
        for i, (target, _source, old, _new) in enumerate(plan):
            if old is None:
                target.unlink(missing_ok=True)
            else:
                shutil.copy2(backup / str(i), target)
        report['status'] = 'rolled_back'
        manifest.write_text(json.dumps(report, indent=2), encoding='utf-8')
        raise
    manifest.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(f'Updated {len(plan)} files. Backup and manifest: {manifest}')
    return report

"""Apply the calibrate_* switches of the outlet table to existing Run_calibration folders."""
from __future__ import annotations
import ast
import importlib.util
import json
import math
import re
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
for _path in (_REPO / 'src', _REPO / 'Basin_delineator'):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
from funcs.config_values import parse_bool, read_cfg  # noqa: E402


def set_calibration_value(text, key, value):
    """Set one [Calibration] option in cfg text, keeping every other line."""
    lines = text.splitlines(keepends=True)
    start = next(i for i, line in enumerate(lines) if line.strip().lower() == '[calibration]') + 1
    end = next((i for i in range(start, len(lines)) if lines[i].lstrip().startswith('[')), len(lines))
    hits = [i for i in range(start, end) if re.match(r'^\s*' + re.escape(key) + r'\s*=', lines[i], re.I)]
    if len(hits) > 1:
        raise ValueError(f'Duplicate Calibration setting: {key}')
    line = f'{key} = {value}\n'
    if hits:
        lines[hits[0]] = line
    else:
        if end and not lines[end-1].endswith('\n'):
            lines[end-1] += '\n'
        lines.insert(end, line)
    return ''.join(lines)


def load_module(path, name):
    """Import a module from a file path."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _check_absent_shared_groups(model, windows, shared):
    """Stop when SCF/GMB is switched on for a model built without it; a group without data only gets a message."""
    names = {str(name).lower() for name in windows}
    present = {'scf': any(re.fullmatch(r'scf\d+', n) for n in names),
               'gmb': any(re.fullmatch(r'gmb(_mean|\d+)', n) for n in names)}
    manifest_path = Path(model).parent / 'observations' / 'observation_boundary_manifest.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else {}
    for kind, choices in shared.items():
        if choices != {'yes'} or present[kind]:
            continue
        status = str(manifest.get(f'{kind}_observation', '') or '')
        if status.startswith('calibrate_'):
            raise ValueError(
                f'{model}: calibrate_{kind} = yes, but the model was built with {status} and has no '
                f'{kind.upper()} observation; rebuild it with build_hydromodel.py to calibrate {kind.upper()}.'
            )
        print(f'{model} has no {kind.upper()} observation ({status or "none at build time"}); '
              f'calibrate_{kind} has no effect.')


def update_calibration(repo, root, outlet_file, dry_run=False, folder_contains=None):
    """Update observation weights and excluded groups of every selected model; backed up and rolled back on error."""
    from delineator.outlet_table import read_outlets_table
    root = Path(root).expanduser().resolve()
    # Same reader as the build: case-insensitive columns, ids kept as text
    df = read_outlets_table(str(outlet_file))
    if 'id' not in df:
        raise ValueError('Outlet table must contain id')
    df = df[df['id'].notna()].copy()
    df['id'] = df['id'].astype(str).str.strip()
    if df['id'].duplicated().any():
        raise ValueError('Outlet ids must be unique')
    rows = df.set_index('id').to_dict('index')
    tune = load_module(repo/'mother_template/sphymodel/utilities/smart_tune_weight.py', 'calibration_update_tune')
    models = [root] if root.name == 'Runmodel' else sorted(root.glob('*/Runmodel'))
    if not models and (root/'Runmodel').is_dir():
        models = [root/'Runmodel']
    if folder_contains:
        models = [m for m in models if folder_contains.casefold() in m.parent.name.casefold()]
    if not models:
        raise ValueError(f'No model folders selected under {root}')
    changes, summary = {}, []
    for model in models:
        pest = model/'Run_calibration'
        cfg, tpl, _ = tune.load_run_config(pest)
        windows = tune.parse_observation_windows(cfg)
        weights = tune.parse_observation_weights(cfg, list(windows))
        configs = list(model.parent.glob('*preprocess.cfg'))
        if len(configs) != 1:
            raise ValueError(f'{model}: expected one preprocess cfg to map outlet indices safely')
        prep = read_cfg(configs[0])
        ids = [Path(p.replace('\\', '/')).stem for p in ast.literal_eval(prep.get('General','main_and_subbasin_shps'))]
        disabled, managed, shared = set(), set(), {'scf': set(), 'gmb': set()}
        # SCF (all elevation bands scf1..scfN) and gmb_mean are one observation
        # per model; TR{i}/WR{i} belong to outlet i.
        scf_names = [name for name in windows if re.fullmatch(r'scf\d+', str(name), re.IGNORECASE)]
        # gmb_mean (Hugonnet) or gmb1..gmbN (single glaciers of a user GMB table).
        gmb_names = [name for name in windows if re.fullmatch(r'gmb(_mean|\d+)', str(name), re.IGNORECASE)]
        for index, outlet_id in enumerate(ids, 1):
            if outlet_id not in rows:
                raise ValueError(f'Outlet {outlet_id} missing from table for {model}')
            row = rows[outlet_id]
            for kind in ('tr', 'wr', 'scf', 'gmb'):
                value = row.get('calibrate_'+kind, 'yes')
                try:
                    choice = 'yes' if parse_bool(value, f'calibrate_{kind}', default=True) else 'no'
                except ValueError:
                    raise ValueError(f'{outlet_id}: calibrate_{kind} must be yes/no/blank') from None
                if kind in shared:
                    shared[kind].add(choice)
                    continue
                name = kind.upper() + str(index)
                managed.add(name.lower())
                if choice == 'no':disabled.add(name.lower())
        for kind, choices in shared.items():
            if len(choices) > 1:
                raise ValueError(f'{model}: outlets sharing one model require matching calibrate_{kind} choices')
            names = [n.lower() for n in (scf_names if kind == 'scf' else gmb_names or ['gmb_mean'])]
            managed.update(names)
            if choices == {'no'}:
                disabled.update(names)
        _check_absent_shared_groups(model, windows, shared)
        previous = ast.literal_eval(cfg.get('Calibration','excluded_observation_groups',fallback='[]'))
        excluded = {str(n).lower() for n in previous} - managed | disabled
        saved_path = pest/'calibration_selection_weights.json'
        saved = json.loads(saved_path.read_text(encoding='utf-8')) if saved_path.exists() else {}
        original = dict(weights)
        for name in weights:
            if name.lower() in excluded:
                if weights[name] > 0:saved[name] = weights[name]
                weights[name] = 0.0
            elif name.lower() in managed and weights[name] == 0:
                if name not in saved:
                    # No saved weight: compute it from the observations
                    from mother_template.sphymodel.utilities import calibration
                    runtime = load_module(repo/'mother_template/sphymodel/utilities/calibration_runtime_checks.py','calibration_update_runtime')
                    obs = runtime.resolve_observation_file(cfg.get('Calibration','observation_file'),pest,runmodel_root=model)
                    saved[name], _ = runtime.calculate_observation_weight(calibration,obs,name,windows[name],windows)
                weights[name] = float(saved[name])
            if not math.isfinite(weights[name]) or weights[name] < 0:
                raise ValueError(f'{model}: invalid weight for {name}')
            if name.lower() in managed and name.lower() not in excluded and weights[name] <= 0:
                raise ValueError(f'{model}: cannot restore positive weight for {name}')
        excluded_names = sorted(excluded)
        modified = weights != original or {str(n).lower() for n in previous} != excluded
        if modified and (pest/'smart_tune_state.json').exists():
            raise ValueError(f'{pest}: existing Smart Tune history; use a fresh calibration directory before changing its objectives')
        text = tpl.read_text(encoding='utf-8')
        text = set_calibration_value(text,'observation_weight',repr([weights[n] for n in windows]))
        text = set_calibration_value(text,'excluded_observation_groups',repr(excluded_names))
        changes[tpl] = text.encode('utf-8')
        changes[configs[0]] = set_calibration_value(configs[0].read_text(encoding='utf-8'),'excluded_observation_groups',repr(excluded_names)).encode('utf-8')
        if saved:
            changes[saved_path] = (json.dumps(saved,indent=2)+'\n').encode('utf-8')
        with tempfile.TemporaryDirectory() as temp:
            staged = Path(temp) / 'tsprocpest.dat'
            shutil.copy2(pest / 'tsprocpest.dat', staged)
            tune.update_tsprocpest_weights(staged,weights)
            changes[pest/'tsprocpest.dat'] = staged.read_bytes()
        summary.append({'model':str(model),'excluded_groups':excluded_names,'weights':weights})
    changes = {p:data for p,data in changes.items() if not p.exists() or p.read_bytes()!=data}
    print(json.dumps({'models':summary,'changed_files':[str(p) for p in changes],'dry_run':dry_run},indent=2))
    if dry_run or not changes:return summary
    backup = root / '.calibration_updates' / datetime.now().strftime('%Y%m%dT%H%M%S%f')
    backup.mkdir(parents=True)
    original = {p:p.read_bytes() if p.exists() else None for p in changes}
    manifest = []
    for i,(p,data) in enumerate(original.items()):
        if data is not None:shutil.copy2(p,backup/str(i))
        manifest.append({'path':str(p),'backup':str(backup/str(i)) if data is not None else None})
    (backup/'manifest.json').write_text(json.dumps(manifest,indent=2), encoding='utf-8')
    try:
        for p,data in changes.items():p.write_bytes(data)
    except Exception:
        for p,data in original.items():
            if data is None:p.unlink(missing_ok=True)
            else:p.write_bytes(data)
        raise
    print(f'Updated calibration selections; backup: {backup}')
    return summary

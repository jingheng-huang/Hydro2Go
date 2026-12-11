"""Model identity: keeps the calibration results of an earlier model apart from a rebuilt one.

When the routing grid, observations, inputs, physical configuration or model code change,
``archive_if_model_changed`` deletes Runmodel/calibration_run_report.csv,
calibration_simu_files/ and output/, so that a new calibration never mixes with the old one.

The identity is kept in Runmodel/input/.model_identity.json: SHA-256 of the cells and
georeference of input/clone.map, the cell values of every sheet of the observation workbook,
the calibration windows, the model input contents, the effective physical configuration
(fixed PEST parameters included, adjustable template tokens excluded) and the model code.
Absolute paths, output switches and input/build_preprocess.cfg are excluded. The winter
months ([STATISTIC] wintermonth) count as observations.
"""
import hashlib
import json
import os
import shutil
import configparser
import csv
import ast
import math
import re
from pathlib import Path

IDENTITY_FILE = ".model_identity.json"
IDENTITY_VERSION = 4
# Removed when the identity changed.
ARCHIVED_NAMES = ("calibration_run_report.csv", "calibration_run_report_columns.json",
                  "calibration_run_report.csv.index.json", "calibration_simu_files", "output")
# Files that describe the report and are removed with it, but alone are no previous results.
_REPORT_COMPANIONS = ("calibration_run_report_columns.json", "calibration_run_report.csv.index.json")
# Copy of the preprocess cfg kept as a build record (src/main.py); not a model input.
BUILD_RECORD_FILES = ("build_preprocess.cfg",)
# standard_global.cfg keys that define the observations, not the simulation:
# a change of only these is reported as "observations".
CALIBRATION_TARGET_OPTIONS = frozenset({
    'observation_file', 'observation_sheetname_date', 'simufiles_to_compare',
    'excluded_observation_groups',
})


def _observation_config_key(key):
    key = key.removeprefix('template.')
    return (key == 'statistic.wintermonth' or key.startswith('observationuncertainty.')
            or (key.startswith('calibration.')
                and key.split('.', 1)[1] in CALIBRATION_TARGET_OPTIONS))


def _file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def routing_grid_sha256(clone_map):
    """SHA-256 of the clone grid: shape, georeference and cell values (file bytes when it is no raster)."""
    if not os.path.isfile(clone_map):
        return ""
    try:
        import rasterio

        with rasterio.open(clone_map) as src:
            digest = hashlib.sha256()
            digest.update(json.dumps([src.height, src.width, str(src.crs), src.nodata,
                                     [round(v, 6) for v in tuple(src.transform)[:6]]])
                          .encode("utf-8"))
            digest.update(src.read(1).tobytes())
        return digest.hexdigest()
    except Exception:  # noqa: BLE001 - not readable as a raster
        return _file_sha256(clone_map)


def observation_content_sha256(observation_file):
    """Workbook cell identity; byte digest for other formats, empty for absent files."""
    if not observation_file or not os.path.isfile(observation_file):
        return ""
    try:
        import pandas as pd

        sheets = pd.read_excel(observation_file, sheet_name=None)
    except Exception:  # noqa: BLE001 - still sign non-workbook/unreadable input
        return _file_sha256(observation_file)
    digest = hashlib.sha256()
    for name in sorted(sheets):
        digest.update(str(name).encode("utf-8"))
        digest.update(sheets[name].to_csv(index=False).encode("utf-8"))
    return digest.hexdigest()


def model_identity(input_folder, observation_file="", observation_windows=""):
    clone = os.path.join(str(input_folder), "clone.map")
    folder = Path(input_folder).resolve()
    model = folder.parent
    inputs = {}
    # Hidden manifests, build logs and reporting tables do not drive simulation.
    for path in sorted(folder.rglob('*')):
        relative = path.relative_to(folder)
        if (not path.is_file() or any(part.startswith('.') for part in relative.parts)
                or path.suffix.lower() in {'.json', '.log', '.png', '.html'}
                or path.name.startswith('reporting')):
            continue
        inputs[str(relative)] = (routing_grid_sha256(path) if path.suffix.lower() in {'.map', '.tif', '.tiff'}
                                 else _file_sha256(path))
    inputs.pop('clone.map', None)  # recorded separately
    for name in BUILD_RECORD_FILES:
        inputs.pop(name, None)
    code = {}
    for location in (model, model / 'modules', model / 'utilities'):
        if location.is_dir():
            for path in sorted(location.glob('*.py')):
                code[str(path.relative_to(model))] = _file_sha256(path)
    configuration = effective_configuration(model)
    physical = {key: value for key, value in configuration.items() if not _observation_config_key(key)}
    return {
        "version": IDENTITY_VERSION,
        "routing_grid_sha256": routing_grid_sha256(clone),
        "observation_sha256": observation_content_sha256(str(observation_file or "").strip()),
        "observation_windows": str(observation_windows or "").strip(),
        "observation_file": os.path.relpath(observation_file, model) if observation_file else '',
        "inputs_sha256": _digest(inputs),
        "configuration_sha256": _digest(configuration),
        "physical_configuration_sha256": _digest(physical),
        "runtime_sha256": _digest(code),
    }


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode('utf-8')).hexdigest()


def _parameter_rows(path):
    """Read both generated (initial/scale/offset) and formal PEST CSV fields."""
    if not path.is_file():
        return []
    with path.open(encoding='utf-8-sig', newline='') as handle:
        return [{str(key).strip().lower(): str(value or '').strip()
                 for key, value in row.items() if key is not None}
                for row in csv.DictReader(handle)]


def _fixed_parameter_value(row, name):
    try:
        value = float(row.get('initial', row.get('parval1', '')))
        scale = float(row.get('scale') or 1)
        offset = float(row.get('offset') or 0)
        value = value * scale + offset
        if not math.isfinite(value):
            raise ValueError('non-finite model value')
    except (TypeError, ValueError) as exc:
        raise ValueError('Cannot identify fixed template parameter ' + name + ': invalid initial/scale/offset') from exc
    return format(value, '.17g')


def _template_value_without_comment(value, token_re):
    """Keep #/; inside PEST tokens while removing actual inline comments."""
    tokens = [match.span() for match in token_re.finditer(value)]
    for comment in re.finditer(r'(?<!\S)[#;]', value):
        if not any(start <= comment.start() < end for start, end in tokens):
            return value[:comment.start()].rstrip()
    return value


def _calibration_configuration(model, rows):
    """Calibration template with fixed tokens replaced by their values; (cfg, adjustable options).

    Adjustable and tied tokens have no fixed value: their options are excluded from the
    ordinary cfg, as install-final overwrites them.
    """
    path = model / 'Run_calibration' / 'standard_global.tpl'
    if not path.is_file():
        return None, set()
    lines = path.read_text(encoding='utf-8-sig').splitlines()
    header = lines[0].split() if lines else []
    if len(header) != 2 or header[0].lower() != 'ptf' or len(header[1]) != 1:
        raise ValueError('Cannot identify calibration model: invalid PEST template header in ' + str(path))
    token_re = re.compile(re.escape(header[1]) + r'\s*([A-Za-z_][A-Za-z0-9_]*)\s*' + re.escape(header[1]))
    parameters = {}
    for row in rows:
        name = row.get('name', '').lower()
        if name:
            if name in parameters:
                raise ValueError('Cannot identify calibration model: duplicate template parameter ' + name)
            parameters[name] = row
    # The token marker may be # or ;: inline comments are removed after the tokens are found.
    cfg = configparser.RawConfigParser()
    cfg.read_string('\n'.join(lines[1:]), source=str(path))
    adjustable = set()
    for section in cfg.sections():
        for key, value in list(cfg.items(section)):
            if _excluded_configuration_option(section, key):
                continue
            value = _template_value_without_comment(value, token_re)
            def replace(match):
                name = match.group(1).lower()
                row = parameters.get(name)
                if row is None:
                    raise ValueError('Cannot identify calibration model: template parameter ' + name
                                     + ' is missing from parameter.csv')
                transform = row.get('partrans', '').lower()
                if transform not in {'fixed', 'log', 'none', 'tied'}:
                    raise ValueError('Cannot identify calibration model: invalid PARTRANS for ' + name)
                if transform != 'fixed':
                    adjustable.add((section.lower(), key))
                    return '<parameter:' + name + '>'
                return _fixed_parameter_value(row, name)
            cfg.set(section, key, token_re.sub(replace, value))
    return cfg, adjustable


def _excluded_configuration_option(section, key):
    section = section.lower()
    return ((section == 'calibration' and key not in CALIBRATION_TARGET_OPTIONS)
            or section in {'dirs', 'reporting', 'water_balance_output'}
            or (section == 'statistic' and key.endswith('_flag'))
            or (section == 'glacier' and key in {'report_total_control', 'glacid_flag', 'glacvars'}))


def _normalized_configuration_value(value):
    """Normalize numeric formatting and fixed DDF products used by the runtime."""
    value = value.strip()
    number_pattern = r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?'
    # DDFG may be written as a number or as the product DDF_SNOW * ICE_RATIO; only numeric
    # literals are multiplied.
    if re.fullmatch(number_pattern + r'(?:\s*\*\s*' + number_pattern + r')+', value):
        product = 1.0
        for factor in value.split('*'):
            product *= float(factor)
        return format(product, '.17g') if math.isfinite(product) else value
    if re.fullmatch(number_pattern, value):
        number = float(value)
        return format(number, '.17g') if math.isfinite(number) else value
    match = re.fullmatch(r'(\[[^\]]*\])(\s*,\s*Band\d+)?', value)
    if match:
        try:
            numbers = ast.literal_eval(match.group(1))
            if all(isinstance(number, (int, float)) and math.isfinite(number) for number in numbers):
                normalized = ','.join(format(float(number), '.17g') for number in numbers)
                return '[' + normalized + ']' + (match.group(2) or '').replace(' ', '')
        except (ValueError, SyntaxError):
            pass
    return value


def _configuration_values(model, cfg, adjustable=(), config_folder=None):
    config_folder = config_folder or model
    result = {}
    for section in cfg.sections():
        for key, value in cfg.items(section):
            if (section.lower(), key) in adjustable or _excluded_configuration_option(section, key):
                continue
            if section.lower() == 'calibration' and key == 'observation_file' and value:
                # Relative to Runmodel (sphy._normalize_runtime_paths); signed by its cell values.
                reference = Path(value).expanduser()
                reference = reference if reference.is_absolute() else model / reference
                digest = observation_content_sha256(reference)
                value = 'sha256:' + digest if digest else 'missing-observation:' + value
            elif value and not value.startswith(('[', '{')) and len(value) < 240:
                reference = Path(value).expanduser()
                for candidate in (reference,) if reference.is_absolute() else (
                        config_folder / reference, model / 'input' / reference, model / reference):
                    if candidate.is_file():
                        value = 'sha256:' + (routing_grid_sha256(candidate)
                                             if candidate.suffix.lower() in {'.map', '.tif', '.tiff'}
                                             else _file_sha256(candidate))
                        break
            result[section.lower() + '.' + key] = _normalized_configuration_value(value)
    return result


def effective_configuration(model):
    """Physical configuration of standard_global.cfg and the calibration template (files by content)."""
    model = Path(model)
    rows = _parameter_rows(model / 'Run_calibration' / 'parameter.csv')
    template, adjustable = _calibration_configuration(model, rows)
    cfg = configparser.RawConfigParser(inline_comment_prefixes=('#', ';'))
    cfg.read(model / 'standard_global.cfg', encoding='utf-8-sig')
    result = _configuration_values(model, cfg, adjustable)
    if template is not None:
        result['template.__present'] = '1'
        result.update({'template.' + key: value
                       for key, value in _configuration_values(
                           model, template, config_folder=model / 'Run_calibration').items()})
    return result


def assert_current_model(runmodel_folder, allow=()):
    """Refuse ranking/final selection after inputs or runtime changed without rebuilding.

    allow: changed parts that are tolerated. Returns the changed parts.
    """
    model = Path(runmodel_folder)
    stored = read_identity(model / 'input')
    if not stored:  # a model without an identity file is not checked
        return []
    if stored.get('version') != IDENTITY_VERSION:
        raise ValueError('Model identity is obsolete; rebuild the model before selecting calibration results.')
    observation = stored.get('observation_file', '')
    current = model_identity(model / 'input', str(model / observation) if observation else '',
                             stored.get('observation_windows', ''))
    parts = changed_parts(stored, current)
    if set(parts) - set(allow):
        raise ValueError('Calibration results do not match the current model (' + ', '.join(parts)
                         + ' changed). Rebuild and recalibrate before ranking.')
    return parts


def read_identity(input_folder):
    try:
        with open(os.path.join(str(input_folder), IDENTITY_FILE), "r", encoding="utf-8") as handle:
            stored = json.load(handle)
    except (OSError, ValueError):
        return None
    return stored if isinstance(stored, dict) else None


def write_identity(input_folder, identity):
    path = os.path.join(str(input_folder), IDENTITY_FILE)
    with open(path + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(identity, handle, indent=2, sort_keys=True)
    os.replace(path + ".tmp", path)


def changed_parts(stored, current, routing_rebuilt=False):
    """Changed parts (routing grid, observations, inputs, configuration, runtime) between two identities.

    Without a stored identity, earlier results of a model with code are unverifiable.
    """
    if not stored:
        if routing_rebuilt:
            return ["routing grid"]
        return ['unverified model identity'] if current.get('runtime_sha256') != _digest({}) else []
    parts = []
    if stored.get('version') != current.get('version'):
        parts.append('model identity')
    if stored.get("routing_grid_sha256", "") != current["routing_grid_sha256"]:
        parts.append("routing grid")
    # Winter months etc. live in standard_global.cfg but define the observations.
    configuration_changed = stored.get('configuration_sha256') != current.get('configuration_sha256')
    observation_settings_changed = (
        configuration_changed and stored.get('physical_configuration_sha256') is not None
        and stored.get('physical_configuration_sha256') == current.get('physical_configuration_sha256'))
    if (stored.get("observation_sha256", "") != current["observation_sha256"]
            or stored.get("observation_windows", "") != current["observation_windows"]
            or observation_settings_changed):
        parts.append("observations")
    if stored.get('inputs_sha256') != current.get('inputs_sha256'):
        parts.append('model inputs')
    if configuration_changed and not observation_settings_changed:
        parts.append('model configuration')
    if stored.get('runtime_sha256') != current.get('runtime_sha256'):
        parts.append('model runtime')
    return parts


def _has_content(path):
    if os.path.isdir(path):
        with os.scandir(path) as entries:
            return next(entries, None) is not None
    return os.path.isfile(path)


def archive_previous_results(runmodel_folder, reason):
    """Delete the old report, saved runs and outputs; the list of removed names, or None."""
    runmodel_folder = str(runmodel_folder)
    present = [name for name in ARCHIVED_NAMES if _has_content(os.path.join(runmodel_folder, name))]
    if not [name for name in present if name not in _REPORT_COMPANIONS]:
        return None
    for name in present:
        path = os.path.join(runmodel_folder, name)
        if os.path.isdir(path):
            shutil.rmtree(path)
        else:
            os.remove(path)
    os.makedirs(os.path.join(runmodel_folder, "output"), exist_ok=True)
    print(f"The {reason} changed, so the results of the previous model were deleted from "
          f"{runmodel_folder}: {', '.join(present)}. New calibration runs start a new calibration_run_report.csv.")
    return present


def archive_if_model_changed(runmodel_folder, input_folder, observation_file="", observation_windows="",
                             routing_rebuilt=False):
    """Delete the old results when the identity changed; (identity, removed names or None)."""
    current = model_identity(input_folder, observation_file, observation_windows)
    parts = changed_parts(read_identity(input_folder), current, routing_rebuilt)
    target = archive_previous_results(runmodel_folder, " and ".join(parts)) if parts else None
    return current, target

"""Command-line entrypoint for building HydroModel inputs from outlet points."""

from __future__ import annotations

import argparse
import ast
import configparser
import difflib
import os
import re
import sys
import time
import types
from importlib.machinery import SourceFileLoader
from pathlib import Path


CONFIG_MODULE_NAME = "config"
REPO_ROOT = Path(__file__).resolve().parent
DELINEATOR_ROOT = REPO_ROOT / "Basin_delineator"
DEFAULT_CONFIGFILE = REPO_ROOT / "hydromodel_config.py"
PROJECT_CFG_TEMPLATE = REPO_ROOT / "mother_template" / "preprocess" / "project_template.cfg"
PREPROCESS_CFG_TEMPLATE = REPO_ROOT / "mother_template" / "preprocess" / "SPHY_preprocess_config_template.cfg"
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))
from funcs.config_values import database_dir_from_env, normalize_path_text, parse_bool  # noqa: E402
from funcs.proj_data import ensure_proj_data  # noqa: E402

ensure_proj_data()  # before any GDAL import (delineation subprocesses run without an activated env)

# Names a config module may define besides the settings of hydromodel_config.py:
# bookkeeping of the loader and common path helpers of custom configs
# (HERE = folder of the config, REPO = repository root, ...).
CONFIG_EXTRA_NAMES = {"CONFIG_FILE", "CONFIG_DIR", "PROJECT_CFG",
                      "HERE", "REPO", "ROOT", "BASE", "BASE_DIR", "THIS_DIR", "REPO_ROOT", "PROJECT_ROOT",
                      "CONFIG_ROOT", "SCRIPT_DIR",
                      # boundary cache of website boundary jobs (funcs.boundary_cache): folder and status file
                      "BOUNDARY_CACHE_DIR", "BOUNDARY_CACHE_REPORT"}
CONFIG_PATH_KEYS = {
    "OUTLETS_CSV",
    "OUTPUT_DIR",
    "HYDROMODEL_OUTPUT_DIR",
    "MERIT_FDIR_DIR",
    "MERIT_ACCUM_DIR",
    "HIGHRES_CATCHMENTS_DIR",
    "LOWRES_CATCHMENTS_DIR",
    "RIVERS_DIR",
    "LEVEL2_BASINS_SHP",
    "PICKLE_DIR",
    "MAP_FOLDER",
    "GEE_PRIVATE_KEY_FILE",
    "SPHY_GLOBAL_DATABASE_DIR",
    "HUGONNET_CUMUL_CSV",
    "BARANDUN_CSV",
    "RGI_V6_SHP",
    "RGI_V6_ATTRIBUTES_CSV",
    "RGI_V7_SHP",
    "RGI_V7_ATTRIBUTES_CSV",
    "RGI7_RGI6_LINKS_CSV",
    "BASIN_DELINEATOR_DATABASE_DIR",
}


class ConfigFileError(ValueError):
    """Raised when the requested configfile cannot be loaded."""


def resolve_configfile(configfile: str | Path) -> Path:
    config_path = Path(configfile).expanduser()
    if not config_path.is_absolute():
        candidates = [
            Path.cwd() / config_path,
            REPO_ROOT / config_path,
            DELINEATOR_ROOT / config_path,
        ]
        for candidate in candidates:
            if candidate.is_file():
                return candidate.resolve()
        config_path = candidates[0]

    config_path = config_path.resolve()
    if not config_path.is_file():
        raise ConfigFileError(f"Configfile not found: {config_path}")

    return config_path


def normalize_path_value(value: object, base_dir: Path) -> object:
    if not isinstance(value, str):
        return value

    text = value.strip()
    if text == "":
        return value

    # C:/... becomes /mnt/c/... only under WSL/Linux; on Windows it stays a drive path.
    normalized = normalize_path_text(text)
    if re.match(r"^[A-Za-z]:/", normalized):
        return normalized

    path = Path(normalized).expanduser()
    if not path.is_absolute():
        path = base_dir / path
    return str(path.resolve())


# Path settings of hydromodel_config.py that are NOT resolved against the
# repository root: they stay relative to the folder of the config that runs.
CONFIG_DIR_RELATIVE_DEFAULTS = {"MAP_FOLDER"}
SETTINGS_FILE_RULE = (
    "the settings file may hold only `NAME = value` lines, where the value is plain (text, number, "
    "True/False/None, list, dict) or a text built from settings above it, written f\"{NAME}/...\"; code such as "
    "import, if, a function call or os.path is not allowed here. Put computed settings in your own config file "
    "and run `python build_hydromodel.py my_config.py`."
)


def _settings_statements(path: str | Path | None = None):
    """[(name, value node, line)] of a settings file; anything but ``NAME = value`` is an error."""
    path = Path(path or DEFAULT_CONFIGFILE)
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError) as exc:
        raise ConfigFileError(f"Cannot read the settings file {path}: {exc}") from exc
    statements = []
    for index, node in enumerate(tree.body):
        if (index == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)):
            continue  # docstring
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            statements.append((node.targets[0].id, node.value, node.lineno))
            continue
        raise ConfigFileError(f"{path} line {node.lineno}: {SETTINGS_FILE_RULE}")
    return statements


def _setting_value(node, namespace: dict, where: str):
    """Value of one settings line: a literal, or an f-string of settings defined above it."""
    if isinstance(node, ast.JoinedStr):
        parts = []
        for part in node.values:
            if isinstance(part, ast.Constant) and isinstance(part.value, str):
                parts.append(part.value)
            elif (isinstance(part, ast.FormattedValue) and isinstance(part.value, ast.Name)
                  and part.conversion == -1 and part.format_spec is None):
                if part.value.id not in namespace:
                    raise ConfigFileError(f"{where}: {{{part.value.id}}} is not a setting defined above this line.")
                parts.append(str(namespace[part.value.id]))
            else:
                raise ConfigFileError(f"{where}: {SETTINGS_FILE_RULE}")
        return "".join(parts)
    try:
        return ast.literal_eval(node)
    except (ValueError, SyntaxError):
        raise ConfigFileError(f"{where}: {SETTINGS_FILE_RULE}") from None


def built_setting_names(path: str | Path | None = None) -> list[str]:
    """Settings of hydromodel_config.py that are built from other settings (f-strings), in file order."""
    return [name for name, node, _ in _settings_statements(path) if isinstance(node, ast.JoinedStr)]


def read_settings_file(path: str | Path | None = None, overrides: dict | None = None) -> dict:
    """{name: value} of a settings file, read without executing it; ``overrides`` replace lines before later lines use them."""
    path = Path(path or DEFAULT_CONFIGFILE)
    overrides = dict(overrides or {})
    settings = {}
    for name, node, lineno in _settings_statements(path):
        settings[name] = overrides[name] if name in overrides else _setting_value(
            node, settings, f"{path} line {lineno}")
    return settings


def _resolved_settings(overrides: dict | None = None, run_dir: Path | None = None) -> dict:
    """hydromodel_config.py evaluated with ``overrides``, relative paths resolved against the repository root.

    MAP_FOLDER resolves against ``run_dir``; HYDRO2GO_TP_DATABASE_DIR replaces the root unless ``overrides`` set it.
    """
    overrides = dict(overrides or {})
    if not str(overrides.get("SPHY_GLOBAL_DATABASE_DIR") or "").strip():
        # A blank root counts as not set: paths built from "" would start at the filesystem root.
        overrides.pop("SPHY_GLOBAL_DATABASE_DIR", None)
        if database_dir_from_env():
            overrides["SPHY_GLOBAL_DATABASE_DIR"] = database_dir_from_env()
    default_dir = Path(DEFAULT_CONFIGFILE).resolve().parent
    settings = read_settings_file(DEFAULT_CONFIGFILE, overrides)
    for key in CONFIG_PATH_KEYS:
        if key in settings and key not in overrides:
            base = (run_dir or default_dir) if key in CONFIG_DIR_RELATIVE_DEFAULTS else default_dir
            settings[key] = normalize_path_value(settings[key], base)
    return settings


def default_settings() -> dict:
    """The final settings of hydromodel_config.py alone (paths absolute, repository root)."""
    return _resolved_settings()


def _defaults_module(name: str = "hydromodel_config"):
    """Module with the default settings; it stands in for ``hydromodel_config`` while a custom config runs."""
    module = types.ModuleType(name)
    module.__file__ = str(DEFAULT_CONFIGFILE)
    vars(module).update(default_settings())
    return module


def shared_defaults():
    """The final default settings (hydromodel_config.py alone) as a module object."""
    return _defaults_module("hydromodel_config_shared_defaults")


def config_setting_names(path: Path | None = None) -> set[str]:
    """Upper-case names assigned at the top level of hydromodel_config.py (the config schema)."""
    tree = ast.parse(Path(path or DEFAULT_CONFIGFILE).read_text(encoding="utf-8"))
    names = set()
    for node in tree.body:
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets = [node.target]
        for target in targets:
            if isinstance(target, ast.Name) and target.id.isupper():
                names.add(target.id)
    return names


def check_config_setting_names(config_module, config_path: Path) -> None:
    """A config that assigns an unknown upper-case name (a typo) is an error."""
    known = config_setting_names() | CONFIG_EXTRA_NAMES
    unknown = sorted(name for name, value in vars(config_module).items()
                     if name.isupper() and not name.startswith("_") and name not in known
                     and not isinstance(value, types.ModuleType) and not callable(value))
    if not unknown:
        return
    hints = []
    for name in unknown:
        close = difflib.get_close_matches(name, sorted(known), n=1, cutoff=0.6)
        hints.append(f"{name}" + (f" (did you mean {close[0]}?)" if close else ""))
    raise ConfigFileError(
        f"{config_path} defines setting(s) that hydromodel_config.py does not know: " + ", ".join(hints) +
        ". Settings are checked by name so a typo cannot pass silently; see hydromodel_config.py for the list."
    )


def _assigned_names(config_path: Path) -> set[str]:
    """Names a config file assigns at module level, including inside if/try/with/for/while blocks."""
    try:
        tree = ast.parse(Path(config_path).read_text(encoding="utf-8"), filename=str(config_path))
    except (OSError, SyntaxError, ValueError):
        return set()
    names: set[str] = set()

    def add_target(target) -> None:
        if isinstance(target, ast.Name):
            names.add(target.id)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for item in target.elts:
                add_target(item)
        elif isinstance(target, ast.Starred):
            add_target(target.value)

    def visit(statements) -> None:
        for node in statements:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    add_target(target)
            elif isinstance(node, ast.AugAssign) or (isinstance(node, ast.AnnAssign) and node.value is not None):
                add_target(node.target)
            elif isinstance(node, (ast.If, ast.For, ast.While, ast.With, ast.Try)):
                if isinstance(node, ast.For):
                    add_target(node.target)
                if isinstance(node, ast.With):
                    for item in node.items:
                        if item.optional_vars is not None:
                            add_target(item.optional_vars)
                visit(node.body)
                visit(getattr(node, "orelse", []))
                visit(getattr(node, "finalbody", []))
                for handler in getattr(node, "handlers", []):
                    visit(handler.body)

    visit(tree.body)
    return names


def _explicit_settings(config_module, stand_in, config_dir: Path, config_path: Path | None = None) -> dict:
    """{name: value} of the settings a custom config assigns or changes itself, paths resolved against its folder.

    Names only imported from hydromodel_config and blank database paths (built from their root) are not explicit.
    """
    known = config_setting_names()
    built = set(built_setting_names())
    assigned = _assigned_names(config_path) if config_path is not None else set()
    unset = object()
    explicit = {}
    for name, value in vars(config_module).items():
        if name not in known:
            continue
        if name not in assigned:
            inherited = getattr(stand_in, name, unset)
            if inherited is not unset and (
                    value is inherited or (type(value) is type(inherited) and value == inherited)):
                continue
        if name in built and str(value or "").strip() == "":
            continue
        explicit[name] = normalize_path_value(value, config_dir) if name in CONFIG_PATH_KEYS else value
    return explicit


def _fill_settings(config_module, explicit: dict, config_dir: Path) -> None:
    """Set every setting of hydromodel_config.py on the module; ``explicit`` values win, and built paths follow them."""
    for name, value in _resolved_settings(explicit, run_dir=config_dir).items():
        setattr(config_module, name, value)


# ---------------------------------------------------------------------------
# project.cfg overlay (INI, mother_template/preprocess/project_template.cfg)
# ---------------------------------------------------------------------------
# [section][key] -> (hydromodel_config setting, converter) or ("Section", "cfg key")
# for keys written into PREPROCESS_CFG_OVERRIDES.
def _int_text(value: str, name: str) -> int:
    try:
        return int(str(value).strip())
    except ValueError as exc:
        raise ConfigFileError(f"project.cfg {name} must be a whole number, got {value!r}.") from exc


def _float_text(value: str, name: str) -> float:
    try:
        return float(str(value).strip())
    except ValueError as exc:
        raise ConfigFileError(f"project.cfg {name} must be a number, got {value!r}.") from exc


SAVE_SIMU_LEVELS = ("no", "compact", "full")


def _save_simu_text(value: str, name: str) -> str:
    level = str(value).strip().lower()
    if level not in SAVE_SIMU_LEVELS:
        raise ConfigFileError(f"project.cfg {name} must be no, compact or full, got {value!r}.")
    return level


def _gmb_source_text(value: str, name: str) -> str:
    source = str(value).strip().lower()
    if source not in ("hugonnet", "barandun"):
        raise ConfigFileError(f"project.cfg {name} must be hugonnet or barandun, got {value!r}.")
    return source


def _year_range_text(value: str, name: str) -> tuple[int, int]:
    match = re.fullmatch(r"\s*(\d{4})\s*-\s*(\d{4})\s*", str(value))
    if not match or int(match.group(1)) > int(match.group(2)):
        raise ConfigFileError(f"project.cfg {name} must be a year range such as 2001-2025, got {value!r}.")
    return int(match.group(1)), int(match.group(2))


PROJECT_CFG_SETTINGS = {
    "paths": {
        "database_root": ("SPHY_GLOBAL_DATABASE_DIR", str),
        "outlets": ("OUTLETS_CSV", str),
        "output_dir": ("OUTPUT_DIR", str),
        "cache_dir": ("cache_dir", str),  # environment variables of the caches (see apply_project_cfg)
        # Land-cover product of [Database] landuse_file: a src/funcs/landuse_catalog.py key or a file path.
        "land_use": ("Database", "landuse_file"),
        # Soil product: a src/funcs/soil_catalog.py key (hihydrosoil, soilgrids_sr2006).
        "soil": ("SOIL_SOURCE", str),
        # Saxton & Rawls gravel correction of soilgrids_sr2006 (yes/no).
        "soil_gravel_correction": ("SOIL_GRAVEL_CORRECTION", parse_bool),
        # Glacier outlines (rgi6, rgi7) and ice thickness (farinotti, iceboost): src/funcs/glacier_catalog.py.
        "glacier_outlines": ("GLACIER_OUTLINES", str),
        "ice_thickness": ("ICE_THICKNESS", str),
    },
    "gee": {
        "project": ("GEE_PROJECT", str),
        "service_account": ("GEE_SERVICE_ACCOUNT", str),
        "private_key_file": ("GEE_PRIVATE_KEY_FILE", str),
    },
    "build": {
        "basin_fraction_weighting": ("BASIN_FRACTION_WEIGHTING", str),
        "clone_cover_polygon": ("CLONE_COVER_POLYGON", parse_bool),
        "isolated_basins": ("GENERATE_ISOLATED_HYDROMODEL", str),
    },
    "observations": {
        "scf_bands": ("GEE_SNOW_ELEV_BANDS", _int_text),
        "scf_ndsi_threshold": ("GEE_SNOW_NDSI_THRESHOLD", _int_text),
        "scf_min_valid_fraction": ("SCF_MIN_VALID_FRACTION", _float_text),
        "scf_exclude_glacier": ("SCF_EXCLUDE_GLACIER", parse_bool),
        "snow_years": (("GEE_SNOW_START_YEAR", "GEE_SNOW_END_YEAR"), _year_range_text),
        "gmb_years": (("GMB_START_YEAR", "GMB_END_YEAR"), _year_range_text),
        "gmb_source": ("GMB_SOURCE", _gmb_source_text),
    },
    # Whole sections copied into PREPROCESS_CFG_OVERRIDES[<template section>]
    # (keys checked against the preprocess cfg template).
    "forcing": "Forcing",
    "glacier": "Glacier",
    "snow": "Snow",
    "calibration": {
        "partition": ("Calibration", "partition"),
        "agents_num": ("Calibration", "agents_num"),
        "smart_tune": ("Calibration", "smart-tune-weight"),
        "smart_tune_max_rounds": ("Calibration", "smart-tune-max-rounds"),
        "smart_tune_noptmax": ("Calibration", "smart-tune-noptmax"),
        "smart_tune_install_final": ("Calibration", "smart-tune-install-final"),
        # Own parameter table (default_parameter.csv layout); blank = the default table.
        "parameter_csv": ("Calibration", "parameter_csv"),
        # Run outputs saved by every calibration model run: no, compact or full.
        "save_simu": ("CALIBRATION_SAVE_SIMU", _save_simu_text),
    },
}
CACHE_ENVIRONMENT = (
    ("SPHY_FORCING_CUT_CACHE", "forcing_cuts"),
    ("SPHY_GLACIER_VECTOR_CACHE", "glacier_vector"),
    ("HYDRO2GO_MODIS_PIXEL_CACHE", "modis_scf_pixels"),
)


def _template_section_keys(template_path: Path = PREPROCESS_CFG_TEMPLATE) -> dict[str, dict[str, str]]:
    parser = configparser.RawConfigParser(inline_comment_prefixes=("#", ";"))
    with open(template_path, "r", encoding="utf-8") as handle:
        parser.read_file(handle, source=str(template_path))
    return {section: {key.lower(): key for key in parser[section]} for section in parser.sections()}


def apply_project_cfg(config_module, project_path: Path) -> dict:
    """Apply the [section] key = value pairs of project.cfg to the config module; returns what was applied."""
    project_path = Path(project_path).expanduser()
    if not project_path.is_file():
        raise ConfigFileError(f"PROJECT_CFG / --project not found: {project_path}")
    parser = configparser.RawConfigParser(inline_comment_prefixes=("#", ";"))
    parser.optionxform = str
    with open(project_path, "r", encoding="utf-8") as handle:
        parser.read_file(handle, source=str(project_path))
    project_dir = project_path.resolve().parent
    template_keys = _template_section_keys()
    overrides = {section: dict(values) for section, values in
                 (getattr(config_module, "PREPROCESS_CFG_OVERRIDES", {}) or {}).items()}
    applied = {}
    for section in parser.sections():
        spec = PROJECT_CFG_SETTINGS.get(section.lower())
        if spec is None:
            raise ConfigFileError(
                f"{project_path}: unknown section [{section}]; sections are "
                f"{', '.join('[' + s + ']' for s in PROJECT_CFG_SETTINGS)}."
            )
        for key, raw in parser.items(section):
            value = str(raw).strip()
            if value == "":
                continue  # blank = keep the config value
            name = f"[{section}] {key}"
            if isinstance(spec, str):
                # Whole section -> PREPROCESS_CFG_OVERRIDES[template section].
                known = template_keys.get(spec, {})
                if key.lower() not in known:
                    raise ConfigFileError(
                        f"{project_path}: {name} is not a key of the preprocess cfg template section [{spec}] "
                        f"({', '.join(sorted(known.values()))}).")
                overrides.setdefault(spec, {})[known[key.lower()]] = value
                applied[f"PREPROCESS_CFG_OVERRIDES[{spec}][{known[key.lower()]}]"] = value
                continue
            entry = spec.get(key.lower())
            if entry is None:
                raise ConfigFileError(
                    f"{project_path}: unknown key {name}; [{section}] accepts {', '.join(sorted(spec))}.")
            if isinstance(entry[1], str):
                cfg_section, cfg_key = entry
                # (template section, cfg key) -> PREPROCESS_CFG_OVERRIDES
                if cfg_section == "Calibration" and cfg_key == "smart-tune-weight":
                    enabled = parse_bool(value, name)
                    config_module.SPHY_SMART_TUNE_ENABLED = enabled
                    value = "yes" if enabled else "no"
                    applied["SPHY_SMART_TUNE_ENABLED"] = enabled
                elif cfg_key in ("smart-tune-install-final",):
                    value = "yes" if parse_bool(value, name) else "no"
                elif cfg_key in ("smart-tune-max-rounds", "smart-tune-noptmax"):
                    value = str(_int_text(value, name))
                elif cfg_key == "parameter_csv":
                    value = normalize_path_value(value, project_dir)  # relative to project.cfg
                elif cfg_key == "landuse_file":
                    from funcs import landuse_catalog
                    # A catalog key names its file below the database root; a path is relative to project.cfg.
                    value = (landuse_catalog.cfg_value(value) if landuse_catalog.resolve(value)
                             else normalize_path_value(value, project_dir))
                overrides.setdefault(cfg_section, {})[cfg_key] = value
                applied[f"PREPROCESS_CFG_OVERRIDES[{cfg_section}][{cfg_key}]"] = value
                continue
            target, converter = entry
            if target == "cache_dir":
                cache_root = Path(normalize_path_value(value, project_dir))
                for variable, folder in CACHE_ENVIRONMENT:
                    os.environ.setdefault(variable, str(cache_root / folder))
                applied["cache_dir"] = str(cache_root)
                continue
            try:
                converted = converter(value, name) if converter is not str else value
            except ValueError as exc:
                raise ConfigFileError(f"{project_path}: {exc}") from exc
            if isinstance(target, tuple):
                for setting, item in zip(target, converted):
                    setattr(config_module, setting, item)
                    applied[setting] = item
                continue
            if target in CONFIG_PATH_KEYS:
                converted = normalize_path_value(converted, project_dir)
            setattr(config_module, target, converted)
            applied[target] = converted
    config_module.PREPROCESS_CFG_OVERRIDES = overrides
    config_module.PROJECT_CFG = str(project_path.resolve())
    return applied


def load_config_module(configfile: str | Path, project_cfg: str | Path | None = None):
    """Build module ``config`` from hydromodel_config.py, a custom config (only the settings that differ) and project.cfg.

    Relative paths resolve against the folder of the file that sets them; database paths follow their root.
    """
    config_path = resolve_configfile(configfile)
    run_dir = config_path.parent.resolve()
    is_default_config = config_path == Path(DEFAULT_CONFIGFILE).resolve()
    previous_config = sys.modules.get(CONFIG_MODULE_NAME)
    config_module = types.ModuleType(CONFIG_MODULE_NAME)
    config_module.__file__ = str(config_path)
    sys.modules[CONFIG_MODULE_NAME] = config_module

    config_dir = str(config_path.parent)
    added_config_dir = False
    explicit = {}
    try:
        if not is_default_config:
            if config_dir not in sys.path:
                sys.path.insert(0, config_dir)
                added_config_dir = True
            missing = object()
            previous_defaults = sys.modules.get("hydromodel_config", missing)
            stand_in = _defaults_module()
            sys.modules["hydromodel_config"] = stand_in
            try:
                SourceFileLoader(CONFIG_MODULE_NAME, str(config_path)).exec_module(config_module)
            finally:
                if previous_defaults is missing:
                    sys.modules.pop("hydromodel_config", None)
                else:
                    sys.modules["hydromodel_config"] = previous_defaults
            check_config_setting_names(config_module, config_path)
            explicit = _explicit_settings(config_module, stand_in, run_dir, config_path)
        _fill_settings(config_module, explicit, run_dir)
        config_module.CONFIG_FILE = str(config_path)
        config_module.CONFIG_DIR = str(run_dir)
        project = project_cfg or str(getattr(config_module, "PROJECT_CFG", "") or "").strip()
        if project:
            project_file = Path(normalize_path_value(str(project), run_dir))
            applied = apply_project_cfg(config_module, project_file)
            # Values of project.cfg are explicit too: paths built from a root it sets follow that root.
            for name in config_setting_names():
                if name in applied or name in ("PREPROCESS_CFG_OVERRIDES", "PROJECT_CFG"):
                    explicit[name] = getattr(config_module, name)
            _fill_settings(config_module, explicit, run_dir)
            print(f"Applied project overlay {project_file}: " +
                  (", ".join(f"{k} = {v!r}" for k, v in applied.items()) or "no values"))
        _apply_soil_source(config_module)
        _apply_glacier_area(config_module)
        _apply_glacier_sources(config_module)
        _apply_calibration_save_simu(config_module)
    except Exception:
        if previous_config is None:
            sys.modules.pop(CONFIG_MODULE_NAME, None)
        else:
            sys.modules[CONFIG_MODULE_NAME] = previous_config
        raise
    finally:
        if added_config_dir:
            try:
                sys.path.remove(config_dir)
            except ValueError:
                pass

    print(f"Using configfile: {config_path}" + ("" if is_default_config else
                                                 f" (settings it does not define come from {DEFAULT_CONFIGFILE})"))
    return config_module


def _add_overrides(config_module, section, updates) -> None:
    """Add updates to PREPROCESS_CFG_OVERRIDES[section]; keys already there (any case) win."""
    overrides = {name: dict(values) for name, values in
                 (getattr(config_module, "PREPROCESS_CFG_OVERRIDES", None) or {}).items()}
    target = overrides.setdefault(section, {})
    present = {key.lower() for key in target}
    new = {key: value for key, value in updates.items() if key.lower() not in present}
    if not new:
        return
    target.update(new)
    config_module.PREPROCESS_CFG_OVERRIDES = overrides


def _apply_soil_source(config_module) -> None:
    """SOIL_SOURCE / SOIL_GRAVEL_CORRECTION -> PREPROCESS_CFG_OVERRIDES[Database]; template defaults are not written."""
    from funcs import soil_catalog
    value = str(getattr(config_module, "SOIL_SOURCE", "") or "").strip()
    product = soil_catalog.resolve(value)
    if product is None:
        raise ConfigFileError(f"SOIL_SOURCE = {value!r} is not one of {', '.join(soil_catalog.keys())}.")
    try:
        gravel = parse_bool(getattr(config_module, "SOIL_GRAVEL_CORRECTION", True), "SOIL_GRAVEL_CORRECTION",
                            default=True)
    except ValueError as exc:
        raise ConfigFileError(str(exc)) from exc
    updates = {}
    if product is not soil_catalog.DEFAULT:
        updates["soil_source"] = product.key
    if not gravel:
        updates["soil_gravel_correction"] = "no"
    _add_overrides(config_module, "Database", updates)


def _apply_glacier_area(config_module) -> None:
    """GLACIER_AREA_METHOD / GLACIER_FREEZE_UNTIL_YEAR -> PREPROCESS_CFG_OVERRIDES[Glacier] (explicit overrides win)."""
    method = str(getattr(config_module, "GLACIER_AREA_METHOD", "delta_h") or "").strip().lower()
    if method not in ("delta_h", "va_glacier", "row"):
        raise ConfigFileError(f"GLACIER_AREA_METHOD = {method!r} is not one of delta_h, va_glacier, row.")
    freeze = getattr(config_module, "GLACIER_FREEZE_UNTIL_YEAR", 0) or 0
    if isinstance(freeze, bool) or not isinstance(freeze, int) or freeze < 0:
        raise ConfigFileError(f"GLACIER_FREEZE_UNTIL_YEAR = {freeze!r} must be a year or 0 (off).")
    if method == "delta_h" and freeze == 0:          # the values of the preprocess template
        return
    _add_overrides(config_module, "Glacier", {"glacier_area_method": method, "glacier_freeze_until_year": str(freeze)})


def _apply_glacier_sources(config_module) -> None:
    """GLACIER_OUTLINES / ICE_THICKNESS -> the glacier paths of PREPROCESS_CFG_OVERRIDES[Database] that differ from the template."""
    from funcs import glacier_catalog
    try:
        outlines = glacier_catalog.check_outlines(getattr(config_module, "GLACIER_OUTLINES", None))
        thickness = glacier_catalog.check_thickness(getattr(config_module, "ICE_THICKNESS", None))
        glacier_catalog.check_combination(outlines, thickness)
    except ValueError as exc:
        raise ConfigFileError(str(exc)) from exc
    _add_overrides(config_module, "Database", glacier_catalog.cfg_updates(outlines, thickness))


def _apply_calibration_save_simu(config_module) -> None:
    """CALIBRATION_SAVE_SIMU -> PREPROCESS_CFG_OVERRIDES[Calibration]; the template default "no" is not written."""
    raw = getattr(config_module, "CALIBRATION_SAVE_SIMU", "no")
    level = str(raw if raw is not None else "").strip().lower()
    if level not in SAVE_SIMU_LEVELS:
        raise ConfigFileError(f"CALIBRATION_SAVE_SIMU must be no, compact or full, got {raw!r}.")
    if level != "no":
        _add_overrides(config_module, "Calibration", {"calibration_save_simu": level})


def ensure_delineator_on_path() -> None:
    delineator_path = str(DELINEATOR_ROOT)
    if delineator_path not in sys.path:
        sys.path.insert(0, delineator_path)


def parse_args(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        description="Build HydroModel inputs from outlet points and optionally run SPHY preprocessing."
    )
    parser.add_argument(
        "configfile",
        metavar="configfile",
        nargs="?",
        default=str(DEFAULT_CONFIGFILE),
        help=(
            "Path to the config file to use. Defaults to hydromodel_config.py (the one settings file). "
            "A custom file may hold only the settings that differ; the rest comes from hydromodel_config.py."
        ),
    )
    parser.add_argument(
        "--project",
        metavar="project.cfg",
        help=(
            "Optional INI overlay with the per-project settings (paths, GEE project, build method, "
            "observation years, forcing/glacier/snow keys, Slurm partition, Smart Tune switches); "
            "template mother_template/preprocess/project_template.cfg. Overrides PROJECT_CFG of the config."
        ),
    )
    parser.add_argument(
        "--boundary-only",
        action="store_true",
        help="Write basin boundaries only; skip statistics, maps, observations and SPHY preprocessing.",
    )
    parser.add_argument('--update-code-only', action='store_true',
                        help='Update existing model and Run_calibration runtime code only; preserve inputs and configuration.')
    parser.add_argument('--update-calibration-only', action='store_true',
                        help='Update existing calibration selections from outlet switches without rebuilding inputs.')
    parser.add_argument('--dry-run', action='store_true',
                        help='Preview either update mode without writing files.')
    parser.add_argument('--folder-contains',
                        help='With either update mode, select basin folders containing this text (case insensitive).')
    parser.add_argument(
        "--skip-scf",
        action="store_true",
        help=("Allow the conditional reuse of an existing SCF workbook: it is reused only when its manifest "
              "still matches the SCF support, MODIS pixels and snow settings; a stale or missing workbook is "
              "recalculated (this never forces a stale workbook)."),
    )
    parser.add_argument(
        "--skip-gmb",
        action="store_true",
        help=("Allow the conditional reuse of an existing local Hugonnet GMB workbook: it is reused only when "
              "its manifest still matches; a stale or missing workbook is recalculated (this never forces a "
              "stale workbook)."),
    )
    parser.add_argument(
        "--skip-sphy-glacier",
        action="store_true",
        help=(
            "Set prepare_glacier=no in generated SPHY preprocess cfg files; "
            "forcing generation remains enabled."
        ),
    )
    parser.add_argument(
        "--skip-sphy-forcing",
        action="store_true",
        help="Set prepare_forcing=no in generated SPHY preprocess cfg files.",
    )
    parser.add_argument(
        "--skip-sphy-calibration-files",
        action="store_true",
        help="Set prepare_calibration_files=no in generated SPHY preprocess cfg files.",
    )
    parser.add_argument(
        "--group",
        help=(
            "Only run outlets whose `group` column matches this value. "
            "When omitted, all groups are processed."
        ),
    )
    parser.add_argument(
        "--hydroout",
        help=(
            "Optional HydroModel output root. When omitted, the workflow uses "
            "OUTPUT_DIR/HydroModel_IsolatedBasins or OUTPUT_DIR/HydroModel "
            "based on GENERATE_ISOLATED_HYDROMODEL."
        ),
    )
    return parser.parse_args(argv)


def print_timing(label: str, seconds: float):
    print(f"[Timing] {label}: {seconds:.2f} s")


def basin_result_to_config_df(gages_df):
    """Return a config dataframe whether basin id is an index or a column."""
    if "id" in gages_df.columns:
        return gages_df.reset_index(drop=True)
    return gages_df.reset_index()


class DelineationFailedError(RuntimeError):
    """Outlets could not be delineated; observations/SPHY models are not built."""


def stop_on_failed_outlets(result, output_dir) -> None:
    """Stop before observations and SPHY preprocessing when any outlet failed to delineate."""
    failed = dict(getattr(result, "failed", {}) or {})
    if not failed:
        return
    lines = "\n  ".join(f"{basin_id}: {reason}" for basin_id, reason in failed.items())
    raise DelineationFailedError(
        f"Delineation failed for {len(failed)} outlet(s); observations and SPHY models are not built:\n  {lines}\n"
        f"See {Path(str(output_dir)) / 'FAILED.csv'}. Fix the outlet coordinates (or SEARCH_DIST) or remove "
        "these rows, then rerun."
    )


def build_hydromodel(
    configfile: str | Path | None = None,
    skip_scf: bool = False,
    skip_gmb: bool = False,
    skip_sphy_glacier: bool = False,
    skip_sphy_forcing: bool = False,
    skip_sphy_calibration_files: bool = False,
    selected_group: str | None = None,
    hydroout: str | None = None,
    boundary_only: bool = False,
    project_cfg: str | Path | None = None,
):
    # On macOS, loading PCRaster after GDAL/GeoPandas can abort at shutdown: import it first when installed.
    if sys.platform == 'darwin':
        from importlib.util import find_spec
        if find_spec('pcraster') is not None:
            import pcraster  # noqa: F401
    if configfile is not None:
        load_config_module(configfile, project_cfg=project_cfg)
    elif CONFIG_MODULE_NAME not in sys.modules:
        load_config_module(DEFAULT_CONFIGFILE, project_cfg=project_cfg)

    config = sys.modules[CONFIG_MODULE_NAME]
    # With BOUNDARY_CACHE_DIR, a stored result of the same outlet input is written before any GIS import.
    boundary_cache = None
    if boundary_only and selected_group is None:
        from funcs.boundary_cache import BoundaryCacheSession
        boundary_cache = BoundaryCacheSession.open(config)
        if boundary_cache is not None and boundary_cache.restore_exact():
            boundary_cache.finish()
            print_timing("Boundary-only workflow (from cache)", boundary_cache.report["total_seconds"])
            return types.SimpleNamespace(gages_df=None, failed={},
                                         output_csv_filename=str(Path(str(config.OUTPUT_DIR)) / "OUTPUT.csv"))

    ensure_delineator_on_path()
    from delineator.basin_delineation import delineate_basins, filter_outlets_by_group, read_outlets_table
    from delineator.preflight import PreflightError, run_build_preflight

    try:
        windows_per_model = _calibration_windows_per_model()
    except ValueError as exc:
        raise ConfigFileError(str(exc)) from exc
    # Paths, database files, forcing coverage and PREPROCESS_CFG_OVERRIDES are
    # checked before any delineation or Earth Engine request.
    if not Path(str(config.OUTLETS_CSV)).is_file():
        raise ConfigFileError(
            f"OUTLETS_CSV not found: {config.OUTLETS_CSV} (set OUTLETS_CSV in the config file; a relative path "
            f"is resolved relative to {getattr(config, 'CONFIG_DIR', 'the config folder')})."
        )
    try:
        outlets = filter_outlets_by_group(read_outlets_table(config.OUTLETS_CSV), selected_group)
        run_build_preflight(config, outlets, boundary_only=boundary_only,
                            skip_sphy_forcing=skip_sphy_forcing, skip_sphy_glacier=skip_sphy_glacier,
                            skip_scf=skip_scf)
    except PreflightError as exc:
        raise ConfigFileError(str(exc)) from exc
    if skip_scf:
        print("SCF skip enabled: SCF workbooks whose manifest still matches are reused; others are recalculated.")
    if skip_gmb:
        print("GMB skip enabled: local Hugonnet GMB workbooks whose manifest still matches are reused; "
              "others are recalculated.")

    workflow_start = time.perf_counter()
    try:
        result = delineate_basins(
            skip_scf=skip_scf,
            skip_gmb=skip_gmb,
            selected_group=selected_group,
            boundary_only=boundary_only,
            boundary_cache=boundary_cache,
        )
        if boundary_cache is not None:
            boundary_cache.store_exact(result.failed)
    finally:
        if boundary_cache is not None:
            boundary_cache.finish()

    if boundary_only:
        print_timing("Boundary-only workflow", time.perf_counter() - workflow_start)
        return result

    from delineator.observation_package import (
        observations_enabled,
        prepare_observation_package,
    )
    from delineator.sphy_runner import run_generated_preprocess_cfgs

    config_df = basin_result_to_config_df(result.gages_df)
    if observations_enabled(config_df):
        stop_on_failed_outlets(result, getattr(sys.modules[CONFIG_MODULE_NAME], "OUTPUT_DIR", ""))
        generated_preprocess_cfgs = prepare_observation_package(
            config_df=config_df,
            skip_sphy_glacier=skip_sphy_glacier,
            skip_sphy_forcing=skip_sphy_forcing,
            skip_sphy_calibration_files=skip_sphy_calibration_files,
            skip_scf=skip_scf,
            skip_gmb=skip_gmb,
            hydroout=hydroout,
        )
        run_generated_preprocess_cfgs(generated_preprocess_cfgs)
        write_calibration_window_figures(generated_preprocess_cfgs, windows_per_model)

    print_timing("Total HydroModel build workflow", time.perf_counter() - workflow_start)
    return result


def _calibration_windows_per_model() -> bool:
    config = sys.modules.get(CONFIG_MODULE_NAME)
    return parse_bool(getattr(config, "CALIBRATION_WINDOWS_PER_MODEL", False), "CALIBRATION_WINDOWS_PER_MODEL")


def write_calibration_window_figures(preprocess_cfgs, per_model: bool = False) -> None:
    """calibration_windows.html/.jpg in each HydroModel root, or with ``per_model`` in each model folder."""
    cfgs = sorted({Path(cfg).resolve() for cfg in preprocess_cfgs or []})
    if per_model:
        targets = [(cfg.parent, [cfg]) for cfg in cfgs]
    else:
        targets = [(root, None) for root in sorted({cfg.parent.parent for cfg in cfgs})]
    for folder, only in targets:
        try:
            from src.funcs.calibration_windows_figure import write_calibration_windows_figure
            for written in write_calibration_windows_figure(folder, only):
                print(f"Calibration windows figure: {written}")
        except Exception as exc:  # a figure must never fail the build
            print(f"Warning: calibration windows figure of {folder} not written: {exc}")


def redraw_calibration_windows(update_summary, per_model: bool = False) -> None:
    """Redraw calibration_windows.html/.jpg after --update-calibration-only."""
    write_calibration_window_figures([cfg for item in update_summary or []
                                      for cfg in Path(item["model"]).parent.glob("*preprocess.cfg")], per_model)


def main(argv: list[str] | None = None) -> int:
    # Line by line, so a log file keeps this output in order with that of the preprocess subprocesses.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    args = parse_args(argv)
    try:
        if args.update_code_only or args.update_calibration_only:
            if args.update_code_only and args.update_calibration_only:
                raise ConfigFileError('Choose only one update mode.')
            mode = '--update-calibration-only' if args.update_calibration_only else '--update-code-only'
            if args.boundary_only or args.group or any((args.skip_scf, args.skip_gmb,
                    args.skip_sphy_glacier, args.skip_sphy_forcing, args.skip_sphy_calibration_files)):
                raise ConfigFileError(f'{mode} cannot be combined with boundary, group or skip options.')
            from src.update_model_code import update_code
            config = load_config_module(args.configfile, project_cfg=args.project)
            try:
                isolated = parse_bool(getattr(config, 'GENERATE_ISOLATED_HYDROMODEL', 'yes'),
                                      'GENERATE_ISOLATED_HYDROMODEL')
            except ValueError as exc:
                raise ConfigFileError(str(exc)) from exc
            root = args.hydroout or getattr(config, 'HYDROMODEL_OUTPUT_DIR', '') or (
                Path(config.OUTPUT_DIR) / ('HydroModel_IsolatedBasins' if isolated else 'HydroModel'))
            try:
                if args.update_calibration_only:
                    from src.update_calibration import update_calibration
                    summary = update_calibration(REPO_ROOT, root, config.OUTLETS_CSV, args.dry_run,
                                                 args.folder_contains)
                    if not args.dry_run:
                        redraw_calibration_windows(summary, _calibration_windows_per_model())
                else:
                    update_code(REPO_ROOT, root, args.dry_run, args.folder_contains)
            except ValueError as exc:
                raise ConfigFileError(str(exc)) from exc
            return 0
        if args.dry_run or args.folder_contains:
            raise ConfigFileError('--dry-run and --folder-contains require an update mode.')
        build_hydromodel(
            configfile=args.configfile,
            skip_scf=args.skip_scf,
            skip_gmb=args.skip_gmb,
            skip_sphy_glacier=args.skip_sphy_glacier,
            skip_sphy_forcing=args.skip_sphy_forcing,
            skip_sphy_calibration_files=args.skip_sphy_calibration_files,
            selected_group=args.group,
            hydroout=args.hydroout,
            boundary_only=args.boundary_only,
            project_cfg=args.project,
        )
    except (ConfigFileError, DelineationFailedError) as exc:
        raise SystemExit(f"Error: {exc}") from exc
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

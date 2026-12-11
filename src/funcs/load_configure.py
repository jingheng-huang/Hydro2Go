"""Preprocess cfg loading and validation against mother_template/preprocess/SPHY_preprocess_config_template.cfg."""
import ast
import configparser
import difflib
import json
import re
from pathlib import Path

from funcs.config_values import parse_bool, read_cfg

TEMPLATE_NAME = "SPHY_preprocess_config_template.cfg"
DEFAULT_TEMPLATE = Path(__file__).resolve().parents[2] / "mother_template" / "preprocess" / TEMPLATE_NAME

# Sections whose keys are free (observation names).
FREE_KEY_SECTIONS = {"observationuncertainty"}
# Keys that must be present and non-blank (build_hydromodel.py writes them).
REQUIRED_KEYS = {
    "General": ("out_folder", "model_res", "ys", "ye", "spinupyears", "forcing_cut"),
}
MIN_SPINUP_YEARS = 2
GLACIER_TEM_LAPSE_MIN, GLACIER_TEM_LAPSE_MAX = -0.012, 0.0
RESAMPLING_METHODS = ("nearest", "near", "bilinear", "cubic", "average", "mode")
SMART_TUNE_KEY_RE = re.compile(r"^smart-tune-[a-z0-9-]+$")


class CfgValidationError(ValueError):
    """A preprocess cfg does not match the template or holds an invalid value."""


def _smart_tune_keys():
    try:
        from mother_template.sphymodel.utilities import smart_tune_defaults
        return set(smart_tune_defaults.CFG_DEFAULTS)
    except Exception:  # noqa: BLE001 - the template check must not depend on the model package
        return None


def template_schema(template_path=DEFAULT_TEMPLATE):
    """{section: {key: default}} of the template, plus the '==== generated ====' keys per section."""
    parser = read_cfg(template_path)
    schema = {section: dict(parser[section]) for section in parser.sections()}
    generated = {}
    section = None
    in_generated = False
    with open(template_path, "r", encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1].strip()
                in_generated = False
                continue
            if line.startswith("#"):
                if "==== generated ====" in line:
                    in_generated = True
                elif "==== user settings ====" in line:
                    in_generated = False
                continue
            if in_generated and section and "=" in line:
                generated.setdefault(section, set()).add(line.split("=", 1)[0].strip().lower())
    return schema, generated


def _suggest(name, candidates):
    close = difflib.get_close_matches(name, sorted(candidates), n=1, cutoff=0.6)
    return f" (did you mean {close[0]!r}?)" if close else ""


def validate_cfg(config, template_path=DEFAULT_TEMPLATE, cfg_name="preprocess cfg", fill_defaults=True):
    """Check a parsed preprocess cfg against the template; raise CfgValidationError listing every problem.

    Unknown sections or keys are errors. With fill_defaults a missing user setting takes the template default;
    the notes of these additions are returned.
    """
    schema, generated = template_schema(template_path)
    lower_sections = {name.lower(): name for name in schema}
    smart_tune = _smart_tune_keys()
    problems = []
    notes = []

    for section in config.sections():
        canonical = lower_sections.get(section.lower())
        if canonical is None:
            problems.append(f"unknown section [{section}]{_suggest(section, schema)}; the template has "
                            + ", ".join(f"[{s}]" for s in schema))
            continue
        if canonical.lower() in FREE_KEY_SECTIONS:
            continue
        known = {key.lower(): key for key in schema[canonical]}
        for key in config[section]:
            name = key.lower()
            if name in known:
                continue
            if canonical == "Calibration" and SMART_TUNE_KEY_RE.match(name) and (smart_tune is None or name in smart_tune):
                continue
            candidates = set(known) | (set(smart_tune or ()) if canonical == "Calibration" else set())
            hint = _suggest(name, candidates)
            problems.append(f"[{section}] has no key {key!r} in the template{hint}")

    for section, keys in REQUIRED_KEYS.items():
        actual = _section_name(config, section)
        for key in keys:
            value = config.get(actual, key, fallback="") if actual else ""
            if str(value).strip() == "":
                problems.append(f"[{section}] {key} is required (blank or missing); build_hydromodel.py writes it"
                                + (", it is never inferred" if key == "spinupyears" else ""))
    if fill_defaults:
        for section, keys in schema.items():
            if section.lower() in FREE_KEY_SECTIONS:
                continue
            actual = _section_name(config, section)
            for key, default in keys.items():
                if key in generated.get(section, set()):
                    continue
                if actual and config.has_option(actual, key):
                    continue
                if not actual:
                    config.add_section(section)
                    actual = section
                config.set(actual, key, default)
                notes.append(f"[{section}] {key} not in the cfg: template default {default!r} used")

    problems.extend(_value_problems(config))
    if problems:
        raise CfgValidationError(f"{cfg_name}: " + "; ".join(problems))
    return notes


def _section_name(config, section):
    for name in config.sections():
        if name.lower() == section.lower():
            return name
    return None


def _get(config, section, key, default=""):
    actual = _section_name(config, section)
    if not actual or not config.has_option(actual, key):
        return default
    return str(config.get(actual, key)).strip()


def _value_problems(config):
    problems = []
    spinup = _get(config, "General", "spinupyears")
    if spinup:
        try:
            years = int(float(spinup))
            if years < MIN_SPINUP_YEARS or float(spinup) != years:
                raise ValueError
        except ValueError:
            problems.append(f"[General] spinupyears must be a whole number >= {MIN_SPINUP_YEARS} "
                            f"(groundwater steady-state reset and glacier calendar-year balance), got {spinup!r}")
    for key in ("prepare_glacier", "prepare_forcing", "prepare_calibration_files", "clone_cover_polygon"):
        value = _get(config, "General", key)
        if value:
            try:
                parse_bool(value, f"[General] {key}")
            except ValueError as exc:
                problems.append(str(exc).rstrip("."))
    action = _get(config, "General", "existing_output_action").lower()
    if action and action not in ("o", "d"):
        problems.append(f"[General] existing_output_action must be blank, o or d, got {action!r}")
    for key in ("tem_resample_meth", "prcp_resample_meth"):
        value = _get(config, "Forcing", key).lower()
        if value and value not in ("nearest", "near", "bilinear", "cubic", "average"):
            problems.append(f"[Forcing] {key} must be nearest, bilinear, cubic or average, got {value!r}")
    for key in ("dem_resample_meth", "soil_resample_meth", "landuse_resample_meth"):
        value = _get(config, "Database", key).lower()
        if value and value not in RESAMPLING_METHODS:
            problems.append(f"[Database] {key} must be one of {RESAMPLING_METHODS}, got {value!r}")
    lapse = _get(config, "Glacier", "glacier_tem_lapse")
    if lapse:
        try:
            glacier_tem_lapse_values(lapse)
        except ValueError as exc:
            problems.append(str(exc).rstrip("."))
    resolution = _get(config, "Glacier", "glacier_resolution")
    if resolution:
        try:
            if float(resolution) <= 0:
                raise ValueError
        except ValueError:
            problems.append(f"[Glacier] glacier_resolution must be a positive number of metres, got {resolution!r}")
    swe = _get(config, "Snow", "snow_max_swe")
    if swe:
        try:
            snow_max_swe_value(swe)
        except ValueError as exc:
            problems.append(str(exc).rstrip("."))
    redistribution = _get(config, "Snow", "snow_redistribution")
    if redistribution:
        try:
            parse_bool(redistribution, "[Snow] snow_redistribution")
        except ValueError as exc:
            problems.append(str(exc).rstrip("."))
    melt_temperature = _get(config, "Snow", "snow_melt_temperature")
    if melt_temperature and melt_temperature.strip().lower() not in ("mean", "diurnal"):
        problems.append(f"[Snow] snow_melt_temperature must be mean or diurnal, got {melt_temperature!r}")
    refreeze = _get(config, "Snow", "snow_refreeze")
    if refreeze and refreeze.strip().lower() not in ("continuous", "sphy"):
        problems.append(f"[Snow] snow_refreeze must be continuous or sphy, got {refreeze!r}")
    bands = _get(config, "Statistic", "statistic_bands_number")
    if bands:
        try:
            if int(bands) < 1:
                raise ValueError
        except ValueError:
            problems.append(f"[Statistic] statistic_bands_number must be a whole number >= 1, got {bands!r}")
    flag = _get(config, "Statistic", "glamass_statistic_flag")
    if flag:
        try:
            parse_bool(flag, "[Statistic] glamass_statistic_flag")
        except ValueError as exc:
            problems.append(str(exc).rstrip("."))
    pest = _get(config, "Calibration", "calibration_flag")
    if pest:
        try:
            parse_bool(pest, "[Calibration] calibration_flag")
        except ValueError as exc:
            problems.append(str(exc).rstrip("."))
    return problems


def glacier_tem_lapse_values(value):
    """The 12 monthly glacier lapse rates (degC/m) of [Glacier] glacier_tem_lapse, validated."""
    if isinstance(value, str):
        text = value.strip()
        try:
            value = json.loads(text)
        except ValueError:
            try:
                value = ast.literal_eval(text)
            except (ValueError, SyntaxError) as exc:
                raise ValueError(f"[Glacier] glacier_tem_lapse must be a list of 12 numbers, got {text!r}") from exc
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        raise ValueError("[Glacier] glacier_tem_lapse must be a list of 12 monthly values (January..December), "
                         f"got the scalar {value!r}")
    if not isinstance(value, (list, tuple)) or len(value) != 12:
        raise ValueError("[Glacier] glacier_tem_lapse must hold exactly 12 monthly values (January..December), "
                         f"got {len(value) if isinstance(value, (list, tuple)) else value!r}")
    rates = []
    for month, item in enumerate(value, start=1):
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ValueError(f"[Glacier] glacier_tem_lapse[{month}] must be a number, got {item!r}")
        rate = float(item)
        if not (GLACIER_TEM_LAPSE_MIN <= rate <= GLACIER_TEM_LAPSE_MAX):
            raise ValueError(f"[Glacier] glacier_tem_lapse[{month}] = {rate:g} is outside "
                             f"[{GLACIER_TEM_LAPSE_MIN}, {GLACIER_TEM_LAPSE_MAX}] degC/m (-6.5 degC/km is -0.0065)")
        rates.append(rate)
    return rates


def snow_max_swe_value(value):
    """[Snow] snow_max_swe as a positive float (mm w.e.)."""
    if isinstance(value, bool):
        raise ValueError(f"[Snow] snow_max_swe must be a positive number (mm w.e.), got {value!r}")
    try:
        swe = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"[Snow] snow_max_swe must be a positive number (mm w.e.), got {value!r}") from exc
    if not swe > 0:
        raise ValueError(f"[Snow] snow_max_swe must be positive (mm w.e.), got {value!r}")
    return swe


def looks_like_preprocess_cfg(config):
    """True for a whole preprocess cfg (it has a [Database] section), not a model cfg/tpl."""
    return isinstance(config, configparser.RawConfigParser) and _section_name(config, "Database") is not None


def load_config(self, section):
    """Set every option of a cfg section as an attribute of self, parsed as int, float, JSON or text."""
    for key in self.config[section]:
        try:
            value = self.config.get(section, key)
        except Exception:
            setattr(self, key, None)
            continue

        if key == "simufiles_to_compare":
            parsed_pairs = _parse_simufiles_to_compare(value)
            setattr(self, key, parsed_pairs)
            continue

        try:
            setattr(self, key, int(value))
            continue
        except ValueError:
            pass

        try:
            setattr(self, key, float(value))
            continue
        except ValueError:
            pass

        try:
            parsed_json = json.loads(value)
            setattr(self, key, parsed_json)
            continue
        except json.JSONDecodeError:
            pass

        if isinstance(value, str) and '${DATABASE_ROOT}' in value:
            raise ValueError(
                "[{}] {} still contains the ${{DATABASE_ROOT}} template token; generate the cfg with "
                "build_hydromodel.py or replace it with the database folder.".format(section, key))
        setattr(self, key, value)


def _parse_simufiles_to_compare(raw_value):
    """simufiles_to_compare as [(file, column)]; blank = no comparison."""
    if str(raw_value).strip() == "":
        return []
    try:
        parsed = ast.literal_eval(raw_value)
    except Exception as e:
        raise ValueError(
            "Invalid simufiles_to_compare. Expected format: "
            "[('QAllDTS_month.csv', 'value1'), ('WRDTS.csv', 'value1')]"
        ) from e

    if not isinstance(parsed, (list, tuple)):
        raise ValueError(
            "simufiles_to_compare must be a list/tuple of (file, col) pairs."
        )

    normalized = []
    for item in parsed:
        if not (isinstance(item, (list, tuple)) and len(item) == 2):
            raise ValueError(
                "Each simufiles_to_compare item must be a 2-item tuple/list: (file, col)."
            )
        normalized.append((str(item[0]), str(item[1])))

    return normalized


def template_path_for(program_path):
    """The preprocess cfg template of a project root / src folder (falls back to this repository's)."""
    if program_path:
        base = Path(str(program_path)).expanduser()
        for candidate in (base / "mother_template" / "preprocess" / TEMPLATE_NAME,
                          base.parent / "mother_template" / "preprocess" / TEMPLATE_NAME):
            if candidate.is_file():
                return candidate
    return DEFAULT_TEMPLATE


__all__ = ["CfgValidationError", "load_config", "validate_cfg", "template_schema", "glacier_tem_lapse_values",
           "snow_max_swe_value", "looks_like_preprocess_cfg", "template_path_for", "MIN_SPINUP_YEARS"]

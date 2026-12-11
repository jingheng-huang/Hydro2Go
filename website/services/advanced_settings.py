"""Advanced job options: small-basin delineation, forcing interpolation and the model parameter table.

The table is mother_template/sphymodel/fixed_csv/default_parameter.csv; a job stores
only the rows the user changed."""
import csv
import math
import re
from pathlib import Path

DEFAULT_PARAMETER_CSV = (Path(__file__).resolve().parents[2]
                         / 'mother_template' / 'sphymodel' / 'fixed_csv' / 'default_parameter.csv')

# merit: native MERIT D8 (default); dem: local SRTM DEM; off: MERIT-Basins only.
SMALL_BASIN_METHODS = ('merit', 'dem', 'off')
DEFAULT_SMALL_BASIN_METHOD = 'merit'

# Initial values of the forcing corrections come from the preprocess [Forcing]
# section (apply_forcing_initials); only their range and calibration switch apply.
_FORCING_ROW = re.compile(r'^(PG|TEM|PCF|GPCF)\d+$|^TLAPSE$', re.IGNORECASE)
# Fixed by default, calibrated only when ticked: the table's fixed row cannot be a
# PEST search (pg1 is fixed at 0, and 0 is no start or bound of a log search), so a
# ticked row gets these values.
CALIBRATED_WHEN_TICKED = {
    'pg1': dict(transform='log', low=1e-5, initial=2e-4, up=0.003),
}


# Elevation correction of uploaded forcing: on = lapse rate / precipitation gradient from the
# forcing's reference elevation to each model cell (the build default); off = the uploaded values
# are taken as valid at the model cell elevation ([Forcing] *_downscale_flag = 0 for that input).
ELEVATION_CORRECTION_CHOICES = ('on', 'off')
ELEVATION_CORRECTION_FLAGS = {'precipitation_source': ('gradient_downscale_flag', 'pg1'),
                              'temperature_source': ('temperature_downscale_flag', 'tlapse')}


def normalize_elevation_correction(value):
    choice = str(value or 'on').strip().lower()
    if choice not in ELEVATION_CORRECTION_CHOICES:
        raise ValueError('upload_elevation_correction must be on or off.')
    return choice


def elevation_correction_flags(job_input, upload_source='upload'):
    """[Forcing] flags of a job whose uploaded forcing is used without elevation correction ({} when on)."""
    job_input = job_input or {}
    if normalize_elevation_correction(job_input.get('upload_elevation_correction')) == 'on':
        return {}
    return {flag: '0' for field, (flag, _) in ELEVATION_CORRECTION_FLAGS.items()
            if job_input.get(field) == upload_source}


def check_elevation_correction(choice, sources, parameter_overrides, upload_source='upload'):
    """With the correction off, PG/TLAPSE of the uploaded input cannot be calibrated: the build would turn
    the flag back on (mother_file_process.ensure_*_flag), so the choice could not hold."""
    if normalize_elevation_correction(choice) == 'on':
        return
    overrides = normalize_parameter_overrides(parameter_overrides)
    defaults = {row['name']: row for row in parameter_defaults()}
    for field, (_, parameter) in ELEVATION_CORRECTION_FLAGS.items():
        if sources.get(field) != upload_source:
            continue
        calibrated = (overrides.get(parameter) or {}).get('calibrate', defaults[parameter]['calibrate'])
        if calibrated:
            raise ValueError(f'{defaults[parameter]["label"]} cannot be calibrated while the elevation correction '
                             'of the uploaded forcing is off.')


# Forcing interpolation: resampling onto the model grid of precipitation ([Forcing] prcp_resample_meth,
# nearest = the build default) and temperature (tem_resample_meth, bilinear = the build default), and
# the temperature lapse rate. The user enters how much colder it gets per 100 m higher, a positive
# number in degC per 100 m ([Forcing] t_lapse_rate holds the negative degC/m); '' = the build default
# 0.65. The allowed range is the TLAPSE PEST range of default_parameter.csv (1..7 -> 0.9..0.3 degC per
# 100 m), so the value always is a valid PEST start. Default choices write nothing to the cfg or build
# config.
FORCING_RESAMPLING_CHOICES = ('nearest', 'bilinear')
DEFAULT_T_LAPSE_RATE_PER_100M = 0.65
T_LAPSE_RATE_LIMITS_PER_100M = (0.3, 0.9)


def _normalize_resampling(value, default, key):
    choice = str(value or default).strip().lower()
    if choice == 'near':
        choice = 'nearest'
    if choice not in FORCING_RESAMPLING_CHOICES:
        raise ValueError(f'{key} must be nearest or bilinear.')
    return choice


def normalize_prcp_resampling(value):
    return _normalize_resampling(value, 'nearest', 'prcp_resample_meth')


def normalize_tem_resampling(value):
    return _normalize_resampling(value, 'bilinear', 'tem_resample_meth')


def normalize_t_lapse_rate(value):
    """'' (default 0.65 degC per 100 m) or the lapse rate in degC per 100 m as a short string, e.g. '0.5'."""
    text = str(value if value is not None else '').strip()
    if not text:
        return ''
    number = _number(text, 'Temperature lapse rate')
    low, up = T_LAPSE_RATE_LIMITS_PER_100M
    if not low - 1e-9 <= number <= up + 1e-9:
        raise ValueError(f'Temperature lapse rate must be a positive number from {low:g} to {up:g} °C per 100 m.')
    if math.isclose(number, DEFAULT_T_LAPSE_RATE_PER_100M, abs_tol=1e-9):
        return ''
    return format(number, '.10g')


def t_lapse_rate_cfg_value(rate):
    """[Forcing] t_lapse_rate (negative degC/m) of a lapse rate in degC per 100 m."""
    return -float(rate) / 100.0


def check_forcing_downscaling(t_lapse_rate_per_100m, sources, elevation_correction, upload_source='upload'):
    """A lapse rate must be able to act: refused for uploaded temperature without elevation correction
    (temperature_downscale_flag = 0). Its allowed range is the fixed TLAPSE range, so it always is a valid start."""
    if (normalize_t_lapse_rate(t_lapse_rate_per_100m) and sources.get('temperature_source') == upload_source
            and normalize_elevation_correction(elevation_correction) == 'off'):
        raise ValueError('The temperature lapse rate has no effect on uploaded temperature with the elevation '
                         'correction off; leave it blank or turn the correction on.')


def forcing_downscaling_updates(job_input):
    """[Forcing] keys of the forcing interpolation options ({} for the defaults)."""
    job_input = job_input or {}
    updates = {}
    if normalize_prcp_resampling(job_input.get('prcp_resample_meth')) != 'nearest':
        updates['prcp_resample_meth'] = normalize_prcp_resampling(job_input.get('prcp_resample_meth'))
    if normalize_tem_resampling(job_input.get('tem_resample_meth')) != 'bilinear':
        updates['tem_resample_meth'] = normalize_tem_resampling(job_input.get('tem_resample_meth'))
    rate = normalize_t_lapse_rate(job_input.get('t_lapse_rate_per_100m'))
    if rate:
        updates['t_lapse_rate'] = format(t_lapse_rate_cfg_value(rate), '.10g')
    return updates


# Glacier tab: annual glacier area method, year up to which the geometry stays fixed, and the smallest clear-sky share
# of an SCF month. Default choices write nothing to the cfg or build config.
GLACIER_AREA_METHODS = ('delta_h', 'va_glacier', 'row')
DEFAULT_GLACIER_AREA_METHOD = 'delta_h'
DEFAULT_SCF_MIN_VALID_FRACTION = 0.4
SCF_MIN_VALID_FRACTION_LIMITS = (0.0, 0.9)
GLACIER_FREEZE_YEAR_ERROR = ('The glacier freeze year must be a whole year from the simulation start year '
                             'to the year after the simulation end year.')
SCF_MIN_VALID_FRACTION_ERROR = 'The snow cover clear-sky share must be a number from 0 to 0.9.'


def normalize_glacier_area_method(value):
    method = str(value or DEFAULT_GLACIER_AREA_METHOD).strip().lower()
    if method not in GLACIER_AREA_METHODS:
        raise ValueError('glacier_area_method must be delta_h, va_glacier or row.')
    return method


def normalize_glacier_freeze_year(value):
    """'' (off) or the year as text; 0 also means off, as in GLACIER_FREEZE_UNTIL_YEAR."""
    text = '' if value is None or isinstance(value, bool) and not value else str(value).strip()
    if text in ('', '0'):
        return ''
    if isinstance(value, bool) or not re.fullmatch(r'\d{4}', text):
        raise ValueError(GLACIER_FREEZE_YEAR_ERROR)
    return text


def check_glacier_freeze_year(year, start_year, end_year):
    """The year must fall in the run: the start year changes nothing and the year after the end freezes every year."""
    year = normalize_glacier_freeze_year(year)
    if year and not start_year <= int(year) <= end_year + 1:
        raise ValueError(GLACIER_FREEZE_YEAR_ERROR)


def normalize_scf_min_valid_fraction(value):
    """'' (default 0.4) or the share as a short string; 0 keeps every month."""
    text = '' if value is None else str(value).strip().replace(',', '.')
    if not text:
        return ''
    try:
        number = float(text)
    except ValueError:
        raise ValueError(SCF_MIN_VALID_FRACTION_ERROR) from None
    low, up = SCF_MIN_VALID_FRACTION_LIMITS
    if isinstance(value, bool) or not math.isfinite(number) or not low <= number <= up:
        raise ValueError(SCF_MIN_VALID_FRACTION_ERROR)
    if math.isclose(number, DEFAULT_SCF_MIN_VALID_FRACTION, abs_tol=1e-9):
        return ''
    return format(number, '.10g')


def glacier_area_cfg_updates(job_input):
    """[Glacier] keys of the plain-run preprocess cfg ({} for the defaults)."""
    job_input = job_input or {}
    updates = {}
    method = normalize_glacier_area_method(job_input.get('glacier_area_method'))
    if method != DEFAULT_GLACIER_AREA_METHOD:
        updates['glacier_area_method'] = method
    year = normalize_glacier_freeze_year(job_input.get('glacier_freeze_until_year'))
    if year:
        updates['glacier_freeze_until_year'] = year
    return updates


def glacier_config_lines(job_input):
    """Lines of the automatic-calibration build config ('' for the defaults)."""
    job_input = job_input or {}
    lines = ''
    method = normalize_glacier_area_method(job_input.get('glacier_area_method'))
    if method != DEFAULT_GLACIER_AREA_METHOD:
        lines += f'GLACIER_AREA_METHOD = {method!r}\n'
    year = normalize_glacier_freeze_year(job_input.get('glacier_freeze_until_year'))
    if year:
        lines += f'GLACIER_FREEZE_UNTIL_YEAR = {int(year)}\n'
    fraction = normalize_scf_min_valid_fraction(job_input.get('scf_min_valid_fraction'))
    if fraction:
        lines += f'SCF_MIN_VALID_FRACTION = {float(fraction)!r}\n'
    return lines


def normalize_small_basin(value):
    method = str(value or DEFAULT_SMALL_BASIN_METHOD).strip().lower()
    if method not in SMALL_BASIN_METHODS:
        raise ValueError('small_basin_delineation must be merit, dem or off.')
    return method


def small_basin_config_lines(method):
    """Build-config lines (hydromodel_config keys) of a small-basin method."""
    method = normalize_small_basin(method)
    if method == 'off':
        return 'SMALL_GLACIER_DEM = False\n'
    return f'SMALL_GLACIER_DEM = True\nSMALL_GLACIER_BOUNDARY_SOURCE = {method!r}\n'


def _read(path=DEFAULT_PARAMETER_CSV):
    with open(path, newline='', encoding='utf-8-sig') as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def parameter_defaults(path=DEFAULT_PARAMETER_CSV):
    """Rows for the website table (PEST units, the ones parameter.csv uses)."""
    rows = []
    for row in _read(path)[1]:
        rows.append(dict(
            name=row['NAME'].strip().lower(), label=row['names'].strip(), section=row['sections'].strip(),
            unit=row['unit'].strip(), description=row['description'].strip(),
            initial=float(row['initial']), low=float(row['low']), up=float(row['up']),
            calibrate=row['PARTRANS'].strip().lower() != 'fixed',
            transform=row['PARTRANS'].strip().lower(),
            scale=float(row['scale']), offset=float(row['offset']),
            initial_from_forcing=bool(_FORCING_ROW.match(row['names'].strip())),
            when_calibrated=_when_calibrated(row)))
    return rows


def _when_calibrated(row):
    """{initial, low, up} of a fixed row once it is ticked (CALIBRATED_WHEN_TICKED), else None."""
    ticked = CALIBRATED_WHEN_TICKED.get(row['NAME'].strip().lower())
    if not ticked or row['PARTRANS'].strip().lower() != 'fixed':
        return None
    return {key: ticked[key] for key in ('initial', 'low', 'up')}


def _base_values(base, calibrate):
    """Default initial/low/up of a row: the table's, or CALIBRATED_WHEN_TICKED's when ticked."""
    ticked = base['when_calibrated'] if calibrate and not base['calibrate'] else None
    return ticked or {key: base[key] for key in ('initial', 'low', 'up')}


def _number(value, label):
    if isinstance(value, bool):
        raise ValueError(f'{label} must be a number.')
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f'{label} must be a number.') from exc
    if not math.isfinite(number):
        raise ValueError(f'{label} must be finite.')
    return number


def normalize_parameter_overrides(value, path=DEFAULT_PARAMETER_CSV):
    """{name: {initial, calibrate}} of changed rows, validated against the table.

    The ranges of the table are fixed: low and up in a payload are refused, and
    the result holds neither, so a stored job input passes through here again.
    """
    if value in (None, '', {}):
        return {}
    if not isinstance(value, dict):
        raise ValueError('parameter_overrides must be an object.')
    defaults = {row['name']: row for row in parameter_defaults(path)}
    result = {}
    for raw_name, change in value.items():
        name = str(raw_name).strip().lower()
        if name not in defaults:
            raise ValueError(f'Unknown model parameter: {raw_name}.')
        if isinstance(change, dict) and {'low', 'up'} & set(change):
            raise ValueError(f'{name}: the parameter range is fixed and cannot be changed.')
        if not isinstance(change, dict) or set(change) - {'initial', 'calibrate'}:
            raise ValueError(f'{name}: only initial and calibrate can be changed.')
        base = defaults[name]
        calibrate = change.get('calibrate', base['calibrate'])
        if not isinstance(calibrate, bool):
            raise ValueError(f'{base["label"]} calibrate must be true or false.')
        start = _base_values(base, calibrate)
        # A forcing row takes its initial value from the forcing settings (the build replaces it).
        initial = start['initial']
        if 'initial' in change and not base['initial_from_forcing']:
            initial = _number(change['initial'], f'{base["label"]} initial')
        if not start['low'] <= initial <= start['up']:
            raise ValueError(f'{base["label"]}: the initial value must lie within the range.')
        if initial != base['initial'] or calibrate != base['calibrate']:
            result[name] = {'initial': initial, 'calibrate': calibrate}
    return result


def _transform(low, calibrate, original, name=''):
    if not calibrate:
        return 'fixed'
    if original and original != 'fixed':
        return original
    if name in CALIBRATED_WHEN_TICKED:
        return CALIBRATED_WHEN_TICKED[name]['transform']
    return 'log' if low > 0 else 'none'


def write_parameter_csv(overrides, destination, path=DEFAULT_PARAMETER_CSV):
    """Job copy of default_parameter.csv with the overrides applied."""
    overrides = normalize_parameter_overrides(overrides, path)
    fields, rows = _read(path)
    for row in rows:
        name = row['NAME'].strip().lower()
        change = overrides.get(name)
        if not change:
            continue
        ticked = change['calibrate'] and CALIBRATED_WHEN_TICKED.get(name)
        if ticked and row['PARTRANS'].strip().lower() == 'fixed':
            row['low'], row['up'] = format(ticked['low'], '.10g'), format(ticked['up'], '.10g')
        row['initial'] = format(change['initial'], '.10g')
        row['PARTRANS'] = _transform(float(row['low']), change['calibrate'], row['PARTRANS'].strip().lower(), name)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return destination

"""Model files of a build: Runmodel/standard_global.cfg and the PEST++ folder Run_calibration."""
import contextlib
import csv
import io
import os
import shutil
import configparser
import sys
import pandas as pd
import ast
import stat
import json
import re
import numpy as np
from pathlib import Path
from funcs.config_values import parse_bool
from funcs.elevation_bands import calculate_elevation_bands
from funcs import scf_support
from funcs import landuse_catalog
script_directory = os.path.dirname(__file__)
source_directory = Path(script_directory).parent
project_directory = source_directory.parent
for import_path in (source_directory, project_directory):
    import_path = str(import_path)
    if import_path not in sys.path:
        sys.path.insert(0, import_path)
import mother_template.sphymodel.utilities.DTS_process as DTS_process
import mother_template.sphymodel.utilities.calibration as calibration


def resolve_mother_path(program_path):
    """Return mother_template from either a project root or src path."""
    base = Path(str(program_path).strip()).expanduser().resolve()
    candidates = [
        base / 'mother_template',
        base.parent / 'mother_template',
    ]
    for candidate in candidates:
        sphymodel = candidate / 'sphymodel'
        if (sphymodel / 'sphy.py').is_file() and (sphymodel / 'utilities').is_dir():
            return str(candidate)
    raise FileNotFoundError(
        "mother_template was not found from program_path: {}".format(program_path)
    )


def _portable_cfg_path(path, runmodel_root, trailing_slash=False):
    """Format generated SPHY cfg paths relative to Runmodel when possible."""
    if path in (None, ""):
        return ""
    raw_path = Path(str(path).strip()).expanduser()
    root = Path(str(runmodel_root).strip()).expanduser()
    try:
        rel = os.path.relpath(str(raw_path), str(root))
    except ValueError:
        rel = str(raw_path)
    rel = rel.replace("\\", "/")
    if trailing_slash and not rel.endswith("/"):
        rel += "/"
    return rel


def _runmodel_cfg_path(self, path, trailing_slash=False):
    return _portable_cfg_path(path, self.out_folder, trailing_slash=trailing_slash)


def _pest_cfg_path(self, path, trailing_slash=False):
    return _portable_cfg_path(path, self.calibration_runpath, trailing_slash=trailing_slash)


def _pest_enabled(self):
    """[Calibration] calibration_flag through the shared yes/no parser (1/0, yes/no, true/false)."""
    return parse_bool(getattr(self, 'calibration_flag', 0), '[Calibration] calibration_flag', default=False)


RUN_REPORT_TABLE = 'reporting_for_run.csv'
CALI_REPORT_TABLE = 'reporting_for_cali.csv'


def _truthy(value, default=False, name='cfg value'):
    """Shared yes/no parser: blank gives ``default``, typos raise."""
    return parse_bool(value, name, default=default)


def glacier_table_rows(self):
    """Rows of input/glacier.csv; 0 when the table is missing (glacier module not run)."""
    glacier_csv = os.path.join(self.model_input_folder, 'glacier.csv')
    if not os.path.exists(glacier_csv):
        return 0
    return int(len(pd.read_csv(glacier_csv)))


def parameter_table_path(self, mother_path):
    """[Calibration] parameter_csv, or the mother_template default_parameter.csv when blank."""
    custom = os.path.expanduser(str(getattr(self, 'parameter_csv', '') or '').strip())
    if custom:
        cfg_path = str(getattr(self, 'cfg_path', '') or '')
        if not os.path.isabs(custom) and cfg_path:
            # A relative path is relative to the folder of the preprocess cfg.
            custom = os.path.join(os.path.dirname(os.path.abspath(cfg_path)), custom)
        if not os.path.isfile(custom):
            raise FileNotFoundError(f'[Calibration] parameter_csv does not exist: {custom}')
        return custom
    return os.path.join(mother_path, 'sphymodel', 'fixed_csv', 'default_parameter.csv')


def set_attr(self):
    self.mother_path = resolve_mother_path(self.program_path)
    self.sphymodel_path = os.path.join(self.mother_path, 'sphymodel')
    self.main_sphy = os.path.join(self.sphymodel_path, 'sphy.py')
    self.utilities = os.path.join(self.sphymodel_path, 'utilities')
    self.modules = os.path.join(self.sphymodel_path, 'modules')
    self.global_template = os.path.join(self.sphymodel_path, 'standard_global.tpl')
    # Assembled in a temporary file that finalize_global_cfg moves over standard_global.cfg.
    self.global_sphy_final = os.path.join(self.out_folder, 'standard_global.cfg')
    self.global_sphy = self.global_sphy_final + '.tmp'

    self.default_parameter_file = parameter_table_path(self, self.mother_path)
    # Runmodel/standard_global.cfg reports the run table; the PEST template uses the lighter calibration table.
    self.report_control_name = RUN_REPORT_TABLE
    self.report_control_files = [os.path.join(self.sphymodel_path, 'fixed_csv', name)
                                 for name in (RUN_REPORT_TABLE, CALI_REPORT_TABLE)]
    self.report_control_file = self.report_control_files[0]
    # kc table of the land-use product of [Database] landuse_file, copied into input/ as kc.tbl
    self.kc_tbl = landuse_catalog.kc_table_path(landuse_catalog.legend_for_file(getattr(self, 'landuse_file', '')),
                                                os.path.join(self.sphymodel_path, 'fixed_csv'))


def unfilled_placeholders(text):
    """``$NAME`` template placeholders still standing as a whole option value."""
    return sorted(set(re.findall(r'^\s*[^#;\n=]+=\s*(\$[A-Za-z_]+)\s*$', text, re.MULTILINE)))


def finalize_global_cfg(self):
    """Move the complete standard_global.cfg.tmp over Runmodel/standard_global.cfg (atomic)."""
    final = getattr(self, 'global_sphy_final', None)
    if not final or self.global_sphy == final:
        return final
    if not os.path.exists(self.global_sphy):
        raise FileNotFoundError(f"The generated model cfg is missing: {self.global_sphy}")
    with open(self.global_sphy, 'r', encoding='utf-8') as handle:
        text = handle.read()
    leftover = unfilled_placeholders(text)
    if leftover:
        raise ValueError(f"standard_global.cfg still has unfilled template placeholders: {leftover}")
    os.replace(self.global_sphy, final)
    self.global_sphy = final
    print(f"Model cfg written: {final}")
    return final


def copy_scripts2output(self):
    """Copy the model code, both reporting tables and the kc table of the land-use product into Runmodel."""
    shutil.copy(self.global_template, self.global_sphy)
    _reset_path(os.path.join(self.out_folder, 'utilities'))
    _reset_path(os.path.join(self.out_folder, 'modules'))
    copied = copy_files_containing('.py', self.sphymodel_path, self.out_folder)
    copied += copy_files_containing('.sh', self.sphymodel_path, self.out_folder)
    shutil.copytree(self.utilities, os.path.join(self.out_folder, 'utilities'))
    shutil.copytree(self.modules, os.path.join(self.out_folder, 'modules'))
    print(f"Copied {len(copied)} model scripts, utilities/ and modules/ from {self.sphymodel_path} to {self.out_folder}")

    for table in self.report_control_files:
        shutil.copy(table, self.model_input_folder)
    shutil.copy(self.kc_tbl, os.path.join(self.model_input_folder, 'kc.tbl'))


def _reset_path(path):
    """Remove existing file/folder so repeated runs stay idempotent."""
    if not os.path.lexists(path):
        return
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path, ignore_errors=True)
    else:
        try:
            os.remove(path)
        except FileNotFoundError:
            return

    if os.path.lexists(path):
        raise OSError(f"Cannot clear existing path before copy: {path}")


GLACIER_RELATION_FILE = 'ID_Glacier_Relation_with_RGI.csv'
GLACIER_INVENTORY_FILE = 'glacier_inventory.json'
RGI7_ID_ROW_OFFSET = 7_000_000  # RGI 7.0 ID_ROW = 7,000,000 + n (RGIV7_Merge.gpkg); RGI 6.0 ID_ROW < 1e6


def _has_rgiid_column(csv_path):
    return 'rgiid' in {str(c).strip().lower() for c in pd.read_csv(csv_path, nrows=0).columns}


def model_glacier_inventory_of(input_folder):
    """'rgi6' / 'rgi7' from input/glacier_inventory.json; None when the file is absent."""
    path = os.path.join(input_folder, GLACIER_INVENTORY_FILE)
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as handle:
        inventory = str(json.load(handle).get('inventory', '')).strip().lower()
    if inventory not in ('rgi6', 'rgi7'):
        raise ValueError(f"{path}: unknown glacier inventory {inventory!r} (rgi6 or rgi7).")
    return inventory


def _model_is_rgi7(input_folder):
    """True when glacier_inventory.json says rgi7 or, without it, the GLAC_IDs are RGI 7.0 ones."""
    inventory = model_glacier_inventory_of(input_folder)
    if inventory is not None:
        return inventory == 'rgi7'
    glacier_csv = os.path.join(input_folder, 'glacier.csv')
    if not (os.path.exists(glacier_csv) and os.path.getsize(glacier_csv)):
        return False
    ids = pd.to_numeric(pd.read_csv(glacier_csv).get('GLAC_ID', pd.Series([], dtype=float)), errors='coerce')
    return bool((ids >= RGI7_ID_ROW_OFFSET).any())


def glacier_relation_table(self, choose_csv=None):
    """ID_ROW <-> (O1region, ID_RGI[, RGIId]) table for the Hugonnet glacier ids.

    RGI 6.0 model: the RGI 6.0 attribute table of the database, or its own table when both tables carry
    RGIId. RGI 7.0 model: always its own table (RGI 6.0 and 7.0 numbers overlap).
    """
    own = os.path.join(self.model_input_folder, GLACIER_RELATION_FILE)
    own_present = os.path.exists(own) and os.path.getsize(own) > 0
    if _model_is_rgi7(self.model_input_folder):
        if not own_present:
            raise FileNotFoundError(
                f"{own} is missing; an RGI 7.0 model needs its own relation table (the RGI 6.0 attribute table "
                "would map RGI 7.0 numbers to RGI 6.0 glaciers). Rebuild the glacier stage (prepare_glacier = yes).")
        if choose_csv and not _has_rgiid_column(choose_csv):
            raise ValueError(
                f"{choose_csv} has no RGIId column, so it was written for an RGI 6.0 model, but this model uses "
                "RGI 7.0 glaciers (input/glacier_inventory.json); RGI 6.0 and RGI 7.0 numbers overlap and are "
                f"never matched by number. {OBSERVATION_REBUILD_HINT}.")
        return own
    if own_present and choose_csv and _has_rgiid_column(choose_csv) and _has_rgiid_column(own):
        return own
    return self.gla_id_relation_with_rgi_file


def _glacier_rows_by_rgiid(choose_csv, relation_csv, output_path):
    """Write the ID_ROW of every RGIId of choose_csv found in relation_csv; return the RGIIds not found."""
    def _table(path):
        table = pd.read_csv(path)
        column = next(c for c in table.columns if str(c).strip().lower() == 'rgiid')
        return table.rename(columns={column: 'RGIId'})
    chosen = _table(choose_csv)
    relation = _table(relation_csv).drop_duplicates(subset=['RGIId'])
    unknown = sorted(set(chosen['RGIId'].astype(str)) - set(relation['RGIId'].astype(str)))
    rows = chosen[['RGIId']].merge(relation[['RGIId', 'ID_ROW']], on='RGIId', how='inner')['ID_ROW']
    rows.astype(int).to_csv(output_path, index=False, header=False)
    print(f"Successfully saved {len(rows)} records to {output_path}")
    return unknown


def write_all_model_glacier_ids(model_glacier_csv, output_path):
    """Write all unique model glacier IDs from glacier.csv."""
    model_glaciers = pd.read_csv(model_glacier_csv)
    id_column = None
    for candidate in ['GLAC_ID', 'ID_ROW']:
        if candidate in model_glaciers.columns:
            id_column = candidate
            break
    if id_column is None:
        raise ValueError("Neither GLAC_ID nor ID_ROW column found in model_glacier_csv")

    ids = (
        pd.to_numeric(model_glaciers[id_column], errors='coerce')
        .dropna()
        .astype(int)
        .drop_duplicates()
        .sort_values()
    )
    ids.to_csv(output_path, header=False, index=False)
    print(f"Successfully saved {len(ids)} records to {output_path}")


def set_global_attr_general(self):
    set_global_attr(self.global_sphy, 'DIRS', 'inputdir', _runmodel_cfg_path(self, self.model_input_folder, trailing_slash=True))
    set_global_attr(self.global_sphy, 'DIRS', 'outputdir', _runmodel_cfg_path(self, self.model_output_folder, trailing_slash=True))
    set_global_attr(self.global_sphy, 'TIMING', 'startyear', self.ys)
    set_global_attr(self.global_sphy, 'TIMING', 'endyear', self.ye)
    set_global_attr(self.global_sphy, 'TIMING', 'spinupyears', spinup_years(self))
    set_global_attr(self.global_sphy, 'GENERAL', 'basin_fraction', basin_fraction_cfg_value(self))


GMB_ANNUAL_BARANDUN_FILE = 'gmb_annual_barandun.csv'  # = post_processing.GMB_ANNUAL_BARANDUN_FILE


def _year_runs_text(years):
    """'2010..2018' style text of sorted years (contiguous runs)."""
    runs = []
    for year in years:
        if runs and year == runs[-1][1] + 1:
            runs[-1][1] = year
        else:
            runs.append([year, year])
    return ', '.join(f'{a}..{b}' if a != b else str(a) for a, b in runs)


def check_barandun_validation_years(self):
    """Warn about Barandun et al. (2021) validation years outside the model output years; returns the record.

    The model years are never extended for this validation.
    """
    self.barandun_validation = None
    folder = getattr(self, 'model_input_folder', None)
    path = os.path.join(folder, GMB_ANNUAL_BARANDUN_FILE) if isinstance(folder, str) else ''
    if not path or not os.path.isfile(path):
        return None
    try:
        table = pd.read_csv(path, dtype={'period': str})
        years = sorted({int(str(p)[:4]) for p, v in zip(table['period'], table['value'])
                        if pd.notna(v) and re.match(r'^\d{4}-\d{4}$', str(p))})
    except (OSError, KeyError, ValueError) as exc:
        print(f"Could not read {path}: {exc}")
        return None
    first, last = int(self.ys) + spinup_years(self), int(self.ye)
    inside = [year for year in years if first <= year <= last]
    outside = [year for year in years if not first <= year <= last]
    record = {'years': _year_runs_text(years), 'output_years': f'{first}-{last}',
              'inside_run': _year_runs_text(inside) or 'none', 'outside_run': _year_runs_text(outside) or 'none'}
    self.barandun_validation = record
    if not outside:
        return record
    hints = []
    if max(outside) > last:
        hints.append(f'ye = {max(outside)}')
    if min(outside) < first:
        hints.append(f'ys = {min(outside) - spinup_years(self)}')
    if inside:
        effect = (f'val_barandun_gmb_* use only the years {record["inside_run"]} and the GMB-B lane shows only '
                  'those')
    else:
        effect = 'val_barandun_gmb_* are not written and the GMB-B lane is omitted'
    record['note'] = (f'Barandun et al. (2021) validation years {record["outside_run"]} lie outside the model '
                      f'output years {first}-{last} (ys = {self.ys}, spinupyears = {spinup_years(self)}, '
                      f'ye = {self.ye}); the run is not extended for them: {effect}. Set '
                      f'{" and ".join(hints)} in the outlet table to include them.')
    from funcs import run_log
    run_log.warn(record['note'])
    return record


def check_gmb_inventory_area(self):
    """RGI 7.0 model: repeat the glacier area difference of the GMB observation in the warning summary."""
    manifest = _observation_manifest(self)
    if not manifest or str(manifest.get('gmb_observation', 'calibrated')).strip() != 'calibrated':
        return None
    gmb_file = str(manifest.get('gmb_file', '') or '').strip()
    if not gmb_file:
        return None
    path = os.path.join(os.path.dirname(os.path.abspath(str(self.observation_file).strip())),
                        os.path.splitext(gmb_file)[0] + '.manifest.json')
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            record = json.load(handle).get('inventory_area')
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or record.get('level') not in ('warning', 'near_threshold'):
        return None
    model_label = {'rgi6': 'RGI 6.0', 'rgi7': 'RGI 7.0'}.get(str(record.get('model_inventory')), 'model')
    difference = float(record['difference_fraction'])
    limit = float(record['warning_fraction'])
    areas = (f"observation RGI 6.0 {float(record['rgi6_obs_km2']):.1f} km2, model {model_label} "
             f"{float(record['model_km2']):.1f} km2")
    if record['level'] == 'warning':
        text = (f"the {model_label} glacier area differs by {difference:+.1%} from the RGI 6.0 area of the GMB "
                f"observation ({areas}; more than {limit:.0%}); the simulated basin GMB and the observed one "
                "describe different glacier areas. Consider RGI 6.0 outlines for this basin.")
    else:
        text = (f"the GMB inventory area difference {difference:+.1%} ({areas}) is near the warning threshold "
                f"({limit:.0%}).")
    from funcs import run_log
    run_log.warn(text)
    return text


def basin_fraction_cfg_value(self):
    """Model [GENERAL] basin_fraction: 'basin_fraction.map' when weighting is on, else blank (F = 1)."""
    enabled = getattr(self, 'basin_fraction_enabled', None)
    if enabled is None:
        manifest = os.path.join(self.model_input_folder, '.basin_fraction_manifest.json')
        try:
            with open(manifest, 'r', encoding='utf-8') as f:
                enabled = bool(json.load(f).get('enabled', False))
        except (OSError, ValueError):
            enabled = False
    if not enabled:
        return ''
    if os.path.exists(os.path.join(self.model_input_folder, 'basin_fraction.map')):
        return 'basin_fraction.map'
    print("Warning: basin-fraction weighting is on but input/basin_fraction.map is missing; "
          "the model cfg leaves [GENERAL] basin_fraction blank (whole cells).")
    return ''


MIN_SPINUP_YEARS = 2


def spinup_years(self):
    """[General] spinupyears (>= 2: groundwater steady-state reset and glacier calendar-year balance)."""
    explicit = getattr(self, 'spinupyears', None)
    if explicit in (None, ''):
        raise ValueError("[General] spinupyears is required (a whole number >= 2); it is never inferred "
                         "from the observation windows.")
    try:
        years = int(explicit)
        if float(explicit) != years:
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid spinupyears value: {explicit!r} (a whole number >= {MIN_SPINUP_YEARS})") from exc
    if years < MIN_SPINUP_YEARS:
        raise ValueError(f"[General] spinupyears = {years} is below the minimum of {MIN_SPINUP_YEARS} "
                         "(groundwater steady-state reset and glacier calendar-year balance).")
    return years


def set_global_attr_forcing(self):
    """Forcing files, downscaling switches and climate elevation bands of the model cfg."""
    set_global_attr(self.global_sphy, 'CLIMATE', 'precnetcdf', _runmodel_cfg_path(self, os.path.join(self.model_input_folder, 'forcing', self.prcp_outname)))
    set_global_attr(self.global_sphy, 'CLIMATE', 'tempnetcdf', _runmodel_cfg_path(self, os.path.join(self.model_input_folder, 'forcing', self.tem_outname)))
    set_global_attr(self.global_sphy, 'ETREF', 'TmaxNetcdf', _runmodel_cfg_path(self, os.path.join(self.model_input_folder, 'forcing', self.tmax_outname)))
    set_global_attr(self.global_sphy, 'ETREF', 'TminNetcdf', _runmodel_cfg_path(self, os.path.join(self.model_input_folder, 'forcing', self.tmin_outname)))

    # Model minus product DEM [m] for the runtime downscaling (static-maps stage)
    set_global_attr(self.global_sphy, 'PGRADIENT', 'p_model_minus_nc_dem',
                    getattr(self, 'p_model_minus_nc_dem', 'p_model_minus_nc_dem_diff.tif'))
    set_global_attr(self.global_sphy, 'PGRADIENT', 'gradient_downscale_flag',  self.gradient_downscale_flag )
    set_global_attr(self.global_sphy, 'TGRADIENT', 'temperature_downscale_flag', self.temperature_downscale_flag)
    set_global_attr(
        self.global_sphy,
        'TGRADIENT',
        't_model_minus_nc_dem',
        getattr(self, 't_model_minus_nc_dem', 't_model_minus_nc_dem_diff.tif'),
    )

    # Climate elevation bands from the basin DEM
    self.p_elevation_min, self.p_elevation_max = calculate_elevation_bands(self.basindem, self.prcp_bands_num)
    self.t_elevation_min, self.t_elevation_max = calculate_elevation_bands(self.basindem, self.tem_bands_num)

    set_global_attr(self.global_sphy, 'CLIMATE', 't_elevation_min', self.t_elevation_min)
    set_global_attr(self.global_sphy, 'CLIMATE', 't_elevation_max', self.t_elevation_max)
    set_global_attr(self.global_sphy, 'CLIMATE', 'p_elevation_min', self.p_elevation_min)
    set_global_attr(self.global_sphy, 'CLIMATE', 'p_elevation_max',  self.p_elevation_max)


def set_forcing_correction_factors(self):
    """Forcing correction factors, precipitation gradients and lapse rate of a plain run."""
    validate_forcing_correction_factors(self)
    t_deltas = _format_cfg_value(self.t_deltas)
    prcp_factors = _format_cfg_value(self.prcp_correction_factors)
    glacier_prcp_factors = _format_cfg_value(_glacier_prcp_factors(self))
    set_global_attr(self.global_sphy,'CLIMATE', 'tempnetcdfinput', t_deltas + ',Band1')
    set_global_attr(self.global_sphy,'CLIMATE', 'precnetcdfinput', prcp_factors + ',Band1')
    set_global_attr(self.global_sphy, 'CLIMATE', 'glacier_precnetcdfinput', glacier_prcp_factors + ',Band1')

    set_global_attr(self.global_sphy, 'PGRADIENT', 'gradients',  self.p_gradients)
    set_global_attr(self.global_sphy, 'TGRADIENT', 'tlapse', self.t_lapse_rate)


def _glacier_prcp_factors(self):
    """Glacier precipitation factors per band; blank = 1.0 for every band."""
    factors = getattr(self, 'glacier_prcp_correction_factors', None)
    if factors is None or (isinstance(factors, str) and factors.strip() == ''):
        factors = [1.0] * int(self.prcp_bands_num)
        self.glacier_prcp_correction_factors = factors
    elif isinstance(factors, (int, float, np.integer, np.floating)) and not isinstance(factors, bool):
        factors = [float(factors)] * int(self.prcp_bands_num)
        self.glacier_prcp_correction_factors = factors
    elif isinstance(factors, tuple):
        factors = list(factors)
        self.glacier_prcp_correction_factors = factors
    return factors


def validate_forcing_correction_factors(self):
    """Check and normalise band counts, downscaling flags and the per-band forcing factors."""
    prcp_bands_num = _positive_int_config_value(self.prcp_bands_num, 'prcp_bands_num')
    tem_bands_num = _positive_int_config_value(self.tem_bands_num, 'tem_bands_num')
    self.prcp_bands_num = prcp_bands_num
    self.tem_bands_num = tem_bands_num
    self.gradient_downscale_flag = _flag_config_value(
        getattr(self, 'gradient_downscale_flag', 1),
        'gradient_downscale_flag',
    )
    self.temperature_downscale_flag = _flag_config_value(
        getattr(self, 'temperature_downscale_flag', 1),
        'temperature_downscale_flag',
    )
    self.t_lapse_rate = _float_config_value(
        getattr(self, 't_lapse_rate', -0.0065),
        't_lapse_rate',
    )

    _require_prcp_correction_factors(self)
    self.prcp_correction_factors = _normalize_forcing_factor_list(
        self.prcp_correction_factors,
        prcp_bands_num,
        'prcp_correction_factors',
    )
    self.p_gradients = _normalize_forcing_factor_list(
        self.p_gradients,
        prcp_bands_num,
        'p_gradients',
    )
    self.t_deltas = _normalize_forcing_factor_list(
        self.t_deltas,
        tem_bands_num,
        't_deltas',
    )
    self.glacier_prcp_correction_factors = _normalize_forcing_factor_list(
        _glacier_prcp_factors(self),
        prcp_bands_num,
        'glacier_prcp_correction_factors',
    )


def observation_weights_by_name(observation_file, sheet_dates, excluded_groups):
    """PEST weights in sheet order, matched by sheet name; excluded groups (calibrate_* = no) get 0."""
    if not isinstance(excluded_groups, (list, tuple, set)):
        excluded_groups = ast.literal_eval(str(excluded_groups or '[]'))
    excluded = {str(name).lower() for name in excluded_groups}
    # Excluded groups are not weighted at all (a constant series would fail the variance check).
    active = {name: dates for name, dates in sheet_dates.items() if str(name).lower() not in excluded}
    weights = dict(calibration.calculate_weights_by_sheet(observation_file, active, 1) if active else {},
                   **{name: 0.0 for name in sheet_dates if name not in active})
    missing = [name for name in sheet_dates if name not in weights]
    if missing:
        raise ValueError(f"No PEST weight was computed for observation sheet(s): {missing}")
    return [0.0 if str(name).lower() in excluded else float(weights[name]) for name in sheet_dates]


@contextlib.contextmanager
def _without_stdout_lines(fragment):
    """Run a block and print its output without the lines that contain ``fragment``."""
    buffer = io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer):
            yield
    finally:
        for line in buffer.getvalue().splitlines():
            if fragment not in line:
                print(line)


def _pest_partition(self):
    """[Calibration] partition; blank = PEST_PARTITION at submission, else the cluster default."""
    value = getattr(self, 'partition', None)
    if value is not None and str(value).strip():
        return str(value).strip()
    if not getattr(self, '_partition_note_printed', False):
        self._partition_note_printed = True
        print("[Calibration] partition is blank. Set it (or PEST_PARTITION) before submitting "
              "Run_calibration/run_calibration-linux.sh to a Slurm cluster.")
    return ''


def _require_prcp_correction_factors(self):
    """[Forcing] prcp_correction_factors must be set."""
    if getattr(self, 'prcp_correction_factors', None) is None:
        raise ValueError("[Forcing] prcp_correction_factors is required (one factor per precipitation band).")


def _positive_int_config_value(value, option_name):
    """A cfg value as a positive whole number."""
    try:
        int_value = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{option_name} must be a positive integer, got {value!r}.") from exc
    if int_value <= 0:
        raise ValueError(f"{option_name} must be a positive integer, got {value!r}.")
    return int_value


def _flag_config_value(value, option_name):
    """A cfg value as a 0/1 flag."""
    try:
        int_value = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{option_name} must be 0 or 1, got {value!r}.") from exc
    if int_value not in (0, 1):
        raise ValueError(f"{option_name} must be 0 or 1, got {value!r}.")
    return int_value


def _float_config_value(value, option_name):
    """A cfg value as a float (booleans refused)."""
    if isinstance(value, bool):
        raise ValueError(f"{option_name} must be numeric, got {value!r}.")
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{option_name} must be numeric, got {value!r}.") from exc


def _normalize_forcing_factor_list(value, expected_count, option_name):
    """A list of exactly expected_count numbers (a scalar is accepted for one band)."""
    if isinstance(value, np.ndarray):
        value = value.tolist()
    if isinstance(value, tuple):
        value = list(value)
    if isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, bool):
        if expected_count == 1:
            return [float(value)]
        raise ValueError(
            f"{option_name} must contain {expected_count} values, got scalar {value!r}."
        )
    if not isinstance(value, list):
        raise ValueError(
            f"{option_name} must be a list with {expected_count} values, got {value!r}."
        )
    if len(value) != expected_count:
        raise ValueError(
            f"{option_name} length mismatch: expected {expected_count}, got {len(value)}."
        )
    normalized = []
    for index, item in enumerate(value, start=1):
        item = _to_builtin_cfg_value(item)
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ValueError(
                f"{option_name}[{index}] must be numeric, got {item!r}."
            )
        normalized.append(item)
    return normalized


def set_global_attr_statistic(self):
    """[STATISTIC] of the model cfg (SCF support, GMB glacier selection, winter months), kept for the PEST template."""
    options = {'snow_threshold_min': self.snow_threshold_min}

    # SCF band of every clone cell and its non-glacier / glacier weights (create_scf_support)
    support = scf_support.read_scf_support(self.model_input_folder, n_bands=self.statistic_bands_number)
    self.statistic_bands_lower = support['bands_lower']
    self.statistic_bands_upper = support['bands_upper']
    options['scf_bands'] = support['files']['scf_bands']
    options['scf_weights'] = support['files']['scf_weights']
    options['bands_lower'] = self.statistic_bands_lower
    options['bands_upper'] = self.statistic_bands_upper
    check_scf_observation_matches_support(self, support)

    check_winter_months_match_observation(self)
    options['wintermonth'] = self.wintermonth

    # Glacier IDs of the simulated GMB; a glacier-free model has no GMB.
    if glacier_table_rows(self) == 0 and _truthy(self.glamass_statistic_flag, default=False,
                                                name='glamass_statistic_flag'):
        print("No glaciers in the model: glamass_statistic_flag set to 0 (no simulated GMB statistic).")
        self.glamass_statistic_flag = 0
    options['glamass_statistic_flag'] = self.glamass_statistic_flag
    if not _truthy(self.glamass_statistic_flag, default=False, name='glamass_statistic_flag'):
        options['choose_glacid_file'] = ''
    else:
        base_csv = glacier_relation_table(self, self.choose_rgi_id_zone_file or None)
        region_pair_columns = ['O1region', 'ID_RGI']
        choose_rgi_zone_id_csv = self.choose_rgi_id_zone_file
        model_glacier_csv = os.path.join(self.model_input_folder, 'glacier.csv')
        if not choose_rgi_zone_id_csv:
            raise FileNotFoundError(
                "choose_rgi_id_zone_file is required for SPHY GMB statistics. "
                "Generate the observations package first so observations/choose_glac_id.csv "
                "can be mapped to Runmodel/input/choose_gla(row)_id_Hugonnet.csv."
            )
        all_region_outfile = os.path.join(self.model_input_folder, 'choose_gla(row)_id_all_region.csv')
        write_all_model_glacier_ids(model_glacier_csv, all_region_outfile)

        outfile = os.path.join(self.model_input_folder, 'choose_gla(row)_id_Hugonnet.csv')
        unknown_rgiids = []
        if _has_rgiid_column(self.choose_rgi_id_zone_file) and _has_rgiid_column(base_csv):
            unknown_rgiids = _glacier_rows_by_rgiid(self.choose_rgi_id_zone_file, base_csv, outfile)
        else:
            DTS_process.intersect_and_return_single_column(self.choose_rgi_id_zone_file ,  base_csv,  outfile,'ID_ROW', region_pair_columns)
        check_gmb_observation_matches_glacier_table(self, outfile, model_glacier_csv, unknown_rgiids)
        # Keep only the ids that are in glacier.csv
        DTS_process.update_glacier_id(outfile, model_glacier_csv)
        self.choose_glacid_file = os.path.join(self.model_input_folder, 'choose_gla(row)_id_Hugonnet.csv')
        options['choose_glacid_file'] = 'choose_gla(row)_id_Hugonnet.csv'
    own_ids = own_gmb_glacier_ids(self)
    if own_ids:
        # simu_GMB_glaciers(_period).csv of the user-observed glaciers (gmb1.. groups).
        options['gmb_glacier_ids'] = ', '.join(own_ids)
    self.statistic_options = options
    write_statistic_options(self, self.global_sphy)


def write_statistic_options(self, cfgfile):
    """Write the [STATISTIC] options computed by set_global_attr_statistic into cfgfile."""
    options = getattr(self, 'statistic_options', None)
    if not options:
        raise RuntimeError("set_global_attr_statistic must run before write_statistic_options.")
    for option, value in options.items():
        set_global_attr(cfgfile, 'STATISTIC', option, value)


def _winter_month_list(value):
    """[Statistic] wintermonth as a list of months 1..12."""
    if isinstance(value, str):
        text = value.strip()
        try:
            value = json.loads(text)
        except ValueError:
            value = ast.literal_eval(text)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = [value]
    months = [int(m) for m in value]
    if any(m < 1 or m > 12 for m in months):
        raise ValueError(f"[Statistic] wintermonth must hold months 1..12, got {months}")
    return months


def check_winter_months_match_observation(self):
    """[Statistic] wintermonth must be the month set of the winter-runoff sheets (WR1, WR2, ...) of the observations."""
    observation_file = str(getattr(self, 'observation_file', '') or '').strip()
    windows = getattr(self, 'observation_sheetname_date', None)
    if not observation_file or not os.path.exists(observation_file) or not windows:
        return
    if isinstance(windows, str):
        try:
            windows = ast.literal_eval(windows)
        except (SyntaxError, ValueError):
            return
    if not isinstance(windows, dict):
        return
    sheets = [str(name) for name in windows if re.fullmatch(r'wr\d+', str(name).strip().lower())]
    if not sheets:
        return
    months = set(_winter_month_list(self.wintermonth))
    problems = []
    for sheet in sheets:
        try:
            table = pd.read_excel(observation_file, sheet_name=sheet)
        except ValueError:
            continue  # sheet absent: reported by the calibration setup
        columns = {str(c).strip().lower(): c for c in table.columns}
        if 'month' in columns:
            observed = set(pd.to_numeric(table[columns['month']], errors='coerce').dropna().astype(int))
        elif 'date' in columns:
            observed = set(pd.to_datetime(table[columns['date']], errors='coerce').dropna().dt.month)
        else:
            continue
        if observed and observed != months:
            problems.append(f"sheet {sheet} has months {sorted(observed)}")
    if problems:
        raise ValueError(
            f"[Statistic] wintermonth = {sorted(months)} does not match the winter-runoff observation "
            f"({observation_file}: " + "; ".join(problems) + "). The winter months come from the outlet table "
            "column winter_months: rebuild the observations with build_hydromodel.py or set wintermonth to the "
            "observed months."
        )


def write_glacier_tlapse_csv(self):
    """input/glacier_tlapse.csv from [Glacier] glacier_tem_lapse (12 monthly values [degC/m])."""
    from funcs.load_configure import glacier_tem_lapse_values

    rates = glacier_tem_lapse_values(getattr(self, 'glacier_tem_lapse'))
    outfile = os.path.join(self.model_input_folder, 'glacier_tlapse.csv')
    with open(outfile, mode='w', newline='', encoding='utf-8') as handle:
        writer = csv.writer(handle)
        for month, rate in enumerate(rates, start=1):
            writer.writerow([month, rate])
    return outfile


def set_global_attr_glacier(self):
    """[GLACIER] options and GlacFLAG (0 for a glacier-free model)."""
    write_glacier_tlapse_csv(self)
    set_global_attr(self.global_sphy, 'GLACIER', 'glacier_tlapse_file',  'glacier_tlapse.csv')
    method = str(getattr(self, 'glacier_area_method', '') or 'delta_h').strip().lower()
    if method not in ('delta_h', 'va_glacier', 'row'):
        raise ValueError(f"[Glacier] glacier_area_method must be delta_h, va_glacier or row, got {method!r}")
    set_global_attr(self.global_sphy, 'GLACIER', 'glacier_area_method', method)
    freeze = str(getattr(self, 'glacier_freeze_until_year', '') or '0').strip()
    if not freeze.isdigit():
        raise ValueError(f"[Glacier] glacier_freeze_until_year must be a year or 0, got {freeze!r}")
    set_global_attr(self.global_sphy, 'GLACIER', 'glacier_freeze_until_year', int(freeze))
    # Glacier-free model (empty or missing glacier.csv): run without the glacier module.
    glacier_flag = 1 if glacier_table_rows(self) > 0 else 0
    if glacier_flag == 0:
        print("No glaciers in glacier.csv: [MODULES] GlacFLAG = 0 (snow and groundwater modules stay on).")
    set_global_attr(self.global_sphy, 'MODULES', 'GlacFLAG', glacier_flag)


def set_global_attr_observation_uncertainty(self):
    """[ObservationUncertainty] of the run cfg: the deadbands of the preprocess cfg as written (e.g. SCF = 15)."""
    mapping = getattr(self, 'observation_uncertainty', None) or {}
    replace_cfg_section(self.global_sphy, 'ObservationUncertainty',
                        {str(key).upper(): _format_cfg_value(value) for key, value in mapping.items()})


PRECIP_HISTORY_FILE = 'precip_history.csv'


def write_precip_history(self):
    """input/precip_history.csv (year, days, P_mm): annual basin precipitation of every complete year of the raw forcing.

    modules/groundwater.py scales the spin-up percolation / precipitation ratio with it to start the slow layer.
    """
    table, cells = precip_history_table(self.clonemap84_file, self.prcp_file)
    path = os.path.join(self.model_input_folder, PRECIP_HISTORY_FILE)
    table.reset_index().to_csv(path, index=False, float_format='%.3f')
    print(f"Precipitation history for the slow groundwater layer: {path} "
          f"({table.index.min()}-{table.index.max()}, {cells} clone cells).")


def precip_history_table(clonemap84_file, prcp_file):
    """(table by year with days and P_mm, number of clone cells); basin mean of the nearest forcing cells."""
    import netCDF4
    import rasterio

    with rasterio.open(clonemap84_file) as src:
        clone = src.read(1)
        valid = clone != src.nodata if src.nodata is not None else np.isfinite(clone)
        rows, cols = np.nonzero(valid)
        xs, ys = rasterio.transform.xy(src.transform, rows, cols)
    with netCDF4.Dataset(prcp_file) as ds:
        lat_name = next(n for n in ds.variables if n.lower() in ('lat', 'latitude', 'y'))
        lon_name = next(n for n in ds.variables if n.lower() in ('lon', 'longitude', 'x'))
        time_name = next(n for n in ds.variables if n.lower() in ('time', 't'))
        var_name = next(n for n, v in ds.variables.items() if len(v.dimensions) == 3)
        lats = np.asarray(ds.variables[lat_name][:], dtype=float)
        lons = np.asarray(ds.variables[lon_name][:], dtype=float)
        ilat = np.abs(lats[None, :] - np.asarray(ys, dtype=float)[:, None]).argmin(axis=1)
        ilon = np.abs(lons[None, :] - np.asarray(xs, dtype=float)[:, None]).argmin(axis=1)
        r0, r1, c0, c1 = ilat.min(), ilat.max() + 1, ilon.min(), ilon.max() + 1
        block = np.asarray(ds.variables[var_name][:, r0:r1, c0:c1], dtype=float)
        cells = block[:, ilat - r0, ilon - c0]  # time x clone cell
        tvar = ds.variables[time_name]
        dates = netCDF4.num2date(tvar[:], tvar.units, getattr(tvar, 'calendar', 'standard'))
    daily = pd.Series(np.nanmean(cells, axis=1), index=pd.Index([d.year for d in dates], name='year'))
    table = daily.groupby(level=0).agg(['size', 'sum']).rename(columns={'size': 'days', 'sum': 'P_mm'})
    table = table[table['days'] >= 365]
    return table, len(rows)


def set_global_attr_snow(self):
    """[SNOW] SnowMaxSWE, SnowRedistFLAG, MeltTemperature and Refreeze from the preprocess [Snow] section."""
    from funcs.load_configure import snow_max_swe_value

    swe = snow_max_swe_value(getattr(self, 'snow_max_swe', 1500))
    redistribution = _truthy(getattr(self, 'snow_redistribution', 'yes'), default=True,
                             name='[Snow] snow_redistribution')
    set_global_attr(self.global_sphy, 'SNOW', 'SnowMaxSWE', f"{swe:g}")
    set_global_attr(self.global_sphy, 'SNOW', 'SnowRedistFLAG', 1 if redistribution else 0)
    melt_temperature = str(getattr(self, 'snow_melt_temperature', '') or 'diurnal').strip().lower()
    if melt_temperature not in ('mean', 'diurnal'):
        raise ValueError(f"[Snow] snow_melt_temperature must be mean or diurnal, got {melt_temperature!r}.")
    set_global_attr(self.global_sphy, 'SNOW', 'MeltTemperature', melt_temperature)
    refreeze = str(getattr(self, 'snow_refreeze', '') or 'continuous').strip().lower()
    if refreeze not in ('continuous', 'sphy'):
        raise ValueError(f"[Snow] snow_refreeze must be continuous or sphy, got {refreeze!r}.")
    set_global_attr(self.global_sphy, 'SNOW', 'Refreeze', refreeze)


GMB_WEIGHT_SOURCE_BASIN_CLIPPED = "FRAC_GLAC × BASIN_FRAC × cell area (glacier clipped to basin polygon)"


def _gmb_calibrated(self):
    """True when a GMB group is calibrated (not excluded)."""
    excluded = getattr(self, 'excluded_observation_groups', '[]')
    try:
        excluded = ast.literal_eval(str(excluded)) if not isinstance(excluded, (list, tuple)) else excluded
    except (SyntaxError, ValueError):
        excluded = []
    excluded = {str(name).lower() for name in excluded}
    windows = getattr(self, 'observation_sheetname_date', None)
    if isinstance(windows, str):
        try:
            windows = ast.literal_eval(windows)
        except (SyntaxError, ValueError):
            windows = None
    groups = [str(n).strip().lower() for n in (windows or {}) if re.fullmatch(r'gmb(_mean|\d+)', str(n).strip().lower())]
    if not groups:
        return 'gmb_mean' not in excluded
    return any(name not in excluded for name in groups)


def own_gmb_glacier_ids(self):
    """RGI ids of the user-observed glaciers (gmb1.. groups), from [Calibration] simufiles_to_compare."""
    entries = getattr(self, 'simufiles_to_compare', '') or '[]'
    try:
        entries = ast.literal_eval(str(entries)) if isinstance(entries, str) else entries
    except (SyntaxError, ValueError):
        return []
    return [str(column) for item in (entries or []) if isinstance(item, (list, tuple)) and len(item) == 2
            for simufile, column in [item] if os.path.basename(str(simufile)) == 'simu_GMB_glaciers_period.csv']


OBSERVATION_REBUILD_HINT = ("Rebuild the observations with build_hydromodel.py; workbooks whose manifest still "
                            "matches are reused automatically (--skip-scf / --skip-gmb only allow that conditional "
                            "reuse, they never force a stale workbook)")


def _observation_manifest(self):
    """observations/observation_boundary_manifest.json next to observation_file, or None."""
    observation_file = str(getattr(self, 'observation_file', '') or '').strip()
    if not observation_file:
        return None
    manifest_path = os.path.join(os.path.dirname(os.path.abspath(observation_file)),
                                 'observation_boundary_manifest.json')
    if not os.path.exists(manifest_path):
        return None
    with open(manifest_path, 'r', encoding='utf-8') as handle:
        return json.load(handle)


def gmb_observation_manifest_problems(self, model_glacier_csv):
    """Differences of the GMB observation manifest from glacier.csv (weighting, SHA-256); [] when consistent."""
    import hashlib

    manifest = _observation_manifest(self)
    if manifest is None:
        return []
    if str(manifest.get('gmb_observation', 'calibrated')).strip() != 'calibrated':
        return []  # this package has no GMB observation (calibrate_gmb = no)
    problems = []
    own = str(manifest.get('gmb_source', '')).startswith('user table')
    # An own per-glacier GMB is not weighted with glacier.csv: only its SHA-256 is checked.
    keys = ('glacier_csv_sha256',) if own else ('gmb_weight_source', 'glacier_csv_sha256')
    unrecorded = [key for key in keys if not manifest.get(key)]
    if unrecorded:
        problems.append("the observation manifest does not record " + " / ".join(unrecorded))
    columns = {str(c).strip().lower() for c in pd.read_csv(model_glacier_csv, nrows=0).columns}
    clipped_now = 'basin_frac' in columns
    clipped_obs = str(manifest.get('gmb_weight_source', '')) == GMB_WEIGHT_SOURCE_BASIN_CLIPPED
    if not own and 'gmb_weight_source' in manifest and clipped_now != clipped_obs:
        problems.append(
            "the observed GMB was weighted with {} glaciers, but glacier.csv is {}".format(
                "basin-clipped" if clipped_obs else "whole-cell (unclipped)",
                "basin-clipped (BASIN_FRAC)" if clipped_now else "whole-cell (no BASIN_FRAC)",
            )
        )
    recorded = str(manifest.get('glacier_csv_sha256', '') or '')
    if recorded:
        with open(model_glacier_csv, 'rb') as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        if digest != recorded:
            problems.append("glacier.csv changed after the GMB observation was built (SHA-256 differs)")
    return problems


def _report_gmb_problems(self, problems):
    """Stop on GMB problems while GMB is calibrated; warn otherwise."""
    if not problems:
        return
    message = ("The GMB observation does not match the current glacier.csv: " + "; ".join(problems) + ". "
               + OBSERVATION_REBUILD_HINT + "; no Earth Engine request is needed for the GMB.")
    if not _gmb_calibrated(self):
        print("Warning: " + message + " GMB is not calibrated (gmb_mean excluded), so the build continues.")
        return
    raise ValueError(message)


def check_gmb_observation_manifest(self):
    """Early GMB check before the forcing: manifest weighting and glacier.csv SHA-256 only."""
    model_glacier_csv = os.path.join(self.model_input_folder, 'glacier.csv')
    if not os.path.exists(model_glacier_csv) or glacier_table_rows(self) == 0:
        return
    if not _truthy(getattr(self, 'glamass_statistic_flag', 1), default=True, name='glamass_statistic_flag'):
        return
    _report_gmb_problems(self, gmb_observation_manifest_problems(self, model_glacier_csv))


def check_gmb_observation_matches_glacier_table(self, hugonnet_ids_csv, model_glacier_csv, unknown_rgiids=()):
    """The GMB observation must come from the glacier.csv the model uses (weighting, SHA-256, glacier ids)."""
    problems = gmb_observation_manifest_problems(self, model_glacier_csv)
    ids = pd.read_csv(hugonnet_ids_csv, header=None)[0] if os.path.getsize(hugonnet_ids_csv) else pd.Series([], dtype=float)
    model = pd.read_csv(model_glacier_csv)
    id_column = 'GLAC_ID' if 'GLAC_ID' in model.columns else 'ID_ROW'
    model_ids = set(pd.to_numeric(model[id_column], errors='coerce').dropna().astype(int))
    missing = sorted(set(pd.to_numeric(ids, errors='coerce').dropna().astype(int)) - model_ids)
    if missing:
        problems.append(f"{len(missing)} glacier ID(s) of the observation are not in glacier.csv (e.g. {missing[:5]})")
    if unknown_rgiids:
        problems.append(f"{len(unknown_rgiids)} glacier(s) of the observation are not in the model's relation table "
                        f"(e.g. {list(unknown_rgiids)[:5]})")
    _report_gmb_problems(self, problems)


def _scf_calibrated(self):
    """True when PEST calibrates an SCF group (scf1..scfN in the windows and not excluded)."""
    if not _pest_enabled(self):
        return False
    windows = getattr(self, 'observation_sheetname_date', None)
    if isinstance(windows, str):
        try:
            windows = ast.literal_eval(windows)
        except (SyntaxError, ValueError):
            windows = None
    if not isinstance(windows, dict):
        return False
    excluded = getattr(self, 'excluded_observation_groups', '[]')
    try:
        excluded = ast.literal_eval(str(excluded)) if not isinstance(excluded, (list, tuple)) else excluded
    except (SyntaxError, ValueError):
        excluded = []
    excluded = {str(name).lower() for name in excluded}
    groups = [str(name).lower() for name in windows if re.fullmatch(r'scf\d+', str(name).strip().lower())]
    return any(name not in excluded for name in groups)


def check_scf_observation_matches_support(self, support):
    """The SCF observation must be built on the SCF support the model uses (stop while SCF is calibrated)."""
    observation_file = str(getattr(self, 'observation_file', '') or '').strip()
    if not observation_file:
        return
    manifest_path = os.path.join(os.path.dirname(os.path.abspath(observation_file)),
                                 'observation_boundary_manifest.json')
    if not os.path.exists(manifest_path):
        return
    with open(manifest_path, 'r', encoding='utf-8') as handle:
        manifest = json.load(handle)
    if str(manifest.get('Prepare_SPHY_observations', 'yes')).strip().lower() != 'yes':
        return
    if str(manifest.get('scf_observation', 'calibrated')).strip() != 'calibrated':
        return  # this package has no SCF observation (calibrate_scf=no)
    recorded = str(manifest.get('scf_support_id', '') or '')
    current = str(support['scf_support_id'])
    if not recorded:
        problem = "the observation manifest does not record scf_support_id"
    elif recorded != current:
        problem = (f"the SCF observation was built on SCF support {recorded[:12]}, but the model now uses "
                   f"{current[:12]} (input/scf_support.json: other cells, weights or bands)")
    else:
        return
    message = ("The SCF observation does not match the current SCF support: " + problem + ". "
               + OBSERVATION_REBUILD_HINT + "; MODIS years already in the pixel cache need no Earth Engine request.")
    if not _scf_calibrated(self):
        print("Warning: " + message + " No SCF group is calibrated by PEST here, so the build continues.")
        return
    raise ValueError(message)


def set_calibration_output_defaults(path, diagnostics=False):
    """Water balance and climate CSVs of PEST runs: off unless [Calibration] calibration_run_diagnostics = yes."""
    flag = 1 if diagnostics else 0
    for option, value in (
        ('ClimateCSVFLAG', flag),
        ('ClimateMapFLAG', 0),
        ('WaterBalanceOutputFLAG', flag),
        ('WaterBalanceCSVFLAG', flag),
        ('WaterBalanceCSVFreq', 'M+Y'),
        ('WaterBalanceMapFLAG', 0),
    ):
        set_global_attr(path, 'WATER_BALANCE_OUTPUT', option, value)


def set_global_attr_reporting(self):
    """Reporting table of the run cfg, which keeps the run-mode diagnostics of the template."""
    set_global_attr(self.global_sphy, 'REPORTING', 'reptab', self.report_control_name)

_NUMBER = r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?'
_NUMERIC_PRODUCT_LINE = re.compile(
    r'^(?P<key>[^=#;\n]+=[ \t]*)(?P<expr>' + _NUMBER + r'(?:[ \t]*\*[ \t]*' + _NUMBER + r')+)[ \t]*$',
    re.MULTILINE,
)
_UNFILLED_PLACEHOLDER = re.compile(r'@\s*[A-Za-z0-9_]+\s*@')


def pest_initial_model_value(row):
    """Model-space value that PEST writes for a parameter: initial * scale + offset."""
    return float(row['initial']) * float(row['scale']) + float(row['offset'])


def _evaluate_numeric_products(text):
    """Replace cfg values such as '4.0 * 1.5' (from DDF_SNOW * ICE_RATIO) by their product."""
    def _product(match):
        value = 1.0
        for factor in match.group('expr').split('*'):
            value *= float(factor)
        return match.group('key') + repr(value)
    return _NUMERIC_PRODUCT_LINE.sub(_product, text)


def set_default_parameters(self):
    """Fill the @NAME@ placeholders with initial * scale + offset of default_parameter.csv.

    The forcing corrections (PG, TEM, PCF, GPCF, TLAPSE) come from the preprocess [Forcing] section.
    """
    default_parameter_df = pd.read_csv(self.default_parameter_file)
    with open(self.global_sphy, 'r', encoding='utf-8') as handle:
        text = handle.read()

    without_placeholder = []
    for _, row in default_parameter_df.iterrows():
        par = str(row['names']).strip()
        # Forcing corrections come from [Forcing] (set_forcing_correction_factors), not from the table.
        if par.startswith(('PG', 'TEM', 'PCF', 'GPCF')) or par.lower() == 'tlapse':
            continue
        value = pest_initial_model_value(row)
        placeholder = re.compile(r'@\s*' + re.escape(str(row['NAME']).strip()) + r'\s*@', re.IGNORECASE)
        text, count = placeholder.subn(repr(value), text)
        if count == 0:
            without_placeholder.append((row['sections'], par, value))

    text = _evaluate_numeric_products(text)
    unfilled = sorted(set(_UNFILLED_PLACEHOLDER.findall(text)))
    if unfilled:
        raise ValueError(
            'standard_global cfg still has unfilled parameter placeholders after applying '
            f'default_parameter.csv initial values: {unfilled}'
        )
    with open(self.global_sphy, 'w', encoding='utf-8') as handle:
        handle.write(text)

    # Parameters without a placeholder are written by section and name.
    for section, par, value in without_placeholder:
        set_global_attr(self.global_sphy, section, par, value)


def _write_tsproc_input(self):
    """Observation series (obstss/), PEST weights and tsprocpest.dat of Run_calibration."""
    print(f"PEST observations: {self.observation_file} windows {self.observation_sheetname_date}")
    obs_tss_path = os.path.join(self.calibration_runpath, 'obstss')
    obs_tss_files = calibration.extract_and_save_obs_tss(self.observation_file, ast.literal_eval(self.observation_sheetname_date), obs_tss_path)
    # Observation-driven series (prefix f) on the valid observation dates give tsproc the time base.
    with _without_stdout_lines("empty rows from observation"):
        fake_simu_tss_files = calibration.extract_and_save_obs_tss(
            self.observation_file,
            ast.literal_eval(self.observation_sheetname_date),
            obs_tss_path,
            remove_empty=True,
            prefix='f',
        )
    self.observation_weight = observation_weights_by_name(
        self.observation_file,
        ast.literal_eval(self.observation_sheetname_date),
        getattr(self, 'excluded_observation_groups', '[]'),
    )
    calibration.generate_tsprocpest(obs_tss_files, fake_simu_tss_files, ast.literal_eval(self.observation_sheetname_date), self.observation_weight, os.path.join(self.calibration_runpath, 'tsprocpest.dat'))


def _fill_launcher_placeholders(self):
    """Partition, agent number and model paths in the Run_calibration launchers."""
    for run_calibration_name in ('run_calibration-linux.sh', 'run_calibration-windows.cmd'):
        run_calibration_file = os.path.join(self.calibration_runpath, run_calibration_name)
        if not os.path.isfile(run_calibration_file):
            continue
        replace_str(run_calibration_file, '@partition', _pest_partition(self))
        replace_str(run_calibration_file, '@agents_num', self.agents_num)
        replace_str(run_calibration_file, '@modules_path', _pest_cfg_path(self, self.out_folder))
        replace_str(run_calibration_file, '@main_sphy', _pest_cfg_path(self, os.path.join(self.out_folder, 'sphy.py')))


def set_global_attr_calibration(self):
    """Rebuild Runmodel/Run_calibration for PEST++ GLM (left untouched with prepare_calibration_files = no)."""
    if _pest_enabled(self) and not _truthy(getattr(self, 'prepare_calibration_files', 'yes'), default=True,
                                            name='[General] prepare_calibration_files'):
        print("prepare_calibration_files = no: Run_calibration is left as it is; no PEST files are regenerated.")
        return
    if _pest_enabled(self):
        calibration_template = os.path.join(self.mother_path, 'calibration_template')
        self.calibration_runpath = os.path.join(self.out_folder, 'Run_calibration')
        if os.path.isdir(self.calibration_runpath) and os.listdir(self.calibration_runpath):
            print("=" * 78)
            print(f"NOTICE: {self.calibration_runpath} exists and is rebuilt from scratch now: PEST state, agents "
                  "and edits inside it are removed. Use --skip-sphy-calibration-files (prepare_calibration_files = no) "
                  "to keep a calibration folder that is in use.")
            print("=" * 78)
        copy_folder(calibration_template, self.calibration_runpath)

        # Parameter table with one row per forcing band
        updated_par_csv = os.path.join(self.temp_folder, 'updated_par.csv')
        update_config_csv(self.default_parameter_file, updated_par_csv, num_tem=self.tem_bands_num, num_pcf=self.prcp_bands_num)
        self.gradient_downscale_flag = ensure_pg_gradient_flag(updated_par_csv, self.gradient_downscale_flag)
        self.temperature_downscale_flag = ensure_tlapse_temperature_flag(updated_par_csv, self.temperature_downscale_flag)

        # PEST template of the model cfg
        shutil.copy2(self.global_template, self.calibration_runpath)
        self.global_sphy = os.path.join(self.calibration_runpath, 'standard_global.tpl')
        set_global_attr(self.global_sphy, 'REPORTING', 'reptab', CALI_REPORT_TABLE)
        set_calibration_output_defaults(
            self.global_sphy,
            diagnostics=_truthy(getattr(self, 'calibration_run_diagnostics', 'no'), default=False,
                                name='[Calibration] calibration_run_diagnostics'))
        set_global_attr_general(self)
        set_global_attr_glacier(self)
        set_global_attr_snow(self)
        set_global_attr_forcing(self)
        write_statistic_options(self, self.global_sphy)

        # PEST placeholders of the per-band forcing corrections
        pg_list = extract_list_pattern_from_csv(updated_par_csv, 'NAME', 'PG', '@   PG{0}@')
        tem_list = extract_list_pattern_from_csv( updated_par_csv, 'NAME', 'TEM', '@   TEM{0}@')
        pcf_list = extract_list_pattern_from_csv( updated_par_csv, 'NAME', 'PCF', '@   PCF{0}@')
        gpcf_list = extract_list_pattern_from_csv(updated_par_csv, 'NAME', 'GPCF', '@   GPCF{0}@')
        tlapse = '@   TLAPSE@'

        if not (len(pg_list) == len(pcf_list) == len(gpcf_list) == self.prcp_bands_num) or len(tem_list) != self.tem_bands_num:
            raise ValueError("Quantities don't match: The number of precipitation or temperature bands doesn't match expected values in par file")
        validate_forcing_correction_factors(self)

        set_global_attr(self.global_sphy, 'PGRADIENT', 'gradients', str(pg_list) )
        set_global_attr(self.global_sphy, 'TGRADIENT', 'tlapse', tlapse)
        set_global_attr(self.global_sphy, 'CLIMATE', 'tempnetcdfinput',str(tem_list) + ',Band1' )
        set_global_attr(self.global_sphy, 'CLIMATE', 'precnetcdfinput',str(pcf_list) + ',Band1' )
        set_global_attr(self.global_sphy, 'CLIMATE', 'glacier_precnetcdfinput', str(gpcf_list) + ',Band1')

        # parameter.csv: the rows whose placeholder is in the template (after the forcing placeholders above)
        output_path = os.path.join(self.calibration_runpath, 'parameter.csv')
        selected_columns = select_pest_parameters_for_template(updated_par_csv, self.global_sphy)
        selected_columns = apply_forcing_initials(self, selected_columns)
        if glacier_table_rows(self) == 0:
            selected_columns = fix_glacier_parameters(selected_columns)
        synchronize_fixed_forcing_initials(self, selected_columns)
        selected_columns.to_csv(output_path, index=False)

        _write_tsproc_input(self)
        _fill_launcher_placeholders(self)

        tpl_path = os.path.join(self.calibration_runpath, os.path.basename(self.global_template))
        add_calibration_to_global_sphy(self, tpl_path)
        with open(tpl_path, 'r', encoding='utf-8') as source_file:
            content = source_file.readlines()
        leftover = unfilled_placeholders(''.join(content))
        if leftover:
            raise ValueError(f"Run_calibration/standard_global.tpl still has unfilled template placeholders: {leftover}")
        # PEST template marker line
        content.insert(0, 'ptf @\n')
        with open(tpl_path, 'w', encoding='utf-8') as dest_file:
            dest_file.writelines(content)
        add_execute_permission(self.calibration_runpath)


# Band parameter family -> band count that applies
BAND_PARAMETER_FAMILIES = {
    'PCF': 'num_pcf',
    'GPCF': 'num_pcf',
    'PG': 'num_pcf',
    'TEM': 'num_tem',
}
_BAND_ROW_RE = re.compile(r'^(PCF|GPCF|PG|TEM)(\d+)$', re.IGNORECASE)


def update_config_csv(input_file_path, output_file_path, num_tem, num_pcf):
    """Copy the band-1 row of PCF, GPCF, PG and TEM in default_parameter.csv to every forcing band."""
    counts = {'num_pcf': int(num_pcf), 'num_tem': int(num_tem)}
    with open(input_file_path, 'r', newline='', encoding='utf-8-sig') as handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    for column in ('names', 'NAME'):
        if column not in fieldnames:
            raise ValueError(f"{input_file_path} must contain a '{column}' column")

    templates = {}
    static_rows = []
    for row in rows:
        match = _BAND_ROW_RE.match(str(row.get('names', '')).strip())
        if not match:
            static_rows.append(row)
            continue
        family, band = match.group(1).upper(), int(match.group(2))
        if band == 1 and family not in templates:
            templates[family] = row

    missing = [family for family in BAND_PARAMETER_FAMILIES if family not in templates]
    if missing:
        raise ValueError(
            f"{input_file_path} is missing the band-1 template row(s) for {missing}; "
            "add e.g. 'PCF1,...,pcf1,...' so the per-band parameters can be generated."
        )

    expanded = list(static_rows)
    for family, count_key in BAND_PARAMETER_FAMILIES.items():
        template = templates[family]
        for band in range(1, counts[count_key] + 1):
            row = dict(template)
            row['names'] = f"{family}{band}"
            row['NAME'] = re.sub(r'\d+$', str(band), str(template['NAME']).strip())
            expanded.append(row)

    with open(output_file_path, 'w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator='\n')
        writer.writeheader()
        writer.writerows(expanded)


def pest_adjusts_parameter(partrans):
    """True when PEST changes the parameter (PARTRANS log, none or tied; blank is not a PEST parameter)."""
    value = str(partrans).strip().lower()
    return value not in ('', 'nan', 'fixed')


def _calibrated_rows(df, name_pattern):
    """Rows whose NAME matches name_pattern and that PEST adjusts."""
    names = df['NAME'].astype(str).str.strip()
    adjusted = df['PARTRANS'].map(pest_adjusts_parameter).astype(bool)
    return df[names.str.match(name_pattern) & adjusted]


def _force_downscale_flag(parameter_csv, flag_value, name_pattern, message):
    """1 when PEST calibrates the rows of name_pattern (PARTRANS not fixed) and the flag is off; else flag_value."""
    df = pd.read_csv(parameter_csv)
    if not {'NAME', 'PARTRANS'}.issubset(df.columns):
        return flag_value
    rows = _calibrated_rows(df, name_pattern)
    if rows.empty:
        return flag_value
    try:
        flag = int(flag_value)
    except (TypeError, ValueError):
        flag = 0
    if flag != 1:
        print(message.format(names=', '.join(rows['NAME'].astype(str).tolist())))
        return 1
    return flag_value


def ensure_pg_gradient_flag(parameter_csv, gradient_downscale_flag):
    """gradient_downscale_flag = 1 while PEST calibrates PG (PARTRANS not fixed)."""
    return _force_downscale_flag(
        parameter_csv, gradient_downscale_flag, r'(?i)^pg\d+$',
        "{names} are calibrated by PEST (PARTRANS not fixed in default_parameter.csv); setting "
        "gradient_downscale_flag to 1, because PG only acts when the precipitation gradient is on. "
        "To keep the gradient off, set PARTRANS of PG to fixed in default_parameter.csv.")


def ensure_tlapse_temperature_flag(parameter_csv, temperature_downscale_flag):
    """temperature_downscale_flag = 1 while PEST calibrates TLAPSE (PARTRANS not fixed)."""
    return _force_downscale_flag(
        parameter_csv, temperature_downscale_flag, r'(?i)^tlapse$',
        "TLAPSE is calibrated by PEST (PARTRANS not fixed in default_parameter.csv); setting "
        "temperature_downscale_flag to 1, because TLAPSE only acts when the lapse-rate downscaling is on. "
        "To keep it off, set PARTRANS of TLAPSE to fixed in default_parameter.csv.")


# PEST NAME prefix -> [Forcing] key of the preprocess cfg
FORCING_PARAMETER_SOURCES = {
    'pcf': 'prcp_correction_factors',
    'gpcf': 'glacier_prcp_correction_factors',
    'pg': 'p_gradients',
    'tem': 't_deltas',
}


def apply_forcing_initials(self, parameter_df):
    """PEST starting values (value - offset) / scale from the preprocess [Forcing] values, where inside the bounds."""
    df = parameter_df.copy()
    for index, row in df.iterrows():
        name = str(row['NAME']).strip().lower()
        match = re.fullmatch(r'(pcf|gpcf|pg|tem)(\d+)', name)
        if match:
            key = FORCING_PARAMETER_SOURCES[match.group(1)]
            values = getattr(self, key, None)
            band = int(match.group(2))
            if not isinstance(values, (list, tuple)) or band > len(values):
                continue
            value, label = float(values[band - 1]), f"[Forcing] {key}[{band}]"
        elif name == 'tlapse':
            value, label = float(getattr(self, 't_lapse_rate', -0.0065)), "[Forcing] t_lapse_rate"
        else:
            continue
        scale, offset = float(row['scale']), float(row['offset'])
        csv_initial = float(row['initial'])
        initial = (value - offset) / scale
        low, up = float(row['low']), float(row['up'])
        if np.isclose(initial, csv_initial, rtol=1e-9, atol=1e-12):
            continue
        is_log = 'log' in str(row.get('PARTRANS', '')).lower()
        if low <= initial <= up and (initial > 0 or not is_log):
            df.at[index, 'initial'] = initial
            print(f"PEST starting value of {row['NAME']}: {label} = {value:g} (PEST value {initial:g}; "
                  f"default_parameter.csv had {csv_initial:g}).")
        elif match and match.group(1) == 'pg' and value == 0 and is_log:
            print(f"{label} = 0 cannot start the log-space calibration of {row['NAME']}; it starts "
                  f"from the parameter-table value {csv_initial:g} while plain runs use 0.")
        else:
            print(f"Warning: {label} = {value:g} gives PEST value {initial:g} outside [{low:g}, {up:g}] of "
                  f"{row['NAME']}; PEST starts from the default_parameter.csv value {csv_initial:g} "
                  f"(model value {csv_initial * scale + offset:g}) while plain runs use {value:g}.")
    return df


GLACIER_PARAMETER_NAMES = re.compile(r'^(glar_f|ice_ratio|deb_ratio|gpcf\d+)$', re.IGNORECASE)


def fix_glacier_parameters(parameter_df):
    """A glacier-free model: glacier parameters have no effect, so PEST keeps them fixed."""
    df = parameter_df.copy()
    mask = df['NAME'].astype(str).str.strip().str.match(GLACIER_PARAMETER_NAMES)
    if mask.any():
        df.loc[mask, 'PARTRANS'] = 'fixed'
        print("No glaciers in the model: PEST keeps " + ", ".join(df.loc[mask, 'NAME'].astype(str)) + " fixed.")
    return df


def synchronize_fixed_forcing_initials(self, parameter_df):
    """Write the fixed PEST forcing values of parameter.csv into the plain-run cfg."""
    fixed = {
        str(row['NAME']).strip().lower(): pest_initial_model_value(row)
        for _, row in parameter_df.iterrows()
        if str(row['PARTRANS']).strip().lower() == 'fixed'
        and re.fullmatch(r'(?:pcf|gpcf|pg|tem)\d+|tlapse', str(row['NAME']).strip().lower())
    }
    if not fixed:
        return
    ordinary = getattr(self, 'global_sphy_final', None) or os.path.join(self.out_folder, 'standard_global.cfg')
    cfg = configparser.RawConfigParser(inline_comment_prefixes=('#', ';'))
    if not cfg.read(ordinary, encoding='utf-8'):
        raise FileNotFoundError(f"The ordinary model cfg is missing: {ordinary}")
    options = (
        ('pcf', 'CLIMATE', 'precnetcdfinput'),
        ('gpcf', 'CLIMATE', 'glacier_precnetcdfinput'),
        ('pg', 'PGRADIENT', 'gradients'),
        ('tem', 'CLIMATE', 'tempnetcdfinput'),
    )
    for prefix, section, option in options:
        if not any(re.fullmatch(prefix + r'\d+', name) for name in fixed):
            continue
        raw = cfg.get(section, option)
        match = re.fullmatch(r'\s*(\[[^\]]*\])(\s*,\s*Band\d+)?\s*', raw)
        if not match:
            raise ValueError(f"Cannot synchronize fixed forcing [{section}] {option}: {raw}")
        values = ast.literal_eval(match.group(1))
        changed = False
        for band, value in enumerate(values, 1):
            name = prefix + str(band)
            if name in fixed and value != fixed[name]:
                values[band - 1] = fixed[name]
                changed = True
        if changed:
            rendered = repr(values) + (match.group(2) or '')
            set_global_attr(ordinary, section, option, rendered)
            print(f"Fixed PEST forcing: plain-run [{section}] {option} = {rendered} "
                  "(matches parameter.csv; adjustable bands are unchanged).")
    if 'tlapse' in fixed and float(cfg.get('TGRADIENT', 'tlapse')) != fixed['tlapse']:
        set_global_attr(ordinary, 'TGRADIENT', 'tlapse', fixed['tlapse'])
        print(f"Fixed PEST forcing: plain-run [TGRADIENT] tlapse = {fixed['tlapse']:g} "
              "(matches parameter.csv).")


def select_pest_parameters_for_template(parameter_csv, tpl_file):
    """Return PEST parameter rows whose NAME placeholder exists in tpl_file."""
    df = pd.read_csv(parameter_csv)
    name_column_index = df.columns.get_loc('NAME')
    selected_columns = df.iloc[:, name_column_index:].copy()
    with open(tpl_file, 'r', encoding='utf-8') as f:
        tpl_text = f.read().upper()

    def has_placeholder(name):
        escaped = re.escape(str(name).strip().upper())
        return re.search(r'@\s*' + escaped + r'\s*@', tpl_text) is not None

    selected_columns = selected_columns[
        selected_columns['NAME'].apply(has_placeholder)
    ]
    return selected_columns


def _format_simufiles_to_compare_for_cfg(simufiles_to_compare):
    """simufiles_to_compare as the cfg text of a list of (file, column) pairs."""
    if not isinstance(simufiles_to_compare, (list, tuple)):
        raise ValueError(
            "simufiles_to_compare must be a list/tuple of (file, col) pairs."
        )

    normalized = []
    for item in simufiles_to_compare:
        if not (isinstance(item, (list, tuple)) and len(item) == 2):
            raise ValueError(
                "Each simufiles_to_compare item must be a 2-item tuple/list: (file, col)."
            )
        normalized.append((str(item[0]), str(item[1])))

    return repr(normalized)


def _calibrated_report_columns(tpl_file):
    """Report parameter columns of the adjustable parameters of Run_calibration/parameter.csv (tpl tokens)."""
    from mother_template.sphymodel.utilities import parameter_aliases
    parameter_csv = os.path.join(os.path.dirname(os.path.abspath(tpl_file)), 'parameter.csv')
    rows = pd.read_csv(parameter_csv)
    adjustable = rows.loc[rows['PARTRANS'].astype(str).str.strip().str.lower() != 'fixed', 'NAME']
    with open(tpl_file, 'r', encoding='utf-8') as handle:
        return parameter_aliases.calibrated_report_columns(handle.read(), adjustable)


def _save_simu_for_cfg(self):
    """[Calibration] calibration_save_simu of the preprocess cfg: no (default), compact or full."""
    value = str(getattr(self, 'calibration_save_simu', '') or '').strip().lower() or 'no'
    if value not in ('no', 'compact', 'full'):
        raise ValueError(f"[Calibration] calibration_save_simu must be no, compact or full, got {value!r}")
    return value


def add_calibration_to_global_sphy(self, cfgfile):
    """[Calibration] and [ObservationUncertainty] sections of the PEST template, and input/gmb_deadband.csv."""
    from mother_template.sphymodel.utilities import smart_tune_defaults
    windows = self.observation_sheetname_date
    if isinstance(windows, str):
        windows = ast.literal_eval(windows)
    # Smart Tune defaults, with the scf1 entries expanded to every scf group of this model
    tune_defaults = smart_tune_defaults.cfg_defaults_for_observations(list(windows))
    calibration_options = {
        'observation_file': _runmodel_cfg_path(self, self.observation_file),
        'observation_sheetname_date': self.observation_sheetname_date,
        # Validation windows (outlet *_val_yrs): reported as val_<metric>, never calibrated.
        'validation_sheetname_date': str(getattr(self, 'validation_sheetname_date', None) or '{}'),
        # Report parameter columns: only those that change with the adjustable parameters.
        'report_parameter_columns': repr(_calibrated_report_columns(cfgfile)),
        'observation_weight': self.observation_weight,
        'excluded_observation_groups': str(getattr(self, 'excluded_observation_groups', '[]')),
        'simufiles_to_compare': _format_simufiles_to_compare_for_cfg(self.simufiles_to_compare),
        'report_file': _runmodel_cfg_path(self, os.path.join(self.out_folder, 'calibration_run_report.csv')),
        'calculate_components_period': self.calculate_components_period ,
        'calibration_flag': self.calibration_flag,
        'calibration_runpath': _runmodel_cfg_path(self, self.calibration_runpath),
        'comment': self.comment,
        # Per-run files in calibration_simu_files: no (default), compact or full.
        'calibration_save_simu': _save_simu_for_cfg(self),
        # GMB source of the observations: sets k of the deadband k x err
        calibration.GMB_SOURCE_OPTION: _gmb_deadband_choice(self)[1],
        **{option: _calibration_setting_for_cfg(self, option, default)
           for option, default in tune_defaults.items()},
    }

    replace_cfg_section(cfgfile, 'Calibration', calibration_options)
    replace_cfg_section(cfgfile, 'ObservationUncertainty', {
        str(key): _format_cfg_value(value)
        for key, value in _observation_uncertainty_for_cfg(self).items()
    })
    _write_gmb_deadband_record(self)
    print(f"Calibration section has been added to {cfgfile}")


def _calibration_setting_for_cfg(self, option, default):
    """[Calibration] smart-tune-* value of the preprocess cfg, else the smart_tune_defaults value."""
    config = getattr(self, 'config', None)
    value = default
    if config is not None and config.has_section('Calibration') and config.has_option('Calibration', option):
        value = config.get('Calibration', option)
    if option in ('smart-tune-weight', 'smart-tune-install-final'):
        return 'yes' if parse_bool(value, f'[Calibration] {option}') else 'no'
    return value


def _to_builtin_cfg_value(value):
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return _to_builtin_cfg_value(value.tolist())
    if isinstance(value, (list, tuple)):
        return [_to_builtin_cfg_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _to_builtin_cfg_value(item) for key, item in value.items()}
    return value


_ELEVATION_CFG_OPTIONS = {
    "p_elevation_min",
    "p_elevation_max",
    "t_elevation_min",
    "t_elevation_max",
    "bands_lower",
    "bands_upper",
}


def _round_cfg_floats(value, digits):
    """Round every float of a nested value."""
    if isinstance(value, float):
        return round(value, digits)
    if isinstance(value, list):
        return [_round_cfg_floats(item, digits) for item in value]
    if isinstance(value, dict):
        return {key: _round_cfg_floats(item, digits) for key, item in value.items()}
    return value


def _format_cfg_value(value, option=None):
    """Cfg text of a value: lists and dicts as JSON, elevation bands rounded to 2 decimals."""
    value = _to_builtin_cfg_value(value)
    if option and option.lower() in _ELEVATION_CFG_OPTIONS:
        value = _round_cfg_floats(value, 2)
    if isinstance(value, (list, dict)):
        return json.dumps(value)
    return str(value)


GMB_DEADBAND_RECORD = 'gmb_deadband.csv'


def _gmb_deadband_choice(self):
    """(k, GMB source key) of the source the observations were built from (observation manifest gmb_source)."""
    manifest = _observation_manifest(self) or {}
    source = calibration.gmb_source_key(manifest.get('gmb_source', ''))
    return calibration.gmb_deadband_sigma(source), source


def _write_gmb_deadband_record(self):
    """input/gmb_deadband.csv: err (1 sigma), k and deadband k x err of every calibrated GMB period."""
    observation_file = str(getattr(self, 'observation_file', '') or '').strip()
    windows = self.observation_sheetname_date
    if isinstance(windows, str):
        windows = ast.literal_eval(windows) if windows.strip() else {}
    if not observation_file:
        return
    path = os.path.join(os.path.abspath(self.out_folder), 'input', GMB_DEADBAND_RECORD)
    sigma, source = _gmb_deadband_choice(self)
    rows = calibration.gmb_deadband_rows(observation_file, windows, sigma) \
        if os.path.isfile(observation_file) and any(calibration._is_gmb_observation(n) for n in windows) else []
    if not rows:
        if os.path.isfile(path):
            os.remove(path)
        return
    for row in rows:
        row.update(gmb_source=source)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    pd.DataFrame(rows).to_csv(path, index=False, float_format='%.6g')
    print(f"GMB deadband {sigma:g} x err (GMB source {source or 'unrecorded'}) written to {path}")


def _observation_uncertainty_for_cfg(self):
    """[ObservationUncertainty] values of the PEST template from the preprocess cfg and the observations."""
    # Non-blank [ObservationUncertainty] values of the preprocess cfg (src/main.py)
    explicit_mapping = {
        str(key): value
        for key, value in self.observation_uncertainty.items()
        if str(value).strip()
    }

    observation_windows = ast.literal_eval(self.observation_sheetname_date)
    config_for_defaults = getattr(self, "config", None)
    if explicit_mapping:
        config_for_defaults = configparser.RawConfigParser()
        config_for_defaults["ObservationUncertainty"] = {
            str(key): _format_cfg_value(value)
            for key, value in explicit_mapping.items()
        }

    return calibration.build_observation_uncertainty_config_values(
        config_for_defaults,
        obs_file=self.observation_file,
        observation_sheetname_date=observation_windows,
        gmb_sigma=_gmb_deadband_choice(self)[0],
    )


# Line-based cfg editing that keeps key case and comments (configparser.write() would drop both)
_CFG_SECTION_RE = re.compile(r'^\s*\[([^\]]+)\]\s*$')
_CFG_OPTION_RE = re.compile(r'^([^\s#;=:\[][^=:]*?)\s*[=:]')


def _read_cfg_lines(path):
    with open(path, 'r', encoding='utf-8', newline='') as handle:
        text = handle.read()
    newline = '\r\n' if '\r\n' in text else '\n'
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith(('\n', '\r')):
        lines[-1] += newline
    return lines, newline


def _write_cfg_lines(path, lines):
    with open(path, 'w', encoding='utf-8', newline='') as handle:
        handle.write(''.join(lines))


def _cfg_section_bounds(lines, section):
    """Return (header_index, end_index) of a section, or None when absent."""
    start = None
    for index, line in enumerate(lines):
        match = _CFG_SECTION_RE.match(line)
        if not match:
            continue
        if start is not None:
            return start, index
        if match.group(1).strip() == section:
            start = index
    return (start, len(lines)) if start is not None else None


def _cfg_option_lines(option, value, newline):
    """Option lines; a multi-line value continues on indented lines."""
    first, *rest = str(value).split('\n')
    return ['{} = {}{}'.format(option, first, newline)] + [' {}{}'.format(line, newline) for line in rest]


def set_global_attr(globalfile, section, option, value):
    """Set one option in place, keeping key case, comments and ordering."""
    value = _format_cfg_value(value, option=option)
    lines, newline = _read_cfg_lines(globalfile)
    bounds = _cfg_section_bounds(lines, section)
    if bounds is None:
        raise configparser.NoSectionError(section)
    start, end = bounds
    for index in range(start + 1, end):
        match = _CFG_OPTION_RE.match(lines[index])
        if not match or match.group(1).strip().lower() != str(option).lower():
            continue
        stop = index + 1
        while stop < end and lines[stop][:1] in (' ', '\t') and lines[stop].strip():
            stop += 1
        lines[index:stop] = _cfg_option_lines(match.group(1).strip(), value, newline)
        _write_cfg_lines(globalfile, lines)
        return
    insert_at = end
    while insert_at > start + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1
    lines[insert_at:insert_at] = _cfg_option_lines(option, value, newline)
    _write_cfg_lines(globalfile, lines)


def replace_cfg_section(cfgfile, section, options):
    """Replace a whole section (moved to the end of the file), keeping all other lines."""
    lines, newline = _read_cfg_lines(cfgfile)
    bounds = _cfg_section_bounds(lines, section)
    if bounds is not None:
        del lines[bounds[0]:bounds[1]]
    while lines and not lines[-1].strip():
        lines.pop()
    block = [newline, '[{}]{}'.format(section, newline)]
    for key, value in options.items():
        block.extend(_cfg_option_lines(key, value, newline))
    _write_cfg_lines(cfgfile, lines + block)


def replace_str(infile, instr, outstr):
    """Replace instr by outstr in a file, keeping its line endings."""
    with open(infile, 'r', encoding='utf-8', newline='') as file:
        data = file.read()
    data = data.replace(instr, str(outstr))
    with open(infile, 'w', encoding='utf-8', newline='') as file:
        file.write(data)


def copy_files_containing(text, infolder, outfolder):
    """Copy the files of infolder whose name contains ``text``; returns the copied names."""
    if not os.path.exists(outfolder):
        os.makedirs(outfolder)
    copied = []
    for filename in sorted(os.listdir(infolder)):
        if text in filename:
            src_path = os.path.join(infolder, filename)
            if os.path.isfile(src_path):
                shutil.copy(src_path, os.path.join(outfolder, filename))
                copied.append(filename)
    return copied


def copy_folder(src_folder, dst_folder):
    """Replace dst_folder by a copy of src_folder."""
    try:
        if os.path.exists(dst_folder):
            shutil.rmtree(dst_folder)
        shutil.copytree(src_folder, dst_folder)
        print(f"Folder copied from '{src_folder}' to '{dst_folder}'")
    except Exception as e:
        raise RuntimeError(f"Failed to copy folder '{src_folder}' to '{dst_folder}': {e}") from e


def extract_list_pattern_from_csv(file_path, column_name, pattern_prefix, output_format):
    """output_format of every band number of the <pattern_prefix><n> rows, sorted, printed without quotes."""
    results = {}
    pattern = re.compile(rf'^{pattern_prefix}(\d+)$', re.IGNORECASE)

    class UnquotedList(list):
        def __str__(self):
            return '[' + ', '.join(self) + ']'

    try:
        with open(file_path, 'r', encoding='utf-8-sig') as csvfile:
            csv_reader = csv.DictReader(csvfile)
            if column_name not in csv_reader.fieldnames:
                raise ValueError(f"Column '{column_name}' not found in CSV file.")
            for row in csv_reader:
                match = pattern.match(row[column_name].strip())
                if match:
                    number = int(match.group(1))
                    results[number] = output_format.format(number)
        return UnquotedList([results[num] for num in sorted(results.keys())])

    except FileNotFoundError as exc:
        raise FileNotFoundError(
            f"Parameter CSV '{file_path}' not found while collecting {pattern_prefix} items."
        ) from exc
    except csv.Error as exc:
        raise ValueError(f"Cannot read parameter CSV '{file_path}': {exc}") from exc


def add_execute_permission(path):
    """Add execute permission to the .exe, .sh, .bat and .py files under path (not on Windows)."""
    if os.name == 'nt':
        return
    changed = 0
    for root, _, files in os.walk(path):
        for file in files:
            if file.lower().endswith(('.exe', '.sh', '.bat', '.py')):
                file_path = os.path.join(root, file)
                try:
                    current_mode = os.stat(file_path).st_mode
                    os.chmod(file_path, current_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
                    changed += 1
                except OSError as e:
                    print(f"Error processing {file_path}: {e}")
    print(f"Execute permission set on {changed} script(s) under {path}")

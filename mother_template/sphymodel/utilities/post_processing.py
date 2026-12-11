import re
import glob
import os
import json
import shutil
import ast
import platform
import numpy as np
import pandas as pd
from utilities import DTS_process, calibration, winter_recession, glacier_mass_balance
from utilities import calibration_names
from utilities.load_configure import safe_numeric_expression


# Files copied to Runmodel/calibration_simu_files/<Run_calibration>/<RunRecordRow>_<name> after a
# calibration model run with [Calibration] calibration_save_simu = compact (these files, the files of
# simufiles_to_compare and <RunRecordRow>_parameters.cfg) or full (also the lists below). Default no.
# Size per run: compact < 0.2 MB, full ~16 MB for 17 output years.
PEST_SIMULATION_SAVE_FILES = [
    'QAllDTS.csv',
    'WRDTS.csv',
    'simu_GMB_period.csv',
    'SCF_TSS_Monthly_without_glacier.csv',
]

# Extra files of the full set (calibration_save_simu = full).
PEST_SIMULATION_FULL_SAVE_FILES = [
    'climate.csv',
    'WBRDTS.csv',
    'RTotDTS.csv',
    'BTotDTS.csv',
    'GTotDTS.csv',
    'STotDTS.csv',
    'simu_Area.csv',
    'simu_GMB_reference_Area.csv',
    'simu_GMB.csv',
    'SCF_TSS_Monthly_with_glacier.csv',
    'SCF_TSS_Daily_with_glacier.csv',
    'SCF_TSS_Daily_without_glacier.csv',
    'glacier_mass_balance.nc',
]

PEST_SIMULATION_FULL_SAVE_FILE_PATTERNS = [
    'glacTable_*.csv',
    'glacMassBalance_*.csv',
    'simu_GMB_fixed*.csv',
    'simu_GMB_dynamic*.csv',
    'water_balance/water_balance_*.csv',
]

SAVE_SIMU_OPTION = 'calibration_save_simu'
SAVE_SIMU_LEVELS = ('no', 'compact', 'full')


def save_simu_level(config=None):
    """'no' (default), 'compact' or 'full': the per-run files a calibration run keeps (see above)."""
    if config is None:
        return 'no'
    value = str(config.get('Calibration', SAVE_SIMU_OPTION, fallback='no')).strip().lower() or 'no'
    if value not in SAVE_SIMU_LEVELS:
        raise ValueError('[Calibration] {} must be one of {}, got {!r}'.format(
            SAVE_SIMU_OPTION, ', '.join(SAVE_SIMU_LEVELS), value))
    return value


def _parse_simufiles_to_compare(raw_value):
    """simufiles_to_compare as a list of (simulation file, column) pairs."""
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


def _find_calibration_dir(output_path):
    """The calibration folder (Run_calibration or a copy) above an output path."""
    current = os.path.abspath(output_path)
    if os.path.isfile(current):
        current = os.path.dirname(current)

    previous = None
    while current and current != previous:
        folder_name = os.path.basename(current).lower()
        if (
            os.path.isfile(os.path.join(current, calibration_names.LAUNCHER_LINUX))
        ):
            return current
        if calibration_names.is_calibration_dir_name(folder_name):
            return current
        previous = current
        current = os.path.dirname(current)

    return None


def _get_pest_simulation_save_files(config, full=False):
    """(files, glob patterns) saved after a calibration run; see PEST_SIMULATION_SAVE_FILES."""
    files = list(PEST_SIMULATION_SAVE_FILES)
    patterns = []
    if full:
        files += [name for name in PEST_SIMULATION_FULL_SAVE_FILES if name not in files]
        patterns += [name for name in PEST_SIMULATION_FULL_SAVE_FILE_PATTERNS if name not in patterns]
    if config is None:
        return files, patterns

    try:
        simufiles_to_compare = _parse_simufiles_to_compare(
            config.get('Calibration', 'simufiles_to_compare')
        )
    except Exception as exc:
        print("Warning: could not read simufiles_to_compare for save list: {}".format(exc))
        return files, patterns

    for filename, _ in simufiles_to_compare:
        if filename not in files:
            files.append(filename)
    return files, patterns


def _save_pest_simulation_outputs(SPHY, run_record_row, config=None, full=False):
    calibration_dir = _find_calibration_dir(SPHY.outpath)
    if not calibration_dir:
        print(
            "Warning: could not find the calibration folder (Run_calibration) from output path; "
            "simulation files were not saved: {}".format(SPHY.outpath)
        )
        return

    runmodel_dir = os.path.dirname(calibration_dir)
    save_dir = os.path.join(
        runmodel_dir,
        calibration_names.SIMU_DIR,
        os.path.basename(calibration_dir),
    )
    os.makedirs(save_dir, exist_ok=True)

    # The configuration of the run, next to its outputs.
    if config is not None:
        with open(os.path.join(save_dir, '{}_parameters.cfg'.format(run_record_row)), 'w') as handle:
            config.write(handle)

    files, patterns = _get_pest_simulation_save_files(config, full)
    copied = 0
    missing = []
    for filename in files:
        source_file = os.path.join(SPHY.outpath, filename)
        if not os.path.isfile(source_file):
            missing.append(filename)
            continue

        saved_file = os.path.join(save_dir, '{}_{}'.format(run_record_row, filename))
        shutil.copy2(source_file, saved_file)
        copied += 1

    for file_pattern in patterns:
        source_pattern = os.path.join(SPHY.outpath, file_pattern)
        for source_file in sorted(glob.glob(source_pattern)):
            if not os.path.isfile(source_file):
                continue

            saved_file = os.path.join(
                save_dir,
                '{}_{}'.format(run_record_row, os.path.basename(source_file)),
            )
            shutil.copy2(source_file, saved_file)
            copied += 1

    if missing:
        # One line: a file that the model does not write (module off) is not an error.
        print("{} listed simulation file(s) not written by this run, skipped: {}".format(
            len(missing), ", ".join(missing)))
    print(
        "Saved {} simulation file(s) ({} set) for RunRecordRow {} to {}".format(
            copied,
            'full' if full else 'compact',
            run_record_row,
            save_dir,
        )
    )

def calibration_flag_value(config):
    """[Calibration] calibration_flag as 0 or 1 (1/0, yes/no, true/false, y/n, on/off; missing = 0)."""
    if config is None or not config.has_option('Calibration', 'calibration_flag'):
        return 0
    raw = str(config.get('Calibration', 'calibration_flag')).strip().lower()
    if raw in ('1', 'yes', 'y', 'true', 'on'):
        return 1
    if raw in ('0', 'no', 'n', 'false', 'off', ''):
        return 0
    raise ValueError("[Calibration] calibration_flag must be 1/0, yes/no or true/false, got {!r}".format(raw))


def _remove_if_exists(path):
    if os.path.isfile(path):
        os.remove(path)


def _is_tsproc_site_sample_file(path):
    """True for TSPROC site-sample files ("SITE dd/mm/yyyy hh:mm:ss value"), not PCRaster series."""
    with open(path, 'r', errors='replace') as handle:
        for line in handle:
            fields = line.split()
            if not fields:
                continue
            return (len(fields) == 4 and not fields[0].lstrip('+-').isdigit()
                    and len(fields[1].split('/')) == 3 and fields[2].count(':') == 2)
    return False


# Outputs of a previous run in the same output folder, removed when the model starts.
PREVIOUS_OUTPUT_PATTERNS = (
    '*DTS.csv', '*DTS_month.csv', '*DTS_year.csv', '*MTS.csv', '*YTS.csv', '*TSS.csv',
    'SCF_TSS_*.csv', 'simu_*.csv', 'glacMassBalance_*.csv', 'glacier_mass_balance.nc', 'glacier_mass_balance.nc.tmp',
    'glacTable_*.csv', 'choose_glacid_used.csv',
    '*_metadata.json', 'climate_maps_*.nc',
    'glacier_maps.nc', 'maps_*.nc', '*.map',
)
PREVIOUS_OUTPUT_FOLDERS = ('water_balance', 'climate_maps')


def remove_previous_outputs(outpath):
    """Delete the outputs of a previous run in outpath (PCRaster .tss too, but not the TSPROC files)."""
    if not os.path.isdir(outpath):
        return
    paths = set()
    for pattern in PREVIOUS_OUTPUT_PATTERNS:
        paths.update(glob.glob(os.path.join(outpath, pattern)))
    for path in glob.glob(os.path.join(outpath, '*.tss')):
        if not _is_tsproc_site_sample_file(path):
            paths.add(path)
    for path in sorted(paths):
        if os.path.isfile(path):
            os.remove(path)
    for name in PREVIOUS_OUTPUT_FOLDERS:
        path = os.path.join(outpath, name)
        if os.path.isdir(path):
            shutil.rmtree(path)


def tss_to_csv(SPHY):
    """Convert every PCRaster *.tss of this run to CSV (failures raise in calibration runs)."""
    files = [a for a in os.listdir(SPHY.outpath) if a.endswith('.tss')]
    failures = []
    for f in files:
        stem = os.path.splitext(f)[0]
        try:
            if _is_tsproc_site_sample_file(os.path.join(SPHY.outpath, f)):
                continue
            for suffix in ('.csv', '_month.csv', '_year.csv'):
                _remove_if_exists(os.path.join(SPHY.outpath, stem + suffix))
            DTS_process.convertTSS(SPHY.startdate, SPHY.outpath, f,
                                   output_start=SPHY.datetime.datetime(SPHY.outputStartYear, 1, 1))
        except Exception as exc:
            print('ERROR: failed to convert {} to csv: {}'.format(f, exc))
            failures.append('{} ({})'.format(f, exc))
    if failures and calibration_flag_value(getattr(SPHY, 'config', None)) == 1:
        raise RuntimeError('TSS to CSV conversion failed in a calibration run: ' + '; '.join(failures))



def _warn_missing_postprocess_file(path, action):
    print(
        "Warning: {} is missing; skip {}. This can happen when the run "
        "contains only spinup years or reporting is disabled.".format(path, action)
    )


def get_results_statistics(SPHY, config):
    # Winter runoff (WRDTS) and winter baseflow (WBRDTS); derived files of a previous run are removed first.
    for derived in ('WRDTS', 'WBRDTS'):
        for suffix in ('.csv', '_month.csv', '_year.csv'):
            _remove_if_exists(os.path.join(SPHY.outpath, derived + suffix))
    _remove_if_exists(os.path.join(SPHY.outpath, winter_recession.SIMULATION_FILE))
    winter_months = json.loads(config.get('STATISTIC', 'wintermonth'))
    for source, target, label in (('QAllDTS.csv', 'WRDTS.csv', 'winter runoff'),
                                  ('BTotDTS.csv', 'WBRDTS.csv', 'winter baseflow')):
        infile = os.path.join(SPHY.outpath, source)
        if os.path.isfile(infile):
            DTS_process.filter_df_by_months(infile, winter_months, outfile=os.path.join(SPHY.outpath, target))
        else:
            _warn_missing_postprocess_file(infile, label + ' filtering')

    # Aggregate runoff component DTS from daily to monthly/yearly (default: mean)
    runoff_component_files = [
        os.path.join(SPHY.outpath, 'QAllDTS.csv'),
        os.path.join(SPHY.outpath, 'RTotDTS.csv'),
        os.path.join(SPHY.outpath, 'STotDTS.csv'),
        os.path.join(SPHY.outpath, 'GTotDTS.csv'),
        os.path.join(SPHY.outpath, 'BTotDTS.csv'),
        os.path.join(SPHY.outpath, 'WRDTS.csv'),
        os.path.join(SPHY.outpath, 'WBRDTS.csv'),
        # Glacier ice-melt runoff only (GIceTot row of the reporting table); no warning when absent.
        os.path.join(SPHY.outpath, 'GIceTotDTS.csv'),
    ]
    optional_component_files = {'GIceTotDTS.csv'}
    for dts_file in runoff_component_files:
        if not os.path.isfile(dts_file):
            base_name = os.path.splitext(os.path.basename(dts_file))[0]
            _remove_if_exists(os.path.join(SPHY.outpath, f'{base_name}_month.csv'))
            _remove_if_exists(os.path.join(SPHY.outpath, f'{base_name}_year.csv'))
            if os.path.basename(dts_file) not in optional_component_files:
                print(f"Warning: File not found, skip aggregation: {dts_file}")
            continue

        base_name = os.path.splitext(os.path.basename(dts_file))[0]
        month_out = os.path.join(SPHY.outpath, f'{base_name}_month.csv')
        year_out = os.path.join(SPHY.outpath, f'{base_name}_year.csv')
        _remove_if_exists(month_out)
        _remove_if_exists(year_out)
        DTS_process.aggregate_dts_to_monthly_yearly(
            dts_file,
            agg='mean',
            outfile_month=month_out,
            outfile_year=year_out
        )
    
    try:
        glamass_statistic_flag = config.getint('STATISTIC', 'glamass_statistic_flag')
    except Exception:
        glamass_statistic_flag = 0

    # Glacier mass statistics. Remove the previous run's GMB/area outputs first so
    # they can never be compared with observations when this run writes none.
    for pattern in GMB_STATISTIC_OUTPUT_PATTERNS:
        for stale in glob.glob(os.path.join(SPHY.outpath, pattern)):
            _remove_if_exists(stale)
    calibrating_gmb = _calibrates_gmb(config)
    if glamass_statistic_flag == 1:
        choose_id_gla = os.path.join(SPHY.inpath, config.get('STATISTIC', 'choose_glacid_file'))
        if not os.path.isfile(choose_id_gla) or os.path.getsize(choose_id_gla) == 0:
            print(
                "Warning: No glacier ID file or an empty glacier ID file was found. "
                "Glacier mass statistics will not be output."
            )
            choose_glac_ids = []
        else:
            try:
                choose_glac_ids = list(pd.read_csv(choose_id_gla, header=None)[0])
            except pd.errors.EmptyDataError:
                print(
                    "Warning: Glacier ID file is empty. "
                    "Glacier mass statistics will not be output."
                )
                choose_glac_ids = []
        if not choose_glac_ids:
            if calibrating_gmb:
                raise RuntimeError(
                    "GMB is calibrated but no glacier IDs were found in {}; glacier mass "
                    "statistics cannot be computed.".format(choose_id_gla))
            print("Warning: No glacier IDs selected. Statistical results will not be output.")
        else:
            gla_ys = config.getint('TIMING', 'spinupyears') + config.getint('TIMING', 'startyear')
            gla_ye = config.getint('TIMING', 'endyear') 
            if gla_ys > gla_ye:
                print(
                    "Warning: skip glacier mass statistics because the simulation "
                    "has no post-spinup glacier-statistic year."
                )
            else:
                years = np.arange(gla_ys, gla_ye+1)
                table_pattern = _glacier_table_pattern(SPHY, config, years)
                missing_tables = [int(y) for y in years
                                  if not DTS_process.glacier_table_exists(SPHY.outpath, table_pattern, int(y))]
                if missing_tables and calibrating_gmb:
                    raise RuntimeError(
                        "GMB is calibrated but glacier table(s) {} are missing for year(s) {}.".format(
                            table_pattern, missing_tables))
                # Get mass data by glacier ID. Missing grid values are written as -999.
                result = DTS_process.get_glacier_mass_and_area(SPHY.outpath, years, choose_glac_ids, SPHY.outpath,
                                                               table_pattern=table_pattern)
                if result is None and calibrating_gmb:
                    raise RuntimeError("GMB is calibrated but no valid glacier table was available; "
                                       "simu_GMB_period.csv was not written.")
                if result is not None:
                    # Definitions of the simu_GMB*/simu_Area files (fixed = simu_GMB, dynamic, selection).
                    DTS_process.write_glacier_outputs_metadata(
                        SPHY.outpath, table_pattern, len(choose_glac_ids),
                        [column for column in result[0].columns if column != 'gla_id'])
                    write_gmb_annual_comparison(SPHY.inpath, SPHY.outpath)
    write_glacier_gmb(SPHY, config)


GMB_STATISTIC_OUTPUT_PATTERNS = (
    'simu_GMB.csv', 'simu_GMB_5y.csv', 'simu_GMB_10y.csv', 'simu_GMB_period.csv',
    'simu_Area.csv', 'simu_GMB_reference_Area.csv', 'simu_GMB_fixed*.csv', 'simu_GMB_dynamic*.csv',
    'glacier_outputs_metadata.json', 'simu_GMB_glaciers.csv', 'simu_GMB_glaciers_period.csv',
)
GLACIER_GMB_FILE = 'simu_GMB_glaciers.csv'
# Period means per glacier (column = RGI id, or GLAC_ID without one), compared with
# the gmb1.. groups of a user GMB table; labels as simu_GMB_period.csv.
GLACIER_GMB_PERIOD_FILE = 'simu_GMB_glaciers_period.csv'
RGI_RELATION_FILE = 'ID_Glacier_Relation_with_RGI.csv'
RGI_ID = re.compile(r'^RGI(\d+)-(\d+)\.(\d+)$', re.IGNORECASE)  # RGI 6.0: RGI60-13.14830
RGI7_ID = re.compile(r'^RGI2000-v7\.0-G-(\d+)-(\d+)$', re.IGNORECASE)  # RGI 7.0: RGI2000-v7.0-G-13-37208


def _is_rgi_id(token):
    return bool(RGI_ID.match(token) or RGI7_ID.match(token))


def _rgi_relation(SPHY):
    """(GLAC_ID -> RGI id, RGI key -> GLAC_ID) from input/ID_Glacier_Relation_with_RGI.csv.

    The RGI id is the RGIId column (RGI 6.0 or 7.0); without it the id is RGI60-<region>.<number>.
    Keys are ('rgi6' | 'rgi7', region, number), see _rgi_key."""
    path = os.path.join(SPHY.inpath, RGI_RELATION_FILE)
    if not os.path.isfile(path):
        return {}, {}
    table = pd.read_csv(path)
    ids = table['RGIId'] if 'RGIId' in table.columns else [None] * len(table)
    to_rgi, to_glac = {}, {}
    for glac_id, region, number, rgi in zip(table['ID_ROW'], table['O1region'], table['ID_RGI'], ids):
        rgi = str(rgi).strip() if isinstance(rgi, str) and rgi.strip() else 'RGI60-{:02d}.{:05d}'.format(
            int(region), int(number))
        to_rgi[int(glac_id)] = rgi
        key = _rgi_key(rgi)
        if key is not None:
            to_glac[key] = int(glac_id)
    return to_rgi, to_glac


def _rgi_key(token):
    """('rgi6' | 'rgi7', region, number) of an RGI id, None for another text."""
    match = RGI7_ID.match(token)
    if match:
        return ('rgi7', int(match.group(1)), int(match.group(2)))
    match = RGI_ID.match(token)
    if match:
        return ('rgi6', int(match.group(2)), int(match.group(3)))
    return None


def glacier_id_tokens(text, inpath):
    """Glacier ids of gmb_glacier_ids: a list ([110660, 'RGI60-13.14830']), ids separated by commas
    or spaces, or the name of a file in the input folder with one id per line (a header line is
    skipped)."""
    text = text.strip()
    path = os.path.join(inpath, text) if text else ''
    if text and os.path.isfile(path):
        with open(path, encoding='utf-8-sig') as handle:
            text = ','.join(line.split(',')[0] for line in handle)
    tokens = [t for t in re.split(r"[\s,;\[\]()'\"]+", text) if t]
    # A header line of an id file (e.g. GLAC_ID or RGIId) is not an id.
    if tokens and not tokens[0].lstrip('-').isdigit() and not _is_rgi_id(tokens[0]) and os.path.isfile(path):
        tokens = tokens[1:]
    return tokens


def write_glacier_gmb(SPHY, config):
    """simu_GMB_glaciers.csv: annual mass balance of the glaciers of [STATISTIC] gmb_glacier_ids (GLAC_ID or RGI id).

    gmb_mwe = volume change / inventory area, gmb_dynamic_mwe = volume change / area on 1 January [m w.e.].
    simu_GMB_glaciers_period.csv: mean gmb_mwe of every period "Y0-Y1" (years Y0 .. Y1-1), compared with gmb1..N.
    """
    text = config.get('STATISTIC', 'gmb_glacier_ids', fallback='') if config.has_section('STATISTIC') else ''
    tokens = glacier_id_tokens(text, SPHY.inpath)
    if not tokens:
        return
    to_rgi, to_glac = _rgi_relation(SPHY)
    wanted, unknown = [], []
    for token in tokens:
        key = _rgi_key(token)
        if key is not None:
            glac_id = to_glac.get(key)
            if glac_id is None:
                unknown.append(token)
            else:
                wanted.append(glac_id)
        elif token.lstrip('-').isdigit():
            wanted.append(int(token))
        else:
            unknown.append(token)
    first = config.getint('TIMING', 'startyear') + config.getint('TIMING', 'spinupyears')
    rows, found = [], set()
    for year in range(first, config.getint('TIMING', 'endyear') + 1):
        table = glacier_mass_balance.table(SPHY.outpath, year)
        if table is None:
            continue
        table = table[table['GLAC_ID'].isin(wanted)]
        for _, row in table.iterrows():
            glac_id = int(row['GLAC_ID'])
            found.add(glac_id)
            reference, start = row['Area_reference_entire_gla'], row['Area_start_entire_gla']
            rows.append({
                'year': year, 'GLAC_ID': glac_id, 'RGI_ID': to_rgi.get(glac_id, ''),
                'gmb_mwe': row['Volume_change_entire_gla'] / reference if reference > 0 else np.nan,
                'gmb_dynamic_mwe': row['Volume_change_entire_gla'] / start if start > 0 else np.nan,
                'volume_change_m3we': row['Volume_change_entire_gla'],
                'area_reference_m2': reference, 'area_start_m2': start, 'area_end_m2': row['Area_entire_gla'],
            })
    unknown += [str(g) for g in dict.fromkeys(wanted) if g not in found]
    if unknown and _calibrates_gmb(config) and any(_is_rgi_id(t) for t in tokens):
        raise RuntimeError('GMB of single glaciers is calibrated but {} have no simulated mass balance '
                           '(not in the glacier tables).'.format(', '.join(unknown)))
    if unknown:
        print('Warning: gmb_glacier_ids not found in the glacier tables (outside the basin or no '
              'calendar-year table glacMassBalance_<year>.csv / glacier_mass_balance.nc): {}'.format(', '.join(unknown)))
    if rows:
        frame = pd.DataFrame(rows).sort_values(['GLAC_ID', 'year'])
        first = frame[frame['year'] == frame['year'].min()]
        gone = first.loc[first['area_start_m2'] <= 0, 'RGI_ID'].replace('', np.nan).fillna(first['GLAC_ID'].astype(str))
        if len(gone):
            # Typically tiny glaciers that melt away during the spin-up: their simulated balance is 0 for
            # every output year, so an observed balance of them cannot be matched by any parameter set.
            print('Warning: gmb_glacier_ids without ice at the start of the outputs ({}; melted during the spin-up '
                  'or no glacier cells): their simulated mass balance is 0.'.format(', '.join(gone)))
        frame.to_csv(os.path.join(SPHY.outpath, GLACIER_GMB_FILE), index=False, float_format='%.6g')
        write_glacier_gmb_periods(frame, SPHY.outpath)


GMB_ANNUAL_OBSERVATION_FILE = 'gmb_annual_observation.csv'
GMB_ANNUAL_COMPARISON_FILE = 'gmb_annual_comparison.csv'
GMB_ANNUAL_BARANDUN_FILE = 'gmb_annual_barandun.csv'
BARANDUN_VALIDATION_COLUMNS = ('val_barandun_gmb_r', 'val_barandun_gmb_sd_ratio', 'val_barandun_gmb_mean_diff')


def barandun_observation_years(obs_path):
    """Years Y (period Y-(Y+1)) with a value in a gmb_annual_barandun.csv, sorted."""
    obs = pd.read_csv(obs_path, dtype={'period': str})
    obs = obs[obs['value'].notna()]
    return sorted({int(str(period)[:4]) for period in obs['period'] if str(period)[:4].isdigit()})


def _year_span_text(years):
    """'2010..2018' style text of sorted years (contiguous runs)."""
    runs = []
    for year in years:
        if runs and year == runs[-1][1] + 1:
            runs[-1][1] = year
        else:
            runs.append([year, year])
    return ', '.join('{}..{}'.format(a, b) if a != b else str(a) for a, b in runs) or 'none'


def barandun_validation_metrics(inpath, outpath, output_years=None):
    """(names, values) of the val_barandun_gmb_* columns; ([], []) without input/gmb_annual_barandun.csv.

    simu_GMB_period.csv against the annual basin GMB of Barandun et al. (2021) over their common years:
    Pearson r and SD ratio sim/obs (3 years or more) and mean sim - obs [m w.e. yr-1]. Reported only.
    output_years (first, last): no Barandun year inside them gives ([], []).
    """
    obs_path = os.path.join(inpath, GMB_ANNUAL_BARANDUN_FILE)
    if not os.path.isfile(obs_path):
        return [], []
    if output_years is not None:
        first, last = (int(year) for year in output_years)
        obs_years = barandun_observation_years(obs_path)
        if not any(first <= year <= last for year in obs_years):
            print('No val_barandun_gmb_* columns: no Barandun et al. (2021) validation year ({}) lies in the model '
                  'output years {}-{} (raise ye to include them).'.format(
                      _year_span_text(obs_years), first, last))
            return [], []
    values = [np.nan] * len(BARANDUN_VALIDATION_COLUMNS)
    sim_path = os.path.join(outpath, 'simu_GMB_period.csv')
    if os.path.isfile(sim_path):
        obs = pd.read_csv(obs_path, dtype={'period': str}).set_index('period')['value']
        sim = pd.read_csv(sim_path, dtype={'period': str}).set_index('period')['value']
        common = [period for period in obs.index if period in sim.index]
        o, s = obs.loc[common].to_numpy(dtype=float), sim.loc[common].to_numpy(dtype=float)
        if len(common):
            values[2] = float(np.mean(s - o))
        if len(common) >= 3 and np.std(o) > 0:
            values[1] = float(np.std(s, ddof=1) / np.std(o, ddof=1))
            values[0] = float(np.corrcoef(s, o)[0, 1]) if np.std(s) > 0 else np.nan
    print('Processed Barandun validation: ' + ', '.join(f'{n}={v:.4f}' for n, v in zip(BARANDUN_VALIDATION_COLUMNS, values)))
    return list(BARANDUN_VALIDATION_COLUMNS), values


def write_gmb_annual_comparison(inpath, outpath):
    """output/gmb_annual_comparison.csv: one-year Hugonnet rates against the simulated basin GMB.

    z = (sim - obs) / err (err 1 sigma); note marks rates shorter than 5 years.
    """
    obs_path = os.path.join(inpath, GMB_ANNUAL_OBSERVATION_FILE)
    sim_path = os.path.join(outpath, 'simu_GMB_period.csv')
    if not (os.path.isfile(obs_path) and os.path.isfile(sim_path)):
        return
    obs = pd.read_csv(obs_path, dtype={'period': str})
    sim = pd.read_csv(sim_path, dtype={'period': str}).set_index('period')['value']
    out = obs[obs['period'].isin(sim.index)].copy()
    if out.empty:
        return
    out.insert(0, 'year', [int(str(p)[:4]) for p in out['period']])
    out = out.rename(columns={'value': 'obs', 'err': 'obs_err'})
    out['sim'] = sim.reindex(out['period']).to_numpy(dtype=float)
    out['z'] = (out['sim'] - out['obs']) / out['obs_err'].where(out['obs_err'] > 0)
    columns = ['year', 'period', 'obs', 'obs_err', 'sim', 'z', 'note']
    out.reindex(columns=columns).to_csv(os.path.join(outpath, GMB_ANNUAL_COMPARISON_FILE), index=False,
                                        float_format='%.6g')


def write_glacier_gmb_periods(frame, outpath):
    """simu_GMB_glaciers_period.csv from the annual rows of simu_GMB_glaciers.csv."""
    frame = frame.assign(key=[rgi or str(g) for rgi, g in zip(frame['RGI_ID'], frame['GLAC_ID'])])
    annual = frame.pivot_table(index='year', columns='key', values='gmb_mwe', aggfunc='first')
    years = sorted(int(y) for y in annual.index)
    rows = []
    for start in years:
        for end in range(start + 1, years[-1] + 2):
            span = list(range(start, end))
            if not set(span) <= set(years):
                break
            means = annual.loc[span].mean(skipna=False)
            rows.append({'period': '{}-{}'.format(start, end), **means.to_dict()})
    pd.DataFrame(rows, columns=['period'] + list(annual.columns)).to_csv(
        os.path.join(outpath, GLACIER_GMB_PERIOD_FILE), index=False, float_format='%.6g')


def _calibrates_gmb(config):
    """True in calibration runs (calibration_flag = 1) that compare a GMB observation."""
    if calibration_flag_value(config) != 1 or not config.has_option('Calibration', 'observation_sheetname_date'):
        return False
    observations = ast.literal_eval(config.get('Calibration', 'observation_sheetname_date'))
    return any(str(name).strip().lower().startswith('gmb') for name in observations)


def _glacier_table_pattern(SPHY, config, years):
    """Glacier table pattern: calendar-year mass balance, else the tables of the annual update day.

    'glacMassBalance_{year}.csv' names the CSV and the NetCDF form (DTS_process.read_glacier_table).
    The calendar table of the first output year needs the state of the preceding 31 December,
    so a run without spin-up years uses the update-day tables for the whole series.
    """
    calendar_pattern = glacier_mass_balance.CSV_PATTERN
    try:
        day, month = [int(x) for x in config.get('GLACIER', 'GlacUpdate').split(',')[:2]]
        update = (month, day)
    except Exception:
        update = (9, 30)
    next_day = pd.Timestamp(year=2001, month=update[0], day=update[1]) + pd.Timedelta(days=1)
    update_pattern = 'glacTable_{year}' + next_day.strftime('%m%d') + '.csv'

    def missing_years(pattern):
        return [int(y) for y in years if not DTS_process.glacier_table_exists(SPHY.outpath, pattern, int(y))]

    calendar_missing = missing_years(calendar_pattern)
    if not calendar_missing:
        return calendar_pattern
    update_missing = missing_years(update_pattern)
    if len(calendar_missing) < len(years) and not update_missing:
        print("Warning: calendar-year glacier mass balance is missing for year(s) {} (the first output year "
              "needs one preceding spin-up year); using the hydrological-year tables {} instead, which are "
              "offset from the Hugonnet calendar periods. Add spin-up years to use the "
              "calendar-year balance.".format(calendar_missing, update_pattern))
        return update_pattern
    if len(calendar_missing) == len(years):
        print("Warning: no glacMassBalance_*.csv / glacier_mass_balance.nc found; using hydrological-year tables {} "
              "(offset from the Hugonnet calendar periods).".format(update_pattern))
        return update_pattern
    print("Warning: calendar-year glacier mass balance is missing for year(s) {}.".format(calendar_missing))
    return calendar_pattern


def _number_or_raw(value):
    try:
        return float(value)
    except Exception:
        try:
            return safe_numeric_expression(value)
        except Exception:
            return value


def _number_or_list_or_raw(value):
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("[") and text.endswith("]"):
            try:
                value = ast.literal_eval(text)
            except Exception:
                return value
        else:
            return _number_or_raw(value)

    if isinstance(value, (list, tuple)):
        parsed = []
        for item in value:
            parsed.append(_number_or_raw(item))
        return parsed
    return _number_or_raw(value)


def _scf_threshold_bounds_for_report(value):
    parsed = _number_or_list_or_raw(value)
    if isinstance(parsed, (list, tuple)) and len(parsed) == 2:
        try:
            low, high = sorted(float(item) for item in parsed)
        except Exception:
            return None
        if np.isfinite(low) and np.isfinite(high) and low != high:
            return low, high
    return None


def _literal_or_none(value):
    try:
        return ast.literal_eval(str(value))
    except Exception:
        return None


def _add_observation_weights_to_report(config, names, values):
    if not config.has_option('Calibration', 'observation_weight'):
        return
    if not config.has_option('Calibration', 'observation_sheetname_date'):
        return

    observation_sheetname_date = _literal_or_none(
        config.get('Calibration', 'observation_sheetname_date')
    )
    observation_weight = _literal_or_none(config.get('Calibration', 'observation_weight'))
    if not observation_sheetname_date or observation_weight is None:
        return

    if isinstance(observation_weight, dict):
        weight_items = observation_weight.items()
    else:
        try:
            weight_items = zip(observation_sheetname_date.keys(), observation_weight)
        except TypeError:
            return

    for obs_name, weight in weight_items:
        names.append(f"{obs_name}_weight")
        values.append(_number_or_raw(weight))


def _finite_pair_mask(observed, simulated):
    observed = np.asarray(observed, dtype=float)
    simulated = np.asarray(simulated, dtype=float)
    return np.isfinite(observed) & np.isfinite(simulated)


def _safe_nse(observed, simulated):
    mask = _finite_pair_mask(observed, simulated)
    observed = np.asarray(observed, dtype=float)[mask]
    simulated = np.asarray(simulated, dtype=float)[mask]
    if len(observed) == 0:
        return np.nan
    denominator = np.sum((observed - np.mean(observed)) ** 2)
    if denominator <= 0 or not np.isfinite(denominator):
        return np.nan
    numerator = np.sum((observed - simulated) ** 2)
    return 1 - (numerator / denominator)

def get_Model_tss_for_pest(SPHY, config):
    if calibration_flag_value(config) == 1:
        simufiles_to_compare = _parse_simufiles_to_compare(config.get('Calibration', 'simufiles_to_compare'))
        observation_sheetname_date = ast.literal_eval(config.get('Calibration', 'observation_sheetname_date'))
        input_folder = SPHY.outpath
        output_folder = SPHY.outpath
        obs_file = config.get('Calibration', 'observation_file')
        # rec<i> groups: simu_recession.csv (k_sim on the observed declining-day mask).
        winter_recession.write_simulated_recession(
            obs_file, observation_sheetname_date, simufiles_to_compare, output_folder)
        simu_tss_files = calibration.extract_and_save_simu_tss(
            simufiles_to_compare,
            observation_sheetname_date,
            input_folder,
            output_folder,
            obs_file=obs_file,
            remove_empty_obs=True,
        )
        obs_tss_files = calibration.extract_and_save_obs_tss(obs_file, observation_sheetname_date, output_folder)

        uncertainty_rules = calibration.build_observation_uncertainty_rules(
            config,
            obs_file,
            observation_sheetname_date,
        )
        if uncertainty_rules:
            adjusted_folder = os.path.join(SPHY.outpath, "uncertainty_adjusted_tss")
            simu_tss_files, uncertainty_summaries = calibration.apply_observation_uncertainty_to_simu_tss(
                obs_tss_files,
                simu_tss_files,
                uncertainty_rules,
                adjusted_folder,
            )
            for obs_name, info in uncertainty_summaries.items():
                print(
                    "Applied observation uncertainty to {obs}: rule={rule}, "
                    "zeroed={zeroed}/{count}, mean_tolerance={tol:.6g}".format(
                        obs=obs_name,
                        rule=info.get("matched_key", ""),
                        zeroed=info.get("zeroed_count", 0),
                        count=info.get("count", 0),
                        tol=info.get("mean_tolerance", 0.0),
                    )
                )
        calibration.generate_tsprocmodel(obs_tss_files, simu_tss_files, observation_sheetname_date, os.path.join(SPHY.outpath, 'tsprocmodel.dat'))
        
        tsprocexe = resolve_tsproc_executable(SPHY.outpath)
        tsproc_dat = os.path.join(SPHY.outpath, 'tsprocmodel.dat')
        tscontrol_path = SPHY.outpath
        # TSPROC merges the series into SIMU.OUT.
        DTS_process.TSS_merge(tsprocexe, tsproc_dat, tscontrol_path)
        DTS_process.move_leading_space(os.path.join(SPHY.outpath, 'SIMU.OUT'))

def resolve_tsproc_executable(run_folder):
    """Choose the bundled TSPROC executable for the current platform."""
    if os.name == 'nt':
        candidates = ('tsproc_windows64.exe', 'tsproc_windows32.exe')
    elif platform.system().lower() == 'darwin':
        candidates = ('tsproc_mac', 'tsproc', 'tsproc_linux')
    else:
        candidates = ('tsproc_linux', 'tsproc', 'tsproc_mac')

    for name in candidates:
        path = os.path.join(run_folder, name)
        if os.path.isfile(path):
            return path

    raise FileNotFoundError(
        "No TSPROC executable found in {} for this platform. Tried: {}".format(
            run_folder,
            ", ".join(candidates),
        )
    )


# Parameter columns of the calibration run report: (cfg option, section, getter[, conversion]).
REPORT_PARAMETERS = [
    ('RootFieldFrac', 'SOIL_CAL', 'getfloat'),
    ('RootSatFrac', 'SOIL_CAL', 'getfloat'),
    ('RootDryFrac', 'SOIL_CAL', 'getfloat'),
    ('RootWiltFrac', 'SOIL_CAL', 'getfloat'),
    ('RootKsatFrac', 'SOIL_CAL', 'getfloat'),
    ('SubSatFrac', 'SOIL_CAL', 'getfloat'),
    ('SubFieldFrac', 'SOIL_CAL', 'getfloat'),
    ('SubKsatFrac', 'SOIL_CAL', 'getfloat'),
    ('RootDepthFlat', 'SOILPARS', 'get'),
    ('SubDepthFlat', 'SOILPARS', 'get'),
    ('CapRiseMax', 'SOILPARS', 'get'),
    ('GwDepth', 'GROUNDW_PARS', 'get'),
    ('deltaGw', 'GROUNDW_PARS', 'get'),
    ('BaseThresh1', 'GROUNDW_PARS', 'get'),
    ('alphaGw1', 'GROUNDW_PARS', 'get'),
    ('alphaGw2', 'GROUNDW_PARS', 'get'),
    ('SplitGW', 'GROUNDW_PARS', 'get'),
    ('YieldGw', 'GROUNDW_PARS', 'get'),
    ('GwRecharge', 'GROUNDW_INIT', 'getfloat'),
    ('Base1R', 'GROUNDW_INIT', 'getfloat'),
    ('Gw1', 'GROUNDW_INIT', 'getfloat'),
    ('Base2R', 'GROUNDW_INIT', 'getfloat'),
    ('Gw2', 'GROUNDW_INIT', 'getfloat'),
    ('RootWater', 'SOIL_INIT', 'getfloat'),
    ('SubWater', 'SOIL_INIT', 'getfloat'),
    ('CapRise', 'SOIL_INIT', 'getfloat'),
    ('RootDrain', 'SOIL_INIT', 'getfloat'),
    ('DDFG', 'GLACIER', 'get', _number_or_raw),
    ('DDFDG', 'GLACIER', 'get', _number_or_raw),
    ('GlacF', 'GLACIER', 'get'),
    ('Tcrit', 'SNOW', 'getfloat'),
    ('TRain', 'SNOW', 'getfloat'),
    ('SnowSC', 'SNOW', 'getfloat'),
    ('DDFS', 'SNOW', 'getfloat'),
    ('MeltTemperature', 'SNOW', 'get'),
    ('CFR', 'SNOW', 'get', _number_or_raw),
    ('kx', 'ROUTING', 'get'),
    ('snow_threshold_min', 'STATISTIC', 'get', _number_or_list_or_raw),
]


def _config_sequence_or_map(value):
    """Values of a band option: a JSON list, or one map name (',band1' suffix dropped)."""
    raw = str(value).strip()
    if raw.lower().endswith(',band1'):
        raw = raw[:-6].strip()
    try:
        parsed = json.loads(raw)
    except Exception:
        return [raw]
    if isinstance(parsed, list):
        return parsed
    return [parsed]


def get_all_parameters(config):
    """(names, values) of the parameter, weight and remark columns of the calibration run report."""
    names = []
    values = []
    for param_info in REPORT_PARAMETERS:
        param_name, section, getter = param_info[:3]
        try:
            value = getattr(config, getter)(section, param_name)
        except Exception:
            value = config.get(section, param_name) if config.has_option(section, param_name) else ''
        if len(param_info) > 3:
            value = param_info[3](value)
        names.append(param_name)
        values.append(value)
        if param_name == 'snow_threshold_min':
            threshold_bounds = _scf_threshold_bounds_for_report(value)
            if threshold_bounds is not None:
                names.extend(['snow_threshold_min_low', 'snow_threshold_min_high'])
                values.extend(threshold_bounds)

    # Band options: PF<i>, GPCF<i>, PG<i> and T<i>.
    bands = [('PF', config.get('CLIMATE', 'precnetcdfinput')),
             ('GPCF', config.get('CLIMATE', 'glacier_precnetcdfinput')
              if config.has_option('CLIMATE', 'glacier_precnetcdfinput') else None),
             ('PG', config.get('PGRADIENT', 'gradients')),
             ('T', config.get('CLIMATE', 'tempnetcdfinput'))]
    for prefix, raw in bands:
        if raw is None:
            continue
        for i, factor in enumerate(_config_sequence_or_map(raw), 1):
            names.append(f'{prefix}{i}')
            values.append(factor)

    if config.has_option('TGRADIENT', 'tlapse'):
        try:
            tlapse = config.getfloat('TGRADIENT', 'tlapse')
        except Exception:
            tlapse = config.get('TGRADIENT', 'tlapse')
        names.append('TLAPSE')
        values.append(tlapse)

    # [Calibration] report_parameter_columns: only the columns of the adjustable parameters.
    wanted = (ast.literal_eval(config.get('Calibration', 'report_parameter_columns'))
              if config.has_option('Calibration', 'report_parameter_columns') else None)
    if wanted:
        keep = [i for i, name in enumerate(names) if name in set(wanted)]
        names, values = [names[i] for i in keep], [values[i] for i in keep]
    _add_observation_weights_to_report(config, names, values)
    
    comment = config.get('Calibration', 'comment')
    if comment == 'default':
        # outputdir normally ends with a separator; take the last non-empty part.
        comment = config.get('DIRS', 'outputdir').rstrip('/\\').replace('\\', '/').split('/')[-1]
    names.append('Remark')
    values.append(comment)
    return names, values


def _is_runoff_observation(obs_name):
    """Total (R1/TR1) or winter (WR1/WBR1) runoff group, also spelled TR_<station>: NSE and relative bias."""
    name = str(obs_name).strip()
    if calibration._is_total_runoff_observation(name) or calibration._is_winter_runoff_observation(name):
        return True
    lowered = name.lower()
    return lowered.startswith(('tr_', 'wr_', 'wbr_', 'tr-', 'wr-', 'wbr-'))


def _recession_standard_error(observation_file, obs_name):
    """se column of the rec<i> sheet (standard error of k_obs), NaN when missing."""
    frame = calibration._read_observation_sheet(observation_file, obs_name)
    frame.columns = [str(c).strip().lower() for c in frame.columns]
    if 'se' not in frame.columns or frame.empty:
        return np.nan
    return float(pd.to_numeric(frame['se'], errors='coerce').iloc[0])


def _observation_metric_columns(SPHY, observation_file, pairs, uncertainty_rules, prefix=''):
    """(names, values) of the metric columns of the observation groups ``pairs``
    [(obs_name, date_range, simufile, column)]; ``prefix`` 'val_' for the validation windows."""
    names, values = [], []
    for obs_name, date_range, simufile, returncolname in pairs:
        # Extract observation data (sheet order, empty values dropped)
        obs_df = calibration.extract_obs_frame(observation_file, obs_name, date_range, keep_nan=False)
        is_period = calibration._is_period_selector(date_range)
            
        # Extract simulation data at exactly the observation dates / period labels
        simufile = os.path.join(SPHY.outpath, simufile)
        simu_df = calibration.extract_simu_data(
            simufile,
            list(date_range) if is_period else pd.DatetimeIndex(pd.to_datetime(obs_df['date'])),
            returncolname,
            selector_kind='period' if is_period else 'explicit',
            include_period=is_period,
            target_precision_override=obs_df.attrs.get('temporal_precision'),
        )
        # Pair by date or period label (the sheet may be unsorted); observation order kept for the GMB err list.
        paired = calibration.pair_observations_with_simulations(
            obs_df, simu_df, 'period' if is_period else 'date', obs_name)
        obsvalue = paired['obs'].values
        simvalue = paired['sim'].values
        adjusted_simvalue, uncertainty_info = calibration.apply_observation_uncertainty(
            obs_name,
            simvalue,
            obsvalue,
            uncertainty_rules,
        )
        metric_simvalue = adjusted_simvalue if uncertainty_info.get("applied") else simvalue
            
        # Total and winter runoff: NSE and relative volume bias
        if _is_runoff_observation(obs_name):
            nse = nash_sutcliffe(obsvalue, metric_simvalue)
            bias = DTS_process.calculate_error(metric_simvalue, obsvalue, method='relative')
            if uncertainty_info.get("applied"):
                raw_nse = nash_sutcliffe(obsvalue, simvalue)
                raw_bias = DTS_process.calculate_error(simvalue, obsvalue, method='relative')
                names = names + [f"{obs_name}_raw_NSE", f"{obs_name}_NSE", f"{obs_name}_raw_Bias", f"{obs_name}_Bias"]
                values = values + [raw_nse, nse, raw_bias, bias]
                print(
                    f"Processed {obs_name}: raw_NSE={raw_nse:.4f}, NSE={nse:.4f}, "
                    f"raw_Bias={raw_bias:.4f}, Bias={bias:.4f}"
                )
            else:
                names = names + [f"{obs_name}_NSE", f"{obs_name}_Bias"]
                values = values + [nse, bias]
                print(f"Processed {prefix}{obs_name}: NSE={nse:.4f}, Bias={bias:.4f}")
            # Seasonal volume bias of total runoff (diagnostic only, not in the objective).
            if calibration._is_total_runoff_observation(obs_name) and 'date' in paired.columns:
                season_names, season_values = _seasonal_runoff_bias(obs_name, paired['date'], simvalue, obsvalue)
                names = names + season_names
                values = values + season_values
            
        # Mean winter recession coefficient k (1/day): bias = k_sim - k_obs and
        # z = bias / sigma with the sigma of the PEST weight, max(se, floor x k_obs).
        elif winter_recession.is_recession_observation(obs_name):
            rec_bias = float(simvalue[0] - obsvalue[0])
            rec_se = _recession_standard_error(observation_file, obs_name)
            rec_sigma = max(rec_se if rec_se and np.isfinite(rec_se) else 0.0,
                            calibration.RECESSION_SE_FLOOR_FRACTION * abs(float(obsvalue[0])))
            rec_z = rec_bias / rec_sigma if rec_sigma > 0 else np.nan
            names = names + [f"{obs_name}_bias", f"{obs_name}_z"]
            values = values + [rec_bias, rec_z]
            print(f"Processed {prefix}{obs_name}: k_obs={obsvalue[0]:.6g}, k_sim={simvalue[0]:.6g} 1/d, "
                  f"bias={rec_bias:.6g}, z={rec_z:.3f}")

        # Glacier mass balance (GMB) and snow cover fraction (SCF): bias and MAE
        elif 'gmb' in obs_name.lower() or 'scf' in obs_name.lower():
            # raw = sim - obs, adjusted = the deadband residual PEST sees. *_bias: signed mean (> 0 the
            # model overestimates); *_mae: mean absolute error, used by Smart Tune and the run screening.
            raw_bias = DTS_process.signed_mean_error(simvalue, obsvalue)
            adjusted_bias = DTS_process.signed_mean_error(metric_simvalue, obsvalue)
            raw_mae = DTS_process.mean_absolute_error(simvalue, obsvalue)
            adjusted_mae = DTS_process.mean_absolute_error(metric_simvalue, obsvalue)
            scf_context_names = []
            scf_context_values = []
            if 'scf' in obs_name.lower() and uncertainty_info.get("label"):
                scf_context_names.append(f"{obs_name}_obs_uncertainty")
                scf_context_values.append(uncertainty_info.get("label"))
            if 'gmb' in obs_name.lower():
                # Mean deadband of the periods, m w.e. yr^-1; 0 when a period has none (own table with
                # a blank err): that period fits no set exactly, so the group only ranks.
                scf_context_names.append(f"{obs_name}_obs_uncertainty")
                scf_context_values.append(float(uncertainty_info.get("mean_tolerance", 0.0))
                                          if uncertainty_info.get("min_tolerance", 0.0) > 0 else 0.0)
            if 'scf' in obs_name.lower() and 'date' in paired.columns:
                # Spring (April-June) signed mean error before the deadband, percentage points.
                spring = pd.to_datetime(paired['date']).dt.month.isin(SCF_SPRING_MONTHS).to_numpy()
                scf_context_names.append(f"{obs_name}_AMJ_bias")
                scf_context_values.append(
                    DTS_process.signed_mean_error(simvalue[spring], obsvalue[spring]) if spring.any() else np.nan)
            names = names + [
                f"{obs_name}_raw_bias",
                f"{obs_name}_adjusted_bias",
                f"{obs_name}_raw_mae",
                f"{obs_name}_adjusted_mae",
            ] + scf_context_names
            values = values + [raw_bias, adjusted_bias, raw_mae, adjusted_mae] + scf_context_values
            print(
                f"Processed {obs_name}: raw_bias={raw_bias:.4f}, adjusted_bias={adjusted_bias:.4f}, "
                f"raw_mae={raw_mae:.4f}, adjusted_mae={adjusted_mae:.4f}"
            )
            
        # Other groups: relative bias
        else:
            bias = DTS_process.calculate_error(metric_simvalue, obsvalue, method='relative')
            if uncertainty_info.get("applied"):
                raw_bias = DTS_process.calculate_error(simvalue, obsvalue, method='relative')
                names = names + [f"{obs_name}_raw_Bias", f"{obs_name}_Bias"]
                values = values + [raw_bias, bias]
                print(f"Processed {prefix}{obs_name}: raw_Bias={raw_bias:.4f}, Bias={bias:.4f}")
            else:
                names = names + [f"{obs_name}_Bias"]
                values = values + [bias]
                print(f"Processed {prefix}{obs_name}: Bias={bias:.4f}")
    return [prefix + name for name in names], values


# Prefix of the validation metric columns of the calibration run report.
VALIDATION_PREFIX = 'val_'


def write_pest_statistics(SPHY,config):
    if calibration_flag_value(config) == 1:
        simu_out_file = os.path.join(SPHY.outpath, 'SIMU.OUT')
        if not os.path.isfile(simu_out_file):
            raise RuntimeError(
                "SIMU.OUT is missing before NSE reporting. "
                "Run get_Model_tss_for_pest() before write_pest_statistics() "
                "so PEST reads the current run output."
            )
        DTS_process.describe_file_for_log(simu_out_file, "SIMU.OUT seen before NSE reporting")

        names, values = get_all_parameters(config)
        observation_sheetname_date =  ast.literal_eval(config.get('Calibration', 'observation_sheetname_date'))
        simufiles_to_compare = _parse_simufiles_to_compare(config.get('Calibration', 'simufiles_to_compare'))
        observation_file = config.get('Calibration', 'observation_file')
        calculate_components_period = json.loads(config.get('Calibration', 'calculate_components_period'))
        report_file = config.get('Calibration', 'report_file') 
        uncertainty_rules = calibration.build_observation_uncertainty_rules(
            config,
            observation_file,
            observation_sheetname_date,
        )
        # Observation groups and simulation files are listed in the same order; the
        # pairing is checked by name (TR<->QAll, WR<->WRDTS, gmb<->GMB, scf<->SCF).
        pairs = calibration.pair_observations_with_simufiles(observation_sheetname_date, simufiles_to_compare)
        metric_names, metric_values = _observation_metric_columns(SPHY, observation_file, pairs, uncertainty_rules)
        names, values = names + metric_names, values + metric_values
        # Validation windows ([Calibration] validation_sheetname_date): val_<metric> columns, reported only.
        validation_windows = (ast.literal_eval(config.get('Calibration', 'validation_sheetname_date'))
                              if config.has_option('Calibration', 'validation_sheetname_date') else {}) or {}
        if validation_windows:
            simufile_of = {obs: (simufile, column) for obs, _, simufile, column in pairs}
            validation_pairs = [(obs, dates) + simufile_of[obs] for obs, dates in validation_windows.items()
                                if obs in simufile_of]
            # Validation GMB periods get k x their own err (k of the GMB source).
            validation_rules = calibration.build_observation_uncertainty_rules(
                calibration.config_without_gmb_deadband_lists(config), observation_file,
                {obs: dates for obs, dates, _, _ in validation_pairs},
                gmb_sigma=calibration.config_gmb_deadband_sigma(config))
            metric_names, metric_values = _observation_metric_columns(
                SPHY, observation_file, validation_pairs, validation_rules, prefix=VALIDATION_PREFIX)
            names, values = names + metric_names, values + metric_values
        # Barandun et al. (2021) annual basin GMB (when the basin has Barandun glaciers): validation only.
        metric_names, metric_values = barandun_validation_metrics(
            SPHY.inpath, SPHY.outpath,
            output_years=(config.getint('TIMING', 'startyear') + config.getint('TIMING', 'spinupyears'),
                          config.getint('TIMING', 'endyear')))
        names, values = names + metric_names, values + metric_values
        # Mean shares of the runoff components per station column.
        totalfile = os.path.join(SPHY.outpath , 'QAllDTS.csv')
        rainfile = os.path.join(SPHY.outpath , 'RTotDTS.csv')
        snowfile = os.path.join(SPHY.outpath , 'STotDTS.csv')
        glafile = os.path.join(SPHY.outpath , 'GTotDTS.csv')
        basefile = os.path.join(SPHY.outpath , 'BTotDTS.csv')
        icefile = os.path.join(SPHY.outpath , 'GIceTotDTS.csv')
        record_ys = calculate_components_period[0]
        record_ye = calculate_components_period[1]
        component_files = [totalfile, rainfile, snowfile, glafile, basefile]
        missing_component_files = [path for path in component_files if not os.path.isfile(path)]
        if missing_component_files:
            print(
                "Warning: skip runoff component contribution because file(s) are missing: {}".format(
                    ", ".join(missing_component_files)
                )
            )
        else:
            total_df = pd.read_csv(totalfile)

            value_columns = [col for col in total_df.columns if col.startswith('value')]

            for value_col in value_columns:
                suffix = value_col.replace('value', '')
                components_contribution = DTS_process.get_mean_contribution(
                    totalfile, rainfile, snowfile, glafile, basefile, 
                    record_ys, record_ye, value_col
                )
                names.extend([f'rainc{suffix}', f'snowc{suffix}', f'glac{suffix}', f'basec{suffix}'])
                values.extend(components_contribution)
                # Glacier ice-melt runoff only (part of glac: without glacier snowmelt and rain on glacier).
                names.append(f'icec{suffix}')
                values.append(DTS_process.get_mean_share(icefile, totalfile, record_ys, record_ye, value_col)
                              if os.path.isfile(icefile) else np.nan)

        run_record_row = DTS_process.append_named_row_to_csv(
            names,
            values,
            report_file,
            row_number_field='RunRecordRow',
        )
        write_report_column_definitions(report_file, names)
        level = save_simu_level(config)
        if level != 'no':
            _save_pest_simulation_outputs(SPHY, run_record_row, config, full=level == 'full')


# Seasons of the total-runoff volume bias columns <obs>_<season>_Bias (diagnostic only).
RUNOFF_SEASONS = (('DJF', (12, 1, 2)), ('MAM', (3, 4, 5)), ('JJA', (6, 7, 8)), ('SON', (9, 10, 11)))
# Months of the SCF spring bias column <obs>_AMJ_bias.
SCF_SPRING_MONTHS = (4, 5, 6)


def _seasonal_runoff_bias(obs_name, dates, simvalue, obsvalue):
    """Relative volume bias (%) of each season, 100 * (sum(sim) - sum(obs)) / sum(obs)."""
    months = pd.to_datetime(dates).dt.month.to_numpy()
    names, values = [], []
    for season, season_months in RUNOFF_SEASONS:
        selected = np.isin(months, season_months) & np.isfinite(simvalue) & np.isfinite(obsvalue)
        value = np.nan
        if selected.any() and np.sum(obsvalue[selected]) != 0:
            value = DTS_process.calculate_error(simvalue[selected], obsvalue[selected], method='relative')
        names.append(f"{obs_name}_{season}_Bias")
        values.append(value)
    return names, values


def write_report_column_definitions(report_file, columns):
    """calibration_run_report_columns.json next to the report (report column, cfg option, PEST name).

    Rewritten only when its content changes; a failure only prints a warning (agents share the folder).
    """
    from utilities import parameter_aliases
    path = os.path.join(os.path.dirname(os.path.abspath(report_file)), parameter_aliases.REPORT_COLUMNS_FILE)
    try:
        text = json.dumps(parameter_aliases.report_column_definitions(columns), indent=2) + '\n'
        if os.path.isfile(path):
            with open(path, 'r', encoding='utf-8') as handle:
                if handle.read() == text:
                    return path
        temporary = '{}.{}.tmp'.format(path, os.getpid())
        with open(temporary, 'w', encoding='utf-8') as handle:
            handle.write(text)
        os.replace(temporary, path)
    except Exception as exc:
        print('Warning: {} was not written: {}'.format(path, exc))
    return path

def nash_sutcliffe(observed, simulated):
    """Nash-Sutcliffe efficiency of the pairs without NaN (Nash and Sutcliffe, 1970)."""
    if isinstance(observed, (list, pd.Series)):
        observed = np.array(observed)
    if isinstance(simulated, (list, pd.Series)):
        simulated = np.array(simulated)
    if len(observed) != len(simulated):
        raise ValueError("Observed and simulated arrays must have the same length")
    mask = ~(np.isnan(observed) | np.isnan(simulated))
    observed = observed[mask]
    simulated = simulated[mask]
    
    return _safe_nse(observed, simulated)

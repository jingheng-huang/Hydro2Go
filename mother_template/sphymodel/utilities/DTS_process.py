"""Model time series (TSS to CSV, aggregation), glacier statistics, TSPROC and report files."""
import csv, shutil, os, hashlib
import json
import sys
from contextlib import contextmanager
from datetime import datetime as dt
from datetime import timedelta
import pandas as pd
import numpy as np

try:
    import fcntl
except ImportError:
    fcntl = None

try:
    import msvcrt
except ImportError:
    msvcrt = None

def convertTSS(date, outputPath, fileName, output_start=None):
    """PCRaster TSS (with or without header) -> CSV year, month, day, value<i>; timestep 1 is date.

    The input is validated completely before the CSV is written; the TSS is kept on any failure.
    """
    source = os.path.join(outputPath, fileName)
    with open(source, 'r') as handle:
        lines = [line.strip() for line in handle if line.strip()]
    if not lines:
        raise ValueError('Empty TSS: ' + source)
    expected = None
    if lines[0].lower().startswith('timeseries'):
        if len(lines) < 2:
            raise ValueError('Incomplete TSS header: ' + source)
        expected = int(lines[1])
        if expected < 2 or len(lines) <= 2 + expected:
            raise ValueError('Invalid or empty TSS header: ' + source)
        lines = lines[2 + expected:]
    records = []
    previous = 0
    for line in lines:
        fields = line.split()
        if expected is None:
            expected = len(fields)
        if expected < 2 or len(fields) != expected:
            raise ValueError('Inconsistent TSS columns: ' + source)
        step = int(fields[0])
        if step <= previous:
            raise ValueError('TSS timesteps must be positive and increasing: ' + source)
        values = [float(value) for value in fields[1:]]
        previous = step
        # PCRaster missing value 1e31: unsampled timesteps are dropped, a single missing column is NaN.
        values = [float('nan') if abs(value) >= 1e30 else value for value in values]
        if all(value != value for value in values):
            continue
        stamp = date + timedelta(days=step - 1)
        if output_start is not None and stamp < output_start:
            continue  # spin-up years are not model output
        records.append([stamp.year, stamp.month, stamp.day] + values)
    columns = ['year', 'month', 'day'] + ['value{}'.format(i) for i in range(1, expected)]
    df = pd.DataFrame(records, columns=columns)
    target = os.path.join(outputPath, os.path.splitext(fileName)[0] + '.csv')
    temporary = target + '.tmp'
    try:
        df.to_csv(temporary, index=False)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    os.remove(source)
    return df


import warnings


def _glacier_mass_balance():
    try:
        from utilities import glacier_mass_balance
    except ModuleNotFoundError as exc:
        if exc.name != 'utilities':
            raise
        from mother_template.sphymodel.utilities import glacier_mass_balance
    return glacier_mass_balance


def read_glacier_table(path, table_pattern, year):
    """Glacier table of a year in the output folder path (DataFrame), None when missing.

    glacMassBalance_{year}.csv is also read from glacier_mass_balance.nc (glacier_mass_balance_format = netcdf).
    """
    module = _glacier_mass_balance()
    if table_pattern == module.CSV_PATTERN:
        return module.table(path, year)
    filename = os.path.join(path, table_pattern.format(year=year))
    return pd.read_csv(filename) if os.path.isfile(filename) else None


def glacier_table_exists(path, table_pattern, year):
    """True when read_glacier_table finds the table of year."""
    module = _glacier_mass_balance()
    if table_pattern == module.CSV_PATTERN:
        return module.has_year(path, year)
    return os.path.isfile(os.path.join(path, table_pattern.format(year=year)))


def get_glacier_mass_and_area(path, years, ids, outpath, table_pattern='glacTable_{year}1001.csv'):
    """Annual and period glacier mass balance of the selected glaciers (simu_GMB*.csv, simu_Area.csv).

    table_pattern names the per-year table: the calendar-year glacMassBalance_{year}.csv
    (also read from glacier_mass_balance.nc, see read_glacier_table) or the table
    glacTable_{year}MMDD.csv written after the annual glacier update.
    """
    mass_df = pd.DataFrame()
    area_df = pd.DataFrame()
    geometric_area = {}
    dynamic_values = {}
    total_ids = len(ids)

    for year in years:
        filename = os.path.join(path, table_pattern.format(year=year))
        glac_table = read_glacier_table(path, table_pattern, year)
        if glac_table is None:
            warnings.warn(f"Glacier table not found for year {year}; skipping glacier mass statistics file: {filename}")
            continue
        required_columns = {'GLAC_ID', 'Mass_entire_gla', 'Area_entire_gla', 'Volume_change_entire_gla',
                            'Area_reference_entire_gla', 'Area_start_entire_gla'}
        missing_columns = required_columns.difference(glac_table.columns)
        if missing_columns:
            warnings.warn(
                "Glacier table for year {} is missing required column(s): {}. Skipping {}".format(
                    year, ", ".join(sorted(missing_columns)), filename
                )
            )
            continue

        result_df = glac_table.drop_duplicates('GLAC_ID').copy()
        geometric_area[str(year)] = result_df.loc[result_df['GLAC_ID'].isin(ids), 'Area_entire_gla'].sum(min_count=1)
        # Fixed inventory reference area: annual values sum exactly to the period
        # volume change / (number of years * reference area).
        area = pd.to_numeric(result_df['Area_reference_entire_gla'], errors='coerce')
        volume = pd.to_numeric(result_df['Volume_change_entire_gla'], errors='coerce')
        if (~np.isfinite(area) | (area < 0) | ~np.isfinite(volume)).any():
            raise ValueError('Invalid glacier reference area or volume change')
        start_area = pd.to_numeric(result_df['Area_start_entire_gla'], errors='coerce')
        if (~np.isfinite(start_area) | (start_area < 0)).any():
            raise ValueError('Invalid annual start glacier area')
        selected = result_df['GLAC_ID'].isin(ids)
        denominator = start_area[selected].sum()
        dynamic_values[str(year)] = (volume[selected].sum() / denominator
                                     if denominator > 0 else np.nan)
        result_df['Mass_entire_gla'] = volume.divide(area.where(area > 0))
        result_df['Area_entire_gla'] = area

        # Check for missing IDs in ids and only warn with summary counts.
        present = set(result_df['GLAC_ID'].tolist())   # the same membership as `in` on the values array
        missing_ids = [id_ for id_ in ids if id_ not in present]
        if missing_ids:
            missing_pct = (len(missing_ids) / total_ids * 100) if total_ids > 0 else 0
            warnings.warn(
                f"Warning: {missing_pct:.2f}% ({len(missing_ids)}/{total_ids}) of choose_glacier_id "
                f"are not found in GlacTable for year {year}. "
                f"These are likely small boundary glaciers and usually have limited impact on basin-scale results."
            )

        # Check for -999 values in Mass_entire_gla and issue severe warning
        if result_df['Mass_entire_gla'].isin([-999, -9.999]).any():
            affected_ids = result_df.loc[result_df['Mass_entire_gla'].isin([-999, -9.999]), 'GLAC_ID'].tolist()
            warnings.warn(
                f"Severe Warning:  {affected_ids} GlacTable contains -999 values in Mass_entire_gla, indicating invalid or erroneous data!",)
                
        result_df = result_df[result_df['GLAC_ID'].isin(ids)]
        temp_mass = result_df.set_index('GLAC_ID')['Mass_entire_gla'].rename(str(year))
        temp_area = result_df.set_index('GLAC_ID')['Area_entire_gla'].rename(str(year))
        mass_df = pd.concat([mass_df, temp_mass], axis=1) if not mass_df.empty else temp_mass.to_frame()
        area_df = pd.concat([area_df, temp_area], axis=1) if not area_df.empty else temp_area.to_frame()
    
    if mass_df.empty or area_df.empty:
        warnings.warn("No glacier mass/area statistics were written because no valid glacier table was available.")
        return
    
    # gla_id as the last column
    mass_df = mass_df.reset_index().rename(columns={'GLAC_ID': 'gla_id'})
    area_df = area_df.reset_index().rename(columns={'GLAC_ID': 'gla_id'})
    available_years = [str(year) for year in years if str(year) in mass_df.columns and str(year) in area_df.columns]
    if not available_years:
        warnings.warn("No requested glacier statistic years were available after reading glacier tables.")
        return
    columns = available_years + ['gla_id']
    mass_df = mass_df[columns]
    area_df = area_df[columns]

    year_columns = available_years
    mass_choose = mass_df[year_columns].apply(pd.to_numeric, errors='coerce')
    area_choose = area_df[year_columns].apply(pd.to_numeric, errors='coerce')

    valid = mass_choose.notna() & area_choose.notna() & (area_choose > 0)
    # Missing years or glaciers must not change the fixed denominator.
    if area_choose.isna().any().any() or not np.allclose(
            area_choose.to_numpy(), area_choose.iloc[:, 0].to_numpy()[:, None]):
        raise ValueError('Reference glacier area or glacier coverage changed between years')
    weighted_mass_sum = (mass_choose.where(valid) * area_choose.where(valid)).sum(axis=0, skipna=True)
    simu_total_area = area_choose.where(valid).sum(axis=0, skipna=True)
    simu_mean_gmb = weighted_mass_sum.divide(simu_total_area.where(simu_total_area > 0))

    # Convert mean results to DataFrame (year-value format)
    mean_df_gmb = pd.DataFrame({
        "year": simu_mean_gmb.index,
        "value": simu_mean_gmb.values
    })
    mean_df_area = pd.DataFrame({
        "year": simu_total_area.index,
        "value": simu_total_area.values
    })

    # Save mean results
    mean_df_gmb.to_csv(os.path.join(outpath, 'simu_GMB.csv'), index=False, header=True)
    mean_df_area.to_csv(os.path.join(outpath, 'simu_GMB_reference_Area.csv'), index=False)
    pd.DataFrame({'year': list(geometric_area), 'value': list(geometric_area.values())}).to_csv(
        os.path.join(outpath, 'simu_Area.csv'), index=False)

    # Period means from simu_GMB. A label Y0-Y1 is the mean of the annual balances
    # Y0 .. Y1-1 (end year exclusive), e.g. 2000-2005 uses years 2000-2004. With the
    # calendar-year tables (glacMassBalance_{year}.csv) these are the Hugonnet periods;
    # the update-day tables (glacTable_*) are shifted by about 3 months. No density conversion.
    gmb_year_df = mean_df_gmb.copy()
    gmb_year_df['year'] = pd.to_numeric(gmb_year_df['year'], errors='coerce').astype('Int64')
    gmb_year_df = gmb_year_df.dropna(subset=['year']).copy()
    gmb_year_df['year'] = gmb_year_df['year'].astype(int)

    max_end_year = 2030

    def build_period_df(step_years):
        period_rows = []
        for start_year in range(2000, max_end_year, step_years):
            end_year = start_year + step_years
            if end_year > max_end_year:
                continue
            required_years = list(range(start_year, end_year))
            period_label = f"{start_year}-{end_year}"
            period_values = gmb_year_df[gmb_year_df['year'].isin(required_years)][['year', 'value']]

            # Only write this period when all required years are available
            if set(required_years).issubset(set(period_values['year'].tolist())):
                period_rows.append({
                    'period': period_label,
                    'value': period_values['value'].mean(skipna=False)
                })

        return pd.DataFrame(period_rows, columns=['period', 'value'])

    def build_all_period_df():
        period_rows = []
        available_years = sorted(gmb_year_df['year'].dropna().astype(int).unique().tolist())
        available_year_set = set(available_years)
        if not available_years:
            return pd.DataFrame(period_rows, columns=['period', 'value'])
        first_year = int(available_years[0])
        last_exclusive_year = int(available_years[-1]) + 1
        for start_year in range(first_year, last_exclusive_year):
            for end_year in range(start_year + 1, last_exclusive_year + 1):
                required_years = list(range(start_year, end_year))
                if not set(required_years).issubset(available_year_set):
                    continue
                period_values = gmb_year_df[gmb_year_df['year'].isin(required_years)][['year', 'value']]
                period_rows.append({
                    'period': f"{start_year}-{end_year}",
                    'value': period_values['value'].mean(skipna=False)
                })
        return pd.DataFrame(period_rows, columns=['period', 'value'])

    period_df_5y = build_period_df(5)
    period_df_10y = build_period_df(10)
    period_df_all = build_all_period_df()
    period_df_5y.to_csv(os.path.join(outpath, 'simu_GMB_5y.csv'), index=False, header=True)
    period_df_10y.to_csv(os.path.join(outpath, 'simu_GMB_10y.csv'), index=False, header=True)
    period_df_all.to_csv(os.path.join(outpath, 'simu_GMB_period.csv'), index=False, header=True)

    # simu_GMB_fixed*: the same files under the explicit fixed-area name.
    mean_df_gmb.to_csv(os.path.join(outpath, 'simu_GMB_fixed.csv'), index=False)
    for suffix, frame in [('5y', period_df_5y), ('10y', period_df_10y), ('period', period_df_all)]:
        frame.to_csv(os.path.join(outpath, f'simu_GMB_fixed_{suffix}.csv'), index=False)
    # Dynamic periods are arithmetic means of annual specific balances,
    # each using that year's start area; never divide by the final area.
    gmb_year_df = pd.DataFrame({'year': [int(y) for y in dynamic_values],
                               'value': list(dynamic_values.values())})
    gmb_year_df.to_csv(os.path.join(outpath, 'simu_GMB_dynamic.csv'), index=False)
    for suffix, frame in [('5y', build_period_df(5)), ('10y', build_period_df(10)),
                          ('period', build_all_period_df())]:
        frame.to_csv(os.path.join(outpath, f'simu_GMB_dynamic_{suffix}.csv'), index=False)

    return mass_df, area_df


GLACIER_OUTPUTS_METADATA_FILE = 'glacier_outputs_metadata.json'


def glacier_outputs_metadata(table_pattern, selected_glaciers, years):
    """Definitions of the simu_GMB*.csv and simu_Area.csv files."""
    suffixes = ('', '_5y', '_10y', '_period')
    period_rule = ('a label Y0-Y1 is the arithmetic mean of the annual values Y0 .. Y1-1 (end year exclusive); '
                   'a period is written only when every year is available')
    files = {
        'simu_GMB.csv': 'annual specific mass balance of the selected glaciers, m w.e. per year: sum of the '
                        'volume changes (m3 w.e.) divided by the summed fixed reference area',
        'simu_GMB_5y.csv': 'fixed 5-year periods from 2000 (2000-2005, 2005-2010, ...); ' + period_rule,
        'simu_GMB_10y.csv': 'fixed 10-year periods from 2000; ' + period_rule,
        'simu_GMB_period.csv': 'every start-end combination of the output years (the file PEST compares with '
                               'the GMB observation); ' + period_rule,
    }
    metadata = {
        'selected_glaciers': 'the glaciers listed in [STATISTIC] choose_glacid_file '
                             '(input/choose_gla(row)_id_Hugonnet.csv: glaciers with a Hugonnet et al. (2021) '
                             'observation), not every glacier of the model',
        'selected_glacier_count': int(selected_glaciers),
        'years': [int(y) for y in years],
        'annual_table': table_pattern,
        'unit': 'm w.e. per year (no ice-density conversion is applied); areas in m2',
    }
    files.update({
        'simu_GMB_fixed{}.csv'.format(s): 'identical copy of simu_GMB{}.csv (same bytes); kept under the '
                                          'explicit "fixed" name for existing readers'.format(s)
        for s in suffixes})
    files.update({
        'simu_GMB_dynamic.csv': 'annual volume change divided by the glacier area at the start of that year '
                                '(Area_start_entire_gla), so the denominator shrinks as glaciers retreat',
        'simu_GMB_dynamic_5y.csv': 'as simu_GMB_5y.csv from the dynamic annual values',
        'simu_GMB_dynamic_10y.csv': 'as simu_GMB_10y.csv from the dynamic annual values',
        'simu_GMB_dynamic_period.csv': 'as simu_GMB_period.csv from the dynamic annual values',
        'simu_GMB_reference_Area.csv': 'summed fixed reference area (m2) of the selected glaciers: the inventory '
                                       'area at the model start (Area_reference_entire_gla), the same every year',
        'simu_Area.csv': 'geometric glacier area (m2) at the end of each year (Area_entire_gla), summed over the '
                         'SELECTED glaciers only (Hugonnet-selected, see selected_glaciers); not the glacier '
                         'area of the whole basin (that is glacier.final_area_km2 in run_summary.json)',
    })
    metadata['duplicates'] = {'simu_GMB_fixed{}.csv'.format(s): 'simu_GMB{}.csv'.format(s) for s in suffixes}
    metadata['definitions'] = {
        'fixed': 'fixed-area (reference-surface) balance: volume change / inventory area at the model start; '
                 'annual values add up exactly to the period volume change / (years * reference area). '
                 'This is the definition calibration uses (simu_GMB*.csv = simu_GMB_fixed*.csv).',
        'dynamic': 'conventional balance over the evolving glacier: each year uses the area at the start of '
                   'that year; period values are arithmetic means of the annual values, never divided by '
                   'the final area.',
    }
    metadata['files'] = files
    return metadata


def write_glacier_outputs_metadata(outpath, table_pattern, selected_glaciers, years):
    """Write output/glacier_outputs_metadata.json (called by post_processing after get_glacier_mass_and_area)."""
    path = os.path.join(outpath, GLACIER_OUTPUTS_METADATA_FILE)
    try:
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump(glacier_outputs_metadata(table_pattern, selected_glaciers, years), handle, indent=2)
    except OSError as exc:
        print('Warning: {} was not written: {}'.format(path, exc))
    return path

def intersect_and_return_single_column(A_path, B_path, output_path, column_to_return, merge_columns=None):
    """Write column_to_return of the B rows matching the A rows (merge_columns, default all common columns); A must be a subset of B."""
    # Read the CSV files into DataFrames
    df_A = pd.read_csv(A_path)
    df_B = pd.read_csv(B_path)
    
    # If merge columns not specified, use all common columns
    if merge_columns is None:
        merge_columns = list(df_A.columns.intersection(df_B.columns))

    def _resolve_columns_case_insensitive(df, columns, df_name):
        col_map = {c.lower(): c for c in df.columns}
        resolved = []
        for col in columns:
            real_col = col_map.get(str(col).lower())
            if real_col is None:
                raise KeyError(f"Column '{col}' not found in {df_name}. Available columns: {list(df.columns)}")
            resolved.append(real_col)
        return resolved

    merge_columns_A = _resolve_columns_case_insensitive(df_A, merge_columns, "A")
    merge_columns_B = _resolve_columns_case_insensitive(df_B, merge_columns, "B")
    column_to_return_B = _resolve_columns_case_insensitive(df_B, [column_to_return], "B")[0]

    # Convert matching columns to the same type (integer)
    for col_A, col_B in zip(merge_columns_A, merge_columns_B):
        df_A[col_A] = df_A[col_A].astype(float).astype(int)
        df_B[col_B] = df_B[col_B].astype(float).astype(int)


    
    # Create tuples of matching columns for comparison
    A_keys = set(map(tuple, df_A[merge_columns_A].values))
    B_keys = set(map(tuple, df_B[merge_columns_B].values))
    
    # Check if A is subset of B
    unmatched = A_keys - B_keys
    if unmatched:
        print("\nRecords in A not found in B:")
        unmatched_df = df_A[df_A[merge_columns_A].apply(tuple, axis=1).isin(unmatched)]
        print(unmatched_df[merge_columns_A])
        raise ValueError(f"{len(unmatched)} records in A were not found in B")
    
    # If we get here, A is a subset of B, so perform the merge
    merge_pairs = {col_B: col_A for col_A, col_B in zip(merge_columns_A, merge_columns_B)}
    df_B_renamed = df_B.rename(columns=merge_pairs)
    df_result = pd.merge(df_A, df_B_renamed, on=merge_columns_A, how='inner')
    result_column = merge_pairs.get(column_to_return_B, column_to_return_B)
    result_series = df_result[result_column]
    result_series.to_csv(output_path, index=False, header=False)
    print(f"Successfully saved {len(result_series)} records to {output_path}")


def _normalize_glacier_id(value):
    if pd.isna(value):
        return None
    text = str(value).strip()
    if text == "":
        return None
    try:
        num = float(text)
        if num.is_integer():
            return str(int(num))
        return str(num)
    except Exception:
        return text

def update_glacier_id(glacier_id_csv, model_glacier_csv):
    # Read the first CSV file (single column, no header)
    glacier_ids = pd.read_csv(glacier_id_csv, header=None, names=['ID'])
    
    # Read the second CSV file and extract glacier unique-id column
    model_glaciers = pd.read_csv(model_glacier_csv)
    id_column = None
    for candidate in ['ID_ROW', 'GLAC_ID']:
        if candidate in model_glaciers.columns:
            id_column = candidate
            break
    if id_column is None:
        raise ValueError("Neither ID_ROW nor GLAC_ID column found in model_glacier_csv")
    glacier_ids['ID_norm'] = glacier_ids['ID'].apply(_normalize_glacier_id)
    model_glaciers['ID_norm'] = model_glaciers[id_column].apply(_normalize_glacier_id)
    glac_id_set = set(model_glaciers['ID_norm'].dropna())
    
    # Find IDs from glacier_ids that are not in GLAC_ID
    missing_ids = glacier_ids[~glacier_ids['ID_norm'].isin(glac_id_set)]['ID'].tolist()
    
    # Issue warnings for missing IDs
    if missing_ids:
        warnings.warn(f"The following IDs were not found in {id_column}: {missing_ids}")
    
    # Filter glacier_ids to keep only those present in GLAC_ID
    updated_ids = glacier_ids[glacier_ids['ID_norm'].isin(glac_id_set)][['ID']]
    
    # Overwrite the original glacier_id_csv file
    updated_ids.to_csv(glacier_id_csv, header=False, index=False)
    
    return updated_ids  



# Merge PEST time-series files into one SIMU.OUT file.
import subprocess

def _short_file_digest(file_path):
    digest = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()[:16]


def describe_file_for_log(file_path, label=None):
    stat_info = os.stat(file_path)
    modified = dt.fromtimestamp(stat_info.st_mtime).isoformat(timespec="seconds")
    digest = _short_file_digest(file_path)
    name = label or os.path.basename(file_path)
    print(
        "{}: path={}, size={} bytes, mtime={}, sha256={}".format(
            name,
            os.path.abspath(file_path),
            stat_info.st_size,
            modified,
            digest,
        )
    )
    return {
        "path": os.path.abspath(file_path),
        "size": stat_info.st_size,
        "mtime": modified,
        "sha256": digest,
    }


def TSS_merge(tsproc, control_file, control_path):
    # the SIMU.OUT must be saved in the control_path, usually in the same path with tsproc
    tsproc_arg = os.path.abspath(tsproc)
    control_arg = os.path.basename(control_file)
    if os.path.dirname(os.path.abspath(control_file)) != os.path.abspath(control_path):
        control_arg = control_file
    simu_out = os.path.join(control_path, 'SIMU.OUT')
    if os.path.exists(simu_out):
        os.remove(simu_out)
        print("Removed stale SIMU.OUT before TSPROC: {}".format(os.path.abspath(simu_out)))
    command = [tsproc_arg, control_arg, 'junkrecord.txt']
    env = os.environ.copy()
    # Direct Python runs do not execute the shell launcher's conda library setup.
    if sys.platform == 'darwin':
        library_dir = os.path.join(sys.prefix, 'lib')
        if os.path.isfile(os.path.join(library_dir, 'libgfortran.5.dylib')):
            previous = env.get('DYLD_LIBRARY_PATH', '')
            env['DYLD_LIBRARY_PATH'] = library_dir + (os.pathsep + previous if previous else '')
    completed = subprocess.run(
        command,
        cwd=control_path,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if completed.stdout:
        print(completed.stdout, end='' if completed.stdout.endswith('\n') else '\n')

    if completed.returncode != 0 or not os.path.isfile(simu_out):
        raise RuntimeError(
            "TSPROC failed to create SIMU.OUT in {}. Return code: {}. "
            "Command: {}".format(control_path, completed.returncode, " ".join(command))
        )
    if os.path.getsize(simu_out) == 0:
        raise RuntimeError(
            "TSPROC created an empty SIMU.OUT in {}. Command: {}".format(
                control_path,
                " ".join(command),
            )
        )
    describe_file_for_log(simu_out, "Fresh SIMU.OUT from TSPROC")
    # move leading space 
    print('---------Tsproc job done------')

def is_number_tryexcept(s):
    """ Returns True is string is a number. """
    try:
        float(s)
        return True
    except ValueError:
        return False

def move_leading_space(file):

    with open(file, "r") as f:
        lines = f.readlines()
    stripped = ""
    with open(file, 'w') as df:
        for line in lines:
            stripped = line.strip()
            if is_number_tryexcept(stripped):
                stripped =  "{:.20f}".format(float(stripped))
            df.write(stripped)
            df.write('\n')
    describe_file_for_log(file, "SIMU.OUT after leading-space cleanup")
    return stripped


def cut_year(df, ys, ye, yearcol):
    """Rows of df with ys <= year <= ye (yearcol: column name or index)."""
    # Ensure yearcol is a column name
    if isinstance(yearcol, int):
        yearcol = df.columns[yearcol]

    # Convert year column to integer if it's not already
    if df[yearcol].dtype != 'int64':
        df[yearcol] = pd.to_numeric(df[yearcol], errors='coerce').astype('Int64')

    # Filter the dataframe
    df = df[((df[yearcol] >= ys) & (df[yearcol] <= ye))].reset_index(drop=True)

    return df

def filter_df_by_months(file_path, months, outfile=None):
    """Rows of a daily CSV in the given calendar months, sorted; written to outfile when given."""
    # Read the CSV file
    df = pd.read_csv(file_path)
    # drop CSV index columns ('Unnamed: 0')
    df = df.loc[:, ~df.columns.astype(str).str.startswith('Unnamed:')]
    
    # Filter the DataFrame to include only the specified months
    filtered_df = df[df['month'].isin(months)]
    
    # Sort the filtered dataframe by year and month
    filtered_df = filtered_df.sort_values(['year', 'month'])
    
    # Save to file if outfile is specified
    if outfile:
        filtered_df.to_csv(outfile, index=False)
        print(f"Filtered data saved to {outfile}")
    
    return filtered_df


def aggregate_dts_to_monthly_yearly(file_path, agg='mean', outfile_month=None, outfile_year=None):
    """Monthly and yearly aggregates (mean, sum, max, min or median) of a daily CSV with year, month, value<i>."""
    valid_aggs = {'mean', 'sum', 'max', 'min', 'median'}
    if agg not in valid_aggs:
        raise ValueError(f"Unsupported agg '{agg}'. Choose from {sorted(valid_aggs)}")

    df = pd.read_csv(file_path)
    # drop CSV index columns ('Unnamed: 0')
    df = df.loc[:, ~df.columns.astype(str).str.startswith('Unnamed:')]
    if 'year' not in df.columns or 'month' not in df.columns:
        raise ValueError(f"{file_path} must contain 'year' and 'month' columns")

    value_columns = [c for c in df.columns if c.startswith('value')]
    if not value_columns:
        raise ValueError(f"{file_path} must contain at least one value column, e.g. 'value1'")

    grouped_month = df.groupby(['year', 'month'])[value_columns]
    grouped_year = df.groupby(['year'])[value_columns]

    monthly_df = getattr(grouped_month, agg)().reset_index()
    yearly_df = getattr(grouped_year, agg)().reset_index()

    # Keep stable column order and avoid writing row index
    monthly_df = monthly_df[['year', 'month'] + value_columns]
    yearly_df = yearly_df[['year'] + value_columns]

    if outfile_month:
        monthly_df.to_csv(outfile_month, index=False)
    if outfile_year:
        yearly_df.to_csv(outfile_year, index=False)

    return monthly_df, yearly_df


def get_mean_runoff_components(file, ys, ye, simu_value_col):
    simu_df = pd.read_csv(file)
    simu_df = cut_year(simu_df, ys, ye, 'year')
    mean = simu_df[simu_value_col].mean()
    return(round(float(mean),5))

def get_mean_share(componentfile, totalfile, ys, ye, simu_value_col):
    """Mean of one runoff component over years ys..ye as a share of the mean total runoff."""
    tot = get_mean_runoff_components(totalfile, ys, ye, simu_value_col)
    part = get_mean_runoff_components(componentfile, ys, ye, simu_value_col)
    return round(float(part / tot), 2)

def get_mean_contribution(totalfile, rainfile, snowfile, glafile, basefile, ys, ye,simu_value_col ):
    # get mean
    tot =  get_mean_runoff_components(totalfile, ys, ye, simu_value_col)
    rain =  get_mean_runoff_components(rainfile, ys, ye, simu_value_col)
    snow =  get_mean_runoff_components(snowfile, ys, ye, simu_value_col)
    gla =  get_mean_runoff_components(glafile, ys, ye, simu_value_col)
    base =  get_mean_runoff_components(basefile, ys, ye, simu_value_col)
    rainc = float(rain/tot); snowc = float(snow/tot); glac = float(gla/tot); basec = float(base/tot)
    return [round(rainc,2), round(snowc,2), round(glac,2), round(basec,2)]

def write_list_to_csv(value, outfile, header=None):
    
    # Check if the file exists
    file_exists = os.path.exists(outfile)

    with open(outfile, 'at') as f:
        # Write the header if specified and the file is new
        if header and not file_exists:
            print(*header, sep=',', file=f)
        
        # Write the row data
        print(*value, sep=',', file=f)


@contextmanager
def _locked_report_file(outfile):
    lockfile = str(outfile) + ".lock"
    lock_dir = os.path.dirname(lockfile)
    if lock_dir:
        os.makedirs(lock_dir, exist_ok=True)

    with open(lockfile, "a") as lock:
        lock.seek(0)
        if fcntl is not None:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        elif msvcrt is not None:
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            raise RuntimeError("A file-locking module is required to lock the shared PEST report file.")

        try:
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
            elif msvcrt is not None:
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


REPORT_INDEX_SUFFIX = ".index.json"
REPORT_INDEX_VERSION = 1


def _report_file_state(outfile):
    """(size, mtime_ns, inode) of the report file, or None."""
    try:
        st = os.stat(outfile)
    except OSError:
        return None
    return [st.st_size, st.st_mtime_ns, st.st_ino]


def _read_report_index(outfile):
    """(row count, fieldnames) of the report from its index file when the index describes the report as it
    is now (same size, modification time and inode as after the last append), else None."""
    try:
        with open(outfile + REPORT_INDEX_SUFFIX, "r", encoding="utf-8") as f:
            index = json.load(f)
        if index.get("version") != REPORT_INDEX_VERSION or index.get("state") != _report_file_state(outfile):
            return None
        rows, fieldnames = int(index["rows"]), [str(name) for name in index["fieldnames"]]
        return (rows, fieldnames) if fieldnames else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _write_report_index(outfile, rows, fieldnames):
    """The index of the report after an append (written under the report lock; never fails the run)."""
    path = outfile + REPORT_INDEX_SUFFIX
    try:
        temporary = "{}.{}.tmp".format(path, os.getpid())
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump({"version": REPORT_INDEX_VERSION, "state": _report_file_state(outfile), "rows": rows,
                       "fieldnames": list(fieldnames)}, f)
        os.replace(temporary, path)
    except OSError:
        try:
            os.remove(path)
        except OSError:
            pass


def _read_report(outfile):
    """(fieldnames, rows) of the report (csv.DictReader)."""
    if os.path.exists(outfile) and os.path.getsize(outfile) > 0:
        with open(outfile, "r", newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            return reader.fieldnames or [], list(reader)
    return [], []


def append_named_row_to_csv(names, values, outfile, row_number_field=None):
    """Append one row to the shared report under its lock; returns its row number.

    Row count and column layout come from <report>.index.json when it matches the file (size, mtime, inode),
    otherwise the report is read.
    """
    if len(names) != len(values):
        raise ValueError(
            "CSV report column/value mismatch: {} columns but {} values".format(
                len(names),
                len(values),
            )
        )

    fieldnames = [str(name) for name in names]
    base_row = {name: value for name, value in zip(fieldnames, values)}
    outfile = str(outfile)

    with _locked_report_file(outfile):
        existing_rows = None
        index = _read_report_index(outfile)
        if index is not None:
            row_count, existing_fieldnames = index
        else:
            existing_fieldnames, existing_rows = _read_report(outfile)
            row_count = len(existing_rows)

        row_number = row_count + 1
        row = dict(base_row)
        current_fieldnames = list(fieldnames)

        if row_number_field:
            row_number_field = str(row_number_field)
            row[row_number_field] = row_number
            if row_number_field not in current_fieldnames:
                current_fieldnames.insert(0, row_number_field)

        if not existing_fieldnames:
            with open(outfile, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=current_fieldnames)
                writer.writeheader()
                writer.writerow(row)
            _write_report_index(outfile, row_number, current_fieldnames)
            return row_number

        added_fieldnames = [
            name for name in current_fieldnames if name not in existing_fieldnames
        ]
        if row_number_field and row_number_field in added_fieldnames:
            merged_fieldnames = [row_number_field] + [
                name for name in existing_fieldnames if name != row_number_field
            ] + [
                name
                for name in added_fieldnames
                if name != row_number_field
            ]
        else:
            merged_fieldnames = existing_fieldnames + added_fieldnames

        if added_fieldnames:
            if existing_rows is None:
                _fieldnames, existing_rows = _read_report(outfile)
            for existing_row in existing_rows:
                extra_values = existing_row.pop(None, [])
                for name, value in zip(added_fieldnames, extra_values):
                    existing_row[name] = value
                for name in added_fieldnames:
                    existing_row.setdefault(name, "")

            with open(outfile, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=merged_fieldnames, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(existing_rows)

            print(
                "Updated report header with new column(s): {}".format(
                    ", ".join(added_fieldnames)
                )
            )

        with open(outfile, "a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=merged_fieldnames, extrasaction="ignore")
            writer.writerow(row)
        _write_report_index(outfile, row_number, merged_fieldnames)

        return row_number


def remove_file_or_directory(path):
    """Delete a file or folder; returns a message (never raises)."""
    if not os.path.exists(path):
        return f"Path does not exist: {path}"

    try:
        if os.path.isfile(path) or os.path.islink(path):
            os.remove(path)
            return f"File removed: {path}"
        elif os.path.isdir(path):
            shutil.rmtree(path)
            return f"Directory removed: {path}"
        else:
            return f"Unknown path type: {path}"
    except Exception as e:
        return f"Failed to remove: {path}. Error: {e}"


def calculate_error(simulated, observed, method='relative'):
    """Error of simulated against observed values, NaN pairs skipped.

    method: 'relative' = 100 * (sum(sim) - sum(obs)) / sum(obs) [%]; 'signed' = mean(sim - obs);
    'mae' = mean(|sim - obs|).
    """
    # Convert inputs to numpy arrays
    if isinstance(simulated, pd.Series):
        simulated = simulated.values
    if isinstance(observed, pd.Series):
        observed = observed.values
    
    simulated = np.array(simulated)
    observed = np.array(observed)

    # Check if input arrays have the same length
    if len(simulated) != len(observed):
        raise ValueError("Simulated and observed arrays must have the same length")

    # Create a mask for non-null values in both arrays
    valid_mask = ~(np.isnan(simulated) | np.isnan(observed))

    # Apply the mask to both arrays
    simulated_valid = simulated[valid_mask]
    observed_valid = observed[valid_mask]

    # Check if there are any valid data points left after removing NaNs
    if len(simulated_valid) == 0 or len(observed_valid) == 0:
        raise ValueError("No valid data points after removing NaNs")

    # Calculate error based on the specified method
    if method == 'relative':
        error = (simulated_valid.sum() - observed_valid.sum()) / observed_valid.sum() * 100
        error_type = "Relative error"
    elif method == 'signed':
        error = np.mean(simulated_valid - observed_valid)
        error_type = "Signed mean error"
    elif method == 'mae':
        error = np.mean(np.abs(simulated_valid - observed_valid))
        error_type = "Mean absolute error"
    else:
        raise ValueError("Invalid method. Choose 'relative', 'signed' or 'mae'")

    # Check if the calculation was successful
    if np.isnan(error) or np.isinf(error):
        raise ValueError(f"Error in {error_type} calculation. Check for zero sum in observed values or other numerical issues.")

    # Print some diagnostic information

    return error


def signed_mean_error(simulated, observed):
    """Signed mean error mean(sim - obs): the direction of the misfit (> 0 = overestimate)."""
    return calculate_error(simulated, observed, method='signed')


def mean_absolute_error(simulated, observed):
    """Mean absolute error mean(|sim - obs|): the size of the misfit, months cannot cancel."""
    return calculate_error(simulated, observed, method='mae')

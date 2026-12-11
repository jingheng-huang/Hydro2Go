"""output/run_summary.json, written at the end of every run: period, stations and value{k} columns,
areas, flags, parameter snapshot, cfg hash, code version and input/build_info.json.
"""
import datetime
import hashlib
import json
import os
import subprocess

import numpy as np

SUMMARY_FILE = 'run_summary.json'

# cfg sections whose keys are the model parameters (raw cfg strings).
PARAMETER_SECTIONS = ['SOIL_CAL', 'SOILPARS', 'GROUNDW_PARS', 'GROUNDW_INIT', 'GLACIER', 'SNOW', 'SNOW_INIT',
                      'CLIMATE', 'PGRADIENT', 'TGRADIENT', 'ROUTING', 'ROUT_INIT', 'STATISTIC', 'LANDUSE']
# Routed time series (reporting table filename + DTS): value{k} = station id k.
ROUTED_SERIES = {
    'QAllDTS.csv': 'total routed runoff QallRAtot (m3/s)',
    'RTotDTS.csv': 'routed rain runoff RainRAtot (m3/s)',
    'STotDTS.csv': 'routed snowmelt runoff SnowRAtot, non-glacier snow (m3/s)',
    'STotGDTS.csv': 'routed snowmelt runoff incl. glacier snowpack SnowWithGlacRAtot (m3/s)',
    'GTotDTS.csv': 'routed glacier runoff GlacRAtot (m3/s)',
    'GNoSnTotDTS.csv': 'routed glacier runoff excl. glacier snowpack GlacNoSnowRAtot (m3/s)',
    'GIceTotDTS.csv': 'routed glacier ice-melt runoff GlacIceMeltRAtot (m3/s)',
    'BTotDTS.csv': 'routed baseflow BaseRAtot (m3/s)',
    'B1TotDTS.csv': 'routed baseflow of groundwater layer 1 Base1RAtot (m3/s)',
    'B2TotDTS.csv': 'routed baseflow of groundwater layer 2 Base2RAtot (m3/s)',
    'WRDTS.csv': 'QAllDTS.csv restricted to [STATISTIC] wintermonth (m3/s)',
    'WBRDTS.csv': 'BTotDTS.csv restricted to [STATISTIC] wintermonth (m3/s)',
}


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def code_version(model_dir):
    """Git commit of the model code, or 'unknown' plus the sphy.py modification time."""
    info = {'git_commit': 'unknown', 'git_dirty': None}
    try:
        result = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=str(model_dir), capture_output=True,
                                text=True, timeout=10)
        if result.returncode == 0 and result.stdout.strip():
            info['git_commit'] = result.stdout.strip()
            status = subprocess.run(['git', 'status', '--porcelain', '--', '.'], cwd=str(model_dir),
                                    capture_output=True, text=True, timeout=10)
            if status.returncode == 0:
                info['git_dirty'] = bool(status.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    sphy_path = os.path.join(str(model_dir), 'sphy.py')
    if os.path.isfile(sphy_path):
        info['sphy_py_mtime'] = datetime.datetime.fromtimestamp(os.path.getmtime(sphy_path)).isoformat(timespec='seconds')
    return info


def station_table(model, pcr, build_info=None):
    """Stations of station.map (id, row/col, basin name and areas); column value{k} is station id k."""
    ids = pcr.pcr2numpy(pcr.ordinal(model.Locations), 0)
    stations = []
    extra = {}
    if isinstance(build_info, dict):
        for entry in build_info.get('stations', []) or []:
            if isinstance(entry, dict) and 'station_id' in entry:
                extra[int(entry['station_id'])] = entry
    for station_id in sorted(int(v) for v in np.unique(ids) if v > 0):
        rows, cols = np.nonzero(ids == station_id)
        entry = {'station_id': station_id, 'value_column': 'value{}'.format(station_id),
                 'row': int(rows[0]), 'col': int(cols[0])}
        for key in ('basin', 'polygon_area_km2', 'model_area_km2', 'model_effective_area_km2', 'nested_child'):
            if key in extra.get(station_id, {}):
                entry[key] = extra[station_id][key]
        stations.append(entry)
    return stations


def parameter_snapshot(config):
    return {section: {key: config.get(section, key) for key in config[section]}
            for section in PARAMETER_SECTIONS if config.has_section(section)}


def _read_json(path):
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def build(model, config, config_path, model_dir, pcr=None):
    if pcr is None:
        import pcraster as pcr
    inpath = model.inpath
    basin_fraction_info = _read_json(os.path.join(inpath, 'basin_fraction.json'))
    clone_cells = int(round(pcr.cellvalue(pcr.maptotal(pcr.scalar(model.clone)), 1)[0]))
    raw_km2 = clone_cells * float(model.cellArea) / 1e6
    # CellAreaEff is the non-spatial cellarea() when basin-fraction weighting is off.
    effective_km2 = pcr.cellvalue(pcr.maptotal(pcr.ifthen(model.clone, pcr.scalar(model.CellAreaEff))), 1)[0] / 1e6
    summary = {
        'written': datetime.datetime.now().isoformat(timespec='seconds'),
        'period': {
            'start': model.startdate.strftime('%Y-%m-%d'),
            'end': model.enddate.strftime('%Y-%m-%d'),
            'spinup_years': int(model.spinUpYears),
            'output_start_year': int(model.outputStartYear),
            'output_years': list(range(int(model.outputStartYear), int(model.endYear) + 1)),
        },
        'stations': station_table(model, pcr, basin_fraction_info),
        'routed_series': {
            'column_rule': 'value{k} is station id k of input/station.map (PCRaster TimeoutputTimeseries, one column '
                           'per id 1..max); station ids are listed under "stations"',
            'files': ROUTED_SERIES,
        },
        'grid': {
            'clone_cells': clone_cells,
            'cell_size_m': float(np.sqrt(float(model.cellArea))),
            'cell_area_km2': float(model.cellArea) / 1e6,
            'raw_area_km2': raw_km2,
            'effective_area_km2': effective_km2,
            'basin_fraction_weighting': bool(model.BasinFracActive),
        },
        'modules': {name: int(getattr(model, name, 0)) for name in (
            'GlacFLAG', 'WaterBalanceOutputFLAG', 'ClimateCSVFLAG')},
        'glacier': None,
        'snow': {
            'SnowRedistFLAG': int(getattr(model, 'SnowRedistFLAG', 0)),
            'SnowMaxSWE_mm': getattr(model, 'SnowMaxSWE', None),
            'SnowMeltTemperature': getattr(model, 'SnowMeltTemperature', None),
            'SnowRefreeze': getattr(model, 'SnowRefreeze', None),
            'CFR': getattr(model, 'CFR', None) if isinstance(getattr(model, 'CFR', None), float) else (
                'map' if hasattr(model, 'CFR') else None),
            # Same text as the "ET snow-cover factor: ..." line printed at init.
            'et_snow_cover': getattr(model, 'et_snow_cover_method', None),
        },
        'parameters': parameter_snapshot(config),
        'cfg': {'path': str(config_path), 'sha256': file_sha256(str(config_path))},
        'code': code_version(model_dir),
    }
    if getattr(model, 'GlacFLAG', 0):
        summary['glacier'] = {
            'GlacRetreat': int(getattr(model, 'GlacRetreat', 0)),
            'glacier_rows': int(len(model.GlacTable)),
            'glaciers': int(model.GlacTable['GLAC_ID'].nunique()),
            'initial_area_km2': float(pcr.cellvalue(pcr.maptotal(pcr.ifthen(model.clone, model.StartGlacFrac
                                                                         * model.CellAreaEff)), 1)[0] / 1e6),
            'final_area_km2': float(pcr.cellvalue(pcr.maptotal(pcr.ifthen(model.clone, model.GlacFrac
                                                                       * model.CellAreaEff)), 1)[0] / 1e6),
        }
    #-column dictionary of the calibration run report (report column, cfg name, PEST NAME)
    try:
        from utilities import parameter_aliases
        summary['calibration_run_report_columns'] = parameter_aliases.report_column_definitions()
    except Exception as exc:
        summary['calibration_run_report_columns'] = 'unavailable: {}'.format(exc)
    #-definitions of the glacier statistics files (output/glacier_outputs_metadata.json)
    glacier_outputs = _read_json(os.path.join(model.outpath, 'glacier_outputs_metadata.json'))
    if glacier_outputs is not None:
        summary['glacier_outputs'] = glacier_outputs
    build_info = _read_json(os.path.join(inpath, 'build_info.json'))
    if build_info is not None:
        summary['build'] = build_info
    return summary


def write(model, config, config_path, model_dir):
    try:
        summary = build(model, config, config_path, model_dir)
        path = os.path.join(model.outpath, SUMMARY_FILE)
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump(summary, handle, indent=2, default=str)
        print('Run summary written to {}'.format(path))
    except Exception as exc:  # the summary must never fail a finished run
        print('Warning: could not write {}: {}'.format(SUMMARY_FILE, exc))

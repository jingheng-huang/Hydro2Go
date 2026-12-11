"""PEST parameter names, cfg options and calibration run report columns of the same quantity.

parameter.csv (fixed_csv/default_parameter.csv) has `NAME` (PEST, lower case) and `names`
(cfg option of standard_global.cfg); the report has its own column names.
"""

from __future__ import annotations

import re
from typing import Iterable, List

# PEST NAME -> model / report names (first entry is the standard_global.cfg option).
# Must match fixed_csv/default_parameter.csv (NAME -> names) and standard_global.tpl.
PEST_TO_MODEL = {
    "sub_heit": ["SubDepthFlat"],
    "root_heit": ["RootDepthFlat"],
    "cap_max": ["CapRiseMax"],
    "rootd_init": ["RootDrain"],
    "cap_init": ["CapRise"],
    "sksatf": ["SubKsatFrac"],
    "rksatf": ["RootKsatFrac"],
    "ts_snow": ["TCrit"],
    "snow_cp": ["SnowSC"],
    "ddf_snow": ["DDFS"],
    "cfr": ["CFR"],
    "kx_route": ["kx"],
    "yield_gw": ["YieldGw"],
    "split_gw": ["SplitGW"],
    "gw_height": ["GwDepth"],
    "delta_gw": ["deltaGw"],
    "base_th1": ["BaseThresh1"],
    "alpha2_gw": ["alphaGw2"],
    "alpha1_gw": ["alphaGw1"],
    "gwre_init": ["GwRecharge"],
    "gw2_init": ["Gw2"],
    "gw1_init": ["Gw1"],
    "base2_init": ["Base2R"],
    "base1_init": ["Base1R"],
    "glar_f": ["GlacF"],
    # The cfg options ddfg/ddfdg hold products (DDFS*ice_ratio, DDFG*deb_ratio).
    "ice_ratio": ["ddfg"],
    "deb_ratio": ["ddfdg"],
    "tlapse": ["TLAPSE"],
}

# Per-band forcing families: PEST prefix -> report prefixes.
BAND_PREFIXES = {
    "pcf": ["PF", "PCF"],
    "gpcf": ["GPCF"],
    "pg": ["PG"],
    "tem": ["T", "TEM"],
}


def model_names(pest_name: str) -> List[str]:
    """Model/report spellings of a PEST parameter (empty when unknown)."""
    key = str(pest_name).strip().lower()
    names = list(PEST_TO_MODEL.get(key, []))
    for prefix, report_prefixes in BAND_PREFIXES.items():
        match = re.fullmatch(prefix + r"(\d+)", key)
        if match:
            names.extend(p + match.group(1) for p in report_prefixes)
    return names


def aliases_for(pest_name: str, label: str = "") -> List[str]:
    """Ordered, case-insensitive-unique spellings under which the parameter may appear."""
    name = str(pest_name).strip()
    label = str(label or "").strip()
    candidates: Iterable[str] = [name, name.lower(), name.upper(), label, label.lower(), label.upper()]
    candidates = list(candidates) + model_names(name)
    seen = set()
    ordered = []
    for item in candidates:
        item = str(item).strip()
        if item and item.lower() not in seen:
            ordered.append(item)
            seen.add(item.lower())
    return ordered


# calibration_run_report.csv column dictionary (calibration_run_report_columns.json,
# run_summary.json "calibration_run_report_columns").

REPORT_COLUMNS_FILE = "calibration_run_report_columns.json"

# Parameter columns of calibration_run_report.csv in report order -> cfg section
# (post_processing.REPORT_PARAMETERS).
REPORT_PARAMETER_COLUMNS = [
    ("RootFieldFrac", "SOIL_CAL"), ("RootSatFrac", "SOIL_CAL"), ("RootDryFrac", "SOIL_CAL"),
    ("RootWiltFrac", "SOIL_CAL"), ("RootKsatFrac", "SOIL_CAL"), ("SubSatFrac", "SOIL_CAL"),
    ("SubFieldFrac", "SOIL_CAL"), ("SubKsatFrac", "SOIL_CAL"),
    ("RootDepthFlat", "SOILPARS"), ("SubDepthFlat", "SOILPARS"), ("CapRiseMax", "SOILPARS"),
    ("GwDepth", "GROUNDW_PARS"), ("deltaGw", "GROUNDW_PARS"), ("BaseThresh1", "GROUNDW_PARS"),
    ("alphaGw1", "GROUNDW_PARS"), ("alphaGw2", "GROUNDW_PARS"),
    ("SplitGW", "GROUNDW_PARS"), ("YieldGw", "GROUNDW_PARS"),
    ("GwRecharge", "GROUNDW_INIT"), ("Base1R", "GROUNDW_INIT"), ("Gw1", "GROUNDW_INIT"),
    ("Base2R", "GROUNDW_INIT"), ("Gw2", "GROUNDW_INIT"),
    ("RootWater", "SOIL_INIT"), ("SubWater", "SOIL_INIT"), ("CapRise", "SOIL_INIT"),
    ("RootDrain", "SOIL_INIT"),
    ("DDFG", "GLACIER"), ("DDFDG", "GLACIER"), ("GlacF", "GLACIER"),
    ("Tcrit", "SNOW"), ("TRain", "SNOW"), ("SnowSC", "SNOW"), ("DDFS", "SNOW"), ("MeltTemperature", "SNOW"),
    ("CFR", "SNOW"),
    ("kx", "ROUTING"),
    ("snow_threshold_min", "STATISTIC"), ("snow_threshold_min_low", "STATISTIC"),
    ("snow_threshold_min_high", "STATISTIC"),
]

# Band options of the template -> report column prefix (one column per band token).
REPORT_BAND_OPTIONS = {
    ("climate", "precnetcdfinput"): "PF",
    ("climate", "glacier_precnetcdfinput"): "GPCF",
    ("pgradient", "gradients"): "PG",
    ("climate", "tempnetcdfinput"): "T",
}
_TOKEN_RE = re.compile(r"@\s*([A-Za-z0-9_]+)\s*@")


def calibrated_report_columns(tpl_text: str, adjustable_names: Iterable[str]) -> List[str]:
    """Report parameter columns that change with the adjustable PEST parameters.

    tpl_text: Run_calibration/standard_global.tpl; adjustable_names: parameter.csv NAMEs whose
    PARTRANS is not fixed. A column is kept when its template option holds an adjustable token
    (DDFG = @DDF_SNOW@ * @ICE_RATIO@ is kept with ddf_snow); band options give one column per
    band (PF<i>, GPCF<i>, PG<i>, T<i>), tlapse gives TLAPSE. Report order of REPORT_PARAMETER_COLUMNS.
    """
    adjustable = {str(name).strip().lower() for name in adjustable_names}
    by_option = {column.lower(): column for column, _ in REPORT_PARAMETER_COLUMNS}
    found = set()
    section = ""
    for line in tpl_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip().lower()
            continue
        if "=" not in stripped or stripped.startswith("#"):
            continue
        option, value = (part.strip() for part in stripped.split("=", 1))
        tokens = [token.lower() for token in _TOKEN_RE.findall(value)]
        if not tokens:
            continue
        band = REPORT_BAND_OPTIONS.get((section, option.lower()))
        if band:
            found.update(f"{band}{i}" for i, token in enumerate(tokens, 1) if token in adjustable)
        elif section == "tgradient" and option.lower() == "tlapse":
            if any(token in adjustable for token in tokens):
                found.add("TLAPSE")
        elif option.lower() in by_option and any(token in adjustable for token in tokens):
            found.add(by_option[option.lower()])
    ordered = [column for column, _ in REPORT_PARAMETER_COLUMNS if column in found]
    bands = sorted((c for c in found if c not in ordered),
                   key=lambda c: (["PF", "GPCF", "PG", "T", "TLAPSE"].index(re.sub(r"\d+$", "", c)),
                                  int(re.sub(r"^\D+", "", c) or 0)))
    return ordered + bands


# Columns that are empty in every row of a standard build, and why.
REPORT_ALWAYS_EMPTY_COLUMNS = {
    "RootWater": "[SOIL_INIT] RootWater is blank: the root zone then starts at field capacity.",
    "SubWater": "[SOIL_INIT] SubWater is blank: the subsoil then starts at field capacity.",
}

# Notes for columns whose value is not simply the PEST value of the same row.
REPORT_COLUMN_NOTES = {
    "DDFG": "cfg value = DDFS * ice_ratio (clean-ice degree-day factor, mm degC-1 d-1); the PEST parameter "
            "ice_ratio (default_parameter.csv row ddfg) is the ratio DDFG / DDFS.",
    "DDFDG": "cfg value = DDFG * deb_ratio (debris-covered ice degree-day factor); the PEST parameter "
             "deb_ratio (default_parameter.csv row ddfdg) is the ratio DDFDG / DDFG.",
    "alphaGw1": "calibration parameter alpha1_gw (fast layer 1, 1-60 d); its bounds meet those of alphaGw2 at 60 d.",
    "alphaGw2": "calibration parameter alpha2_gw (slow layer 2, 60-2000 d); its bounds meet those of alphaGw1 at 60 d.",
    "TRain": "fixed cfg value (upper end of the rain-snow ramp); no PEST parameter.",
    "MeltTemperature": "fixed cfg switch of the snow and glacier melt temperature (diurnal or mean); "
                       "runs with different values are not comparable. No PEST parameter.",
    "CFR": "refreezing coefficient of the snowpack liquid water (PEST cfr).",
    "snow_threshold_min": "[STATISTIC] SWE thresholds (mm) of the SCF diagnostic; no PEST parameter.",
    "snow_threshold_min_low": "lowest [STATISTIC] snow_threshold_min value; no PEST parameter.",
    "snow_threshold_min_high": "highest [STATISTIC] snow_threshold_min value; no PEST parameter.",
    "TLAPSE": "model value (degC m-1, negative) = PEST value * scale + offset of parameter.csv.",
}

# Per-band report prefix -> (cfg option, default_parameter.csv `names` prefix, PEST prefix, note).
REPORT_BAND_COLUMNS = {
    "PF": ("[CLIMATE] precnetcdfinput", "PCF", "pcf", "precipitation multiplier of elevation band {i}"),
    "GPCF": ("[CLIMATE] glacier_precnetcdfinput", "GPCF", "gpcf",
             "precipitation multiplier on glacier cells of elevation band {i}"),
    "PG": ("[PGRADIENT] gradients", "PG", "pg", "precipitation elevation gradient of band {i} (m-1)"),
    "T": ("[CLIMATE] tempnetcdfinput", "TEM", "tem",
          "additive temperature correction of band {i} (degC); model value = PEST value * scale + offset "
          "of parameter.csv"),
}

REPORT_OTHER_COLUMNS = {
    "RunRecordRow": "row counter of the report; <RunRecordRow>_parameters.cfg in calibration_simu_files is that run's cfg.",
    "<obs>_weight": "[Calibration] observation_weight of observation group <obs> (TR1, WR1, gmb_mean, scf1 ...).",
    "Remark": "[Calibration] comment (the PEST agent name; 'default' -> name of the output folder).",
    "<obs>_NSE / <obs>_Bias": "runoff groups: Nash-Sutcliffe efficiency and relative bias (%) of simulation vs "
                              "observation; with an observation deadband also <obs>_raw_NSE / <obs>_raw_Bias "
                              "(before the deadband).",
    "<obs>_raw_bias / <obs>_adjusted_bias": "GMB and SCF groups: signed mean error mean(simulation - observation) "
                                            "before / after the observation deadband; the sign shows over- (> 0) "
                                            "or underestimation, positive and negative months cancel.",
    "<obs>_raw_mae / <obs>_adjusted_mae": "GMB and SCF groups: mean absolute error mean(|simulation - observation|) "
                                          "before / after the observation deadband (adjusted: the residual PEST "
                                          "sees, zero inside obs +/- uncertainty). Smart Tune targets and run "
                                          "screening use *_adjusted_mae.",
    "<obs>_obs_uncertainty": "SCF groups: the deadband that was applied; GMB groups: the mean deadband of "
                             "the periods, m w.e. yr-1 (0 = a period has no deadband).",
    "val_<metric>": "the same metric over the validation window of the group ([Calibration] "
                    "validation_sheetname_date, outlet columns *_val_yrs); reported only: no PEST weight, not in "
                    "the calibration objective, not used by the rank screening.",
    "val_barandun_gmb_r / _sd_ratio / _mean_diff": "simulated against the Barandun et al. (2021) annual basin "
                                                   "GMB (input/gmb_annual_barandun.csv, basins with Barandun "
                                                   "glaciers; with GMB source Barandun only the years outside "
                                                   "gmb_yrs): Pearson r, interannual SD ratio sim/obs, mean "
                                                   "sim - obs (m w.e. yr-1); reported only.",
    "rec<i>_bias / rec<i>_z": "mean winter recession coefficient k (1/day) of station i: k_sim - k_obs and "
                              "(k_sim - k_obs) / max(se, 0.1 x k_obs), the sigma of the PEST weight (se = standard error of k_obs over "
                              "the kept winters).",
    "rainc<k> / snowc<k> / glac<k> / basec<k>": "mean share of rain, snow, glacier and baseflow runoff in the "
                                                "total routed runoff of station column value<k> over "
                                                "[Calibration] calculate_components_period.",
    "icec<k>": "mean share of the glacier ice-melt runoff only (GIceTotDTS.csv: GlacF x ice melt, without "
               "glacier snowmelt and rain on glacier; part of glac<k>) over calculate_components_period.",
    "<obs>_DJF_Bias / _MAM_Bias / _JJA_Bias / _SON_Bias": "total-runoff groups: relative volume bias (%) of "
                                                          "each season, 100 x (sum(sim) - sum(obs)) / sum(obs) "
                                                          "over the observed days; diagnostic only.",
    "<obs>_AMJ_bias": "SCF groups: signed mean error mean(sim - obs) of April-June before the deadband "
                      "(percentage points); diagnostic only.",
}


# `names` spelling of default_parameter.csv where it differs from PEST_TO_MODEL[...][0].
DEFAULT_PARAMETER_NAMES = {"glar_f": "glacf"}


def _report_lookup():
    """casefold(report/model spelling) -> (default_parameter.csv names, PEST NAME)."""
    lookup = {}
    for pest, models in PEST_TO_MODEL.items():
        names = DEFAULT_PARAMETER_NAMES.get(pest, models[0])
        for spelling in models:
            lookup.setdefault(spelling.casefold(), (names, pest))
    return lookup


def report_column_definitions(columns=None):
    """What the columns of calibration_run_report.csv are in the other two vocabularies.

    Every parameter column gets: the cfg option it is read from, the `names`
    entry of default_parameter.csv and the PEST NAME of parameter.csv (both
    None when PEST has no such parameter) and a note. `columns` (the header of
    a report) limits the per-band entries to the bands present; without it the
    band families are listed once with <i>.
    """
    lookup = _report_lookup()
    present = None if columns is None else {str(column) for column in columns}
    parameters = []
    for column, section in REPORT_PARAMETER_COLUMNS:
        if present is not None and column not in present:
            continue
        names, pest = lookup.get(column.casefold(), (None, None))
        option = "snow_threshold_min" if column.startswith("snow_threshold_min_") else column
        entry = {"column": column, "cfg_option": "[{}] {}".format(section, option),
                 "default_parameter_names": names, "pest_name": pest}
        if column in REPORT_COLUMN_NOTES:
            entry["note"] = REPORT_COLUMN_NOTES[column]
        if column in REPORT_ALWAYS_EMPTY_COLUMNS:
            entry["always_empty"] = True
            entry["note"] = REPORT_ALWAYS_EMPTY_COLUMNS[column]
        parameters.append(entry)

    def band_entry(prefix, index):
        option, names_prefix, pest_prefix, note = REPORT_BAND_COLUMNS[prefix]
        return {"column": prefix + index, "cfg_option": option + " (value {} of the list)".format(index),
                "default_parameter_names": names_prefix + index, "pest_name": pest_prefix + index,
                "note": note.format(i=index)}

    if columns is None:
        parameters.extend(band_entry(prefix, "<i>") for prefix in REPORT_BAND_COLUMNS)
    else:
        for column in columns:
            match = re.fullmatch(r"(PF|GPCF|PG|T)(\d+)", str(column))
            if match:
                parameters.append(band_entry(match.group(1), match.group(2)))
    if present is None or "TLAPSE" in present:
        parameters.append({"column": "TLAPSE", "cfg_option": "[TGRADIENT] tlapse", "default_parameter_names": "TLAPSE",
                           "pest_name": "tlapse", "note": REPORT_COLUMN_NOTES["TLAPSE"]})
    return {
        "file": "calibration_run_report.csv",
        "note": "Column names of the report are kept stable. Parameter columns hold the model (cfg) value of the "
                "run. default_parameter_names is the `names` column and pest_name the `NAME` column of "
                "fixed_csv/default_parameter.csv (Run_calibration/parameter.csv uses NAME); default_parameter.csv has "
                "one row per band family (PCF1, GPCF1, PG1, TEM1) that is expanded to every band.",
        "parameter_columns": parameters,
        "always_empty_columns": dict(REPORT_ALWAYS_EMPTY_COLUMNS),
        "other_columns": dict(REPORT_OTHER_COLUMNS),
    }

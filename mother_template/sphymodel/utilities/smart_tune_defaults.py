"""Defaults of Smart Tune and of the rank screening.

Units of the thresholds
  * TR1_NSE / WR1_NSE: Nash-Sutcliffe efficiency (dimensionless).
  * gmb_mean_adjusted_mae: glacier mass balance, m w.e. yr^-1. Mean absolute error of the
    residuals after the observation deadband (Hugonnet: 2.58 x the err column, 99 % interval).
  * scf1_adjusted_mae: snow-cover fraction, percentage points on the 0-100 scale, mean
    absolute error of the monthly residuals of the mean model SCF after the SCF deadband
    ([ObservationUncertainty] SCF, default +/-15 points).
The report also has <obs>_raw_bias / <obs>_adjusted_bias (signed mean, sim - obs) for the
direction of the misfit. Decisions use the MAE because positive and negative months cancel
in the signed mean. The PEST objective itself uses the per-month squared residuals.
"""

from __future__ import annotations

import json
import re
from collections import OrderedDict

# [Calibration] options exactly as written to a new standard_global.tpl (order preserved).
CFG_DEFAULTS = OrderedDict([
    ("smart-tune-weight", "yes"),
    ("smart-tune-targets",
     '["TR1_NSE >= 0.90", "WR1_NSE >= 0.75", "gmb_mean_adjusted_mae <= 0.2", '
     '"scf1_adjusted_mae <= 5"]'),
    ("smart-tune-priority", '["TR1", "WR1", "gmb_mean", "scf1"]'),
    # Acceptance floors (hard runoff constraints for the accepted candidate).
    ("smart-tune-runoff-floors", '{"TR1_NSE": 0.75, "WR1_NSE": 0.50}'),
    # Absolute NSE gains that count as a useful TR / WR round.
    ("smart-tune-tr-min-gain", "0.005"),
    ("smart-tune-wr-min-gain", "0.01"),
    ("smart-tune-wr-search-floor", "0.45"),
    ("smart-tune-wr-repair-reserved-rounds", "2"),
    # Minimum normalised gap reduction (x target scale) for GMB/SCF rounds.
    ("smart-tune-min-improvement", "0.1"),
    ("smart-tune-max-consecutive-failures", "2"),
    ("smart-tune-retry-weight-step", "1.189207115002721"),
    # Scales in target units: NSE, NSE, m w.e. yr^-1, SCF percentage points.
    ("smart-tune-target-scales",
     '{"TR1_NSE": 0.05, "WR1_NSE": 0.05, "gmb_mean_adjusted_mae": 0.05, "scf1_adjusted_mae": 5.0}'),
    ("smart-tune-target-weights",
     '{"TR1_NSE": 1.0, "WR1_NSE": 1.0, "gmb_mean_adjusted_mae": 1.0, "scf1_adjusted_mae": 1.0}'),
    ("smart-tune-max-rounds", "11"),
    ("smart-tune-install-final", "no"),
    ("smart-tune-noptmax", "4"),
    ("smart-tune-weight-step", "sqrt2"),
    ("smart-tune-max-multiplier", "8"),
    ("smart-tune-equality-tolerance", "1e-6"),
])

# Options whose default text names the SCF group scf1 and must be expanded to every
# scf<n> band of a model (cfg_defaults_for_observations / expand_scf_entries).
SCF_EXPANDED_OPTIONS = (
    "smart-tune-targets",
    "smart-tune-priority",
    "smart-tune-target-scales",
    "smart-tune-target-weights",
)
_SCF_GROUP_RE = re.compile(r"^scf(\d+)$", re.IGNORECASE)
_SCF1_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])scf1(?![0-9])", re.IGNORECASE)
_GMB_GLACIER_RE = re.compile(r"^gmb(\d+)$", re.IGNORECASE)
_GMB_MEAN_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])gmb_mean(?![A-Za-z0-9])", re.IGNORECASE)

_TARGET_RE = re.compile(
    r"^\s*(?:abs\(\s*)?([A-Za-z_][A-Za-z0-9_]*)\s*\)?\s*(>=|<=|==|>|<)\s*([-+0-9.eE]+)\s*$"
)


def default(option: str) -> str:
    """Default cfg text of a Smart Tune option (dash or underscore spelling)."""
    return CFG_DEFAULTS[str(option).strip().lower().replace("_", "-")]


def scf_group_names(observation_names) -> list:
    """['scf1', 'scf2', ...] in band order from observation_sheetname_date keys."""
    names = [str(name).strip() for name in observation_names if _SCF_GROUP_RE.match(str(name).strip())]
    return sorted(names, key=lambda name: int(_SCF_GROUP_RE.match(name).group(1)))


def expand_scf_entries(option: str, value, observation_names):
    """Cfg text of a Smart Tune option with its scf1 entries copied to every SCF band scf2..scfN.

    Lists get one copy per band after the scf1 item, maps one key per band; existing entries are kept.
    """
    key = str(option).strip().lower().replace("_", "-")
    scf_names = scf_group_names(observation_names)
    if key not in SCF_EXPANDED_OPTIONS or len(scf_names) <= 1 or "scf1" not in scf_names:
        return value
    text = str(value).strip()
    try:
        parsed = json.loads(text)
    except ValueError:
        import ast
        parsed = ast.literal_eval(text)
    extra = [name for name in scf_names if name != "scf1"]
    if isinstance(parsed, list):
        result = []
        present = {str(item) for item in parsed}
        for item in parsed:
            result.append(item)
            if isinstance(item, str) and _SCF1_TOKEN_RE.search(item):
                for name in extra:
                    clone = _SCF1_TOKEN_RE.sub(name, item)
                    if clone not in present:
                        result.append(clone)
                        present.add(clone)
        return json.dumps(result)
    if isinstance(parsed, dict):
        result = OrderedDict()
        for item, item_value in parsed.items():
            result[item] = item_value
            if _SCF1_TOKEN_RE.search(str(item)):
                for name in extra:
                    clone = _SCF1_TOKEN_RE.sub(name, str(item))
                    if clone not in parsed:
                        result[clone] = item_value
        return json.dumps(result)
    return value


def gmb_glacier_group_names(observation_names) -> list:
    """['gmb1', 'gmb2', ...]: single glaciers of a user GMB table (use_own_gmb_obs)."""
    names = [str(name).strip() for name in observation_names if _GMB_GLACIER_RE.match(str(name).strip())]
    return sorted(names, key=lambda name: int(_GMB_GLACIER_RE.match(name).group(1)))


def expand_gmb_entries(option: str, value, observation_names):
    """Cfg text of a Smart Tune option with gmb_mean replaced by the glacier groups gmb1..gmbN.

    A user GMB table gives one group per glacier; unchanged when the model has gmb_mean.
    """
    key = str(option).strip().lower().replace("_", "-")
    names = gmb_glacier_group_names(observation_names)
    lowered = {str(name).strip().lower() for name in observation_names}
    if key not in SCF_EXPANDED_OPTIONS or not names or "gmb_mean" in lowered:
        return value
    text = str(value).strip()
    try:
        parsed = json.loads(text)
    except ValueError:
        import ast
        parsed = ast.literal_eval(text)
    if isinstance(parsed, list):
        result = []
        for item in parsed:
            if isinstance(item, str) and _GMB_MEAN_TOKEN_RE.search(item):
                result.extend(_GMB_MEAN_TOKEN_RE.sub(name, item) for name in names)
            else:
                result.append(item)
        return json.dumps(result)
    if isinstance(parsed, dict):
        result = OrderedDict()
        for item, item_value in parsed.items():
            if _GMB_MEAN_TOKEN_RE.search(str(item)):
                for name in names:
                    result[_GMB_MEAN_TOKEN_RE.sub(name, str(item))] = item_value
            else:
                result[item] = item_value
        return json.dumps(result)
    return value


def cfg_defaults_for_observations(observation_names) -> "OrderedDict[str, str]":
    """CFG_DEFAULTS with the SCF and GMB entries expanded to the groups of the model."""
    return OrderedDict((option, expand_gmb_entries(option, expand_scf_entries(option, value, observation_names),
                                                   observation_names))
                       for option, value in CFG_DEFAULTS.items())


def target_thresholds() -> dict:
    """{field: threshold} of the default aspiration targets."""
    thresholds = {}
    for text in json.loads(CFG_DEFAULTS["smart-tune-targets"]):
        match = _TARGET_RE.match(text)
        if not match:
            raise ValueError("Invalid default Smart Tune target: {}".format(text))
        thresholds[match.group(1)] = float(match.group(3))
    return thresholds


def runoff_floors() -> dict:
    return {str(k): float(v) for k, v in json.loads(CFG_DEFAULTS["smart-tune-runoff-floors"]).items()}


# Acceptance of a parameter set by rank_calibration_runs.py (absolute criteria):
# GMB: every GMB period inside obs +/- 2.58 err (99 % interval), i.e. gmb_mean_adjusted_mae = 0;
# SCF: monthly raw mean absolute error (before the deadband) of every SCF band <= 25 points.
RANK_SCREEN_MAX_GMB_ADJUSTED_MAE = 0.0
RANK_SCREEN_MAX_SCF_RAW_MAE = 25.0
# WR: when fewer than this share of the parameter sets that pass the TR, GMB and SCF criteria
# also reach the WR floor, the winter runoff counts as not calibrated: the WR criterion is
# dropped and WR leaves the combined ranking (the same path as when no set reaches the floor).
RANK_SCREEN_MIN_WR_PASS_SHARE = 0.25


def rank_screen_thresholds() -> dict:
    """Default candidate screening of rank_calibration_runs.py (absolute criteria).

      min_tr_nse       TR NSE >= the Smart Tune floor                              (0.75)
      min_wr_nse       WR NSE >= the Smart Tune floor                              (0.50)
      max_gmb_mae      gmb_mean_adjusted_mae, m w.e. yr^-1; 0 = every period
                       inside obs +/- 2.58 err (99 % interval)                     (0)
      max_scf_raw_mae  scf<i>_raw_mae of every SCF band, percentage points        (25)
      min_wr_pass_share  share of the deduplicated sets passing TR/GMB/SCF that must
                       also reach min_wr_nse, else WR is dropped from screening and
                       ranking (WR not calibrated); None disables the rule        (0.25)
    """
    floors = runoff_floors()
    return {
        "min_tr_nse": floors["TR1_NSE"],
        "min_wr_nse": floors["WR1_NSE"],
        "max_gmb_mae": RANK_SCREEN_MAX_GMB_ADJUSTED_MAE,
        "max_scf_raw_mae": RANK_SCREEN_MAX_SCF_RAW_MAE,
        "min_wr_pass_share": RANK_SCREEN_MIN_WR_PASS_SHARE,
    }

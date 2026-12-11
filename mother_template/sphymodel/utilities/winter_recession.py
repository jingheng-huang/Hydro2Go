"""Mean winter recession coefficient k: the observation group rec<i>.

Used by the cfg generator (observed k) and by post_processing (simulated k on the same days).

Definition (per basin):
  winters   the winter months (outlet column winter_months, e.g. 11,12,1,2; a winter
            may span the new year) of the WR window; only winters that lie completely
            inside the window are used;
  per winter  least-squares fit of ln Q against the day number on the declining days
            only (Q_t < Q_{t-1}, both days observed); k = -slope (1/day);
  QC        (objective rules that do not use k except k > 0)
            valid days >= 75 % of the winter, >= 30 declining days, >= 40 % of the
            valid days declining, R^2 >= 0.5, k > 0;
            with >= 5 passing winters, winters farther than 3.5 robust sd (1.4826 x MAD;
            Iglewicz and Hoaglin 1993) from the median k are dropped;
  k_obs     mean k of the kept winters; se = sd(k)/sqrt(n);
  suitable  n >= 3 kept winters and CV = sd/mean <= 0.5; otherwise no rec group.
The simulated k uses the same kept winters and the same declining-day mask of the
OBSERVED series, so observation and simulation are compared on identical days.

Pure numpy/pandas: the module is also loaded by file path from the cfg generator.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

REC_OBSERVATION_RE = re.compile(r"^rec(\d+)$", re.IGNORECASE)
REC_SHEET_RE = re.compile(r"^rec\d+(_winters|_days)?$", re.IGNORECASE)
WINTERS_SUFFIX = "_winters"
DAYS_SUFFIX = "_days"
SIMULATION_FILE = "simu_recession.csv"
SIMULATED_DISCHARGE_FILE = "QAllDTS.csv"

MIN_VALID_FRACTION = 0.75
MIN_DECLINING_DAYS = 30
MIN_DECLINING_FRACTION = 0.40
MIN_R2 = 0.5
ROBUST_SD_FACTOR = 1.4826
# Outlier step (modified z-score > 3.5, Iglewicz & Hoaglin 1993) only with enough winters:
# with 3-4 winters a MAD rule drops legitimate winters about half of the time.
OUTLIER_ROBUST_SD = 3.5
MIN_WINTERS_FOR_OUTLIERS = 5
MIN_WINTERS = 3
MAX_CV = 0.5
SIMULATED_DISCHARGE_FLOOR = 1e-6  # m3/s, keeps ln Q finite for a dry simulated day


def is_recession_observation(name) -> bool:
    return bool(REC_OBSERVATION_RE.fullmatch(str(name).strip()))


def is_recession_sheet(name) -> bool:
    """rec<i>, rec<i>_winters or rec<i>_days (not observation sheets of their own)."""
    return bool(REC_SHEET_RE.fullmatch(str(name).strip()))


def recession_group_name(wr_sheet: str) -> str:
    """WR1 -> rec1."""
    match = re.fullmatch(r"wr(\d+)", str(wr_sheet).strip(), flags=re.IGNORECASE)
    if not match:
        raise ValueError(f"'{wr_sheet}' is not a winter-runoff sheet WR<i>.")
    return f"rec{match.group(1)}"


def winter_month_run(months) -> list[int]:
    """The winter months in calendar order across the new year, e.g. [11, 12, 1, 2]."""
    values = sorted({int(m) for m in months})
    if not values or any(m < 1 or m > 12 for m in values):
        raise ValueError(f"Winter months must be months 1..12, got {list(months)!r}.")
    if len(values) == 12:
        raise ValueError("Winter months cover the whole year; a winter recession needs a winter season.")
    starts = [m for m in values if ((m - 2) % 12) + 1 not in values]
    if len(starts) != 1:
        raise ValueError(f"Winter months {values} are not one consecutive run of months.")
    run, month = [], starts[0]
    while month in values and len(run) < 12:
        run.append(month)
        month = month % 12 + 1
    return run


def winter_spans(months, first_day, last_day) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """(first day, last day) of every winter that lies completely inside [first_day, last_day]."""
    run = winter_month_run(months)
    first_day, last_day = pd.Timestamp(first_day).normalize(), pd.Timestamp(last_day).normalize()
    wraps = run[-1] < run[0]
    spans = []
    for year in range(first_day.year - 1, last_day.year + 1):
        start = pd.Timestamp(year, run[0], 1)
        end = pd.Timestamp(year + 1 if wraps else year, run[-1], 1) + pd.offsets.MonthEnd(0)
        if start >= first_day and end <= last_day:
            spans.append((start, end))
    return spans


def winter_label(start, end) -> str:
    """Month period label of a winter, e.g. '2001_11-2002_02' (calibration period format)."""
    return f"{pd.Timestamp(start):%Y_%m}-{pd.Timestamp(end):%Y_%m}"


def _label_start(label: str) -> pd.Timestamp:
    year, month = str(label).split("-", 1)[0].split("_")
    return pd.Timestamp(int(year), int(month), 1)


def log_linear_fit(days, values):
    """(k, R^2) of ln(values) = a - k * days (least squares)."""
    days = np.asarray(days, dtype=float)
    log_values = np.log(np.asarray(values, dtype=float))
    if len(days) < 3:
        return float("nan"), float("nan")
    slope, intercept = np.polyfit(days, log_values, 1)
    residual = log_values - (intercept + slope * days)
    total = np.sum((log_values - log_values.mean()) ** 2)
    r2 = float(1.0 - np.sum(residual ** 2) / total) if total > 0 else float("nan")
    return float(-slope), r2


def analyse_winter(discharge: pd.Series, start, end):
    """(QC row, declining dates) of one winter of an observed daily series."""
    days = pd.date_range(pd.Timestamp(start), pd.Timestamp(end), freq="D")
    series = pd.to_numeric(discharge.reindex(days), errors="coerce")
    valid = series.notna() & np.isfinite(series) & (series > 0)
    previous = series.shift(1)
    declining = valid & valid.shift(1, fill_value=False) & (series < previous)
    n_valid = int(valid.sum())
    n_declining = int(declining.sum())
    fraction = n_declining / n_valid if n_valid else 0.0
    declining_days = days[declining.to_numpy()]
    k, r2 = log_linear_fit((declining_days - days[0]).days, series[declining].to_numpy())
    reasons = []
    if n_valid < MIN_VALID_FRACTION * len(days):
        reasons.append(f"valid days < {MIN_VALID_FRACTION:.0%}")
    if n_declining < MIN_DECLINING_DAYS:
        reasons.append(f"declining days < {MIN_DECLINING_DAYS}")
    if fraction < MIN_DECLINING_FRACTION:
        reasons.append(f"declining fraction < {MIN_DECLINING_FRACTION:g}")
    if not r2 >= MIN_R2:
        reasons.append(f"R2 < {MIN_R2:g}")
    if not k > 0:
        reasons.append("k <= 0")
    row = {
        "winter": winter_label(days[0], days[-1]),
        "n_days": len(days),
        "valid_days": n_valid,
        "declining_days": n_declining,
        "declining_fraction": round(fraction, 4),
        "r2": r2,
        "k": k,
        "kept": "no",
        "reason": "; ".join(reasons),
    }
    return row, declining_days


@dataclass
class RecessionObservation:
    """Observed mean winter recession coefficient of one basin."""

    k: float = float("nan")
    se: float = float("nan")
    sd: float = float("nan")
    n_winters: int = 0
    cv: float = float("nan")
    suitable: bool = False
    reason: str = ""
    period: str | None = None
    winters: pd.DataFrame = field(default_factory=pd.DataFrame)
    days: pd.DataFrame = field(default_factory=pd.DataFrame)


def observed_recession(discharge: pd.Series, months, first_day, last_day) -> RecessionObservation:
    """k_obs, se, the per-winter QC table and the declining-day mask (see module doc)."""
    discharge = pd.Series(discharge).copy()
    discharge.index = pd.DatetimeIndex(pd.to_datetime(discharge.index)).normalize()
    discharge = discharge[~discharge.index.duplicated(keep="first")].sort_index()
    rows, masks = [], {}
    for start, end in winter_spans(months, first_day, last_day):
        row, declining_days = analyse_winter(discharge, start, end)
        rows.append(row)
        masks[row["winter"]] = declining_days
    winters = pd.DataFrame(rows, columns=["winter", "n_days", "valid_days", "declining_days",
                                          "declining_fraction", "r2", "k", "kept", "reason"])
    result = RecessionObservation(winters=winters)
    if winters.empty:
        result.reason = "no complete winter inside the WR window"
        return result

    passed = winters.index[winters["reason"] == ""]
    if len(passed) >= MIN_WINTERS_FOR_OUTLIERS:
        k_values = winters.loc[passed, "k"].to_numpy(dtype=float)
        median = float(np.median(k_values))
        robust_sd = ROBUST_SD_FACTOR * float(np.median(np.abs(k_values - median)))
        if robust_sd > 1e-9 * abs(median):  # identical winters: no outlier test on float noise
            outliers = passed[np.abs(k_values - median) > OUTLIER_ROBUST_SD * robust_sd]
            winters.loc[outliers, "reason"] = (
                f"outlier: |k - median| > {OUTLIER_ROBUST_SD:g} x robust sd ({robust_sd:.3g})")
    kept = winters.index[winters["reason"] == ""]
    winters.loc[kept, "kept"] = "yes"
    k_kept = winters.loc[kept, "k"].to_numpy(dtype=float)
    result.n_winters = len(k_kept)
    if len(k_kept):
        result.k = float(np.mean(k_kept))
    if len(k_kept) >= 2:
        result.sd = float(np.std(k_kept, ddof=1))
        result.se = result.sd / float(np.sqrt(len(k_kept)))
        result.cv = result.sd / result.k if result.k > 0 else float("nan")
    if len(k_kept) < MIN_WINTERS:
        result.reason = (f"only {len(k_kept)} of {len(winters)} winter(s) pass the QC "
                         f"(at least {MIN_WINTERS} are needed)")
    elif not result.cv <= MAX_CV:
        result.reason = (f"the kept winters disagree too much: CV = sd/mean = {result.cv:.2f} > {MAX_CV:g}")
    else:
        result.suitable = True
        labels = winters.loc[kept, "winter"].tolist()
        result.period = f"{labels[0].split('-')[0]}-{labels[-1].split('-')[1]}"
        result.days = pd.DataFrame(
            [{"winter": label, "date": day.strftime("%Y-%m-%d")} for label in labels for day in masks[label]],
            columns=["winter", "date"],
        )
    return result


def recession_sheets(name: str, result: RecessionObservation, months, first_day, last_day) -> dict:
    """{sheet name: DataFrame} of a suitable result: rec<i>, rec<i>_winters, rec<i>_days."""
    if not result.suitable:
        raise ValueError(f"'{name}' is not a suitable recession observation: {result.reason}")
    summary = pd.DataFrame([{
        "period": result.period,
        "value": result.k,
        "se": result.se,
        "sd": result.sd,
        "n_winters": result.n_winters,
        "cv": result.cv,
        "unit": "1/day",
        "winter_months": ",".join(str(m) for m in winter_month_run(months)),
        "wr_window": f"{pd.Timestamp(first_day):%Y-%m-%d}..{pd.Timestamp(last_day):%Y-%m-%d}",
    }])
    return {name: summary, name + WINTERS_SUFFIX: result.winters, name + DAYS_SUFFIX: result.days}


def replace_recession_sheets(workbook_path: str, sheets: dict) -> None:
    """Drop every rec* sheet of the workbook and write `sheets`; the file is replaced atomically."""
    from openpyxl import load_workbook

    directory = os.path.dirname(os.path.abspath(workbook_path))
    handle, temporary = tempfile.mkstemp(suffix=".xlsx", dir=directory)
    os.close(handle)
    try:
        shutil.copyfile(workbook_path, temporary)
        book = load_workbook(temporary)
        stale = [name for name in book.sheetnames if is_recession_sheet(name)]
        if not stale and not sheets:
            return
        if len(stale) == len(book.sheetnames):
            raise ValueError(f"{workbook_path} has no observation sheets besides the recession sheets.")
        for name in stale:
            del book[name]
        book.save(temporary)
        book.close()
        if sheets:
            with pd.ExcelWriter(temporary, engine="openpyxl", mode="a") as writer:
                for name, frame in sheets.items():
                    frame.to_excel(writer, sheet_name=name, index=False)
        os.replace(temporary, workbook_path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def daily_series_from_sheet(frame: pd.DataFrame) -> pd.Series:
    """Daily observation series of a year, month, day, value sheet (ValueError otherwise)."""
    columns = {str(c).strip().lower(): c for c in frame.columns}
    if not {"year", "month", "day", "value"} <= set(columns):
        raise ValueError("the winter-runoff sheet is not daily (year, month, day, value)")
    frame = frame.dropna(subset=[columns["year"], columns["month"], columns["day"]])
    dates = pd.to_datetime({
        "year": frame[columns["year"]].astype(float).astype(int),
        "month": frame[columns["month"]].astype(float).astype(int),
        "day": frame[columns["day"]].astype(float).astype(int),
    })
    return pd.Series(pd.to_numeric(frame[columns["value"]], errors="coerce").to_numpy(), index=pd.DatetimeIndex(dates))


def simulated_recession(discharge: pd.Series, days: pd.DataFrame):
    """(mean k_sim, {winter: k_sim}) of a simulated daily series on the observed declining-day mask."""
    discharge = pd.Series(discharge)
    discharge.index = pd.DatetimeIndex(pd.to_datetime(discharge.index)).normalize()
    if days is None or days.empty:
        raise ValueError("the recession day mask is empty")
    per_winter = {}
    for label, group in days.groupby("winter", sort=False):
        dates = pd.DatetimeIndex(pd.to_datetime(group["date"]))
        values = pd.to_numeric(discharge.reindex(dates), errors="coerce").to_numpy(dtype=float)
        if np.isnan(values).any():
            missing = dates[np.isnan(values)]
            raise ValueError(f"the simulated discharge lacks {len(missing)} day(s) of winter {label} "
                             f"(first {missing[0]:%Y-%m-%d})")
        k, _ = log_linear_fit((dates - _label_start(label)).days, np.maximum(values, SIMULATED_DISCHARGE_FLOOR))
        per_winter[str(label)] = k
    return float(np.mean(list(per_winter.values()))), per_winter


def _read_daily_simulation(path: str, column: str) -> pd.Series:
    frame = pd.read_csv(path)
    frame.columns = [str(c).strip().lower() for c in frame.columns]
    column = str(column).strip().lower()
    if column not in frame.columns:
        raise ValueError(f"{path} has no column '{column}'")
    if {"year", "month", "day"} <= set(frame.columns):
        dates = pd.to_datetime(frame[["year", "month", "day"]])
    elif "date" in frame.columns:
        dates = pd.to_datetime(frame["date"])
    else:
        raise ValueError(f"{path} has no year, month, day or date columns")
    return pd.Series(pd.to_numeric(frame[column], errors="coerce").to_numpy(), index=pd.DatetimeIndex(dates))


def _read_sheet(obs_file, sheet):
    """pd.read_excel(obs_file, sheet_name=sheet) through the cached reader of utilities/calibration (the
    same DataFrame; a calibration run then neither parses the workbook again nor imports openpyxl)."""
    try:
        from utilities import calibration
    except ModuleNotFoundError:
        return pd.read_excel(obs_file, sheet_name=sheet)
    return calibration._read_excel(obs_file, sheet_name=sheet)


def write_simulated_recession(obs_file, observation_sheetname_date, simufiles_to_compare, output_folder):
    """simu_recession.csv (period, value<i>) for every rec<i> group of the run; None without one.

    rec<i> is paired with ('simu_recession.csv', 'value<i>'); k_sim is fitted on the
    same column of QAllDTS.csv over the observed declining days (sheet rec<i>_days).
    """
    groups = [(name, dates, pair) for (name, dates), pair in zip(observation_sheetname_date.items(),
                                                                  simufiles_to_compare)
              if is_recession_observation(name)]
    path = os.path.join(output_folder, SIMULATION_FILE)
    if os.path.exists(path):
        os.remove(path)  # never compare a previous run's value
    if not groups:
        return None
    discharge_file = os.path.join(output_folder, SIMULATED_DISCHARGE_FILE)
    rows: dict[str, dict] = {}
    for name, dates, (simufile, column) in groups:
        if os.path.basename(str(simufile)) != SIMULATION_FILE:
            raise ValueError(f"Observation '{name}' must be paired with {SIMULATION_FILE}, got {simufile}.")
        if not isinstance(dates, (list, tuple)) or len(dates) != 1:
            raise ValueError(f"Observation '{name}' must have one period label, got {dates!r}.")
        days = _read_sheet(obs_file, f"{name}{DAYS_SUFFIX}")
        try:
            k_sim, per_winter = simulated_recession(_read_daily_simulation(discharge_file, column), days)
        except ValueError as exc:
            raise ValueError(f"Cannot compute the simulated winter recession of '{name}': {exc}") from exc
        rows.setdefault(str(dates[0]).strip(), {})[str(column).strip().lower()] = k_sim
        print(f"Winter recession {name}: k_sim = {k_sim:.6g} 1/d over {len(per_winter)} winter(s)")
    frame = pd.DataFrame([{"period": period, **values} for period, values in rows.items()])
    frame.to_csv(path, index=False, float_format="%.10g")
    return path

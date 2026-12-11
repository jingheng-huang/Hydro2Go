"""Strict parsing of runoff observation files (discharge [m3/s]).

Layouts: ``year, month, day, value`` (daily), ``year, month, value`` (monthly), or one date column
plus ``value``. Negative and non-finite values are missing-value codes; non-numeric cells and
suspected positive codes (9999, 99999) are reported, never changed.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

import pandas as pd


@dataclass
class RunoffParsed:
    scale: str  # daily | monthly
    data: pd.DataFrame
    start: pd.Timestamp
    end: pd.Timestamp
    expected_count: int
    actual_count: int
    missing_ratio: float  # rows absent from the record
    nan_count: int = 0  # rows present but without a numeric value
    nan_ratio: float = 0.0  # nan_count / expected_count
    years_with_nan: tuple = ()
    mean_value: float = float("nan")  # mean of the valid values (m3/s)
    # Negative or non-finite values (missing-value codes such as -999) set to NaN; part of nan_count.
    sentinel_count: int = 0
    sentinel_values: tuple = ()
    date_note: str = ""  # how a single date column was interpreted
    # Non-empty cells that are not numbers, set to NaN; (row label, text) examples.
    non_numeric_count: int = 0
    non_numeric_examples: tuple = ()
    # Values >= 9998 far above the rest of the record (probable missing-value codes); reported only.
    suspect_code_values: tuple = ()
    suspect_code_count: int = 0

    def valid_years(self) -> tuple[int, int] | None:
        """(first, last) calendar year holding at least one valid value, or None."""
        valid = self.data.loc[self.data["value"].notna(), "year"]
        if valid.empty:
            return None
        return int(valid.min()), int(valid.max())


# Text cells that mean "no value" and are not reported as non-numeric.
_MISSING_TOKENS = {"", "na", "n/a", "nan", "null", "none", "-", "--", "missing", "<na>"}
# Values at or above this are candidates for a positive missing-value code ...
SUSPECT_CODE_MIN = 9998.0
# ... when they exceed this multiple of the 99.9 % quantile of the other values.
SUSPECT_CODE_FACTOR = 10.0


def _finalize_runoff_values(parsed: RunoffParsed) -> RunoffParsed:
    """Coerce values to numbers; negative, infinite and non-numeric values become NaN (zero stays valid)."""
    data = parsed.data.copy()
    raw = data["value"]
    values = pd.to_numeric(raw, errors="coerce").astype(float)
    text = raw.map(lambda v: "" if pd.isna(v) else str(v).strip())
    non_numeric = values.isna() & ~text.str.lower().isin(_MISSING_TOKENS)
    parsed.non_numeric_count = int(non_numeric.sum())
    parsed.non_numeric_examples = tuple(
        (_row_label(data, index), text[index]) for index in list(data.index[non_numeric])[:5]
    )
    sentinel_mask = (values < 0) | values.isin([float("inf"), float("-inf")])
    parsed.sentinel_count = int(sentinel_mask.sum())
    parsed.sentinel_values = tuple(sorted({float(v) for v in values[sentinel_mask]}))
    data["value"] = values.mask(sentinel_mask)
    nan_mask = data["value"].isna()
    parsed.data = data
    parsed.nan_count = int(nan_mask.sum())
    parsed.nan_ratio = parsed.nan_count / parsed.expected_count if parsed.expected_count else 0.0
    parsed.years_with_nan = tuple(sorted(int(y) for y in data.loc[nan_mask, "year"].unique()))
    parsed.mean_value = float(data["value"].mean()) if (~nan_mask).any() else float("nan")
    high = data["value"] >= SUSPECT_CODE_MIN
    rest = data.loc[~high & ~nan_mask, "value"]
    if high.any() and not rest.empty:
        limit = float(rest.quantile(0.999)) * SUSPECT_CODE_FACTOR
        suspect = data.loc[high & (data["value"] > limit), "value"]
        parsed.suspect_code_values = tuple(sorted({float(v) for v in suspect}))
        parsed.suspect_code_count = int(len(suspect))
    return parsed


def _row_label(data: pd.DataFrame, index) -> str:
    """Time label of a row (for messages): YYYY-MM-DD, YYYY-MM or the row number."""
    row = data.loc[index]
    try:
        if "day" in data.columns and pd.notna(row.get("day")):
            return f"{int(row['year'])}-{int(row['month']):02d}-{int(row['day']):02d}"
        if "month" in data.columns and pd.notna(row.get("month")):
            return f"{int(row['year'])}-{int(row['month']):02d}"
    except (TypeError, ValueError, KeyError):
        pass
    return f"row {index}"


# A runoff record with more than this share of its calibration window missing
# (absent rows plus rows without a value) is reported loudly.
RUNOFF_WINDOW_MISSING_WARNING = 0.5


def runoff_window_coverage(
    parsed: RunoffParsed,
    window_years: tuple[int, int] | None = None,
    label: str | None = None,
) -> dict[str, object]:
    """Share of time steps without a valid value inside window_years (inclusive), else the record span."""
    if window_years is not None:
        start = pd.Timestamp(year=int(window_years[0]), month=1, day=1)
        end = pd.Timestamp(year=int(window_years[1]), month=12, day=31)
        label = label or f"{int(window_years[0])}-{int(window_years[1])} (runoff_yrs)"
    else:
        start, end = parsed.start, parsed.end
        label = label or f"{start:%Y-%m-%d} to {end:%Y-%m-%d} (record span)"
    data = parsed.data
    if parsed.scale == "daily":
        expected = len(pd.date_range(start.normalize(), end.normalize(), freq="D"))
        dates = pd.to_datetime(data[["year", "month", "day"]], errors="coerce")
    else:
        expected = len(pd.period_range(start.to_period("M"), end.to_period("M"), freq="M"))
        dates = pd.to_datetime({"year": data["year"], "month": data["month"], "day": 1}, errors="coerce")
        start = start.replace(day=1)
    inside = (dates >= start.normalize()) & (dates <= end)
    valid = int((inside & data["value"].notna()).sum())
    missing_ratio = 1.0 - valid / expected if expected else 1.0
    return {
        "window": label,
        "expected_count": int(expected),
        "valid_count": valid,
        "missing_ratio": float(missing_ratio),
    }


def _looks_monthly(dates: pd.Series) -> bool:
    """One time stamp per calendar month, at least 20 days apart, on month ends or one or two fixed days."""
    dates = pd.to_datetime(dates).sort_values().reset_index(drop=True)
    if dates.empty:
        return False
    if dates.dt.to_period("M").duplicated().any():
        return False
    if len(dates) == 1:
        day = int(dates.iloc[0].day)
        return day == 1 or day >= 28
    if dates.diff().dropna().min() < pd.Timedelta(days=20):
        return False
    return bool(dates.dt.is_month_end.all() or dates.dt.day.nunique() <= 2)


# Optional time of day and an optional time-zone suffix (Z, +06:00, -0500). The
# calendar date is read as written; the zone does not shift it to another day.
_TIME_SUFFIX = r"(?:[ T](\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?(?:\s*(?:Z|[+-]\d{2}(?::?\d{2})?))?)?"
_ISO_DATE_RE = re.compile(r"^(\d{4})[-/.](\d{1,2})(?:[-/.](\d{1,2}))?" + _TIME_SUFFIX + r"$")
_DMY_OR_MDY_RE = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})" + _TIME_SUFFIX + r"$")
_COMPACT_DATE_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
_DATE_FORMAT_HELP = (
    "Use ISO dates (YYYY-MM-DD, or YYYY-MM for monthly data), or separate "
    "year, month, day columns (year, month for monthly data)."
)
_LAYOUT_HELP = (
    "Keep two columns, a date column and 'value' (discharge in m3/s), or the columns "
    "year, month, day, value (year, month, value for monthly data); remove other columns "
    "such as flags or station names."
)


def _date_cell_text(value: object) -> str:
    if isinstance(value, (pd.Timestamp,)) or hasattr(value, "strftime"):
        try:
            return pd.Timestamp(value).strftime("%Y-%m-%d %H:%M:%S")
        except (TypeError, ValueError):
            pass
    text = str(value).strip()
    if re.fullmatch(r"\d{8}\.0+", text):  # 20010131 read as a float
        text = text.split(".")[0]
    return text


def _timestamps_from_parts(year, month, day, hour, minute, second) -> pd.Series:
    def number(part, default=None):
        if part is None:
            return default
        values = pd.to_numeric(part)
        return values if default is None else values.fillna(default)

    parts = pd.DataFrame(
        {
            "year": number(year),
            "month": number(month),
            "day": number(day),
            "hour": number(hour, 0),
            "minute": number(minute, 0),
            "second": number(second, 0),
        },
        index=year.index,
    )
    return pd.to_datetime(parts, errors="coerce")


def parse_runoff_date_column(raw: pd.Series, runoff_path: str) -> tuple[pd.Series, bool, str]:
    """(timestamps, month_only, note) of a date column; DD/MM or MM/DD only when a field above 12 proves the order."""
    if pd.api.types.is_datetime64_any_dtype(raw):
        dates = pd.to_datetime(raw)
        if dates.isna().any():
            raise ValueError(f"Unable to parse date column in runoff file (empty date cells): {runoff_path}")
        return dates, False, ""

    text = raw.map(_date_cell_text)
    if (text == "").any() or raw.isna().any():
        raise ValueError(f"Unable to parse date column in runoff file (empty date cells): {runoff_path}")

    iso = text.str.extract(_ISO_DATE_RE)
    if iso[0].notna().all():
        month_only = bool(iso[2].isna().all())
        if iso[2].isna().any() and not month_only:
            raise ValueError(
                f"Runoff file {runoff_path}: the date column mixes YYYY-MM and YYYY-MM-DD values. "
                + _DATE_FORMAT_HELP
            )
        day = iso[2].fillna("1")
        dates = _timestamps_from_parts(iso[0], iso[1], day, iso[3], iso[4], iso[5])
        bad = text[dates.isna()]
        if not bad.empty:
            raise ValueError(
                f"Runoff file {runoff_path}: invalid dates in the date column, e.g. {bad.iloc[0]!r}. "
                + _DATE_FORMAT_HELP
            )
        note = ""
        # Only cells with a time of day can carry a zone suffix ("2001-01-31" ends in "-31").
        zoned = iso[3].notna() & text.str.contains(r"\d(?:\s*Z|\s*[+-]\d{2}(?::?\d{2})?)$", regex=True)
        if zoned.any():
            note = "time-zone suffix ignored; calendar dates read as written"
        return dates, month_only, note

    compact = text.str.extract(_COMPACT_DATE_RE)
    if compact[0].notna().all():
        dates = _timestamps_from_parts(compact[0], compact[1], compact[2], None, None, None)
        if dates.isna().any():
            raise ValueError(
                f"Runoff file {runoff_path}: invalid YYYYMMDD dates, e.g. {text[dates.isna()].iloc[0]!r}. "
                + _DATE_FORMAT_HELP
            )
        return dates, False, "date column read as YYYYMMDD"

    dmy = text.str.extract(_DMY_OR_MDY_RE)
    if dmy[0].notna().all():
        first = pd.to_numeric(dmy[0])
        second = pd.to_numeric(dmy[1])
        first_is_day = bool((first > 12).any())
        second_is_day = bool((second > 12).any())
        example = text.iloc[0]
        if first_is_day and second_is_day:
            raise ValueError(
                f"Runoff file {runoff_path}: the date column mixes day/month orders "
                f"(both fields exceed 12 in different rows, e.g. {example!r}). " + _DATE_FORMAT_HELP
            )
        if not first_is_day and not second_is_day:
            month_start = _month_start_order(first, second, dmy[2])
            if month_start is None:
                raise ValueError(
                    f"Runoff file {runoff_path}: ambiguous dates such as {example!r} could be "
                    "day/month/year or month/day/year, and no value above 12 settles the order. "
                    "The order is not guessed. " + _DATE_FORMAT_HELP
                )
            day, month, order = (dmy[1], dmy[0], "MM/01/YYYY") if month_start == "mdy" else (dmy[0], dmy[1], "01/MM/YYYY")
            dates = _timestamps_from_parts(dmy[2], month, day, dmy[3], dmy[4], dmy[5])
            if dates.isna().any() or not _looks_monthly(dates):
                raise ValueError(
                    f"Runoff file {runoff_path}: ambiguous dates such as {example!r} could be "
                    "day/month/year or month/day/year, and no value above 12 settles the order. "
                    "The order is not guessed. " + _DATE_FORMAT_HELP
                )
            note = (f"date order {order}: one field is 01 in every row and the other runs through the "
                    "months, so the stamps are read as month-start monthly data")
            print(f"Runoff file {runoff_path}: {note}. ISO dates (YYYY-MM-DD) are recommended.")
            return dates, True, note
        if first_is_day:
            day, month, order = dmy[0], dmy[1], "DD/MM/YYYY"
        else:
            day, month, order = dmy[1], dmy[0], "MM/DD/YYYY"
        dates = _timestamps_from_parts(dmy[2], month, day, dmy[3], dmy[4], dmy[5])
        if dates.isna().any():
            raise ValueError(
                f"Runoff file {runoff_path}: invalid {order} dates, e.g. {text[dates.isna()].iloc[0]!r}. "
                + _DATE_FORMAT_HELP
            )
        note = f"date order {order} (proven by day values above 12)"
        print(f"Runoff file {runoff_path}: {note}. ISO dates (YYYY-MM-DD) are recommended.")
        return dates, False, note

    if text.str.contains(r"[A-Za-z]{3,}").all():
        # Written month names (31-Jan-2001, Jan 2001, 2001-Jan-31) are unambiguous.
        dates = pd.to_datetime(text, errors="coerce", format="mixed")
        if dates.notna().all():
            return dates, False, "date column with written month names"

    raise ValueError(
        f"Unable to parse date column in runoff file {runoff_path} (e.g. {text.iloc[0]!r}). "
        + _DATE_FORMAT_HELP
    )


def _month_start_order(first: pd.Series, second: pd.Series, year: pd.Series) -> str | None:
    """'mdy' / 'dmy' when the stamps can only be month-start monthly data, else None."""
    first_one = bool((first == 1).all())
    second_one = bool((second == 1).all())
    if second_one and not first_one and first.nunique() > 1:
        order, varying = "mdy", first
    elif first_one and not second_one and second.nunique() > 1:
        order, varying = "dmy", second
    else:
        return None
    # The other reading: every stamp in January, the varying field as the day.
    january = pd.to_datetime(
        pd.DataFrame({"year": pd.to_numeric(year), "month": 1, "day": pd.to_numeric(varying)}),
        errors="coerce",
    )
    if january.notna().all() and len(january) > 1 and (january.diff().dropna() == pd.Timedelta(days=1)).all():
        return None
    return order


def _csv_separator(runoff_path: str) -> str:
    """Delimiter of a CSV from its header line: ',' unless only ';' or tabs separate the names."""
    with open(runoff_path, "r", encoding="utf-8-sig", errors="replace") as handle:
        header = handle.readline()
    if "," in header:
        return ","
    if ";" in header:
        return ";"
    if "\t" in header:
        return "\t"
    return ","


def load_runoff(runoff_path: str) -> pd.DataFrame:
    """Read a runoff file (.csv, .xlsx, .xls) as a DataFrame; blank rows are dropped later."""
    if not os.path.exists(runoff_path):
        raise FileNotFoundError(f"Runoff file not found: {runoff_path}")

    ext = os.path.splitext(runoff_path)[1].lower()
    if ext == ".csv":
        return pd.read_csv(runoff_path, sep=_csv_separator(runoff_path), encoding="utf-8-sig")
    if ext == ".xlsx":
        return pd.read_excel(runoff_path)
    if ext == ".xls":
        try:
            return pd.read_excel(runoff_path, engine="xlrd")
        except ImportError as exc:
            raise ImportError(
                "Reading .xls runoff files requires xlrd. Install it in the "
                "active environment, for example: conda install -n hydro2go -c "
                "conda-forge xlrd"
            ) from exc
    raise ValueError(f"Unsupported runoff file format: {runoff_path}")


def parse_runoff_df(df: pd.DataFrame, runoff_path: str) -> RunoffParsed:
    """Layout, dates and values of a runoff table (see the module docstring)."""
    return _finalize_runoff_values(_parse_runoff_layout(df, runoff_path))


def parse_runoff_file(runoff_path: str) -> RunoffParsed:
    return parse_runoff_df(load_runoff(runoff_path), runoff_path)


def _normalize_columns(df: pd.DataFrame) -> dict[str, str]:
    return {str(col).strip().lower(): col for col in df.columns}


def _bad_rows_text(df: pd.DataFrame, bad_mask: pd.Series, columns: list[str]) -> str:
    """'row 12: 2001, 2, 30' for the first 5 rows of bad_mask (row = spreadsheet line, header = 1)."""
    rows = []
    for index in list(df.index[bad_mask])[:5]:
        cells = ", ".join("<blank>" if pd.isna(df.at[index, c]) else str(df.at[index, c]).strip() for c in columns)
        rows.append(f"row {int(index) + 2}: {cells}")
    more = f" (and {int(bad_mask.sum()) - 5} more)" if int(bad_mask.sum()) > 5 else ""
    return "; ".join(rows) + more


def _parse_runoff_layout(df: pd.DataFrame, runoff_path: str) -> RunoffParsed:
    df = df.dropna(how="all")  # trailing blank spreadsheet rows
    if df.empty:
        raise ValueError(f"Runoff file has no data rows: {runoff_path}")
    colmap = _normalize_columns(df)
    columns = [str(c).strip() for c in df.columns]
    if "value" not in colmap:
        raise ValueError(
            f"Runoff file missing 'value' column: {runoff_path} (columns found: {columns}). "
            "Name the discharge column 'value' (m3/s). " + _LAYOUT_HELP
        )

    value_col = colmap["value"]

    has_year = "year" in colmap
    has_month = "month" in colmap
    has_day = "day" in colmap

    if has_year and has_month and has_day:
        out = df[[colmap["year"], colmap["month"], colmap["day"], value_col]].copy()
        out.columns = ["year", "month", "day", "value"]
        blank = out[["year", "month", "day"]].isna().any(axis=1)
        if blank.any():
            raise ValueError(
                f"Runoff file {runoff_path}: year, month or day is blank in "
                f"{_bad_rows_text(out, blank, ['year', 'month', 'day'])}. Fill or delete these rows."
            )
        out["date"] = pd.to_datetime(
            {"year": pd.to_numeric(out["year"], errors="coerce"),
             "month": pd.to_numeric(out["month"], errors="coerce"),
             "day": pd.to_numeric(out["day"], errors="coerce")},
            errors="coerce",
        )
        bad = out["date"].isna()
        if bad.any():
            raise ValueError(
                f"Runoff file {runoff_path}: invalid year/month/day in "
                f"{_bad_rows_text(out, bad, ['year', 'month', 'day'])} (a date that does not exist, "
                "or text in a date column)."
            )
        out[["year", "month", "day"]] = out[["year", "month", "day"]].astype(int)
        if out.duplicated(subset=["date"]).any():
            raise ValueError(f"Duplicate daily timestamps detected in runoff file: {runoff_path}")
        out = out.sort_values("date").reset_index(drop=True)

        expected_idx = pd.date_range(start=out["date"].iloc[0], end=out["date"].iloc[-1], freq="D")
        expected_count = len(expected_idx)
        actual_count = len(out)
        if actual_count > expected_count:
            raise ValueError(f"Daily record count is abnormal in runoff file: {runoff_path}")

        return RunoffParsed(
            scale="daily",
            data=out[["year", "month", "day", "value"]],
            start=out["date"].iloc[0],
            end=out["date"].iloc[-1],
            expected_count=expected_count,
            actual_count=actual_count,
            missing_ratio=(expected_count - actual_count) / expected_count,
        )

    if has_year and has_month:
        out = df[[colmap["year"], colmap["month"], value_col]].copy()
        out.columns = ["year", "month", "value"]
        blank = out[["year", "month"]].isna().any(axis=1)
        if blank.any():
            raise ValueError(
                f"Runoff file {runoff_path}: year or month is blank in "
                f"{_bad_rows_text(out, blank, ['year', 'month'])}. Fill or delete these rows."
            )
        year = pd.to_numeric(out["year"], errors="coerce")
        month = pd.to_numeric(out["month"], errors="coerce")
        bad = year.isna() | month.isna() | (month < 1) | (month > 12) | (year != year.round()) | (month != month.round())
        if bad.any():
            raise ValueError(
                f"Runoff file {runoff_path}: invalid year/month in "
                f"{_bad_rows_text(out, bad, ['year', 'month'])} (month must be 1-12)."
            )
        out["year"] = year.astype(int)
        out["month"] = month.astype(int)
        out["period"] = pd.to_datetime(
            {"year": out["year"], "month": out["month"], "day": 1}
        ).dt.to_period("M")
        if out.duplicated(subset=["period"]).any():
            raise ValueError(f"Duplicate monthly timestamps detected in runoff file: {runoff_path}")
        out = out.sort_values("period").reset_index(drop=True)

        expected_idx = pd.period_range(start=out["period"].iloc[0], end=out["period"].iloc[-1], freq="M")
        expected_count = len(expected_idx)
        actual_count = len(out)
        if actual_count > expected_count:
            raise ValueError(f"Monthly record count is abnormal in runoff file: {runoff_path}")

        return RunoffParsed(
            scale="monthly",
            data=out[["year", "month", "value"]],
            start=out["period"].iloc[0].to_timestamp(),
            end=out["period"].iloc[-1].to_timestamp(),
            expected_count=expected_count,
            actual_count=actual_count,
            missing_ratio=(expected_count - actual_count) / expected_count,
        )

    if has_year or has_month or has_day:
        raise ValueError(
            f"Runoff file {runoff_path} has columns {columns}: year, month, day (daily) or year, month "
            "(monthly) must all be present. " + _LAYOUT_HELP
        )

    # Type C: one date column + value
    non_value_cols = [c for c in df.columns if c != value_col]
    if len(non_value_cols) != 1:
        raise ValueError(
            f"Unable to recognize runoff time columns in file: {runoff_path} (columns found: {columns}). "
            + _LAYOUT_HELP
        )

    date_col = non_value_cols[0]
    out = df[[date_col, value_col]].copy()
    out.columns = ["date_raw", "value"]
    out["date"], month_only, date_note = parse_runoff_date_column(out["date_raw"], runoff_path)

    out["year"] = out["date"].dt.year
    out["month"] = out["date"].dt.month
    out["day"] = out["date"].dt.day

    # Monthly when the stamps are YYYY-MM, or one regular stamp per month
    # (month-end or a fixed day of the month).
    monthly_candidate = month_only or _looks_monthly(out["date"])

    if monthly_candidate:
        if out.duplicated(subset=["year", "month"]).any():
            raise ValueError(f"Duplicate monthly timestamps detected in runoff file: {runoff_path}")
        if not month_only and not (out["day"] == 1).all():
            print(
                f"Runoff file {runoff_path}: one date per month (e.g. {out['date'].iloc[0]:%Y-%m-%d}); "
                "read as monthly (year, month) data."
            )
            date_note = "; ".join(x for x in (date_note, "monthly stamps not on day 1 read as monthly") if x)
        out = out.sort_values(["year", "month"]).reset_index(drop=True)
        start_period = pd.Period(year=int(out["year"].iloc[0]), month=int(out["month"].iloc[0]), freq="M")
        end_period = pd.Period(year=int(out["year"].iloc[-1]), month=int(out["month"].iloc[-1]), freq="M")
        expected_idx = pd.period_range(start=start_period, end=end_period, freq="M")
        expected_count = len(expected_idx)
        actual_count = len(out)
        if actual_count > expected_count:
            raise ValueError(f"Monthly record count is abnormal in runoff file: {runoff_path}")

        return RunoffParsed(
            scale="monthly",
            data=out[["year", "month", "value"]],
            start=start_period.to_timestamp(),
            end=end_period.to_timestamp(),
            expected_count=expected_count,
            actual_count=actual_count,
            missing_ratio=(expected_count - actual_count) / expected_count,
            date_note=date_note,
        )

    if out.duplicated(subset=["date"]).any():
        raise ValueError(f"Duplicate daily timestamps detected in runoff file: {runoff_path}")
    out = out.sort_values("date").reset_index(drop=True)
    expected_idx = pd.date_range(start=out["date"].iloc[0], end=out["date"].iloc[-1], freq="D")
    expected_count = len(expected_idx)
    actual_count = len(out)
    if actual_count > expected_count:
        raise ValueError(f"Daily record count is abnormal in runoff file: {runoff_path}")

    return RunoffParsed(
        scale="daily",
        data=out[["year", "month", "day", "value"]],
        start=out["date"].iloc[0],
        end=out["date"].iloc[-1],
        expected_count=expected_count,
        actual_count=actual_count,
        missing_ratio=(expected_count - actual_count) / expected_count,
        date_note=date_note,
    )


def runoff_value_warnings(parsed: RunoffParsed, label: str) -> list[str]:
    """Messages about non-numeric cells and suspected positive missing-value codes."""
    messages = []
    if parsed.non_numeric_count:
        shown = ", ".join(f"{when}: {text!r}" for when, text in parsed.non_numeric_examples)
        messages.append(
            f"WARNING: runoff of {label} has {parsed.non_numeric_count} non-empty cell(s) that are not numbers "
            f"and are treated as missing (e.g. {shown}). Thousands separators ('1,234') and text are not read."
        )
    if parsed.suspect_code_count:
        codes = ", ".join(f"{v:g}" for v in parsed.suspect_code_values[:5])
        messages.append(
            f"WARNING: runoff of {label} has {parsed.suspect_code_count} value(s) >= {SUSPECT_CODE_MIN:g} far above "
            f"the rest of the record ({codes}); they look like missing-value codes but are kept as discharge. "
            "Replace them with blanks or a negative code (e.g. -999) if they are not real."
        )
    return messages

"""User glacier mass balance observations (outlet table column use_own_gmb_obs).

Standard library only, so the website can validate uploads with it. One row per glacier, one column
per period:

    RGIId,2010,2010_err,2011,2000-2005,2000-2005_err
    RGI60-13.10707,-0.52,0.2,-0.61,,
    RGI60-13.14830,,,,-0.35,0.15

- First column: RGI 6.0 (RGI60-RR.NNNNN) or RGI 7.0 (RGI2000-v7.0-G-RR-NNNNN) id of the model's
  outlines, each glacier once.
- "YYYY" is one calendar year, "Y0-Y1" the mean of the calendar years Y0..Y1-1; values are annual
  rates [m w.e. yr-1], blank = no observation.
- Optional "<period>_err" [m w.e. yr-1]: the calibration deadband +/- err (default DEFAULT_ERR).
- Columns "name" and "notes" are ignored.

Each glacier becomes its own observation group gmb1, gmb2, ... (table order).
"""
import csv
import io
import math
import re
from collections import OrderedDict
from pathlib import Path

DEFAULT_ERR = 0.0  # m w.e. per year when the table gives none: no deadband
MAX_ABS_VALUE = 10.0  # m w.e. per year; larger values are unit errors
IGNORED_COLUMNS = {"name", "notes"}
RGI6_RE = re.compile(r"^RGI60-(\d{2})\.(\d{5})$", re.IGNORECASE)
RGI7_RE = re.compile(r"^RGI2000-v7\.0-G-(\d{2})-(\d{5})$", re.IGNORECASE)
INVENTORY_LABELS = {"rgi6": "RGI 6.0", "rgi7": "RGI 7.0"}
_YEAR_RE = re.compile(r"^(\d{4})$")
_PERIOD_RE = re.compile(r"^(\d{4})\s*-\s*(\d{4})$")


class OwnGmbError(ValueError):
    """The user GMB table cannot be used; the message names the cell."""


def canonical_id(text):
    """(inventory, RGI id in its standard spelling) of an RGI 6.0 / 7.0 id, None for another text."""
    text = str(text).strip()
    match = RGI6_RE.match(text)
    if match:
        return "rgi6", f"RGI60-{match.group(1)}.{match.group(2)}"
    match = RGI7_RE.match(text)
    if match:
        return "rgi7", f"RGI2000-v7.0-G-{match.group(1)}-{match.group(2)}"
    return None


def table_inventory(table):
    """'rgi6' or 'rgi7': the inventory of a parsed table (parse_rows keeps one inventory per table)."""
    return canonical_id(next(iter(table)))[0]


def _period(header):
    text = str(header).strip()
    match = _YEAR_RE.match(text)
    if match:
        start = int(match.group(1))
        return start, start + 1
    match = _PERIOD_RE.match(text)
    if match:
        start, end = int(match.group(1)), int(match.group(2))
        if end <= start:
            raise OwnGmbError(f"Period column '{text}': the end year must be after the start year.")
        return start, end
    return None


def _number(text, where):
    try:
        value = float(str(text).strip())
    except ValueError as exc:
        raise OwnGmbError(f"{where}: '{text}' is not a number.") from exc
    if not math.isfinite(value):
        raise OwnGmbError(f"{where}: the value must be finite.")
    return value


def parse_rows(header, rows):
    """{RGI id: [{period, start, end, value, err}, ...]} in table order; raises OwnGmbError."""
    header = [str(h).strip() for h in header]
    if len(header) < 2:
        raise OwnGmbError("The GMB table needs an RGIId column and at least one period column.")
    columns = {}  # index -> (kind, period label, start, end)
    seen = set()
    for index, name in enumerate(header[1:], start=1):
        if not name or name.lower() in IGNORED_COLUMNS:
            continue
        is_err = name.lower().endswith("_err")
        span = _period(name[:-4] if is_err else name)
        if span is None:
            raise OwnGmbError(f"Column '{name}' is not a period: use YYYY, YYYY-YYYY or <period>_err.")
        label = f"{span[0]}-{span[1]}"
        key = (label, is_err)
        if key in seen:
            raise OwnGmbError(f"Period {label} has two {'error' if is_err else 'value'} columns.")
        seen.add(key)
        columns[index] = ("err" if is_err else "value", label, span[0], span[1])
    labels = {label for kind, label, _, _ in columns.values() if kind == "value"}
    for kind, label, _, _ in columns.values():
        if kind == "err" and label not in labels:
            raise OwnGmbError(f"Column {label}_err has no value column {label}.")
    result = OrderedDict()
    inventory = None
    for line, row in enumerate(rows, start=2):
        cells = [str(c).strip() if c is not None else "" for c in row]
        if not any(cells):
            continue
        parsed = canonical_id(cells[0] if cells else "")
        if parsed is None:
            raise OwnGmbError(f"Row {line}: '{cells[0] if cells else ''}' is not an RGI 6.0 or RGI 7.0 id "
                              "(RGI60-13.10707 or RGI2000-v7.0-G-13-10707).")
        row_inventory, rgi = parsed
        if inventory is None:
            inventory = row_inventory
        elif row_inventory != inventory:
            raise OwnGmbError(f"Row {line}: {rgi} is an {INVENTORY_LABELS[row_inventory]} id, but the table started "
                              f"with {INVENTORY_LABELS[inventory]} ids; one table uses one inventory.")
        if rgi in result:
            raise OwnGmbError(f"Row {line}: {rgi} appears twice; put all its periods in one row.")
        values, errors = {}, {}
        for index, (kind, label, start, end) in columns.items():
            text = cells[index] if index < len(cells) else ""
            if not text:
                continue
            number = _number(text, f"Row {line} ({rgi}), column {header[index]}")
            if kind == "value":
                if abs(number) > MAX_ABS_VALUE:
                    raise OwnGmbError(f"Row {line} ({rgi}), period {label}: {number:g} m w.e./yr is not plausible; "
                                      "values are annual rates in m w.e. per year.")
                values[label] = (start, end, number)
            else:
                if number < 0:
                    raise OwnGmbError(f"Row {line} ({rgi}), {label}_err: the uncertainty cannot be negative.")
                errors[label] = number
        for label in errors:
            if label not in values:
                raise OwnGmbError(f"Row {line} ({rgi}): {label}_err is given without a {label} value.")
        records = sorted(({"period": label, "start": s, "end": e, "value": v,
                           "err": errors.get(label, DEFAULT_ERR)} for label, (s, e, v) in values.items()),
                         key=lambda r: (r["start"], r["end"]))
        starts = [r["start"] for r in records]
        duplicate = sorted({s for s in starts if starts.count(s) > 1})
        if duplicate:
            raise OwnGmbError(f"Row {line} ({rgi}): several periods start in {duplicate[0]}; one glacier can have "
                              "only one period per start year (the calibration dates a period by its start).")
        if records:
            result[rgi] = records
    if not result:
        raise OwnGmbError("The GMB table has no values.")
    return result


def read_text(text):
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    if not rows:
        raise OwnGmbError("The GMB table is empty.")
    return parse_rows(rows[0], rows[1:])


def read_table(path):
    """Parse a CSV (or, with pandas, an .xlsx) GMB table."""
    path = Path(path)
    if not path.is_file():
        raise OwnGmbError(f"use_own_gmb_obs file not found: {path}")
    if path.suffix.lower() in {".xlsx", ".xls"}:
        import pandas as pd
        frame = pd.read_excel(path, dtype=str).fillna("")
        return parse_rows(list(frame.columns), frame.values.tolist())
    return read_text(path.read_text(encoding="utf-8-sig"))


def year_span(table):
    """(first, last) calendar year covered by the table."""
    return (min(r["start"] for records in table.values() for r in records),
            max(r["end"] - 1 for records in table.values() for r in records))

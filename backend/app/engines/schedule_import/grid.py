"""Find schedule grids in a workbook and extract their cells. Read-only; macros are never loaded.

Layouts:

* ``days_rows``   one row per day (a date column), one column per person, values in the cells;
* ``people_rows`` one row per person, one column per day (a date or day-number header row);
* ``long_list``   one row per (day, person) with a value column.

``people_rows`` is detected by running the ``days_rows`` detector on the transposed sheet.
"""

from __future__ import annotations

import datetime as dt
import warnings
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.utils import get_column_letter as L

MAX_ROWS = 5000
MAX_COLS = 400
MIN_DAYS = 7
MAX_ROW_GAP = 4     # separator rows allowed inside a date axis (week headings)
MAX_DAY_STEP = 21   # largest calendar step between consecutive axis dates (holiday weeks may be missing)
HEADER_SEARCH = 8   # rows above the first day searched for person labels

UNKNOWN = object()  # formula cell without a cached value

_WEEKDAYS = {
    "måndag", "mån", "må", "tisdag", "tis", "ti", "onsdag", "ons", "on", "torsdag", "tors", "tor", "to",
    "fredag", "fre", "fr", "lördag", "lör", "lö", "söndag", "sön", "sö",
    "monday", "mon", "mo", "tuesday", "tue", "tu", "wednesday", "wed", "we", "thursday", "thu", "th",
    "friday", "fri", "saturday", "sat", "sa", "sunday", "sun", "su",
}


# ------------------------------------------------------------------ reading
def cell_text(v: Any) -> str | None:
    """Normalised text of a body cell; None when empty."""
    if v is None:
        return None
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, dt.datetime):
        return v.date().isoformat() if v.time() == dt.time() else v.isoformat(timespec="minutes")
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()[:5] if isinstance(v, dt.time) else v.isoformat()
    s = str(v).strip()
    return s or None


def as_date(v: Any) -> dt.date | None:
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    return None


def as_day_number(v: Any) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str) and v.strip().isdigit() and len(v.strip()) <= 3:
        return int(v.strip())
    return None


def is_label(v: Any) -> bool:
    return isinstance(v, str) and bool(v.strip()) and as_day_number(v) is None


@dataclass
class Sheet:
    name: str
    state: str
    rows: list[list[Any]]           # values (cached results), padded, 0-based
    unknown: set[tuple[int, int]]   # 0-based (row, col) formula cells without a cached value (or cached as "")
    truncated: bool
    formulas: set[tuple[int, int]] = field(default_factory=set)  # every formula cell, cached or not
    # 0-based cells of ``unknown`` whose cached result is empty text: a known value elsewhere in WorkForge, kept
    # unknown here on purpose so that a formula returning "" never becomes a day off without confirmation
    empty_text: set[tuple[int, int]] = field(default_factory=set)

    @property
    def nrows(self) -> int:
        return len(self.rows)

    @property
    def ncols(self) -> int:
        return len(self.rows[0]) if self.rows else 0


def open_books(path: Path) -> tuple[Any, Any]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        values = openpyxl.load_workbook(path, read_only=True, data_only=True, keep_vba=False)
        formulas = openpyxl.load_workbook(path, read_only=True, data_only=False, keep_vba=False)
    return values, formulas


def sheet_states(path: Path) -> dict[str, str]:
    """Sheet name -> visible | hidden | veryHidden, read from xl/workbook.xml."""
    import zipfile
    from xml.etree import ElementTree as ET

    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    try:
        with zipfile.ZipFile(path) as z:
            root = ET.fromstring(z.read("xl/workbook.xml"))
    except (KeyError, zipfile.BadZipFile, ET.ParseError):
        return {}
    return {s.get("name", ""): s.get("state", "visible") for s in root.iter(f"{ns}sheet")}


def read_sheet(values_wb: Any, formulas_wb: Any, name: str, state: str = "visible",
               empty_text_cells: set[tuple[int, int]] | None = None) -> Sheet:
    """``empty_text_cells``: 1-based (row, col) formula cells cached as empty text (cached_values)."""
    ws = values_wb[name]
    max_row = min(ws.max_row or 0, MAX_ROWS)
    max_col = min(ws.max_column or 0, MAX_COLS)
    truncated = (ws.max_row or 0) > MAX_ROWS or (ws.max_column or 0) > MAX_COLS
    rows: list[list[Any]] = []
    if max_row and max_col:
        for row in ws.iter_rows(min_row=1, max_row=max_row, max_col=max_col, values_only=True):
            r = list(row)
            if len(r) < max_col:
                r.extend([None] * (max_col - len(r)))
            rows.append(r)
    unknown: set[tuple[int, int]] = set()
    formulas: set[tuple[int, int]] = set()
    empty: set[tuple[int, int]] = set()
    if rows:
        fws = formulas_wb[name]
        for i, row in enumerate(fws.iter_rows(min_row=1, max_row=max_row, max_col=max_col, values_only=True)):
            for j, v in enumerate(row):
                if v is None:
                    continue
                if (isinstance(v, str) and v.startswith("=")) or type(v).__name__ in ("ArrayFormula",
                                                                                     "DataTableFormula"):
                    formulas.add((i, j))
                    if rows[i][j] is None:
                        unknown.add((i, j))
                        if empty_text_cells and (i + 1, j + 1) in empty_text_cells:
                            empty.add((i, j))
    return Sheet(name, state, rows, unknown, truncated, formulas, empty)


def transpose(sheet: Sheet) -> Sheet:
    cols = [list(c) for c in zip(*sheet.rows)] if sheet.rows else []
    return Sheet(sheet.name, sheet.state, cols, {(j, i) for i, j in sheet.unknown}, sheet.truncated,
                 {(j, i) for i, j in sheet.formulas}, {(j, i) for i, j in sheet.empty_text})


# ------------------------------------------------------------------ axis detection
@dataclass
class Axis:
    kind: str                 # dates | day_numbers
    index: int                # 0-based column (in the oriented grid)
    cells: list[int]          # 0-based rows carrying a day, in order
    days: list[Any]           # date or day number per cell


def _runs(col: list[Any], conv: Any, ok_step: Any) -> list[tuple[list[int], list[Any]]]:
    out: list[tuple[list[int], list[Any]]] = []
    rows: list[int] = []
    vals: list[Any] = []
    for i, v in enumerate(col):
        d = conv(v)
        if d is None:
            if rows and i - rows[-1] > MAX_ROW_GAP:
                out.append((rows, vals))
                rows, vals = [], []
            continue
        if rows and (i - rows[-1] > MAX_ROW_GAP or not ok_step(vals[-1], d)):
            out.append((rows, vals))
            rows, vals = [], []
        rows.append(i)
        vals.append(d)
    if rows:
        out.append((rows, vals))
    return out


def find_axes(sheet: Sheet) -> list[Axis]:
    axes: list[Axis] = []
    for j in range(sheet.ncols):
        col = [r[j] for r in sheet.rows]
        for rows, vals in _runs(col, as_date, lambda a, b: 0 < (b - a).days <= MAX_DAY_STEP):
            if len(rows) >= MIN_DAYS:
                axes.append(Axis("dates", j, rows, vals))
        for rows, vals in _runs(col, as_day_number, lambda a, b: b == a + 1):
            if len(rows) >= MIN_DAYS and vals[0] == 1 and rows[-1] - rows[0] == len(rows) - 1:
                axes.append(Axis("day_numbers", j, rows, vals))
    return axes


# ------------------------------------------------------------------ candidates
@dataclass
class Column:
    index: int
    label: str
    values: list[Any]          # str | None | UNKNOWN per axis cell
    filled: int = 0
    unknown: int = 0
    include: bool = True
    formulas: int = 0          # formula cells (cached or not)
    unknown_empty_text: int = 0  # of ``unknown``: formulas whose cached result is empty text
    note: str | None = None


@dataclass
class Found:
    layout: str                  # days_rows | people_rows | long_list (in sheet orientation)
    axis: Axis
    header_row: int | None       # 0-based, oriented
    columns: list[Column]
    value_column: int | None = None
    person_column: int | None = None
    evidence: list[str] = field(default_factory=list)
    uncertainties: list[str] = field(default_factory=list)


def _body(sheet: Sheet, axis: Axis, j: int) -> list[Any]:
    out: list[Any] = []
    for i in axis.cells:
        if (i, j) in sheet.unknown:
            out.append(UNKNOWN)
        else:
            out.append(cell_text(sheet.rows[i][j]))
    return out


def _header_row(sheet: Sheet, axis: Axis) -> int | None:
    best, best_n = None, 1
    top = axis.cells[0]
    for i in range(top - 1, max(-1, top - 1 - HEADER_SEARCH), -1):
        row = sheet.rows[i]
        if as_date(row[axis.index]) is not None or as_day_number(row[axis.index]) is not None:
            continue  # a day row outside the detected run is data, not a label row
        n = len({str(v).strip() for j, v in enumerate(row) if j != axis.index and is_label(v)})
        if n > best_n:
            best, best_n = i, n
    return best


def grids_along(sheet: Sheet, axis: Axis, layout: str, line_name: str) -> list[Found]:
    """Person lines (columns of the oriented grid) next to a day axis."""
    header = _header_row(sheet, axis)
    cols: list[Column] = []
    for j in range(sheet.ncols):
        if j == axis.index:
            continue
        label_v = sheet.rows[header][j] if header is not None else None
        label = str(label_v).strip() if is_label(label_v) else ""
        vals = _body(sheet, axis, j)
        filled = sum(1 for v in vals if isinstance(v, str))
        unknown = sum(1 for v in vals if v is UNKNOWN)
        if not label and filled == 0:
            continue
        col = Column(j, label, vals, filled, unknown)
        col.formulas = sum(1 for i in axis.cells if (i, j) in sheet.formulas)
        col.unknown_empty_text = sum(1 for i in axis.cells if (i, j) in sheet.empty_text)
        cols.append(col)
    if not cols:
        return []
    labels_low = {c.label.lower() for c in cols if c.label}

    kept: list[Column] = []
    excluded: list[str] = []
    for c in cols:
        texts = [v for v in c.values if isinstance(v, str)]
        if texts:
            low = [t.lower() for t in texts]
            if sum(1 for t in low if t in _WEEKDAYS) >= 0.8 * len(texts):
                excluded.append(f"{line_name} {_name(layout, c.index)} (weekday names)")
                continue
            if sum(1 for t in texts if _numeric(t)) >= 0.8 * len(texts):
                excluded.append(f"{line_name} {_name(layout, c.index)} (numbers)")
                continue
            own = c.label.lower()
            if sum(1 for t in low if t in labels_low and t != own) >= 0.5 * len(texts):
                excluded.append(f"{line_name} {_name(layout, c.index)} (its cells name people)")
                continue
        if not c.label:
            excluded.append(f"{line_name} {_name(layout, c.index)} (no label)")
            continue
        kept.append(c)
    if len(kept) < 2:
        return []

    # vocabulary shared by several person lines; lines that share little of it are something else
    per_col = Counter()
    for c in kept:
        per_col.update({v for v in c.values if isinstance(v, str)})
    need = max(2, round(0.25 * len(kept)))
    vocab = {v for v, n in per_col.items() if n >= need}
    cohesive: list[Column] = []
    for c in kept:
        texts = [v for v in c.values if isinstance(v, str)]
        if texts and vocab and sum(1 for t in texts if t in vocab) < 0.5 * len(texts):
            excluded.append(f"{line_name} {_name(layout, c.index)} (values differ from the other people)")
            continue
        cohesive.append(c)

    # contiguous runs (gap of at most one other line) are separate candidates
    runs: list[list[Column]] = []
    for c in cohesive:
        if runs and c.index - runs[-1][-1].index <= 2:
            runs[-1].append(c)
        else:
            runs.append([c])
    out: list[Found] = []
    for run in sorted(runs, key=lambda r: -sum(c.filled for c in r))[:3]:
        if len(run) < 2 or sum(c.filled for c in run) == 0:
            continue
        for c in run:
            if c.filled == 0 and c.unknown == 0:
                c.include = False
                c.note = "No values in the schedule"
        f = Found(layout, axis, header, run)
        if excluded:
            f.uncertainties.append("Not treated as people: " + "; ".join(excluded[:8])
                                   + (f" and {len(excluded) - 8} more" if len(excluded) > 8 else ""))
        if header is None:
            f.uncertainties.append("No label row found above the days; labels are cell positions")
        out.append(f)
    return out


def _numeric(t: str) -> bool:
    try:
        float(t.replace(",", "."))
        return True
    except ValueError:
        return False


def _name(layout: str, index: int) -> str:
    return L(index + 1) if layout == "days_rows" else str(index + 1)


def find_long_lists(sheet: Sheet) -> list[Found]:
    """A header row, then rows of (date, person, value)."""
    out: list[Found] = []
    for h in range(min(sheet.nrows, 20)):
        labels = [j for j, v in enumerate(sheet.rows[h]) if is_label(v)]
        if len(labels) < 3:
            continue
        body = sheet.rows[h + 1:]
        if len(body) < 10:
            break
        date_col = None
        for j in labels:
            ds = [as_date(r[j]) for r in body]
            n = sum(1 for d in ds if d is not None)
            if n >= 10 and n >= 0.8 * sum(1 for r in body if any(v is not None for v in r)) \
                    and len({d for d in ds if d}) < 0.9 * n:
                date_col = j
                break
        if date_col is None:
            continue
        rows = [i for i, r in enumerate(body, start=h + 1) if as_date(r[date_col]) is not None]
        texts = {j: [cell_text(sheet.rows[i][j]) for i in rows] for j in labels if j != date_col}
        person_col = None
        for j, vals in texts.items():
            filled = [(sheet.rows[i][date_col], v) for i, v in zip(rows, vals) if v and not _numeric(v)]
            people = {v for _, v in filled}
            if len(filled) >= 0.9 * len(rows) and 2 <= len(people) <= 2000 \
                    and len(set(filled)) >= 0.95 * len(filled):
                person_col = j
                break
        if person_col is None:
            continue
        value_col = None
        best = None
        for j, vals in texts.items():
            if j == person_col:
                continue
            distinct = {v for v in vals if v}
            if 1 <= len(distinct) <= 200 and (best is None or len(distinct) < best):
                value_col, best = j, len(distinct)
        if value_col is None:
            continue
        axis = Axis("dates", date_col, rows, [as_date(sheet.rows[i][date_col]) for i in rows])
        people: dict[str, Column] = {}
        for k, i in enumerate(rows):
            label = cell_text(sheet.rows[i][person_col]) or ""
            if not label:
                continue
            col = people.get(label)
            if col is None:
                col = people[label] = Column(len(people) + 1, label, [None] * len(rows))
            v = UNKNOWN if (i, value_col) in sheet.unknown else cell_text(sheet.rows[i][value_col])
            col.values[k] = v
            col.formulas += (i, value_col) in sheet.formulas
            if isinstance(v, str):
                col.filled += 1
            elif v is UNKNOWN:
                col.unknown += 1
                col.unknown_empty_text += (i, value_col) in sheet.empty_text
        f = Found("long_list", axis, h, list(people.values()), value_column=value_col, person_column=person_col)
        out.append(f)
        break
    return out

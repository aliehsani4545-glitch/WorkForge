"""Separate absence registers: a sheet with one row per absence (person, from date, to date[, kind]).

Read-only and static: the workbook is opened with cached values (never saved, macros never loaded). A row is used
only when its person matches exactly one imported person (label or name, case and surrounding spaces ignored) and
both dates are real dates (Excel dates or ISO text). Everything else is counted and reported, never guessed:
unknown people, missing or invalid dates, formula cells without a cached value, ``from`` after ``to``, and
absences outside the imported period (clipped to the period when they overlap it).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import openpyxl

from app.core.errors import ValidationFailed
from app.models.schedule_import import AbsenceRegister

MAX_REGISTER_ROWS = 100_000


@dataclass
class RegisterRow:
    row: int
    person: str
    start: dt.date
    end: dt.date
    kind: str | None


@dataclass
class RegisterRead:
    rows: list[RegisterRow] = field(default_factory=list)
    total_rows: int = 0
    missing_person: int = 0
    invalid_dates: list[int] = field(default_factory=list)  # sheet rows
    unknown_dates: list[int] = field(default_factory=list)  # formula cells without cached value
    reversed: list[int] = field(default_factory=list)
    kinds_skipped: int = 0


def _date(v: Any) -> dt.date | None:
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    if isinstance(v, str):
        try:
            return dt.date.fromisoformat(v.strip()[:10])
        except ValueError:
            return None
    return None


def _norm(v: Any) -> str:
    return " ".join(str(v).split()).casefold() if v is not None else ""


def read_register(path: Path, spec: AbsenceRegister) -> RegisterRead:
    values = openpyxl.load_workbook(path, read_only=True, data_only=True, keep_vba=False)
    formulas = openpyxl.load_workbook(path, read_only=True, data_only=False, keep_vba=False)
    try:
        if spec.sheet not in values.sheetnames:
            raise ValidationFailed(f"The absence register sheet '{spec.sheet}' is not in the workbook",
                                   code="register_sheet_not_found", details={"sheets": values.sheetnames[:100]})
        ws_v, ws_f = values[spec.sheet], formulas[spec.sheet]
        rows_v = ws_v.iter_rows(min_row=spec.header_row, values_only=True)
        rows_f = ws_f.iter_rows(min_row=spec.header_row, values_only=True)
        header = [_norm(h) for h in next(rows_v, ())]
        next(rows_f, None)

        def col(name: str | None, label: str) -> int | None:
            if name is None:
                return None
            hits = [i for i, h in enumerate(header) if h == _norm(name)]
            if len(hits) != 1:
                raise ValidationFailed(f"The {label} column '{name}' is {'not' if not hits else 'more than once'} in "
                                       f"row {spec.header_row} of '{spec.sheet}'", code="register_column_not_found",
                                       details={"header": [h for h in header if h][:100]})
            return hits[0]

        ip, i_from = col(spec.person_column, "person"), col(spec.from_column, "from")
        i_to, i_kind = col(spec.to_column, "to"), col(spec.kind_column, "kind")
        wanted = {_norm(k) for k in spec.kinds} if spec.kinds else None
        out = RegisterRead()
        for n, (rv, rf) in enumerate(zip(rows_v, rows_f, strict=False), start=spec.header_row + 1):
            if all(v is None or (isinstance(v, str) and not v.strip()) for v in rv):
                continue
            out.total_rows += 1
            if out.total_rows > MAX_REGISTER_ROWS:
                raise ValidationFailed(f"The absence register has more than {MAX_REGISTER_ROWS} rows",
                                       code="register_too_large")

            def cell(i: int | None, src: tuple[Any, ...]) -> Any:
                return src[i] if i is not None and i < len(src) else None

            person = cell(ip, rv)
            if person is None or not str(person).strip():
                out.missing_person += 1
                continue
            kind = cell(i_kind, rv)
            if wanted is not None and _norm(kind) not in wanted:
                out.kinds_skipped += 1
                continue
            raw = [(cell(i_from, rv), cell(i_from, rf))] + ([(cell(i_to, rv), cell(i_to, rf))] if i_to is not None
                                                            else [])
            dates = []
            for v, f in raw:
                if v is None and isinstance(f, str) and f.startswith("="):
                    dates.append("unknown")
                else:
                    dates.append(_date(v))
            if "unknown" in dates:
                out.unknown_dates.append(n)
                continue
            if any(d is None for d in dates):
                out.invalid_dates.append(n)
                continue
            start, end = dates[0], dates[-1]
            if start > end:  # type: ignore[operator]
                out.reversed.append(n)
                continue
            out.rows.append(RegisterRow(row=n, person=str(person).strip(), start=start, end=end,  # type: ignore[arg-type]
                                        kind=None if kind is None else str(kind).strip()[:80]))
        return out
    finally:
        values.close()
        formulas.close()


def apply_register(read: RegisterRead, people: dict[str, list[str]], start: dt.date, days: int
                   ) -> tuple[dict[str, set[int]], dict[str, Any]]:
    """(employee id -> absence day indexes, report). ``people`` maps a normalised label/name to employee ids."""
    added: dict[str, set[int]] = {}
    unmatched: dict[str, int] = {}
    ambiguous: dict[str, int] = {}
    outside = clipped = used = 0
    for r in read.rows:
        ids = people.get(_norm(r.person), [])
        if len(set(ids)) != 1:
            (ambiguous if ids else unmatched)[r.person[:80]] = (ambiguous if ids else unmatched).get(r.person[:80],
                                                                                                    0) + 1
            continue
        a, b = (r.start - start).days, (r.end - start).days
        if b < 0 or a > days - 1:
            outside += 1
            continue
        if a < 0 or b > days - 1:
            clipped += 1
        used += 1
        added.setdefault(ids[0], set()).update(range(max(a, 0), min(b, days - 1) + 1))
    report = {"rows": read.total_rows, "rows_used": used, "days_added": sum(len(v) for v in added.values()),
              "unmatched_people": dict(sorted(unmatched.items())[:50]),
              "ambiguous_people": dict(sorted(ambiguous.items())[:50]),
              "missing_person": read.missing_person, "invalid_date_rows": read.invalid_dates[:50],
              "unknown_date_rows": read.unknown_dates[:50], "from_after_to_rows": read.reversed[:50],
              "kind_filtered": read.kinds_skipped, "outside_period": outside, "clipped_to_period": clipped}
    return added, report

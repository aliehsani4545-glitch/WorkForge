"""Propose schedule grids from a workbook, and turn confirmed decisions into a scheduling problem.

The workbook is only read. Nothing in it is executed; formulas are never recalculated. Formula
cells without a cached value are *unknown*: they never become a day off, a shift or an absence.
"""

from __future__ import annotations

import datetime as dt
import re
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openpyxl.utils import get_column_letter as L

from app.core.errors import ValidationFailed
from app.engines.file_intelligence.cached_values import empty_text_formula_cells
from app.engines.file_intelligence.hashing import sha256_file
from app.engines.schedule_import.grid import (UNKNOWN, Found, Sheet, as_date, find_axes, find_long_lists,
                                              grids_along, open_books, read_sheet, sheet_states, transpose)
from app.engines.schedule_import.register import apply_register, read_register
from app.engines.schedule_import.values import suggest
from app.models.schedule_import import (MAX_DISTINCT_VALUES, GridAxis, GridCandidate, GridGeometry, ImportProvenance,
                                        PersonCandidate, ScheduleImportProposal, ScheduleImportReport,
                                        ScheduleImportRequest, ValueSuggestion)
from app.models.scheduling import (MAX_DAYS, MAX_EMPLOYEES, Assignment, DayRange, Demand, Employee,
                                   SchedulingProblem)

MAX_CANDIDATES = 12

_MONTHS = {m: i for i, names in enumerate([
    "januari|january|jan", "februari|february|feb", "mars|march|mar", "april|apr", "maj|may",
    "juni|june|jun", "juli|july|jul", "augusti|august|aug", "september|sep|sept", "oktober|october|okt|oct",
    "november|nov", "december|dec"], start=1) for m in names.split("|")}
_MONTH_YEAR = re.compile(r"\b([a-zåäö]+)\.?\s+(\d{4})\b")


class ImportRefused(ValidationFailed):
    def __init__(self, message: str, code: str = "schedule_import_refused", **details: Any) -> None:
        super().__init__(message, code=code, details=details or None)


# ------------------------------------------------------------------ detection
@dataclass
class Detected:
    candidate: GridCandidate
    found: Found
    days: list[Any]  # date | int per axis cell


def _signature(c: GridCandidate) -> tuple[Any, ...]:
    return (c.sheet, c.layout, c.axis.kind, c.axis.index, c.axis.first, c.axis.last, c.label_index,
            c.value_column, tuple(p.index for p in c.people))


def _suggested_start(sheet: Sheet) -> dt.date | None:
    for row in sheet.rows[:10]:
        for v in row:
            d = as_date(v)
            if d is not None:
                return d.replace(day=1)
            if isinstance(v, str):
                m = _MONTH_YEAR.search(v.lower())
                if m and m.group(1) in _MONTHS:
                    return dt.date(int(m.group(2)), _MONTHS[m.group(1)], 1)
    return None


def _axis_model(found: Found, sheet: Sheet, oriented_first: int, oriented_last: int) -> GridAxis:
    ax = found.axis
    if ax.kind == "dates":
        ds = [d for d in ax.days]
        distinct = sorted(set(ds))
        start, end = distinct[0], distinct[-1]
        span = (end - start).days + 1
        return GridAxis(kind="dates", index=ax.index + 1, first=oriented_first, last=oriented_last,
                        start_date=start, end_date=end, source_days=len(distinct), span_days=span,
                        weekdays_present=sorted({d.weekday() for d in distinct}), gaps=span - len(distinct),
                        duplicate_days=len(ds) - len(distinct))
    nums = sorted(set(ax.days))
    return GridAxis(kind="day_numbers", index=ax.index + 1, first=oriented_first, last=oriented_last,
                    start_date=None, end_date=None, source_days=len(nums), span_days=nums[-1],
                    weekdays_present=[], gaps=nums[-1] - len(nums), duplicate_days=len(ax.days) - len(nums),
                    suggested_start=_suggested_start(sheet))


def _candidate(found: Found, sheet: Sheet, layout: str) -> GridCandidate:
    ax = found.axis
    first, last = ax.cells[0] + 1, ax.cells[-1] + 1
    axis = _axis_model(found, sheet, first, last)
    people = [PersonCandidate(index=c.index + 1 if layout != "long_list" else c.index, label=c.label[:200],
                              filled_cells=c.filled, unknown_cells=c.unknown,
                              empty_cells=sum(1 for v in c.values if v is None), suggested_include=c.include,
                              note=c.note) for c in found.columns]
    labels_low = {c.label.lower() for c in found.columns}
    counts: Counter[str] = Counter()
    empty = unknown = 0
    for c in found.columns:
        for v in c.values:
            if v is UNKNOWN:
                unknown += 1
            elif v is None:
                empty += c.include  # people suggested for exclusion raise no empty-cell question
            else:
                counts[v] += 1
    values: list[ValueSuggestion] = []
    recognised = 0
    for v, n in counts.most_common(MAX_DISTINCT_VALUES):
        s = suggest(v, labels_low)
        if s.kind != "unknown":
            recognised += n
        values.append(ValueSuggestion(value=v, count=n, kind=s.kind, confidence=s.confidence,
                                      needs_confirmation=s.needs_confirmation, reason=s.reason,
                                      shift_name=s.shift_name, start=s.start, end=s.end))
    cells = len(found.columns) * len(ax.cells)
    filled = sum(counts.values())
    formula_cells = sum(c.formulas for c in found.columns)

    if layout == "days_rows":
        lo_r = min(found.header_row if found.header_row is not None else first - 1, first - 1)
        cols = [ax.index] + [c.index for c in found.columns]
        rng = f"{L(min(cols) + 1)}{lo_r + 1}:{L(max(cols) + 1)}{last}"
        label_index = (found.header_row + 1) if found.header_row is not None else 0
        evidence = [f"Column {L(ax.index + 1)} holds {len(ax.cells)} days (rows {first}-{last})",
                    f"{len(people)} people in columns {L(found.columns[0].index + 1)}-"
                    f"{L(found.columns[-1].index + 1)}"
                    + (f", labels in row {label_index}" if label_index else "")]
    elif layout == "people_rows":
        lo_c = min(found.header_row if found.header_row is not None else first - 1, first - 1)
        rows = [ax.index] + [c.index for c in found.columns]
        rng = f"{L(lo_c + 1)}{min(rows) + 1}:{L(last)}{max(rows) + 1}"
        label_index = (found.header_row + 1) if found.header_row is not None else 0
        evidence = [f"Row {ax.index + 1} holds {len(ax.cells)} days (columns {L(first)}-{L(last)})",
                    f"{len(people)} people in rows {found.columns[0].index + 1}-{found.columns[-1].index + 1}"
                    + (f", labels in column {L(label_index)}" if label_index else "")]
    else:
        assert found.person_column is not None and found.value_column is not None
        cols = [ax.index, found.person_column, found.value_column]
        rng = f"{L(min(cols) + 1)}{(found.header_row or 0) + 1}:{L(max(cols) + 1)}{last}"
        label_index = found.person_column + 1
        evidence = [f"One row per day and person: dates in column {L(ax.index + 1)}, people in column "
                    f"{L(found.person_column + 1)}, values in column {L(found.value_column + 1)}",
                    f"{len(ax.cells)} rows, {len(people)} people"]
    if axis.kind == "dates":
        wd = "weekdays only" if set(axis.weekdays_present) <= {0, 1, 2, 3, 4} else \
            f"{len(axis.weekdays_present)} weekdays"
        evidence.append(f"{axis.source_days} dates {axis.start_date}..{axis.end_date} ({wd}, "
                        f"{axis.span_days}-day span)")
    evidence.append(f"{len(counts)} distinct values in {filled} of {cells} cells")

    uncertainties = list(found.uncertainties)
    if axis.kind == "day_numbers":
        uncertainties.append("Days are numbered 1..N without dates: the start date must be given and confirmed")
    if axis.gaps and axis.kind == "dates":
        uncertainties.append(f"{axis.gaps} calendar days inside the span are not in the source; they get no "
                             "data in the model")
    if axis.duplicate_days:
        uncertainties.append(f"{axis.duplicate_days} days appear more than once; the first occurrence is used")
    if unknown:
        et = sum(c.unknown_empty_text for c in found.columns)
        if et:
            uncertainties.append(f"{unknown - et} formula cells have no cached value and {et} formula cells return "
                                 "empty text; schedule import keeps both unknown (never 'off') until you confirm")
        else:
            uncertainties.append(f"{unknown} formula cells have no cached value: they stay unknown (never 'off')")
    if empty:
        uncertainties.append(f"{empty} empty cells: you must confirm whether empty means 'off' or 'unknown'")
    if axis.span_days > MAX_DAYS:
        uncertainties.append(f"The span is {axis.span_days} days; a model holds at most {MAX_DAYS}")
    if formula_cells:
        uncertainties.append(f"{formula_cells} of {cells} grid cells are formulas: "
                             + ("this grid is computed from another sheet; prefer its source, and a schedule "
                                "cannot be written back here" if formula_cells >= 0.5 * cells else
                                "those cells are never overwritten by an export"))
    if sheet.state != "visible":
        uncertainties.append(f"The sheet is {sheet.state}")
    if sheet.truncated:
        uncertainties.append("The sheet is larger than the scanned area")

    conf = 0.2
    conf += 0.2 if len(ax.cells) >= 28 else 0.1
    conf += 0.15 if len(people) >= 3 else 0.05
    conf += 0.15 if cells and filled / cells >= 0.3 else 0.0
    conf += 0.25 * (recognised / filled if filled else 0)
    conf -= 0.1 if axis.kind == "day_numbers" else 0
    conf -= 0.1 if sheet.state != "visible" else 0
    conf -= 0.2 if cells and formula_cells >= 0.5 * cells else 0  # a computed copy ranks below its source
    return GridCandidate(candidate_id="", sheet=sheet.name, sheet_state=sheet.state,  # type: ignore[arg-type]
                         layout=layout, axis=axis, label_index=label_index,  # type: ignore[arg-type]
                         value_column=(found.value_column + 1) if found.value_column is not None else None,
                         range=rng, people=people, values=values,
                         values_truncated=len(counts) > MAX_DISTINCT_VALUES, empty_cells=empty,
                         unknown_cells=unknown, formula_cells=formula_cells, confidence=round(max(0.05, min(conf, 0.95)), 2),
                         evidence=evidence, uncertainties=uncertainties)


def detect_sheet(sheet: Sheet) -> list[Detected]:
    out: list[Detected] = []
    for axis in find_axes(sheet):
        for f in grids_along(sheet, axis, "days_rows", "column"):
            out.append(Detected(_candidate(f, sheet, "days_rows"), f, list(f.axis.days)))
    t = transpose(sheet)
    for axis in find_axes(t):
        for f in grids_along(t, axis, "people_rows", "row"):
            out.append(Detected(_candidate(f, sheet, "people_rows"), f, list(f.axis.days)))
    for f in find_long_lists(sheet):
        out.append(Detected(_candidate(f, sheet, "long_list"), f, list(f.axis.days)))
    return out


def propose(path: Path, file_id: str, file_name: str,
            cancel_check: Callable[[], None] | None = None,
            progress: Callable[[float, str], None] | None = None) -> ScheduleImportProposal:
    t0 = time.perf_counter()
    sha = sha256_file(path)
    states = sheet_states(path)
    values_wb, formulas_wb = open_books(path)
    empty_text = empty_text_formula_cells(path) or {}
    found: list[Detected] = []
    warnings_: list[str] = []
    try:
        names = list(values_wb.sheetnames)
        for k, name in enumerate(names):
            if cancel_check:
                cancel_check()
            if progress:
                progress(k / max(1, len(names)), f"Scanning sheet {k + 1} of {len(names)}")
            if values_wb[name].__class__.__name__ != "ReadOnlyWorksheet":
                continue  # chart sheets
            sheet = read_sheet(values_wb, formulas_wb, name, states.get(name, "visible"), empty_text.get(name))
            found.extend(detect_sheet(sheet))
    finally:
        values_wb.close()
        formulas_wb.close()
    found.sort(key=lambda d: (-d.candidate.confidence, -sum(p.filled_cells for p in d.candidate.people)))
    candidates = []
    for i, d in enumerate(found[:MAX_CANDIDATES], start=1):
        candidates.append(d.candidate.model_copy(update={"candidate_id": f"c{i}"}))
    if len(found) > MAX_CANDIDATES:
        warnings_.append(f"{len(found) - MAX_CANDIDATES} weaker candidates were not listed")
    if not candidates:
        warnings_.append("No schedule grid was found: no sheet has at least 7 consecutive dates or day numbers "
                         "next to two or more labelled people")
    if sha256_file(path) != sha:
        raise ImportRefused("The workbook changed while it was being read", code="file_changed")
    return ScheduleImportProposal(file_id=file_id, file_name=file_name, sha256=sha, candidates=candidates,
                                  warnings=warnings_, seconds=round(time.perf_counter() - t0, 2))


# ------------------------------------------------------------------ apply
def _redetect(path: Path, cand: GridCandidate) -> Detected:
    states = sheet_states(path)
    values_wb, formulas_wb = open_books(path)
    try:
        if cand.sheet not in values_wb.sheetnames:
            raise ImportRefused(f"Sheet '{cand.sheet}' no longer exists", code="candidate_missing")
        sheet = read_sheet(values_wb, formulas_wb, cand.sheet, states.get(cand.sheet, "visible"))
    finally:
        values_wb.close()
        formulas_wb.close()
    want = _signature(cand)
    for d in detect_sheet(sheet):
        if _signature(d.candidate) == want:
            return d
    raise ImportRefused("The selected grid could not be found again in the workbook", code="candidate_missing")


def _check_decisions(cand: GridCandidate, req: ScheduleImportRequest) -> None:
    problems: list[str] = []
    if cand.values_truncated:
        problems.append(f"The grid has more than {MAX_DISTINCT_VALUES} distinct values; it cannot be mapped")
    decided = {d.value: d for d in req.values}
    if len(decided) != len(req.values):
        problems.append("A value has more than one decision")
    known = {v.value: v for v in cand.values}
    missing = [v for v in known if v not in decided]
    if missing:
        problems.append(f"{len(missing)} value(s) have no decision, e.g. '{missing[0][:40]}'")
    extra = [v for v in decided if v not in known]
    if extra:
        problems.append(f"Decision for a value that is not in the grid: '{extra[0][:40]}'")
    unconfirmed = [v for v, s in known.items() if s.needs_confirmation and v in decided and not decided[v].confirmed]
    if unconfirmed:
        problems.append(f"{len(unconfirmed)} uncertain value(s) are not confirmed, e.g. '{unconfirmed[0][:40]}'")
    shift_ids = {s.id for s in req.shifts}
    for d in req.values:
        if d.kind == "shift" and (d.shift_id is None or d.shift_id not in shift_ids):
            problems.append(f"Value '{d.value[:40]}' maps to an unknown shift")
        if d.kind != "shift" and d.shift_id is not None:
            problems.append(f"Value '{d.value[:40]}' has a shift but is not a shift")
    used = {d.shift_id for d in req.values if d.kind == "shift"}
    if not used:
        problems.append("At least one value must map to a shift")
    if req.shifts and not req.shift_times_confirmed:
        problems.append("Shift start and end times must be confirmed")
    include = {p.index for p in req.people if p.include}
    if any(p.empty_cells for p in cand.people if p.index in include) and not req.empty_confirmed:
        problems.append("Confirm what an empty cell means")
    if cand.axis.kind == "day_numbers" and (req.start_date is None or not req.start_date_confirmed):
        problems.append("The grid has day numbers only: give and confirm the start date")
    people = {p.index for p in cand.people}
    pdec = [p.index for p in req.people]
    if len(set(pdec)) != len(pdec) or set(pdec) != people:
        problems.append("Give exactly one decision for each person in the grid")
    included = sum(1 for p in req.people if p.include)
    if included == 0:
        problems.append("Include at least one person")
    if included > MAX_EMPLOYEES:
        problems.append(f"At most {MAX_EMPLOYEES} people can be imported ({included} included)")
    if problems:
        raise ImportRefused("The import cannot be applied: " + "; ".join(problems[:10]),
                            code="schedule_import_incomplete", problems=problems)


def build_problem(path: Path, file_id: str, file_name: str, cand: GridCandidate,
                  req: ScheduleImportRequest) -> tuple[SchedulingProblem, ScheduleImportReport, ImportProvenance]:
    """Validate decisions against a freshly re-read file and build the scheduling problem."""
    sha_before = sha256_file(path)
    if sha_before != req.sha256:
        raise ImportRefused("The workbook changed since the proposal; analyse it again", code="file_changed")
    _check_decisions(cand, req)
    det = _redetect(path, cand)
    found = det.found
    fresh = {v.value: v.count for v in det.candidate.values}
    if fresh != {v.value: v.count for v in cand.values}:
        raise ImportRefused("The grid's values differ from the proposal; analyse the workbook again",
                            code="file_changed")

    warnings_: list[str] = []
    if cand.axis.kind == "dates":
        start: dt.date = cand.axis.start_date  # type: ignore[assignment]
        day_of = {k: (d - start).days for k, d in enumerate(det.days)}
        span = cand.axis.span_days
    else:
        assert req.start_date is not None
        start = req.start_date
        day_of = {k: int(n) - 1 for k, n in enumerate(det.days)}
        span = cand.axis.span_days
    if span > MAX_DAYS:
        raise ImportRefused(f"The schedule spans {span} days; a model holds at most {MAX_DAYS}. "
                            "Split the workbook or import a shorter period", code="span_too_long")
    first_seen: dict[int, int] = {}
    for k, day in day_of.items():
        first_seen.setdefault(day, k)
    use_cells = set(first_seen.values())
    source_days = set(first_seen)

    decisions = {d.value: d for d in req.values}
    pdec = {p.index: p for p in req.people}
    register_days: dict[str, set[int]] = {}
    register_report: dict[str, Any] | None = None
    if req.absence_register is not None:
        if not req.absence_register.confirmed:
            raise ImportRefused("Confirm the absence register mapping", code="schedule_import_incomplete",
                                problems=["absence register mapping not confirmed"])
        names: dict[str, list[str]] = {}
        n_inc = 0
        for pc in cand.people:
            dec = pdec[pc.index]
            if not dec.include:
                continue
            n_inc += 1
            eid = f"e{n_inc:03d}"
            for label in {pc.label, dec.name or pc.label}:
                if label:
                    names.setdefault(" ".join(label.split()).casefold(), []).append(eid)
        register_days, register_report = apply_register(read_register(path, req.absence_register), names, start,
                                                        span)
    shifts_by_id = {s.id: s for s in req.shifts}
    employees: list[Employee] = []
    employee_index: dict[str, int] = {}
    baseline: list[Assignment] = []
    counts = Counter()
    absence_days = 0
    bridged = 0
    for col, pc in zip(found.columns, cand.people):
        dec = pdec[pc.index]
        if not dec.include:
            continue
        emp_id = f"e{len(employees) + 1:03d}"
        employee_index[emp_id] = pc.index
        absent: list[int] = []
        seen_days: set[int] = set()
        for k, v in enumerate(col.values):
            if k not in use_cells:
                continue
            day = day_of[k]
            if found.layout == "long_list":
                if day in seen_days and v is not None:
                    counts["duplicate"] += 1
                    continue
                if v is not None:
                    seen_days.add(day)
            if v is UNKNOWN:
                counts["unknown"] += 1
            elif v is None:
                counts["empty_" + req.empty_means] += 1
            else:
                d = decisions[v]
                if d.kind == "shift":
                    baseline.append(Assignment(employee_id=emp_id, day=day, shift_id=d.shift_id))
                elif d.kind == "absence":
                    absent.append(day)
                else:
                    counts[d.kind] += 1
        if emp_id in register_days:
            shift_days = {a.day for a in baseline if a.employee_id == emp_id}
            clash = register_days[emp_id] & shift_days
            if clash:
                counts["register_clash"] += len(clash)
            absent = sorted(set(absent) | register_days[emp_id])
        absent.sort()
        ranges: list[DayRange] = []
        for day in absent:
            absence_days += 1
            if ranges:
                prev = ranges[-1].to_day
                between = range(prev + 1, day)
                if day == prev + 1 or all(x not in source_days for x in between):
                    if day != prev + 1:
                        bridged += 1
                    ranges[-1] = DayRange(from_day=ranges[-1].from_day, to_day=day)
                    continue
            ranges.append(DayRange(from_day=day, to_day=day))
        if len(ranges) > 200:
            raise ImportRefused(f"'{pc.label[:40]}' has {len(ranges)} separate absence periods; a person holds at "
                                "most 200", code="too_many_absences")
        name = (dec.name or pc.label or f"Person {pc.index}").strip()[:200] or f"Person {pc.index}"
        employees.append(Employee(id=emp_id, name=name, fte=dec.fte, qualifications=dec.qualifications,
                                  absences=ranges))
    if bridged:
        warnings_.append(f"{bridged} absence period(s) were joined across days that are not in the source "
                         "(for example weekends in a weekday-only schedule)")
    if counts["register_clash"]:
        warnings_.append(f"{counts['register_clash']} day(s) are absences in the register but shifts in the grid; "
                         "both were kept, so the validator will report them for review")
    if register_report is not None:
        skipped = (sum(register_report["unmatched_people"].values()) + sum(register_report["ambiguous_people"].values())
                   + register_report["missing_person"] + len(register_report["invalid_date_rows"])
                   + len(register_report["unknown_date_rows"]) + len(register_report["from_after_to_rows"])
                   + register_report["outside_period"])
        warnings_.append(f"Absence register: {register_report['rows_used']} of {register_report['rows']} row(s) used, "
                         f"{register_report['days_added']} absence day(s); {skipped} row(s) skipped (see the report)")
    if counts["duplicate"]:
        warnings_.append(f"{counts['duplicate']} rows repeat a person's day; the first row was used")
    days_not_in_source = span - len(source_days)
    if days_not_in_source:
        warnings_.append(f"{days_not_in_source} days in the period are not in the source: the model has no "
                         "assignments or absences for them" + (" and no derived demand" if req.derive_demand
                                                               else ""))

    demand: list[Demand] = []
    if req.derive_demand:
        per: dict[tuple[str, int], int] = defaultdict(int)
        for a in baseline:
            per[(a.shift_id, a.day)] += 1
        for sid in shifts_by_id:
            for wd in range(7):
                days_wd = [d for d in source_days if (start + dt.timedelta(days=d)).weekday() == wd]
                if not days_wd:
                    continue
                staffed = [per.get((sid, d), 0) for d in days_wd]
                if max(staffed) == 0:
                    continue
                # explicit source days: days missing from the source (a skipped week, holidays) get no demand
                demand.append(Demand(shift_id=sid, min_staff=min(staffed), max_staff=max(staffed), weekdays=[wd],
                                     days=sorted(days_wd)))
        warnings_.append("Demand was derived from the imported schedule (observed minimum and maximum per shift "
                         "and weekday); it describes what was planned, not what is required")
    warnings_.append("Rules and fairness weights are defaults; review them before solving")

    unused = [s.id for s in req.shifts if s.id not in {d.shift_id for d in req.values if d.kind == "shift"}]
    if unused:
        warnings_.append(f"Shift(s) defined but not used by any value: {', '.join(unused[:5])}")

    problem = SchedulingProblem(name=req.model_name, start_date=start, days=span, shifts=req.shifts,
                                employees=employees, demand=demand, baseline=baseline or None)
    original_unchanged = sha256_file(path) == sha_before
    report = ScheduleImportReport(
        employees=len(employees), days=span, source_days=len(source_days), days_not_in_source=days_not_in_source,
        assignments=len(baseline), absence_days=absence_days,
        off_cells=counts["off"] + counts["empty_off"], ignored_cells=counts["ignore"],
        unknown_cells=counts["unknown"] + counts["empty_unknown"], demand_rows=len(demand), warnings=warnings_,
        original_unchanged=original_unchanged, absence_register=register_report)
    provenance = ImportProvenance(file_id=file_id, file_name=file_name, sha256=sha_before, sheet=cand.sheet,
                                  range=cand.range, layout=cand.layout, empty_means=req.empty_means,
                                  geometry=GridGeometry(axis_kind=cand.axis.kind, axis_index=cand.axis.index,
                                                        axis_first=cand.axis.first, axis_last=cand.axis.last,
                                                        label_index=cand.label_index,
                                                        value_column=cand.value_column,
                                                        person_indexes=[p.index for p in cand.people],
                                                        employee_index=employee_index),
                                  demand_derived=req.derive_demand, decisions=req.values)
    return problem, report, provenance

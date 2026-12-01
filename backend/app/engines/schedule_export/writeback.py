"""Write a schedule back into a copy of the workbook it was imported from.

The original is only read. A plan is computed from the imported grid geometry and the import
decisions; formula cells are never overwritten; absence and ignored cells are left alone. The copy
is saved to a new path, reopened, and compared with the original cell by cell (target cells excluded).
"""

from __future__ import annotations

import datetime as dt
import warnings
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.cell.cell import MergedCell
from openpyxl.utils import get_column_letter as L

from app.engines.file_intelligence.hashing import sha256_file
from app.engines.schedule_import import ImportRefused
from app.engines.schedule_import.grid import (UNKNOWN, as_date, as_day_number, cell_text, open_books, read_sheet,
                                              sheet_states, transpose)
from app.engines.workbook_structure.package import read_package
from app.engines.workbook_structure.preservation import compare_workbooks
from app.models.schedule_export import ExportValidation, WritebackPlan
from app.models.schedule_import import ImportProvenance
from app.models.scheduling import ScheduleResult, SchedulingProblem
from app.models.workbook_structure import FeaturePreservation

RECALC_LABEL = "Recalculate on open"


@dataclass
class Plan:
    model: WritebackPlan
    sheet: str
    writes: dict[tuple[int, int], str | None] = field(default_factory=dict)  # (row, col) 1-based -> new value


def plan_writeback(path: Path, source: ImportProvenance, import_start: dt.date, problem: SchedulingProblem,
                   result: ScheduleResult) -> Plan:
    if source.geometry is None:
        raise ImportRefused("This model was imported before write-back was available; import the workbook again "
                            "to write a schedule back into it", code="writeback_unavailable")
    if source.layout == "long_list":
        raise ImportRefused("Write-back supports grid layouts only; export a new workbook instead",
                            code="writeback_unavailable")
    if sha256_file(path) != source.sha256:
        raise ImportRefused("The workbook changed since the model was imported; import it again before writing "
                            "back", code="file_changed")
    g = source.geometry
    states = sheet_states(path)
    values_wb, formulas_wb = open_books(path)
    try:
        if source.sheet not in values_wb.sheetnames:
            raise ImportRefused(f"Sheet '{source.sheet}' no longer exists", code="file_changed")
        sheet = read_sheet(values_wb, formulas_wb, source.sheet, states.get(source.sheet, "visible"))
    finally:
        values_wb.close()
        formulas_wb.close()
    oriented = transpose(sheet) if source.layout == "people_rows" else sheet
    ax = g.axis_index - 1

    # axis cells: first occurrence of each day, mapped onto the result's horizon
    day_cells: dict[int, int] = {}  # run day -> oriented row (0-based)
    outside = 0
    for i in range(g.axis_first - 1, min(g.axis_last, oriented.nrows)):
        v = oriented.rows[i][ax]
        if g.axis_kind == "dates":
            d = as_date(v)
            if d is None:
                continue
            day = (d - problem.start_date).days
        else:
            n = as_day_number(v)
            if n is None:
                continue
            day = (import_start + dt.timedelta(days=n - 1) - problem.start_date).days
        if not 0 <= day < problem.days:
            outside += 1
            continue
        day_cells.setdefault(day, i)

    decisions = {d.value: d for d in source.decisions}
    shift_codes: dict[str, str] = {}
    multi: dict[str, list[str]] = defaultdict(list)
    for d in source.decisions:  # proposal order: most frequent value first
        if d.kind == "shift" and d.shift_id:
            multi[d.shift_id].append(d.value)
            shift_codes.setdefault(d.shift_id, d.value)
    off_code = next((d.value for d in source.decisions if d.kind == "off"), None)
    notes: list[str] = []
    for sid, codes in multi.items():
        if len(codes) > 1:
            notes.append(f"Shift '{sid}' has codes {', '.join(repr(c) for c in codes)}; the most frequent, "
                         f"{codes[0]!r}, is written")
    if off_code is None:
        notes.append("No value was mapped to 'day off': where a shift is removed the cell is cleared"
                     + (" (empty cells were confirmed as days off)" if source.empty_means == "off"
                        else " although empty cells were imported as unknown"))
    else:
        notes.append(f"Where a shift is removed, the day-off code {off_code!r} is written")

    assigned = {(a.employee_id, a.day): a.shift_id for a in result.assignments}
    result_ids = [e.id for e in problem.employees]
    names = {e.id: e.name for e in problem.employees}
    not_in_wb = [eid for eid in result_ids if eid not in g.employee_index]
    without_result = [eid for eid in g.employee_index if eid not in set(result_ids)]
    unwritable: dict[str, int] = defaultdict(int)
    for eid in not_in_wb:
        n = sum(1 for (e, _d) in assigned if e == eid)
        if n:
            unwritable[f"{names[eid]} has no row/column in the workbook"] += n
    plan = Plan(model=None, sheet=source.sheet)  # type: ignore[arg-type]
    target = changed = unchanged = formula_cells = blocked = absence_kept = ignored_kept = 0
    for eid, line in g.employee_index.items():
        if eid not in names:
            continue
        j = line - 1
        for day in range(problem.days):
            shift = assigned.get((eid, day))
            if day not in day_cells:
                if shift is not None:
                    unwritable["Assignments on days the workbook does not contain"] += 1
                continue
            i = day_cells[day]
            target += 1
            is_formula = (i, j) in oriented.formulas
            formula_cells += is_formula
            raw = oriented.rows[i][j]
            text = None if (i, j) in oriented.unknown else cell_text(raw)
            kind = decisions[text].kind if text is not None and text in decisions else None
            if kind in ("absence", "ignore"):
                # absence and ignored cells are never changed; an assignment there cannot be written
                absence_kept += kind == "absence"
                ignored_kept += kind == "ignore"
                unchanged += 1
                if shift is not None:
                    unwritable["Assigned on a day the workbook marks as "
                               + ("an absence" if kind == "absence" else "an ignored value")] += 1
                continue
            if shift is not None:
                code = shift_codes.get(shift)
                if code is None:
                    unwritable[f"Shift '{shift}' has no code in the workbook"] += 1
                    continue
                desired: str | None = code
            elif kind == "shift":
                desired = off_code
            else:
                unchanged += 1
                continue
            if desired == text:
                unchanged += 1
                continue
            if is_formula:
                blocked += 1
                continue
            r, c = (i + 1, line) if source.layout == "days_rows" else (line, i + 1)
            plan.writes[(r, c)] = desired
            changed += 1
    if blocked:
        notes.append(f"{blocked} needed change(s) were not made because the cell holds a formula")
    if outside:
        notes.append(f"{outside} workbook day(s) lie outside the result's horizon and are left unchanged")
    if sheet.state != "visible":
        notes.append(f"The grid is on a {sheet.state} sheet")
    if formula_cells and formula_cells >= 0.5 * max(1, target):
        notes.append("Most target cells are formulas: this grid is computed from another sheet, so almost nothing "
                     "can be written here. Import the source grid instead, or export a new workbook")
    plan.model = WritebackPlan(
        sheet=source.sheet, sheet_state=sheet.state, range=source.range, target_cells=target,
        cells_to_change=changed, cells_unchanged=unchanged, formula_cells_skipped=formula_cells,
        absence_cells_kept=absence_kept, ignored_cells_kept=ignored_kept,
        unwritable_cells=sum(unwritable.values()),
        unwritable_reasons=[f"{k}: {v}" for k, v in sorted(unwritable.items())],
        employees_not_in_workbook=[names[e] for e in not_in_wb], employees_without_result=without_result,
        shift_codes=shift_codes, off_code=off_code, notes=notes)
    return plan


def write_copy(original: Path, out: Path, plan: Plan) -> set[tuple[int, int]]:
    """Save a modified copy to ``out``. Returns cells that could not be written (merged cells)."""
    keep = original.suffix.lower() == ".xlsm"
    skipped: set[tuple[int, int]] = set()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(original, keep_vba=keep, keep_links=True)
        ws = wb[plan.sheet]
        for (r, c), v in plan.writes.items():
            cell = ws.cell(row=r, column=c)
            if isinstance(cell, MergedCell):
                skipped.add((r, c))
                continue
            cell.value = v
            if isinstance(v, str) and v.startswith("="):
                cell.data_type = "s"
        # openpyxl writes no cached formula results; ask Excel to recalculate when the copy is opened
        wb.calculation.fullCalcOnLoad = True
        wb.save(out)
        wb.close()
    for k in skipped:
        plan.writes.pop(k, None)
    return skipped


def validate_writeback(original: Path, out: Path, plan: Plan) -> tuple[ExportValidation, FeaturePreservation, bool]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(out, read_only=False, data_only=False, keep_vba=False)
    sheets = list(wb.sheetnames)
    mismatches: list[str] = []
    if plan.sheet in sheets:
        ws = wb[plan.sheet]
        for (r, c), v in plan.writes.items():
            got: Any = ws.cell(row=r, column=c).value
            if (got if got != "" else None) != v:
                mismatches.append(f"{plan.sheet}!{L(c)}{r}")
    else:
        mismatches.append(f"sheet '{plan.sheet}' missing")
    wb.close()
    keep = original.suffix.lower() == ".xlsm"
    pres = compare_workbooks(original, out, keep_vba=keep,
                             exclude={(plan.sheet, r, c) for (r, c) in plan.writes},
                             intended=frozenset({RECALC_LABEL}))
    recalc = bool(read_package(out).features.full_calc_on_load)
    val = ExportValidation(reopened=True, sheets=sheets, cells_checked=len(plan.writes), mismatches=len(mismatches),
                           mismatch_examples=mismatches[:10], ok=not mismatches)
    return val, pres, recalc

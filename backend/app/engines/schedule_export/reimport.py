"""Independent check of a written export: read it back with the schedule *importer*.

The read-back in ``validate_*`` confirms that cells hold what the plan intended, but it uses the
plan's own coordinates. Here the importer detects the grid in the written file by itself (its own
axis and person detection) and decodes the schedule; the decoded schedule must equal the exported
result. A cell-mapping bug in the exporter shows up as a mismatch.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from app.engines.schedule_import.engine import detect_sheet
from app.engines.schedule_import.grid import UNKNOWN, open_books, read_sheet, sheet_states
from app.engines.schedule_export.standalone import ABSENT, expected_grid
from app.models.schedule_import import ImportProvenance
from app.models.scheduling import ScheduleResult, SchedulingProblem


def _sheet(path: Path, sheet_name: str):
    states = sheet_states(path)
    values_wb, formulas_wb = open_books(path)
    try:
        return read_sheet(values_wb, formulas_wb, sheet_name, states.get(sheet_name, "visible"))
    finally:
        values_wb.close()
        formulas_wb.close()


def _detected(path: Path, sheet_name: str, borrow_from: Path | None = None):
    """Detect grids on a sheet. A library-saved copy has no cached formula results, so formula cells
    (labels, dates computed by formulas) are blank until Excel recalculates. With ``borrow_from`` the
    original's cached results are used for exactly those cells; ``compare_workbooks`` has already verified
    that every formula outside the changed cells is unchanged, and the changed cells are literals, read
    from the copy itself."""
    sheet = _sheet(path, sheet_name)
    if borrow_from is not None:
        orig = _sheet(borrow_from, sheet_name)
        for i, j in list(sheet.unknown):
            if i < orig.nrows and j < orig.ncols and (i, j) in orig.formulas and (i, j) not in orig.unknown:
                sheet.rows[i][j] = orig.rows[i][j]
                sheet.unknown.discard((i, j))
    return detect_sheet(sheet)


def _matching(path: Path, source: ImportProvenance, borrow_from: Path | None = None):
    g = source.geometry
    assert g is not None
    for d in _detected(path, source.sheet, borrow_from):
        c = d.candidate
        if (c.layout == source.layout and c.axis.kind == g.axis_kind and c.axis.index == g.axis_index
                and c.label_index == g.label_index and [p.index for p in c.people] == g.person_indexes):
            return d
    return None


def _cells(det, source: ImportProvenance, problem: SchedulingProblem, import_start: dt.date) -> dict:
    """(employee id, run day) -> cell text | None | UNKNOWN, first occurrence of each day."""
    inv = {line: eid for eid, line in source.geometry.employee_index.items()}  # type: ignore[union-attr]
    out: dict[tuple[str, int], object] = {}
    for col, pc in zip(det.found.columns, det.candidate.people):
        eid = inv.get(pc.index)
        if eid is None:
            continue
        for k, day_value in enumerate(det.days):
            if isinstance(day_value, dt.date):
                day = (day_value - problem.start_date).days
            else:
                day = (import_start + dt.timedelta(days=int(day_value) - 1) - problem.start_date).days
            if 0 <= day < problem.days:
                out.setdefault((eid, day), col.values[k])
    return out


def reimport_writeback(original: Path, written: Path, source: ImportProvenance, import_start: dt.date,
                       problem: SchedulingProblem, result: ScheduleResult) -> tuple[int, list[str]]:
    """(cells checked, mismatch descriptions without cell contents)."""
    before_det = _matching(original, source)
    after_det = _matching(written, source, borrow_from=original)
    if before_det is None or after_det is None:
        return 0, ["The importer could not find the grid again in the " + ("original" if before_det is None
                                                                          else "written copy")]
    before = _cells(before_det, source, problem, import_start)
    after = _cells(after_det, source, problem, import_start)
    decisions = {d.value: d for d in source.decisions}
    codes = {d.shift_id for d in source.decisions if d.kind == "shift"}
    assigned = {(a.employee_id, a.day): a.shift_id for a in result.assignments}
    names = {e.id for e in problem.employees}
    formula_cells = {k for k, v in before.items() if v is UNKNOWN}
    checked = 0
    mismatches: list[str] = []
    for key, old in before.items():
        eid, day = key
        if eid not in names or key in formula_cells:
            continue
        new = after.get(key)
        old_kind = decisions[old].kind if isinstance(old, str) and old in decisions else None
        checked += 1
        if old_kind in ("absence", "ignore"):
            if new != old:
                mismatches.append(f"{eid} day {day}: an {old_kind} cell was changed")
            continue
        want = assigned.get(key)
        if want is not None and want not in codes:
            continue  # unwritable by design (reported in the plan)
        got = decisions[new].shift_id if isinstance(new, str) and new in decisions and \
            decisions[new].kind == "shift" else None
        if isinstance(new, str) and new not in decisions:
            mismatches.append(f"{eid} day {day}: the copy holds a value the import never mapped")
        elif got != want:
            mismatches.append(f"{eid} day {day}: expected {want or 'no shift'}, the copy decodes to {got or 'no shift'}")
    return checked, mismatches


def reimport_standalone(written: Path, problem: SchedulingProblem, result: ScheduleResult) -> tuple[int, list[str]]:
    """The standalone Schedule sheet is a people-as-rows grid: the importer must find the same people,
    dates and codes."""
    found = [d for d in _detected(written, "Schedule") if d.candidate.layout == "people_rows"]
    if not found:
        return 0, ["The importer found no people-as-rows grid on the Schedule sheet"]
    det = max(found, key=lambda d: len(d.candidate.people))
    c = det.candidate
    problems: list[str] = []
    labels = [p.label for p in c.people]
    if labels != [e.name.strip()[:200] for e in problem.employees]:
        problems.append(f"people differ: {len(labels)} found, {len(problem.employees)} expected")
    if c.axis.start_date != problem.start_date or c.axis.span_days != problem.days:
        problems.append("the date axis differs from the result's horizon")
    expected = expected_grid(problem, result)
    checked = 0
    for i, (col, _pc) in enumerate(zip(det.found.columns, c.people)):
        if i >= len(problem.employees):
            break
        for k, day_value in enumerate(det.days):
            d = (day_value - problem.start_date).days
            checked += 1
            want = expected.get((5 + i, 3 + d))
            got = col.values[k]
            if got != want:
                problems.append(f"employee {i + 1} day {d}: expected {want or 'empty'}, found {got or 'empty'}"
                                if want in (None, ABSENT) or got in (None, ABSENT) else
                                f"employee {i + 1} day {d}: shift code differs")
    return checked, problems

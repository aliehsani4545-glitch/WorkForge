"""Schedule export: standalone workbook and write-back into a copy of the imported workbook.

All fixtures are synthetic. The original's hash must never change.
"""

from __future__ import annotations

import datetime as dt
import zipfile
from pathlib import Path

import openpyxl
import pytest

from app.engines.file_intelligence.hashing import sha256_file
from app.engines.schedule_export import (build_standalone, plan_writeback, validate_standalone, validate_writeback,
                                         write_copy)
from app.engines.schedule_export.reimport import reimport_standalone, reimport_writeback
from app.engines.schedule_import import ImportRefused, build_problem, propose
from app.models.scheduling import Assignment, Employee, ScheduleResult, SchedulingProblem
from tests.engines.schedule_import.test_schedule_import import _request, days_rows_book, people_rows_book

VBA = b"\xd0\xcf\x11\xe0 synthetic VBA project, never executed"


def result_of(assignments: list[Assignment]) -> ScheduleResult:
    return ScheduleResult(status="feasible", status_explanation="test", objective=None, best_bound=None,
                          wall_time_seconds=0.0, assignments=assignments, employees=[], fairness=None,
                          coverage_shortfalls=[], tight_cells=0, conflicts=[], hard_violations=[], risks=[], notes=[])


def imported(path: Path, **over):
    p = propose(path, "f", path.name)
    c = p.candidates[0]
    problem, report, prov = build_problem(path, "f", path.name, c, _request(p, c, **over))
    return problem, prov


def cell_of(ws, day_index_row: int, person_col: int):
    return ws.cell(row=day_index_row, column=person_col).value


# ------------------------------------------------------------------ standalone
def test_standalone_workbook_is_values_only_and_validated(tmp_path):
    problem, _ = imported(days_rows_book(tmp_path / "s.xlsx"))
    problem = problem.model_copy(update={"employees": [problem.employees[0].model_copy(update={"name": "=1+1"}),
                                                       *problem.employees[1:]]})
    result = result_of(list(problem.baseline or []))
    out = tmp_path / "out.xlsx"
    build_standalone(out, problem, result, [("Run", "srn_x")], "Baseline")
    v = validate_standalone(out, problem, result)
    assert v.ok and v.mismatches == 0 and v.sheets == ["Schedule", "Assignments", "Shifts", "Coverage", "Fairness", "About"]
    assert v.cells_checked == len(problem.employees) * problem.days
    wb = openpyxl.load_workbook(out)
    assert wb["Schedule"]["A5"].value == "=1+1" and wb["Schedule"]["A5"].data_type == "s"  # text, not a formula
    absent = sum(1 for row in wb["Schedule"].iter_rows(min_row=5, values_only=True) for v in row if v == "ABS")
    assert absent == sum(a.to_day - a.from_day + 1 for e in problem.employees for a in e.absences)


def test_standalone_validation_detects_a_wrong_cell(tmp_path):
    problem, _ = imported(days_rows_book(tmp_path / "s.xlsx"))
    result = result_of(list(problem.baseline or []))
    out = tmp_path / "out.xlsx"
    build_standalone(out, problem, result, [], "Baseline")
    wb = openpyxl.load_workbook(out)
    wb["Schedule"].cell(row=5, column=3).value = "zzz"
    wb.save(out)
    v = validate_standalone(out, problem, result)
    assert not v.ok and v.mismatch_examples[0] == "Schedule!C5"


# ------------------------------------------------------------------ write-back
def _days(problem: SchedulingProblem) -> list[int]:
    return sorted({a.day for a in problem.baseline or []})


def test_write_back_changes_only_planned_cells_and_keeps_the_original(tmp_path):
    path = days_rows_book(tmp_path / "s.xlsx")
    problem, prov = imported(path)
    sha = sha256_file(path)
    base = list(problem.baseline or [])
    first = base[0]
    flipped = Assignment(employee_id=first.employee_id, day=first.day,
                         shift_id="late" if first.shift_id == "early" else "early")
    removed = base[1]
    result = result_of([flipped] + base[2:])
    plan = plan_writeback(path, prov, problem.start_date, problem, result)
    assert plan.model.cells_to_change == 2
    assert plan.model.shift_codes == {"early": "07-15:30", "late": "13:30-22"}
    assert plan.model.off_code == "Ledig"
    assert plan.model.formula_cells_skipped == 0 and plan.model.unwritable_cells == 0
    out = tmp_path / "copy.xlsx"
    write_copy(path, out, plan)
    val, pres, recalc = validate_writeback(path, out, plan)
    assert val.ok and val.cells_checked == 2
    assert pres.formulas_changed == 0 and pres.values_changed == 0 and pres.safe_to_save_with_library
    assert recalc
    assert sha256_file(path) == sha
    ws = openpyxl.load_workbook(out)["Dagschema"]
    col = {e.id: 4 + i for i, e in enumerate(problem.employees)}
    row = {d: 5 + i for i, d in enumerate(sorted({a.day for a in base} | {x for x in range(problem.days)
                                                                         if (problem.start_date + dt.timedelta(x)).weekday() < 5}))}
    assert ws.cell(row=row[first.day], column=col[first.employee_id]).value == plan.model.shift_codes[flipped.shift_id]
    assert ws.cell(row=row[removed.day], column=col[removed.employee_id]).value == "Ledig"


def test_formula_cells_are_never_overwritten(tmp_path):
    path = days_rows_book(tmp_path / "f.xlsx")
    wb = openpyxl.load_workbook(path)
    wb["Dagschema"].cell(5, 4, '="07-15:30"')  # no cached value: imported as unknown
    wb.save(path)
    problem, prov = imported(path)
    e1 = problem.employees[0].id
    result = result_of([Assignment(employee_id=e1, day=0, shift_id="late")] + [
        a for a in problem.baseline or [] if not (a.employee_id == e1 and a.day == 0)])
    plan = plan_writeback(path, prov, problem.start_date, problem, result)
    assert plan.model.formula_cells_skipped == 1
    assert any("holds a formula" in n for n in plan.model.notes)
    assert (5, 4) not in plan.writes
    out = tmp_path / "copy.xlsx"
    write_copy(path, out, plan)
    assert openpyxl.load_workbook(out)["Dagschema"].cell(5, 4).value == '="07-15:30"'


def test_added_employee_and_uncoded_shift_are_reported_unwritable(tmp_path):
    path = days_rows_book(tmp_path / "s.xlsx")
    problem, prov = imported(path)
    extra = Employee(id="new1", name="New person")
    from app.models.scheduling import ShiftType
    scen = problem.model_copy(update={"employees": [*problem.employees, extra],
                                      "shifts": [*problem.shifts, ShiftType(id="night", name="Night", start="22:00",
                                                                            end="06:00")]})
    e1 = problem.employees[0].id
    day = next(a.day for a in problem.baseline or [] if a.employee_id == e1)  # a shift day, not an absence
    result = result_of([Assignment(employee_id="new1", day=0, shift_id="early"),
                        Assignment(employee_id="new1", day=1, shift_id="early"),
                        Assignment(employee_id=e1, day=day, shift_id="night")])
    plan = plan_writeback(path, prov, problem.start_date, scen, result)
    assert plan.model.employees_not_in_workbook == ["New person"]
    assert plan.model.unwritable_cells == 3
    assert any("no code" in r for r in plan.model.unwritable_reasons)


def test_removed_employee_cells_are_left_unchanged(tmp_path):
    path = days_rows_book(tmp_path / "s.xlsx")
    problem, prov = imported(path)
    gone = problem.employees[1].id
    scen = problem.model_copy(update={"employees": [e for e in problem.employees if e.id != gone],
                                      "baseline": [a for a in problem.baseline or [] if a.employee_id != gone]})
    plan = plan_writeback(path, prov, problem.start_date, scen, result_of(list(scen.baseline or [])))
    assert plan.model.employees_without_result == [gone]
    assert plan.model.cells_to_change == 0


def test_write_back_refuses_a_changed_workbook_and_old_models(tmp_path):
    path = days_rows_book(tmp_path / "s.xlsx")
    problem, prov = imported(path)
    with pytest.raises(ImportRefused, match="before write-back"):
        plan_writeback(path, prov.model_copy(update={"geometry": None}), problem.start_date, problem,
                       result_of([]))
    wb = openpyxl.load_workbook(path)
    wb["Dagschema"]["A1"] = "edited"
    wb.save(path)
    with pytest.raises(ImportRefused, match="changed since"):
        plan_writeback(path, prov, problem.start_date, problem, result_of([]))


def test_xlsm_write_back_keeps_vba_bytes(tmp_path):
    src = days_rows_book(tmp_path / "s.xlsx")
    path = tmp_path / "s.xlsm"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(path, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "[Content_Types].xml":
                data = data.replace(b"</Types>", b'<Default Extension="bin" ContentType="application/'
                                                 b'vnd.ms-office.vbaProject"/></Types>')
            zout.writestr(item, data)
        zout.writestr("xl/vbaProject.bin", VBA)
    sha = sha256_file(path)
    problem, prov = imported(path)
    base = list(problem.baseline or [])
    plan = plan_writeback(path, prov, problem.start_date, problem, result_of(base[1:]))
    out = tmp_path / "copy.xlsm"
    write_copy(path, out, plan)
    with zipfile.ZipFile(out) as z:
        assert z.read("xl/vbaProject.bin") == VBA
    val, pres, _ = validate_writeback(path, out, plan)
    assert val.ok
    assert next(c.status for c in pres.checks if c.feature == "VBA project") == "preserved"
    assert sha256_file(path) == sha


def test_read_back_mismatch_is_detected(tmp_path):
    path = days_rows_book(tmp_path / "s.xlsx")
    problem, prov = imported(path)
    base = list(problem.baseline or [])
    plan = plan_writeback(path, prov, problem.start_date, problem, result_of(base[1:]))
    out = tmp_path / "copy.xlsx"
    write_copy(path, out, plan)
    key = next(iter(plan.writes))
    plan.writes[key] = "something else"
    val, _, _ = validate_writeback(path, out, plan)
    assert not val.ok and val.mismatches == 1


# ------------------------------------------------------------------ independent read-back by the importer
def _changed(problem: SchedulingProblem) -> list[Assignment]:
    base = list(problem.baseline or [])
    return [Assignment(employee_id=a.employee_id, day=a.day, shift_id="late" if a.shift_id == "early" else "early")
            if i % 3 == 0 else a for i, a in enumerate(base) if i % 7 != 2]


@pytest.mark.parametrize("builder", [days_rows_book, people_rows_book], ids=["days_rows", "people_rows"])
def test_importer_decodes_the_written_copy_to_the_exported_schedule(tmp_path, builder):
    path = builder(tmp_path / "s.xlsx")
    problem, prov = imported(path)
    result = result_of(_changed(problem))
    plan = plan_writeback(path, prov, problem.start_date, problem, result)
    assert plan.model.cells_to_change > 0
    out = tmp_path / "copy.xlsx"
    write_copy(path, out, plan)
    checked, problems = reimport_writeback(path, out, prov, problem.start_date, problem, result)
    assert problems == [] and checked == plan.model.target_cells


def test_importer_catches_a_cell_mapping_bug(tmp_path):
    """Shift every write one cell down: the plan's own read-back still passes, the importer does not."""
    path = people_rows_book(tmp_path / "s.xlsx")
    problem, prov = imported(path)
    result = result_of(_changed(problem))
    plan = plan_writeback(path, prov, problem.start_date, problem, result)
    plan.writes = {(r + 1, c): v for (r, c), v in plan.writes.items()}
    out = tmp_path / "copy.xlsx"
    write_copy(path, out, plan)
    val, _, _ = validate_writeback(path, out, plan)
    assert val.ok  # self-consistent: it checks the (wrong) coordinates it wrote to
    _checked, problems = reimport_writeback(path, out, prov, problem.start_date, problem, result)
    assert problems


def test_assignments_on_absence_cells_are_not_written(tmp_path):
    path = days_rows_book(tmp_path / "s.xlsx")
    problem, prov = imported(path)
    e = next(x for x in problem.employees if x.absences)
    day = e.absences[0].from_day
    result = result_of([Assignment(employee_id=e.id, day=day, shift_id="early")])
    plan = plan_writeback(path, prov, problem.start_date, problem, result)
    assert any("absence" in r for r in plan.model.unwritable_reasons)
    assert plan.model.absence_cells_kept > 0
    out = tmp_path / "copy.xlsx"
    write_copy(path, out, plan)
    checked, problems = reimport_writeback(path, out, prov, problem.start_date, problem, result)
    assert problems == []


def test_standalone_is_read_back_by_the_importer(tmp_path):
    problem, _ = imported(days_rows_book(tmp_path / "s.xlsx"))
    result = result_of(_changed(problem))
    out = tmp_path / "out.xlsx"
    build_standalone(out, problem, result, [], "Baseline")
    checked, problems = reimport_standalone(out, problem, result)
    assert problems == [] and checked == len(problem.employees) * problem.days


def test_independent_check_works_when_labels_and_dates_are_formulas(tmp_path):
    """Like the measured real workbook: the grid's labels and dates are formulas (with cached results as
    Excel saves them). The library-saved copy has no cached results, so the check borrows them from the
    original for those formula cells only; the grid cells are read from the copy."""
    import re
    import shutil

    path = days_rows_book(tmp_path / "f.xlsx")
    wb = openpyxl.load_workbook(path)
    ws = wb["Dagschema"]
    labels = {}
    for c in range(4, 8):
        labels[f"Inställningar!A{c - 2}"] = ws.cell(4, c).value
        ws.cell(4, c, f"=Inställningar!A{c - 2}")
    wb.save(path)
    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                text = data.decode("utf-8")
                text = re.sub(r'<c r="([D-G]4)"([^>]*)><f>(Inst[^<]+)</f><v\s*/>',
                              lambda m: f'<c r="{m.group(1)}"{m.group(2)} t="str"><f>{m.group(3)}</f>'
                                        f'<v>{labels[m.group(3)]}</v>', text)
                data = text.encode("utf-8")
            zout.writestr(item, data)
    shutil.move(tmp, path)
    problem, prov = imported(path)
    assert [e.name for e in problem.employees] == ["Alva", "Bror", "Cilla", "Dino"]
    result = result_of(_changed(problem))
    plan = plan_writeback(path, prov, problem.start_date, problem, result)
    out = tmp_path / "copy.xlsx"
    write_copy(path, out, plan)
    checked, problems = reimport_writeback(path, out, prov, problem.start_date, problem, result)
    assert problems == [] and checked == plan.model.target_cells


def test_assignments_sheet_is_a_table_for_file_intelligence_and_rules(tmp_path):
    """Attached to a project, the export's Assignments sheet is a long table the other engines can use."""
    from app.engines.datasets import load_table
    from app.engines.file_intelligence.engine import inspect_file
    from app.engines.schedule_export.standalone import ASSIGNMENT_COLUMNS
    problem, _ = imported(days_rows_book(tmp_path / "s.xlsx"))
    result = result_of(_changed(problem))
    out = tmp_path / "out.xlsx"
    build_standalone(out, problem, result, [], "Baseline")
    tables = [t for t in inspect_file(out).tables if t.sheet == "Assignments"]
    assert len(tables) == 1
    t = tables[0]
    assert [c.name for c in t.columns] == ASSIGNMENT_COLUMNS and t.row_count == len(result.assignments)
    df = load_table(out, t.table_id).df
    assert df.height == len(result.assignments)
    assert set(df["Shift"].unique().to_list()) <= {s.id for s in problem.shifts}
    assert str(df.schema["Hours"]).startswith("Float") and str(df.schema["Date"]) in ("Date", "Datetime(time_unit='us', time_zone=None)")
    v = validate_standalone(out, problem, result)
    assert v.ok
    # a wrong row in the Assignments sheet is caught by the read-back
    import openpyxl as _o
    wb = _o.load_workbook(out)
    wb["Assignments"]["F2"] = "zz"
    wb.save(out)
    assert not validate_standalone(out, problem, result).ok

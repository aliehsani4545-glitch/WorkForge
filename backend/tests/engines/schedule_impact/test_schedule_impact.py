"""Change impact: hand-computed model numbers, and formula dependents on synthetic workbooks."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import openpyxl
from openpyxl.workbook.defined_name import DefinedName

from app.engines.file_intelligence.hashing import sha256_file
from app.engines.schedule_impact import analyse_impact, analyse_workbook
from app.engines.schedule_import import build_problem, propose
from app.engines.scheduling import evaluate
from app.models.scheduling import (AddEmployeeChange, Assignment, Demand, Employee, EvaluateRequest,
                                   RemoveEmployeeChange, ScheduleResult, SchedulingProblem, SetFteChange, ShiftType)
from tests.engines.schedule_import.test_schedule_import import CODES, _code, _request

START = dt.date(2026, 1, 5)  # a Monday


def problem() -> SchedulingProblem:
    return SchedulingProblem(
        name="Ward", start_date=START, days=14,
        shifts=[ShiftType(id="D", name="Day", start="07:00", end="15:00"),
                ShiftType(id="N", name="Night", start="22:00", end="06:00", workload_weight=1.5, tags=["night"],
                          required_qualifications=["nurse"])],
        employees=[Employee(id="e1", name="A", team="A", qualifications=["nurse"]),
                   Employee(id="e2", name="B", team="A", qualifications=["nurse"]),
                   Employee(id="e3", name="C", team="B", fte=0.5),
                   Employee(id="e4", name="D", team="B")],
        demand=[Demand(shift_id="D", min_staff=1), Demand(shift_id="N", min_staff=1)])


NEW = AddEmployeeChange(employee=Employee(id="e5", name="E", team="B", qualifications=["nurse"]))


# ------------------------------------------------------------------ model numbers (computed by hand)
def test_adding_a_person_composition_capacity_rotation_fairness():
    r = analyse_impact(problem(), [NEW])
    c = r.composition
    assert (c.employees_before, c.employees_after) == (4, 5)
    assert {(t.team, t.before, t.after) for t in c.teams} == {("A", 2, 2), ("B", 2, 3)}
    nurse = next(q for q in c.qualifications if q.qualification == "nurse")
    assert (nurse.holders_before, nurse.holders_after, nurse.peak_daily_need) == (2, 3, 1)
    assert nurse.status_before == nurse.status_after == "ok" and c.changed_qualifications == ["nurse"]
    assert nurse.teams_after == {"A": 2, "B": 1}
    cap = r.capacity
    # 14 day + 14 night shifts; everyone can work 12 of 14 days (6 consecutive days at most)
    assert (cap.required_shifts_before, cap.required_shifts_after) == (28, 28)
    assert (cap.capacity_before, cap.capacity_after) == (48, 60)
    assert (cap.available_person_days_before, cap.available_person_days_after) == (56, 70)
    assert (cap.utilisation_before, cap.utilisation_after) == (round(28 / 48, 4), round(28 / 60, 4))
    assert cap.tight_cells_before == cap.tight_cells_after == 0
    rot = {i.key: i for i in r.rotation.items}
    # 4 weekend days x 2 shifts = 8 slots; eligible FTE 3.5 -> 4.5
    assert rot["weekend"].slots_before == 8
    assert rot["weekend"].per_fte_per_4_weeks_before == round(8 / 3.5 * 2, 2)
    assert rot["weekend"].per_fte_per_4_weeks_after == round(8 / 4.5 * 2, 2)
    # nights: 14 slots shared by the nurses (2 -> 3 FTE)
    assert (rot["tag:night"].per_fte_per_4_weeks_before, rot["tag:night"].per_fte_per_4_weeks_after) == (14.0, 9.33)
    assert r.rotation.basis == "derived_from_demand"
    f = r.fairness
    # demand workload 14 x 8 + 14 x 8 x 1.5 = 280 weighted hours; capacity 49 -> 63 FTE-days
    assert (f.demand_workload_before, f.demand_workload_after) == (280.0, 280.0)
    assert (f.target_per_fte_before, f.target_per_fte_after) == (80.0, round(280 * 14 / 63, 2))
    p1 = next(p for p in f.persons if p.employee_id == "e1")
    assert (p1.demand_target_before, p1.demand_target_after) == (80.0, round(280 * 14 / 63, 2))
    p5 = next(p for p in f.persons if p.employee_id == "e5")
    assert p5.status == "added" and p5.demand_target_before is None
    assert "solved_run" not in f.basis
    assert r.workbook.status == "skipped"
    assert not [x for x in r.risks if x.category in ("capacity", "dependency")]


def test_removing_a_nurse_leaves_no_reserve_and_no_slack():
    r = analyse_impact(problem(), [RemoveEmployeeChange(employee_id="e2")])
    nurse = next(q for q in r.composition.qualifications if q.qualification == "nurse")
    assert (nurse.status_before, nurse.status_after) == ("ok", "no_reserve")
    assert r.capacity.tight_cells_after == 14  # every night: one eligible nurse for one required
    ids = {x.id: x for x in r.risks}
    assert ids["RSK-IMP-QUAL-nurse"].severity == "high"
    assert ids["RSK-IMP-TIGHT"].severity == "high"
    rot = {i.key: i for i in r.rotation.items}
    assert rot["tag:night"].per_fte_per_4_weeks_after == 28.0
    assert "RSK-IMP-ROT-tag:night" in ids
    assert r.fairness.target_per_fte_after == 112.0


def test_removing_both_nurses_makes_nights_impossible():
    r = analyse_impact(problem(), [RemoveEmployeeChange(employee_id="e1"), RemoveEmployeeChange(employee_id="e2")])
    ids = {x.id: x for x in r.risks}
    assert ids["RSK-IMP-QUAL-nurse"].severity == "critical"
    assert r.capacity.impossible_cells_after == 14 and "RSK-IMP-COV" in ids


def test_unknown_employee_is_reported_not_applied():
    r = analyse_impact(problem(), [SetFteChange(employee_id="nobody", fte=0.5)])
    assert r.applied_warnings and "unknown employee" in r.applied_warnings[0]
    assert r.capacity.capacity_before == r.capacity.capacity_after


def test_solved_run_gives_deviations_under_reshared_targets():
    prob = problem()
    assignments = ([Assignment(employee_id="e1", day=d, shift_id="N") for d in range(7)]
                   + [Assignment(employee_id="e2", day=d, shift_id="N") for d in range(7, 14)]
                   + [Assignment(employee_id="e3", day=d, shift_id="D") for d in range(7)]
                   + [Assignment(employee_id="e4", day=d, shift_id="D") for d in range(7, 14)])
    ev = evaluate(EvaluateRequest(problem=prob, assignments=assignments))
    run = ScheduleResult(status="feasible", status_explanation="t", objective=None, best_bound=None,
                         wall_time_seconds=0, assignments=assignments, employees=ev.employees, fairness=ev.fairness,
                         coverage_shortfalls=[], tight_cells=0, conflicts=[], hard_violations=[], risks=[], notes=[])
    r = analyse_impact(prob, [NEW], run=run, run_id="srn_x")
    f = r.fairness
    assert "solved_run" in f.basis and f.run_id == "srn_x"
    p1 = next(p for p in f.persons if p.employee_id == "e1")
    # e1 works 7 nights = 84 weighted hours; target 80 before, 280 x 14/63 after
    assert (p1.run_load, p1.run_deviation_before) == (84.0, 4.0)
    assert p1.run_deviation_after == round(84 - 280 * 14 / 63, 2)
    p5 = next(p for p in f.persons if p.employee_id == "e5")
    assert p5.run_deviation_after == round(-280 * 14 / 63, 2)
    assert "RSK-IMP-FAIR" in {x.id for x in r.risks}


# ------------------------------------------------------------------ workbook formulas
PEOPLE = ["Alva", "Bror", "Cilla", "Dino"]


def dependent_book(path: Path) -> Path:
    """People as rows 4..7 on 'Plan' (labels in column A, dates from column C), plus every kind of dependent."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Plan"
    ws.cell(3, 1, "Namn")
    for d in range(28):
        ws.cell(3, 3 + d, START + dt.timedelta(days=d))
    for k, name in enumerate(PEOPLE):
        ws.cell(4 + k, 1, name)
        for d in range(28):
            v = _code(k, d)
            if v is not None:
                ws.cell(4 + k, 3 + d, v)
    t = wb.create_sheet("Totals")
    t["A1"] = "=COUNTA(Plan!A4:A7)"        # ends at the last person
    t["A2"] = "=COUNTIF(Plan!C4:AD12,\"Semester\")"  # continues past the block
    t["A3"] = "=COUNTA(Plan!C4:C5)"        # first two people only
    t["A4"] = "=COUNTA(Plan!A:A)"          # whole column
    t["A5"] = "=COUNTA(INDIRECT(\"Plan!C4:C7\"))"
    t["A6"] = "=COUNTA(Staff)"
    c = wb.create_sheet("Copy")             # one formula line per person
    for r in range(4, 8):
        for col in range(3, 6):
            c.cell(r, col, f"=Plan!{openpyxl.utils.get_column_letter(col)}{r}")
    lk = wb.create_sheet("Lookup")
    lk["B1"] = "=Plan!D6"                    # one particular person
    dn = wb.create_sheet("Down")
    dn["A1"] = "=COUNTA(Copy!C4:E7)"         # reads the copies (level 2)
    dn["A2"] = "=Down!A1*2"                  # level 3
    wb.defined_names["Staff"] = DefinedName("Staff", attr_text="Plan!$A$4:$A$7")
    wb.save(path)
    return path


def imported(path: Path):
    p = propose(path, "f", path.name)
    cand = next(c for c in p.candidates if c.sheet == "Plan")
    problem_, _report, prov = build_problem(path, "f", path.name, cand, _request(p, cand))
    return problem_, prov


def _by(w):
    return {(d.kind, d.sheet, d.level): d for d in w.dependents}


def test_workbook_dependents_of_an_added_person(tmp_path):
    path = dependent_book(tmp_path / "plan.xlsx")
    sha = sha256_file(path)
    prob, prov = imported(path)
    assert prov.layout == "people_rows" and len(prob.employees) == 4
    w = analyse_workbook(path, prov, [NEW])
    deps = _by(w)
    assert w.status == "analysed" and w.person_lines == 4 and w.last_person_line == 7
    ends = deps[("range_ends_at_last_person", "Totals", 1)]
    assert ends.formula_cells == 1 and ends.counts_people and ends.example_cell == "Totals!A1"
    assert deps[("range_extends_past_block", "Totals", 1)].formula_cells == 1
    assert deps[("partial_block", "Totals", 1)].person_lines_read == 2
    assert deps[("whole_lines", "Totals", 1)].formula_cells == 1
    fam = deps[("per_person_family", "Copy", 1)]
    assert (fam.formula_cells, fam.person_lines_read, fam.families) == (12, 4, 1)
    assert deps[("specific_person", "Lookup", 1)].formula_cells == 1
    assert deps[("indirect", "Down", 2)].formula_cells == 1
    assert deps[("indirect", "Down", 3)].formula_cells == 1
    assert any("INDIRECT or OFFSET" in n for n in w.notes)
    assert any("'Staff'" in n and "ends at the last person line" in n for n in w.notes)
    r = analyse_impact(prob, [NEW], workbook=w)
    ids = {x.id: x for x in r.risks}
    assert {"RSK-IMP-WB-RANGE", "RSK-IMP-WB-FAMILY"} <= set(ids)
    assert any("indirectly" in e for e in ids["RSK-IMP-WB-FAMILY"].evidence)
    assert sha256_file(path) == sha


def test_workbook_reads_of_a_removed_person(tmp_path):
    path = dependent_book(tmp_path / "plan.xlsx")
    prob, prov = imported(path)
    third = next(eid for eid, line in prov.geometry.employee_index.items() if line == 6)
    change = [RemoveEmployeeChange(employee_id=third)]
    w = analyse_workbook(path, prov, change)
    assert w.removed_lines == {third: 6}
    assert w.reads_of_removed_lines == 4  # three copies on row 6 and the lookup
    r = analyse_impact(prob, change, workbook=w)
    assert "RSK-IMP-WB-REMOVED" in {x.id for x in r.risks}
    assert "RSK-IMP-WB-FAMILY" not in {x.id for x in r.risks}


def test_people_as_columns(tmp_path):
    """Days as rows, people as columns: a total that stops at the last person column, and per-person copies."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Plan"
    ws.cell(1, 1, "Datum")
    for k, name in enumerate(PEOPLE):
        ws.cell(1, 2 + k, name)
    for d in range(21):
        ws.cell(2 + d, 1, START + dt.timedelta(days=d))
        for k in range(len(PEOPLE)):
            ws.cell(2 + d, 2 + k, CODES[(k + d) % len(CODES)])
    s = wb.create_sheet("Sum")
    s["A1"] = "=COUNTIF(Plan!B2:E22,\"Semester\")"
    c = wb.create_sheet("Copy")
    for col in "BCDE":
        c[f"{col}2"] = f"=Plan!{col}2"
    path = tmp_path / "cols.xlsx"
    wb.save(path)
    prob, prov = imported(path)
    assert prov.layout == "days_rows"
    w = analyse_workbook(path, prov, [NEW])
    deps = _by(w)
    assert w.last_person_line == 5
    assert deps[("range_ends_at_last_person", "Sum", 1)].formula_cells == 1
    assert deps[("per_person_family", "Copy", 1)].person_lines_read == 4


def test_no_dependents_is_said_plainly(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Plan"
    ws.cell(3, 1, "Namn")
    for d in range(28):
        ws.cell(3, 3 + d, START + dt.timedelta(days=d))
    for k, name in enumerate(PEOPLE):
        ws.cell(4 + k, 1, name)
        for d in range(28):
            v = _code(k, d)
            if v is not None:
                ws.cell(4 + k, 3 + d, v)
    path = tmp_path / "plain.xlsx"
    wb.save(path)
    prob, prov = imported(path)
    w = analyse_workbook(path, prov, [NEW])
    assert w.dependents == [] and any("No formula reads the person block" in n for n in w.notes)
    r = analyse_impact(prob, [NEW], workbook=w)
    assert not [x for x in r.risks if x.id.startswith("RSK-IMP-WB")]


def test_macro_workbooks_are_flagged_not_analysed(tmp_path):
    path = dependent_book(tmp_path / "plan.xlsx")
    xlsm = tmp_path / "plan.xlsm"
    xlsm.write_bytes(path.read_bytes())
    prob, prov = imported(xlsm)
    w = analyse_workbook(xlsm, prov, [NEW])
    assert any("macro project" in n for n in w.notes)

"""Scheduling results in review packages: finding classes, names withheld, section per mode, schema-valid."""

from __future__ import annotations

import datetime as dt
import json

from app.engines.review_protocol.package_builder import build_review_package
from app.engines.review_protocol.scheduling_findings import ScheduleEvidence, Scrubber
from app.engines.schedule_impact import analyse_impact
from app.engines.scheduling import evaluate
from app.models.reviews import ExportMode
from app.models.schedule_impact import ScheduleImpactRecord, ScheduleImpactRequest
from app.models.scheduling import (Assignment, DayRange, Demand, Employee, EvaluateRequest, RemoveEmployeeChange,
                                   ScheduleResult, SchedulingProblem, ShiftType)
from app.storage.schedule_store import fingerprint
from tests.engines.review_protocol.fixtures import context

SECRET_A = "Signe Sekretsson"
SECRET_B = "Bo Hemligsdotter"


def _problem() -> SchedulingProblem:
    return SchedulingProblem(
        name="Ward", start_date=dt.date(2026, 1, 5), days=7,
        shifts=[ShiftType(id="N", name="Night", start="22:00", end="06:00", required_qualifications=["nurse"])],
        employees=[Employee(id="e001", name=SECRET_A, qualifications=["nurse"], absences=[DayRange(from_day=0, to_day=0)]),
                   Employee(id="e002", name=SECRET_B, qualifications=["nurse"])],
        demand=[Demand(shift_id="N", min_staff=1)])


def _evidence() -> ScheduleEvidence:
    p = _problem()
    # e001 is absent on day 0 but assigned: a hard violation whose message names the person
    assignments = [Assignment(employee_id="e001", day=0, shift_id="N")] + \
        [Assignment(employee_id="e002", day=d, shift_id="N") for d in range(2, 7)]
    ev = evaluate(EvaluateRequest(problem=p, assignments=assignments))
    run = ScheduleResult(status="feasible", status_explanation=f"Solved; {SECRET_A} works night 0",
                         objective=None, best_bound=None, wall_time_seconds=0, assignments=assignments,
                         employees=ev.employees, fairness=ev.fairness, coverage_shortfalls=ev.coverage_shortfalls,
                         tight_cells=0, conflicts=[], hard_violations=ev.hard_violations, risks=ev.risks, notes=[])
    change = [RemoveEmployeeChange(employee_id="e002")]
    rep = analyse_impact(p, change)
    impact = ScheduleImpactRecord(impact_id="SCI-20261130-0000abcd", project_id="prj_x", model_id="sch_x",
                                  created_at=dt.datetime(2026, 11, 30, tzinfo=dt.UTC), problem_fingerprint=fingerprint(p),
                                  request=ScheduleImpactRequest(changes=change), report=rep)
    return ScheduleEvidence(model_id="sch_x", model_name="Ward", fingerprint=fingerprint(p), problem=p,
                            run_id="srn_0000000000000001", run=run, impact=impact)


def test_scheduling_findings_classes_and_names_withheld():
    ev = _evidence()
    pkg = build_review_package(context(ExportMode.metadata_only, schedules=[ev]))
    sched = [f for f in pkg["findings"] if f["engine"] == "scheduling"]
    cats = {f["category"]: f for f in sched}
    hard = [f for f in sched if f["category"] == "schedule_hard_violation"]
    assert hard and all(f["finding_class"] == "confirmed" for f in hard)
    assert any("e001" in " ".join(f["evidence"]) for f in hard)  # the absence violation, by id
    assert cats["schedule_coverage_shortfall"]["finding_class"] == "confirmed"  # day 1 has nobody
    impact = [f for f in sched if f["category"].startswith("change_impact_")]
    assert impact and all(f["finding_class"] == "potential_problem" for f in impact)
    assert any("remove_employee employee_id=e002" in f["claim"] for f in impact)
    assert all(f["finding_id"].startswith(("WF-SCHED-", "WF-IMPACT-")) for f in sched)
    section = pkg["scheduling"]["models"][0]
    assert section["model_id"] == "sch_x" and [e["id"] for e in section["employees"]] == ["e001", "e002"]
    assert section["run"]["hard_violations"] >= 1 and section["impact"]["impact_id"] == ev.impact.impact_id
    assert {k["kind"] for k in pkg["scheduling"]["scenario_change_kinds"]} >= {"add_employee", "remove_employee"}
    assert any(m["title"].startswith("Scheduling") for m in pkg["methodology"])
    text = json.dumps(pkg, ensure_ascii=False)
    assert SECRET_A not in text and SECRET_B not in text


def test_findings_only_has_findings_but_no_scheduling_section():
    pkg = build_review_package(context(ExportMode.findings_only, schedules=[_evidence()]))
    assert "scheduling" not in pkg
    assert any(f["engine"] == "scheduling" for f in pkg["findings"])
    assert SECRET_A not in json.dumps(pkg, ensure_ascii=False)


def test_finding_ids_are_stable():
    a = build_review_package(context(ExportMode.findings_only, schedules=[_evidence()]))
    b = build_review_package(context(ExportMode.findings_only, schedules=[_evidence()]))
    ids = lambda p: [f["finding_id"] for f in p["findings"] if f["engine"] == "scheduling"]  # noqa: E731
    assert ids(a) == ids(b) and len(set(ids(a))) == len(ids(a))


def test_scrubber_replaces_whole_names_only():
    s = Scrubber(_problem())
    assert s(f"{SECRET_A} and {SECRET_B}x") == f"e001 and {SECRET_B}x"

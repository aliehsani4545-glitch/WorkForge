"""Scheduling results as review findings, and the scheduling context of a review package.

Sources, per selected scheduling model (only results of the model's *current* version are used):

* the latest schedule run solved from exactly that problem: hard-rule violations found by the
  independent validator, coverage shortfalls, infeasibility conflicts and the run's risk register;
* the latest change-impact analysis of that model version: its risks, as potential problems of
  the proposed change.

Finding-class mapping (documented contract):

* hard-rule violation, coverage shortfall, infeasibility conflict -> ``confirmed``
* risk ``existing_defect`` -> ``confirmed``; risk ``potential_risk`` -> ``potential_problem``
* change-impact risk -> ``potential_problem`` (the change has not been made)

Employee **names are never exported**: the package identifies people by their model ids (for
imported models ``e001``…), and every engine text is scrubbed of the model's employee names.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from types import SimpleNamespace
from datetime import datetime, timedelta
from typing import Any

from app.models.schedule_impact import ScheduleImpactRecord
from app.models.schedule_import import ImportProvenance
from app.models.scheduling import RiskItem, ScheduleResult, SchedulingProblem

ENGINE = "scheduling"
MAX_EXAMPLES = 20
_SEV = {"informational": "info"}
SCENARIO_CHANGE_KINDS = [
    {"kind": "absence", "fields": "employee_id, from_day, to_day (0-based days of the horizon, inclusive)"},
    {"kind": "remove_employee", "fields": "employee_id"},
    {"kind": "add_employee", "fields": "employee {id, name, team, fte, qualifications, ...}"},
    {"kind": "demand_delta", "fields": "shift_id (null = every shift), delta (added to min_staff)"},
    {"kind": "set_fte", "fields": "employee_id, fte (0 < fte <= 1.5)"},
]


@dataclass
class ScheduleEvidence:
    model_id: str
    model_name: str
    fingerprint: str
    problem: SchedulingProblem
    source: ImportProvenance | None = None
    run_id: str | None = None
    run_created_at: datetime | None = None
    run: ScheduleResult | None = None
    impact: ScheduleImpactRecord | None = None
    other_labels: list[str] = field(default_factory=list)  # source-grid person labels not in the model


class Scrubber:
    """Replaces employee names with their ids in engine-generated text."""

    def __init__(self, problem: SchedulingProblem) -> None:
        pairs = sorted(((e.name.strip(), e.id) for e in problem.employees if e.name.strip()),
                       key=lambda p: -len(p[0]))
        self._map = {n: i for n, i in pairs}
        self._rx = (re.compile("(?<![\\w])(" + "|".join(re.escape(n) for n, _ in pairs) + ")(?![\\w])")
                    if pairs else None)

    def __call__(self, text: Any) -> str:
        s = text if isinstance(text, str) else str(text)
        return self._rx.sub(lambda m: self._map[m.group(1)], s) if self._rx is not None else s


def package_scrubber(evidence: list[ScheduleEvidence]) -> Scrubber:
    """One scrubber for the employees of every included model, plus the labels of source-grid lines the import
    excluded (replaced by ``<model id>-excluded-line-<n>``)."""
    people: list[Any] = [e for ev in evidence for e in ev.problem.employees]
    people += [SimpleNamespace(name=label, id=f"{ev.model_id}-excluded-line-{k}")
               for ev in evidence for k, label in enumerate(ev.other_labels, start=1)]
    return Scrubber(SimpleNamespace(employees=people))  # type: ignore[arg-type]


def scrub_tree(value: Any, scrub: Scrubber) -> Any:
    """Every string value in a JSON-like tree with names replaced (keys are WorkForge ids and stay as they are)."""
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, dict):
        return {k: scrub_tree(v, scrub) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub_tree(v, scrub) for v in value]
    return value


def _sev(value: str) -> str:
    return _SEV.get(value, value)


def _loc(ev: ScheduleEvidence, what: str) -> dict[str, Any]:
    return {"description": f"Scheduling model {ev.model_id} ('{ev.model_name}'), {what}"}


def _risk(f: Any, ev: ScheduleEvidence, r: RiskItem, scrub: Scrubber, *, impact: bool, make_id) -> None:
    if impact:
        assert ev.impact is not None
        fid = make_id("WF-IMPACT", ev.model_id, ev.impact.impact_id, r.id)
        changes = ", ".join(_change_text(c) for c in ev.impact.request.changes)
        claim = f"If the proposed change is made ({changes}): {r.title}. {r.description}"
        cls = "potential_problem"
        where = f"impact analysis {ev.impact.impact_id}"
        method = ("Scheduling change-impact analysis: the model is compared before and after the change "
                  "(eligibility, demand, capacity shares" + (", source workbook formulas" if r.id.startswith(
                      "RSK-IMP-WB") else "") + "); nothing is solved")
    else:
        fid = make_id("WF-SCHED", ev.model_id, ev.run_id, r.id)
        claim = f"{r.title}. {r.description}"
        cls = "confirmed" if r.kind == "existing_defect" else "potential_problem"
        where = f"run {ev.run_id}"
        method = "Scheduling risk register: fixed, documented thresholds on the model and the solved schedule"
    f.add(finding_id=fid, engine=ENGINE, category=("change_impact_" if impact else "schedule_") + r.category,
          severity=_sev(r.severity.value), finding_class=cls, claim=scrub(claim),
          evidence=[scrub(e) for e in r.evidence] + ([f"Mitigation: {scrub(r.mitigation)}"] if r.mitigation else []),
          method=method, location=_loc(ev, where))


def _change_text(c: Any) -> str:
    d = c.model_dump()
    if d["kind"] == "add_employee":
        e = d["employee"]
        return (f"add employee {e['id']} (team {e.get('team') or '-'}, FTE {e.get('fte')}, qualifications "
                f"{', '.join(e.get('qualifications') or []) or 'none'})")
    return d["kind"] + " " + ", ".join(f"{k}={v}" for k, v in d.items() if k != "kind")


def schedule_findings(f: Any, evidence: list[ScheduleEvidence], make_id) -> None:
    for ev in evidence:
        scrub = Scrubber(ev.problem)
        run = ev.run
        if run is not None:
            start = ev.problem.start_date
            by_code: dict[str, list] = {}
            for v in run.hard_violations:
                by_code.setdefault(v.code, []).append(v)
            for code, items in sorted(by_code.items()):
                f.add(finding_id=make_id("WF-SCHED", ev.model_id, ev.run_id, "violation", code), engine=ENGINE,
                      category="schedule_hard_violation", severity="critical", finding_class="confirmed",
                      claim=f"The schedule of run {ev.run_id} breaks the hard rule '{code}' {len(items)} time(s).",
                      evidence=[scrub(v.message) for v in items[:MAX_EXAMPLES]],
                      method="Independent re-validation of the returned schedule against every hard rule "
                             "(the solver's output is never trusted)",
                      location=_loc(ev, f"run {ev.run_id}"))
            if run.coverage_shortfalls:
                cells = run.coverage_shortfalls
                f.add(finding_id=make_id("WF-SCHED", ev.model_id, ev.run_id, "coverage"), engine=ENGINE,
                      category="schedule_coverage_shortfall", severity="critical", finding_class="confirmed",
                      claim=f"{len(cells)} day/shift cell(s) of run {ev.run_id} are staffed outside their required "
                            "minimum and maximum.",
                      evidence=[f"day {c.day} ({start + timedelta(days=c.day)}) shift {c.shift_id}: {c.assigned} "
                                f"assigned, {c.required} required" + (f", at most {c.maximum}" if c.maximum is not None
                                                                       else "") + f", {c.eligible} eligible"
                                for c in cells[:MAX_EXAMPLES]],
                      method="Coverage count of the returned schedule per day and shift",
                      location=_loc(ev, f"run {ev.run_id}"))
            if run.conflicts:
                f.add(finding_id=make_id("WF-SCHED", ev.model_id, ev.run_id, "conflicts"), engine=ENGINE,
                      category="schedule_infeasibility", severity="critical", finding_class="confirmed",
                      claim=f"{len(run.conflicts)} conflict(s) make the model infeasible as stated "
                            f"(run status: {run.status.value}).",
                      evidence=[scrub(c.message) for c in run.conflicts[:MAX_EXAMPLES]],
                      method="Necessary-condition pre-checks and the solver's infeasibility core",
                      location=_loc(ev, f"run {ev.run_id}"))
            for r in run.risks:
                if r.id in ("RSK-FEAS-001", "RSK-COV-001"):
                    continue  # stated by the findings above
                _risk(f, ev, r, scrub, impact=False, make_id=make_id)
        if ev.impact is not None:
            for r in ev.impact.report.risks:
                _risk(f, ev, r, scrub, impact=True, make_id=make_id)


def scheduling_section(evidence: list[ScheduleEvidence]) -> dict[str, Any]:
    models = []
    for ev in evidence:
        p = ev.problem
        scrub = Scrubber(p)
        entry: dict[str, Any] = {
            "model_id": ev.model_id, "model_name": scrub(ev.model_name)[:200], "problem_fingerprint": ev.fingerprint,
            "start_date": p.start_date.isoformat(), "days": p.days,
            "shifts": [s.model_dump(mode="json") for s in p.shifts],
            "employees": [{"id": e.id, "team": e.team, "fte": e.fte, "qualifications": e.qualifications,
                           "absence_days": len(e.absent_days(p.days)), "min_shifts": e.min_shifts,
                           "max_shifts": e.max_shifts, "max_consecutive_days": e.max_consecutive_days,
                           "historical_load": e.historical_load} for e in p.employees],
            "demand": [d.model_dump(mode="json") for d in p.demand],
            "rules": p.rules.model_dump(mode="json"),
            "fairness_policy": p.fairness.model_dump(mode="json"),
            "locks": len(p.locks),
            "source_workbook": ({"file_id": ev.source.file_id, "sha256": ev.source.sha256, "sheet": ev.source.sheet,
                                 "layout": ev.source.layout} if ev.source is not None else None),
            "run": None, "impact": None,
        }
        if ev.run is not None:
            r, opt = ev.run, ev.run.optimisation
            entry["run"] = {
                "run_id": ev.run_id, "created_at": ev.run_created_at.isoformat() if ev.run_created_at else None,
                "status": r.status.value, "status_explanation": scrub(r.status_explanation)[:2000],
                "optimisation_quality": opt.quality.value if opt else None,
                "objective": opt.objective if opt else r.objective,
                "lower_bound": opt.lower_bound if opt else r.best_bound,
                "gap_percent": opt.gap_percent if opt else None,
                "assignments": len(r.assignments), "hard_violations": len(r.hard_violations),
                "coverage_shortfalls": len(r.coverage_shortfalls),
                "fairness": r.fairness.model_dump(mode="json") if r.fairness else None,
            }
        if ev.impact is not None:
            rep = ev.impact.report
            entry["impact"] = {
                "impact_id": ev.impact.impact_id, "changes": [_change_text(c) for c in ev.impact.request.changes],
                "summary": [scrub(s) for s in rep.summary], "risks": [r.id for r in rep.risks],
                "workbook_status": rep.workbook.status,
                "workbook_dependents": [{"kind": d.kind, "sheet": d.sheet, "formula_cells": d.formula_cells,
                                         "level": d.level} for d in rep.workbook.dependents][:200],
            }
        models.append(entry)
    return {"models": models, "scenario_change_kinds": SCENARIO_CHANGE_KINDS,
            "notes": ["Employee names are withheld; people are identified by their model ids.",
                      "Days are 0-based indices from start_date. A proposed change can be expressed with the "
                      "scenario change kinds listed here; WorkForge re-solves and re-validates it itself."]}


METHODOLOGY = {
    "title": "Scheduling (Engine 09)", "description":
    "Schedules are solved offline (construction heuristic, local search, CP-SAT) and every returned schedule is "
    "re-validated independently against the hard rules. Coverage, fairness (capacity-proportional targets) and "
    "the risk register use fixed, documented thresholds. Optimisation quality is reported as measured: 'optimal' "
    "only when proven. Change-impact analyses compare the model before and after a proposed change without "
    "solving; their rotation figures are derived from minimum demand, and their workbook part parses formula "
    "text statically (INDIRECT/OFFSET, defined names and macros are not traced)."}
LIMITATION = ("Scheduling findings describe the model and the stored run as they are; they do not prove that a "
              "better schedule is impossible unless the run reports a proven optimum. Employee names of the included models "
              "are replaced by their employee ids everywhere in the package (also in file metadata and extracts); "
              "only whole names are matched.")

"""Relationship graphs of a scheduling model: employees, qualifications, shifts and teams.

Edges (directed, "capability flows towards the work"):

* employee -> qualification  ``holds``
* qualification -> shift     ``required_by`` (the shift requires the qualification)
* employee -> team           ``member_of``
* employee -> shift          ``eligible_for`` (the employee holds every qualification the shift requires;
  qualifications only: absences, locks, rest and other rules are not considered). The number of baseline
  assignments is kept as an edge attribute when the model has a baseline.

So the downstream set of an employee is what is affected when that person is unavailable.

Single points of failure (facts or exact calculations on the model): qualifications held by exactly one
employee, qualifications a shift requires that nobody holds, and shifts for which fewer employees are
eligible than the largest minimum staffing demanded.
"""

from __future__ import annotations

from collections import Counter, defaultdict

from app.models.graph import GraphData, GraphEvidence, ScheduleGraphSource
from app.models.results import FindingClass, Severity
from app.models.scheduling import SchedulingProblem

from .common import FindingList, GraphAccumulator, evidence_ref, listing

SEMANTICS = ("employee -> qualification (holds), qualification -> shift (required by), employee -> team "
             "(member of), employee -> shift (eligible for, by qualifications only). Downstream of X = what "
             "is affected when X is unavailable.")


def build_schedule_graph(problem: SchedulingProblem, spec: ScheduleGraphSource, *, model_id: str,
                         model_version: int) -> tuple[GraphData, FindingList, dict[str, int]]:
    acc = GraphAccumulator(directed=True, max_nodes=10**7)
    findings = FindingList("graph.build")

    def ev(path: str, detail: str) -> GraphEvidence:
        return GraphEvidence(kind="model_element", ref=f"{model_id}:{path}"[:500], detail=detail[:2000])

    holders: dict[str, list[str]] = defaultdict(list)
    for i, e in enumerate(problem.employees):
        acc.node(f"employee:{e.id}", e.name, "employee",
                 {"employee_id": e.id, "team": e.team, "fte": e.fte, "absence_ranges": len(e.absences)},
                 ev(f"employees[{i}]", f"Employee {e.id} ({e.name})"))
        for q in sorted(set(e.qualifications)):
            holders[q].append(e.id)
            acc.node(f"qualification:{q}", q, "qualification", {}, ev(f"employees[{i}].qualifications",
                                                                      f"Held by {e.id}"))
            acc.edge(f"employee:{e.id}", f"qualification:{q}", "holds", None,
                     ev(f"employees[{i}].qualifications", f"{e.id} holds {q}"))
        if e.team:
            acc.node(f"team:{e.team}", e.team, "team", {}, ev(f"employees[{i}].team", f"Team of {e.id}"))
            acc.edge(f"employee:{e.id}", f"team:{e.team}", "member_of", None,
                     ev(f"employees[{i}].team", f"{e.id} is in team {e.team}"))

    max_min_staff: dict[str, int] = defaultdict(int)
    for d in problem.demand:
        max_min_staff[d.shift_id] = max(max_min_staff[d.shift_id], d.min_staff)
    required_by: dict[str, list[str]] = defaultdict(list)
    for j, s in enumerate(problem.shifts):
        acc.node(f"shift:{s.id}", s.name, "shift",
                 {"shift_id": s.id, "start": s.start, "end": s.end, "tags": ", ".join(s.tags),
                  "max_min_staff": max_min_staff.get(s.id, 0)},
                 ev(f"shifts[{j}]", f"Shift {s.id} {s.start}-{s.end}"))
        for q in sorted(set(s.required_qualifications)):
            required_by[q].append(s.id)
            acc.node(f"qualification:{q}", q, "qualification", {}, ev(f"shifts[{j}].required_qualifications",
                                                                      f"Required by {s.id}"))
            acc.edge(f"qualification:{q}", f"shift:{s.id}", "required_by", None,
                     ev(f"shifts[{j}].required_qualifications", f"{s.id} requires {q}"))

    assigned = Counter((a.employee_id, a.shift_id) for a in (problem.baseline or []))
    eligible: dict[str, list[str]] = {}
    for j, s in enumerate(problem.shifts):
        req = set(s.required_qualifications)
        eligible[s.id] = [e.id for e in problem.employees if req <= set(e.qualifications)]
        if spec.include_eligibility:
            for e_id in eligible[s.id]:
                acc.edge(f"employee:{e_id}", f"shift:{s.id}", "eligible_for", None,
                         ev(f"shifts[{j}]", f"{e_id} holds every qualification {s.id} requires"),
                         attrs={"baseline_assignments": assigned.get((e_id, s.id), 0)} if problem.baseline else None)

    # ---------------------------------------------------------------- single points of failure
    single_holder = sorted(q for q, hs in holders.items() if len(hs) == 1)
    for q in single_holder:
        shifts = sorted(required_by.get(q, []))
        demanded = [s for s in shifts if max_min_staff.get(s, 0) > 0]
        sev = Severity.high if demanded else (Severity.medium if shifts else Severity.low)
        need = f"; required by shifts {listing(shifts)}" if shifts else "; no shift requires it"
        findings.add(FindingClass.fact, sev,
                     f"Single point of failure: qualification '{q}' is held by one employee only "
                     f"({holders[q][0]}){need}.",
                     [evidence_ref("model_element", f"{model_id}:qualification:{q}", f"held by {holders[q][0]}"),
                      *[evidence_ref("model_element", f"{model_id}:shift:{s}", "requires it") for s in shifts[:20]]],
                     tag="spof")
    uncovered = sorted(q for q in required_by if q not in holders)
    for q in uncovered:
        findings.add(FindingClass.fact, Severity.critical,
                     f"Qualification '{q}' is required by shifts {listing(sorted(required_by[q]))} but no employee "
                     "holds it.",
                     [evidence_ref("model_element", f"{model_id}:shift:{s}", "requires it")
                      for s in sorted(required_by[q])[:20]], tag="uncovered")
    single_shift = []
    short_shift = []
    for s in problem.shifts:
        n_el = len(eligible[s.id])
        need = max_min_staff.get(s.id, 0)
        if need > 0 and n_el < need:
            short_shift.append(s.id)
            findings.add(FindingClass.calculation, Severity.high,
                         f"Shift '{s.id}' needs up to {need} staff on some day but only {n_el} employees are "
                         "eligible by qualifications (before absences and rules).",
                         [evidence_ref("model_element", f"{model_id}:shift:{s.id}", f"eligible: {n_el}")],
                         tag="short")
        elif n_el == 1:
            single_shift.append(s.id)
            findings.add(FindingClass.calculation, Severity.high if need > 0 else Severity.medium,
                         f"Single point of failure: only one employee ({eligible[s.id][0]}) is eligible for shift "
                         f"'{s.id}' by qualifications.",
                         [evidence_ref("model_element", f"{model_id}:shift:{s.id}", f"eligible: {eligible[s.id][0]}")],
                         tag="spof_shift")
    findings.add(FindingClass.limitation, Severity.info,
                 "Eligibility uses qualifications only; absences, locks, rest rules and preferences are not part "
                 "of this graph. Use Scheduling Lab for feasibility.", tag="scope")
    counts = {"single_holder_qualifications": len(single_holder), "uncovered_qualifications": len(uncovered),
              "single_eligible_shifts": len(single_shift), "understaffable_shifts": len(short_shift)}
    graph = acc.build(source_kind="schedule", edge_semantics=SEMANTICS, weight_meaning="none", complete=True,
                      limitations=[], stats={"model_id": model_id, "model_version": model_version,
                                             "employees": len(problem.employees), "shifts": len(problem.shifts),
                                             **counts})
    return graph, findings, counts

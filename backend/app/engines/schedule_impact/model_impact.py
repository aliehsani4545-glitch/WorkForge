"""Model-level change impact: composition, capacity, rotation and fairness, before and after.

Reuses the scheduling engine's own index (eligibility, demand resolution, capacity shares), its
pre-checks and its scenario application, so the numbers mean exactly what they mean elsewhere in
the Scheduling Lab. Nothing is solved here.
"""

from __future__ import annotations

from collections import Counter, defaultdict

from app.engines.scheduling.index import ProblemIndex, build_index, cell_eligible_count
from app.engines.scheduling.metrics import tags_in_use
from app.engines.scheduling.precheck import FAIRNESS_DEVIATION_RATIO, precheck, total_capacity
from app.engines.scheduling.scenarios import apply_scenario
from app.models.schedule_impact import (CapacityImpact, CompositionImpact, FairnessImpact, PersonFairness,
                                        QualificationCoverage, RotationImpact, RotationItem, ShiftCapacity,
                                        TeamCount, WorkbookImpact)
from app.models.scheduling import (AddEmployeeChange, RiskItem, Scenario, ScenarioChange, ScheduleResult,
                                   SchedulingProblem, Severity)

ROTATION_RISE = 0.10  # a rotation item whose frequency rises by 10 % or more is reported


def changed_problem(problem: SchedulingProblem, changes: list[ScenarioChange]) -> tuple[SchedulingProblem, list[str]]:
    return apply_scenario(problem, Scenario(id="impact", name="Impact", changes=changes))


# ------------------------------------------------------------------ composition
def _qual_need(idx: ProblemIndex) -> tuple[dict[str, int], dict[str, list[str]]]:
    per_day: dict[tuple[str, int], int] = defaultdict(int)
    shifts: dict[str, list[str]] = defaultdict(list)
    for s in idx.shifts:
        for q in s.required_qualifications:
            shifts[q].append(s.id)
    for (d, s), cell in idx.cells.items():
        for q in idx.shifts[s].required_qualifications:
            per_day[(q, d)] += cell.required
    peak: dict[str, int] = defaultdict(int)
    for (q, _d), n in per_day.items():
        peak[q] = max(peak[q], n)
    return peak, shifts


def _status(holders: int, peak: int) -> str:
    if peak == 0:
        return "unused"
    if holders == 0:
        return "none"
    return "no_reserve" if holders <= peak else "ok"


def composition(before: ProblemIndex, after: ProblemIndex) -> CompositionImpact:
    tb = Counter(e.team for e in before.employees)
    ta = Counter(e.team for e in after.employees)
    teams = [TeamCount(team=t, before=tb.get(t, 0), after=ta.get(t, 0))
             for t in sorted(set(tb) | set(ta), key=lambda x: (x is None, x or ""))]
    pb, shifts_b = _qual_need(before)
    pa, shifts_a = _qual_need(after)
    quals = set(pb) | set(pa) | {q for e in before.employees for q in e.qualifications} | \
        {q for e in after.employees for q in e.qualifications}
    out: list[QualificationCoverage] = []
    changed: list[str] = []
    for q in sorted(quals):
        hb = sum(1 for e in before.employees if q in e.qualifications)
        ha = sum(1 for e in after.employees if q in e.qualifications)
        per_team = Counter((e.team or "") for e in after.employees if q in e.qualifications)
        peak_b, peak_a = pb.get(q, 0), pa.get(q, 0)
        item = QualificationCoverage(qualification=q, shifts=sorted(set(shifts_a.get(q, [])) | set(shifts_b.get(q, []))),
                                     peak_daily_need=max(peak_b, peak_a), holders_before=hb, holders_after=ha,
                                     status_before=_status(hb, peak_b), status_after=_status(ha, peak_a),  # type: ignore[arg-type]
                                     teams_after=dict(sorted(per_team.items())))
        out.append(item)
        if hb != ha or item.status_before != item.status_after:
            changed.append(q)
    return CompositionImpact(employees_before=len(before.employees), employees_after=len(after.employees),
                             teams=teams, qualifications=out, changed_qualifications=changed)


# ------------------------------------------------------------------ capacity
def _cells(idx: ProblemIndex) -> dict[str, tuple[int, int, int, int]]:
    """shift id -> (required, eligible person-days, tight, impossible)."""
    acc: dict[str, list[int]] = {s.id: [0, 0, 0, 0] for s in idx.shifts}
    for (d, s), cell in idx.cells.items():
        elig = cell_eligible_count(idx, d, s)
        a = acc[idx.shifts[s].id]
        a[0] += cell.required
        a[1] += elig
        a[2] += int(cell.required > 0 and elig == cell.required)
        a[3] += int(elig < cell.required)
    return {k: (v[0], v[1], v[2], v[3]) for k, v in acc.items()}


def _available_days(idx: ProblemIndex) -> int:
    return sum(idx.days - len(a) for a in idx.absent)


def capacity(before: ProblemIndex, after: ProblemIndex) -> CapacityImpact:
    cb, ca = _cells(before), _cells(after)
    conf_b, tight_b = precheck(before)
    conf_a, tight_a = precheck(after)
    req_b = sum(v[0] for v in cb.values())
    req_a = sum(v[0] for v in ca.values())
    cap_b, cap_a = total_capacity(before), total_capacity(after)
    zero = (0, 0, 0, 0)
    return CapacityImpact(
        required_shifts_before=req_b, required_shifts_after=req_a, capacity_before=cap_b, capacity_after=cap_a,
        available_person_days_before=_available_days(before), available_person_days_after=_available_days(after),
        utilisation_before=round(req_b / cap_b, 4) if cap_b else None,
        utilisation_after=round(req_a / cap_a, 4) if cap_a else None,
        tight_cells_before=tight_b, tight_cells_after=tight_a,
        impossible_cells_before=sum(v[3] for v in cb.values()), impossible_cells_after=sum(v[3] for v in ca.values()),
        daily_capacity_conflicts_before=sum(1 for c in conf_b if c.code == "daily_capacity"),
        daily_capacity_conflicts_after=sum(1 for c in conf_a if c.code == "daily_capacity"),
        shifts=[ShiftCapacity(shift_id=sid, required_before=cb.get(sid, zero)[0], required_after=ca.get(sid, zero)[0],
                              eligible_person_days_before=cb.get(sid, zero)[1],
                              eligible_person_days_after=ca.get(sid, zero)[1],
                              tight_cells_before=cb.get(sid, zero)[2], tight_cells_after=ca.get(sid, zero)[2],
                              impossible_cells_before=cb.get(sid, zero)[3], impossible_cells_after=ca.get(sid, zero)[3])
                for sid in [s.id for s in after.shifts]])


# ------------------------------------------------------------------ rotation
def _rotation_numbers(idx: ProblemIndex, pick) -> tuple[int, int, float]:
    """(slots, eligible people, eligible FTE) over the cells ``pick(d, s)`` selects."""
    cells = [(d, s) for (d, s) in idx.cells if pick(d, s)]
    slots = sum(idx.cells[c].required for c in cells)
    people = [e for e in range(len(idx.employees)) if any(idx.eligible[(e, d, s)] for d, s in cells)]
    return slots, len(people), round(sum(idx.employees[e].fte for e in people), 4)


def _rate(slots: int, fte: float, days: int) -> tuple[float | None, float | None]:
    if fte <= 0 or slots <= 0 or days <= 0:
        return None, None
    per4 = slots / fte * 28 / days
    return round(per4, 2), round(4 / per4, 2)


def rotation(before: ProblemIndex, after: ProblemIndex) -> RotationImpact:
    specs: list[tuple[str, str, object, object]] = []
    specs.append(("weekend", "Weekend shifts", lambda d, s: before.weekend[d], lambda d, s: after.weekend[d]))
    for tag in sorted(set(tags_in_use(before)) | set(tags_in_use(after))):
        specs.append((f"tag:{tag}", f"Shifts tagged '{tag}'",
                      lambda d, s, t=tag: t in before.shifts[s].tags, lambda d, s, t=tag: t in after.shifts[s].tags))
    for sh in after.shifts:
        specs.append((f"shift:{sh.id}", f"Shift {sh.name}",
                      lambda d, s, i=sh.id: before.shifts[s].id == i, lambda d, s, i=sh.id: after.shifts[s].id == i))
    items: list[RotationItem] = []
    for key, label, pb, pa in specs:
        sb, nb, fb = _rotation_numbers(before, pb)
        sa, na, fa = _rotation_numbers(after, pa)
        if sb == 0 and sa == 0:
            continue
        rb, ib = _rate(sb, fb, before.days)
        ra, ia = _rate(sa, fa, after.days)
        items.append(RotationItem(key=key, label=label, slots_before=sb, slots_after=sa, eligible_people_before=nb,
                                  eligible_people_after=na, eligible_fte_before=fb, eligible_fte_after=fa,
                                  per_fte_per_4_weeks_before=rb, per_fte_per_4_weeks_after=ra,
                                  interval_weeks_before=ib, interval_weeks_after=ia))
    return RotationImpact(
        explanation="Average frequency per full-time person, derived from minimum demand and from who is available "
                    "and qualified: required assignments / eligible FTE, scaled to 4 weeks. It is not a solved "
                    "schedule: a solver may assign more than the minimum, and individual limits and preferences make "
                    "real frequencies uneven. Run a scenario to see an actual schedule.",
        items=items)


# ------------------------------------------------------------------ fairness
def _demand_workload(idx: ProblemIndex) -> float:
    return round(sum(cell.required * idx.weighted_load(s) for (_d, s), cell in idx.cells.items()), 4)


def _per_fte(idx: ProblemIndex, workload: float) -> float | None:
    caps = sum(e.fte * (idx.days - len(idx.absent[i])) for i, e in enumerate(idx.employees))
    return round(workload * idx.days / caps, 2) if caps > 0 else None


def fairness(before: ProblemIndex, after: ProblemIndex, run: ScheduleResult | None, run_id: str | None,
             run_note: str | None) -> FairnessImpact:
    wb, wa = _demand_workload(before), _demand_workload(after)
    ids_b = {e.id: i for i, e in enumerate(before.employees)}
    ids_a = {e.id: i for i, e in enumerate(after.employees)}
    pol_a = after.problem.fairness
    metrics = {m.employee_id: m for m in run.employees} if run is not None else {}
    hist_on = before.problem.fairness.include_history
    loads: dict[str, float] = {}
    if run is not None:
        for eid, m in metrics.items():
            loads[eid] = m.weighted_load + (m.historical_load if hist_on else 0.0)
    total_after = None
    if run is not None:
        total_after = sum(loads.values()) + sum(after.employees[i].historical_load for eid, i in ids_a.items()
                                                if eid not in ids_b and pol_a.include_history)
    persons: list[PersonFairness] = []
    largest = None
    for eid in list(ids_b) + [e for e in ids_a if e not in ids_b]:
        ib, ia = ids_b.get(eid), ids_a.get(eid)
        eb = before.employees[ib] if ib is not None else None
        ea = after.employees[ia] if ia is not None else None
        sb = before.capacity_share[ib] if ib is not None else None
        sa = after.capacity_share[ia] if ia is not None else None
        tb = round(wb * sb, 2) if sb is not None else None
        ta = round(wa * sa, 2) if sa is not None else None
        status = ("added" if eb is None else "removed" if ea is None else
                  "changed" if eb.fte != ea.fte or eb.absences != ea.absences else "unchanged")
        p = PersonFairness(employee_id=eid, status=status, fte_before=eb.fte if eb else None,  # type: ignore[arg-type]
                           fte_after=ea.fte if ea else None, share_before=round(sb, 4) if sb is not None else None,
                           share_after=round(sa, 4) if sa is not None else None, demand_target_before=tb,
                           demand_target_after=ta)
        if tb is not None and ta is not None:
            largest = max(largest or 0.0, abs(ta - tb))
        if run is not None:
            m = metrics.get(eid)
            if m is not None:
                p.run_load = round(loads[eid], 2)
                p.run_deviation_before = round(m.deviation, 2)
            if sa is not None and total_after is not None:
                load = loads.get(eid)
                if load is None and ea is not None:
                    load = ea.historical_load if pol_a.include_history else 0.0
                p.run_deviation_after = round((load or 0.0) - total_after * sa, 2)
        persons.append(p)
    basis = ["model", "derived_from_demand"] + (["solved_run"] if run is not None else [])
    return FairnessImpact(basis=basis, demand_workload_before=wb, demand_workload_after=wa,  # type: ignore[arg-type]
                          target_per_fte_before=_per_fte(before, wb), target_per_fte_after=_per_fte(after, wa),
                          run_id=run_id if run is not None else None, run_note=run_note,
                          largest_shift_in_target=round(largest, 2) if largest is not None else None,
                          persons=persons)


# ------------------------------------------------------------------ risks and summary
def impact_risks(comp: CompositionImpact, cap: CapacityImpact, rot: RotationImpact, fair: FairnessImpact,
                 wbk: WorkbookImpact, changes: list[ScenarioChange]) -> list[RiskItem]:
    risks: list[RiskItem] = []
    for q in comp.qualifications:
        if q.status_after == q.status_before or q.status_after in ("ok", "unused"):
            continue
        sev = Severity.critical if q.status_after == "none" else Severity.high
        risks.append(RiskItem(
            id=f"RSK-IMP-QUAL-{q.qualification}", category="dependency", severity=sev, kind="potential_risk",
            title=f"Qualification '{q.qualification}' " + ("would have no holder" if q.status_after == "none"
                                                           else "would have no reserve"),
            description=f"After the change {q.holders_after} people hold '{q.qualification}' (before: "
                        f"{q.holders_before}); up to {q.peak_daily_need} are needed on one day.",
            evidence=[f"shifts requiring it: {', '.join(q.shifts) or 'none'}",
                      f"holders: {q.holders_before} -> {q.holders_after}"],
            mitigation=f"Keep or train another holder of '{q.qualification}' before making this change."))
    if cap.impossible_cells_after > cap.impossible_cells_before:
        risks.append(RiskItem(
            id="RSK-IMP-COV", category="capacity", severity=Severity.critical, kind="potential_risk",
            title="The change makes cells impossible to cover",
            description=f"{cap.impossible_cells_after - cap.impossible_cells_before} more cell(s) would need more "
                        "people than are available and qualified.",
            evidence=[f"impossible cells: {cap.impossible_cells_before} -> {cap.impossible_cells_after}"],
            mitigation="Lower the demand for those days or add qualified staff."))
    if cap.required_shifts_after > cap.capacity_after >= 0 and cap.required_shifts_after > 0:
        risks.append(RiskItem(
            id="RSK-IMP-CAP", category="capacity", severity=Severity.critical, kind="potential_risk",
            title="Demand would exceed what the staff can work",
            description=f"{cap.required_shifts_after} shifts required, at most {cap.capacity_after} possible.",
            evidence=[f"capacity: {cap.capacity_before} -> {cap.capacity_after}",
                      f"required: {cap.required_shifts_before} -> {cap.required_shifts_after}"],
            mitigation="Reduce demand or add capacity."))
    elif (cap.utilisation_after or 0) >= 0.95 and (cap.utilisation_after or 0) > (cap.utilisation_before or 0):
        risks.append(RiskItem(
            id="RSK-IMP-UTIL", category="capacity", severity=Severity.high, kind="potential_risk",
            title="Almost no spare capacity after the change",
            description=f"Required shifts would use {cap.utilisation_after:.0%} of the most the staff can work.",
            evidence=[f"utilisation: {cap.utilisation_before} -> {cap.utilisation_after}"],
            mitigation="Plan reserve staff."))
    if cap.tight_cells_after > cap.tight_cells_before:
        inc = cap.tight_cells_after - cap.tight_cells_before
        risks.append(RiskItem(
            id="RSK-IMP-TIGHT", category="resilience", severity=Severity.high if inc >= 5 else Severity.medium,
            kind="potential_risk", title="More cells without slack",
            description=f"{inc} more cell(s) would have exactly as many available, qualified people as required.",
            evidence=[f"zero-slack cells: {cap.tight_cells_before} -> {cap.tight_cells_after}"],
            mitigation="Cross-train for the affected shifts."))
    for it in rot.items:
        b, a = it.per_fte_per_4_weeks_before, it.per_fte_per_4_weeks_after
        if b and a and a >= b * (1 + ROTATION_RISE):
            risks.append(RiskItem(
                id=f"RSK-IMP-ROT-{it.key}", category="fairness", severity=Severity.medium, kind="potential_risk",
                title=f"{it.label} would come round more often",
                description=f"Derived from minimum demand: {b:g} -> {a:g} per full-time person per 4 weeks "
                            f"(every {it.interval_weeks_before:g} -> {it.interval_weeks_after:g} weeks).",
                evidence=[f"slots {it.slots_before} -> {it.slots_after}",
                          f"eligible FTE {it.eligible_fte_before:g} -> {it.eligible_fte_after:g}"],
                mitigation="Check the rotation with a scenario solve before agreeing to the change."))
    devs = [abs(p.run_deviation_after) for p in fair.persons if p.run_deviation_after is not None]
    targets = [p.demand_target_after for p in fair.persons if p.demand_target_after]
    if devs and targets:
        mean_t = sum(targets) / len(targets)
        if mean_t > 0 and max(devs) > FAIRNESS_DEVIATION_RATIO * mean_t:
            risks.append(RiskItem(
                id="RSK-IMP-FAIR", category="fairness", severity=Severity.medium, kind="potential_risk",
                title="The current schedule would be unfair under the changed staffing",
                description=f"Measured against the re-shared targets, the solved run's largest deviation would be "
                            f"{max(devs):g} weighted hours (above {int(FAIRNESS_DEVIATION_RATIO * 100)}% of the mean "
                            f"target {mean_t:.1f}).",
                evidence=[f"run {fair.run_id}"],
                mitigation="Re-solve with the change as a scenario."))
    adds = any(isinstance(c, AddEmployeeChange) for c in changes)
    if wbk.status == "analysed":
        by_kind: dict[str, list] = defaultdict(list)
        for d in wbk.dependents:
            by_kind[d.kind].append(d)
        ind = by_kind.get("indirect", [])
        indirect_line = ([f"indirectly through them: {sum(d.formula_cells for d in ind)} formula cell(s) on "
                          f"{', '.join(sorted({d.sheet for d in ind})[:10])}"] if ind else [])
        if adds and by_kind.get("range_ends_at_last_person"):
            ds = by_kind["range_ends_at_last_person"]
            risks.append(RiskItem(
                id="RSK-IMP-WB-RANGE", category="dependency", severity=Severity.high, kind="potential_risk",
                title="Workbook totals stop at the last person line",
                description=f"{sum(d.formula_cells for d in ds)} formula cell(s) read a range of the person block that "
                            f"ends at line {wbk.last_person_line}. A person added after that line is outside these "
                            "ranges unless they are extended.",
                evidence=[f"{d.sheet}: {d.formula_cells} cell(s), e.g. {d.example_cell}" for d in ds[:10]] + indirect_line,
                mitigation="Extend these ranges (or insert the new person inside the block) and re-check the totals."))
        if adds and by_kind.get("per_person_family"):
            ds = by_kind["per_person_family"]
            risks.append(RiskItem(
                id="RSK-IMP-WB-FAMILY", category="dependency", severity=Severity.high, kind="potential_risk",
                title="Per-person formulas must be extended for a new person",
                description=f"{len(ds)} sheet(s) hold one formula line per person of the grid "
                            f"({sum(d.formula_cells for d in ds)} cells). A new person line has no such formulas until "
                            "they are copied.",
                evidence=[f"{d.sheet}: {d.formula_cells} cell(s) for {d.person_lines_read} person line(s), e.g. "
                          f"{d.example_cell}" for d in ds[:10]] + indirect_line,
                mitigation="Copy the per-person formula lines for the new person on each listed sheet."))
        if wbk.reads_of_removed_lines:
            risks.append(RiskItem(
                id="RSK-IMP-WB-REMOVED", category="dependency", severity=Severity.high, kind="potential_risk",
                title="Workbook formulas read the removed person's line",
                description=f"{wbk.reads_of_removed_lines} formula cell(s) read the line of a removed person. "
                            "Deleting that line would break or shift them; leaving it keeps their old schedule in "
                            "the workbook's results.",
                evidence=[f"{eid}: line {line}" for eid, line in list(wbk.removed_lines.items())[:10]] + indirect_line,
                mitigation="Decide whether to clear the person's line or delete it, and check the listed formulas."))
    return risks


def summary_lines(comp: CompositionImpact, cap: CapacityImpact, rot: RotationImpact, fair: FairnessImpact,
                  wbk: WorkbookImpact) -> list[str]:
    out = [f"Employees {comp.employees_before} -> {comp.employees_after}.",
           f"Required shifts {cap.required_shifts_before} -> {cap.required_shifts_after}; capacity "
           f"{cap.capacity_before} -> {cap.capacity_after}; zero-slack cells {cap.tight_cells_before} -> "
           f"{cap.tight_cells_after}; impossible cells {cap.impossible_cells_before} -> {cap.impossible_cells_after}."]
    if comp.changed_qualifications:
        out.append(f"Qualification holders change for: {', '.join(comp.changed_qualifications)}.")
    wk = next((i for i in rot.items if i.key == "weekend"), None)
    if wk and wk.per_fte_per_4_weeks_before is not None and wk.per_fte_per_4_weeks_after is not None:
        out.append(f"Weekend shifts per full-time person per 4 weeks (from demand): {wk.per_fte_per_4_weeks_before:g} "
                   f"-> {wk.per_fte_per_4_weeks_after:g}.")
    if fair.target_per_fte_before is not None and fair.target_per_fte_after is not None:
        out.append(f"Demand target of a full-time person: {fair.target_per_fte_before:g} -> "
                   f"{fair.target_per_fte_after:g} weighted hours.")
    if wbk.status == "analysed":
        out.append(f"Workbook: {len(wbk.dependents)} group(s) of formulas read the person block "
                   f"({sum(d.formula_cells for d in wbk.dependents)} cells).")
    else:
        out.append(f"Workbook formulas: {wbk.status.replace('_', ' ')}" + (f" ({wbk.reason})" if wbk.reason else "")
                   + ".")
    return out


def build_indexes(problem: SchedulingProblem, changes: list[ScenarioChange]
                  ) -> tuple[ProblemIndex, ProblemIndex, list[str]]:
    after_problem, warnings = changed_problem(problem, changes)
    return build_index(problem), build_index(after_problem), warnings

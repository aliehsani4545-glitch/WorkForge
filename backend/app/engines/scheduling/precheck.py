"""Deterministic feasibility pre-checks and the scheduling risk register.

Pre-checks are *necessary* conditions: when one fails, no schedule exists and
the message says why in plain terms. Passing them does not prove feasibility;
only the solver can do that (rest rules and consecutive-day limits interact).

Risks distinguish ``existing_defect`` (true of the current model or schedule)
from ``potential_risk`` (a weakness that becomes a failure under change). No
probabilities are invented: severities follow fixed, documented thresholds.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from app.engines.scheduling.index import ProblemIndex, cell_eligible_count
from app.models.scheduling import (Conflict, CoverageCell, FairnessSummary, PrecheckReport, ResilienceEntry,
                                   RiskItem, Severity)

FAIRNESS_DEVIATION_RATIO = 0.15  # max |deviation| above 15% of the mean target is reported


def precheck(idx: ProblemIndex) -> tuple[list[Conflict], int]:
    """Return (conflicts, tight_cells)."""
    out: list[Conflict] = []
    tight = 0
    n_emp = len(idx.employees)
    for (d, s), cell in sorted(idx.cells.items()):
        elig = cell_eligible_count(idx, d, s)
        sh = idx.shifts[s]
        if elig < cell.required:
            out.append(Conflict(code="coverage_impossible", source="precheck", day=d, shift_id=sh.id,
                                message=f"Day {d} ({idx.problem.start_date + timedelta(days=d)}) "
                                        f"{sh.name} needs {cell.required} but only {elig} employee(s) are available "
                                        "and qualified"))
        elif elig == cell.required and cell.required > 0:
            tight += 1
    for d in range(idx.days):
        need = sum(c.required for (dd, _), c in idx.cells.items() if dd == d)
        avail = sum(1 for e in range(n_emp) if d not in idx.absent[e])
        if need > avail:
            out.append(Conflict(code="daily_capacity", source="precheck", day=d,
                                message=f"Day {d} needs {need} people across all shifts (one shift per person "
                                        f"per day) but only {avail} are available"))
    for lk in idx.problem.locks:
        e = idx.emp_pos[lk.employee_id]
        if lk.shift_id is None:
            continue
        s = idx.shift_pos[lk.shift_id]
        if not idx.eligible[(e, lk.day, s)]:
            reason = ("absent" if lk.day in idx.absent[e] else
                      "not operated" if (lk.day, s) not in idx.cells else "not qualified")
            out.append(Conflict(code="lock_conflict", source="precheck", day=lk.day, shift_id=lk.shift_id,
                                employee_id=lk.employee_id,
                                message=f"Protected assignment of {idx.employees[e].name} to {idx.shifts[s].name} "
                                        f"on day {lk.day} is impossible ({reason})"))
    for e, emp in enumerate(idx.employees):
        possible = sum(1 for d in range(idx.days)
                       if any(idx.eligible[(e, d, s)] for s in range(len(idx.shifts))))
        if emp.min_shifts is not None and emp.min_shifts > possible:
            out.append(Conflict(code="min_shifts_unreachable", source="precheck", employee_id=emp.id,
                                message=f"{emp.name} must work at least {emp.min_shifts} shifts but can work on "
                                        f"only {possible} day(s)"))
    total_req = sum(c.required for c in idx.cells.values())
    total_cap = total_capacity(idx)
    if total_req > total_cap:
        out.append(Conflict(code="total_capacity", source="precheck",
                            message=f"The horizon needs {total_req} shifts in total but the staff can cover at most "
                                    f"{total_cap} (availability, shift limits and consecutive-day limits)"))
    return out, tight


def total_capacity(idx: ProblemIndex) -> int:
    cap = 0
    for e, emp in enumerate(idx.employees):
        workable = sum(1 for d in range(idx.days) if any(idx.eligible[(e, d, s)] for s in range(len(idx.shifts))))
        k = idx.max_consecutive(e)
        by_run = idx.days - idx.days // (k + 1)  # at most k days in every k+1 window
        lim = min(workable, by_run)
        if emp.max_shifts is not None:
            lim = min(lim, emp.max_shifts)
        cap += lim
    return cap


def qualification_risks(idx: ProblemIndex) -> list[RiskItem]:
    risks: list[RiskItem] = []
    need: dict[str, int] = defaultdict(int)  # qualification -> max people needed on any one day
    per_day: dict[tuple[str, int], int] = defaultdict(int)
    for (d, s), cell in idx.cells.items():
        for q in idx.shifts[s].required_qualifications:
            per_day[(q, d)] += cell.required
    for (q, _d), n in per_day.items():
        need[q] = max(need[q], n)
    for q, peak in sorted(need.items()):
        if peak == 0:
            continue
        holders = [emp for emp in idx.employees if q in emp.qualifications]
        if len(holders) <= peak:
            sev = Severity.critical if len(holders) <= 1 else Severity.high
            risks.append(RiskItem(
                id=f"RSK-QUAL-{q}", category="dependency", severity=sev, kind="potential_risk",
                title=f"Qualification '{q}' has no reserve",
                description=f"Up to {peak} people with '{q}' are needed on one day and only {len(holders)} "
                            "hold it. One absence among them makes the schedule infeasible.",
                evidence=[f"holders: {', '.join(h.name for h in holders) or 'none'}", f"peak daily need: {peak}"],
                mitigation=f"Train additional staff in '{q}' or reduce the shifts that require it.",
                affected=[h.id for h in holders]))
    return risks


def build_risks(idx: ProblemIndex, conflicts: list[Conflict], tight: int,
                fairness: FairnessSummary | None = None, shortfalls: list[CoverageCell] | None = None,
                resilience: list[ResilienceEntry] | None = None) -> list[RiskItem]:
    risks: list[RiskItem] = []
    if conflicts:
        risks.append(RiskItem(
            id="RSK-FEAS-001", category="feasibility", severity=Severity.critical, kind="existing_defect",
            title="Hard rules cannot all be satisfied",
            description=f"{len(conflicts)} conflict(s) make the model infeasible as stated.",
            evidence=[c.message for c in conflicts[:10]],
            mitigation="Add staff or qualifications, lower minimum staffing, or relax the listed rules. "
                       "WorkForge never weakens a hard rule by itself."))
    if shortfalls:
        risks.append(RiskItem(
            id="RSK-COV-001", category="capacity", severity=Severity.critical, kind="existing_defect",
            title="Coverage requirements are not met",
            description=f"{len(shortfalls)} cell(s) are under- or overstaffed in this schedule.",
            evidence=[f"day {c.day} {c.shift_id}: {c.assigned}/{c.required}" for c in shortfalls[:10]],
            mitigation="Re-solve the schedule or adjust demand."))
    if tight:
        risks.append(RiskItem(
            id="RSK-CAP-001", category="resilience", severity=Severity.medium if tight < 5 else Severity.high,
            kind="potential_risk", title="Cells without slack",
            description=f"{tight} cell(s) have exactly as many available, qualified people as required. Any "
                        "absence there leaves the shift understaffed.",
            evidence=[f"{tight} zero-slack cells"],
            mitigation="Plan reserve staff for these days or cross-train for the affected shifts."))
    risks.extend(qualification_risks(idx))
    if fairness is not None:
        mean_target = fairness.total_weighted_load / max(len(idx.employees), 1)
        if mean_target > 0 and fairness.max_abs_deviation > FAIRNESS_DEVIATION_RATIO * mean_target:
            risks.append(RiskItem(
                id="RSK-FAIR-001", category="fairness", severity=Severity.medium, kind="existing_defect",
                title="Workload is unevenly distributed",
                description=f"The largest deviation from a capacity-proportional share is "
                            f"{fairness.max_abs_deviation:g} weighted hours, above "
                            f"{int(FAIRNESS_DEVIATION_RATIO * 100)}% of the mean load ({mean_target:.1f}).",
                evidence=[f"gini={fairness.gini}", f"mean |deviation|={fairness.mean_abs_deviation}"],
                mitigation="Increase the load-balance weight, allow more solver time, or review restrictions "
                           "that concentrate work on few people."))
    if resilience:
        critical = [r for r in resilience if r.feasible_without is False]
        if critical:
            risks.append(RiskItem(
                id="RSK-DEP-001", category="dependency", severity=Severity.high, kind="potential_risk",
                title="Key-person dependency",
                description=f"Without {len(critical)} specific employee(s), no valid schedule exists for this "
                            "horizon.",
                evidence=[r.name for r in critical[:20]],
                mitigation="Cross-train or add reserve capacity so no single absence breaks the plan.",
                affected=[r.employee_id for r in critical]))
    for e, emp in enumerate(idx.employees):
        if idx.capacity_share[e] == 0:
            risks.append(RiskItem(
                id=f"RSK-DATA-{emp.id}", category="data", severity=Severity.informational, kind="existing_defect",
                title=f"{emp.name} is unavailable for the whole horizon",
                description="This employee has no available day and receives no target.",
                evidence=[f"{len(emp.absences)} absence range(s)"], mitigation="Verify the absence data.",
                affected=[emp.id]))
    return risks


def precheck_report(idx: ProblemIndex) -> PrecheckReport:
    conflicts, tight = precheck(idx)
    return PrecheckReport(conflicts=conflicts, total_required_shifts=sum(c.required for c in idx.cells.values()),
                          total_available_shift_capacity=total_capacity(idx), tight_cells=tight,
                          risks=build_risks(idx, conflicts, tight))

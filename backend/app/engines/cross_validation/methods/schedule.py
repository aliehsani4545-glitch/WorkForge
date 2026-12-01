"""schedule_scenario: run a reviewer-proposed scenario on a project scheduling model.

The proposal is a list of scenario changes (the same kinds the Scheduling Lab
uses). WorkForge applies them to a copy of the model's current version, solves
the baseline and the scenario with the same deterministic options (one worker,
fixed seed), and re-checks both schedules with the independent validator.

Status rules (measured results only):

* CONFIRMED (``claim: feasible``): the scenario schedule satisfies every hard
  rule and covers every minimum, according to the validator.
* CONFIRMED (``claim: fairer``): as above, and the scenario's largest absolute
  fairness deviation is lower than the baseline's.
* CONTRADICTED: the solver proved that no schedule satisfies the hard rules
  of the scenario; or (``fairer``) the scenario is not fairer while both solves
  were proven optimal.
* PARTIALLY_CONFIRMED (``fairer``): feasible, but no fairness improvement was
  observed and neither result is proven optimal, so the claim is not refuted.
* NOT_VERIFIABLE: unknown model, changed model, changes that do not fit the
  model, or no decision within the time limit.

Every text that goes back to the reviewer is scrubbed of employee names;
employees appear by id.
"""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

from pydantic import TypeAdapter, ValidationError

from app.engines.review_protocol.scheduling_findings import Scrubber
from app.engines.scheduling import apply_scenario, solve
from app.models.reviews import VerificationStatus as S
from app.models.scheduling import (AbsenceChange, AddEmployeeChange, DemandDeltaChange, OptimisationQuality,
                                   RemoveEmployeeChange, Scenario, ScenarioChange, ScheduleResult,
                                   SchedulingProblem, SetFteChange, SolverOptions, SolveStatus)

from ..outcome import MethodResult, NotVerifiable, ev
from ..providers import FileRef, ScheduleModelRef, VerificationContext

CHANGES = TypeAdapter(list[ScenarioChange])
MAX_LISTED = 25
SEED = 0


def fit_problems(problem: SchedulingProblem, changes: list[Any]) -> list[str]:
    """Changes that cannot be applied to this model as written (unknown ids, outside the horizon)."""
    emp = {e.id for e in problem.employees}
    shifts = {s.id for s in problem.shifts}
    out: list[str] = []
    for n, ch in enumerate(changes):
        if isinstance(ch, (AbsenceChange, RemoveEmployeeChange, SetFteChange)) and ch.employee_id not in emp:
            out.append(f"change {n}: employee id {ch.employee_id!r} is not in the model")
        if isinstance(ch, AbsenceChange) and min(ch.from_day, ch.to_day) >= problem.days:
            out.append(f"change {n}: the absence starts after the model's last day (day {problem.days - 1})")
        if isinstance(ch, AddEmployeeChange):
            if ch.employee.id in emp:
                out.append(f"change {n}: employee id {ch.employee.id!r} already exists in the model")
            bad = [s for s in ch.employee.avoid_shift_ids if s not in shifts]
            if bad:
                out.append(f"change {n}: unknown shift id(s) {bad}")
        if isinstance(ch, DemandDeltaChange) and ch.shift_id is not None and ch.shift_id not in shifts:
            out.append(f"change {n}: shift id {ch.shift_id!r} is not in the model")
    return out


def _stopper(ctx: VerificationContext) -> Callable[[], bool]:
    check = getattr(ctx, "check_cancelled", None)

    def stop() -> bool:
        if check is None:
            return False
        try:
            check()
        except Exception:  # noqa: BLE001 - a cancellation request; re-raised after the solve
            return True
        return False
    return stop


def _summary(r: ScheduleResult) -> dict[str, Any]:
    f = r.fairness
    opt = r.optimisation
    return {
        "status": r.status.value,
        "valid_schedule": bool(r.assignments) and not r.hard_violations and not r.coverage_shortfalls,
        "assignments": len(r.assignments),
        "hard_violations": len(r.hard_violations),
        "coverage_shortfalls": len(r.coverage_shortfalls),
        "max_abs_deviation": f.max_abs_deviation if f else None,
        "mean_abs_deviation": f.mean_abs_deviation if f else None,
        "gini": f.gini if f else None,
        "weekend_gap": f.weekend_gap if f else None,
        "optimisation_quality": opt.quality.value if opt else None,
        "objective": opt.objective if opt else None,
        "lower_bound": opt.lower_bound if opt else None,
        "gap_percent": opt.gap_percent if opt else None,
        "deterministic": opt.deterministic if opt else None,
        "wall_time_seconds": r.wall_time_seconds,
    }


def _employees(base: ScheduleResult, scen: ScheduleResult) -> list[dict[str, Any]]:
    before = {m.employee_id: m for m in base.employees}
    rows = []
    for m in scen.employees:
        b = before.get(m.employee_id)
        rows.append({"employee_id": m.employee_id, "shifts_before": b.shifts if b else None, "shifts_after": m.shifts,
                     "deviation_before": b.deviation if b else None, "deviation_after": m.deviation})
    removed = [{"employee_id": k, "shifts_before": v.shifts, "shifts_after": None, "deviation_before": v.deviation,
                "deviation_after": None} for k, v in before.items() if k not in {m.employee_id for m in scen.employees}]
    rows += removed
    rows.sort(key=lambda r: -abs((r["deviation_after"] or 0) - (r["deviation_before"] or 0)))
    return rows[:MAX_LISTED]


def _proven(r: ScheduleResult) -> bool:
    return r.optimisation is not None and r.optimisation.quality == OptimisationQuality.proven_optimal


def run(params: dict[str, Any], ctx: VerificationContext, file: FileRef | None) -> MethodResult:  # noqa: ARG001
    model_id = params["model_id"]
    claim = params["claim"]
    getter = getattr(ctx, "get_schedule_model", None)
    model: ScheduleModelRef | None = getter(model_id) if getter is not None else None
    refs = [{"schedule_model_id": model_id}]
    if model is None:
        raise NotVerifiable(f"Scheduling model {model_id!r} does not exist in this project.",
                            ["Use a model_id from the review package's scheduling section"], data_references=refs)
    refs = [{"schedule_model_id": model.model_id, "model_version": model.version,
             "problem_fingerprint": model.fingerprint}]
    expected = params.get("problem_fingerprint")
    if expected and expected.lower() != model.fingerprint:
        raise NotVerifiable(
            f"Scheduling model {model.model_id} changed after the package was exported (fingerprint "
            f"{expected[:12]}... in the proposal, {model.fingerprint[:12]}... now); the proposal was not run.",
            ["Export a new review package and propose the scenario against the current model"],
            data_references=refs, calculation_details={"expected_fingerprint": expected,
                                                       "current_fingerprint": model.fingerprint})
    try:
        changes = CHANGES.validate_python(params["changes"])
    except ValidationError as exc:
        problems = [f"change {'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()[:MAX_LISTED]]
        raise NotVerifiable("The proposed changes are not valid scenario changes: " + "; ".join(problems),
                            ["Use the change kinds listed in the package's scheduling.scenario_change_kinds"],
                            data_references=refs) from exc
    unfit = fit_problems(model.problem, changes)
    if unfit:
        raise NotVerifiable("The proposed changes do not fit the model: " + "; ".join(unfit[:MAX_LISTED]),
                            ["Use employee and shift ids from the review package's scheduling section"],
                            data_references=refs, calculation_details={"unfit_changes": unfit[:MAX_LISTED]})

    scenario = Scenario(id="reviewer_proposal", name="Reviewer proposal", changes=changes)
    problem, warnings = apply_scenario(model.problem, scenario)
    scrub = Scrubber(SimpleNamespace(employees=[*model.problem.employees, *problem.employees]))  # type: ignore[arg-type]
    opts = SolverOptions(time_limit_seconds=params["time_limit_seconds"], random_seed=SEED, workers=1)
    stop = _stopper(ctx)
    base = solve(model.problem, opts, should_stop=stop, explain_infeasibility=False)
    scen = solve(problem, opts, should_stop=stop, explain_infeasibility=True)
    if SolveStatus.cancelled in (base.status, scen.status):
        raise NotVerifiable("The verification was cancelled before both schedules were solved.",
                            ["Verify again"], data_references=refs)

    b, s = _summary(base), _summary(scen)
    prop = (f"Applying the proposed changes to scheduling model {model.model_id} (version {model.version}) gives a "
            "schedule that satisfies every hard rule and covers every minimum")
    if claim == "fairer":
        prop += ", with a lower largest fairness deviation than the current model"
    details = {"model_id": model.model_id, "model_version": model.version, "problem_fingerprint": model.fingerprint,
               "solver": {"time_limit_seconds": opts.time_limit_seconds, "random_seed": SEED, "workers": 1},
               "baseline": b, "scenario": s, "applied_warnings": [scrub(w) for w in warnings],
               "employees_by_change": _employees(base, scen)}
    criteria = {
        "feasible": "CONFIRMED when the scenario schedule has no hard-rule violation and no coverage shortfall in "
                    "WorkForge's independent validator; CONTRADICTED only when the solver proves the scenario "
                    "infeasible; NOT_VERIFIABLE when no schedule is found and nothing is proven within the time limit",
        "claim": claim}
    if claim == "fairer":
        criteria["fairer"] = ("Largest absolute deviation from the fairness target (weighted hours), each schedule "
                              "measured against its own problem's targets: lower in the scenario -> CONFIRMED; not "
                              "lower -> CONTRADICTED only if both schedules are proven optimal, else "
                              "PARTIALLY_CONFIRMED")
    limitations = [
        "Both schedules were solved by WorkForge with the same deterministic options; the result describes these "
        "schedules, not every possible schedule.",
        "Fairness deviations are measured against each problem's own targets, which change when people or demand "
        "change.",
    ]
    if not (s["deterministic"] in (True, None) and b["deterministic"] in (True, None)):
        limitations.append("At least one solve was limited by wall-clock time; another run may give a different "
                           "schedule.")
    evidence = [ev("Baseline (current model)", b), ev("Scenario (proposed changes)", s)]
    if warnings:
        evidence.append(ev("Applied with warnings", [scrub(w) for w in warnings]))

    if scen.status == SolveStatus.infeasible:
        evidence.append(ev("Conflicts", [{"code": c.code, "message": scrub(c.message), "day": c.day,
                                           "shift_id": c.shift_id, "employee_id": c.employee_id}
                                          for c in scen.conflicts[:MAX_LISTED]]))
        return MethodResult(status=S.CONTRADICTED, tested_proposition=prop, criteria=criteria,
                            status_reason=(f"The solver proved that no schedule satisfies every hard rule after the "
                                           f"proposed changes ({len(scen.conflicts)} conflict(s) listed)."),
                            evidence=evidence, calculation_details=details, data_references=refs,
                            limitations=limitations)
    if not scen.assignments:
        raise NotVerifiable(
            f"No schedule was found and nothing was proven within {opts.time_limit_seconds:g} s "
            f"(status {scen.status.value}).",
            ["Verify again with a longer time_limit_seconds, or solve the scenario in the Scheduling Lab"],
            tested_proposition=prop, calculation_details=details, data_references=refs)
    if scen.hard_violations or scen.coverage_shortfalls:
        evidence.append(ev("Validator findings", [{"code": v.code, "message": scrub(v.message)}
                                                  for v in scen.hard_violations[:MAX_LISTED]]
                           + [c.model_dump(mode="json") for c in scen.coverage_shortfalls[:MAX_LISTED]]))
        return MethodResult(status=S.REQUIRES_HUMAN_REVIEW, tested_proposition=prop, criteria=criteria,
                            status_reason=("The solver returned a schedule that the independent validator rejects; "
                                           "this is an internal inconsistency and needs human review."),
                            evidence=evidence, calculation_details=details, data_references=refs,
                            limitations=limitations)

    feasible_text = (f"The scenario schedule satisfies every hard rule and covers every minimum "
                     f"({s['assignments']} assignments, status {s['status']}).")
    if claim == "feasible":
        return MethodResult(status=S.CONFIRMED, tested_proposition=prop, criteria=criteria,
                            status_reason=feasible_text, evidence=evidence, calculation_details=details,
                            data_references=refs, limitations=limitations)

    bd, sd = b["max_abs_deviation"], s["max_abs_deviation"]
    if bd is None:
        return MethodResult(status=S.PARTIALLY_CONFIRMED, tested_proposition=prop, criteria=criteria,
                            status_reason=feasible_text + " The current model has no schedule to compare fairness "
                                                          f"with (status {b['status']}).",
                            evidence=evidence, calculation_details=details, data_references=refs,
                            limitations=limitations)
    compare = f"largest deviation {bd:.2f} -> {sd:.2f} weighted hours"
    if sd < bd:
        return MethodResult(status=S.CONFIRMED, tested_proposition=prop, criteria=criteria,
                            status_reason=f"{feasible_text} Fairer as measured: {compare}.",
                            evidence=evidence, calculation_details=details, data_references=refs,
                            limitations=limitations)
    if _proven(base) and _proven(scen):
        return MethodResult(status=S.CONTRADICTED, tested_proposition=prop, criteria=criteria,
                            status_reason=f"Not fairer: {compare}, and both schedules are proven optimal.",
                            evidence=evidence, calculation_details=details, data_references=refs,
                            limitations=limitations)
    return MethodResult(status=S.PARTIALLY_CONFIRMED, tested_proposition=prop, criteria=criteria,
                        status_reason=(f"{feasible_text} No fairness improvement was observed ({compare}), but "
                                       "neither result is proven optimal, so the claim is not refuted."),
                        evidence=evidence, calculation_details=details, data_references=refs,
                        limitations=limitations)

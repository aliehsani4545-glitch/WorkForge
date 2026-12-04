"""optimization_scenario: run a reviewer-proposed change set on a saved optimization model.

WorkForge applies the changes to a copy of the model's current version (never to the saved model), solves the
current model and the scenario with the same deterministic settings (one worker, seed 0, the given time limit)
and reads the independent constraint check of each solution.

Status rules (measured results only):

* ``claim: feasible``: CONFIRMED when the scenario has a solution that passed the independent check; CONTRADICTED
  only when the solver proved the scenario infeasible.
* ``claim: better`` (better objective): CONFIRMED when the scenario's verified objective beats the current model's
  *proven optimal* objective; PARTIALLY_CONFIRMED when it beats the current model's best found value that is not
  proven optimal; CONTRADICTED when it is not better and the scenario is proven optimal (its optimum cannot beat a
  value the current model reaches); otherwise PARTIALLY_CONFIRMED (feasible, improvement not shown, not refuted).
* NOT_VERIFIABLE: unknown model, a model changed since the package (fingerprint), changes that do not fit, an
  unbounded model, or no decision within the time limit.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic import TypeAdapter, ValidationError

from app.core.errors import ValidationFailed
from app.engines.optimization import OptimizationCancelled, optimize
from app.engines.optimization.scenario import apply_changes
from app.models.optimization import AnalysisOptions, OptimizationChange, OptimizationResultPayload, SolverSettings
from app.models.reviews import VerificationStatus as S

from ..outcome import MethodResult, NotVerifiable, ev
from ..providers import FileRef, OptimizationModelRef, VerificationContext

CHANGES = TypeAdapter(list[OptimizationChange])
SEED = 0
MAX_LISTED = 25


def _stopper(ctx: VerificationContext) -> Callable[[], bool]:
    check = getattr(ctx, "check_cancelled", None)

    def stop() -> bool:
        if check is None:
            return False
        try:
            check()
        except Exception:  # noqa: BLE001 - a cancellation request
            return True
        return False
    return stop


def _summary(r: OptimizationResultPayload) -> dict[str, Any]:
    return {"status": r.status, "objective": r.objective, "objective_sense": r.objective_sense,
            "best_bound": r.best_bound, "proven_optimal": r.quality.proven_optimal,
            "time_limited": r.quality.time_limited, "feasibility_verified": r.quality.feasibility_verified,
            "backend": r.backend, "solve_seconds": r.solve_seconds, "model_fingerprint": r.model_fingerprint}


def run(params: dict[str, Any], ctx: VerificationContext, file: FileRef | None) -> MethodResult:  # noqa: ARG001
    model_id = params["model_id"]
    claim = params["claim"]
    getter = getattr(ctx, "get_optimization_model", None)
    model: OptimizationModelRef | None = getter(model_id) if getter is not None else None
    refs: list[dict[str, Any]] = [{"optimization_model_id": model_id}]
    if model is None:
        raise NotVerifiable(f"Optimization model {model_id!r} does not exist in this project.",
                            ["Use a model_id from the review package's optimization section"], data_references=refs)
    refs = [{"optimization_model_id": model.model_id, "model_version": model.version,
             "model_fingerprint": model.fingerprint}]
    expected = params.get("model_fingerprint")
    if expected and expected.lower() != model.fingerprint:
        raise NotVerifiable(
            f"Optimization model {model.model_id} changed after the package was exported (fingerprint "
            f"{expected[:12]}... in the proposal, {model.fingerprint[:12]}... now); the proposal was not run.",
            ["Export a new review package and propose the scenario against the current model"],
            data_references=refs, calculation_details={"expected_fingerprint": expected,
                                                       "current_fingerprint": model.fingerprint})
    try:
        changes = CHANGES.validate_python(params["changes"])
        edited, notes = apply_changes(model.model, changes)
    except ValidationError as exc:
        problems = [f"change {'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()[:MAX_LISTED]]
        raise NotVerifiable("The proposed changes are not valid: " + "; ".join(problems),
                            ["Use the change kinds listed in the package's optimization.scenario_change_kinds"],
                            data_references=refs) from exc
    except ValidationFailed as exc:
        problems = [str(p) for p in ((exc.details or {}).get("problems") or [])][:MAX_LISTED]
        raise NotVerifiable("The proposed changes do not fit the model: " + "; ".join(problems or [str(exc)]),
                            ["Use constraint, variable and objective names from the package's optimization "
                             "section"], data_references=refs,
                            calculation_details={"unfit_changes": problems}) from exc

    settings = SolverSettings(time_limit_seconds=params["time_limit_seconds"], deterministic=True,
                              random_seed=SEED, workers=1)
    quiet = AnalysisOptions(diagnose_infeasibility=False, sensitivity=False)
    stop = _stopper(ctx)
    try:
        base = optimize(model.model, settings, quiet, should_stop=stop)
        scen = optimize(edited, settings, quiet, should_stop=stop)
    except OptimizationCancelled:
        raise NotVerifiable("The verification was cancelled before both models were solved.", ["Verify again"],
                            data_references=refs) from None
    b, s = _summary(base), _summary(scen)
    prop = (f"Applying the proposed changes to optimization model {model.model_id} (version {model.version}) gives a "
            "feasible model")
    if claim == "better":
        prop += f" whose optimal objective is better ({base.objective_sense or 'minimize'}) than the current model's"
    details = {"model_id": model.model_id, "model_version": model.version, "model_fingerprint": model.fingerprint,
               "solver": {"time_limit_seconds": settings.time_limit_seconds, "random_seed": SEED, "workers": 1},
               "applied_changes": notes, "baseline": b, "scenario": s}
    criteria = {
        "feasible": "CONFIRMED when the scenario has a solution that passed WorkForge's independent constraint "
                    "check; CONTRADICTED only when the solver proves the scenario infeasible; NOT_VERIFIABLE when "
                    "nothing is decided within the time limit",
        "claim": claim}
    if claim == "better":
        criteria["better"] = ("Combined objective (first lexicographic level for lexicographic models): better than "
                              "a proven optimal current value -> CONFIRMED; better than a current value that is not "
                              "proven optimal -> PARTIALLY_CONFIRMED; not better while the scenario is proven "
                              "optimal -> CONTRADICTED; otherwise PARTIALLY_CONFIRMED")
    limitations = ["Both models were solved by WorkForge with the same deterministic settings; the saved model was "
                   "not changed."]
    if b["time_limited"] or s["time_limited"]:
        limitations.append("At least one solve stopped at the time limit; its value may not be optimal.")
    evidence = [ev("Current model", b), ev("Scenario (proposed changes)", s), ev("Applied changes", notes)]

    if scen.status == "infeasible":
        return MethodResult(status=S.CONTRADICTED, tested_proposition=prop, criteria=criteria,
                            status_reason="The solver proved that the model has no feasible solution after the "
                                          "proposed changes.",
                            evidence=evidence, calculation_details=details, data_references=refs,
                            limitations=limitations)
    if scen.status == "unbounded":
        raise NotVerifiable("The scenario is unbounded: the objective can improve without limit, so the model is "
                            "incomplete after the changes.", ["Propose changes that keep the model bounded"],
                            tested_proposition=prop, calculation_details=details, data_references=refs)
    if scen.status not in ("optimal", "feasible") or scen.objective is None:
        raise NotVerifiable(
            f"No solution was found and nothing was proven within {settings.time_limit_seconds:g} s "
            f"(status {scen.status}).",
            ["Verify again with a longer time_limit_seconds, or solve the scenario in the Optimization Lab"],
            tested_proposition=prop, calculation_details=details, data_references=refs)
    if not scen.quality.feasibility_verified:
        return MethodResult(status=S.REQUIRES_HUMAN_REVIEW, tested_proposition=prop, criteria=criteria,
                            status_reason="The solver returned a solution that the independent constraint check "
                                          "rejects; this needs human review.",
                            evidence=evidence, calculation_details=details, data_references=refs,
                            limitations=limitations)
    feasible_text = f"The scenario has a verified solution (status {scen.status}, objective {scen.objective:g})."
    if claim == "feasible":
        return MethodResult(status=S.CONFIRMED, tested_proposition=prop, criteria=criteria,
                            status_reason=feasible_text, evidence=evidence, calculation_details=details,
                            data_references=refs, limitations=limitations)
    if base.objective is None or base.status not in ("optimal", "feasible"):
        return MethodResult(status=S.PARTIALLY_CONFIRMED, tested_proposition=prop, criteria=criteria,
                            status_reason=feasible_text + f" The current model has no solution to compare with "
                                                          f"(status {base.status}).",
                            evidence=evidence, calculation_details=details, data_references=refs,
                            limitations=limitations)
    sense = base.objective_sense or "minimize"
    tol = 1e-6 * max(1.0, abs(base.objective))
    better = scen.objective < base.objective - tol if sense == "minimize" else scen.objective > base.objective + tol
    compare = f"objective {base.objective:g} -> {scen.objective:g} ({sense})"
    if better and base.quality.proven_optimal:
        return MethodResult(status=S.CONFIRMED, tested_proposition=prop, criteria=criteria,
                            status_reason=f"{feasible_text} Better than the current model's proven optimum: {compare}.",
                            evidence=evidence, calculation_details=details, data_references=refs,
                            limitations=limitations)
    if better:
        return MethodResult(status=S.PARTIALLY_CONFIRMED, tested_proposition=prop, criteria=criteria,
                            status_reason=(f"{feasible_text} Better than the current model's best found value "
                                           f"({compare}), but that value is not proven optimal."),
                            evidence=evidence, calculation_details=details, data_references=refs,
                            limitations=limitations)
    if scen.quality.proven_optimal:
        return MethodResult(status=S.CONTRADICTED, tested_proposition=prop, criteria=criteria,
                            status_reason=f"Not better: {compare}, and the scenario's value is proven optimal.",
                            evidence=evidence, calculation_details=details, data_references=refs,
                            limitations=limitations)
    return MethodResult(status=S.PARTIALLY_CONFIRMED, tested_proposition=prop, criteria=criteria,
                        status_reason=(f"{feasible_text} No improvement was observed ({compare}), but the scenario "
                                       "is not proven optimal, so the claim is not refuted."),
                        evidence=evidence, calculation_details=details, data_references=refs,
                        limitations=limitations)

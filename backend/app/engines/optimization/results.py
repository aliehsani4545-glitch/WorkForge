"""Results-index envelope for an optimization solve: stable metric keys, findings and provenance.

Metric keys are stable so Comparison Studio can match solves of the same model: ``opt.objective``,
``opt.best_bound``, ``opt.gap``, ``opt.soft_penalty``, ``opt.objective.<objective>``,
``opt.slack.<constraint>``, ``opt.value.<variable>``, ``opt.dual.<constraint>``, ``opt.baseline.*``.
Indexed names map ``x[a,b]`` to ``x:a:b`` (names never contain ':' so the mapping is one-to-one).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from app.models.optimization import OptimizationResultPayload, OptimizeRequest
from app.models.results import (AnalysisResultCreate, Direction, EvidenceRef, Finding, FindingClass, InputRef, Metric,
                                MetricBasis, Provenance, ResultStatus, Severity)
from app.storage.results_store import fingerprint_inputs

MAX_PER_KIND_METRICS = 1500
MAX_EVIDENCE = 200


def _solver_version(backend: str) -> str | None:
    from app.engines import ortools_loader
    from app.engines.optimization import backends
    return backends.HIGHS_VERSION if backend == "highs" else (
        f"OR-Tools {ortools_loader.ORTOOLS_VERSION}" if ortools_loader.ORTOOLS_VERSION else None)


def metric_name(name: str) -> str:
    return name.replace("[", ":").replace(",", ":").replace("]", "")


def _dir(sense: str | None) -> Direction:
    if sense == "minimize":
        return Direction.lower_is_better
    if sense == "maximize":
        return Direction.higher_is_better
    return Direction.neutral


def result_status(payload: OptimizationResultPayload) -> ResultStatus:
    if payload.status in ("optimal", "feasible"):
        return ResultStatus.completed
    if payload.status == "infeasible":
        return ResultStatus.infeasible
    return ResultStatus.not_computable


def build_envelope(request: OptimizeRequest, payload: OptimizationResultPayload,
                   source: str | None = None) -> AnalysisResultCreate:
    p = payload
    solved = p.status in ("optimal", "feasible")
    metrics: list[Metric] = [
        Metric(key="opt.objective", label="Objective" + (" (first level)" if len(p.stages) > 1 else ""),
               value=p.objective, basis=MetricBasis.optimised, direction=_dir(p.objective_sense),
               note=None if p.quality.proven_optimal else "Optimality not proven"),
        Metric(key="opt.best_bound", label="Best proven bound", value=p.best_bound, basis=MetricBasis.bound,
               direction=_dir(p.objective_sense)),
        Metric(key="opt.gap", label="Relative gap |objective - bound| / |objective|", value=p.gap, unit="ratio",
               basis=MetricBasis.calculated, direction=Direction.lower_is_better),
        Metric(key="opt.proven_optimal", label="Optimality proven", value=p.quality.proven_optimal,
               basis=MetricBasis.calculated),
        Metric(key="opt.soft_penalty", label="Soft-constraint penalty", value=p.soft_penalty,
               basis=MetricBasis.optimised, direction=Direction.lower_is_better),
        Metric(key="opt.solve_seconds", label="Solve time", value=p.solve_seconds, unit="s", basis=MetricBasis.measured),
        Metric(key="opt.variables", label="Variables", value=p.summary.variables, basis=MetricBasis.measured),
        Metric(key="opt.hard_constraints", label="Hard constraints", value=p.summary.hard_constraints,
               basis=MetricBasis.measured),
        Metric(key="opt.soft_constraints", label="Soft constraints", value=p.summary.soft_constraints,
               basis=MetricBasis.measured),
        Metric(key="opt.binding_constraints", label="Binding constraints",
               value=sum(c.binding for c in p.constraints) if solved else None, basis=MetricBasis.calculated),
        Metric(key="opt.violated_soft_constraints", label="Violated soft constraints",
               value=sum(1 for c in p.constraints if c.kind == "soft" and c.violation > 0) if solved else None,
               basis=MetricBasis.calculated, direction=Direction.lower_is_better),
    ]
    for o in p.objectives:
        metrics.append(Metric(key=f"opt.objective.{o.name}", label=o.label or o.name, value=o.value,
                              basis=MetricBasis.optimised, direction=_dir(o.sense), group="objectives"))
    for c in p.constraints[:MAX_PER_KIND_METRICS]:
        metrics.append(Metric(key=f"opt.slack.{metric_name(c.name)}", label=f"Slack of {c.label or c.name}",
                              value=c.slack, basis=MetricBasis.calculated, group=c.group or "constraints"))
    if p.sensitivity.available:
        for c in p.constraints[:MAX_PER_KIND_METRICS]:
            metrics.append(Metric(key=f"opt.dual.{metric_name(c.name)}", label=f"Shadow price of {c.label or c.name}",
                                  value=c.dual, basis=MetricBasis.calculated, group="duals",
                                  note="Local: valid while the optimal basis does not change"))
    for v in p.variables[:MAX_PER_KIND_METRICS]:
        metrics.append(Metric(key=f"opt.value.{metric_name(v.name)}", label=v.label or v.name, value=v.value,
                              basis=MetricBasis.optimised, group="solution"))
    if p.baseline is not None:
        b = p.baseline
        metrics += [
            Metric(key="opt.baseline.objective", label="Baseline objective", value=b.combined_objective,
                   basis=MetricBasis.calculated, direction=_dir(p.objective_sense), group="baseline"),
            Metric(key="opt.baseline.hard_violations", label="Baseline hard-constraint violations",
                   value=b.hard_violation_count, basis=MetricBasis.calculated, direction=Direction.lower_is_better,
                   group="baseline"),
            Metric(key="opt.baseline.soft_penalty", label="Baseline soft penalty", value=b.soft_penalty,
                   basis=MetricBasis.calculated, direction=Direction.lower_is_better, group="baseline"),
            Metric(key="opt.baseline.improvement", label="Improvement over the baseline", value=b.improvement,
                   basis=MetricBasis.calculated, direction=Direction.higher_is_better, group="baseline"),
        ]
    if request.analysis.alternatives:
        metrics.append(Metric(key="opt.alternatives_found", label="Alternative solutions found",
                              value=len(p.alternatives), basis=MetricBasis.calculated))

    findings: list[Finding] = [Finding(id="OPT-STATUS", finding_class=FindingClass.calculation,
                                       severity=Severity.info if solved else Severity.high,
                                       statement=p.status_explanation[:4000])]
    if solved:
        binding = [c for c in p.constraints if c.binding and c.kind == "hard"]
        if binding:
            findings.append(Finding(
                id="OPT-BINDING", finding_class=FindingClass.calculation,
                statement=f"{len(binding)} hard constraint(s) are binding (active at the solution): "
                          + ", ".join(c.label or c.name for c in binding[:20]) + (" ..." if len(binding) > 20 else ""),
                evidence=[EvidenceRef(kind="constraint", ref=c.name[:500]) for c in binding[:MAX_EVIDENCE]]))
        violated = [c for c in p.constraints if c.kind == "soft" and c.violation > 0]
        if violated:
            findings.append(Finding(
                id="OPT-SOFT-VIOLATED", finding_class=FindingClass.calculation, severity=Severity.medium,
                statement=f"{len(violated)} soft constraint(s) are violated at a total penalty of "
                          f"{sum(c.penalty for c in violated):.6g}: "
                          + ", ".join(f"{c.label or c.name} (by {c.violation:.6g})" for c in violated[:15]),
                evidence=[EvidenceRef(kind="constraint", ref=c.name[:500], detail=f"violation {c.violation:.6g}")
                          for c in violated[:MAX_EVIDENCE]]))
        if p.sensitivity.available:
            priced = sorted((c for c in p.constraints if c.dual), key=lambda c: -abs(c.dual or 0))[:10]
            if priced:
                findings.append(Finding(
                    id="OPT-SHADOW-PRICES", finding_class=FindingClass.calculation,
                    statement="Shadow prices (objective change per unit of right-hand side, local): "
                              + ", ".join(f"{c.label or c.name} {c.dual:.6g}" for c in priced),
                    evidence=[EvidenceRef(kind="constraint", ref=c.name[:500]) for c in priced]))
    if p.verification is not None and not p.verification.feasible:
        findings.append(Finding(id="OPT-VERIFY", finding_class=FindingClass.calculation, severity=Severity.high,
                                statement="The independent evaluator rejected the solver's solution: "
                                          + ", ".join(p.verification.hard_violations[:20])))
    if p.conflict is not None:
        cs = p.conflict
        if cs.constraints:
            findings.append(Finding(
                id="OPT-CONFLICT", finding_class=FindingClass.calculation, severity=Severity.high,
                statement=("Irreducible conflicting constraints" if cs.minimal else
                           "Conflicting constraints (not proven minimal)") + f" ({cs.method}): "
                          + ", ".join(cs.constraints[:30]),
                evidence=[EvidenceRef(kind="constraint", ref=n[:500]) for n in cs.constraints[:MAX_EVIDENCE]]))
        if cs.elastic:
            findings.append(Finding(
                id="OPT-ELASTIC", finding_class=FindingClass.calculation, severity=Severity.medium,
                statement=f"Smallest total relaxation found ({cs.elastic_status}): {cs.elastic_total} - "
                          + ", ".join(f"{e.name} by {e.relaxation:.6g}" for e in cs.elastic[:20]),
                evidence=[EvidenceRef(kind="constraint", ref=e.name[:500], detail=f"relax by {e.relaxation:.6g}")
                          for e in cs.elastic[:MAX_EVIDENCE]]))
    if p.baseline is not None:
        b = p.baseline
        state = "unknown (values missing)" if b.feasible is None else ("feasible" if b.feasible else
                                                                         f"infeasible ({b.hard_violation_count} hard "
                                                                         "violation(s))")
        findings.append(Finding(
            id="OPT-BASELINE", finding_class=FindingClass.calculation,
            severity=Severity.info if b.feasible else Severity.medium,
            statement=f"Baseline solution is {state}; objective {b.combined_objective} vs optimised "
                      f"{b.optimized_combined_objective}; improvement {b.improvement}."))
    for k, lim in enumerate(p.explanation.limitations[:50]):
        findings.append(Finding(id=f"OPT-LIMIT-{k + 1}", finding_class=FindingClass.limitation, statement=lim))
    for k, note in enumerate(p.notes[:50]):
        findings.append(Finding(id=f"OPT-NOTE-{k + 1}", finding_class=FindingClass.fact, severity=Severity.low,
                                statement=note[:4000]))

    inputs = [InputRef(kind="model", ref=request.model_id or "inline", fingerprint=p.model_fingerprint,
                       label=(f"{p.model_name} v{request.model_version}" if request.model_version else p.model_name)[:300])]
    params: dict[str, Any] = {"solver": request.solver.model_dump(mode="json"),
                              "analysis": request.analysis.model_dump(mode="json", exclude={"baseline"}),
                              "backend": p.backend}
    if request.analysis.baseline is not None:
        text = json.dumps(request.analysis.baseline, sort_keys=True, separators=(",", ":"))
        params["baseline_fingerprint"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if source:
        params["model_source"] = source[:500]
    fp = fingerprint_inputs([i.model_dump(mode="json") for i in inputs], params, request.solver.random_seed)
    # Recorded, but not part of the input fingerprint: the same model and settings stay the same inputs.
    params["solver_version"] = _solver_version(p.backend)
    prov = Provenance(inputs=inputs, parameters=params, seed=request.solver.random_seed, engine="optimization",
                      engine_version=p.engine_version, deterministic=p.deterministic, input_fingerprint=fp)
    summary = (f"{p.summary.problem_class} with {p.summary.variables} variables and "
               f"{p.summary.hard_constraints + p.summary.soft_constraints} constraints, solved by {p.backend}: "
               f"{p.quality.label}.")
    return AnalysisResultCreate(module="optimization", kind="solve", title=f"{p.model_name}: {p.quality.label}"[:300],
                                status=result_status(p), status_explanation=p.status_explanation[:4000],
                                quality=p.quality.label, summary=summary, provenance=prov, metrics=metrics[:5000],
                                findings=findings[:2000])

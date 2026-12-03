"""Trade-off curve between two objectives (epsilon-constraint method).

Each point is an ordinary single-objective solve of a copy of the user's model: the primary objective is
optimised, and the secondary objective becomes a hard constraint ``secondary <= limit`` (or ``>=`` when it is
maximised). Every point therefore goes through the same routing, honest status labels and independent
verification as a main solve. The two anchors optimise each objective on its own. A point is called proven
only when its solve proved optimality; dominated points are marked rather than dropped.
"""

from __future__ import annotations

from collections.abc import Callable

from app.core.errors import ValidationFailed
from app.models.optimization import (OptimizationModel, SolverSettings, TradeoffPoint, TradeoffResult,
                                     TradeoffStudy)

ShouldStop = Callable[[], bool]
EPS = 1e-9


def _single(model: OptimizationModel, keep: str, limit: tuple[str, str, float] | None) -> OptimizationModel:
    data = model.model_dump(mode="json")
    objs = {o["name"]: o for o in data["objectives"]}
    main = dict(objs[keep], weight=1.0, priority=0)
    data["objectives"] = [main]
    data["multi_objective"] = "weighted_sum"
    data["penalty_priority"] = None
    if limit is not None:
        name, sense, value = limit
        o = objs[name]
        data["constraints"] = [*data["constraints"], {
            "name": "tradeoff_limit", "label": f"Trade-off limit on {name}", "group": "trade-off",
            "terms": o["terms"], "sense": "le" if sense == "minimize" else "ge", "rhs": value - o.get("constant", 0.0)}]
    return OptimizationModel.model_validate(data)


def tradeoff(model: OptimizationModel, settings: SolverSettings, study: TradeoffStudy,
             should_stop: ShouldStop | None = None) -> TradeoffResult:
    from .engine import optimize  # local import: engine imports this module

    names = {o.name: o for o in model.objectives}
    for n in (study.primary, study.secondary):
        if n not in names:
            raise ValidationFailed(f"Trade-off objective '{n}' is not in the model", code="tradeoff_invalid")
    if study.primary == study.secondary:
        raise ValidationFailed("The trade-off needs two different objectives", code="tradeoff_invalid")
    p, q = names[study.primary], names[study.secondary]
    notes = ["Each point is a separate solve with the secondary objective as a hard limit; soft-constraint "
             "penalties, if any, are added to the primary objective of every point."]

    def value(r, name):  # type: ignore[no-untyped-def]
        """The objective's value at the point's solution, evaluated from the variable values."""
        vals = {v.name: v.value for v in r.variables}
        o = names[name]
        if any(vals.get(t.var) is None for t in o.terms):
            return None
        return o.constant + sum(t.coef * vals[t.var] for t in o.terms)

    def run(m: OptimizationModel):  # type: ignore[no-untyped-def]
        if should_stop is not None and should_stop():
            from .engine import OptimizationCancelled
            raise OptimizationCancelled()
        return optimize(m, settings.model_copy(update={"mode": "optimize"}), None)

    anchor_p = run(_single(model, p.name, None))   # best primary
    anchor_q = run(_single(model, q.name, None))   # best secondary
    raw: list[tuple[float | None, object]] = [(None, anchor_p)]
    lo, hi = value(anchor_q, q.name), value(anchor_p, q.name)
    if lo is None or hi is None:
        notes.append("An anchor solve found no solution, so no intermediate limits could be set.")
    else:
        for k in range(1, study.points - 1):
            limit = hi + (lo - hi) * k / (study.points - 1)
            raw.append((limit, run(_single(model, p.name, (q.name, q.sense, limit)))))
    raw.append((None, anchor_q))
    pts: list[TradeoffPoint] = []
    for i, (limit, r) in enumerate(raw):
        ok = r.status in ("optimal", "feasible")  # type: ignore[attr-defined]
        pts.append(TradeoffPoint(index=i, secondary_limit=limit, status=r.status,  # type: ignore[attr-defined]
                                 primary=value(r, p.name) if ok else None, secondary=value(r, q.name) if ok else None,
                                 proven_optimal=bool(r.quality.proven_optimal),  # type: ignore[attr-defined]
                                 verified=bool(ok and r.verification.feasible),  # type: ignore[attr-defined]
                                 dominated=False))
    sp = 1 if p.sense == "minimize" else -1
    sq = 1 if q.sense == "minimize" else -1
    good = [x for x in pts if x.verified and x.primary is not None and x.secondary is not None]
    for x in good:
        x.dominated = any(sp * y.primary <= sp * x.primary + EPS and sq * y.secondary <= sq * x.secondary + EPS  # type: ignore[operator]
                          and (sp * y.primary < sp * x.primary - EPS or sq * y.secondary < sq * x.secondary - EPS)  # type: ignore[operator]
                          for y in good if y is not x)
    if any(not x.proven_optimal for x in pts if x.verified):
        notes.append("Some points were not proven optimal (time limit); they may lie inside the true trade-off curve.")
    if any(x.dominated for x in pts):
        notes.append("Dominated points are marked: an anchor solve optimises one objective only, so it can be beaten "
                     "on the other objective by an equally good solution.")
    return TradeoffResult(primary=p.name, secondary=q.name, primary_sense=p.sense, secondary_sense=q.sense,
                          points=pts, notes=notes)

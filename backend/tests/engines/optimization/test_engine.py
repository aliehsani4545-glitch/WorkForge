"""Optimization engine: known optima, honest statuses, diagnosis, sensitivity, alternatives, determinism."""

from __future__ import annotations

import itertools
import random

import pytest

from app.core.errors import ValidationFailed
from app.engines.optimization import OptimizationCancelled, example, optimize
from app.models.optimization import AnalysisOptions, OptimizationModel, ParametricStudy, SolverSettings


def _m(d: dict) -> OptimizationModel:
    return OptimizationModel.model_validate(d)


def _var(name, kind="continuous", lower=0, upper=None, sets=None):
    return {"name": name, "kind": kind, "lower": lower, "upper": upper, "index_sets": sets or []}


def _con(name, terms, sense, rhs, **kw):
    return {"name": name, "terms": [{"var": v, "coef": c} for v, c in terms], "sense": sense, "rhs": rhs, **kw}


def _obj(name, terms, sense="minimize", **kw):
    return {"name": name, "terms": [{"var": v, "coef": c} for v, c in terms], "sense": sense, **kw}


def _vals(r):
    return {v.name: v.value for v in r.variables}


# ---------------------------------------------------------------- known optima
def test_lp_optimum_duals_and_reduced_costs():
    r = optimize(example("production_lp").model)
    assert r.status == "optimal" and r.quality.label == "optimal" and r.quality.proven_optimal
    assert r.backend == "glop"
    assert r.objective == pytest.approx(36) and r.best_bound == pytest.approx(36) and r.gap == pytest.approx(0)
    assert _vals(r) == pytest.approx({"doors": 2, "windows": 6})
    duals = {c.name: c.dual for c in r.constraints}
    assert duals == pytest.approx({"plant1": 0, "plant2": 1.5, "plant3": 1})
    assert {c.name for c in r.constraints if c.binding} == {"plant2", "plant3"}
    assert r.sensitivity.available and r.verification.feasible


def test_dual_sign_matches_a_resolve():
    base = example("production_lp").model
    r = optimize(base, analysis=AnalysisOptions(parametric=[ParametricStudy(target="rhs", constraint="plant3",
                                                                            values=[18, 19])]))
    pts = r.parametric[0].points
    assert r.parametric[0].base_value == 18
    assert pts[1].objective - pts[0].objective == pytest.approx(1.0)  # = dual of plant3


def test_knapsack_matches_brute_force():
    ex = example("knapsack")
    from app.engines.optimization.examples import KNAPSACK
    best = max(sum(v for _n, v, _w in combo) for k in range(len(KNAPSACK) + 1)
               for combo in itertools.combinations(KNAPSACK, k) if sum(w for _n, _v, w in combo) <= 50)
    r = optimize(ex.model)
    assert best == ex.known_optimum == r.objective
    assert r.status == "optimal" and r.backend == "cp_sat" and r.best_bound == r.objective


def test_assignment_unique_optimum_has_no_alternative():
    r = optimize(example("assignment").model, analysis=AnalysisOptions(alternatives=3))
    assert r.objective == 9 and r.status == "optimal"
    assert {k for k, v in _vals(r).items() if v == 1} == {"x[A1,T2]", "x[A2,T1]", "x[A3,T3]"}
    assert r.alternatives == [] and "proven" in r.alternatives_note


def test_alternatives_with_ties_and_near_optimal_window():
    m = _m({"sets": [{"name": "a", "members": [{"id": "1"}, {"id": "2"}]}],
            "variables": [_var("x", "binary", sets=["a", "a"])],
            "constraints": [_con("r1", [("x[1,1]", 1), ("x[1,2]", 1)], "eq", 1),
                            _con("r2", [("x[2,1]", 1), ("x[2,2]", 1)], "eq", 1),
                            _con("c1", [("x[1,1]", 1), ("x[2,1]", 1)], "eq", 1),
                            _con("c2", [("x[1,2]", 1), ("x[2,2]", 1)], "eq", 1)],
            "objectives": [_obj("cost", [("x[1,1]", 1), ("x[1,2]", 1), ("x[2,1]", 1), ("x[2,2]", 1)])]})
    r = optimize(m, analysis=AnalysisOptions(alternatives=5))
    assert r.status == "optimal" and len(r.alternatives) == 1
    assert r.alternatives[0].label.startswith("alternative optimal") and r.alternatives[0].objective == 2
    # The same with SCIP no-good cuts.
    r2 = optimize(m, SolverSettings(backend="scip"), AnalysisOptions(alternatives=5))
    assert r2.backend == "scip" and len(r2.alternatives) == 1


def test_lexicographic_levels():
    r = optimize(example("workload").model)
    assert r.status == "optimal"
    assert [(s.priority, s.objective) for s in r.stages] == [(0, 12), (1, 1)]
    assert r.objective == 12 and r.soft_penalty == 1


def test_weighted_sum_with_mixed_senses():
    m = _m({"variables": [_var("x", upper=10), _var("y", upper=10)],
            "constraints": [_con("cap", [("x", 1), ("y", 1)], "le", 12)],
            "objectives": [_obj("profit", [("x", 3), ("y", 1)], "maximize", weight=1),
                           _obj("risk", [("x", 1)], "minimize", weight=2.5)]})
    r = optimize(m)
    # minimise 2.5x - 3x - y = -0.5x - y with x + y <= 12: y = 10 first (coefficient -1), then x = 2: -11
    assert r.objective_sense == "minimize" and r.objective == pytest.approx(-11)
    assert _vals(r) == pytest.approx({"x": 2, "y": 10})
    assert {o.name: o.value for o in r.objectives} == pytest.approx({"profit": 16, "risk": 2})


# ---------------------------------------------------------------- soft constraints
def test_soft_constraints_per_unit_and_per_violation():
    m = _m({"variables": [_var("x", "integer", 0, 10)],
            "constraints": [_con("want_8", [("x", 1)], "ge", 8, kind="soft", weight=2),
                            _con("not_above_3", [("x", 1)], "le", 3, kind="soft", weight=5, penalty="per_violation")],
            "objectives": [_obj("cost", [("x", 1)])]})
    r = optimize(m)
    # x=0: 0 + 16 = 16; x=3: 3 + 10 = 13; x=8: 8 + 5 = 13; x=4..8 pays 5 + (8-x)*2 + x -> x=8: 13
    assert r.status == "optimal" and r.objective == 13
    viol = {c.name: c.violation for c in r.constraints}
    assert r.soft_penalty == pytest.approx(r.objective - _vals(r)["x"])
    assert viol["want_8"] >= 0


def test_per_violation_needs_finite_bounds():
    m = _m({"variables": [_var("x")], "constraints": [_con("s", [("x", 1)], "le", 3, kind="soft",
                                                          penalty="per_violation")],
            "objectives": [_obj("o", [("x", -1)])]})
    with pytest.raises(ValidationFailed) as e:
        optimize(m)
    assert e.value.code == "unbounded_soft_constraint"


# ---------------------------------------------------------------- infeasible / unbounded
def test_infeasible_lp_conflict_set_is_irreducible():
    r = optimize(example("infeasible").model)
    assert r.status == "infeasible" and r.quality.label == "infeasible" and r.objective is None
    assert sorted(r.conflict.constraints) == ["cap_a", "cap_b", "demand"] and r.conflict.minimal
    assert r.conflict.elastic_total == pytest.approx(3)


def test_infeasible_integer_model_uses_assumptions():
    m = _m({"variables": [_var("a", "integer", 0, 20), _var("b", "integer", 0, 20), _var("c", "integer", 0, 20)],
            "constraints": [_con("demand", [("a", 1), ("b", 1)], "ge", 10), _con("cap_a", [("a", 1)], "le", 3),
                            _con("cap_b", [("b", 1)], "le", 4), _con("other", [("c", 1)], "le", 5)],
            "objectives": [_obj("o", [("a", 1), ("b", 1), ("c", 1)])]})
    r = optimize(m)
    assert r.backend == "cp_sat" and r.status == "infeasible"
    assert "assumptions" in r.conflict.method and sorted(r.conflict.constraints) == ["cap_a", "cap_b", "demand"]
    assert r.conflict.minimal


def test_unbounded_lp_is_not_called_infeasible():
    m = _m({"variables": [_var("x"), _var("y", upper=5)],
            "constraints": [_con("c", [("x", 1), ("y", -1)], "ge", 0)],
            "objectives": [_obj("o", [("x", 1), ("y", 1)], "maximize")]})
    r = optimize(m)
    assert r.status == "unbounded" and r.quality.label == "unbounded" and r.conflict is None


# ---------------------------------------------------------------- honesty and determinism
def _hard_knapsack(n=80, k=12, seed=3):
    rng = random.Random(seed)
    items = [f"i{j}" for j in range(n)]
    cons = [_con(f"r{q}", [(f"x[{i}]", rng.randint(5, 60)) for i in items], "le", 15 * n) for q in range(k)]
    return _m({"sets": [{"name": "items", "members": [{"id": i} for i in items]}],
               "variables": [_var("x", "binary", sets=["items"])], "constraints": cons,
               "objectives": [_obj("v", [(f"x[{i}]", rng.randint(10, 99)) for i in items], "maximize")]})


def test_time_limited_result_is_never_called_optimal():
    r = optimize(_hard_knapsack(), SolverSettings(time_limit_seconds=0.1))
    if r.status == "optimal":
        assert r.best_bound == pytest.approx(r.objective) and r.gap == pytest.approx(0)
    else:
        assert r.status in ("feasible", "unknown") and not r.quality.proven_optimal
        assert r.quality.time_limited
        if r.status == "feasible":
            assert r.gap is None or r.gap > 0
            assert "not proven" in r.status_explanation


def test_first_feasible_mode_is_heuristic():
    r = optimize(_hard_knapsack(), SolverSettings(mode="first_feasible"))
    assert r.status == "feasible" and r.quality.label == "heuristic" and r.quality.heuristic
    assert not r.quality.proven_optimal


def test_mip_with_fractional_coefficients_goes_to_scip():
    m = _m({"variables": [_var("x", "integer", 0, 10), _var("y", lower=0, upper=4.5)],
            "constraints": [_con("c", [("x", 1.5), ("y", 1)], "le", 9.25)],
            "objectives": [_obj("o", [("x", 2), ("y", 1)], "maximize")]})
    r = optimize(m)
    assert r.backend == "scip" and r.status == "optimal"
    # x = 6 uses 9.0, y = 0.25 -> 12.25 ; x = 4 -> y = 3.25 -> 11.25
    assert r.objective == pytest.approx(12.25)


def test_large_pure_integer_model_routes_to_scip():
    n = 50  # 2500 binaries >= LARGE_INTEGER_MODEL
    rng = random.Random(5)
    ids = [f"a{i}" for i in range(n)]
    tids = [f"t{j}" for j in range(n)]
    cons = [_con(f"r{i}", [(f"x[{i},{j}]", 1) for j in tids], "eq", 1) for i in ids]
    cons += [_con(f"c{j}", [(f"x[{i},{j}]", 1) for i in ids], "eq", 1) for j in tids]
    m = _m({"sets": [{"name": "A", "members": [{"id": i} for i in ids]}, {"name": "T", "members": [{"id": j} for j in tids]}],
            "variables": [_var("x", "binary", 0, 1, ["A", "T"])], "constraints": cons,
            "objectives": [_obj("cost", [(f"x[{i},{j}]", rng.randint(1, 100)) for i in ids for j in tids])]})
    r = optimize(m, SolverSettings(time_limit_seconds=30), AnalysisOptions(sensitivity=False))
    assert r.backend == "SCIP" or r.backend.lower() == "scip"
    assert r.status == "optimal" and r.quality.proven_optimal and r.verification.feasible


def test_deterministic_repeat():
    m = _hard_knapsack(40, 6)
    s = SolverSettings(time_limit_seconds=2, random_seed=7)
    a, b = optimize(m, s), optimize(m, s)
    assert a.deterministic and b.deterministic
    assert _vals(a) == _vals(b) and a.objective == b.objective and a.status == b.status


def test_csp_with_all_different():
    r = optimize(example("csp").model)
    v = _vals(r)
    assert r.status == "feasible" and r.quality.label == "feasible" and r.objective is None
    assert sorted(v.values()) == [1, 2, 3] and v["A"] < v["B"] and v["C"] >= 2


def test_baseline_comparison():
    r = optimize(example("production_lp").model, analysis=AnalysisOptions(baseline={"doors": 4, "windows": 4}))
    b = r.baseline
    # 3*4 + 2*4 = 20 > 18 on plant 3: infeasible, objective 32
    assert b.feasible is False and b.hard_violation_count == 1 and b.combined_objective == 32
    assert b.improvement == pytest.approx(4)
    partial = optimize(example("production_lp").model, analysis=AnalysisOptions(baseline={"doors": 1, "zz": 3}))
    assert partial.baseline.feasible is None and partial.baseline.missing_vars == ["windows"]
    assert partial.baseline.unknown_vars == ["zz"] and partial.baseline.combined_objective is None


def test_cancel_raises():
    with pytest.raises(OptimizationCancelled):
        optimize(_hard_knapsack(), SolverSettings(time_limit_seconds=5, deterministic=False), should_stop=lambda: True)


# ---------------------------------------------------------------- validation
@pytest.mark.parametrize("bad", [
    {"variables": [_var("x")], "constraints": [_con("c", [("y", 1)], "le", 1)]},
    {"variables": [_var("x", "binary", 0, 2)]},
    {"variables": [_var("x", lower=5, upper=1)]},
    {"variables": [_var("x"), _var("y")], "all_different": [{"name": "d", "vars": ["x", "y"]}]},
    {"variables": [_var("x"), _var("x")]},
    {"variables": [_var("x", upper=float("inf"))]},
])
def test_invalid_models_rejected(bad):
    with pytest.raises(ValueError):
        _m(bad)


def test_forced_backend_must_fit():
    with pytest.raises(ValidationFailed):
        optimize(example("knapsack").model, SolverSettings(backend="glop"))
    with pytest.raises(ValidationFailed):
        optimize(example("production_lp").model, SolverSettings(backend="cp_sat"))


# ---------------------------------------------------------------- trade-off curve
def _two_objective_model():
    # Produce x (profit 3, emissions 2) and y (profit 2, emissions 0.5); x + y <= 10, x <= 6.
    return _m({"variables": [_var("x", upper=6), _var("y", upper=10)],
               "constraints": [_con("cap", [("x", 1), ("y", 1)], "le", 10)],
               "objectives": [_obj("profit", [("x", 3), ("y", 2)], "maximize"),
                              _obj("emissions", [("x", 2), ("y", 0.5)], "minimize")]})


def test_tradeoff_curve_is_monotone_verified_and_matches_hand_solution():
    from app.models.optimization import TradeoffStudy
    r = optimize(_two_objective_model(), analysis=AnalysisOptions(tradeoff=TradeoffStudy(
        primary="profit", secondary="emissions", points=5)))
    t = r.tradeoff
    assert t is not None and len(t.points) == 5
    pts = [p for p in t.points if p.verified]
    assert len(pts) == 5 and all(p.proven_optimal for p in pts)
    # Anchor 1: max profit = 6*3 + 4*2 = 26 at emissions 14; anchor 2: min emissions = 0 (produce nothing).
    assert pts[0].primary == pytest.approx(26) and pts[0].secondary == pytest.approx(14)
    assert pts[-1].secondary == pytest.approx(0)
    # Along the curve, a tighter emissions limit never increases profit, and every limit is respected.
    for a, b in zip(pts, pts[1:]):
        assert b.primary <= a.primary + 1e-6 and b.secondary <= a.secondary + 1e-6
    for p in pts[1:-1]:
        assert p.secondary <= p.secondary_limit + 1e-6
    # Interior point with emissions <= 7: both x + y <= 10 and 2x + 0.5y <= 7 bind: x = 4/3, y = 26/3 -> 64/3.
    mid = pts[2]
    assert mid.secondary_limit == pytest.approx(7) and mid.primary == pytest.approx(64 / 3)


def test_tradeoff_validation():
    from app.models.optimization import TradeoffStudy
    with pytest.raises(ValidationFailed):
        optimize(_two_objective_model(), analysis=AnalysisOptions(tradeoff=TradeoffStudy(primary="profit",
                                                                                         secondary="nope")))

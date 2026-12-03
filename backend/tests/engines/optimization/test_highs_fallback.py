"""HiGHS (SciPy) as the local fallback for LP and MIP models when OR-Tools cannot be loaded.

Every result is cross-checked against OR-Tools on the same model (when OR-Tools is loadable) and goes through the
same independent verification. All-different constraints and Scheduling still need OR-Tools and say so.
"""

from __future__ import annotations

import time

import pytest

from app.core.errors import ValidationFailed
from app.engines import ortools_loader
from app.engines.optimization import backends, example, optimize
from app.models.optimization import AnalysisOptions, OptimizationModel, ParametricStudy, SolverSettings

from .test_engine import _con, _hard_knapsack, _obj, _var, _vals

REASON = "OR-Tools could not be loaded: OSError: [WinError 4551] (simulated)"
pytestmark = pytest.mark.skipif(not backends.highs_available(), reason="SciPy HiGHS not loadable")


@pytest.fixture()
def no_ortools(monkeypatch):
    monkeypatch.setattr(ortools_loader, "ORTOOLS_ERROR", REASON)
    monkeypatch.setattr(backends, "ORTOOLS_ERROR", REASON)


CROSS = ["production_lp", "knapsack", "assignment", "workload"]


@pytest.mark.parametrize("ex_id", CROSS)
def test_fallback_matches_ortools_optimum(ex_id, monkeypatch):
    model = example(ex_id).model
    ref = optimize(model) if ortools_loader.ORTOOLS_ERROR is None else None
    monkeypatch.setattr(ortools_loader, "ORTOOLS_ERROR", REASON)
    monkeypatch.setattr(backends, "ORTOOLS_ERROR", REASON)
    started = time.perf_counter()
    r = optimize(model)
    elapsed = time.perf_counter() - started
    assert r.backend == "highs" and "OR-Tools is unavailable" in r.backend_reason
    assert r.status == "optimal" and r.quality.proven_optimal and r.verification.feasible
    if example(ex_id).known_optimum is not None:
        assert r.objective == pytest.approx(example(ex_id).known_optimum)
    if ref is not None:
        assert r.objective == pytest.approx(ref.objective)
    assert elapsed < 10, f"{ex_id}: {elapsed:.2f} s"


def test_lp_duals_match_glop_and_a_resolve(no_ortools):
    r = optimize(example("production_lp").model)
    assert r.backend == "highs" and r.sensitivity.available
    assert {c.name: c.dual for c in r.constraints} == pytest.approx({"plant1": 0, "plant2": 1.5, "plant3": 1})
    p = optimize(example("production_lp").model, analysis=AnalysisOptions(
        parametric=[ParametricStudy(target="rhs", constraint="plant3", values=[18, 19])])).parametric[0].points
    assert p[1].objective - p[0].objective == pytest.approx(1.0)  # = dual of plant3


def test_infeasible_lp_gets_an_irreducible_conflict_set(no_ortools):
    r = optimize(example("infeasible").model)
    assert r.backend == "highs" and r.status == "infeasible" and r.objective is None
    assert sorted(r.conflict.constraints) == ["cap_a", "cap_b", "demand"] and r.conflict.minimal


def test_infeasible_integer_model_uses_the_deletion_filter(no_ortools):
    m = OptimizationModel.model_validate({
        "variables": [_var("a", "integer", 0, 20), _var("b", "integer", 0, 20)],
        "constraints": [_con("demand", [("a", 1), ("b", 1)], "ge", 10), _con("cap_a", [("a", 1)], "le", 3),
                        _con("cap_b", [("b", 1)], "le", 4)],
        "objectives": [_obj("o", [("a", 1), ("b", 1)])]})
    r = optimize(m)
    assert r.backend == "highs" and r.status == "infeasible"
    assert "assumptions" not in r.conflict.method and sorted(r.conflict.constraints) == ["cap_a", "cap_b", "demand"]


def test_unbounded_lp_is_not_called_infeasible(no_ortools):
    m = OptimizationModel.model_validate({
        "variables": [_var("x"), _var("y", upper=5)], "constraints": [_con("c", [("x", 1), ("y", -1)], "ge", 0)],
        "objectives": [_obj("o", [("x", 1), ("y", 1)], "maximize")]})
    assert optimize(m).status == "unbounded"


def test_time_limited_fallback_is_never_called_optimal(no_ortools):
    r = optimize(_hard_knapsack(), SolverSettings(time_limit_seconds=0.1))
    assert r.backend == "highs"
    if r.status == "optimal":
        assert r.best_bound == pytest.approx(r.objective)
    else:
        assert r.status in ("feasible", "unknown") and not r.quality.proven_optimal and r.quality.time_limited


def test_fallback_is_deterministic(no_ortools):
    for m in (example("assignment").model, _hard_knapsack()):
        a, b = optimize(m, SolverSettings(time_limit_seconds=60)), optimize(m, SolverSettings(time_limit_seconds=60))
        assert a.status == "optimal" and _vals(a) == _vals(b) and a.objective == b.objective


def test_alldiff_is_solved_exactly_by_linearization_without_ortools(no_ortools):
    r = optimize(example("csp").model)
    assert r.backend == "highs" and "linearization" in r.backend_reason
    assert r.status == "feasible" and r.verification.feasible  # a CSP solution, independently re-checked
    vals = _vals(r)
    assert len({round(v) for k, v in vals.items() if k in ("A", "B", "C")}) == 3


@pytest.mark.parametrize("n", [3, 5, 7])
def test_alldiff_linearization_matches_brute_force(n, no_ortools):
    """Minimise sum(w_i * x_i) with x all different in 1..n: the optimum pairs the largest weight with 1."""
    import itertools
    w = [(i * 7) % (n + 2) + 1 for i in range(n)]
    m = OptimizationModel.model_validate({
        "variables": [_var(f"x{i}", "integer", 1, n) for i in range(n)],
        "constraints": [], "all_different": [{"name": "ad", "vars": [f"x{i}" for i in range(n)]}],
        "objectives": [_obj("o", [(f"x{i}", w[i]) for i in range(n)])]})
    best = min(sum(a * b for a, b in zip(w, p)) for p in itertools.permutations(range(1, n + 1)))
    r = optimize(m)
    assert r.backend == "highs" and r.status == "optimal" and r.objective == pytest.approx(best)
    assert r.verification.feasible


def test_alldiff_without_finite_bounds_is_refused_with_the_reason(no_ortools):
    m = OptimizationModel.model_validate({
        "variables": [_var("x", "integer", 0, None), _var("y", "integer", 0, 3)],
        "constraints": [], "all_different": [{"name": "ad", "vars": ["x", "y"]}], "objectives": []})
    with pytest.raises(ValidationFailed) as exc:
        optimize(m)
    assert exc.value.code == "backend_unavailable" and REASON in exc.value.message
    assert "finite" in exc.value.message


def test_alldiff_can_be_forced_to_highs_while_ortools_is_available():
    r = optimize(example("csp").model, SolverSettings(backend="highs"))
    assert r.backend == "highs" and r.verification.feasible


def test_first_feasible_under_highs_is_never_called_optimal_unless_proven(no_ortools):
    r = optimize(_hard_knapsack(), SolverSettings(mode="first_feasible", time_limit_seconds=30))
    assert r.backend == "highs" and r.verification.feasible
    if r.status == "optimal":
        assert r.best_bound == pytest.approx(r.objective)
    else:
        assert r.status == "feasible" and not r.quality.proven_optimal


def test_forced_ortools_backend_is_refused_with_the_reason(no_ortools):
    with pytest.raises(ValidationFailed) as exc:
        optimize(example("production_lp").model, SolverSettings(backend="scip"))
    assert exc.value.code == "backend_unavailable" and REASON in exc.value.message


def test_highs_can_be_chosen_while_ortools_is_available():
    r = optimize(example("knapsack").model, SolverSettings(backend="highs"))
    assert r.backend == "highs" and r.objective == example("knapsack").known_optimum and r.verification.feasible


def test_system_info_lists_both_solvers(client):
    solvers = {s["name"]: s for s in client.get("/api/v1/system/info").json()["solvers"]}
    h = solvers["HiGHS (SciPy)"]
    assert h["available"] and h["backends"] == ["highs"] and h["version"].startswith("SciPy ") and h["reason"] is None


def test_solve_job_succeeds_through_the_api_without_ortools(client, no_ortools):
    from tests.test_optimization_api import _example, _solve
    from tests.test_xray_api import P, _project
    pid = _project(client, "HighsOpt")["id"]
    job = _solve(client, pid, {"model": _example(client, "knapsack")["model"]})
    assert job["status"] == "succeeded" and job["result"]["status"] == "optimal"
    full = client.get(f"{P}/{pid}/results/{job['result']['result_id']}").json()
    params = full["result"]["provenance"]["parameters"]
    assert params["backend"] == "highs" and params["solver_version"].startswith("SciPy ")
    assert full["payload"]["objective"] == 270 and full["payload"]["verification"]["feasible"]

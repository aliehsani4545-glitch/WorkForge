"""Parametric simulation: expression trees, exact deterministic values, seeded Monte Carlo sanity,
sensitivity, extremes, sweeps and scenarios."""

from __future__ import annotations

import math

import numpy as np
import pytest
from pydantic import ValidationError

from app.core.errors import ValidationFailed
from app.engines.simulation import distributions as D
from app.engines.simulation import run_parametric
from app.engines.simulation.expr import evaluate, render
from app.engines.simulation.summary import parametric_envelope
from app.models.simulation import ParametricModel


def v(name):
    return {"type": "var", "name": name}


def c(value):
    return {"type": "const", "value": value}


def b(op, left, right):
    return {"type": "binary", "op": op, "left": left, "right": right}


def staffing_model(**settings) -> ParametricModel:
    """hours_needed = demand * minutes / 60; staff_needed = ceil(hours_needed / hours_per_person);
    gap = staff_needed - staff."""
    return ParametricModel.model_validate({
        "variables": [
            {"name": "demand", "distribution": {"kind": "triangular", "low": 80, "mode": 100, "high": 140}},
            {"name": "minutes", "distribution": {"kind": "normal", "mean": 30, "sd": 3}},
            {"name": "hours_per_person", "distribution": {"kind": "fixed", "value": 7.5}},
            {"name": "staff", "distribution": {"kind": "discrete", "values": [6, 7, 8], "weights": [1, 2, 1]}},
        ],
        "outputs": [
            {"name": "hours_needed", "expression": b("/", b("*", v("demand"), v("minutes")), c(60)), "unit": "h"},
            {"name": "gap", "direction": "lower_is_better", "threshold": 0,
             "expression": b("-", {"type": "func", "name": "ceil",
                                   "args": [b("/", v("hours_needed"), v("hours_per_person"))]}, v("staff"))},
        ],
        "scenarios": [{"id": "demand_up", "name": "Demand +20 %", "kind": "stress",
                       "overrides": [{"variable": "demand", "mode": "scale", "value": 1.2}]}],
        "settings": {"runs": 4000, "seed": 7, "primary_output": "gap", **settings},
    })


def test_deterministic_values_are_exact():
    res = run_parametric(staffing_model(mode="deterministic", sweep={"variable": "staff", "start": 6, "stop": 8,
                                                                     "steps": 3}))
    base = res.scenarios[0]
    assert base.scenario_id == "base" and res.runs == 1
    out = {o.output: o for o in base.outputs}
    # demand mode 100, minutes mean 30 -> 50 h; ceil(50/7.5)=7; staff = weighted mean 7 -> gap 0
    assert out["hours_needed"].deterministic == pytest.approx(50.0)
    assert out["gap"].deterministic == pytest.approx(0.0)
    assert out["gap"].stats is None
    up = {o.output: o for o in next(s for s in res.scenarios if s.scenario_id == "demand_up").outputs}
    assert up["hours_needed"].deterministic == pytest.approx(60.0)
    assert up["gap"].deterministic == pytest.approx(1.0)
    assert [p.deterministic for p in res.sweep.points] == pytest.approx([1.0, 0.0, -1.0])
    assert res.formulas["gap"] == "ceil(hours_needed / hours_per_person) - staff"


def test_tornado_and_extremes():
    res = run_parametric(staffing_model(mode="deterministic"))
    bars = {t.variable: t for t in res.tornado}
    # fixed input: +-10 % of 7.5 -> ceil(50/6.75)=8, ceil(50/8.25)=7 -> swing 1
    assert bars["hours_per_person"].low_input == pytest.approx(6.75)
    assert bars["hours_per_person"].swing == pytest.approx(1.0)
    # discrete staff P10 = 6, P90 = 8 -> gap 1 and -1
    assert (bars["staff"].output_at_low, bars["staff"].output_at_high) == (1.0, -1.0)
    assert res.tornado[0].swing >= res.tornado[-1].swing
    best = next(s for s in res.scenarios if s.kind == "best")
    worst = next(s for s in res.scenarios if s.kind == "worst")
    best_o = {o.variable: o.value for o in best.overrides}
    assert best_o["staff"] == 8 and best_o["demand"] == pytest.approx(D.quantile(
        staffing_model().variables[0].distribution, 0.1))
    gap = lambda s: next(o for o in s.outputs if o.output == "gap").deterministic  # noqa: E731
    assert gap(best) < 0 < gap(worst)


def test_monte_carlo_is_reproducible_and_sane():
    a = run_parametric(staffing_model())
    b2 = run_parametric(staffing_model())
    assert a.model_dump() == b2.model_dump()
    other = run_parametric(staffing_model(seed=8))
    assert other.model_dump() != a.model_dump()
    st = next(o for o in a.scenarios[0].outputs if o.output == "hours_needed").stats
    # E[demand * minutes / 60] = (320/3) * 30 / 60 = 53.33 (independent inputs)
    assert st.n == 4000 and st.undefined == 0
    assert st.mean == pytest.approx(53.33, rel=0.02)
    assert st.p5 < st.p50 < st.p95
    gap = next(o for o in a.scenarios[0].outputs if o.output == "gap").stats
    assert 0 < gap.threshold_share < 1
    # Common random numbers: scaling demand never lowers hours in any run -> stochastic dominance of quantiles.
    up = next(o for o in next(s for s in a.scenarios if s.scenario_id == "demand_up").outputs
              if o.output == "hours_needed").stats
    assert up.p50 == pytest.approx(st.p50 * 1.2, rel=0.02)
    hist = next(o for o in a.scenarios[0].outputs if o.output == "hours_needed").histogram
    assert sum(hist.counts) == 4000 and len(hist.edges) == len(hist.counts) + 1


def test_distribution_sampling_sanity():
    n = 200_000
    rng = lambda k: D.stream(1, k)  # noqa: E731
    ln = ParametricModel.model_validate({"variables": [{"name": "x", "distribution": {"kind": "lognormal", "mean": 10,
                                                                                      "sd": 4}}],
                                         "outputs": [{"name": "y", "expression": v("x")}]}).variables[0].distribution
    s = D.sample(ln, rng("a"), n)
    assert s.mean() == pytest.approx(10, rel=0.02) and s.std() == pytest.approx(4, rel=0.03)
    assert D.quantile(ln, 0.5) == pytest.approx(np.median(s), rel=0.02)
    from app.models.simulation import TriangularDist, UniformDist
    uni = UniformDist(low=2, high=6)
    su = D.sample(uni, rng("u"), n)
    assert su.min() >= 2 and su.max() < 6 and su.mean() == pytest.approx(4, rel=0.01)
    assert D.central(uni) == 4 and D.quantile(uni, 0.1) == pytest.approx(2.4)
    tri = TriangularDist(low=80, mode=100, high=140)
    # hand calculation: (x - 80)^2 / (60 x 20) = 0.1 -> x = 80 + sqrt(120)
    assert D.quantile(tri, 0.1) == pytest.approx(80 + math.sqrt(120))
    assert D.sample(tri, rng("t"), n).mean() == pytest.approx(320 / 3, rel=0.01)
    # streams depend on the label, not on Python's per-process hash()
    assert np.array_equal(D.stream(5, "var:x").random(3), D.stream(5, "var:x").random(3))
    assert not np.array_equal(D.stream(5, "var:x").random(3), D.stream(5, "var:y").random(3))


def test_undefined_values_are_counted_not_zero():
    model = ParametricModel.model_validate({
        "variables": [{"name": "d", "distribution": {"kind": "discrete", "values": [0, 2], "weights": [1, 1]}}],
        "outputs": [{"name": "r", "expression": b("/", c(10), v("d"))}],
        "settings": {"runs": 1000, "seed": 1, "sensitivity": False, "extremes": False},
    })
    res = run_parametric(model)
    st = res.scenarios[0].outputs[0].stats
    assert st.undefined + st.n == 1000 and 400 < st.undefined < 600
    assert st.mean == 5.0 and st.p5 == 5.0
    status, _t, metrics, findings = parametric_envelope(model, res)
    assert any(f.id == "L-UNDEF-r" for f in findings)
    det = run_parametric(model.model_copy(update={"settings": model.settings.model_copy(update={"mode": "deterministic"})}))
    # base of the discrete input is its mean (1) -> 10
    assert det.scenarios[0].outputs[0].deterministic == 10.0


def test_expression_evaluator_semantics():
    env = {"x": np.array([1.0, -4.0, 0.0])}
    if_expr = {"type": "if", "condition": {"type": "compare", "op": "gt", "left": v("x"), "right": c(0)},
               "then": v("x"), "otherwise": {"type": "neg", "arg": v("x")}}
    from app.models.simulation import OutputVariable
    node = OutputVariable.model_validate({"name": "o", "expression": if_expr}).expression
    assert evaluate(node, env, 3).tolist() == [1.0, 4.0, -0.0]
    assert render(node) == "if(x > 0, x, -x)"
    node2 = OutputVariable.model_validate({"name": "o", "expression": {"type": "func", "name": "max", "args": [
        v("x"), c(0), {"type": "logic", "op": "and", "args": [v("x"), c(1)]}]}}).expression
    assert evaluate(node2, env, 3).tolist() == [1.0, 1.0, 0.0]
    node3 = OutputVariable.model_validate({"name": "o", "expression": b("*", b("+", v("x"), c(1)), b("-", c(2),
                                                                                                   b("-", v("x"), c(1))))}).expression
    assert render(node3) == "(x + 1) * (2 - (x - 1))"


def test_validation_rejects_bad_models():
    with pytest.raises(ValidationFailed) as e:
        run_parametric(ParametricModel.model_validate({
            "variables": [{"name": "a", "distribution": {"kind": "fixed", "value": 1}}],
            "outputs": [{"name": "o1", "expression": v("o2")}, {"name": "o2", "expression": v("a")}]}))
    assert e.value.code == "unknown_reference"  # forward reference (cycles are impossible)
    deep = v("a")
    for _ in range(30):
        deep = {"type": "neg", "arg": deep}
    with pytest.raises(ValidationFailed) as e:
        run_parametric(ParametricModel.model_validate({
            "variables": [{"name": "a", "distribution": {"kind": "fixed", "value": 1}}],
            "outputs": [{"name": "o", "expression": deep}]}))
    assert e.value.code == "expression_too_deep"
    with pytest.raises(ValidationError):
        ParametricModel.model_validate({"variables": [{"name": "a", "distribution": {"kind": "uniform", "low": 2,
                                                                                    "high": 1}}],
                                        "outputs": [{"name": "o", "expression": v("a")}]})
    with pytest.raises(ValidationError):  # no code: only typed nodes are accepted
        ParametricModel.model_validate({"variables": [{"name": "a", "distribution": {"kind": "fixed", "value": 1}}],
                                        "outputs": [{"name": "o", "expression": {"type": "python", "code": "1"}}]})


def test_envelope_keys_are_stable_and_json_safe():
    model = staffing_model(runs=500)
    res = run_parametric(model)
    status, _title, metrics, findings = parametric_envelope(model, res)
    keys = {m.key for m in metrics}
    assert {"sim.base.gap.p50", "sim.demand_up.gap.p50", "sim.base.gap.share_beyond", "sim.worst.gap.p95",
            "sim.tornado.staff.swing"} <= keys
    assert all(not (isinstance(m.value, float) and math.isnan(m.value)) for m in metrics)
    classes = {f.finding_class.value for f in findings}
    assert {"assumption", "calculation", "limitation"} <= classes
    assert not any("probability of" in f.statement and "not a probability" not in f.statement for f in findings)

"""Generic parametric model: deterministic evaluation, Monte Carlo, one-at-a-time sensitivity (tornado),
parameter sweep, best/base/worst cases and custom or stress scenarios.

* Deterministic: every input at its base value; overrides of a scenario applied to that value.
* Monte Carlo: each input sampled independently from its own seeded stream (``distributions.stream``).
  Every scenario reuses the same draws (common random numbers), so differences between scenarios come
  from the overrides, not from sampling noise.
* Tornado: the primary output with one input at its low or high value and every other input at base.
* Best / worst: every input with a non-zero swing set to the value that individually improves / worsens
  the primary output. This is a one-at-a-time construction; interactions between inputs are not searched.
* Sweep: one input set to each value of a grid, the others as in the base scenario (deterministic, and
  percentiles over the same draws in Monte Carlo mode).
"""

from __future__ import annotations

import numpy as np

from app.core.errors import ValidationFailed
from app.engines.simulation import distributions as D
from app.engines.simulation.common import CancelCheck, Progress, fnum, histogram, noop_progress, stats
from app.engines.simulation.expr import check_expression, evaluate, render
from app.models.simulation import (BASE_SCENARIO_ID, MAX_SAMPLE_CELLS, EmpiricalDist, FixedDist, OutputSummary,
                                   ParametricModel, ParametricResult, ScenarioOutcome, SimScenario, SweepPoint,
                                   SweepResult, TornadoBar, VariableInfo, VariableOverride)


def validate_parametric(model: ParametricModel) -> None:
    names = [v.name for v in model.variables]
    if len(set(names)) != len(names):
        raise ValidationFailed("Input variable names must be unique", code="duplicate_name")
    known = set(names)
    for out in model.outputs:
        if out.name in known:
            raise ValidationFailed(f"Output '{out.name}' reuses a name already defined", code="duplicate_name")
        check_expression(out.expression, known, f"output '{out.name}'")
        known.add(out.name)
    ids = [s.id for s in model.scenarios]
    if len(set(ids)) != len(ids) or any(i in (BASE_SCENARIO_ID, "best", "worst") for i in ids):
        raise ValidationFailed("Scenario ids must be unique and not 'base', 'best' or 'worst'",
                               code="invalid_scenario")
    var_set = set(names)
    for sc in model.scenarios:
        for o in sc.overrides:
            if o.variable not in var_set:
                raise ValidationFailed(f"Scenario '{sc.name}' overrides unknown input '{o.variable}'",
                                       code="unknown_reference")
    s = model.settings
    if s.primary_output is not None and s.primary_output not in {o.name for o in model.outputs}:
        raise ValidationFailed(f"Primary output '{s.primary_output}' is not defined", code="unknown_reference")
    if s.sweep is not None and s.sweep.variable not in var_set:
        raise ValidationFailed(f"Sweep input '{s.sweep.variable}' is not defined", code="unknown_reference")
    if s.mode == "monte_carlo":
        if s.runs * len(model.variables) > MAX_SAMPLE_CELLS:
            raise ValidationFailed(f"runs x inputs must not exceed {MAX_SAMPLE_CELLS}", code="simulation_too_large")
        if s.sweep is not None and s.runs * s.sweep.steps > MAX_SAMPLE_CELLS:
            raise ValidationFailed(f"runs x sweep steps must not exceed {MAX_SAMPLE_CELLS}",
                                   code="simulation_too_large")


def empirical_variables(model: ParametricModel) -> list[tuple[str, EmpiricalDist]]:
    return [(v.name, v.distribution) for v in model.variables if isinstance(v.distribution, EmpiricalDist)]


def _override(x: np.ndarray, o: VariableOverride) -> np.ndarray:
    if o.mode == "set":
        return np.full(x.shape, float(o.value))
    if o.mode == "scale":
        return x * o.value
    return x + o.value


def run_parametric(model: ParametricModel, empirical: dict[str, np.ndarray] | None = None,
                   cancel_check: CancelCheck = None, progress: Progress = None) -> ParametricResult:
    validate_parametric(model)
    empirical = empirical or {}
    progress = progress or noop_progress
    check = cancel_check or (lambda: None)
    s = model.settings
    mc = s.mode == "monte_carlo"
    n = s.runs if mc else 1
    primary = s.primary_output or model.outputs[0].name
    primary_out = next(o for o in model.outputs if o.name == primary)

    infos: list[VariableInfo] = []
    base: dict[str, float] = {}
    lows: dict[str, float] = {}
    highs: dict[str, float] = {}
    for v in model.variables:
        emp = empirical.get(v.name)
        b = v.base if v.base is not None else D.central(v.distribution, emp)
        if isinstance(v.distribution, FixedDist):
            lo_d, hi_d = b - 0.1 * abs(b), b + 0.1 * abs(b)
        else:
            lo_d, hi_d = D.quantile(v.distribution, 0.10, emp), D.quantile(v.distribution, 0.90, emp)
        base[v.name], lows[v.name] = b, v.low if v.low is not None else lo_d
        highs[v.name] = v.high if v.high is not None else hi_d
        infos.append(VariableInfo(name=v.name, label=v.label or v.name, unit=v.unit,
                                  distribution=D.describe(v.distribution, emp), base=float(b),
                                  low=float(lows[v.name]), high=float(highs[v.name]),
                                  source_rows=int(emp.size) if emp is not None else None))

    progress(0.05, "Sampling inputs" if mc else "Evaluating")
    draws: dict[str, np.ndarray] = {}
    if mc:
        for v in model.variables:
            check()
            draws[v.name] = D.sample(v.distribution, D.stream(s.seed, "var:" + v.name), n, empirical.get(v.name))

    def outputs_for(inputs: dict[str, np.ndarray], size: int) -> dict[str, np.ndarray]:
        env = dict(inputs)
        res: dict[str, np.ndarray] = {}
        with np.errstate(all="ignore"):
            for out in model.outputs:
                val = np.asarray(evaluate(out.expression, env, size), dtype=float)
                if val.shape != (size,):
                    val = np.broadcast_to(val, (size,)).copy()
                val = np.where(np.isfinite(val), val, np.nan)
                env[out.name] = val
                res[out.name] = val
        return res

    def det_inputs(overrides: list[VariableOverride], fixed: dict[str, float] | None = None) -> dict[str, np.ndarray]:
        vals = {k: np.array([v]) for k, v in base.items()}
        for o in overrides:
            vals[o.variable] = _override(vals[o.variable], o)
        for k, v in (fixed or {}).items():
            vals[k] = np.array([v])
        return vals

    def mc_inputs(overrides: list[VariableOverride], fixed: dict[str, float] | None = None) -> dict[str, np.ndarray]:
        vals = dict(draws)
        for o in overrides:
            vals[o.variable] = _override(vals[o.variable], o)
        for k, v in (fixed or {}).items():
            vals[k] = np.full(n, v)
        return vals

    def det_value(overrides: list[VariableOverride], name: str, fixed: dict[str, float] | None = None) -> float | None:
        return fnum(outputs_for(det_inputs(overrides, fixed), 1)[name][0])

    # Tornado (also needed for best/worst).
    tornado: list[TornadoBar] | None = None
    if s.sensitivity or s.extremes:
        progress(0.2, "One-at-a-time sensitivity")
        bars = []
        for v in model.variables:
            check()
            lo_v = det_value([], primary, {v.name: lows[v.name]})
            hi_v = det_value([], primary, {v.name: highs[v.name]})
            swing = abs(hi_v - lo_v) if lo_v is not None and hi_v is not None else None
            bars.append(TornadoBar(variable=v.name, low_input=float(lows[v.name]), high_input=float(highs[v.name]),
                                   output_at_low=lo_v, output_at_high=hi_v, swing=swing))
        bars.sort(key=lambda b: (-(b.swing if b.swing is not None else -1.0), b.variable))
        tornado = bars

    scenarios: list[tuple[str, str, str, list[VariableOverride]]] = [(BASE_SCENARIO_ID, "Baseline", "base", [])]
    if s.extremes and tornado is not None and primary_out.direction != "neutral":
        higher_better = primary_out.direction == "higher_is_better"
        best: list[VariableOverride] = []
        worst: list[VariableOverride] = []
        for b in sorted(tornado, key=lambda x: x.variable):
            if b.swing is None or b.swing == 0 or b.output_at_low is None or b.output_at_high is None:
                continue
            high_is_up = b.output_at_high > b.output_at_low
            good_high = high_is_up == higher_better
            best.append(VariableOverride(variable=b.variable, mode="set", value=b.high_input if good_high else b.low_input))
            worst.append(VariableOverride(variable=b.variable, mode="set", value=b.low_input if good_high else b.high_input))
        if best:
            scenarios.append(("best", "Best case", "best", best))
            scenarios.append(("worst", "Worst case", "worst", worst))
    for sc in model.scenarios:
        scenarios.append((sc.id, sc.name, sc.kind, list(sc.overrides)))

    # Evaluate every scenario.
    progress(0.35, "Evaluating scenarios")
    raw: list[dict[str, np.ndarray]] = []
    dets: list[dict[str, float | None]] = []
    for i, (_sid, _name, _kind, ovs) in enumerate(scenarios):
        check()
        dets.append({k: fnum(v[0]) for k, v in outputs_for(det_inputs(ovs), 1).items()})
        raw.append(outputs_for(mc_inputs(ovs), n) if mc else {})
        progress(0.35 + 0.4 * (i + 1) / len(scenarios), f"Scenario {i + 1} of {len(scenarios)}")

    outcomes: list[ScenarioOutcome] = []
    ranges: dict[str, tuple[float, float] | None] = {}
    if mc:
        for out in model.outputs:
            vals = [r[out.name][np.isfinite(r[out.name])] for r in raw]
            vals = [v for v in vals if v.size]
            ranges[out.name] = (float(min(v.min() for v in vals)), float(max(v.max() for v in vals))) if vals else None
    for (sid, name, kind, ovs), r, det in zip(scenarios, raw, dets, strict=True):
        summaries = []
        for out in model.outputs:
            if mc:
                rg = ranges[out.name]
                summaries.append(OutputSummary(
                    output=out.name, deterministic=det[out.name],
                    stats=stats(r[out.name], out.threshold, out.threshold_side),
                    histogram=histogram(r[out.name], rg[0], rg[1]) if rg else None))
            else:
                summaries.append(OutputSummary(output=out.name, deterministic=det[out.name], stats=None,
                                               histogram=None))
        outcomes.append(ScenarioOutcome(scenario_id=sid, name=name, kind=kind, overrides=ovs, outputs=summaries))

    sweep: SweepResult | None = None
    if s.sweep is not None:
        progress(0.8, "Parameter sweep")
        sw = s.sweep
        pts = []
        for value in np.linspace(sw.start, sw.stop, sw.steps):
            check()
            value = float(value)
            det = det_value([], primary, {sw.variable: value})
            if mc:
                st = stats(outputs_for(mc_inputs([], {sw.variable: value}), n)[primary])
                pts.append(SweepPoint(value=value, deterministic=det, p5=st.p5, p50=st.p50, p95=st.p95, mean=st.mean))
            else:
                pts.append(SweepPoint(value=value, deterministic=det, p5=None, p50=None, p95=None, mean=None))
        sweep = SweepResult(variable=sw.variable, output=primary, points=pts)

    progress(1.0, "Done")
    return ParametricResult(mode=s.mode, runs=n, seed=s.seed, primary_output=primary, variables=infos,
                            formulas={o.name: render(o.expression) for o in model.outputs}, scenarios=outcomes,
                            tornado=tornado if s.sensitivity else None, sweep=sweep)


def scenario_kind_note(sc: SimScenario) -> str:
    return ", ".join(f"{o.variable} {o.mode} {o.value:g}" for o in sc.overrides)

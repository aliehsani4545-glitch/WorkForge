"""Results-index envelopes for simulation results: stable metric keys and classed findings.

Metric keys (stable across results, so Comparison Studio can match them):

* parametric: ``sim.<scenario>.<output>.<stat>`` with stat in det, mean, sd, p5, p50, p95, share_beyond,
  undefined; ``sim.tornado.<input>.swing``;
* staffing: ``staffing.<scenario>.<measure>.<stat>``;
* queue: ``queue.<scenario>.<kpi>.<stat>``.

The baseline scenario id is always ``base``, so a scenario is compared with the baseline by swapping the
scenario segment. Findings are assumptions, calculations (deterministic or simulated; simulated ones say
so) and limitations. A share of runs is never called a probability.
"""

from __future__ import annotations

import math
from typing import Any

from app.models.results import Direction, Finding, FindingClass, Metric, MetricBasis, ResultStatus, Severity
from app.models.simulation import ParametricModel, ParametricResult, QueueModel, QueueResult, StaffingResult

FREQ_NOTE = ("a simulated frequency under the stated assumptions and seed, not a probability of a real future event "
             "and not a forecast")


def sanitize(value: Any) -> Any:
    """Replace NaN/inf by None everywhere (the results store writes plain JSON)."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: sanitize(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [sanitize(v) for v in value]
    return value


def _g(v: float | None, digits: int = 4) -> str:
    return "not computable" if v is None else f"{v:.{digits}g}"


def _pct(v: float | None) -> str:
    return "not computable" if v is None else f"{v * 100:.1f} %"


def _m(key: str, label: str, value, basis: MetricBasis, unit: str | None = None,
       direction: Direction = Direction.neutral, group: str | None = None, note: str | None = None) -> Metric:
    if isinstance(value, float) and not math.isfinite(value):
        value = None
    return Metric(key=key, label=label[:200], value=value, unit=unit, basis=basis, direction=direction,
                  group=group, note=note)


def _f(fid: str, cls: FindingClass, statement: str, severity: Severity = Severity.info) -> Finding:
    return Finding(id=fid, finding_class=cls, severity=severity, statement=statement[:4000])


# ---------------------------------------------------------------- parametric
def parametric_envelope(model: ParametricModel, res: ParametricResult
                        ) -> tuple[ResultStatus, str, list[Metric], list[Finding]]:
    outs = {o.name: o for o in model.outputs}
    mc = res.mode == "monte_carlo"
    metrics: list[Metric] = []
    for sc in res.scenarios:
        for o in sc.outputs:
            spec = outs[o.output]
            d = Direction(spec.direction)
            p = f"sim.{sc.scenario_id}.{o.output}"
            label = f"{spec.label or spec.name} ({sc.name})"
            metrics.append(_m(f"{p}.det", f"{label}: inputs at base values", o.deterministic, MetricBasis.calculated,
                              spec.unit, d, sc.scenario_id))
            if mc and o.stats is not None:
                st = o.stats
                for stat, val in (("mean", st.mean), ("sd", st.sd), ("p5", st.p5), ("p50", st.p50), ("p95", st.p95)):
                    metrics.append(_m(f"{p}.{stat}", f"{label}: {stat.upper() if stat[0] == 'p' else stat}", val,
                                      MetricBasis.simulated, spec.unit, d if stat != "sd" else Direction.neutral,
                                      sc.scenario_id))
                metrics.append(_m(f"{p}.undefined", f"{label}: runs not computable", st.undefined,
                                  MetricBasis.simulated, "runs", Direction.lower_is_better, sc.scenario_id))
                if spec.threshold is not None:
                    metrics.append(_m(f"{p}.share_beyond", f"{label}: share of runs {spec.threshold_side} "
                                      f"{spec.threshold:g}", st.threshold_share, MetricBasis.simulated, "share",
                                      Direction.neutral, sc.scenario_id, note=FREQ_NOTE))
    for b in res.tornado or []:
        metrics.append(_m(f"sim.tornado.{b.variable}.swing", f"Swing of {res.primary_output} from {b.variable}",
                          b.swing, MetricBasis.calculated, outs[res.primary_output].unit, group="tornado"))

    findings: list[Finding] = []
    for i, v in enumerate(res.variables, 1):
        findings.append(_f(f"A-IN-{i}", FindingClass.assumption,
                           f"Input {v.name}: {v.distribution}; base {_g(v.base)}, sensitivity range "
                           f"{_g(v.low)} to {_g(v.high)}."))
    for i, text in enumerate(model.assumptions, 1):
        findings.append(_f(f"A-USER-{i}", FindingClass.assumption, text))
    if mc:
        findings.append(_f("A-INDEP", FindingClass.assumption,
                           f"Inputs are sampled independently ({res.runs} runs, seed {res.seed}); every scenario uses "
                           "the same draws."))
    for name, formula in res.formulas.items():
        findings.append(_f(f"C-FORMULA-{name}", FindingClass.calculation, f"{name} = {formula}"))
    base = res.scenarios[0]
    status = ResultStatus.completed
    for o in base.outputs:
        spec = outs[o.output]
        if mc and o.stats is not None:
            st = o.stats
            text = (f"Simulated ({res.runs} runs, seed {res.seed}): {o.output} has median {_g(st.p50)}, "
                    f"P5 {_g(st.p5)}, P95 {_g(st.p95)}, mean {_g(st.mean)}.")
            if spec.threshold is not None:
                text += (f" Share of runs {spec.threshold_side} {spec.threshold:g}: {_pct(st.threshold_share)} "
                         f"({FREQ_NOTE}).")
            findings.append(_f(f"C-SIM-{o.output}", FindingClass.calculation, text))
            if st.undefined:
                findings.append(_f(f"L-UNDEF-{o.output}", FindingClass.limitation,
                                   f"{o.output} was not computable in {st.undefined} of {res.runs} runs (for example "
                                   "division by zero); those runs are excluded from its statistics.", Severity.medium))
            if st.n == 0:
                status = ResultStatus.partial
        else:
            findings.append(_f(f"C-DET-{o.output}", FindingClass.calculation,
                               f"Deterministic: {o.output} = {_g(o.deterministic)} with every input at its base value."))
            if o.deterministic is None:
                status = ResultStatus.partial
    for sc in res.scenarios[1:]:
        o = next(x for x in sc.outputs if x.output == res.primary_output)
        b = next(x for x in base.outputs if x.output == res.primary_output)
        val, ref = (o.stats.p50, b.stats.p50) if mc and o.stats and b.stats else (o.deterministic, b.deterministic)
        findings.append(_f(f"C-SC-{sc.scenario_id}", FindingClass.calculation,
                           f"{'Simulated' if mc else 'Deterministic'} scenario '{sc.name}' ({sc.kind}): "
                           f"{res.primary_output} {'median ' if mc else ''}{_g(val)} against {_g(ref)} in the baseline."))
    if any(sc.kind in ("best", "worst") for sc in res.scenarios):
        findings.append(_f("L-EXTREMES", FindingClass.limitation,
                           "Best and worst cases set every input to the end of its sensitivity range that individually "
                           "improves or worsens the primary output. Interactions between inputs are not searched, so "
                           "they are not proven bounds."))
    elif model.settings.extremes and outs[res.primary_output].direction == "neutral":
        findings.append(_f("L-NO-EXTREMES", FindingClass.limitation,
                           f"No best or worst case was derived: the primary output {res.primary_output} has no stated "
                           "direction (higher or lower is better)."))
    findings.append(_f("L-NOT-FORECAST", FindingClass.limitation,
                       "Simulated outcomes describe the model under the stated assumptions; they are not forecasts or "
                       "guaranteed future events. Correlations between inputs are not modelled."))
    return status, f"Parametric simulation ({res.mode.replace('_', ' ')}), {len(res.scenarios)} scenario(s)", \
        metrics, findings


# ---------------------------------------------------------------- staffing
def staffing_envelope(res: StaffingResult) -> tuple[ResultStatus, str, list[Metric], list[Finding]]:
    metrics: list[Metric] = [
        _m("staffing.source.required_slots", "Required staff slots in the schedule horizon", res.required_slots,
           MetricBasis.calculated, "slots"),
        _m("staffing.source.shortfall_slots", "Uncovered slots in the source schedule (validator)",
           res.baseline_shortfall_slots, MetricBasis.calculated, "slots", Direction.lower_is_better),
    ]
    findings: list[Finding] = [
        _f("A-SOURCE", FindingClass.assumption,
           f"Source: schedule run {res.run_id} ('{res.problem_name}', fingerprint {res.problem_fingerprint[:12]}), "
           f"{res.scheduled_assignments} assignments, {res.employees} people, {res.days} days."),
        _f("A-RUNS", FindingClass.assumption,
           f"{res.runs} simulated runs with seed {res.seed}; every scenario uses the same random draws. Replacement "
           f"policy: {res.replacement}."),
    ]
    for o in res.outcomes:
        p = f"staffing.{o.scenario_id}"
        g = o.scenario_id
        lb = Direction.lower_is_better
        metrics.append(_m(f"{p}.deterministic_uncovered", f"{o.name}: uncovered slots before random absences",
                          o.deterministic_uncovered, MetricBasis.calculated, "slots", lb, g))
        for measure, st, unit in (("uncovered_slots", o.uncovered_slots, "slots"), ("short_cells", o.short_cells, "cells"),
                                  ("absences", o.absences, "person-days"), ("replacements", o.replacements, "shifts")):
            for stat in ("mean", "p5", "p50", "p95", "maximum"):
                metrics.append(_m(f"{p}.{measure}.{stat}", f"{o.name}: {measure.replace('_', ' ')} {stat}",
                                  getattr(st, stat), MetricBasis.simulated, unit,
                                  lb if measure in ("uncovered_slots", "short_cells") else Direction.neutral, g))
        metrics.append(_m(f"{p}.share_runs_with_shortfall", f"{o.name}: share of runs with any uncovered slot",
                          o.share_runs_with_shortfall, MetricBasis.simulated, "share", lb, g, note=FREQ_NOTE))
        par = o.parameters
        findings.append(_f(f"A-SC-{o.scenario_id}", FindingClass.assumption,
                           f"Scenario '{o.name}': absence rate {par.absence_rate:g} per scheduled person-day, mean "
                           f"spell {par.mean_absence_days:g} day(s), demand {par.demand_change_percent:+g} % and "
                           f"{par.demand_change_staff:+d} staff per cell"
                           f"{' on ' + ', '.join(par.demand_shift_ids) if par.demand_shift_ids else ''}, "
                           f"{len(par.unavailable)} unavailability window(s)."))
        findings.append(_f(f"C-SC-{o.scenario_id}", FindingClass.calculation,
                           f"Simulated scenario '{o.name}': uncovered slots median {_g(o.uncovered_slots.p50)}, P95 "
                           f"{_g(o.uncovered_slots.p95)}; {_pct(o.share_runs_with_shortfall)} of runs have at least one "
                           f"uncovered slot ({FREQ_NOTE}). Before random absences: {o.deterministic_uncovered} "
                           "uncovered slot(s).",
                           Severity.medium if o.share_runs_with_shortfall > 0.5 else Severity.info))
        if o.validated_samples:
            findings.append(_f(f"C-VAL-{o.scenario_id}", FindingClass.calculation,
                               f"The independent scheduling validator re-checked {o.validated_samples} repaired "
                               f"schedule(s) of '{o.name}': {o.validator_rule_violations} rule violation(s) not present "
                               "in the source schedule.",
                               Severity.high if o.validator_rule_violations else Severity.info))
    findings.append(_f("L-REPAIR", FindingClass.limitation,
                       "Replacements are greedy call-ins, not a re-optimised schedule; a re-solve could cover more or "
                       "distribute the extra work differently. Absences are independent between people."))
    findings.append(_f("L-NOT-FORECAST", FindingClass.limitation,
                       "Simulated shortfalls describe the stated absence assumptions; they are not forecasts."))
    return ResultStatus.completed, f"Staffing simulation of '{res.problem_name}', {len(res.outcomes)} scenario(s)", \
        metrics, findings


# ---------------------------------------------------------------- queue
_KPI_DIR = {"mean_wait": Direction.lower_is_better, "p95_wait": Direction.lower_is_better,
            "max_wait": Direction.lower_is_better, "share_waited": Direction.lower_is_better,
            "max_backlog": Direction.lower_is_better, "end_backlog": Direction.lower_is_better,
            "completed": Direction.higher_is_better, "started": Direction.higher_is_better}


def queue_envelope(model: QueueModel, res: QueueResult) -> tuple[ResultStatus, str, list[Metric], list[Finding]]:
    from app.engines.simulation import distributions as D
    from app.models.simulation import InterarrivalArrivals

    metrics: list[Metric] = []
    findings: list[Finding] = []
    unit = res.time_unit
    if isinstance(model.arrivals, InterarrivalArrivals):
        arr = f"interarrival time {D.describe(model.arrivals.distribution)} {unit}"
    else:
        arr = "Poisson arrivals with rates " + ", ".join(f"{p.rate:g}/{unit} in [{p.start:g}, {p.end:g})"
                                                       for p in model.arrivals.periods[:10])
    findings.append(_f("A-ARRIVALS", FindingClass.assumption, f"Arrivals: {arr}; horizon {model.horizon:g} {unit}."))
    for c in model.classes:
        findings.append(_f(f"A-CLASS-{c.name}", FindingClass.assumption,
                           f"Class {c.name}: share {c.share:g}, priority {c.priority}, service time "
                           f"{D.describe(c.service)} {unit} (negative samples set to 0)."))
    findings.append(_f("A-SERVERS", FindingClass.assumption,
                       f"{model.servers} server(s), {len(model.capacity_windows)} capacity window(s); service is "
                       f"non-preemptive (after a capacity drop, servers finish their current job and count as "
                       f"available until then). {res.replications} replications, seed {res.seed}, common random numbers "
                       "across scenarios."))
    for o in res.outcomes:
        for k in o.kpis:
            for stat in ("mean", "p5", "p50", "p95"):
                metrics.append(_m(f"queue.{o.scenario_id}.{k.key}.{stat}", f"{o.name}: {k.label} ({stat})",
                                  getattr(k.stats, stat), MetricBasis.simulated, k.unit,
                                  _KPI_DIR.get(k.key, Direction.neutral), o.scenario_id))
        kp = {k.key: k for k in o.kpis}
        findings.append(_f(f"C-SC-{o.scenario_id}", FindingClass.calculation,
                           f"Simulated scenario '{o.name}': mean wait median {_g(kp['mean_wait'].stats.p50)} {unit} "
                           f"(P5 {_g(kp['mean_wait'].stats.p5)}, P95 {_g(kp['mean_wait'].stats.p95)}); utilisation "
                           f"median {_pct(kp['utilisation'].stats.p50)}; jobs waiting at the horizon median "
                           f"{_g(kp['end_backlog'].stats.p50)}."))
        if (kp["end_backlog"].stats.maximum or 0) > 0:
            findings.append(_f(f"L-CENSORED-{o.scenario_id}", FindingClass.limitation,
                               f"In '{o.name}', some jobs were still waiting at the horizon (up to "
                               f"{_g(kp['end_backlog'].stats.maximum)}); their waits are censored and not in the wait "
                               "statistics, which therefore understate waiting.", Severity.medium))
    findings.append(_f("L-NOT-FORECAST", FindingClass.limitation,
                       "Simulated waits and backlogs describe the stated arrival, service and capacity assumptions; "
                       "they are not forecasts."))
    return ResultStatus.completed, f"Queue simulation, {len(res.outcomes)} scenario(s)", metrics, findings

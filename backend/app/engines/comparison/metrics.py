"""Metric-by-metric comparison of two or more result envelopes (results index ``metrics``).

Rules (never coerced):

* Metrics are matched by ``key`` only. The first side is the baseline; each other side is compared with it.
* A metric is comparable only when both sides have it, the units are equal (``None`` == ``None``) and the
  bases are compatible: equal, or both of ``measured`` / ``calculated`` (both exact values from data).
  Estimated, simulated, optimised, bound and assumed values are comparable only with the same basis.
* Numbers (``bool`` is not a number here) give an absolute difference ``value - baseline`` and a relative
  difference ``(value - baseline) / |baseline|`` only when the baseline is non-zero and finite. Text and
  booleans are compared for equality only. A number against text or a boolean is not comparable.
* A value of ``None`` is "not computable" on that side: the delta is ``not_computable``, never 0.
* ``direction`` gives better/worse; when the sides state different directions, the row is neutral.
* Equality of numbers uses ``math.isclose(rel_tol=1e-12, abs_tol=1e-12)`` (floating-point noise only).

The provenance check separates *data identity* (fingerprints of the inputs, for example file hashes) from
*run identity* (``input_fingerprint`` over inputs + parameters + seed), lists differing parameters by dotted
path, and flags differing seeds, engines, versions, statuses and quality labels.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any

from app.models.comparison import (ComparedSide, MetricComparison, MetricDelta, MetricRow, ParameterDifference,
                                   ProvenanceCheck)
from app.models.results import Direction, EvidenceRef, Finding, FindingClass, Metric, MetricBasis, Provenance, Severity

MAX_ROWS = 5000
MAX_PARAMETER_DIFFS = 200
MAX_TEXT = 200
TOLERANCE = "math.isclose(rel_tol=1e-12, abs_tol=1e-12)"
_EXACT = {MetricBasis.measured, MetricBasis.calculated}


@dataclass
class Side:
    """One compared result (a stored AnalysisResult, or metrics derived from another module's record)."""
    ref: str
    label: str
    module: str
    kind: str
    status: str
    quality: str | None
    provenance: Provenance
    metrics: list[Metric]
    evidence_kind: str = "result"
    extra: dict[str, Any] = field(default_factory=dict)


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _vtype(v: Any) -> str:
    if isinstance(v, bool):
        return "boolean"
    if _is_number(v):
        return "number"
    return "text"


def bases_compatible(a: MetricBasis, b: MetricBasis) -> bool:
    return a == b or (a in _EXACT and b in _EXACT)


def _short(v: Any) -> str:
    text = json.dumps(v, sort_keys=True, ensure_ascii=False, default=str)
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT - 1] + "…"


def compare_values(base: Metric | None, other: Metric | None, side: int, base_label: str, other_label: str,
                   direction: Direction) -> MetricDelta:
    """Compare one metric of one side with the baseline (see module docstring)."""
    def nc(reason: str) -> MetricDelta:
        return MetricDelta(side=side, verdict="not_comparable", abs_diff=None, rel_diff=None, reason=reason)

    if base is None:
        return nc(f"Missing in the baseline ({base_label}).")
    if other is None:
        return nc(f"Missing in {other_label}.")
    if (base.unit or None) != (other.unit or None):
        return nc(f"Units differ: {base.unit or 'no unit'} in the baseline, {other.unit or 'no unit'} in {other_label}. "
                  f"Values with different units are not converted.")
    if not bases_compatible(base.basis, other.basis):
        return nc(f"Bases differ: {base.basis.value} in the baseline, {other.basis.value} in {other_label}; "
                  f"a {base.basis.value} value and a {other.basis.value} value are not the same kind of quantity.")
    if base.value is None or other.value is None:
        where = " and ".join(n for n, m in ((f"the baseline", base), (other_label, other)) if m.value is None)
        return MetricDelta(side=side, verdict="not_computable", abs_diff=None, rel_diff=None,
                           reason=f"Not computable in {where}.")
    bt, ot = _vtype(base.value), _vtype(other.value)
    if bt != ot:
        return nc(f"Value types differ: {bt} in the baseline, {ot} in {other_label}.")
    if bt != "number":
        same = base.value == other.value
        return MetricDelta(side=side, verdict="same" if same else "changed", abs_diff=None, rel_diff=None,
                           reason=None if same else f"{bt.capitalize()} value changed; no numeric difference exists.")
    b, o = float(base.value), float(other.value)
    if not (math.isfinite(b) and math.isfinite(o)):
        return MetricDelta(side=side, verdict="not_computable", abs_diff=None, rel_diff=None,
                           reason="A value is not finite; the difference is not computable.")
    diff = o - b
    rel = diff / abs(b) if b != 0 else None
    rel_reason = "Relative difference not computable: the baseline is 0." if b == 0 else None
    if math.isclose(o, b, rel_tol=1e-12, abs_tol=1e-12):
        return MetricDelta(side=side, verdict="same", abs_diff=0.0, rel_diff=0.0 if b != 0 else None, reason=rel_reason)
    if direction == Direction.higher_is_better:
        verdict = "better" if diff > 0 else "worse"
    elif direction == Direction.lower_is_better:
        verdict = "better" if diff < 0 else "worse"
    else:
        verdict = "changed"
    return MetricDelta(side=side, verdict=verdict, abs_diff=diff, rel_diff=rel, reason=rel_reason)


def _flatten(obj: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(obj, dict) and obj:
        out: dict[str, Any] = {}
        for k in sorted(obj, key=str):
            out.update(_flatten(obj[k], f"{prefix}.{k}" if prefix else str(k)))
        return out
    return {prefix or "(root)": obj}


def parameter_differences(params: list[dict[str, Any]]) -> tuple[list[ParameterDifference], bool]:
    flats = [_flatten(p) if p else {} for p in params]
    paths: list[str] = sorted(set().union(*[set(f) for f in flats]))
    diffs: list[ParameterDifference] = []
    missing = object()
    for path in paths:
        vals = [f.get(path, missing) for f in flats]
        texts = [None if v is missing else json.dumps(v, sort_keys=True, default=str) for v in vals]
        if len(set(texts)) > 1:
            diffs.append(ParameterDifference(path=path[:300], values=[None if v is missing else _short(v) for v in vals]))
    return diffs[:MAX_PARAMETER_DIFFS], len(diffs) > MAX_PARAMETER_DIFFS


def _data_key(kind: str, ref: str, fingerprint: str) -> str:
    """Identity of one input's data. A table input carries the hash of its file (Statistics, Graph), so the
    table id (the part after ``file_id:`` when present) is part of its identity: two sheets of one workbook are
    different data. Duplicates (a file and its table with the same hash) collapse into one entry."""
    if kind == "table":
        table = ref.split(":", 1)[1] if ref.startswith("pfl_") and ":" in ref else ref
        return f"{fingerprint}#table={table}"
    return fingerprint


def _side_info(i: int, s: Side) -> ComparedSide:
    fps = sorted({_data_key(inp.kind, inp.ref, str(inp.fingerprint)) for inp in s.provenance.inputs if inp.fingerprint})
    tables = {k.split("#", 1)[0] for k in fps if "#table=" in k}
    fps = [k for k in fps if "#table=" in k or k not in tables]  # a file whose table is listed is implied by it
    return ComparedSide(index=i, ref=s.ref, label=s.label, module=s.module, kind=s.kind, status=s.status,
                        quality=s.quality, engine=s.provenance.engine, engine_version=s.provenance.engine_version,
                        seed=s.provenance.seed, deterministic=s.provenance.deterministic,
                        input_fingerprint=s.provenance.input_fingerprint, data_fingerprints=fps,
                        inputs_without_fingerprint=sum(1 for inp in s.provenance.inputs if not inp.fingerprint))


def compare_sides(sides: list[Side]) -> tuple[MetricComparison, list[Finding]]:
    """Compare sides 1..n with side 0. Returns the comparison and its findings."""
    if len(sides) < 2:
        raise ValueError("At least two sides are needed")
    infos = [_side_info(i, s) for i, s in enumerate(sides)]
    labels = [s.label for s in sides]
    maps: list[dict[str, Metric]] = []
    duplicates: list[tuple[int, str]] = []
    order: list[str] = []
    seen: set[str] = set()
    for i, s in enumerate(sides):
        m: dict[str, Metric] = {}
        for metric in s.metrics:
            if metric.key in m:
                duplicates.append((i, metric.key))
                continue
            m[metric.key] = metric
            if metric.key not in seen:
                seen.add(metric.key)
                order.append(metric.key)
        maps.append(m)

    rows: list[MetricRow] = []
    counts = {v: 0 for v in ("better", "worse", "same", "changed", "not_comparable", "not_computable")}
    reasons: dict[str, str] = {}
    simulated = False
    for key in order[:MAX_ROWS]:
        ms = [mp.get(key) for mp in maps]
        first = next(m for m in ms if m is not None)
        base = ms[0]
        dirs = {m.direction for m in ms if m is not None}
        direction = next(iter(dirs)) if len(dirs) == 1 else Direction.neutral
        if any(m is not None and m.basis == MetricBasis.simulated for m in ms):
            simulated = True
        deltas = []
        for i in range(1, len(sides)):
            d = compare_values(base, ms[i], i, labels[0], labels[i], direction)
            if len(dirs) > 1 and d.verdict in ("better", "worse", "changed"):
                d = d.model_copy(update={"verdict": "changed",
                                         "reason": "The sides state different directions for this metric; "
                                                   "no better/worse is given."})
            counts[d.verdict] += 1
            if d.verdict in ("not_comparable", "not_computable") and key not in reasons and d.reason:
                reasons[key] = d.reason
            deltas.append(d)
        ref = base or first
        rows.append(MetricRow(key=key, label=ref.label, unit=ref.unit, basis=base.basis if base else None,
                              direction=direction, group=ref.group,
                              values=[m.value if m is not None else None for m in ms],
                              present=[m is not None for m in ms], units=[m.unit if m else None for m in ms],
                              bases=[m.basis if m else None for m in ms], deltas=deltas))
    counts["metrics"] = len(rows)

    prov = [s.provenance for s in sides]
    unknown_data = any(inf.inputs_without_fingerprint > 0 or not inf.data_fingerprints for inf in infos)
    data_identical = None if unknown_data else len({tuple(inf.data_fingerprints) for inf in infos}) == 1
    pdiffs, ptrunc = parameter_differences([p.parameters for p in prov])
    seeds = [p.seed for p in prov]
    check = ProvenanceCheck(
        data_identical=data_identical,
        runs_identical=len({p.input_fingerprint for p in prov}) == 1,
        modules_differ=len({s.module for s in sides}) > 1, kinds_differ=len({s.kind for s in sides}) > 1,
        engines_differ=len({p.engine for p in prov}) > 1,
        engine_versions_differ=len({(p.engine, p.engine_version) for p in prov}) > len({p.engine for p in prov}),
        parameter_differences=pdiffs, parameter_differences_truncated=ptrunc, seeds=seeds,
        seeds_differ=len(set(seeds)) > 1, simulated_metrics=simulated,
        non_deterministic_sides=[i for i, p in enumerate(prov) if not p.deterministic],
        statuses_differ=len({s.status for s in sides}) > 1, qualities_differ=len({s.quality for s in sides}) > 1)
    comparison = MetricComparison(sides=infos, rows=rows, rows_truncated=len(order) > MAX_ROWS, counts=counts,
                                  provenance=check, tolerance=TOLERANCE)
    return comparison, _findings(sides, comparison, reasons, duplicates, len(order))


def _ev(sides: list[Side], idx: list[int] | None = None) -> list[EvidenceRef]:
    use = range(len(sides)) if idx is None else idx
    return [EvidenceRef(kind=sides[i].evidence_kind, ref=sides[i].ref[:500], detail=sides[i].label[:2000]) for i in use]


def _findings(sides: list[Side], c: MetricComparison, reasons: dict[str, str], duplicates: list[tuple[int, str]],
              total_keys: int) -> list[Finding]:
    p = c.provenance
    out: list[Finding] = []
    add = out.append
    if p.data_identical is True:
        add(Finding(id="CMP-data-identical", finding_class=FindingClass.fact, evidence=_ev(sides),
                    statement="All sides were computed from input data with identical fingerprints."))
    elif p.data_identical is False:
        add(Finding(id="CMP-data-different", finding_class=FindingClass.fact, severity=Severity.medium,
                    evidence=_ev(sides),
                    statement="The sides were computed from different input data (the input fingerprints differ). "
                              "Differences can come from the data, not only from the method."))
    else:
        add(Finding(id="CMP-data-unknown", finding_class=FindingClass.limitation, severity=Severity.low,
                    evidence=_ev(sides),
                    statement="Whether the input data are identical is unknown: at least one input carries no "
                              "fingerprint."))
    if p.runs_identical:
        add(Finding(id="CMP-runs-identical", finding_class=FindingClass.fact, evidence=_ev(sides),
                    statement="All sides have the same input fingerprint (inputs, parameters and seed). For a "
                              "deterministic engine of the same version, any difference indicates a change in the "
                              "engine or non-determinism."))
    if p.modules_differ or p.kinds_differ:
        kinds = ", ".join(sorted({f"{s.module}/{s.kind}" for s in sides}))
        add(Finding(id="CMP-kinds-differ", finding_class=FindingClass.limitation, severity=Severity.medium,
                    evidence=_ev(sides),
                    statement=f"The sides are different kinds of analysis ({kinds}); only metrics with the same key "
                              f"are compared."))
    if p.engines_differ or p.engine_versions_differ:
        engines = ", ".join(f"{i.engine} {i.engine_version}" for i in c.sides)
        add(Finding(id="CMP-engines-differ", finding_class=FindingClass.fact, severity=Severity.low,
                    evidence=_ev(sides), statement=f"Engines or engine versions differ between the sides ({engines})."))
    if p.parameter_differences:
        names = ", ".join(d.path for d in p.parameter_differences[:10])
        more = len(p.parameter_differences) - 10
        add(Finding(id="CMP-parameters-differ", finding_class=FindingClass.fact, severity=Severity.low,
                    evidence=_ev(sides),
                    statement=f"{len(p.parameter_differences)}{'+' if p.parameter_differences_truncated else ''} "
                              f"parameter(s) differ: {names}{f' and {more} more' if more > 0 else ''}."))
    if p.seeds_differ:
        seeds = ", ".join("none" if s is None else str(s) for s in p.seeds)
        if p.simulated_metrics:
            add(Finding(id="CMP-seeds-differ", finding_class=FindingClass.limitation, severity=Severity.medium,
                        evidence=_ev(sides),
                        statement=f"Random seeds differ ({seeds}) and simulated metrics are compared: part of each "
                                  f"difference can be sampling variation, not a real change."))
        else:
            add(Finding(id="CMP-seeds-differ", finding_class=FindingClass.fact, severity=Severity.low,
                        evidence=_ev(sides), statement=f"Random seeds differ between the sides ({seeds})."))
    if p.non_deterministic_sides:
        idx = p.non_deterministic_sides
        add(Finding(id="CMP-non-deterministic", finding_class=FindingClass.limitation, severity=Severity.medium,
                    evidence=_ev(sides, idx),
                    statement=f"{', '.join(sides[i].label for i in idx)} {'is' if len(idx) == 1 else 'are'} not "
                              f"deterministic: a rerun with the same inputs may give different values."))
    bad = [i for i, s in enumerate(sides) if s.status not in ("completed", "optimal", "feasible")]
    if bad:
        add(Finding(id="CMP-status", finding_class=FindingClass.limitation, severity=Severity.medium,
                    evidence=_ev(sides, bad),
                    statement="Not every side completed: " + "; ".join(f"{sides[i].label} is {sides[i].status}"
                                                                      for i in bad) + "."))
    if p.qualities_differ:
        q = ", ".join(f"{s.label}: {s.quality or 'not stated'}" for s in sides)
        add(Finding(id="CMP-quality-differ", finding_class=FindingClass.limitation, severity=Severity.low,
                    evidence=_ev(sides), statement=f"The sides have different quality labels ({q}); their values "
                                                   f"are not equally reliable."))
    k = c.counts
    add(Finding(id="CMP-counts", finding_class=FindingClass.calculation, evidence=_ev(sides),
                statement=f"{k['metrics']} metric(s) across {len(sides)} sides: {k['better']} better, {k['worse']} "
                          f"worse, {k['same']} the same, {k['changed']} changed without a stated direction, "
                          f"{k['not_comparable']} not comparable, {k['not_computable']} not computable "
                          f"(compared with the baseline {sides[0].label})."))
    for verdict in ("better", "worse"):
        keys = [r.key for r in c.rows if any(d.verdict == verdict for d in r.deltas)]
        if keys:
            add(Finding(id=f"CMP-{verdict}", finding_class=FindingClass.calculation,
                        severity=Severity.low if verdict == "worse" else Severity.info, evidence=_ev(sides),
                        statement=f"{verdict.capitalize()} than the baseline on {len(keys)} metric(s): "
                                  f"{', '.join(keys[:10])}{' and more' if len(keys) > 10 else ''}."))
    if reasons:
        listed = "; ".join(f"{key}: {r}" for key, r in list(reasons.items())[:8])
        add(Finding(id="CMP-not-comparable", finding_class=FindingClass.limitation, severity=Severity.low,
                    evidence=_ev(sides),
                    statement=f"{len(reasons)} metric(s) could not be compared on at least one side. {listed}"[:4000]))
    if duplicates:
        add(Finding(id="CMP-duplicate-keys", finding_class=FindingClass.limitation, severity=Severity.low,
                    evidence=_ev(sides, sorted({i for i, _ in duplicates})),
                    statement=f"{len(duplicates)} repeated metric key(s) within one side; only the first occurrence "
                              f"was compared ({', '.join(k for _, k in duplicates[:5])})."[:4000]))
    if total_keys > MAX_ROWS:
        add(Finding(id="CMP-rows-truncated", finding_class=FindingClass.limitation, severity=Severity.low,
                    evidence=_ev(sides),
                    statement=f"{total_keys} metric keys exist; only the first {MAX_ROWS} were compared."))
    return out

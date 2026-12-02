"""Metric-by-metric result comparison: comparability rules, differences, verdicts and provenance flags."""

from __future__ import annotations

import pytest

from app.engines.comparison import Side, bases_compatible, compare_sides, compare_values, parameter_differences
from app.models.results import Direction, InputRef, Metric, MetricBasis, Provenance
from app.storage.results_store import fingerprint_inputs


def prov(fp: str = "a" * 64, params: dict | None = None, seed: int | None = None, engine: str = "statistics",
         version: str = "1.0", deterministic: bool = True, with_fp: bool = True) -> Provenance:
    inputs = [InputRef(kind="file", ref="pfl_1", fingerprint=fp if with_fp else None)]
    params = params or {}
    return Provenance(inputs=inputs, parameters=params, seed=seed, engine=engine, engine_version=version,
                      deterministic=deterministic,
                      input_fingerprint=fingerprint_inputs([i.model_dump(mode="json") for i in inputs], params, seed))


def m(key: str, value, unit: str | None = None, basis: MetricBasis = MetricBasis.calculated,
      direction: Direction = Direction.neutral) -> Metric:
    return Metric(key=key, label=key, value=value, unit=unit, basis=basis, direction=direction)


def side(ref: str, metrics: list[Metric], p: Provenance | None = None, status: str = "completed",
         quality: str | None = "deterministic", module: str = "statistics", kind: str = "descriptive") -> Side:
    return Side(ref=ref, label=ref, module=module, kind=kind, status=status, quality=quality,
                provenance=p or prov(), metrics=metrics)


def delta(base: Metric | None, other: Metric | None, direction: Direction = Direction.neutral):
    return compare_values(base, other, 1, "A", "B", direction)


def test_absolute_and_relative_difference_exact():
    d = delta(m("x", 40.0), m("x", 50.0))
    assert d.verdict == "changed" and d.abs_diff == 10.0 and d.rel_diff == 0.25


def test_relative_uses_absolute_baseline():
    d = delta(m("x", -4), m("x", -2))
    assert d.abs_diff == 2 and d.rel_diff == 0.5


def test_zero_baseline_has_no_relative_difference():
    d = delta(m("x", 0), m("x", 3))
    assert d.abs_diff == 3 and d.rel_diff is None and "baseline is 0" in d.reason


@pytest.mark.parametrize("direction,new,verdict", [
    (Direction.higher_is_better, 12, "better"), (Direction.higher_is_better, 8, "worse"),
    (Direction.lower_is_better, 8, "better"), (Direction.lower_is_better, 12, "worse"),
    (Direction.neutral, 12, "changed"), (Direction.lower_is_better, 10, "same")])
def test_direction_verdicts(direction, new, verdict):
    assert delta(m("x", 10, direction=direction), m("x", new, direction=direction), direction).verdict == verdict


def test_unit_mismatch_is_not_comparable_and_not_converted():
    d = delta(m("x", 60, unit="min"), m("x", 1, unit="h"))
    assert d.verdict == "not_comparable" and d.abs_diff is None and "Units differ" in d.reason


def test_basis_rules():
    assert bases_compatible(MetricBasis.measured, MetricBasis.calculated)
    assert not bases_compatible(MetricBasis.estimated, MetricBasis.calculated)
    assert not bases_compatible(MetricBasis.simulated, MetricBasis.optimised)
    d = delta(m("x", 1, basis=MetricBasis.simulated), m("x", 2, basis=MetricBasis.measured))
    assert d.verdict == "not_comparable" and "Bases differ" in d.reason


def test_none_is_not_computable_never_zero():
    d = delta(m("x", None), m("x", 5))
    assert d.verdict == "not_computable" and d.abs_diff is None and d.rel_diff is None


def test_missing_metric_is_not_comparable():
    assert delta(m("x", 1), None).verdict == "not_comparable"
    assert "Missing in the baseline" in delta(None, m("x", 1)).reason


def test_bool_is_not_a_number():
    d = delta(m("x", True), m("x", 1))
    assert d.verdict == "not_comparable" and "Value types differ" in d.reason
    assert delta(m("x", True), m("x", False)).verdict == "changed"
    assert delta(m("x", "ok"), m("x", "ok")).verdict == "same"


def test_non_finite_is_not_computable():
    assert delta(m("x", float("inf")), m("x", 1.0)).verdict == "not_computable"


def test_parameter_differences_dotted_paths():
    diffs, trunc = parameter_differences([{"a": 1, "o": {"c": 0.95, "k": [1]}}, {"a": 1, "o": {"c": 0.99}}])
    assert not trunc
    assert [(d.path, d.values) for d in diffs] == [("o.c", ["0.95", "0.99"]), ("o.k", ["[1]", None])]


def test_compare_sides_identical_data_different_parameters():
    a = side("A", [m("h.mean", 30.0), m("h.n", 8, basis=MetricBasis.measured)], prov(params={"conf": 0.95}))
    b = side("B", [m("h.mean", 30.0), m("h.n", 8, basis=MetricBasis.measured), m("h.extra", 1)],
             prov(params={"conf": 0.99}))
    c, findings = compare_sides([a, b])
    assert c.provenance.data_identical is True
    assert c.provenance.runs_identical is False
    assert [d.path for d in c.provenance.parameter_differences] == ["conf"]
    assert c.counts["same"] == 2 and c.counts["not_comparable"] == 1 and c.counts["metrics"] == 3
    ids = {f.id: f for f in findings}
    assert "CMP-data-identical" in ids and "CMP-parameters-differ" in ids
    assert ids["CMP-parameters-differ"].finding_class == "fact"
    assert ids["CMP-not-comparable"].finding_class == "limitation"
    assert ids["CMP-counts"].finding_class == "calculation"


def test_compare_sides_different_data_engine_version_and_status():
    a = side("A", [m("x", 1)], prov(fp="a" * 64))
    b = side("B", [m("x", 2)], prov(fp="b" * 64, version="2.0"), status="partial")
    c, findings = compare_sides([a, b])
    ids = {f.id for f in findings}
    assert c.provenance.data_identical is False and c.provenance.engine_versions_differ
    assert {"CMP-data-different", "CMP-engines-differ", "CMP-status"} <= ids


def test_unknown_data_identity_when_fingerprint_missing():
    c, findings = compare_sides([side("A", [m("x", 1)], prov(with_fp=False)), side("B", [m("x", 1)])])
    assert c.provenance.data_identical is None
    assert any(f.id == "CMP-data-unknown" and f.finding_class == "limitation" for f in findings)


def test_seed_difference_for_simulated_metrics_is_a_limitation():
    s = MetricBasis.simulated
    c, findings = compare_sides([side("A", [m("y", 1.0, basis=s)], prov(seed=1)),
                                 side("B", [m("y", 1.5, basis=s)], prov(seed=2, deterministic=False))])
    f = {x.id: x for x in findings}
    assert c.provenance.seeds_differ and c.provenance.simulated_metrics
    assert f["CMP-seeds-differ"].finding_class == "limitation"
    assert f["CMP-non-deterministic"].finding_class == "limitation"


def test_seed_difference_without_simulated_metrics_is_a_fact():
    _, findings = compare_sides([side("A", [m("y", 1)], prov(seed=1)), side("B", [m("y", 1)], prov(seed=2))])
    assert next(f for f in findings if f.id == "CMP-seeds-differ").finding_class == "fact"


def test_identical_runs_and_three_sides():
    c, findings = compare_sides([side("A", [m("x", 10, direction=Direction.higher_is_better)]),
                                 side("B", [m("x", 11, direction=Direction.higher_is_better)]),
                                 side("C", [m("x", 9, direction=Direction.higher_is_better)])])
    assert c.provenance.runs_identical
    assert [d.verdict for d in c.rows[0].deltas] == ["better", "worse"]
    assert any(f.id == "CMP-runs-identical" for f in findings)


def test_conflicting_directions_give_no_verdict():
    c, _ = compare_sides([side("A", [m("x", 1, direction=Direction.higher_is_better)]),
                          side("B", [m("x", 2, direction=Direction.lower_is_better)])])
    assert c.rows[0].direction == "neutral" and c.rows[0].deltas[0].verdict == "changed"


def test_duplicate_keys_use_first_occurrence():
    c, findings = compare_sides([side("A", [m("x", 1), m("x", 99)]), side("B", [m("x", 1)])])
    assert c.rows[0].values == [1, 1]
    assert any(f.id == "CMP-duplicate-keys" for f in findings)


def test_deterministic_output():
    sides = [side("A", [m("x", 1.5), m("y", None)]), side("B", [m("x", 2.5), m("y", 3)])]
    assert compare_sides(sides)[0].model_dump() == compare_sides(sides)[0].model_dump()


def _tprov(inputs: list[InputRef]) -> Provenance:
    return Provenance(inputs=inputs, parameters={}, seed=None, engine="statistics", engine_version="1.0",
                      deterministic=True,
                      input_fingerprint=fingerprint_inputs([i.model_dump(mode="json") for i in inputs], {}, None))


def test_two_sheets_of_one_workbook_are_different_data():
    sha = "e" * 64
    a = _tprov([InputRef(kind="file", ref="pfl_1", fingerprint=sha), InputRef(kind="table", ref="pfl_1:A", fingerprint=sha)])
    b = _tprov([InputRef(kind="file", ref="pfl_1", fingerprint=sha), InputRef(kind="table", ref="pfl_1:B", fingerprint=sha)])
    c, _ = compare_sides([side("A", [m("x", 1)], a), side("B", [m("x", 1)], b)])
    assert c.provenance.data_identical is False


def test_file_plus_table_duplicate_hashes_are_the_same_data():
    sha = "e" * 64
    stats = _tprov([InputRef(kind="file", ref="pfl_1", fingerprint=sha), InputRef(kind="table", ref="pfl_1:A", fingerprint=sha)])
    graph = _tprov([InputRef(kind="file", ref="pfl_1", fingerprint=sha), InputRef(kind="table", ref="A", fingerprint=sha)])
    c, _ = compare_sides([side("A", [m("x", 1)], stats), side("B", [m("x", 1)], graph)])
    assert c.provenance.data_identical is True
    assert c.sides[0].data_fingerprints == [f"{sha}#table=A"]

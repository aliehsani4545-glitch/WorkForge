"""result_metric_check and optimization_scenario: statuses follow stored values and measured solves only."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.engines.cross_validation import verify
from app.engines.cross_validation.providers import OptimizationModelRef, ResultRef
from app.engines.optimization.model import fingerprint_model
from app.engines.optimization.scenario import apply_changes
from app.core.errors import ValidationFailed
from app.models.optimization import OptimizationChange, OptimizationModel
from app.models.results import AnalysisResult, Metric, MetricBasis, Provenance
from app.models.reviews import VerificationStatus as S

from .fakes import FakeContext, make_finding

RID = "RES-20260101-0123456789ab"


def _result() -> AnalysisResult:
    prov = Provenance(inputs=[], parameters={}, seed=None, engine="statistics", engine_version="1.0",
                      deterministic=True, input_fingerprint="a" * 64)
    return AnalysisResult(
        id=RID, project_id="prj_x", created_at=datetime(2026, 1, 1, tzinfo=timezone.utc), module="statistics",
        kind="descriptive", title="Hours", status="completed", provenance=prov,
        metrics=[Metric(key="hours.mean", label="Mean hours", value=37.5, unit="h", basis=MetricBasis.calculated),
                 Metric(key="hours.cv", label="CV", value=None, basis=MetricBasis.calculated, note="one value")])


def check(ctx: FakeContext, **params):
    f = make_finding(category="result_metric", suggested_method="result_metric_check",
                     suggested_parameters={"result_id": RID, **params})
    return verify(f, ctx)


@pytest.fixture
def rctx() -> FakeContext:
    c = FakeContext()
    c.results[RID] = ResultRef(result=_result())
    return c


def test_metric_check_confirms_and_contradicts_within_tolerance(rctx):
    assert check(rctx, metric_key="hours.mean", expected=37.5).status == S.CONFIRMED
    assert check(rctx, metric_key="hours.mean", expected=38, absolute_tolerance=0.6).status == S.CONFIRMED
    out = check(rctx, metric_key="hours.mean", expected=40)
    assert out.status == S.CONTRADICTED and out.calculation_details["difference"] == -2.5
    assert check(rctx, metric_key="hours.mean", expected=40, comparison="le").status == S.CONFIRMED
    assert check(rctx, metric_key="hours.mean", expected=37.5, comparison="gt").status == S.CONTRADICTED


def test_metric_check_never_treats_unknown_as_zero_or_mixes_units(rctx):
    out = check(rctx, metric_key="hours.cv", expected=0)
    assert out.status == S.NOT_VERIFIABLE and "not treated as 0" in out.status_reason
    out = check(rctx, metric_key="hours.mean", expected=2250, unit="min")
    assert out.status == S.NOT_VERIFIABLE and "unit" in out.status_reason
    assert check(rctx, metric_key="nope", expected=1).status == S.NOT_VERIFIABLE
    assert check(FakeContext(), metric_key="hours.mean", expected=1).status == S.NOT_VERIFIABLE


def test_metric_check_says_when_inputs_changed(rctx):
    rctx.results[RID] = ResultRef(result=_result(), changed_inputs=["pfl_0000000000000001"])
    out = check(rctx, metric_key="hours.mean", expected=37.5)
    assert out.status == S.CONFIRMED
    assert any("earlier data" in lim for lim in out.limitations)


# ---------------------------------------------------------------- optimization
MODEL = OptimizationModel.model_validate({
    "name": "Mix", "variables": [{"name": "x", "kind": "integer", "lower": 0, "upper": 10},
                                 {"name": "y", "kind": "integer", "lower": 0, "upper": 10}],
    "constraints": [{"name": "cap", "terms": [{"var": "x", "coef": 1}, {"var": "y", "coef": 1}], "sense": "le",
                     "rhs": 4},
                    {"name": "min_y", "terms": [{"var": "y", "coef": 1}], "sense": "ge", "rhs": 1}],
    "objectives": [{"name": "profit", "sense": "maximize", "terms": [{"var": "x", "coef": 3}, {"var": "y", "coef": 2}]}],
})
MID = "opm_0123456789abcdef"
FP = fingerprint_model(MODEL)


@pytest.fixture
def octx() -> FakeContext:
    c = FakeContext()
    c.optimization_models[MID] = OptimizationModelRef(model_id=MID, name="Mix", version=2, model=MODEL, fingerprint=FP)
    return c


def scen(ctx: FakeContext, **params):
    base = {"model_id": MID, "model_fingerprint": FP, "time_limit_seconds": 5}
    base.update(params)
    f = make_finding(category="optimization_scenario", finding_type="recommendation",
                     suggested_method="optimization_scenario", suggested_parameters=base)
    return verify(f, ctx)


def test_apply_changes_edits_a_copy_and_refuses_unknown_names():
    edited, notes = apply_changes(MODEL, [OptimizationChange(kind="set_rhs", constraint="cap", value=6),
                                          OptimizationChange(kind="set_objective_coef", objective="profit", var="y",
                                                             value=5)])
    assert next(c for c in edited.constraints if c.name == "cap").rhs == 6
    assert next(c for c in MODEL.constraints if c.name == "cap").rhs == 4  # original untouched
    assert len(notes) == 2 and "4 -> 6" in notes[0]
    with pytest.raises(ValidationFailed):
        apply_changes(MODEL, [OptimizationChange(kind="remove_constraint", constraint="nope")])
    with pytest.raises(ValidationFailed):  # x in [5, 3] has no value: refused by the model's own check
        apply_changes(MODEL, [OptimizationChange(kind="set_lower_bound", variable="x", value=5),
                              OptimizationChange(kind="set_upper_bound", variable="x", value=3)])


def test_better_claim_confirmed_against_a_proven_optimum(octx):
    out = scen(octx, claim="better", changes=[{"kind": "set_rhs", "constraint": "cap", "value": 6}])
    assert out.status == S.CONFIRMED, out.status_reason
    assert out.calculation_details["baseline"]["objective"] == 11  # x=3, y=1
    assert out.calculation_details["scenario"]["objective"] == 17  # x=5, y=1
    assert out.calculation_details["scenario"]["feasibility_verified"] is True


def test_not_better_is_contradicted_only_when_proven(octx):
    out = scen(octx, claim="better", changes=[{"kind": "set_rhs", "constraint": "cap", "value": 3}])
    assert out.status == S.CONTRADICTED and "proven optimal" in out.status_reason


def test_feasible_claim_and_proven_infeasibility(octx):
    assert scen(octx, changes=[{"kind": "remove_constraint", "constraint": "min_y"}]).status == S.CONFIRMED
    out = scen(octx, changes=[{"kind": "set_rhs", "constraint": "min_y", "value": 20}])
    assert out.status == S.CONTRADICTED and "no feasible solution" in out.status_reason


@pytest.mark.parametrize("params, needle", [
    ({"model_fingerprint": "b" * 64, "changes": [{"kind": "set_rhs", "constraint": "cap", "value": 6}]}, "changed"),
    ({"changes": [{"kind": "set_rhs", "constraint": "nope", "value": 6}]}, "do not fit"),
    ({"changes": [{"kind": "set_rhs", "constraint": "cap"}]}, "not valid"),
    ({"model_id": "opm_ffffffffffffffff", "changes": [{"kind": "remove_constraint", "constraint": "cap"}]},
     "does not exist"),
])
def test_proposals_that_cannot_be_tested_are_not_verifiable(octx, params, needle):
    out = scen(octx, **params)
    assert out.status == S.NOT_VERIFIABLE and needle in out.status_reason, out.status_reason

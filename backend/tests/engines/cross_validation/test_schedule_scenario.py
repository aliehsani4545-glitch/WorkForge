"""schedule_scenario: a reviewer-proposed scenario is solved and validated; statuses follow measured results."""

from __future__ import annotations

import json

import pytest

from app.engines.cross_validation import verify
from app.engines.cross_validation.providers import ScheduleModelRef
from app.engines.scheduling.examples import example_problem
from app.models.reviews import VerificationStatus as S
from app.storage.schedule_store import fingerprint

from .fakes import FakeContext, make_finding

PROBLEM = example_problem()
FP = fingerprint(PROBLEM)
NIGHT = [e.id for e in PROBLEM.employees if "night" in e.qualifications]


@pytest.fixture
def ctx() -> FakeContext:
    c = FakeContext()
    c.schedules["scm_1"] = ScheduleModelRef(model_id="scm_1", name="Ward", version=3, problem=PROBLEM, fingerprint=FP)
    return c


def run(ctx: FakeContext, **params):
    base = {"model_id": "scm_1", "problem_fingerprint": FP, "time_limit_seconds": 2}
    base.update(params)
    f = make_finding(category="scheduling_recommendation", finding_type="recommendation",
                     suggested_method="schedule_scenario", suggested_parameters=base)
    return verify(f, ctx)


def no_names(out) -> None:
    text = json.dumps(out.model_dump(mode="json"), ensure_ascii=False)
    assert "Employee " not in text, "employee names must not reach the verification record"


def test_feasible_proposal_is_confirmed_with_measured_evidence(ctx):
    out = run(ctx, changes=[{"kind": "set_fte", "employee_id": "E04", "fte": 1.0}])
    assert out.status == S.CONFIRMED, out.status_reason
    d = out.calculation_details
    assert d["scenario"]["valid_schedule"] and d["scenario"]["hard_violations"] == 0
    assert d["baseline"]["valid_schedule"]
    assert d["solver"] == {"time_limit_seconds": 2, "random_seed": 0, "workers": 1}
    assert out.data_references == [{"schedule_model_id": "scm_1", "model_version": 3, "problem_fingerprint": FP}]
    assert out.method_id == "schedule_scenario" and out.criteria and out.evidence
    no_names(out)


def test_provably_infeasible_proposal_is_contradicted(ctx):
    # Night needs 2 qualified people every day; removing all but one night-qualified person is impossible.
    out = run(ctx, changes=[{"kind": "remove_employee", "employee_id": e} for e in NIGHT[1:]])
    assert out.status == S.CONTRADICTED, out.status_reason
    assert out.calculation_details["scenario"]["status"] == "infeasible"
    conflicts = next(e for e in out.evidence if e.description == "Conflicts").values
    assert conflicts
    no_names(out)


def test_added_person_name_is_scrubbed(ctx):
    new = {"id": "N01", "name": "Kim Reviewer", "team": "A", "fte": 1.0, "qualifications": ["night"]}
    out = run(ctx, changes=[{"kind": "add_employee", "employee": new}], claim="fairer")
    assert out.status in (S.CONFIRMED, S.PARTIALLY_CONFIRMED, S.CONTRADICTED)
    text = json.dumps({k: v for k, v in out.model_dump(mode="json").items() if k != "parameters"})
    assert "Kim Reviewer" not in text
    b, s = out.calculation_details["baseline"], out.calculation_details["scenario"]
    if out.status == S.CONFIRMED:
        assert s["max_abs_deviation"] < b["max_abs_deviation"]
    else:
        assert s["max_abs_deviation"] >= b["max_abs_deviation"]
    if out.status == S.CONTRADICTED:
        assert b["optimisation_quality"] == s["optimisation_quality"] == "proven_optimal"


@pytest.mark.parametrize("params, needle", [
    ({"changes": [{"kind": "set_fte", "employee_id": "E99", "fte": 0.5}]}, "E99"),
    ({"changes": [{"kind": "demand_delta", "shift_id": "X", "delta": 1}]}, "'X'"),
    ({"changes": [{"kind": "add_employee", "employee": {"id": "E01", "name": "x"}}]}, "already exists"),
    ({"changes": [{"kind": "teleport", "employee_id": "E01"}]}, "not valid scenario changes"),
    ({"changes": [{"kind": "set_fte", "employee_id": "E01", "fte": 0.5}], "problem_fingerprint": "0" * 64},
     "changed after the package"),
    ({"model_id": "scm_missing", "changes": [{"kind": "set_fte", "employee_id": "E01", "fte": 0.5}]},
     "does not exist"),
])
def test_proposals_that_cannot_be_tested_are_not_verifiable(ctx, params, needle):
    out = run(ctx, **params)
    assert out.status == S.NOT_VERIFIABLE
    assert needle in out.status_reason, out.status_reason
    assert out.additional_requirements


def test_missing_required_parameter_is_reported(ctx):
    f = make_finding(suggested_method="schedule_scenario", suggested_parameters={"model_id": "scm_1"})
    out = verify(f, ctx)
    assert out.status == S.NOT_VERIFIABLE and "changes" in out.status_reason

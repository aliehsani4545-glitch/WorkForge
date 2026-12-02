"""Staffing simulation on a solved schedule: exact deterministic cases, greedy replacement, common random
numbers, the absence chain and reproducibility."""

from __future__ import annotations

import pytest

from app.core.errors import ValidationFailed
from app.engines.simulation import run_staffing
from app.engines.simulation.staffing import chain_parameters
from app.engines.simulation.summary import staffing_envelope
from app.models.scheduling import Assignment, SchedulingProblem
from app.models.simulation import StaffingModel, StaffingScenario


def problem() -> SchedulingProblem:
    return SchedulingProblem.model_validate({
        "name": "Tiny", "start_date": "2027-01-04", "days": 5,
        "shifts": [{"id": "D", "name": "Day", "start": "07:00", "end": "15:00"}],
        "employees": [{"id": f"E{i}", "name": f"P{i}"} for i in range(4)],
        "demand": [{"shift_id": "D", "min_staff": 2, "max_staff": 3}],
    })


def schedule() -> list[Assignment]:
    out = [Assignment(employee_id=e, day=d, shift_id="D") for e in ("E0", "E1") for d in range(5)]
    return out + [Assignment(employee_id="E2", day=0, shift_id="D")]


def run(scenarios: list[dict], replacement: str = "none", runs: int = 200, seed: int = 1):
    model = StaffingModel.model_validate({"run_id": "srn_" + "0" * 16, "scenarios": scenarios,
                                          "replacement": replacement, "runs": runs, "seed": seed})
    return run_staffing(model, problem(), schedule(), run_id=model.run_id, problem_fingerprint="f" * 64)


def test_unavailable_person_exact_with_and_without_replacement():
    sc = [{"id": "lost", "name": "E0 unavailable", "absence_rate": 0, "unavailable": [
        {"employee_id": "E0", "from_day": 0, "to_day": 4}]}]
    res = run(sc)
    o = res.outcomes[0]
    # day 0 keeps E1 and E2 (2 of 2); days 1-4 keep only E1 -> 4 uncovered slots in every run
    assert res.baseline_shortfall_slots == 0 and res.required_slots == 10 and res.scheduled_assignments == 11
    assert o.deterministic_uncovered == 4
    assert o.uncovered_slots.mean == 4 and o.uncovered_slots.p95 == 4 and o.share_runs_with_shortfall == 1.0
    assert [d.mean_uncovered for d in o.by_day] == [0, 1, 1, 1, 1]
    assert o.absences.mean == 0 and o.validated_samples == 0
    repaired = run(sc, "reassign_idle").outcomes[0]
    assert repaired.deterministic_uncovered == 0 and repaired.uncovered_slots.maximum == 0
    assert repaired.replacements.mean == 4
    assert repaired.validated_samples == 20 and repaired.validator_rule_violations == 0


def test_demand_increase_is_ceiled():
    sc = [{"id": "busy", "name": "Demand +50 %", "absence_rate": 0, "demand_change_percent": 50}]
    o = run(sc).outcomes[0]
    assert o.deterministic_uncovered == 4  # ceil(2 x 1.5) = 3 per day; day 0 has 3, days 1-4 have 2
    assert o.by_day[1].required == 3
    assert run(sc, "reassign_idle").outcomes[0].deterministic_uncovered == 0


def test_common_random_numbers_and_reproducibility():
    scs = [{"id": "low", "name": "10 %", "absence_rate": 0.1}, {"id": "high", "name": "30 %", "absence_rate": 0.3}]
    a = run(scs, runs=400)
    assert a.model_dump() == run(scs, runs=400).model_dump()
    assert a.model_dump() != run(scs, runs=400, seed=2).model_dump()
    low, high = a.outcomes
    # independent days with U < rate: the high-rate absences are a superset in every run
    assert high.uncovered_slots.mean > low.uncovered_slots.mean
    assert high.share_runs_with_shortfall >= low.share_runs_with_shortfall
    # 11 scheduled person-days x rate
    assert low.absences.mean == pytest.approx(1.1, rel=0.15)
    assert high.absences.mean == pytest.approx(3.3, rel=0.1)
    assert sum(high.histogram.counts) == 400


def test_absence_spells_keep_the_long_run_rate():
    sc = StaffingScenario(id="spell", name="Spells", absence_rate=0.2, mean_absence_days=3)
    p_s, p_c = chain_parameters(sc)
    assert p_c == pytest.approx(2 / 3) and p_s == pytest.approx(0.2 / (3 * 0.8))
    o = run([sc.model_dump()], runs=3000).outcomes[0]
    assert o.absences.mean == pytest.approx(2.2, rel=0.08)
    with pytest.raises(ValidationFailed) as e:
        chain_parameters(StaffingScenario(id="x", name="x", absence_rate=0.9, mean_absence_days=2))
    assert e.value.code == "invalid_absence_model"


def test_validation_and_envelope():
    with pytest.raises(ValidationFailed) as e:
        run([{"id": "x", "name": "x", "unavailable": [{"employee_id": "NOPE", "from_day": 0, "to_day": 1}]}])
    assert e.value.code == "unknown_reference"
    res = run([{"id": "base", "name": "Baseline", "absence_rate": 0.1}], "reassign_idle", runs=50)
    status, _t, metrics, findings = staffing_envelope(res)
    keys = {m.key for m in metrics}
    assert {"staffing.base.uncovered_slots.p95", "staffing.base.share_runs_with_shortfall",
            "staffing.base.deterministic_uncovered"} <= keys
    assert any(f.id == "C-VAL-base" for f in findings)

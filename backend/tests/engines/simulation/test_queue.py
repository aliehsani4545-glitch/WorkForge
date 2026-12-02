"""Discrete-event queue simulation: hand-computable cases, M/M/1 sanity, capacity windows, priorities,
scenarios and reproducibility."""

from __future__ import annotations

import numpy as np
import pytest

from app.core.errors import ValidationFailed
from app.engines.simulation import run_queue
from app.engines.simulation.queue import capacity_profile, simulate_once
from app.engines.simulation.summary import queue_envelope
from app.models.simulation import QueueModel


def fixed_model(**kw) -> QueueModel:
    base = {"horizon": 10.5, "arrivals": {"kind": "interarrival", "distribution": {"kind": "fixed", "value": 1}},
            "classes": [{"name": "job", "share": 1, "service": {"kind": "fixed", "value": 1.5}}],
            "servers": 1, "replications": 1, "time_points": 7}
    return QueueModel.model_validate(base | kw)


def test_hand_computable_single_server():
    """Arrivals at 1, 2, ..., 10; service 1.5 -> job k starts at 1 + 1.5k and waits exactly 0.5k."""
    rep = simulate_once(fixed_model(), None, 0)
    assert rep.arrivals == 10
    # job k starts at 1 + 1.5k <= 10.5 -> k <= 6 -> 7 started; completions at 2.5 + 1.5k <= 10.5 -> 6
    assert rep.started == 7 and rep.completed == 6
    assert rep.waits.tolist() == pytest.approx([0.5 * k for k in range(7)])
    assert rep.end_backlog == 3  # jobs 7, 8, 9 still waiting (censored)
    # busy from t=1 to 10.5 on one server -> utilisation 9.5 / 10.5
    assert rep.utilisation == pytest.approx(9.5 / 10.5)
    # backlog sampled at 1.5, 3, ..., 10.5 (state at the grid time, events at that instant not yet applied)
    assert rep.backlog_grid.tolist() == [0, 1, 1, 2, 2, 3, 3]


def test_two_servers_no_wait_and_capacity_window():
    rep = simulate_once(fixed_model(servers=2), None, 0)
    assert rep.waits.tolist() == [0.0] * 10 and rep.end_backlog == 0
    # no server in [3, 6): jobs arriving at 3, 4 start at 6; then two servers of service 1.5 work off the backlog
    m = fixed_model(servers=2, capacity_windows=[{"start": 3, "end": 6, "servers": 0}])
    rep = simulate_once(m, None, 0)
    assert rep.waits.tolist() == pytest.approx([0, 0, 3, 2, 2.5, 1.5, 2, 1, 1.5, 0.5])
    assert capacity_profile(m, None) == [(0.0, 2), (3.0, 0), (6.0, 2)]


def test_non_preemptive_capacity_drop():
    """Arrivals every 0.5, service 5, 2 servers, 1 server in [2, 10). Jobs 0 and 1 (in service at t=2)
    finish uninterrupted at 5.5 and 6; job 2 starts only at 6 (busy < 1), job 3 when capacity returns at 10."""
    m = QueueModel.model_validate({
        "horizon": 12, "arrivals": {"kind": "interarrival", "distribution": {"kind": "fixed", "value": 0.5}},
        "classes": [{"name": "j", "share": 1, "service": {"kind": "fixed", "value": 5}}], "servers": 2,
        "capacity_windows": [{"start": 2, "end": 10, "servers": 1}], "replications": 1, "time_points": 12})
    rep = simulate_once(m, None, 0)
    # finishes at 5.5, 6 and 11; job 3 starts at 10, job 4 (arrived 2.5) when job 2 finishes at 11
    assert rep.started == 5 and rep.completed == 3
    assert rep.waits.tolist() == pytest.approx([0, 0, 4.5, 8, 8.5])
    bucket_util = rep.busy_grid / rep.cap_grid
    assert np.all(bucket_util <= 1 + 1e-12) and rep.utilisation <= 1
    assert bucket_util[2] == pytest.approx(1.0)  # [2, 3): two busy servers, both counted as available
    res = run_queue(m)
    assert all(t.utilisation_mean is None or t.utilisation_mean <= 1 for t in res.outcomes[0].over_time)


def test_priorities_serve_urgent_first():
    m = QueueModel.model_validate({
        "horizon": 50, "arrivals": {"kind": "interarrival", "distribution": {"kind": "fixed", "value": 1}},
        "classes": [{"name": "urgent", "share": 1, "priority": 0, "service": {"kind": "fixed", "value": 1.2}},
                    {"name": "routine", "share": 1, "priority": 5, "service": {"kind": "fixed", "value": 1.2}}],
        "servers": 1, "replications": 3})
    res = run_queue(m)
    cw = res.outcomes[0].class_waits
    assert cw["urgent"].mean < cw["routine"].mean


def test_mm1_and_md1_match_theory():
    """M/M/1 with lambda 0.5, mu 1: Wq = rho / (mu - lambda) = 1 and utilisation 0.5.
    M/D/1 (Poisson arrivals, fixed service 1): Pollaczek-Khinchine Wq = rho / (2 mu (1 - rho)) = 0.5."""
    mm1 = QueueModel.model_validate({
        "horizon": 40000, "arrivals": {"kind": "interarrival", "distribution": {"kind": "exponential", "mean": 2}},
        "classes": [{"name": "j", "share": 1, "service": {"kind": "exponential", "mean": 1}}],
        "servers": 1, "replications": 1, "seed": 11})
    rep = simulate_once(mm1, None, 0)
    assert rep.waits.mean() == pytest.approx(1.0, rel=0.1)
    assert rep.utilisation == pytest.approx(0.5, rel=0.03)
    md1 = QueueModel.model_validate({
        "horizon": 40000, "arrivals": {"kind": "rate_schedule", "periods": [{"start": 0, "end": 40000, "rate": 0.5}]},
        "classes": [{"name": "j", "share": 1, "service": {"kind": "fixed", "value": 1}}], "servers": 1,
        "replications": 1, "seed": 11})
    rep = simulate_once(md1, None, 0)
    assert rep.waits.mean() == pytest.approx(0.5, rel=0.1)
    assert rep.arrivals == pytest.approx(20000, rel=0.03)


def test_reproducible_and_scenarios_with_common_random_numbers():
    m = QueueModel.model_validate({
        "horizon": 480, "time_unit": "minutes",
        "arrivals": {"kind": "rate_schedule", "periods": [{"start": 0, "end": 240, "rate": 0.8},
                                                          {"start": 240, "end": 480, "rate": 0.5}]},
        "classes": [{"name": "case", "share": 1, "service": {"kind": "triangular", "low": 1, "mode": 2, "high": 4}}],
        "servers": 2, "capacity_windows": [{"start": 120, "end": 180, "servers": 1}],
        "scenarios": [{"id": "slower", "name": "Process 30 % longer", "service_time_factor": 1.3},
                      {"id": "short", "name": "One server unavailable", "server_delta": -1}],
        "replications": 40, "seed": 3, "time_points": 24})
    a, b = run_queue(m), run_queue(m)
    assert a.model_dump() == b.model_dump()
    kp = {o.scenario_id: {k.key: k for k in o.kpis} for o in a.outcomes}
    assert kp["slower"]["mean_wait"].stats.p50 > kp["base"]["mean_wait"].stats.p50
    assert kp["short"]["utilisation"].stats.p50 > kp["base"]["utilisation"].stats.p50
    # identical arrivals across scenarios (common random numbers)
    assert kp["slower"]["arrivals"].stats.mean == kp["base"]["arrivals"].stats.mean
    over = a.outcomes[0].over_time
    assert len(over) == 24 and over[7].servers == 1 and over[0].servers == 2
    status, _t, metrics, findings = queue_envelope(m, a)
    assert {"queue.base.mean_wait.p50", "queue.slower.utilisation.mean"} <= {x.key for x in metrics}
    assert run_queue(m.model_copy(update={"seed": 4})).model_dump() != a.model_dump()


def test_limits_and_unsupported():
    with pytest.raises(ValidationFailed) as e:
        run_queue(fixed_model(horizon=1e7, replications=10))
    assert e.value.code == "simulation_too_large"
    with pytest.raises(ValidationFailed) as e:
        run_queue(fixed_model(classes=[{"name": "j", "share": 1, "service": {
            "kind": "empirical", "file_id": "f", "table_id": "data", "column": "x"}}]))
    assert e.value.code == "empirical_not_supported"
    assert np.isfinite(simulate_once(fixed_model(), None, 0).utilisation)

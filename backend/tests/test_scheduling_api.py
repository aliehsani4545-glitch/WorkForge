"""Scheduling API: example, pre-check, evaluate, models CRUD, run jobs, append-only history, audit."""

from __future__ import annotations

import sqlite3

import pytest

from app.storage.db import connect

from .test_xray_api import P, _activity, _poll, _project

S = "/api/v1/scheduling"


def _small_problem() -> dict:
    return {
        "name": "Small", "start_date": "2027-01-04", "days": 7,
        "shifts": [{"id": "D", "name": "Day", "start": "07:00", "end": "15:00"},
                   {"id": "N", "name": "Night", "start": "23:00", "end": "07:00", "workload_weight": 1.5}],
        "employees": [{"id": f"E{i}", "name": f"P{i}"} for i in range(4)],
        "demand": [{"shift_id": "D", "min_staff": 1, "max_staff": 1}, {"shift_id": "N", "min_staff": 1, "max_staff": 1}],
    }


def test_example_and_precheck(client):
    ex = client.get(f"{S}/example")
    assert ex.status_code == 200 and len(ex.json()["employees"]) == 20
    r = client.post(f"{S}/precheck", json=ex.json())
    assert r.status_code == 200
    body = r.json()
    assert body["conflicts"] == [] and body["total_required_shifts"] > 0


def test_invalid_problem_is_422(client):
    bad = _small_problem() | {"demand": [{"shift_id": "X", "min_staff": 1}]}
    r = client.post(f"{S}/precheck", json=bad)
    assert r.status_code == 422


def test_evaluate_flags_manual_schedule(client):
    r = client.post(f"{S}/evaluate", json={"problem": _small_problem(), "assignments": [
        {"employee_id": "E0", "day": 0, "shift_id": "N"}, {"employee_id": "E0", "day": 1, "shift_id": "D"}]})
    assert r.status_code == 200
    body = r.json()
    assert body["valid"] is False
    codes = {v["code"] for v in body["hard_violations"]}
    assert {"insufficient_rest", "understaffed"} <= codes


def test_models_crud_with_version_conflict(client):
    pid = _project(client, "Sched")["id"]
    base = f"{P}/{pid}/scheduling/models"
    created = client.post(base, json={"name": "Rota", "problem": _small_problem()})
    assert created.status_code == 201, created.text
    m = created.json()
    assert m["version"] == 1
    lst = client.get(base).json()
    assert [x["id"] for x in lst] == [m["id"]] and lst[0]["employees"] == 4
    upd = client.put(f"{base}/{m['id']}?expected_version=1", json={"name": "Rota 2", "problem": _small_problem()})
    assert upd.status_code == 200 and upd.json()["version"] == 2
    stale = client.put(f"{base}/{m['id']}?expected_version=1", json={"name": "x", "problem": _small_problem()})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "schedule_model_conflict"
    assert client.delete(f"{base}/{m['id']}").json() == {"status": "deleted"}
    assert client.get(f"{base}/{m['id']}").status_code == 404
    actions = [a["action"] for a in _activity(client, pid)]
    assert {"schedule_model.created", "schedule_model.updated", "schedule_model.deleted"} <= set(actions)


def test_run_job_stores_results_and_scenarios(client, services):
    pid = _project(client, "Runs")["id"]
    req = {"problem": _small_problem(), "solver": {"time_limit_seconds": 3},
           "scenarios": [{"id": "abs", "name": "E0 absent", "changes": [
               {"kind": "absence", "employee_id": "E0", "from_day": 0, "to_day": 6}]}],
           "analyze_resilience": True}
    r = client.post(f"{P}/{pid}/scheduling/runs", json=req)
    assert r.status_code == 202, r.text
    job = _poll(client, r.json()["id"], timeout=120)
    assert job["status"] == "succeeded", job
    run_id = job["result"]["run_id"]
    run = client.get(f"{P}/{pid}/scheduling/runs/{run_id}").json()
    assert run["baseline"]["status"] in ("optimal", "feasible")
    assert run["baseline"]["hard_violations"] == []
    assert len(run["problem_fingerprint"]) == 64
    sc = run["scenarios"][0]
    assert not [a for a in sc["result"]["assignments"] if a["employee_id"] == "E0"]
    assert len(run["resilience"]) == 4
    summaries = client.get(f"{P}/{pid}/scheduling/runs").json()
    assert summaries[0]["id"] == run_id and summaries[0]["scenario_count"] == 1
    assert "scheduling.solve" in [a["action"] for a in _activity(client, pid)]
    with connect(services.layout.project_db(pid)) as conn:
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            conn.execute("DELETE FROM schedule_runs")


def test_infeasible_run_is_stored_with_conflicts(client):
    pid = _project(client, "Infeasible")["id"]
    prob = _small_problem() | {"demand": [{"shift_id": "D", "min_staff": 9}]}
    job = _poll(client, client.post(f"{P}/{pid}/scheduling/runs", json={"problem": prob}).json()["id"], timeout=60)
    assert job["status"] == "succeeded" and job["result"]["status"] == "infeasible"
    run = client.get(f"{P}/{pid}/scheduling/runs/{job['result']['run_id']}").json()
    assert run["baseline"]["assignments"] == []
    assert any(c["code"] == "coverage_impossible" for c in run["baseline"]["conflicts"])


def test_unknown_project_and_run(client):
    assert client.post(f"{P}/prj_00000000000000000/scheduling/runs", json={"problem": _small_problem()}).status_code == 404
    pid = _project(client, "Empty")["id"]
    assert client.get(f"{P}/{pid}/scheduling/runs/srn_nope").status_code == 404


def test_registry_reports_scheduling_available(client):
    eng = {e["id"]: e for e in client.get("/api/v1/engines").json()}
    assert eng["scheduling"]["status"] == "available"
    assert "infeasibility_explanation" in eng["scheduling"]["capabilities"]

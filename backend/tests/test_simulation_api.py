"""Simulation Lab API: saved models (CRUD, versions), parametric / staffing / queue runs as jobs stored in the
results index with provenance, empirical columns from attached tables, reproducibility, 404, 422, cancel."""

from __future__ import annotations

from pathlib import Path

from app.storage.db import connect

from .test_scheduling_api import _small_problem
from .test_xray_api import P, _activity, _attach_path, _poll, _project


def v(name):
    return {"type": "var", "name": name}


def parametric(runs: int = 2000, seed: int = 5, **extra) -> dict:
    return {
        "kind": "parametric",
        "variables": [
            {"name": "demand", "distribution": {"kind": "triangular", "low": 80, "mode": 100, "high": 130}},
            {"name": "capacity", "distribution": {"kind": "fixed", "value": 110}},
        ],
        "outputs": [{"name": "backlog", "direction": "lower_is_better", "threshold": 0,
                     "expression": {"type": "func", "name": "max", "args": [
                         {"type": "const", "value": 0},
                         {"type": "binary", "op": "-", "left": v("demand"), "right": v("capacity")}]}}],
        "scenarios": [{"id": "staff_cut", "name": "Capacity -10 %", "kind": "stress",
                       "overrides": [{"variable": "capacity", "mode": "scale", "value": 0.9}]}],
        "settings": {"runs": runs, "seed": seed},
        **extra,
    }


def _run(client, pid: str, definition: dict, name: str = "Run") -> dict:
    r = client.post(f"{P}/{pid}/simulation/runs", json={"name": name, "definition": definition})
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["kind"] == "simulation.run"
    return _poll(client, job["id"], timeout=60)


def _result(client, pid: str, job: dict) -> dict:
    assert job["status"] == "succeeded", job
    r = client.get(f"{P}/{pid}/results/{job['result']['result_id']}")
    assert r.status_code == 200, r.text
    return r.json()


def test_models_crud_and_versions(client):
    pid = _project(client, "Sim")["id"]
    base = f"{P}/{pid}/simulation/models"
    assert client.get(base).json() == []
    r = client.post(base, json={"name": "Demand model", "definition": parametric()})
    assert r.status_code == 201, r.text
    m = r.json()
    assert m["version"] == 1 and m["id"].startswith("sim_")
    assert client.get(base).json()[0]["kind"] == "parametric"
    upd = client.put(f"{base}/{m['id']}?expected_version=1", json={"name": "Demand v2", "definition": parametric()})
    assert upd.status_code == 200 and upd.json()["version"] == 2
    stale = client.put(f"{base}/{m['id']}?expected_version=1", json={"name": "x", "definition": parametric()})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "simulation_model_conflict"
    bad = parametric()
    bad["outputs"][0]["expression"] = v("nope")
    r = client.post(base, json={"name": "Bad", "definition": bad})
    assert r.status_code == 422 and r.json()["error"]["code"] == "unknown_reference"
    assert client.delete(f"{base}/{m['id']}").json() == {"status": "deleted"}
    assert client.get(f"{base}/{m['id']}").status_code == 404
    actions = [e["action"] for e in _activity(client, pid)]
    assert {"simulation_model.created", "simulation_model.updated", "simulation_model.deleted"} <= set(actions)


def test_parametric_run_is_stored_with_provenance_and_reproducible(client):
    pid = _project(client, "SimRun")["id"]
    first = _result(client, pid, _run(client, pid, parametric(), "Demand"))
    res, payload = first["result"], first["payload"]
    assert res["module"] == "simulation" and res["kind"] == "parametric" and res["status"] == "completed"
    prov = res["provenance"]
    assert prov["seed"] == 5 and prov["parameters"]["runs"] == 2000 and prov["deterministic"] is True
    assert prov["inputs"][0]["kind"] == "model" and len(prov["parameters"]["definition_fingerprint"]) == 64
    keys = {m["key"]: m for m in res["metrics"]}
    assert keys["sim.base.backlog.p50"]["basis"] == "simulated"
    assert keys["sim.base.backlog.det"]["value"] == 0  # demand mode 100 < capacity 110
    assert keys["sim.staff_cut.backlog.det"]["value"] == 1  # 100 - 99
    assert 0 < keys["sim.base.backlog.share_beyond"]["value"] < keys["sim.staff_cut.backlog.share_beyond"]["value"]
    assert {f["finding_class"] for f in res["findings"]} >= {"assumption", "calculation", "limitation"}
    assert [s["scenario_id"] for s in payload["scenarios"]] == ["base", "best", "worst", "staff_cut"]
    second = _result(client, pid, _run(client, pid, parametric(), "Demand"))
    assert second["payload"] == payload
    assert [m["value"] for m in second["result"]["metrics"]] == [m["value"] for m in res["metrics"]]
    assert second["result"]["provenance"]["input_fingerprint"] == prov["input_fingerprint"]
    other = _result(client, pid, _run(client, pid, parametric(seed=6)))
    assert other["payload"] != payload
    listed = client.get(f"{P}/{pid}/results", params={"module": "simulation"}).json()
    assert len(listed) == 3


def test_undefined_values_do_not_break_json(client):
    pid = _project(client, "SimNaN")["id"]
    d = {"kind": "parametric",
         "variables": [{"name": "x", "distribution": {"kind": "discrete", "values": [0, 1], "weights": [1, 1]}}],
         "outputs": [{"name": "r", "expression": {"type": "binary", "op": "/", "left": {"type": "const", "value": 1},
                                                  "right": v("x")}}],
         "settings": {"runs": 200, "seed": 1, "sensitivity": True, "extremes": False}}
    got = _result(client, pid, _run(client, pid, d))
    st = got["payload"]["scenarios"][0]["outputs"][0]["stats"]
    assert st["undefined"] > 0 and st["mean"] == 1.0
    # the tornado's low end (P10 of x = 0) is not computable -> None, never 0
    assert got["payload"]["tornado"][0]["output_at_low"] is None


def test_empirical_distribution_from_attached_table(client, tmp_path: Path):
    pid = _project(client, "SimEmp")["id"]
    csv = tmp_path / "durations.csv"
    csv.write_text("case,minutes\n" + "\n".join(f"c{i},{10 + i % 5}" for i in range(50)) + "\nbad,n/a\n",
                   encoding="utf-8")
    f = _attach_path(client, pid, csv)
    cols = client.get(f"{P}/{pid}/files/{f['id']}/numeric-columns", params={"table_id": "data"}).json()
    assert [c["name"] for c in cols] == ["minutes"] and cols[0]["numeric_values"] == 50
    d = {"kind": "parametric",
         "variables": [{"name": "m", "distribution": {"kind": "empirical", "file_id": f["id"], "table_id": "data",
                                                       "column": "minutes"}}],
         "outputs": [{"name": "total", "expression": {"type": "binary", "op": "*", "left": v("m"),
                                                      "right": {"type": "const", "value": 2}}}],
         "settings": {"runs": 500, "seed": 2}}
    got = _result(client, pid, _run(client, pid, d))
    st = got["payload"]["scenarios"][0]["outputs"][0]["stats"]
    assert 20 <= st["minimum"] and st["maximum"] <= 28 and st["mean"] == __import__("pytest").approx(24, rel=0.05)
    assert got["payload"]["variables"][0]["source_rows"] == 50
    inputs = got["result"]["provenance"]["inputs"]
    assert inputs[1]["kind"] == "column" and len(inputs[1]["fingerprint"]) == 64
    d["variables"][0]["distribution"]["column"] = "case"
    job = _run(client, pid, d)
    assert job["status"] == "failed" and job["error"]["code"] == "empirical_column_empty"
    d["variables"][0]["distribution"]["file_id"] = "pf_0123456789abcdef"
    assert client.post(f"{P}/{pid}/simulation/runs", json={"definition": d}).status_code == 404


def test_staffing_run_on_a_solved_schedule(client):
    pid = _project(client, "SimStaff")["id"]
    r = client.post(f"{P}/{pid}/scheduling/runs", json={"problem": _small_problem(),
                                                         "solver": {"time_limit_seconds": 5}})
    sched = _poll(client, r.json()["id"], timeout=60)
    assert sched["status"] == "succeeded", sched
    run_id = sched["result"]["run_id"]
    d = {"kind": "staffing", "run_id": run_id, "runs": 100, "seed": 3, "scenarios": [
        {"id": "base", "name": "5 % absence", "absence_rate": 0.05},
        {"id": "combined", "name": "Absence, demand +1 and E0 away", "absence_rate": 0.1, "demand_change_staff": 1,
         "unavailable": [{"employee_id": "E0", "from_day": 0, "to_day": 6}]}]}
    got = _result(client, pid, _run(client, pid, d, "Staffing"))
    res, payload = got["result"], got["payload"]
    assert res["kind"] == "staffing" and payload["run_id"] == run_id and payload["baseline_shortfall_slots"] == 0
    assert res["provenance"]["inputs"][1] == {"kind": "run", "ref": run_id,
                                               "fingerprint": payload["problem_fingerprint"],
                                               "label": "Small"}
    base, combined = payload["outcomes"]
    assert combined["uncovered_slots"]["mean"] > base["uncovered_slots"]["mean"]
    assert len(base["by_day"]) == 7 and base["validated_samples"] > 0
    keys = {m["key"] for m in res["metrics"]}
    assert "staffing.combined.uncovered_slots.p95" in keys
    bad = dict(d, scenarios=[{"id": "x", "name": "x", "unavailable": [{"employee_id": "ZZ", "from_day": 0,
                                                                      "to_day": 1}]}])
    r = client.post(f"{P}/{pid}/simulation/runs", json={"definition": bad})
    assert r.status_code == 422 and r.json()["error"]["code"] == "unknown_reference"
    r = client.post(f"{P}/{pid}/simulation/runs", json={"definition": dict(d, run_id="srn_" + "0" * 16)})
    assert r.status_code == 404 and r.json()["error"]["code"] == "schedule_run_not_found"


def test_queue_run_and_limits(client):
    pid = _project(client, "SimQueue")["id"]
    d = {"kind": "queue", "horizon": 100, "servers": 1, "replications": 5, "seed": 1, "time_points": 10,
         "arrivals": {"kind": "interarrival", "distribution": {"kind": "fixed", "value": 1}},
         "classes": [{"name": "job", "share": 1, "service": {"kind": "fixed", "value": 0.5}}],
         "scenarios": [{"id": "slow", "name": "Process 3x longer", "service_time_factor": 3}]}
    got = _result(client, pid, _run(client, pid, d, "Queue"))
    kp = {o["scenario_id"]: {k["key"]: k for k in o["kpis"]} for o in got["payload"]["outcomes"]}
    assert kp["base"]["mean_wait"]["stats"]["mean"] == 0 and kp["base"]["utilisation"]["stats"]["mean"] == 0.495
    assert kp["slow"]["end_backlog"]["stats"]["mean"] > 0
    assert any(f["id"] == "L-CENSORED-slow" for f in got["result"]["findings"])
    big = dict(d, horizon=1e7)
    r = client.post(f"{P}/{pid}/simulation/runs", json={"definition": big})
    assert r.status_code == 422 and r.json()["error"]["code"] == "simulation_too_large"
    r = client.post(f"{P}/{pid}/simulation/runs", json={"definition": dict(d, servers=-1)})
    assert r.status_code == 422


def test_cancel_stores_nothing(client, services):
    pid = _project(client, "SimCancel")["id"]
    d = {"kind": "queue", "horizon": 20000, "servers": 1, "replications": 40, "seed": 1,
         "arrivals": {"kind": "interarrival", "distribution": {"kind": "exponential", "mean": 1.1}},
         "classes": [{"name": "job", "share": 1, "service": {"kind": "exponential", "mean": 1}}]}
    job = client.post(f"{P}/{pid}/simulation/runs", json={"definition": d}).json()
    client.post(f"/api/v1/jobs/{job['id']}/cancel")
    final = _poll(client, job["id"], timeout=60)
    assert final["status"] == "cancelled"
    with connect(services.layout.project_db(pid)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM analysis_results").fetchone()[0] == 0


def test_registry_reports_simulation(client):
    eng = {e["id"]: e for e in client.get("/api/v1/engines").json()}["simulation"]
    assert eng["status"] == "available" and "monte_carlo_seeded" in eng["capabilities"]

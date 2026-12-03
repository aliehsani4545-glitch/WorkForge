"""Optimization Lab API: examples, validation, templates from files, saved models, solve jobs, results index."""

from __future__ import annotations

from pathlib import Path

from .test_xray_api import P, _activity, _attach_path, _poll, _project

O = "/api/v1/optimization"


def _example(client, ex_id: str) -> dict:
    exs = client.get(f"{O}/examples").json()
    return next(e for e in exs if e["id"] == ex_id)


def _solve(client, pid: str, body: dict) -> dict:
    r = client.post(f"{P}/{pid}/optimization/solve", json=body)
    assert r.status_code == 202, r.text
    job = _poll(client, r.json()["id"], timeout=60)
    assert job["status"] == "succeeded", job
    return job


def test_examples_capabilities_validate(client):
    exs = client.get(f"{O}/examples").json()
    assert {e["id"] for e in exs} >= {"production_lp", "knapsack", "assignment", "infeasible", "csp", "workload"}
    caps = client.get(f"{O}/capabilities").json()
    assert "cp_sat" in caps["backends"] and "glop" in caps["linear_backends"]
    v = client.post(f"{O}/validate", json={"model": _example(client, "knapsack")["model"]})
    assert v.status_code == 200 and v.json()["backend"] == "cp_sat" and v.json()["summary"]["binary"] == 5
    bad = client.post(f"{O}/validate", json={"model": {"variables": [{"name": "x"}],
                                                       "constraints": [{"name": "c", "terms": [{"var": "y", "coef": 1}],
                                                                        "sense": "le", "rhs": 1}]}})
    assert bad.status_code == 422


def test_solve_stores_result_with_provenance_and_metrics(client):
    pid = _project(client, "Opt")["id"]
    model = _example(client, "production_lp")["model"]
    job = _solve(client, pid, {"model": model, "solver": {"random_seed": 3},
                               "analysis": {"baseline": {"doors": 1, "windows": 5}}})
    assert job["result"]["status"] == "optimal" and job["result"]["quality"] == "optimal"
    rid = job["result"]["result_id"]
    listed = client.get(f"{P}/{pid}/results", params={"module": "optimization"}).json()
    assert [x["id"] for x in listed] == [rid] and listed[0]["quality"] == "optimal"
    full = client.get(f"{P}/{pid}/results/{rid}").json()
    res, payload = full["result"], full["payload"]
    metrics = {m["key"]: m["value"] for m in res["metrics"]}
    assert metrics["opt.objective"] == 36 and metrics["opt.best_bound"] == 36 and metrics["opt.gap"] == 0
    assert metrics["opt.dual.plant2"] == 1.5 and metrics["opt.slack.plant1"] == 2
    assert metrics["opt.baseline.objective"] == 28 and metrics["opt.baseline.improvement"] == 8
    assert res["provenance"]["seed"] == 3 and res["provenance"]["deterministic"] is True
    assert res["provenance"]["parameters"]["backend"] == "glop"
    assert res["provenance"]["inputs"][0]["fingerprint"] == payload["model_fingerprint"]
    assert any(f["id"] == "OPT-BINDING" for f in res["findings"])
    assert any(f["finding_class"] == "limitation" for f in res["findings"])
    assert payload["status"] == "optimal" and payload["sensitivity"]["available"]
    assert any(e["action"] == "optimization.solve" for e in _activity(client, pid))


def test_infeasible_solve_is_stored_as_infeasible(client):
    pid = _project(client, "OptInf")["id"]
    job = _solve(client, pid, {"model": _example(client, "infeasible")["model"]})
    assert job["result"]["status"] == "infeasible"
    full = client.get(f"{P}/{pid}/results/{job['result']['result_id']}").json()
    assert full["result"]["status"] == "infeasible" and full["result"]["metrics"][0]["value"] is None
    assert sorted(full["payload"]["conflict"]["constraints"]) == ["cap_a", "cap_b", "demand"]
    assert any(f["id"] == "OPT-CONFLICT" for f in full["result"]["findings"])


def test_solve_errors(client):
    pid = _project(client, "OptErr")["id"]
    model = _example(client, "knapsack")["model"]
    r = client.post(f"{P}/{pid}/optimization/solve", json={"model": model, "solver": {"backend": "glop"}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "backend_incompatible"
    r = client.post(f"{P}/prj_missing/optimization/solve", json={"model": model})
    assert r.status_code == 404
    r = client.post(f"{P}/{pid}/optimization/solve", json={"model": model, "solver": {"time_limit_seconds": 0}})
    assert r.status_code == 422


def test_models_crud_versioning(client):
    pid = _project(client, "OptModels")["id"]
    base = f"{P}/{pid}/optimization/models"
    model = _example(client, "assignment")["model"]
    c = client.post(base, json={"name": "Assign", "model": model})
    assert c.status_code == 201, c.text
    m = c.json()
    assert m["version"] == 1 and client.get(base).json()[0]["variables"] == 9
    u = client.put(f"{base}/{m['id']}?expected_version=1", json={"name": "Assign 2", "model": model})
    assert u.status_code == 200 and u.json()["version"] == 2
    stale = client.put(f"{base}/{m['id']}?expected_version=1", json={"name": "x", "model": model})
    assert stale.status_code == 409
    job = _solve(client, pid, {"model": model, "model_id": m["id"], "model_version": 2})
    full = client.get(f"{P}/{pid}/results/{job['result']['result_id']}").json()
    assert full["result"]["provenance"]["inputs"][0]["ref"] == m["id"]
    assert client.delete(f"{base}/{m['id']}").status_code == 200
    assert client.get(f"{base}/{m['id']}").status_code == 404


def test_template_from_attached_csv(client, tmp_path: Path):
    pid = _project(client, "OptTpl")["id"]
    path = tmp_path / "costs.csv"
    path.write_text("Agent,T1,T2,T3\nAnn,9,2,7\nBo,6,4,\nCy,5,8,1\n", encoding="utf-8")
    f = _attach_path(client, pid, path)
    r = client.post(f"{P}/{pid}/optimization/templates", json={
        "template": "assignment", "table": {"file_id": f["id"], "table_id": "data"}, "row_label_column": "Agent"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["inputs"][0]["kind"] == "table" and len(out["inputs"][0]["fingerprint"]) == 64
    job = _solve(client, pid, {"model": out["model"]})
    assert job["result"]["status"] == "optimal"
    bad = client.post(f"{P}/{pid}/optimization/templates", json={
        "template": "assignment", "table": {"file_id": f["id"], "table_id": "data"}, "row_label_column": "Nope"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "unknown_column"
    missing = client.post(f"{P}/{pid}/optimization/templates", json={
        "template": "assignment", "table": {"file_id": "pfl_0000000000000000", "table_id": "data"}})
    assert missing.status_code == 404


def test_template_from_scheduling_model(client):
    pid = _project(client, "OptSched")["id"]
    ex = client.get("/api/v1/scheduling/example").json()
    sm = client.post(f"{P}/{pid}/scheduling/models", json={"name": "Ward", "problem": ex}).json()
    r = client.post(f"{P}/{pid}/optimization/templates", json={"template": "schedule_capacity",
                                                               "schedule_model_id": sm["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["inputs"][0]["ref"] == sm["id"]
    nf = client.post(f"{P}/{pid}/optimization/templates", json={"template": "schedule_capacity",
                                                                "schedule_model_id": "scm_missing"})
    assert nf.status_code == 404


def test_capacity_planning_template_and_tradeoff_through_the_api(client, tmp_path: Path):
    pid = _project(client, "OptCap")["id"]
    dem = tmp_path / "demand.csv"
    dem.write_text("id,amount\nd1,30\nd2,20\n", encoding="utf-8")
    cap = tmp_path / "sites.csv"
    # Site A is already available (blank fixed cost); B and C cost 100 and 40 to open.
    cap.write_text("site,cap,unit,fixed\nA,20,5,\nB,40,1,100\nC,40,2,40\n", encoding="utf-8")
    fd, fc = _attach_path(client, pid, dem), _attach_path(client, pid, cap)
    body = {"template": "allocation", "demand_table": {"file_id": fd["id"], "table_id": "data"},
            "demand_id_column": "id", "demand_amount_column": "amount",
            "capacity_table": {"file_id": fc["id"], "table_id": "data"}, "resource_id_column": "site",
            "capacity_column": "cap", "unit_cost_column": "unit", "fixed_cost_column": "fixed",
            "max_open_resources": 1, "unmet_demand": "hard"}
    r = client.post(f"{P}/{pid}/optimization/templates", json=body)
    assert r.status_code == 200, r.text
    job = _solve(client, pid, {"model": r.json()["model"]})
    # 50 units, at most one of B/C opened (A has no fixed cost, cap 20 at 5):
    #   open B: 40 at 1 + 10 at A (5) + 100 = 190;  open C: 40 at 2 + 10 at A (5) + 40 = 170;  none: A too small.
    assert job["result"]["status"] == "optimal"
    full = client.get(f"{P}/{pid}/results/{job['result']['result_id']}").json()
    assert full["payload"]["objective"] == 170
    opened = {v["name"]: v["value"] for v in full["payload"]["variables"] if v["name"].startswith("open[")}
    assert opened == {"open[B]": 0, "open[C]": 1}
    bad = client.post(f"{P}/{pid}/optimization/templates", json={**body, "fixed_cost_column": None})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "template_invalid"

    ex = _example(client, "tradeoff")
    job = _solve(client, pid, {"model": ex["model"], "analysis": {"tradeoff": {"primary": "profit",
                                                                                "secondary": "emissions",
                                                                                "points": 3}}})
    assert job["result"]["status"] == "optimal"
    curve = client.get(f"{P}/{pid}/results/{job['result']['result_id']}").json()["payload"]["tradeoff"]
    assert [pt["secondary_limit"] for pt in curve["points"]][::2] == [None, None] and len(curve["points"]) == 3
    assert all(pt["verified"] for pt in curve["points"])


def test_registry_lists_optimization_as_available_with_the_closed_gaps(client):
    engines = {e["id"]: e for e in client.get("/api/v1/engines").json()}
    o = engines["optimization"]
    assert o["status"] == "available"
    assert {"highs_all_different_linearization", "highs_first_feasible", "capacity_planning_fixed_costs",
            "tradeoff_curve", "order_aggregate_rule_mapping"} <= set(o["capabilities"])

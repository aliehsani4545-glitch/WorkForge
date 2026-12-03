"""Model Studio API: catalogue, templates, workflow CRUD with per-step validation, runs as jobs (every built-in
template end to end on synthetic data), failure propagation, cancellation, reproducibility, run history and the
run's results-index record."""

from __future__ import annotations

import time
from pathlib import Path

import openpyxl
import pytest

from .test_scheduling_api import _small_problem
from .test_xray_api import P, _attach_path, _poll, _project


def _wf(pid: str) -> str:
    return f"{P}/{pid}/workflows"


def _csv(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _hours_csv(tmp_path: Path) -> Path:
    # Id 1..20 (clean), Hours 10..48 step 2 (clean), Bonus 40 % missing (high severity), Const constant, Dept text.
    rows = ["Id,Hours,Bonus,Const,Dept"]
    for i in range(20):
        bonus = "" if i % 5 in (0, 1) else str(100 + i)
        rows.append(f"{i + 1},{10 + 2 * i},{bonus},7,{'Ops' if i % 2 else 'Sales'}")
    return _csv(tmp_path / "hours.csv", "\n".join(rows) + "\n")


def _from_template(client, pid: str, template_id: str) -> dict:
    r = client.post(f"{_wf(pid)}/from-template", json={"template_id": template_id})
    assert r.status_code == 201, r.text
    return r.json()


def _run(client, pid: str, wid: str, params: dict, timeout: float = 120) -> tuple[dict, dict]:
    r = client.post(f"{_wf(pid)}/{wid}/runs", json={"parameters": params})
    assert r.status_code == 202, r.text
    job = _poll(client, r.json()["id"], timeout=timeout)
    runs = client.get(f"{_wf(pid)}/{wid}/runs").json()
    detail = client.get(f"{_wf(pid)}/{wid}/runs/{runs[0]['id']}").json()
    return job, detail


def _result(client, pid: str, result_id: str) -> dict:
    r = client.get(f"{P}/{pid}/results/{result_id}")
    assert r.status_code == 200, r.text
    return r.json()


def _metrics(res: dict) -> dict:
    return {m["key"]: m["value"] for m in res["result"]["metrics"]}


# ---------------------------------------------------------------- catalogue and CRUD
def test_catalogue_templates_and_registry(client):
    pid = _project(client, "MS catalogue")["id"]
    ops = client.get(f"{_wf(pid)}/operations").json()
    ids = {o["id"] for o in ops}
    assert {"data_quality.profile", "statistics.analyze", "simulation.run", "optimization.solve",
            "optimization.solve_template", "graph.build", "graph.analyze", "rules.run", "scheduling.solve",
            "workbook.xray"} == ids
    stats = next(o for o in ops if o["id"] == "statistics.analyze")
    assert stats["record_kind"] == "result" and "analysis" in stats["params_schema"]["properties"]
    quality = next(o for o in ops if o["id"] == "data_quality.profile")
    assert quality["record_kind"] == "quality_record"
    assert "clean_numeric_columns" in {o["name"] for o in quality["outputs"]}
    templates = client.get(f"{_wf(pid)}/templates").json()
    assert len(templates) == 5 and all(t["data_flow"] for t in templates)
    assert client.get(f"{P}/prj_0000000000000000/workflows/operations").status_code == 404
    eng = next(e for e in client.get("/api/v1/engines").json() if e["id"] == "model_studio")
    assert eng["status"] == "available" and "failure_propagation" in eng["capabilities"]


def test_crud_versions_and_validation(client):
    pid = _project(client, "MS crud")["id"]
    bad = {"name": "Bad", "steps": [
        {"id": "s1", "operation": "statistics.analyze", "params": {"file_id": "nope", "table_id": "data",
                                                                   "analysis": "descriptive", "variables": ["x"]}},
        {"id": "s2", "operation": "graph.analyze", "params": {"params": {"analysis": "components"}},
         "bindings": [{"source": "step_output", "target": "graph_result_id", "step": "s9", "output": "result_id"}]}]}
    r = client.post(f"{_wf(pid)}/validate", json=bad)
    assert r.status_code == 200
    v = r.json()
    assert v["valid"] is False
    assert {(i["step_id"], i["field"], i["code"]) for i in v["issues"]} == {
        ("s1", "file_id", "invalid_params"), ("s2", "graph_result_id", "forward_reference")}
    r = client.post(_wf(pid), json=bad)
    assert r.status_code == 422 and r.json()["error"]["code"] == "workflow_invalid"
    assert len(r.json()["error"]["details"]["issues"]) == 2

    good = {"name": "Rules", "steps": [{"id": "check", "operation": "rules.run", "params": {}}]}
    w = client.post(_wf(pid), json=good).json()
    assert w["version"] == 1 and w["id"].startswith("wfl_")
    good["description"] = "edited"
    r = client.put(f"{_wf(pid)}/{w['id']}", params={"expected_version": 1}, json=good)
    assert r.status_code == 200 and r.json()["version"] == 2
    r = client.put(f"{_wf(pid)}/{w['id']}", params={"expected_version": 1}, json=good)
    assert r.status_code == 409 and r.json()["error"]["code"] == "workflow_conflict"
    listed = client.get(_wf(pid)).json()
    assert [x["id"] for x in listed] == [w["id"]] and listed[0]["step_count"] == 1
    assert client.get(f"{_wf(pid)}/wfl_0000000000000000").status_code == 404
    assert client.post(f"{_wf(pid)}/from-template", json={"template_id": "nope"}).status_code == 404
    assert client.post(_wf(pid), json={"name": "x", "steps": []}).status_code == 422
    assert client.delete(f"{_wf(pid)}/{w['id']}").json() == {"deleted": True}
    assert client.get(_wf(pid)).json() == []


def test_run_parameter_errors(client, tmp_path: Path):
    pid = _project(client, "MS params")["id"]
    w = _from_template(client, pid, "quality_then_descriptive")
    r = client.post(f"{_wf(pid)}/{w['id']}/runs", json={"parameters": {}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_parameters"
    r = client.post(f"{_wf(pid)}/{w['id']}/runs", json={"parameters": {"file": "x.csv"}})
    assert "must be a project file id" in r.json()["error"]["message"]
    r = client.post(f"{_wf(pid)}/{w['id']}/runs", json={"parameters": {"file": "pfl_0123456789abcdef"},
                                                        "expected_version": 5})
    assert r.status_code == 409
    assert client.get(f"{_wf(pid)}/{w['id']}/runs/wrn_0000000000000000").status_code == 404


# ---------------------------------------------------------------- templates end to end
def test_quality_then_descriptive_on_clean_columns(client, tmp_path: Path):
    pid = _project(client, "MS quality")["id"]
    f = _attach_path(client, pid, _hours_csv(tmp_path))
    w = _from_template(client, pid, "quality_then_descriptive")
    job, run = _run(client, pid, w["id"], {"file": f["id"], "table": "data"})
    assert job["status"] == "succeeded", job
    assert job["result"]["status"] == "completed" and run["status"] == "completed"
    q, d = run["steps"]
    assert q["status"] == "succeeded" and q["record"]["kind"] == "quality_record"
    assert q["outputs"]["clean_numeric_columns"] == ["Id", "Hours"]
    assert set(q["outputs"]["numeric_columns"]) == {"Id", "Hours", "Bonus", "Const"}
    assert q["figures"]["rows"] == 20
    # The quality record is the Data Intelligence record (readable through its own endpoint).
    rec = client.get(f"{P}/{pid}/files/{f['id']}/quality", params={"table_id": "data"}).json()
    assert rec["quality_id"] == q["record"]["ref"]
    assert d["status"] == "succeeded" and d["resolved_params"]["variables"] == ["Id", "Hours"]
    stats = _result(client, pid, d["record"]["ref"])
    assert stats["result"]["module"] == "statistics"
    assert _metrics(stats)["Hours.mean"] == pytest.approx(29.0)
    # The statistics step read the quality record as context.
    assert stats["payload"]["quality_context"]["quality_id"] == rec["quality_id"]
    # The run is in the results index with provenance listing every step output.
    res = _result(client, pid, run["result_id"])
    env = res["result"]
    assert env["module"] == "model_studio" and env["kind"] == "workflow_run" and env["status"] == "completed"
    refs = [(i["kind"], i["ref"]) for i in env["provenance"]["inputs"]]
    assert ("quality_record", q["record"]["ref"]) in refs and ("result", d["record"]["ref"]) in refs
    assert env["provenance"]["parameters"]["workflow_version"] == 1
    assert env["provenance"]["parameters"]["parameters"] == {"file": f["id"], "table": "data"}
    assert _metrics(res)["workflow.steps_succeeded"] == 2
    assert res["payload"]["id"] == run["id"]
    summary = client.get(_wf(pid)).json()[0]
    assert summary["last_run_status"] == "completed"


def test_failure_skips_dependent_step(client, tmp_path: Path):
    pid = _project(client, "MS failure")["id"]
    f = _attach_path(client, pid, _csv(tmp_path / "text.csv", "Name,Dept\na,x\nb,y\nc,z\n"))
    w = _from_template(client, pid, "quality_then_descriptive")
    job, run = _run(client, pid, w["id"], {"file": f["id"]})
    assert job["status"] == "succeeded" and job["result"]["status"] == "partial"
    q, d = run["steps"]
    assert q["status"] == "succeeded" and q["outputs"]["clean_numeric_columns"] == []
    assert d["status"] == "failed" and d["error"]["code"] == "binding_empty"
    env = _result(client, pid, run["result_id"])["result"]
    assert env["status"] == "partial" and "step 'describe' failed" in env["status_explanation"]
    assert any(x["finding_class"] == "limitation" and x["id"] == "WF-describe" for x in env["findings"])
    # A table that does not exist fails the first step, which skips the second: nothing produced = failed.
    job, run = _run(client, pid, w["id"], {"file": f["id"], "table": "nope"})
    assert job["result"]["status"] == "failed"
    assert [s["status"] for s in run["steps"]] == ["failed", "skipped"]


def test_descriptive_then_monte_carlo_is_reproducible(client, tmp_path: Path):
    pid = _project(client, "MS montecarlo")["id"]
    f = _attach_path(client, pid, _hours_csv(tmp_path))
    w = _from_template(client, pid, "descriptive_then_monte_carlo")
    params = {"file": f["id"], "column": "Hours", "threshold": 40, "runs": 2000, "seed": 7}
    job1, run1 = _run(client, pid, w["id"], params)
    assert job1["status"] == "succeeded" and run1["status"] == "completed", run1
    describe, simulate = run1["steps"]
    stats = _metrics(_result(client, pid, describe["record"]["ref"]))
    dist = simulate["resolved_params"]["definition"]["variables"][0]["distribution"]
    assert dist == {"kind": "normal", "mean": stats["Hours.mean"], "sd": stats["Hours.std"]}
    sim1 = _result(client, pid, simulate["record"]["ref"])
    assert sim1["result"]["module"] == "simulation" and sim1["result"]["provenance"]["seed"] == 7
    job2, run2 = _run(client, pid, w["id"], params)
    sim2 = _result(client, pid, run2["steps"][1]["record"]["ref"])
    assert run2["steps"][1]["record"]["ref"] != simulate["record"]["ref"]
    assert _metrics(sim1) == _metrics(sim2)
    r1, r2 = (_result(client, pid, r["result_id"])["result"] for r in (run1, run2))
    assert r1["provenance"]["input_fingerprint"] == r2["provenance"]["input_fingerprint"]
    # Another seed gives another simulation (and another run fingerprint).
    _job3, run3 = _run(client, pid, w["id"], {**params, "seed": 8})
    assert _metrics(_result(client, pid, run3["steps"][1]["record"]["ref"])) != _metrics(sim1)
    assert _result(client, pid, run3["result_id"])["result"]["provenance"]["input_fingerprint"] != \
        r1["provenance"]["input_fingerprint"]


def test_edge_list_graph_template(client, tmp_path: Path):
    pid = _project(client, "MS graph")["id"]
    f = _attach_path(client, pid, _csv(tmp_path / "edges.csv", "From,To\na,b\nb,c\nc,a\nc,d\n"))
    w = _from_template(client, pid, "edge_list_graph")
    job, run = _run(client, pid, w["id"], {"file": f["id"], "source_column": "From", "target_column": "To"})
    assert run["status"] == "completed", run
    build, central, cycles = run["steps"]
    assert central["depends_on"] == ["build"] and cycles["depends_on"] == ["build"]
    assert central["resolved_params"]["graph_result_id"] == build["record"]["ref"]
    cyc = _result(client, pid, cycles["record"]["ref"])
    assert cyc["result"]["kind"] == "graph_cycles" and _metrics(cyc)["graph.cycle_count"] == 1


def test_schedule_then_staffing_template(client):
    pid = _project(client, "MS schedule")["id"]
    m = client.post(f"{P}/{pid}/scheduling/models", json={"name": "Small", "problem": _small_problem()})
    assert m.status_code == 201, m.text
    w = _from_template(client, pid, "schedule_then_staffing")
    job, run = _run(client, pid, w["id"], {"schedule_model": m.json()["id"], "runs": 100, "seed": 3})
    assert run["status"] == "completed", run
    solve, absences = run["steps"]
    assert solve["record"]["kind"] == "schedule_run" and solve["figures"]["solve_status"] in ("optimal", "feasible")
    assert absences["resolved_params"]["definition"]["run_id"] == solve["record"]["ref"]
    sim = _result(client, pid, absences["record"]["ref"])
    assert sim["result"]["kind"] == "staffing" and sim["payload"]["run_id"] == solve["record"]["ref"]
    # An unknown model fails the solve and skips the simulation.
    job, run = _run(client, pid, w["id"], {"schedule_model": "scm_0000000000000000"})
    assert [s["status"] for s in run["steps"]] == ["failed", "skipped"]
    assert run["steps"][0]["error"]["code"] == "schedule_model_not_found"


def test_workbook_dependencies_template(client, tmp_path: Path):
    pid = _project(client, "MS workbook")["id"]
    path = tmp_path / "book.xlsx"
    wb = openpyxl.Workbook()
    a = wb.active
    a.title = "Input"
    b = wb.create_sheet("Calc")
    a["A1"], a["A2"] = 5, "=Calc!B1*2"
    b["A1"], b["B1"] = "=Input!A1+1", "=A1*3"
    wb.save(path)
    f = _attach_path(client, pid, path)
    w = _from_template(client, pid, "workbook_dependencies")
    job, run = _run(client, pid, w["id"], {"workbook": f["id"]})
    assert run["status"] == "completed", run
    xray, graph, cycles = run["steps"]
    assert xray["record"]["kind"] == "xray_record" and xray["figures"]["formulas"] == 3
    assert graph["depends_on"] == ["xray"]
    assert _metrics(_result(client, pid, cycles["record"]["ref"]))["graph.cycle_count"] == 1


# ---------------------------------------------------------------- cancellation
def test_cancel_records_the_run_as_cancelled(client):
    pid = _project(client, "MS cancel")["id"]
    slow = {"kind": "queue", "horizon": 20000, "servers": 1, "replications": 50, "seed": 1,
            "arrivals": {"kind": "interarrival", "distribution": {"kind": "exponential", "mean": 1.1}},
            "classes": [{"name": "job", "share": 1, "service": {"kind": "exponential", "mean": 1}}]}
    body = {"name": "Slow", "steps": [
        {"id": "slow", "operation": "simulation.run", "params": {"name": "Slow queue", "definition": slow}},
        {"id": "later", "operation": "rules.run", "params": {}}]}
    w = client.post(_wf(pid), json=body).json()
    job = client.post(f"{_wf(pid)}/{w['id']}/runs", json={}).json()
    deadline = time.monotonic() + 30
    while client.get(f"/api/v1/jobs/{job['id']}").json()["status"] == "queued" and time.monotonic() < deadline:
        time.sleep(0.02)
    client.post(f"/api/v1/jobs/{job['id']}/cancel")
    final = _poll(client, job["id"], timeout=60)
    assert final["status"] == "cancelled"
    run = client.get(f"{_wf(pid)}/{w['id']}/runs").json()[0]
    assert run["status"] == "cancelled" and run["steps_succeeded"] == 0
    detail = client.get(f"{_wf(pid)}/{w['id']}/runs/{run['id']}").json()
    assert [s["status"] for s in detail["steps"]] == ["cancelled", "cancelled"], detail["steps"][0]["error"]
    env = _result(client, pid, detail["result_id"])["result"]
    assert env["status"] == "cancelled"
    # The simulation itself stored nothing (a cancelled simulation is not stored).
    assert client.get(f"{P}/{pid}/results", params={"module": "simulation"}).json() == []

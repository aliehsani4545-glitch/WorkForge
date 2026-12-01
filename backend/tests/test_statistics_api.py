"""Statistics Lab API: columns, run jobs, results index storage with provenance, quality context, 404/422."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.storage.results_store import fingerprint_inputs

from .test_xray_api import P, _activity, _attach_path, _poll, _project


def _csv(path: Path) -> Path:
    rows = ["Id,Dept,Hours,Note"]
    hours = [30, 32, 35, None, 40, 38, 31, 33, 36, 39, 41, 29]
    for i, h in enumerate(hours, start=1):
        rows.append(f"{i},{'Ops' if i % 2 else 'Sales'},{'' if h is None else h},{'n/a' if i == 3 else 'ok'}")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def _run(client, pid: str, body: dict) -> dict:
    r = client.post(f"{P}/{pid}/statistics/runs", json=body)
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["kind"] == "statistics.run" and job["project_id"] == pid
    return _poll(client, job["id"])


def test_columns_endpoint(client, tmp_path):
    project = _project(client, "Stats")
    f = _attach_path(client, project["id"], _csv(tmp_path / "h.csv"))
    r = client.get(f"{P}/{project['id']}/files/{f['id']}/statistics/columns", params={"table_id": "data"})
    assert r.status_code == 200, r.text
    cols = {c["name"]: c for c in r.json()["columns"]}
    assert r.json()["row_count"] == 12
    assert cols["Hours"]["inferred_type"] == "integer" and cols["Hours"]["null_count"] == 1
    assert cols["Hours"]["numeric_count"] == 11 and cols["Note"]["numeric_count"] == 0
    assert client.get(f"{P}/{project['id']}/files/{f['id']}/statistics/columns").status_code == 422
    assert client.get(f"{P}/{project['id']}/files/pfl_0000000000000000/statistics/columns",
                      params={"table_id": "data"}).status_code == 404
    r = client.get(f"{P}/{project['id']}/files/{f['id']}/statistics/columns", params={"table_id": "nope"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "table_not_found"


def test_run_stores_result_with_provenance(client, tmp_path):
    project = _project(client, "Stats")
    pid = project["id"]
    path = _csv(tmp_path / "h.csv")
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    f = _attach_path(client, pid, path)
    body = {"file_id": f["id"], "table_id": "data", "analysis": "descriptive", "variables": ["Hours"]}
    job = _run(client, pid, body)
    assert job["status"] == "succeeded", job
    rid = job["result"]["result_id"]
    assert job["result"]["status"] == "completed"

    got = client.get(f"{P}/{pid}/results/{rid}").json()
    res, payload = got["result"], got["payload"]
    assert res["module"] == "statistics" and res["kind"] == "descriptive" and res["status"] == "completed"
    prov = res["provenance"]
    assert prov["engine"] == "statistics" and prov["deterministic"] is True and prov["seed"] is None
    assert prov["inputs"][0] == {"kind": "file", "ref": f["id"], "fingerprint": before, "label": "h.csv"}
    assert prov["parameters"]["variables"] == ["Hours"] and prov["parameters"]["analysis"] == "descriptive"
    assert prov["input_fingerprint"] == fingerprint_inputs(prov["inputs"], prov["parameters"], None)
    metrics = {m["key"]: m["value"] for m in res["metrics"]}
    hours = [30, 32, 35, 40, 38, 31, 33, 36, 39, 41, 29]
    assert metrics["Hours.n"] == 11 and metrics["Hours.missing"] == 1
    assert abs(metrics["Hours.mean"] - sum(hours) / 11) < 1e-12
    classes = {x["finding_class"] for x in res["findings"]}
    assert {"fact", "calculation", "limitation"} <= classes
    assert all(e["kind"] in ("file", "table", "column") for x in res["findings"] for e in x["evidence"])
    assert payload["analysis"] == "descriptive" and payload["sha256"] == before
    assert payload["quality_context"]["available"] is False
    json.dumps(payload, allow_nan=False)
    # Same inputs -> same fingerprint (reproducible); history lists both.
    rid2 = _run(client, pid, body)["result"]["result_id"]
    again = client.get(f"{P}/{pid}/results/{rid2}").json()
    assert again["result"]["provenance"]["input_fingerprint"] == prov["input_fingerprint"]
    assert again["result"]["metrics"] == res["metrics"]
    listed = client.get(f"{P}/{pid}/results", params={"module": "statistics"}).json()
    assert [x["id"] for x in listed] == [rid2, rid]
    assert any(a["action"] == "statistics.run" for a in _activity(client, pid))
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before  # the source is never modified


def test_quality_context_is_used(client, tmp_path):
    project = _project(client, "Stats")
    pid = project["id"]
    f = _attach_path(client, pid, _csv(tmp_path / "h.csv"))
    q = client.post(f"{P}/{pid}/files/{f['id']}/quality", json={"table_id": "data"})
    assert _poll(client, q.json()["id"])["status"] == "succeeded"
    job = _run(client, pid, {"file_id": f["id"], "table_id": "data", "analysis": "group_comparison",
                             "variables": ["Hours"], "group_by": ["Dept"]})
    payload = client.get(f"{P}/{pid}/results/{job['result']['result_id']}").json()["payload"]
    qc = payload["quality_context"]
    assert qc["available"] is True and qc["stale"] is False and qc["quality_id"].startswith("dqr_")
    assert any("Hours" in x["columns"] for x in qc["relevant_findings"])
    assert any(t["id"] == "welch_t" and t["assumptions"] for t in payload["tests"])


def test_not_computable_is_stored_and_unknown_column_fails(client, tmp_path):
    project = _project(client, "Stats")
    pid = project["id"]
    f = _attach_path(client, pid, _csv(tmp_path / "h.csv"))
    job = _run(client, pid, {"file_id": f["id"], "table_id": "data", "analysis": "distribution", "variables": ["Note"]})
    assert job["status"] == "succeeded" and job["result"]["status"] == "not_computable"
    res = client.get(f"{P}/{pid}/results/{job['result']['result_id']}").json()["result"]
    assert res["status"] == "not_computable" and "none of its values is a number" in res["status_explanation"]
    bad = _run(client, pid, {"file_id": f["id"], "table_id": "data", "analysis": "descriptive", "variables": ["Nope"]})
    assert bad["status"] == "failed" and bad["error"]["code"] == "column_not_found"


def test_validation_and_404(client, tmp_path):
    project = _project(client, "Stats")
    pid = project["id"]
    f = _attach_path(client, pid, _csv(tmp_path / "h.csv"))
    url = f"{P}/{pid}/statistics/runs"
    base = {"file_id": f["id"], "table_id": "data"}
    assert client.post(url, json={**base, "analysis": "correlation", "variables": ["Hours"]}).status_code == 422
    assert client.post(url, json={**base, "analysis": "nope", "variables": ["Hours"]}).status_code == 422
    assert client.post(url, json={**base, "analysis": "descriptive", "variables": ["Hours"],
                                  "options": {"alpha": 2}}).status_code == 422
    assert client.post(url, json={**base, "analysis": "descriptive", "variables": ["Hours"], "extra": 1}).status_code == 422
    assert client.post(url, json={**base, "file_id": "pfl_0000000000000000", "analysis": "descriptive",
                                  "variables": ["Hours"]}).status_code == 404
    assert client.post(f"{P}/prj_doesnotexist/statistics/runs",
                       json={**base, "analysis": "descriptive", "variables": ["Hours"]}).status_code == 404


def test_registry_lists_statistics_available(client):
    engines = {e["id"]: e for e in client.get("/api/v1/engines").json()}
    assert engines["statistics"]["status"] == "available" and "ols_regression" in engines["statistics"]["capabilities"]

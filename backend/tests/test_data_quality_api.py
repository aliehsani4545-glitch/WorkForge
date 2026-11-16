"""Data Intelligence API: tables, quality jobs and stored records, comparisons, cascade, registry."""

from __future__ import annotations

import hashlib
from pathlib import Path

import openpyxl

from app.engines.data_intelligence import analyze_quality
from app.engines.datasets import load_table
from app.models.data_quality import DataQualityRequest
from app.storage.db import connect

from .test_xray_api import P, _activity, _attach_path, _poll, _project


# ---------------------------------------------------------------- helpers
def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _quality_csv(path: Path) -> Path:
    """20 data rows: 3 missing Salary values, 1 outlier (Salary 1000) and one exact duplicate row."""
    lines = ["Id,Dept,Salary"]
    salaries = [50, 52, 51, 53, 49, 50, 52, 51, None, 50, 48, 1000, 51, None, 52, 50, 49, None, 51]
    for i, s in enumerate(salaries, start=1):
        lines.append(f"{i},{'Sales' if i % 2 else 'Ops'},{'' if s is None else s}")
    lines.append("1,Sales,50")  # exact duplicate of row Id=1
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _numeric_csv(path: Path, offset: float, n: int = 200) -> Path:
    rows = ["Value,Group"] + [f"{(i % 50) + offset},{'A' if i % 3 else 'B'}" for i in range(n)]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def _quality(client, project_id: str, file_id: str, body: dict) -> dict:
    r = client.post(f"{P}/{project_id}/files/{file_id}/quality", json=body)
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["kind"] == "data.quality" and job["project_id"] == project_id
    return _poll(client, job["id"])


def _quality_rows(services, project_id: str) -> int:
    with connect(services.layout.project_db(project_id)) as conn:
        return conn.execute("SELECT COUNT(*) FROM data_quality_records").fetchone()[0]


# ---------------------------------------------------------------- tables
def test_tables_endpoint(client, tmp_path):
    project = _project(client)
    csv = _attach_path(client, project["id"], _quality_csv(tmp_path / "q.csv"))
    assert client.get(f"{P}/{project['id']}/files/{csv['id']}/tables").json() == ["data"]

    wb = openpyxl.Workbook()
    wb.active.title = "Staff"
    wb.active.append(["a", "b"])
    wb.active.append([1, 2])
    wb.create_sheet("Depts").append(["x"])
    path = tmp_path / "book.xlsx"
    wb.save(path)
    book = _attach_path(client, project["id"], path)
    tables = client.get(f"{P}/{project['id']}/files/{book['id']}/tables").json()
    assert any("Staff" in t for t in tables) and any("Depts" in t for t in tables)

    assert client.get(f"{P}/{project['id']}/files/pfl_0000000000000000/tables").status_code == 404
    assert client.get(f"{P}/prj_doesnotexist/files/{csv['id']}/tables").status_code == 404


# ---------------------------------------------------------------- quality
def test_quality_job_stores_record(client, tmp_path):
    project = _project(client, "DQ")
    path = _quality_csv(tmp_path / "q.csv")
    before = _sha(path)
    f = _attach_path(client, project["id"], path)
    url = f"{P}/{project['id']}/files/{f['id']}/quality"

    r = client.get(url, params={"table_id": "data"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_analyzed"
    assert client.get(url).status_code == 422  # table_id required

    job = _quality(client, project["id"], f["id"], {"table_id": "data"})
    assert job["status"] == "succeeded", job
    qid = job["result"]["quality_id"]
    assert job["result"] == {"quality_id": qid, "file_id": f["id"], "table_id": "data"}
    assert qid.startswith("dqr_") and len(qid) == 20

    rec = client.get(url, params={"table_id": "data"}).json()
    assert rec["quality_id"] == qid and rec["file_id"] == f["id"] and rec["table_id"] == "data"
    assert rec["project_id"] == project["id"] and rec["sha256"] == before
    rep = rec["report"]
    assert rep["row_count"] == 20 and rep["column_count"] == 3
    salary = next(c for c in rep["columns"] if c["name"] == "Salary")
    assert salary["null_count"] == 3
    assert rep["duplicates"]["duplicate_row_count"] == 1
    outl = next(o for o in rep["outliers"] if o["column"] == "Salary")
    assert outl["outlier_row_indices"] == [11] and outl["example_values"] == [1000.0]

    # identical to calling the engine directly (except timing)
    direct = analyze_quality(load_table(path, "data"), DataQualityRequest(table_id="data")).model_dump(mode="json")
    rep.pop("elapsed_ms"), direct.pop("elapsed_ms")
    assert rep == direct

    events = [e for e in _activity(client, project["id"]) if e["action"] == "data.quality"]
    assert len(events) == 1 and events[0]["target"] == f["id"]
    d = events[0]["details"]
    assert d["quality_id"] == qid and d["table_id"] == "data" and d["sha256"] == before
    sev = {}
    for finding in rep["findings"]:
        sev[finding["severity"]] = sev.get(finding["severity"], 0) + 1
    assert {k: v for k, v in d["findings_by_severity"].items() if v} == sev
    assert _sha(path) == before


def test_quality_latest_per_table_and_parameters(client, tmp_path):
    project = _project(client)
    f = _attach_path(client, project["id"], _quality_csv(tmp_path / "q.csv"))
    first = _quality(client, project["id"], f["id"], {"table_id": "data"})
    second = _quality(client, project["id"], f["id"], {"table_id": "data", "duplicate_key_columns": ["Id"],
                                                       "outlier_method": "mad"})
    assert first["status"] == second["status"] == "succeeded"
    rec = client.get(f"{P}/{project['id']}/files/{f['id']}/quality", params={"table_id": "data"}).json()
    assert rec["quality_id"] == second["result"]["quality_id"]
    assert rec["request"]["outlier_method"] == "mad"
    assert rec["report"]["duplicates"]["key_columns"] == ["Id"]
    r = client.get(f"{P}/{project['id']}/files/{f['id']}/quality", params={"table_id": "sheet:Other"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_analyzed"


def test_quality_errors(client, tmp_path):
    project = _project(client)
    f = _attach_path(client, project["id"], _quality_csv(tmp_path / "q.csv"))
    job = _quality(client, project["id"], f["id"], {"table_id": "sheet:Nope"})
    assert job["status"] == "failed" and job["error"]["code"] == "table_not_found"
    job = _quality(client, project["id"], f["id"], {"table_id": "data", "duplicate_key_columns": ["Nope"]})
    assert job["status"] == "failed" and job["error"]["code"] == "unknown_column"
    assert _quality_rows(client.app.state.services, project["id"]) == 0
    r = client.post(f"{P}/{project['id']}/files/{f['id']}/quality", json={})
    assert r.status_code == 422
    r = client.post(f"{P}/{project['id']}/files/pfl_0000000000000000/quality", json={"table_id": "data"})
    assert r.status_code == 404


# ---------------------------------------------------------------- compare
def test_compare_job_detects_drift(client, tmp_path):
    project = _project(client)
    base_path = _numeric_csv(tmp_path / "base.csv", 0)
    cur_path = _numeric_csv(tmp_path / "cur.csv", 40)
    shas = (_sha(base_path), _sha(cur_path))
    base = _attach_path(client, project["id"], base_path)
    cur = _attach_path(client, project["id"], cur_path)
    body = {"baseline": {"file_id": base["id"], "table_id": "data"},
            "current": {"file_id": cur["id"], "table_id": "data"}}
    r = client.post(f"{P}/{project['id']}/datasets/compare", json=body)
    assert r.status_code == 202, r.text
    assert r.json()["kind"] == "data.compare"
    job = _poll(client, r.json()["id"])
    assert job["status"] == "succeeded", job
    res = job["result"]
    assert res["baseline_rows"] == res["current_rows"] == 200 and res["alpha"] == 0.05
    value = next(d for d in res["drift"] if d["column"] == "Value")
    assert value["test"] == "ks_2samp" and value["p_value"] < 0.05
    assert any(fd["category"] == "drift" and "Value" in fd["columns"] for fd in res["findings"])

    events = [e for e in _activity(client, project["id"]) if e["action"] == "data.compare"]
    assert len(events) == 1 and events[0]["target"] == base["id"]
    assert events[0]["details"]["current"] == {"file_id": cur["id"], "table_id": "data"}
    assert (events[0]["details"]["baseline_sha256"], events[0]["details"]["current_sha256"]) == shas
    assert (_sha(base_path), _sha(cur_path)) == shas


def test_compare_validation(client, tmp_path):
    project = _project(client)
    other = _project(client, "Other")
    mine = _attach_path(client, project["id"], _numeric_csv(tmp_path / "a.csv", 0))
    foreign = _attach_path(client, other["id"], _numeric_csv(tmp_path / "b.csv", 0))
    url = f"{P}/{project['id']}/datasets/compare"
    body = {"baseline": {"file_id": mine["id"], "table_id": "data"},
            "current": {"file_id": foreign["id"], "table_id": "data"}}
    assert client.post(url, json=body).status_code == 404
    body["current"] = body["baseline"]
    assert client.post(url, json={**body, "alpha": 1.5}).status_code == 422


# ---------------------------------------------------------------- detach
def test_detach_cascades_quality_records(client, services, tmp_path):
    project = _project(client)
    path = _quality_csv(tmp_path / "q.csv")
    before = _sha(path)
    f = _attach_path(client, project["id"], path)
    keep = _attach_path(client, project["id"], _quality_csv(tmp_path / "keep.csv"))
    assert _quality(client, project["id"], f["id"], {"table_id": "data"})["status"] == "succeeded"
    assert _quality(client, project["id"], f["id"], {"table_id": "data"})["status"] == "succeeded"
    assert _quality(client, project["id"], keep["id"], {"table_id": "data"})["status"] == "succeeded"
    assert _quality_rows(services, project["id"]) == 3
    assert client.delete(f"{P}/{project['id']}/files/{f['id']}").status_code == 200
    assert _quality_rows(services, project["id"]) == 1
    assert client.get(f"{P}/{project['id']}/files/{keep['id']}/quality",
                      params={"table_id": "data"}).status_code == 200
    assert path.exists() and _sha(path) == before


def test_detach_during_quality_fails_job(client, services, tmp_path, monkeypatch):
    import threading

    import app.storage.quality_store as store

    project = _project(client)
    f = _attach_path(client, project["id"], _quality_csv(tmp_path / "q.csv"))
    started, release = threading.Event(), threading.Event()
    real = store.analyze_quality

    def slow(*args, **kwargs):
        started.set()
        assert release.wait(10)
        return real(*args, **kwargs)

    monkeypatch.setattr(store, "analyze_quality", slow)
    r = client.post(f"{P}/{project['id']}/files/{f['id']}/quality", json={"table_id": "data"})
    assert r.status_code == 202
    assert started.wait(10)
    assert client.delete(f"{P}/{project['id']}/files/{f['id']}").status_code == 200
    release.set()
    job = _poll(client, r.json()["id"])
    assert job["status"] == "failed" and job["error"]["code"] == "file_detached"
    assert _quality_rows(services, project["id"]) == 0
    assert "data.quality" not in [e["action"] for e in _activity(client, project["id"])]


# ---------------------------------------------------------------- registry
def test_registry_marks_data_intelligence_available(client):
    engines = {e["id"]: e for e in client.get("/api/v1/engines").json()}
    di = engines["data_intelligence"]
    assert di["status"] == "available"
    assert {"missing_value_analysis", "duplicate_detection", "outlier_detection_iqr",
            "dataset_comparison"} <= set(di["capabilities"])

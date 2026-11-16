"""Workbook X-Ray API: analysis jobs, stored records, pattern comparison, diff jobs, cascade."""

from __future__ import annotations

import hashlib
import threading
import time
from pathlib import Path

import openpyxl

from app.storage.db import connect

P = "/api/v1/projects"
TERMINAL = {"succeeded", "failed", "cancelled"}


# ---------------------------------------------------------------- helpers
def _schedule_book(path: Path, g24: str = "=SUM(B24:E24)") -> Path:
    """G4:G33 = SUM(Bn:Fn), except G24 (the classic missed-column inconsistency)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Schedule"
    ws.append(["Week", "Mon", "Tue", "Wed", "Thu", "Fri", "Total"])
    for r in range(4, 34):
        ws[f"A{r}"] = f"W{r}"
        for c in "BCDEF":
            ws[f"{c}{r}"] = r
        ws[f"G{r}"] = g24 if r == 24 else f"=SUM(B{r}:F{r})"
    wb.save(path)
    return path


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _poll(client, job_id: str, timeout: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] in TERMINAL:
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} did not finish")


def _project(client, name: str = "XRay") -> dict:
    r = client.post(P, json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()


def _attach_path(client, project_id: str, path: Path) -> dict:
    g = client.post("/api/v1/files/grants", json={"path": str(path)})
    assert g.status_code == 201, g.text
    r = client.post(f"{P}/{project_id}/files", json={"grant_id": g.json()["grant_id"]})
    assert r.status_code == 201, r.text
    return r.json()


def _xray(client, project_id: str, file_id: str, body: dict | None = None) -> dict:
    r = client.post(f"{P}/{project_id}/files/{file_id}/xray", json=body)
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["kind"] == "workbook.xray" and job["project_id"] == project_id
    return _poll(client, job["id"])


def _activity(client, project_id: str) -> list[dict]:
    return client.get(f"{P}/{project_id}/activity").json()


def _xray_rows(services, project_id: str) -> int:
    with connect(services.layout.project_db(project_id)) as conn:
        return conn.execute("SELECT COUNT(*) FROM workbook_xrays").fetchone()[0]


# ---------------------------------------------------------------- analysis
def test_xray_job_stores_record_and_flags_g24(client, tmp_path):
    project = _project(client)
    path = _schedule_book(tmp_path / "schedule.xlsx")
    before = _sha(path)
    f = _attach_path(client, project["id"], path)

    r = client.get(f"{P}/{project['id']}/files/{f['id']}/xray")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_analyzed"

    job = _xray(client, project["id"], f["id"])
    assert job["status"] == "succeeded", job
    xray_id = job["result"]["xray_id"]
    assert job["result"] == {"xray_id": xray_id, "file_id": f["id"]}
    assert xray_id.startswith("xry_") and len(xray_id) == 20

    rec = client.get(f"{P}/{project['id']}/files/{f['id']}/xray").json()
    assert rec["xray_id"] == xray_id and rec["file_id"] == f["id"]
    assert rec["project_id"] == project["id"]
    assert rec["sha256"] == before == rec["xray"]["sha256"]
    assert rec["parameters"] == {"max_formulas": 100_000, "min_neighbors": 2}
    assert rec["xray"]["formula_count"] == 30
    assert [(i["sheet"], i["cell"]) for i in rec["xray"]["inconsistencies"]] == [("Schedule", "G24")]

    events = [e for e in _activity(client, project["id"]) if e["action"] == "workbook.xray"]
    assert len(events) == 1 and events[0]["target"] == f["id"]
    assert events[0]["details"] == {"xray_id": xray_id, "sha256": before, "formula_count": 30,
                                    "inconsistency_count": 1, "cycle_count": 0,
                                    "broken_reference_count": 0}
    assert _sha(path) == before  # the original is never modified


def test_xray_parameters_and_latest_record(client, tmp_path):
    project = _project(client)
    f = _attach_path(client, project["id"], _schedule_book(tmp_path / "s.xlsx"))
    first = _xray(client, project["id"], f["id"])
    second = _xray(client, project["id"], f["id"], {"max_formulas": 5, "min_neighbors": 3})
    assert first["status"] == second["status"] == "succeeded"
    rec = client.get(f"{P}/{project['id']}/files/{f['id']}/xray").json()
    assert rec["xray_id"] == second["result"]["xray_id"]
    assert rec["parameters"] == {"max_formulas": 5, "min_neighbors": 3}
    assert rec["xray"]["formulas_truncated"] is True

    # the pattern endpoint uses the latest record; G24 was not kept in the truncated list
    r = client.get(f"{P}/{project['id']}/files/{f['id']}/xray/pattern",
                   params={"sheet": "Schedule", "cell": "G24"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "formulas_truncated"

    r = client.post(f"{P}/{project['id']}/files/{f['id']}/xray", json={"min_neighbors": 0})
    assert r.status_code == 422


def test_pattern_endpoint(client, tmp_path):
    project = _project(client)
    f = _attach_path(client, project["id"], _schedule_book(tmp_path / "s.xlsx"))
    url = f"{P}/{project['id']}/files/{f['id']}/xray/pattern"

    r = client.get(url, params={"sheet": "Schedule", "cell": "G24"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_analyzed"

    assert _xray(client, project["id"], f["id"])["status"] == "succeeded"
    g24 = client.get(url, params={"sheet": "Schedule", "cell": "G24"})
    assert g24.status_code == 200, g24.text
    g24 = g24.json()
    assert g24["exists"] is True and g24["formula"] == "=SUM(B24:E24)"
    assert g24["differs_from_column_majority"] is True
    assert g24["flagged_inconsistency"]["cell"] == "G24"

    g10 = client.get(url, params={"sheet": "schedule", "cell": "g10"}).json()
    assert g10["differs_from_column_majority"] is False
    assert g10["flagged_inconsistency"] is None

    for bad in ("G", "24", "G24:G25", "Schedule!G24", "ABCD1", "G12345678", "=1"):
        r = client.get(url, params={"sheet": "Schedule", "cell": bad})
        assert r.status_code == 422, bad
    assert client.get(url, params={"cell": "G24"}).status_code == 422  # sheet required
    r = client.get(url, params={"sheet": "Nope", "cell": "G24"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "sheet_not_found"


def test_unsupported_format_and_not_found(client, tmp_path):
    project = _project(client)
    csv = tmp_path / "data.csv"
    csv.write_text("a,b\n1,2\n", encoding="utf-8")
    f = _attach_path(client, project["id"], csv)
    jobs_before = client.get("/api/v1/jobs").json()

    r = client.post(f"{P}/{project['id']}/files/{f['id']}/xray")
    assert r.status_code == 422 and r.json()["error"]["code"] == "unsupported_format"
    assert client.get("/api/v1/jobs").json() == jobs_before  # no job was submitted

    r = client.get(f"{P}/{project['id']}/files/{f['id']}/xray")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_analyzed"
    assert client.post(f"{P}/{project['id']}/files/pfl_0000000000000000/xray").status_code == 404
    assert client.get(f"{P}/{project['id']}/files/bogus/xray").status_code == 404
    assert client.post(f"{P}/prj_doesnotexist/files/{f['id']}/xray").status_code == 404


def test_invalid_workbook_fails_job(client, tmp_path):
    project = _project(client)
    bad = tmp_path / "broken.xlsx"
    bad.write_bytes(b"not a zip file")
    f = _attach_path(client, project["id"], bad)
    job = _xray(client, project["id"], f["id"])
    assert job["status"] == "failed" and job["error"]["code"] not in ("internal_error", None)
    assert client.get(f"{P}/{project['id']}/files/{f['id']}/xray").status_code == 404


# ---------------------------------------------------------------- diff
def test_diff_job_reports_changed_cell(client, tmp_path):
    project = _project(client)
    left_path = _schedule_book(tmp_path / "left.xlsx")
    right_path = _schedule_book(tmp_path / "right.xlsx", g24="=SUM(B24:F24)")
    shas = (_sha(left_path), _sha(right_path))
    left = _attach_path(client, project["id"], left_path)
    right = _attach_path(client, project["id"], right_path)

    r = client.post(f"{P}/{project['id']}/xray/diff",
                    json={"left_file_id": left["id"], "right_file_id": right["id"]})
    assert r.status_code == 202, r.text
    assert r.json()["kind"] == "workbook.diff"
    job = _poll(client, r.json()["id"])
    assert job["status"] == "succeeded", job
    diff = job["result"]
    assert diff["left_sha256"] == shas[0] and diff["right_sha256"] == shas[1]
    assert diff["formulas_changed"] == 1 and diff["formulas_added"] == diff["formulas_removed"] == 0
    assert [(c["sheet"], c["cell"], c["left"], c["right"]) for c in diff["changes"]] == [
        ("Schedule", "G24", "=SUM(B24:E24)", "=SUM(B24:F24)")]

    events = [e for e in _activity(client, project["id"]) if e["action"] == "workbook.diff"]
    assert len(events) == 1 and events[0]["target"] == left["id"]
    assert events[0]["details"]["right_file_id"] == right["id"]
    assert events[0]["details"]["formulas_changed"] == 1
    assert (_sha(left_path), _sha(right_path)) == shas


def test_diff_validation(client, tmp_path):
    project = _project(client)
    other = _project(client, "Other")
    wb = _attach_path(client, project["id"], _schedule_book(tmp_path / "a.xlsx"))
    foreign = _attach_path(client, other["id"], _schedule_book(tmp_path / "b.xlsx"))
    csv = tmp_path / "c.csv"
    csv.write_text("a\n1\n", encoding="utf-8")
    csv_file = _attach_path(client, project["id"], csv)
    url = f"{P}/{project['id']}/xray/diff"

    r = client.post(url, json={"left_file_id": wb["id"], "right_file_id": foreign["id"]})
    assert r.status_code == 404
    r = client.post(url, json={"left_file_id": csv_file["id"], "right_file_id": wb["id"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "unsupported_format"
    assert client.post(url, json={"left_file_id": wb["id"]}).status_code == 422


# ---------------------------------------------------------------- detach
def test_detach_cascades_xray_records(client, services, tmp_path):
    project = _project(client)
    path = _schedule_book(tmp_path / "s.xlsx")
    before = _sha(path)
    f = _attach_path(client, project["id"], path)
    keep = _attach_path(client, project["id"], _schedule_book(tmp_path / "keep.xlsx"))
    assert _xray(client, project["id"], f["id"])["status"] == "succeeded"
    assert _xray(client, project["id"], f["id"])["status"] == "succeeded"
    assert _xray(client, project["id"], keep["id"])["status"] == "succeeded"
    assert _xray_rows(services, project["id"]) == 3

    assert client.delete(f"{P}/{project['id']}/files/{f['id']}").status_code == 200
    assert _xray_rows(services, project["id"]) == 1
    assert client.get(f"{P}/{project['id']}/files/{keep['id']}/xray").status_code == 200
    assert path.exists() and _sha(path) == before


def test_detach_during_xray_fails_job(client, services, tmp_path, monkeypatch):
    import app.storage.xray_store as store

    project = _project(client)
    f = _attach_path(client, project["id"], _schedule_book(tmp_path / "s.xlsx"))
    started, release = threading.Event(), threading.Event()
    real = store.analyze_workbook

    def slow(*args, **kwargs):
        started.set()
        assert release.wait(10)
        return real(*args, **kwargs)

    monkeypatch.setattr(store, "analyze_workbook", slow)
    r = client.post(f"{P}/{project['id']}/files/{f['id']}/xray")
    assert r.status_code == 202
    assert started.wait(10)
    assert client.delete(f"{P}/{project['id']}/files/{f['id']}").status_code == 200
    release.set()
    job = _poll(client, r.json()["id"])
    assert job["status"] == "failed" and job["error"]["code"] == "file_detached"
    assert _xray_rows(services, project["id"]) == 0
    assert "workbook.xray" not in [e["action"] for e in _activity(client, project["id"])]


# ---------------------------------------------------------------- registry
def test_registry_marks_workbook_xray_available(client):
    engines = {e["id"]: e for e in client.get("/api/v1/engines").json()}
    xr = engines["workbook_xray"]
    assert xr["status"] == "available"
    assert {"inconsistency_detection", "formula_pattern_comparison", "workbook_formula_diff"} <= set(
        xr["capabilities"])

"""Focused X-Ray analysis through the API: run, list, cancel and resume, a changed file, stale results, migration.
All workbooks are generated synthetic fixtures; the workbook is never written by WorkForge."""

from __future__ import annotations

from pathlib import Path

import openpyxl

from app.jobs.context import JobCancelled
from app.storage.db import connect, migrate, user_version
from app.storage.migrations import PROJECT_MIGRATIONS
from tests.test_xray_api import P, _activity, _attach_path, _poll, _project, _schedule_book, _sha, _xray


def _book(tmp_path: Path) -> Path:
    path = _schedule_book(tmp_path / "Fokus.xlsx")
    wb = openpyxl.load_workbook(path)
    out = wb.create_sheet("Summary")
    out["A1"] = "=SUM(Schedule!G4:G33)"
    out["A2"] = "=A1/2"
    wb.save(path)
    return path


def _setup(client, tmp_path: Path, name: str = "Focus") -> tuple[str, str, Path]:
    path = _book(tmp_path)
    pid = _project(client, name)["id"]
    fid = _attach_path(client, pid, path)["id"]
    assert _xray(client, pid, fid)["status"] == "succeeded"
    return pid, fid, path


def _focus(client, pid: str, fid: str, body: dict) -> dict:
    r = client.post(f"{P}/{pid}/files/{fid}/xray/focus", json=body)
    assert r.status_code == 202, r.text
    assert r.json()["kind"] == "workbook.xray.focus"
    return _poll(client, r.json()["id"], timeout=60)


def test_focus_runs_lists_and_never_writes_the_workbook(client, tmp_path):
    pid, fid, path = _setup(client, tmp_path)
    before = _sha(path)
    job = _focus(client, pid, fid, {"targets": ["Schedule", "Summary!A1:A2"]})
    assert job["status"] == "succeeded", job
    focus_id = job["result"]["focus_id"]
    rec = client.get(f"{P}/{pid}/files/{fid}/xray/focus/{focus_id}").json()
    assert rec["status"] == "complete" and not rec["stale"] and rec["pending_units"] == []
    cov = rec["coverage"]
    assert cov["analysed"] + cov["approximate"] + cov["not_analysed"] == cov["target_formula_cells"] > 0
    assert cov["fraction_analysed"] == 1.0 and rec["targets_resolved"][1] == "Summary!A1:A2"
    summary = next(u for u in rec["units"] if u["sheet"] == "Summary")
    assert summary["upstream_by_sheet"].get("Schedule", 0) >= 30 and summary["downstream_formulas"] == 0
    assert "index" in rec["method"]
    listed = client.get(f"{P}/{pid}/files/{fid}/xray/focus").json()
    assert [r["focus_id"] for r in listed] == [focus_id]
    # the same request again does not recompute anything
    again = _focus(client, pid, fid, {"targets": ["Schedule", "Summary!A1:A2"]})
    assert again["result"] == {"focus_id": focus_id, "file_id": fid, "resumed": False, "already_complete": True}
    assert _sha(path) == before
    focus_events = [a for a in _activity(client, pid) if a["action"] == "workbook.xray.focus"]
    assert len(focus_events) == 1 and focus_events[0]["target"] == fid      # the repeat did no work and no audit


def test_cancelled_focus_keeps_finished_units_and_resumes(client, tmp_path, monkeypatch):
    from app.engines.workbook_xray import focus as F

    pid, fid, _path = _setup(client, tmp_path, "Focus resume")
    real = F.analyze_unit
    calls = {"n": 0}

    def cancel_after_first(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] > 1:
            raise JobCancelled()
        return real(*args, **kwargs)

    monkeypatch.setattr(F, "analyze_unit", cancel_after_first)
    body = {"targets": ["Schedule"], "unit_size": 100}
    job = _focus(client, pid, fid, {**body, "targets": ["Schedule", "Summary"]})
    assert job["status"] == "cancelled"
    [rec] = client.get(f"{P}/{pid}/files/{fid}/xray/focus").json()
    assert rec["status"] == "partial" and len(rec["units"]) == 1 and len(rec["pending_units"]) == 1
    assert rec["coverage"]["not_analysed"] > 0 and rec["coverage"]["units_done"] == 1
    monkeypatch.setattr(F, "analyze_unit", real)
    job = _focus(client, pid, fid, {**body, "targets": ["Schedule", "Summary"]})
    assert job["status"] == "succeeded" and job["result"]["resumed"] is True
    rec2 = client.get(f"{P}/{pid}/files/{fid}/xray/focus/{rec['focus_id']}").json()
    assert rec2["status"] == "complete" and rec2["pending_units"] == [] and len(rec2["units"]) == 2
    assert rec2["units"][0] == rec["units"][0]          # the finished unit was kept, not recomputed
    assert rec2["coverage"]["not_analysed"] == 0


def test_changed_file_is_refused(client, tmp_path):
    pid, fid, path = _setup(client, tmp_path, "Focus changed")
    wb = openpyxl.load_workbook(path)
    wb["Summary"]["A3"] = "=A2+1"                      # the user edits the workbook after the X-Ray
    wb.save(path)
    job = _focus(client, pid, fid, {"targets": ["Summary"]})
    assert job["status"] == "failed" and job["error"]["code"] == "file_changed"
    assert client.get(f"{P}/{pid}/files/{fid}/xray/focus").json() == []


def test_new_xray_marks_older_focus_results_stale(client, tmp_path):
    pid, fid, _path = _setup(client, tmp_path, "Focus stale")
    old = _focus(client, pid, fid, {"targets": ["Summary"]})["result"]["focus_id"]
    assert _xray(client, pid, fid)["status"] == "succeeded"
    listed = {r["focus_id"]: r for r in client.get(f"{P}/{pid}/files/{fid}/xray/focus").json()}
    assert listed[old]["stale"] is True
    new = _focus(client, pid, fid, {"targets": ["Summary"]})["result"]
    assert new["focus_id"] != old and new["resumed"] is False


def test_invalid_target_and_unknown_focus(client, tmp_path):
    pid, fid, _path = _setup(client, tmp_path, "Focus invalid")
    r = client.post(f"{P}/{pid}/files/{fid}/xray/focus", json={"targets": ["No such sheet"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_target"
    assert client.post(f"{P}/{pid}/files/{fid}/xray/focus", json={"targets": []}).status_code == 422
    r = client.get(f"{P}/{pid}/files/{fid}/xray/focus/xfc_0000000000000000")
    assert r.status_code == 404 and r.json()["error"]["code"] == "focus_not_found"


def test_focus_needs_an_xray(client, tmp_path):
    path = _book(tmp_path)
    pid = _project(client, "Focus none")["id"]
    fid = _attach_path(client, pid, path)["id"]
    r = client.post(f"{P}/{pid}/files/{fid}/xray/focus", json={"targets": ["Summary"]})
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_analyzed"


def test_migration_v19_upgrades_a_v18_project_database(tmp_path):
    db = tmp_path / "project.sqlite"
    with connect(db) as conn:
        migrate(conn, PROJECT_MIGRATIONS[:18])
        assert user_version(conn) == 18
        migrate(conn, PROJECT_MIGRATIONS)
        assert user_version(conn) == len(PROJECT_MIGRATIONS) == 19
        cols = [r[1] for r in conn.execute("PRAGMA table_info(xray_focus)").fetchall()]
        assert cols == ["id", "xray_id", "file_id", "request_key", "created_at", "updated_at", "status", "record"]
        fks = {r[2] for r in conn.execute("PRAGMA foreign_key_list(xray_focus)").fetchall()}
        assert fks == {"workbook_xrays", "project_files"}


def test_export_lists_focus_runs_with_their_own_coverage_and_keeps_partial_warnings(client, tmp_path, monkeypatch):
    import io

    from openpyxl import load_workbook

    from app.engines.workbook_xray import focus as F
    from tests.test_analysis_export_api import _content, _export

    pid, fid, _path = _setup(client, tmp_path, "Focus export")
    real = F.analyze_unit
    calls = {"n": 0}

    def cancel_after_first(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] > 1:
            raise JobCancelled()
        return real(*args, **kwargs)

    monkeypatch.setattr(F, "analyze_unit", cancel_after_first)
    assert _focus(client, pid, fid, {"targets": ["Schedule", "Summary"], "unit_size": 100})["status"] == "cancelled"
    monkeypatch.setattr(F, "analyze_unit", real)
    [rec] = client.get(f"{P}/{pid}/files/{fid}/xray/focus").json()
    before = client.get(f"{P}/{pid}/files/{fid}/xray").json()["xray"]["analysis"]["complete"]
    job = _export(client, pid, {"module": "workbook_xray", "source": {"kind": "xray", "file_id": fid}, "format": "xlsx"})
    data, meta = _content(client, pid, job["result"]["export_id"])
    assert meta["analysis_complete"] == before                     # a focus run never changes the X-Ray's completeness
    wb = load_workbook(io.BytesIO(data), read_only=True)
    runs = list(wb["Focused analysis runs"].iter_rows(values_only=True))
    assert len(runs) == 2 and runs[1][0] == rec["focus_id"] and runs[1][1] == "partial"
    assert runs[1][7] == rec["coverage"]["not_analysed"] > 0
    units = list(wb["Focused analysis units"].iter_rows(values_only=True))
    assert len(units) == 1 + len(rec["units"])
    text = " ".join(str(c) for r in wb["Report"].iter_rows(values_only=True) for c in r if c is not None)
    assert f"focused analysis {rec['focus_id']} is partial" in text

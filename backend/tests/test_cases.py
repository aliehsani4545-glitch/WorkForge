"""Analytical cases: pinned references with server-computed fingerprints, permanent versions, honest resolution."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from app.storage.db import connect, migrate, user_version
from app.storage.migrations import PROJECT_MIGRATIONS

from .test_risk_register import _insert_file, _structure_record
from .test_xray_api import P, _project


def test_upgrade_from_v14_adds_case_tables(tmp_path: Path) -> None:
    db = tmp_path / "p.sqlite"
    with connect(db) as conn:
        migrate(conn, PROJECT_MIGRATIONS[:14])
        assert user_version(conn) == 14
        migrate(conn, PROJECT_MIGRATIONS)
        assert user_version(conn) == len(PROJECT_MIGRATIONS) >= 15
        conn.execute("INSERT INTO analysis_cases (id, name, created_at, updated_at, latest_version) "
                     "VALUES ('cas_0000000000000001', 'c', 't', 't', 1)")
        conn.execute("INSERT INTO case_versions (id, case_id, version, created_at, content_hash, record) "
                     "VALUES ('csv_1', 'cas_0000000000000001', 1, 't', 'h', '{}')")
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            conn.execute("UPDATE case_versions SET note = 'x'")
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            conn.execute("DELETE FROM case_versions")


def _setup(client, services):
    pid = _project(client, "Cases")["id"]
    with services.project_dbs.connect(pid) as conn:
        _insert_file(conn, "pf_1", "Plan.xlsx", "xlsx")
        conn.execute("UPDATE project_files SET sha256 = ? WHERE id = 'pf_1'", ("a" * 64,))
        _insert_file(conn, "pf_2", "data.csv", "csv")
        conn.commit()
    return pid


def test_case_lifecycle_pins_versions_and_resolves(client, services):
    pid = _setup(client, services)
    base = f"{P}/{pid}/cases"
    forged = client.post(base, json={"name": "x", "refs": [{"kind": "file", "ref": "pf_1", "fingerprint": "f" * 64}]})
    assert forged.status_code == 422  # fingerprints are computed by the server, never accepted from the client
    r = client.post(base, json={"name": "Spring review", "refs": [
        {"kind": "file", "ref": "pf_1", "role": "baseline"},
        {"kind": "table", "ref": "pf_2", "table_id": "Sheet1"},
        {"kind": "file", "ref": "pf_2"}]})
    assert r.status_code == 201, r.text
    d = r.json()
    cid = d["case"]["id"]
    assert d["case"]["latest_version"] == 1 and d["version"]["parent_id"] is None
    pins = {(x["kind"], x["ref"]): x for x in d["version"]["refs"]}
    assert pins[("file", "pf_1")]["fingerprint"] == "a" * 64 and pins[("file", "pf_1")]["label"] == "Plan.xlsx"
    assert pins[("file", "pf_2")]["fingerprint"] is None  # never inspected: no fingerprint, not invented
    assert d["counts"] == {"present": 3, "changed": 0, "missing": 0}

    # the file is re-inspected with a different hash: reported as changed, never silently re-pinned
    with services.project_dbs.connect(pid) as conn:
        conn.execute("UPDATE project_files SET sha256 = ? WHERE id = 'pf_1'", ("b" * 64,))
        conn.commit()
    d = client.get(f"{base}/{cid}").json()
    changed = [x for x in d["resolved"] if x["status"] == "changed"]
    assert len(changed) == 1 and changed[0]["ref"]["fingerprint"] == "a" * 64 and changed[0]["current_fingerprint"] == "b" * 64

    # version 2 accepts the new state; version 1 stays readable with its original pins
    v2 = client.post(f"{base}/{cid}/versions", json={"refs": [{"kind": "file", "ref": "pf_1"}],
                                                      "note": "Accept re-inspected plan", "expected_version": 1})
    assert v2.status_code == 201, v2.text
    v2 = v2.json()
    assert v2["version"]["version"] == 2 and v2["version"]["parent_id"] == d["version"]["id"]
    assert v2["counts"] == {"present": 1, "changed": 0, "missing": 0}
    assert [v["version"] for v in v2["versions"]] == [2, 1]
    old = client.get(f"{base}/{cid}", params={"version": 1}).json()
    assert len(old["version"]["refs"]) == 3 and old["counts"]["changed"] == 1
    stale = client.post(f"{base}/{cid}/versions", json={"refs": [], "note": "x", "expected_version": 1})
    assert stale.status_code == 409

    # archive (cases are never deleted); archived cases are hidden unless asked for
    assert client.patch(f"{base}/{cid}", json={"archived": True}).json()["archived"] is True
    assert client.get(base).json() == []
    assert [c["id"] for c in client.get(base, params={"include_archived": True}).json()] == [cid]
    assert client.request("DELETE", f"{base}/{cid}").status_code == 405


def test_invalid_references_are_refused(client, services):
    pid = _setup(client, services)
    base = f"{P}/{pid}/cases"
    for refs, code in [([{"kind": "file", "ref": "pf_404"}], "case_ref_not_found"),
                       ([{"kind": "table", "ref": "pf_1"}], "case_ref_invalid"),
                       ([{"kind": "file", "ref": "pf_1", "table_id": "x"}], "case_ref_invalid"),
                       ([{"kind": "file", "ref": "pf_1"}, {"kind": "file", "ref": "pf_1"}], "case_ref_duplicate")]:
        r = client.post(base, json={"name": "x", "refs": refs})
        assert r.status_code == 422 and r.json()["error"]["code"] == code, (refs, r.text)
    assert client.post(base, json={"name": "x", "refs": [{"kind": "macro", "ref": "a"}]}).status_code == 422
    assert client.get(f"{base}/cas_0000000000000000").status_code == 404
    assert client.get(f"{base}/../../etc").status_code == 404


def test_missing_items_and_results_are_resolved(client, services):
    from app.models.results import AnalysisResultCreate, Provenance, ResultStatus
    pid = _setup(client, services)
    res = services.results.record(pid, AnalysisResultCreate(
        module="statistics", kind="descriptive", title="Stats", status=ResultStatus.completed,
        provenance=Provenance(engine="statistics", engine_version="1", deterministic=True, input_fingerprint="c" * 64)))
    d = client.post(f"{P}/{pid}/cases", json={"name": "c", "refs": [
        {"kind": "result", "ref": res.id}, {"kind": "file", "ref": "pf_2"}]}).json()
    assert {x["ref"]["label"] for x in d["resolved"]} == {"Stats", "data.csv"}
    with services.project_dbs.connect(pid) as conn:
        conn.execute("DELETE FROM project_files WHERE id = 'pf_2'")
        conn.commit()
    d = client.get(f"{P}/{pid}/cases/{d['case']['id']}").json()
    assert d["counts"] == {"present": 1, "changed": 0, "missing": 1}


def test_risk_register_marks_entries_from_an_earlier_file_version_as_stale(client, services):
    pid = _setup(client, services)  # pf_1 is now at sha256 "a"*64
    rec = _structure_record()
    rec["sha256"] = "0" * 64  # analysed an earlier version
    with services.project_dbs.connect(pid) as conn:
        conn.execute("INSERT INTO workbook_structures (id, file_id, created_at, sha256, record) VALUES (?,?,?,?,?)",
                     ("wst_x", "pf_1", "2026-12-01", "0" * 64, json.dumps(rec)))
        conn.commit()
    reg = client.get(f"{P}/{pid}/risk-register").json()
    assert reg["entries"] and all(e["stale"] for e in reg["entries"])
    note = next(c for c in reg["coverage"] if c["source"] == "workbook_structure")["note"]
    assert "earlier version" in note

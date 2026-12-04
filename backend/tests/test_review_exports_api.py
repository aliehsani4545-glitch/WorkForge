"""Review Protocol export API: method catalogue, preview, export jobs, history, download,
Phase 6 schema (append-only triggers, no cascade from project files), audit."""

from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from app.engines.cross_validation.catalogue import CATALOGUE
from app.engines.review_protocol.package_builder import validate_package
from app.storage.db import connect

from .test_xray_api import P, _activity, _attach_path, _poll, _project, _schedule_book, _xray

SECRET_A = "Xyzzy Quuxington"
SECRET_B = "Plugh Frobozzian"
MODES = ["full_file", "selected_worksheets", "selected_tables", "metadata_only", "anonymized", "findings_only"]
DATA_MODES = {"full_file", "selected_worksheets", "selected_tables", "anonymized"}
ZIP_MEMBERS = ["review_package.json", "review_package.md", "REVIEWER_INSTRUCTIONS.md",
               "schemas/review_response.schema.json", "schemas/common.schema.json",
               "schemas/review_response.example.json", "manifest.json"]


# ---------------------------------------------------------------- helpers
def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _staff_csv(path: Path) -> Path:
    path.write_text("Name,Hours,Rate,Start\n"
                    f"{SECRET_A},8,12.5,2026-01-05\n"
                    f"{SECRET_A.lower()},30,13.25,2026-01-06\n"
                    f"{SECRET_B},,11.0,2026-01-07\n"
                    f"{SECRET_B},9,12.0,2026-01-08\n"
                    f"{SECRET_A},7,12.75,2026-01-09\n", encoding="utf-8")
    return path


def _job(client, r) -> dict:
    assert r.status_code == 202, r.text
    return _poll(client, r.json()["id"])


def _inspect(client, pid: str, fid: str) -> None:
    job = _job(client, client.post(f"{P}/{pid}/files/{fid}/inspect", json={}))
    assert job["status"] == "succeeded", job


def _setup(client, tmp_path: Path) -> dict:
    """Project with an inspected + X-Rayed workbook (G24 pattern) and an inspected CSV with a
    data quality record and a rule run."""
    project = _project(client, "Review export")
    pid = project["id"]
    book_path = _schedule_book(tmp_path / "schedule.xlsx")
    csv_path = _staff_csv(tmp_path / "staff.csv")
    book = _attach_path(client, pid, book_path)
    csv = _attach_path(client, pid, csv_path)
    _inspect(client, pid, book["id"])
    _inspect(client, pid, csv["id"])
    assert _xray(client, pid, book["id"])["status"] == "succeeded"
    q = _job(client, client.post(f"{P}/{pid}/files/{csv['id']}/quality", json={"table_id": "data"}))
    assert q["status"] == "succeeded", q
    rule = {"name": "Hours between 0 and 24", "binding": {"file_id": csv["id"], "table_id": "data"},
            "body": {"kind": "row", "condition": {"type": "compare", "op": "between",
                                                  "left": {"type": "column", "name": "Hours"},
                                                  "right": {"type": "literal", "value": 0},
                                                  "upper": {"type": "literal", "value": 24}}}}
    r = client.post(f"{P}/{pid}/rules", json=rule)
    assert r.status_code == 201, r.text
    run = _job(client, client.post(f"{P}/{pid}/rules/runs", json={}))
    assert run["status"] == "succeeded", run
    return {"pid": pid, "book": book["id"], "csv": csv["id"], "book_path": book_path, "csv_path": csv_path,
            "hashes": {book_path: _sha(book_path), csv_path: _sha(csv_path)}}


def _req(env: dict, mode: str, **kw) -> dict:
    body = {"mode": mode, "format": "json", "project_file_ids": [env["book"], env["csv"]],
            "user_confirmed_contents": True, "questions": ["Is G24 intended?"]}
    if mode == "selected_worksheets":
        body["include_sheets"] = ["Schedule"]
    if mode == "selected_tables":
        body["include_tables"] = ["data"]
    if mode == "anonymized":
        body["anonymize_columns"] = ["Name"]
    body.update(kw)
    return body


def _export(client, env: dict, body: dict) -> dict:
    job = _job(client, client.post(f"{P}/{env['pid']}/reviews/exports", json=body))
    assert job["status"] == "succeeded", job
    assert job["kind"] == "review.export" and job["project_id"] == env["pid"]
    return job["result"]


def _content(client, pid: str, review_id: str) -> bytes:
    r = client.get(f"{P}/{pid}/reviews/exports/{review_id}/content")
    assert r.status_code == 200, r.text
    return r.content


def _package(client, env: dict, record: dict) -> dict:
    data = _content(client, env["pid"], record["review_id"])
    if record["format"] == "zip":
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            return json.loads(zf.read("review_package.json"))
    assert record["format"] == "json"
    return json.loads(data)


def _db(services, pid: str):
    return connect(services.layout.project_db(pid))


# ---------------------------------------------------------------- catalogue
def test_methods_endpoint(client):
    r = client.get("/api/v1/review/methods")
    assert r.status_code == 200
    assert r.json() == [m.model_dump(mode="json") for m in CATALOGUE]


# ---------------------------------------------------------------- preview
@pytest.mark.parametrize("mode", MODES)
def test_preview_without_sources(client, mode):
    pid = _project(client)["id"]
    body = {"mode": mode, "user_confirmed_contents": False}
    if mode == "selected_worksheets":
        body["include_sheets"] = ["S"]
    if mode == "selected_tables":
        body["include_tables"] = ["data"]
    r = client.post(f"{P}/{pid}/reviews/exports/preview", json=body)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["mode"] == mode and "No source files selected" in p["included"]
    assert not any(s.startswith("Source file metadata") for s in p["included"])
    assert "Original source files (never copied into the package)" in p["excluded"]
    assert p["estimated_size_bytes"] > 0 and p["privacy_notice"]


@pytest.mark.parametrize("mode", MODES)
def test_preview_lists_contents_per_mode(client, tmp_path, mode):
    env = _setup(client, tmp_path)
    r = client.post(f"{P}/{env['pid']}/reviews/exports/preview",
                    json=_req(env, mode, user_confirmed_contents=False))
    assert r.status_code == 200, r.text
    p = r.json()
    inc, exc = "\n".join(p["included"]), "\n".join(p["excluded"])
    assert "for 2 file(s): schedule.xlsx, staff.csv" in inc
    assert "Workbook X-Ray for 1 workbook(s)" in inc and "Data Intelligence for 1 table(s)" in inc
    assert "Rule Engine results for 1 rule(s)" in inc
    assert ("Data extracts:" in inc) == (mode in DATA_MODES)
    assert ("Data extracts (row-level data)" in exc) == (mode not in DATA_MODES)
    assert ("Formula inventory" in inc) == (mode != "findings_only")
    assert ("Row-level values in finding evidence (data" in inc) == (mode in {"full_file", "selected_worksheets",
                                                                            "selected_tables"})
    if mode == "selected_tables":
        assert "from 1 table(s): data (staff.csv)" in inc
    if mode == "selected_worksheets":
        assert "from 1 table(s): sheet:Schedule (schedule.xlsx)" in inc
        assert "Data extracts of files without worksheets: staff.csv" in exc
    if mode == "anonymized":
        assert "Pseudonymised columns" in inc and "Name" in inc
    assert "1 question(s) for the reviewer" in inc
    # preview writes nothing
    assert client.get(f"{P}/{env['pid']}/reviews/exports").json() == []


# ---------------------------------------------------------------- validation
def test_export_validation_errors(client, tmp_path):
    env = _setup(client, tmp_path)
    url = f"{P}/{env['pid']}/reviews/exports"

    def code(body: dict, target: str = url) -> tuple[int, str]:
        r = client.post(target, json=body)
        return r.status_code, r.json()["error"]["code"]

    assert code(_req(env, "full_file", user_confirmed_contents=False)) == (422, "confirmation_required")
    assert code(_req(env, "metadata_only", anonymize_columns=["Name"])) == (
        422, "anonymize_requires_anonymized_mode")
    assert code(_req(env, "selected_worksheets", include_sheets=[])) == (422, "selection_required")
    assert code(_req(env, "selected_tables", include_tables=[])) == (422, "selection_required")
    assert code(_req(env, "anonymized", anonymize_columns=[])) == (422, "anonymize_columns_required")
    assert code(_req(env, "anonymized", anonymize_columns=["NoSuchColumn"])) == (
        422, "anonymization_not_applied")
    assert client.post(url, json={"mode": "full_file"}).status_code == 422  # confirmation field required

    other = _project(client, "Other")["id"]
    foreign = _attach_path(client, other, _staff_csv(tmp_path / "other.csv"))["id"]
    assert code(_req(env, "full_file", project_file_ids=[env["csv"], foreign])) == (404, "not_found")
    assert code(_req(env, "full_file", project_file_ids=["../etc"])) == (404, "not_found")
    assert code(_req(env, "full_file", project_file_ids=["pfl_0000000000000000"])) == (404, "not_found")
    # preview validates the same way except for the confirmation
    prev = f"{url}/preview"
    assert client.post(prev, json=_req(env, "full_file", user_confirmed_contents=False)).status_code == 200
    assert code(_req(env, "selected_tables", include_tables=[]), prev) == (422, "selection_required")
    assert code(_req(env, "full_file", project_file_ids=[foreign]), prev) == (404, "not_found")
    assert client.post(f"{P}/prj_0000000000000000/reviews/exports/preview",
                       json=_req(env, "full_file")).status_code == 404

    uninspected = _attach_path(client, env["pid"], _staff_csv(tmp_path / "new.csv"))["id"]
    assert code(_req(env, "metadata_only", project_file_ids=[uninspected])) == (422, "not_inspected")
    assert client.get(url).json() == []  # nothing was exported


# ---------------------------------------------------------------- export jobs
@pytest.mark.parametrize("fmt", ["json", "markdown", "zip"])
def test_export_formats(client, services, tmp_path, fmt):
    env = _setup(client, tmp_path)
    rec = _export(client, env, _req(env, "full_file", format=fmt))
    rid = rec["review_id"]
    ext = {"json": ".json", "markdown": ".md", "zip": ".zip"}[fmt]
    assert rec["file_name"] == rid + ext and rec["document_type"] == "review_package"
    assert rid.startswith("REV-") and len(rid) == len("REV-20261116-0123abcd")
    assert rec["round"] == 1 and rec["format"] == fmt and rec["mode"] == "full_file"
    assert rec["source_file_ids"] == [env["book"], env["csv"]]
    assert rec["source_hashes"] == {env["book"]: env["hashes"][env["book_path"]],
                                    env["csv"]: env["hashes"][env["csv_path"]]}

    data = _content(client, env["pid"], rid)
    assert hashlib.sha256(data).hexdigest() == rec["sha256"] and len(data) == rec["size_bytes"]
    on_disk = services.layout.project_dir(env["pid"]) / "exports" / rec["file_name"]
    assert on_disk.read_bytes() == data
    assert not list(on_disk.parent.glob("*.partial"))
    r = client.get(f"{P}/{env['pid']}/reviews/exports/{rid}/content")
    assert r.headers["content-disposition"] == f'attachment; filename="{rec["file_name"]}"'
    assert r.headers["content-type"].split(";")[0] == {"json": "application/json", "markdown": "text/markdown",
                                                       "zip": "application/zip"}[fmt]

    if fmt == "markdown":
        text = data.decode("utf-8")
        assert text.startswith(f"# WorkForge review package {rid}") and "G24" in text
        return
    if fmt == "zip":
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            assert zf.namelist() == ZIP_MEMBERS
            assert zf.read("review_package.md").decode("utf-8").startswith(f"# WorkForge review package {rid}")
    pkg = _package(client, env, rec)
    validate_package(pkg)
    assert pkg["review_id"] == rid and pkg["project_id"] == env["pid"] and pkg["round"] == 1
    g24 = [f for f in pkg["findings"] if f["category"] == "formula_inconsistency"]
    assert len(g24) == 1 and g24[0]["finding_class"] == "potential_problem"
    assert g24[0]["location"]["cell"] == "G24" and g24[0]["location"]["source_id"] == env["book"]
    assert {s["source_id"] for s in pkg["sources"]} == {env["book"], env["csv"]}
    assert any(f["engine"] == "data_intelligence" and f["location"]["source_id"] == env["csv"]
               for f in pkg["findings"])
    rule = [f for f in pkg["findings"] if f["engine"] == "rule_engine"]
    assert len(rule) == 1 and rule[0]["location"]["source_id"] == env["csv"]
    assert rule[0]["location"]["table"] == "data"
    extracts = {(e["source_id"], e["table_id"]): e for e in pkg["data_extracts"]}
    staff = extracts[(env["csv"], "data")]
    assert staff["columns"] == ["Name", "Hours", "Rate", "Start"] and staff["row_count_total"] == 5
    assert (env["book"], "sheet:Schedule") in extracts
    assert [m["method_id"] for m in pkg["verification_methods"]] == [m.method_id for m in CATALOGUE]


@pytest.mark.parametrize("mode", MODES)
def test_preview_matches_package_for_every_mode(client, tmp_path, mode):
    env = _setup(client, tmp_path)
    body = _req(env, mode)
    preview = client.post(f"{P}/{env['pid']}/reviews/exports/preview", json=body).json()
    rec = _export(client, env, body)
    pkg = _package(client, env, rec)
    validate_package(pkg)
    ep = pkg["export_profile"]
    assert ep["mode"] == mode
    assert preview["included"] == ep["included"] == rec["included"]
    assert preview["excluded"] == ep["excluded"] == rec["excluded"]
    assert preview["privacy_notice"] == ep["privacy_notice"]
    assert ("data_extracts" in pkg) == (mode in DATA_MODES)
    if mode == "selected_tables":
        assert [(e["source_id"], e["table_id"]) for e in pkg["data_extracts"]] == [(env["csv"], "data")]
    if mode == "selected_worksheets":
        assert [(e["source_id"], e["table_id"]) for e in pkg["data_extracts"]] == [(env["book"], "sheet:Schedule")]
    if mode == "findings_only":
        assert "formula_inventory" not in pkg and "workbook_structure" not in pkg
    # G24 is reported in every mode and maps back to the project file
    assert any(f["location"].get("cell") == "G24" and f["location"]["source_id"] == env["book"]
               for f in pkg["findings"])


def test_anonymized_values_absent_from_file(client, tmp_path):
    env = _setup(client, tmp_path)
    for fmt in ("json", "zip"):
        rec = _export(client, env, _req(env, "anonymized", format=fmt))
        data = _content(client, env["pid"], rec["review_id"])
        blobs = [data]
        if fmt == "zip":
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                blobs = [zf.read(n) for n in zf.namelist()]
        for blob in blobs:
            for secret in (SECRET_A, SECRET_A.lower(), SECRET_B):
                assert secret.encode() not in blob
        pkg = _package(client, env, rec)
        staff = next(e for e in pkg["data_extracts"] if e["source_id"] == env["csv"])
        assert staff["anonymized_columns"] == ["Name"]
        assert all(str(row[0]).startswith("ANON-") for row in staff["rows"])
        assert pkg["export_profile"]["anonymization"]["applied"] is True


def test_round_increments_and_history(client, tmp_path):
    env = _setup(client, tmp_path)
    first = _export(client, env, _req(env, "metadata_only"))
    second = _export(client, env, _req(env, "findings_only", format="zip"))
    third = _export(client, env, {"mode": "findings_only", "format": "json", "user_confirmed_contents": True})
    assert (first["round"], second["round"], third["round"]) == (1, 2, 3)
    assert _package(client, env, second)["round"] == 2

    listed = client.get(f"{P}/{env['pid']}/reviews/exports").json()
    assert [x["review_id"] for x in listed] == [third["review_id"], second["review_id"], first["review_id"]]
    assert listed[0] == third
    one = client.get(f"{P}/{env['pid']}/reviews/exports/{first['review_id']}")
    assert one.status_code == 200 and one.json() == first

    # an export of nothing is allowed and says so
    empty = _package(client, env, third)
    assert empty["sources"] == [] and "No source files selected" in empty["export_profile"]["included"]

    for bad in ("REV-20260101-00000000", "nope", "..%2F..%2Fproject.sqlite"):
        r = client.get(f"{P}/{env['pid']}/reviews/exports/{bad}")
        assert r.status_code == 404
        r = client.get(f"{P}/{env['pid']}/reviews/exports/{bad}/content")
        assert r.status_code == 404


def test_content_serves_only_db_named_files(client, services, tmp_path):
    env = _setup(client, tmp_path)
    rec = _export(client, env, _req(env, "findings_only"))
    rid = rec["review_id"]
    exports = services.layout.project_dir(env["pid"]) / "exports"
    url = f"{P}/{env['pid']}/reviews/exports/{rid}/content"

    # tampering with the file is detected
    path = exports / rec["file_name"]
    original = path.read_bytes()
    path.write_bytes(original + b" ")
    r = client.get(url)
    assert r.status_code == 409 and r.json()["error"]["code"] == "export_file_modified"
    path.write_bytes(original)
    assert client.get(url).content == original

    # a DB row pointing outside the exports folder is never served
    with _db(services, env["pid"]) as conn:
        conn.execute("UPDATE review_exports SET file_name = ? WHERE id = ?", ("../project.sqlite", rid))
    assert client.get(url).status_code == 404
    with _db(services, env["pid"]) as conn:
        conn.execute("UPDATE review_exports SET file_name = ? WHERE id = ?", (rec["file_name"], rid))

    path.unlink()
    r = client.get(url)
    assert r.status_code == 404 and r.json()["error"]["code"] == "export_file_missing"


def test_data_export_fails_when_source_changed(client, tmp_path):
    env = _setup(client, tmp_path)
    with open(env["csv_path"], "a", encoding="utf-8") as fh:
        fh.write("Late,1,1.0,2026-02-01\n")
    r = client.post(f"{P}/{env['pid']}/reviews/exports", json=_req(env, "full_file"))
    job = _job(client, r)
    assert job["status"] == "failed" and job["error"]["code"] == "source_changed"
    assert client.get(f"{P}/{env['pid']}/reviews/exports").json() == []
    # metadata exports do not read the source files
    assert _export(client, env, _req(env, "metadata_only"))["round"] == 1


def test_rule_results_follow_the_binding_that_produced_them(client, tmp_path):
    env = _setup(client, tmp_path)
    pid = env["pid"]
    other = _attach_path(client, pid, _staff_csv(tmp_path / "second.csv"))["id"]
    _inspect(client, pid, other)
    rule = client.get(f"{P}/{pid}/rules").json()[0]
    # re-bind the rule after the run: its stored result belongs to the first CSV, not to `other`
    r = client.patch(f"{P}/{pid}/rules/{rule['id']}", json={"binding": {"file_id": other, "table_id": "data"}})
    assert r.status_code == 200, r.text
    for file_ids, rows_expected in (([other], 0), ([env["csv"]], 0)):
        pkg = _package(client, env, _export(client, env, _req(env, "metadata_only", project_file_ids=file_ids)))
        assert len([f for f in pkg["findings"] if f["engine"] == "rule_engine"]) == rows_expected
        assert pkg.get("rules", []) == []
    # after a new run the result is attributed to the new binding
    assert _job(client, client.post(f"{P}/{pid}/rules/runs", json={}))["status"] == "succeeded"
    pkg = _package(client, env, _export(client, env, _req(env, "metadata_only", project_file_ids=[other])))
    rule_findings = [f for f in pkg["findings"] if f["engine"] == "rule_engine"]
    assert len(rule_findings) == 1 and rule_findings[0]["location"]["source_id"] == other


def test_audit_and_originals_unchanged(client, tmp_path):
    env = _setup(client, tmp_path)
    rec = _export(client, env, _req(env, "full_file", format="zip"))
    events = [e for e in _activity(client, env["pid"]) if e["action"] == "review.exported"]
    assert len(events) == 1 and events[0]["target"] == rec["review_id"]
    d = events[0]["details"]
    assert d["review_id"] == rec["review_id"] and d["mode"] == "full_file" and d["format"] == "zip"
    assert d["file_count"] == 2 and d["sha256"] == rec["sha256"] and d["size_bytes"] == rec["size_bytes"]
    for path, digest in env["hashes"].items():
        assert _sha(path) == digest


def test_detach_still_works_with_exports(client, services, tmp_path):
    env = _setup(client, tmp_path)
    rec = _export(client, env, _req(env, "full_file"))
    r = client.delete(f"{P}/{env['pid']}/files/{env['csv']}")
    assert r.status_code == 200, r.text
    r = client.delete(f"{P}/{env['pid']}/files/{env['book']}")
    assert r.status_code == 200, r.text
    assert client.get(f"{P}/{env['pid']}/files").json() == []
    kept = client.get(f"{P}/{env['pid']}/reviews/exports/{rec['review_id']}").json()
    assert kept == rec and kept["source_file_ids"] == [env["book"], env["csv"]]
    assert hashlib.sha256(_content(client, env["pid"], rec["review_id"])).hexdigest() == rec["sha256"]
    # detached files can no longer be exported
    r = client.post(f"{P}/{env['pid']}/reviews/exports/preview", json=_req(env, "metadata_only"))
    assert r.status_code == 404


# ---------------------------------------------------------------- schema
def test_phase6_tables_are_append_only(client, services):
    pid = _project(client)["id"]
    now = "2026-11-16T00:00:00.000000+00:00"
    with _db(services, pid) as conn:
        conn.execute("INSERT INTO review_imports (id, review_id, round, reviewer_provider, protocol_version,"
                     " imported_at, raw_sha256, raw_file_name, kind) VALUES (?, ?, 1, 'x', '1.0', ?, ?, 'r.json',"
                     " 'structured')", ("imp_0000000000000001", "REV-20261116-00000000", now, "a" * 64))
        conn.execute("INSERT INTO review_findings (id, import_id, finding_id, raw, normalized, round, created_at)"
                     " VALUES ('fnd_0000000000000001', 'imp_0000000000000001', 'F001', '{}', '{}', 1, ?)", (now,))
        conn.execute("INSERT INTO verification_records (id, finding_key, record, status, decided_by, created_at)"
                     " VALUES ('ver_0000000000000001', 'fnd_0000000000000001', '{}', 'PENDING', 'system', ?)",
                     (now,))
        conn.execute("INSERT INTO user_decisions (id, finding_key, decision, created_at)"
                     " VALUES ('dec_0000000000000001', 'fnd_0000000000000001', '{}', ?)", (now,))
        with pytest.raises(sqlite3.IntegrityError):  # same (import_id, finding_id)
            conn.execute("INSERT INTO review_findings (id, import_id, finding_id, raw, normalized, round,"
                         " created_at) VALUES ('fnd_0000000000000002', 'imp_0000000000000001', 'F001', '{}',"
                         " '{}', 1, ?)", (now,))
        with pytest.raises(sqlite3.IntegrityError):  # duplicate raw file
            conn.execute("INSERT INTO review_imports (id, review_id, round, reviewer_provider, protocol_version,"
                         " imported_at, raw_sha256, raw_file_name, kind) VALUES ('imp_0000000000000002', 'R', 1,"
                         " 'x', '1.0', ?, ?, 'r.json', 'structured')", (now, "a" * 64))
        with pytest.raises(sqlite3.IntegrityError):  # unknown finding
            conn.execute("INSERT INTO user_decisions (id, finding_key, decision, created_at)"
                         " VALUES ('dec_0000000000000002', 'fnd_ffffffffffffffff', '{}', ?)", (now,))
        for table, column in (("verification_records", "status"), ("user_decisions", "decision"),
                              ("review_findings", "category"), ("review_imports", "warnings")):
            with pytest.raises(sqlite3.DatabaseError, match="append-only"):
                conn.execute(f"UPDATE {table} SET {column} = 'changed'")
            with pytest.raises(sqlite3.DatabaseError, match="append-only"):
                conn.execute(f"DELETE FROM {table}")
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 1
        cols = {r["name"] for t in ("review_findings", "verification_records", "user_decisions", "review_imports",
                                    "review_exports") for r in conn.execute(f"PRAGMA table_info({t})")}
        assert "current_status" not in cols
        # no table of the review history references project_files
        for t in ("review_exports", "review_imports", "review_findings", "verification_records", "user_decisions"):
            assert all(fk["table"] != "project_files" for fk in conn.execute(f"PRAGMA foreign_key_list({t})"))


def test_registry_marks_review_protocol_available(client):
    # Was "partial" until results and pinned case versions in packages (with result-text pseudonymisation), the
    # result_metric_check and optimization_scenario methods and saving optimization proposals as new models were
    # added and tested (docs/MODULE_COMPLETION.md section 4).
    engines = {e["id"]: e for e in client.get("/api/v1/engines").json()}
    rp = engines["review_protocol"]
    assert rp["status"] == "available"
    for cap in ("review_package_export", "results_in_packages", "pinned_case_versions",
                "result_text_pseudonymisation", "optimization_proposal_to_new_model"):
        assert cap in rp["capabilities"]
    assert {"result_metric_check", "optimization_scenario"} <= set(engines["cross_validation"]["capabilities"])

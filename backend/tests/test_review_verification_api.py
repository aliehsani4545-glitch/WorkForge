"""Review loop API: export -> import -> verify -> decide -> verification response, plus stale
X-Ray, changed sources, append-only history, filters, timeline, internal findings, registry."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

from app.engines.review_protocol import schemas
from app.storage.db import connect

from .test_review_import_api import do_import, write_json
from .test_xray_api import P, _activity, _attach_path, _poll, _project, _schedule_book, _xray


# ---------------------------------------------------------------- helpers
def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _job(client, r) -> dict:
    assert r.status_code == 202, r.text
    job = _poll(client, r.json()["id"])
    assert job["status"] == "succeeded", job
    return job


def _workload_csv(path: Path, extra: str = "") -> Path:
    path.write_text("Name,Hours\nAnna,40\nBert,10\nCara,12\nAnna,5\n" + extra, encoding="utf-8")
    return path


CLAIMS = {
    "F001": "G24 omits column F: =SUM(B24:E24) differs from its neighbours.",
    "F002": "G10 also looks inconsistent with the other weekly totals.",
    "F003": "The schedule is organizationally inappropriate for the team.",
    "F004": "Whether this rota is fair needs a manager's judgement.",
    "F005": "Workload is distributed unevenly: Anna works far more than others.",
}


def _response(env: dict, review_id: str) -> dict:
    book, csv = env["book"], env["csv"]
    return {
        "protocol": "WRP", "protocol_version": "1.0", "document_type": "review_response",
        "review_id": review_id, "project_id": env["pid"], "round": 7,
        "reviewer": {"provider": "Claude", "model": "test"},
        "findings": [
            {"finding_id": "F001", "claim": CLAIMS["F001"], "category": "formula_anomaly", "severity": "high",
             "location": {"source_id": book, "sheet": "Schedule", "cell": "G24"},
             "suggested_verification": {"method": "formula_pattern_comparison"}},
            {"finding_id": "F002", "claim": CLAIMS["F002"], "category": "formula_anomaly", "severity": "low",
             "location": {"source_id": book, "sheet": "Schedule", "cell": "G10"},
             "suggested_verification": {"method": "formula_pattern_comparison"}},
            {"finding_id": "F003", "claim": CLAIMS["F003"], "category": "risk", "severity": "medium"},
            {"finding_id": "F004", "claim": CLAIMS["F004"], "category": "alternative_interpretation",
             "severity": "info", "requires_human_review": True},
            {"finding_id": "F005", "claim": CLAIMS["F005"], "category": "workload_distribution",
             "severity": "medium", "location": {"source_id": csv, "table": "data"},
             "suggested_verification": {"method": "workload_distribution", "parameters": {
                 "entity_column": "Name", "value_column": "Hours", "cv_threshold": 0.3}}},
        ],
    }


def _setup(client, tmp_path: Path) -> dict:
    pid = _project(client, "Review loop")["id"]
    book_path = _schedule_book(tmp_path / "schedule.xlsx")
    csv_path = _workload_csv(tmp_path / "workload.csv")
    book = _attach_path(client, pid, book_path)["id"]
    csv = _attach_path(client, pid, csv_path)["id"]
    for fid in (book, csv):
        _job(client, client.post(f"{P}/{pid}/files/{fid}/inspect", json={}))
    assert _xray(client, pid, book)["status"] == "succeeded"
    export = _job(client, client.post(f"{P}/{pid}/reviews/exports", json={
        "mode": "metadata_only", "format": "zip", "project_file_ids": [book, csv],
        "user_confirmed_contents": True}))["result"]
    env = {"pid": pid, "book": book, "csv": csv, "book_path": book_path, "csv_path": csv_path,
           "export": export}
    path = write_json(tmp_path / "claude_response.json", _response(env, export["review_id"]))
    r = do_import(client, pid, path)
    assert r.status_code == 201, r.text
    env["import"] = r.json()
    env["response_path"] = path
    env["keys"] = {f["finding_id"]: f["id"] for f in client.get(
        f"{P}/{pid}/reviews/findings", params={"import_id": env["import"]["import_id"]}).json()}
    return env


def _verify(client, env: dict, fid: str, body: dict | None = None) -> dict:
    return _job(client, client.post(f"{P}/{env['pid']}/reviews/findings/{env['keys'][fid]}/verify",
                                    json=body or {}))["result"]


def _detail(client, env: dict, fid: str) -> dict:
    r = client.get(f"{P}/{env['pid']}/reviews/findings/{env['keys'][fid]}")
    assert r.status_code == 200, r.text
    return r.json()


def _rules_snapshot(services, pid: str) -> list[tuple]:
    with connect(services.layout.project_db(pid)) as conn:
        return [tuple(r) for r in conn.execute("SELECT id, version, record FROM rules ORDER BY id").fetchall()]


# ---------------------------------------------------------------- full loop
def test_full_review_loop(client, services, tmp_path):
    env = _setup(client, tmp_path)
    pid, imp = env["pid"], env["import"]
    assert imp["linked_export"] is True and imp["linked_export_id"] == env["export"]["review_id"]
    assert imp["round"] == env["export"]["round"] + 1 == 2
    assert imp["finding_count"] == 5 and imp["project_mismatch_accepted"] is False
    assert any("states round 7" in w for w in imp["warnings"])
    assert not any("unknown source" in w for w in imp["warnings"])
    statuses = {f["finding_id"]: f["current_status"] for f in client.get(f"{P}/{pid}/reviews/findings").json()}
    assert set(statuses.values()) == {"PENDING"}

    # F001: the G24 inconsistency is confirmed with evidence
    r1 = _verify(client, env, "F001")
    assert r1["status"] == "CONFIRMED", r1
    assert r1["method_id"] == "formula_pattern_comparison" and r1["evidence"] and r1["criteria"]
    assert r1["decided_by"] == "system" and r1["verification_id"].startswith("ver_")
    assert r1["finding_key"] == env["keys"]["F001"] and r1["finding_id"] == "F001"
    assert not any("changed since export" in x for x in r1["limitations"])
    with connect(services.layout.project_db(pid)) as conn:
        hashes = json.loads(conn.execute("SELECT file_hashes FROM verification_records WHERE id = ?",
                                         (r1["verification_id"],)).fetchone()[0])
    assert hashes == {env["book"]: _sha(env["book_path"])}

    # F002: G10 follows the pattern -> contradicted
    assert _verify(client, env, "F002")["status"] == "CONTRADICTED"

    # verify-all handles the remaining PENDING findings only
    job = _job(client, client.post(f"{P}/{pid}/reviews/imports/{imp['import_id']}/verify-all", json={}))
    assert job["kind"] == "review.verify_all"
    assert job["result"]["verified"] == 3
    assert job["result"]["by_status"] == {"NOT_VERIFIABLE": 1, "REQUIRES_HUMAN_REVIEW": 1, "CONFIRMED": 1}

    f3 = _detail(client, env, "F003")
    v3 = f3["verifications"][-1]
    assert f3["finding"]["current_status"] == "NOT_VERIFIABLE" and v3["method_id"] is None
    assert v3["calculation_details"]["candidate_methods"] == ["workload_distribution", "outlier_presence"]
    assert any("workload_distribution" in x for x in v3["additional_requirements"])
    assert _detail(client, env, "F004")["finding"]["current_status"] == "REQUIRES_HUMAN_REVIEW"
    v5 = _detail(client, env, "F005")["verifications"][-1]
    assert v5["status"] == "CONFIRMED" and v5["method_id"] == "workload_distribution"
    assert v5["criteria"]["cv_threshold"] == 0.3 and v5["parameters"]["file_id"] == env["csv"]

    events = [e for e in _activity(client, pid) if e["action"] == "review.verified"]
    assert len(events) == 5 and {e["details"]["status"] for e in events} >= {"CONFIRMED", "CONTRADICTED"}

    # verify-all again: nothing pending
    job = _job(client, client.post(f"{P}/{pid}/reviews/imports/{imp['import_id']}/verify-all", json={}))
    assert job["result"] == {"import_id": imp["import_id"], "verified": 0, "by_status": {}}

    # verification response (zip): schema-valid, original claims verbatim
    job = _job(client, client.post(f"{P}/{pid}/reviews/imports/{imp['import_id']}/verification-response",
                                   json={"format": "zip"}))
    assert job["kind"] == "review.verification_response"
    rec = job["result"]
    assert rec["review_id"].startswith("VRS-") and rec["file_name"] == rec["review_id"] + ".zip"
    assert rec["document_type"] == "verification_response" and rec["related_import_id"] == imp["import_id"]
    assert rec["round"] == imp["round"] + 1 == 3 and rec["mode"] == "findings_only"
    assert set(rec["source_file_ids"]) == {env["book"], env["csv"]}
    content = client.get(f"{P}/{pid}/reviews/exports/{rec['review_id']}/content")
    assert content.status_code == 200 and hashlib.sha256(content.content).hexdigest() == rec["sha256"]
    with zipfile.ZipFile(io.BytesIO(content.content)) as zf:
        assert "verification_response.md" in zf.namelist()
        doc = json.loads(zf.read("verification_response.json"))
    assert list(schemas.validator("verification_response").iter_errors(doc)) == []
    assert doc["review_id"] == env["export"]["review_id"] and doc["project_id"] == pid and doc["round"] == 3
    by_id = {r["finding_id"]: r for r in doc["results"]}
    assert set(by_id) == set(CLAIMS)
    for fid, claim in CLAIMS.items():
        assert by_id[fid]["original_claim"] == claim
    assert by_id["F001"]["status"] == "CONFIRMED" and by_id["F002"]["status"] == "CONTRADICTED"
    assert any(e["action"] == "review.verification_exported" for e in _activity(client, pid))
    exports = client.get(f"{P}/{pid}/reviews/exports").json()
    assert [e["document_type"] for e in exports] == ["verification_response", "review_package"]

    # timeline: export, import, verifications, verification response (newest last)
    hist = client.get(f"{P}/{pid}/reviews/history").json()
    types = [h["type"] for h in hist]
    assert types[0] == "export" and types[1] == "import" and types[-1] == "verification_response"
    assert types.count("verification") == 5
    assert [h["round"] for h in hist if h["type"] in ("export", "import", "verification_response")] == [1, 2, 3]
    stamps = [h["created_at"] for h in hist]
    assert stamps == sorted(stamps)

    # JSON and markdown formats; explicit selection; validation errors
    one = _job(client, client.post(f"{P}/{pid}/reviews/imports/{imp['import_id']}/verification-response",
                                   json={"format": "json", "finding_keys": [env["keys"]["F002"]]}))["result"]
    doc = json.loads(client.get(f"{P}/{pid}/reviews/exports/{one['review_id']}/content").content)
    assert [r["finding_id"] for r in doc["results"]] == ["F002"]
    md = _job(client, client.post(f"{P}/{pid}/reviews/imports/{imp['import_id']}/verification-response",
                                  json={"format": "markdown"}))["result"]
    assert md["file_name"].endswith(".md")
    r = client.post(f"{P}/{pid}/reviews/imports/{imp['import_id']}/verification-response",
                    json={"finding_keys": ["fnd_0000000000000000"]})
    assert r.status_code == 404 and r.json()["error"]["code"] == "finding_not_found"


def test_verification_response_requires_verified_findings(client, tmp_path):
    env = _setup(client, tmp_path)
    url = f"{P}/{env['pid']}/reviews/imports/{env['import']['import_id']}/verification-response"
    r = client.post(url, json={})
    assert r.status_code == 422 and r.json()["error"]["code"] == "nothing_to_export"
    r = client.post(url, json={"finding_keys": [env["keys"]["F001"]]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "not_verified"


# ---------------------------------------------------------------- decisions
def test_user_override_and_decisions_never_change_rules_or_files(client, services, tmp_path):
    env = _setup(client, tmp_path)
    pid = env["pid"]
    rule = {"name": "Hours positive", "binding": {"file_id": env["csv"], "table_id": "data"},
            "body": {"kind": "row", "condition": {"type": "compare", "op": "gt",
                                                  "left": {"type": "column", "name": "Hours"},
                                                  "right": {"type": "literal", "value": 0}}}}
    assert client.post(f"{P}/{pid}/rules", json=rule).status_code == 201
    assert _verify(client, env, "F001")["status"] == "CONFIRMED"
    url = f"{P}/{pid}/reviews/findings/{env['keys']['F001']}/decisions"

    r = client.post(url, json={"decision": "override_status", "payload": {"status": "CONTRADICTED"}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "note_required"
    r = client.post(url, json={"decision": "override_status", "payload": {"status": "CONTRADICTED"}, "note": "  "})
    assert r.status_code == 422 and r.json()["error"]["code"] == "note_required"
    r = client.post(url, json={"decision": "override_status", "payload": {"status": "PENDING"}, "note": "x"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_status"
    r = client.post(url, json={"decision": "assign_method", "payload": {"method_id": 5}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_payload"

    rules_before = _rules_snapshot(services, pid)
    files_before = {p: _sha(p) for p in (env["book_path"], env["csv_path"])}
    for decision in ("accept", "reject", "defer", "note"):
        r = client.post(url, json={"decision": decision, "payload": {"apply_fix": "=SUM(B24:F24)",
                                                                     "delete_rule": True}, "note": decision})
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["decision"] == decision and d["decision_id"].startswith("dec_") and d["note"] == decision
        assert d["payload"]["apply_fix"] == "=SUM(B24:F24)"
    assert _rules_snapshot(services, pid) == rules_before
    assert {p: _sha(p) for p in files_before} == files_before
    detail = _detail(client, env, "F001")
    assert detail["finding"]["current_status"] == "CONFIRMED" and len(detail["verifications"]) == 1

    r = client.post(url, json={"decision": "override_status", "payload": {"status": "CONTRADICTED"},
                               "note": "The column F omission is intentional (Friday is unpaid)."})
    assert r.status_code == 201, r.text
    detail = _detail(client, env, "F001")
    assert detail["finding"]["current_status"] == "CONTRADICTED"
    system, user = detail["verifications"]
    assert system["decided_by"] == "system" and system["status"] == "CONFIRMED"
    assert user["decided_by"] == "user" and user["status"] == "CONTRADICTED" and user["method_id"] is None
    assert user["status_reason"] == "User override: The column F omission is intentional (Friday is unpaid)."
    assert user["evidence"] == [] and detail["finding"]["latest_verification_id"] == user["verification_id"]
    assert [d["decision"] for d in detail["decisions"]] == ["accept", "reject", "defer", "note", "override_status"]
    assert _rules_snapshot(services, pid) == rules_before
    assert {p: _sha(p) for p in files_before} == files_before

    events = [e for e in _activity(client, pid) if e["action"] == "review.decision"]
    assert len(events) == 5 and events[0]["details"]["status"] == "CONTRADICTED"

    hist = [h for h in client.get(f"{P}/{pid}/reviews/history").json()
            if h["summary"].get("finding_key") == env["keys"]["F001"]]
    assert [h["type"] for h in hist] == ["verification"] + ["decision"] * 5 + ["verification"]
    assert [h["summary"]["decided_by"] for h in hist if h["type"] == "verification"] == ["system", "user"]

    # the verification response carries the user's decision and stays schema-valid
    rec = _job(client, client.post(f"{P}/{pid}/reviews/imports/{env['import']['import_id']}/verification-response",
                                   json={"format": "json"}))["result"]
    doc = json.loads(client.get(f"{P}/{pid}/reviews/exports/{rec['review_id']}/content").content)
    assert list(schemas.validator("verification_response").iter_errors(doc)) == []
    (result,) = doc["results"]
    assert result["decided_by"] == "user" and result["status"] == "CONTRADICTED" and result["method"] is None


def test_explicit_method_is_recorded_and_reused(client, tmp_path):
    env = _setup(client, tmp_path)
    pid = env["pid"]
    body = {"method_id": "formula_pattern_comparison",
            "parameters": {"file_id": env["book"], "sheet": "Schedule", "cell": "G24"}}
    assert _verify(client, env, "F003", body)["status"] == "CONFIRMED"
    detail = _detail(client, env, "F003")
    (decision,) = detail["decisions"]
    assert decision["decision"] == "assign_method" and decision["payload"] == body
    # verify-all (only_pending false) reuses the assigned method instead of the reviewer's (absent) hint
    job = _job(client, client.post(f"{P}/{pid}/reviews/imports/{env['import']['import_id']}/verify-all",
                                   json={"only_pending": False}))
    assert job["result"]["verified"] == 5
    v = _detail(client, env, "F003")["verifications"]
    assert [x["status"] for x in v] == ["CONFIRMED", "CONFIRMED"]


# ---------------------------------------------------------------- freshness
def test_stale_xray_and_changed_sources(client, tmp_path):
    env = _setup(client, tmp_path)
    pid = env["pid"]
    assert _verify(client, env, "F001")["status"] == "CONFIRMED"
    assert _verify(client, env, "F005")["status"] == "CONFIRMED"

    # modify both files after X-Ray and export
    _schedule_book(env["book_path"], g24="=SUM(B24:F24)")
    _workload_csv(env["csv_path"], extra="Dora,11\n")

    stale = _verify(client, env, "F001")
    assert stale["status"] == "NOT_VERIFIABLE"
    assert any("Run Workbook X-Ray" in x for x in stale["additional_requirements"])
    assert any("made from a different version of the file" in x for x in stale["limitations"])
    assert any(x.startswith("Source file changed since export") for x in stale["limitations"])

    changed = _verify(client, env, "F005")
    assert changed["status"] == "CONFIRMED"
    lim = [x for x in changed["limitations"] if x.startswith("Source file changed since export")]
    assert len(lim) == 1 and env["export"]["source_hashes"][env["csv"]] in lim[0] and _sha(env["csv_path"]) in lim[0]

    # re-running X-Ray on the new version makes the method usable again (the fix removed G24's anomaly)
    assert _xray(client, pid, env["book"])["status"] == "succeeded"
    fresh = _verify(client, env, "F001")
    assert fresh["status"] == "CONTRADICTED", fresh
    assert not any("made from a different version" in x for x in fresh["limitations"])

    # append-only: history only grows
    detail = _detail(client, env, "F001")
    assert [v["status"] for v in detail["verifications"]][:2] == ["CONFIRMED", "NOT_VERIFIABLE"]
    assert len(detail["verifications"]) == 3
    assert detail["finding"]["latest_verification_id"] == fresh["verification_id"]


def test_findings_filters_use_derived_status(client, tmp_path):
    env = _setup(client, tmp_path)
    pid = env["pid"]
    url = f"{P}/{pid}/reviews/findings"
    _verify(client, env, "F001")
    _verify(client, env, "F002")

    def ids(**params) -> set[str]:
        r = client.get(url, params=params)
        assert r.status_code == 200, r.text
        return {f["finding_id"] for f in r.json()}

    assert ids(status="CONFIRMED") == {"F001"}
    assert ids(status="CONTRADICTED") == {"F002"}
    assert ids(status="PENDING") == {"F003", "F004", "F005"}
    assert ids(severity="high") == {"F001"}
    assert ids(category="formula_anomaly") == {"F001", "F002"}
    assert ids(provider="Claude") == set(CLAIMS) and ids(provider="Gemini") == set()
    assert ids(round=2) == set(CLAIMS) and ids(round=1) == set()
    assert ids(import_id=env["import"]["import_id"]) == set(CLAIMS)
    assert ids(status="CONFIRMED", category="formula_anomaly") == {"F001"}
    assert client.get(url, params={"status": "BOGUS"}).status_code == 422
    f1 = next(f for f in client.get(url).json() if f["finding_id"] == "F001")
    assert f1["latest_verification_id"].startswith("ver_")


def test_unknown_source_reference_warnings(client, tmp_path):
    env = _setup(client, tmp_path)
    doc = _response(env, env["export"]["review_id"])
    doc["findings"] = [{"finding_id": "X001", "claim": "c", "location": {"source_id": "pfl_ffffffffffffffff"}},
                       {"finding_id": "X002", "claim": "c", "location": {"source_id": env["book"],
                                                                         "sha256": "0" * 64}},
                       {"finding_id": "X003", "claim": "c", "location": {"file": "schedule.xlsx"}}]
    doc["project_id"] = "SOMETHING-ELSE"  # linked: mismatch is only a warning
    r = do_import(client, env["pid"], write_json(tmp_path / "x.json", doc))
    assert r.status_code == 201, r.text
    w = r.json()["warnings"]
    assert any("X001 references unknown source pfl_ffffffffffffffff" in x for x in w)
    assert any(x.startswith("Finding X002: sha256 " + "0" * 64) for x in w)
    assert not any("X003" in x for x in w)
    assert any("names project 'SOMETHING-ELSE'" in x for x in w)
    assert r.json()["project_mismatch_accepted"] is False and r.json()["round"] == 2


# ---------------------------------------------------------------- internal findings / registry
def test_internal_findings_include_g24(client, tmp_path):
    env = _setup(client, tmp_path)
    r = client.get(f"{P}/{env['pid']}/reviews/internal-findings")
    assert r.status_code == 200, r.text
    items = r.json()
    g24 = [f for f in items if f["engine"] == "workbook_xray" and f["location"].get("cell") == "G24"]
    assert len(g24) == 1
    assert g24[0]["finding_class"] == "potential_problem" and g24[0]["source_id"] == env["book"]
    assert g24[0]["category"] == "formula_inconsistency"
    assert client.get(f"{P}/{_project(client, 'Empty')['id']}/reviews/internal-findings").json() == []


def test_registry_statuses(client):
    engines = {e["id"]: e for e in client.get("/api/v1/engines").json()}
    cv = engines["cross_validation"]
    assert cv["status"] == "available"
    assert set(cv["capabilities"]) >= {"formula_pattern_comparison", "workload_distribution", "interval_overlap",
                                       "duplicate_records", "missing_values", "outlier_presence", "rule_check",
                                       "cell_value_check"}
    rp = engines["review_protocol"]
    # Available since results, pinned cases and optimization proposals were added (docs/MODULE_COMPLETION.md §4);
    # see test_review_exports_api.test_registry_marks_review_protocol_available.
    assert rp["status"] == "available"
    assert {"review_import", "verification_response_export", "user_decisions",
            "review_history"} <= set(rp["capabilities"])


# ---------------------------------------------------------------- remaining context paths
def test_cell_value_and_rule_check_through_project_context(client, services, tmp_path):
    env = _setup(client, tmp_path)
    pid = env["pid"]
    literal = _verify(client, env, "F003", {"method_id": "cell_value_check", "parameters": {
        "file_id": env["book"], "sheet": "Schedule", "cell": "B4", "operator": "eq", "expected": 4}})
    assert literal["status"] == "CONFIRMED", literal
    # openpyxl-written workbooks carry no cached formula results: honest NOT_VERIFIABLE, no crash
    formula = _verify(client, env, "F003", {"method_id": "cell_value_check", "parameters": {
        "file_id": env["book"], "sheet": "schedule", "cell": "G5", "operator": "eq", "expected": 25}})
    assert formula["status"] == "NOT_VERIFIABLE" and "cached value" in formula["status_reason"]
    missing_sheet = _verify(client, env, "F003", {"method_id": "cell_value_check", "parameters": {
        "file_id": env["book"], "sheet": "Nope", "cell": "A1", "operator": "eq", "expected": 1}})
    assert missing_sheet["status"] == "NOT_VERIFIABLE" and "sheet_not_found" in missing_sheet["status_reason"]

    rule = {"name": "Hours positive", "binding": {"file_id": env["csv"], "table_id": "data"},
            "body": {"kind": "row", "condition": {"type": "compare", "op": "gt",
                                                  "left": {"type": "column", "name": "Hours"},
                                                  "right": {"type": "literal", "value": 0}}}}
    r = client.post(f"{P}/{pid}/rules", json=rule)
    assert r.status_code == 201, r.text
    checked = _verify(client, env, "F004", {"method_id": "rule_check", "parameters": {"rule_id": r.json()["id"]}})
    assert checked["status"] == "CONTRADICTED", checked  # the rule passes
    unknown = _verify(client, env, "F004", {"method_id": "rule_check", "parameters": {"rule_id": "rul_nope"}})
    assert unknown["status"] == "NOT_VERIFIABLE"

    for rec in (literal, formula, missing_sheet, checked):
        assert "verification_error" not in rec["status_reason"]
    with connect(services.layout.project_db(pid)) as conn:
        rows = {r[0]: json.loads(r[1]) for r in conn.execute("SELECT id, file_hashes FROM verification_records")}
    assert rows[literal["verification_id"]] == {env["book"]: _sha(env["book_path"])}
    assert rows[checked["verification_id"]] == {env["csv"]: _sha(env["csv_path"])}
    # cached workbooks were closed when the jobs ended (Windows would refuse to overwrite an open file)
    _schedule_book(env["book_path"])


def test_cancelled_verification_leaves_no_record(client, services, tmp_path):
    from app.jobs.context import JobCancelled
    from app.storage.verification_context import ProjectVerificationContext

    env = _setup(client, tmp_path)
    pid = env["pid"]

    def cancelled() -> None:
        raise JobCancelled()

    loop = services.review_loop
    with ProjectVerificationContext(services.project_dbs, services.grants, pid, cancel_check=cancelled) as vctx:
        try:
            loop._verify_one(pid, env["keys"]["F005"], vctx, None)
        except JobCancelled:
            pass
        else:  # pragma: no cover
            raise AssertionError("JobCancelled was swallowed")
    with connect(services.layout.project_db(pid)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM verification_records").fetchone()[0] == 0
    assert _detail(client, env, "F005")["finding"]["current_status"] == "PENDING"


def test_verify_job_uses_its_own_request(client, tmp_path):
    env = _setup(client, tmp_path)
    url = f"{P}/{env['pid']}/reviews/findings/{env['keys']['F001']}/decisions"
    # a later assignment exists, but an explicit request wins for its own job
    r = client.post(url, json={"decision": "assign_method", "payload": {"method_id": "missing_values"}})
    assert r.status_code == 201
    rec = _verify(client, env, "F001", {"method_id": "formula_pattern_comparison"})
    assert rec["method_id"] == "formula_pattern_comparison" and rec["status"] == "CONFIRMED"

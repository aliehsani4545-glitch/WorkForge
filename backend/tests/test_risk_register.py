"""Project risk register: mapping from each module's stored records, latest-record selection, coverage, no estimates."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from app.engines.risk_register import (build_register, from_quality, from_result, from_review_finding,
                                       from_schedule_run, from_structure)
from app.models.results import AnalysisResultCreate, Finding, Provenance, ResultStatus

from .test_xray_api import P, _project

NOW = datetime(2026, 12, 2, tzinfo=UTC)


def _structure_record(file_id="pf_1", risks=None):
    return {"structure_id": "wst_1", "file_id": file_id, "created_at": "2026-12-01T00:00:00Z",
            "structure": {"file_name": "Plan.xlsx", "risks": risks if risks is not None else [
                {"risk_id": "R1", "kind": "confirmed_issue", "severity": "high", "title": "Inconsistent formula",
                 "evidence": ["G24 differs from its family"], "affected": [{"sheet": "Plan", "range": "G24"}],
                 "consequence": "Totals are wrong"},
                {"risk_id": "R2", "kind": "information", "severity": "informational", "title": "Volatile functions",
                 "evidence": [], "affected": [{"sheet": "Plan", "range": ""}], "consequence": "Recalc"}]}}


def _quality_record(table_id="Sheet1", findings=None):
    return {"quality_id": "dqr_1", "file_id": "pf_1", "table_id": table_id, "created_at": "2026-12-01T00:00:00Z",
            "report": {"findings": findings if findings is not None else [
                {"finding_id": "DQ-missing-Salary", "severity": "medium", "finding_class": "confirmed",
                 "columns": ["Salary"], "claim": "12 of 40 values missing", "method": "count of nulls"},
                {"finding_id": "DQ-outliers-Age", "severity": "low", "finding_class": "heuristic",
                 "columns": ["Age"], "claim": "2 outliers", "method": "IQR 1.5"}]}}


def _run(fp="f" * 64, risks=None, scenario_risks=None):
    def res(rs):
        return {"risks": rs}
    return {"id": "srn_1", "problem_name": "Spring", "problem_fingerprint": fp, "created_at": "2026-12-01T00:00:00Z",
            "baseline": res(risks if risks is not None else [
                {"id": "RK-1", "kind": "existing_defect", "severity": "critical", "title": "Monday uncovered",
                 "description": "No one can work Monday night", "evidence": ["demand 2, eligible 0"],
                 "mitigation": "Add an eligible employee", "affected": ["Mon"]}]),
            "scenarios": [{"scenario_id": "S1", "name": "Absence", "result": res(scenario_risks or [
                {"id": "RK-2", "kind": "potential_risk", "severity": "medium", "title": "Thin margin",
                 "description": "One absence breaks coverage", "evidence": [], "mitigation": "Cross-train"}])}]}


def _finding(status, fid="fnd_1"):
    return {"id": fid, "import_id": "rim_1", "finding_id": "F1", "reviewer_provider": "Claude", "round": 1,
            "severity": "high", "claim": "Night shifts are unevenly spread", "current_status": status,
            "suggested_method": "fairness_check"}


def test_structure_mapping_keeps_source_classification():
    out = from_structure(_structure_record())
    assert [(e.item_ref, e.basis, e.severity) for e in out] == [("R1", "confirmed", "high"), ("R2", "information", "info")]
    assert out[0].affected == ["Plan!G24"] and out[1].affected == ["Plan"]
    assert out[0].consequence == "Totals are wrong" and out[0].source == "workbook_structure"


def test_quality_schedule_review_and_result_mapping():
    q = from_quality(_quality_record())
    assert [(e.basis, e.severity) for e in q] == [("confirmed", "medium"), ("potential", "low")]
    s = from_schedule_run(_run())
    assert [(e.item_ref, e.basis) for e in s] == [("RK-1", "confirmed"), ("RK-2", "potential")]
    assert s[0].next_step == "Add an eligible employee" and "Absence" in s[1].title
    assert from_review_finding(_finding("CONFIRMED")).basis == "confirmed"
    assert from_review_finding(_finding("PENDING")).basis == "potential"
    assert from_review_finding(_finding("CONTRADICTED")) is None  # refuted by WorkForge's own verification
    res = {"id": "res_1", "module": "statistics", "kind": "descriptive", "title": "Stats",
           "provenance": {"input_fingerprint": "a" * 64}, "findings": [
               {"id": "f1", "finding_class": "fact", "severity": "high", "statement": "Column has negatives"},
               {"id": "f2", "finding_class": "inference", "severity": "medium", "statement": "Maybe seasonal"},
               {"id": "f3", "finding_class": "limitation", "severity": "high", "statement": "Small sample"},
               {"id": "f4", "finding_class": "fact", "severity": "info", "statement": "40 rows"}]}
    r = from_result(res)
    assert [(e.item_ref, e.basis) for e in r] == [("f1", "confirmed"), ("f2", "potential")]


def test_build_register_dedupes_sorts_filters_and_never_estimates():
    entries = from_schedule_run(_run()) + from_schedule_run(_run()) + from_structure(_structure_record())
    reg = build_register("prj", entries, [], now=NOW)
    assert len(reg.entries) == 4  # duplicates collapsed
    assert [e.severity for e in reg.entries] == ["critical", "high", "medium", "info"]
    assert reg.counts_by_basis == {"confirmed": 2, "potential": 1, "information": 1}
    high = build_register("prj", entries, [], now=NOW, min_severity="high")
    assert [e.severity for e in high.entries] == ["critical", "high"]
    dumped = json.dumps(reg.model_dump(mode="json")).lower()
    assert "probability" not in dumped and "likelihood" not in dumped


def _insert_file(conn, fid, name, ext):
    conn.execute("INSERT INTO project_files (id, grant_id, name, extension, size_bytes, status, attached_at) "
                 "VALUES (?, ?, ?, ?, 1, 'attached', '2026-12-01T00:00:00Z')", (fid, "g_" + fid, name, ext))


def test_api_uses_latest_records_and_reports_coverage(client, services):
    pid = _project(client, "Risks")["id"]
    empty = client.get(f"{P}/{pid}/risk-register")
    assert empty.status_code == 200, empty.text
    body = empty.json()
    assert body["entries"] == [] and {c["source"] for c in body["coverage"]} == {
        "workbook_structure", "data_quality", "scheduling", "review", "analysis_results"}

    with services.project_dbs.connect(pid) as conn:
        _insert_file(conn, "pf_1", "Plan.xlsx", "xlsx")
        _insert_file(conn, "pf_2", "Other.xlsx", "xlsx")
        _insert_file(conn, "pf_3", "data.csv", "csv")
        old = _structure_record()
        old["structure"]["risks"][0]["risk_id"] = "OLD"
        for rec in (old, _structure_record()):  # the newer record supersedes the older one
            conn.execute("INSERT INTO workbook_structures (id, file_id, created_at, sha256, record) VALUES (?,?,?,?,?)",
                         (f"wst_{len(rec['structure']['risks'])}{id(rec)}", "pf_1", rec["created_at"], "0", json.dumps(rec)))
        conn.execute("INSERT INTO data_quality_records (id, file_id, table_id, created_at, sha256, record) "
                     "VALUES ('dqr_1', 'pf_1', 'Sheet1', '2026-12-01', '0', ?)", (json.dumps(_quality_record()),))
        run = _run()
        conn.execute("INSERT INTO schedule_runs (id, created_at, problem_name, problem_fingerprint, status, "
                     "scenario_count, record) VALUES ('srn_1', '2026-12-01', 'Spring', ?, 'ok', 1, ?)",
                     (run["problem_fingerprint"], json.dumps(run)))
        conn.commit()
    services.results.record(pid, AnalysisResultCreate(
        module="statistics", kind="descriptive", title="Stats", status=ResultStatus.completed,
        provenance=Provenance(engine="statistics", engine_version="1", deterministic=True, input_fingerprint="b" * 64),
        findings=[Finding(id="f1", finding_class="fact", severity="high", statement="Negative hours found")]))

    reg = client.get(f"{P}/{pid}/risk-register").json()
    refs = {(e["source"], e["item_ref"]) for e in reg["entries"]}
    assert ("workbook_structure", "R1") in refs and ("workbook_structure", "OLD") not in refs
    assert {("data_quality", "DQ-missing-Salary"), ("scheduling", "RK-1"), ("scheduling", "RK-2"),
            ("analysis_results", "f1")} <= refs
    cov = {c["source"]: c for c in reg["coverage"]}
    assert cov["workbook_structure"]["analysed"] == 1 and cov["workbook_structure"]["not_analysed"] == ["Other.xlsx"]
    assert "data.csv" in cov["data_quality"]["not_analysed"] and "Plan.xlsx" not in cov["data_quality"]["not_analysed"]
    assert cov["analysis_results"]["analysed"] == 1

    only = client.get(f"{P}/{pid}/risk-register", params={"source": "scheduling", "min_severity": "high"}).json()
    assert [e["item_ref"] for e in only["entries"]] == ["RK-1"]
    assert client.get(f"{P}/{pid}/risk-register", params={"min_severity": "huge"}).status_code == 422
    assert client.get(f"{P}/prj_0000000000000000/risk-register").status_code == 404

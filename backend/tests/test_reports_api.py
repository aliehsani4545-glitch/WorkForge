"""Report Studio API: definitions CRUD, duplicate, preview, rendered content, results index record and audit."""

from __future__ import annotations

import io
import re
import zipfile

from openpyxl import load_workbook

from app.models.results import (AnalysisResultCreate, Finding, FindingClass, Metric, MetricBasis, Provenance,
                                ResultStatus)
from app.storage.results_store import fingerprint_inputs
from tests.engines.reporting.test_reporting_engine import check_pdf_structure, pdf_text
from tests.test_xray_api import P, _project

GONE = "RES-20261201-0000000000ff"


def _seed(services, pid: str, mean: float = 30.0, unit: str = "h") -> str:
    fp = fingerprint_inputs([{"kind": "table", "ref": "t1"}], {"columns": ["Hours"]})
    create = AnalysisResultCreate(
        module="statistics", kind="descriptive", title="Descriptive statistics of Hours",
        status=ResultStatus.completed,
        provenance=Provenance(engine="statistics", engine_version="1.0", deterministic=True, input_fingerprint=fp,
                              parameters={"columns": ["Hours"]}, seed=7),
        metrics=[Metric(key="Hours.mean", label="Mean of Hours", value=mean, unit=unit, basis=MetricBasis.calculated),
                 Metric(key="Hours.skew", label="Skewness", value=None, basis=MetricBasis.calculated,
                        note="Fewer than 3 values")],
        findings=[Finding(id="F1", finding_class=FindingClass.fact, statement="Hours has 8 values"),
                  Finding(id="F2", finding_class=FindingClass.recommendation, statement="Rebalance Ops")])
    return services.results.record(pid, create).id


def _body(rid: str, rid2: str | None = None) -> dict:
    sections = [{"type": "text", "heading": "Summary", "body": "Plain <b>text</b>."},
                {"type": "result", "result_id": rid},
                {"type": "result", "result_id": GONE},
                {"type": "methodology"}]
    if rid2:
        sections.insert(2, {"type": "results_table", "result_ids": [rid, rid2]})
    return {"title": "Workload Q4", "description": "Why", "audience": "Board", "sections": sections}


def test_crud_duplicate_and_audit(client, services):
    pid = _project(client, "Reports")["id"]
    rid = _seed(services, pid)
    r = client.post(f"{P}/{pid}/reports", json=_body(rid))
    assert r.status_code == 201
    rep = r.json()
    assert re.fullmatch(r"rpt_[0-9a-f]{16}", rep["id"]) and rep["version"] == 1
    assert all(s["id"] for s in rep["sections"]) and len({s["id"] for s in rep["sections"]}) == 4
    rpt = rep["id"]

    listed = client.get(f"{P}/{pid}/reports").json()
    assert [(x["id"], x["section_count"]) for x in listed] == [(rpt, 4)]

    upd = {**_body(rid), "title": "Workload Q4 (final)", "expected_version": 1}
    upd["sections"] = rep["sections"][:2]
    r = client.put(f"{P}/{pid}/reports/{rpt}", json=upd)
    assert r.status_code == 200 and r.json()["version"] == 2 and len(r.json()["sections"]) == 2
    assert [s["id"] for s in r.json()["sections"]] == [s["id"] for s in rep["sections"][:2]]  # ids are stable
    stale = client.put(f"{P}/{pid}/reports/{rpt}", json=upd)
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "report_conflict"

    dup = client.post(f"{P}/{pid}/reports/{rpt}/duplicate")
    assert dup.status_code == 201 and dup.json()["title"] == "Copy of Workload Q4 (final)"
    assert dup.json()["id"] != rpt and dup.json()["version"] == 1

    assert client.delete(f"{P}/{pid}/reports/{rpt}").json() == {"status": "deleted"}
    assert client.get(f"{P}/{pid}/reports/{rpt}").status_code == 404
    actions = [e.action for e in services.audit.list_audit(pid) if e.action.startswith("report.")] \
        if hasattr(services.audit, "list_audit") else None
    if actions is not None:
        assert {"report.created", "report.updated", "report.duplicated", "report.deleted"} <= set(actions)


def test_validation_and_not_found(client, services):
    pid = _project(client, "Report validation")["id"]
    assert client.post(f"{P}/{pid}/reports", json={"title": ""}).status_code == 422
    bad = {"title": "x", "sections": [{"type": "result", "result_id": "not-an-id"}]}
    assert client.post(f"{P}/{pid}/reports", json=bad).status_code == 422
    assert client.post(f"{P}/{pid}/reports", json={"title": "x", "sections": [{"type": "chart"}]}).status_code == 422
    r = client.get(f"{P}/{pid}/reports/rpt_0000000000000000")
    assert r.status_code == 404 and r.json()["error"]["code"] == "report_not_found"
    assert client.get(f"{P}/{pid}/reports/../x").status_code == 404
    rpt = client.post(f"{P}/{pid}/reports", json={"title": "x"}).json()["id"]
    assert client.get(f"{P}/{pid}/reports/{rpt}/content", params={"format": "exe"}).status_code == 422
    assert client.get(f"{P}/prj_0000000000000000/reports").status_code == 404


def test_preview_groups_findings_and_marks_missing(client, services):
    pid = _project(client, "Report preview")["id"]
    rid = _seed(services, pid)
    rid2 = _seed(services, pid, mean=1800.0, unit="min")
    rpt = client.post(f"{P}/{pid}/reports", json=_body(rid, rid2)).json()["id"]
    pv = client.get(f"{P}/{pid}/reports/{rpt}/preview").json()
    assert pv["schema_version"] == "workforge.report/1" and pv["project_name"] == "Report preview"
    res = pv["sections"][1]
    assert [g["finding_class"] for g in res["finding_groups"]] == ["fact", "recommendation"]
    skew = [m for m in res["metrics"] if m["key"] == "Hours.skew"][0]
    assert skew["value"] is None and skew["display"] == "not computable"
    assert skew["not_computable_reason"] == "Fewer than 3 values"
    table = pv["sections"][2]
    rows = {r["key"]: r for r in table["rows"]}
    assert not rows["Hours.mean"]["comparable"] and "Units differ" in rows["Hours.mean"]["reason"]
    assert rows["Hours.skew"]["comparable"]
    assert [c["display"] for c in rows["Hours.skew"]["cells"]] == ["not computable (Fewer than 3 values)"] * 2
    assert pv["sections"][3]["missing"] is True and pv["missing_result_ids"] == [GONE]


def test_content_in_every_format_and_results_index_record(client, services):
    pid = _project(client, "Report content")["id"]
    rid = _seed(services, pid)
    rpt = client.post(f"{P}/{pid}/reports", json=_body(rid)).json()["id"]
    expected = {"pdf": "application/pdf", "docx": "wordprocessingml", "xlsx": "spreadsheetml", "html": "text/html",
                "md": "text/markdown", "json": "application/json", "csv": "text/csv"}
    for fmt, ctype in expected.items():
        r = client.get(f"{P}/{pid}/reports/{rpt}/content", params={"format": fmt})
        assert r.status_code == 200, fmt
        assert ctype in r.headers["content-type"]
        assert r.headers["content-disposition"] == f'attachment; filename="Workload-Q4_{rpt}.{fmt}"'
    pdf = client.get(f"{P}/{pid}/reports/{rpt}/content", params={"format": "pdf"}).content
    check_pdf_structure(pdf)
    assert "MISSING RESULT " + GONE in " ".join(pdf_text(pdf))
    html = client.get(f"{P}/{pid}/reports/{rpt}/content", params={"format": "html"}).text
    assert "Plain &lt;b&gt;text&lt;/b&gt;." in html and "<script" not in html
    zipfile.ZipFile(io.BytesIO(client.get(f"{P}/{pid}/reports/{rpt}/content", params={"format": "docx"}).content))
    load_workbook(io.BytesIO(client.get(f"{P}/{pid}/reports/{rpt}/content", params={"format": "xlsx"}).content))

    rendered = client.get(f"{P}/{pid}/results", params={"module": "report"}).json()
    # One record per format: repeated downloads of the same version and format are not recorded again.
    assert len(rendered) == 7 and {r["quality"] for r in rendered} == set(expected)
    one = client.get(f"{P}/{pid}/results/{rendered[0]['id']}").json()["result"]
    assert one["status"] == "partial"  # one included result is missing
    assert [i["ref"] for i in one["provenance"]["inputs"]] == [rid, GONE]
    assert one["provenance"]["inputs"][1]["fingerprint"] is None
    assert one["findings"][0]["finding_class"] == "limitation"


def test_pdf_rendering_note_header_for_non_winansi(client, services):
    pid = _project(client, "Report unicode")["id"]
    rpt = client.post(f"{P}/{pid}/reports", json={"title": "漢字 report",
                                                  "sections": [{"type": "text", "body": "☃ snow"}]}).json()["id"]
    r = client.get(f"{P}/{pid}/reports/{rpt}/content", params={"format": "pdf"})
    assert r.status_code == 200 and r.headers["x-workforge-rendering-notes"] == "1"
    assert r.headers["content-disposition"] == f'attachment; filename="report_{rpt}.pdf"'
    assert "? snow" in " ".join(pdf_text(r.content))

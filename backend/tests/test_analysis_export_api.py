"""Universal analysis export: every module, every format, full report vs current view, history, round trips."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile
from pathlib import Path

import openpyxl
from openpyxl import load_workbook

from app.models.results import (AnalysisResultCreate, Finding, FindingClass, Metric, MetricBasis, Provenance,
                                ResultStatus)
from app.storage.results_store import fingerprint_inputs
from tests.engines.reporting.test_reporting_engine import check_pdf_structure, pdf_text
from tests.test_review_import_api import do_import, response_doc, write_json
from tests.test_rules_api import _create, _hours_rule, _run, _staff_csv
from tests.test_scheduling_api import _small_problem
from tests.test_xray_api import P, _attach_path, _poll, _project, _schedule_book, _sha, _xray

E = "/exports"


def _export(client, pid: str, body: dict, ok: bool = True) -> dict:
    r = client.post(f"{P}/{pid}{E}", json=body)
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["kind"] == "analysis.export"
    job = _poll(client, job["id"], timeout=120)
    if ok:
        assert job["status"] == "succeeded", job
    return job


def _content(client, pid: str, export_id: str) -> tuple[bytes, dict]:
    rec = client.get(f"{P}/{pid}{E}/{export_id}").json()
    r = client.get(f"{P}/{pid}{E}/{export_id}/content")
    assert r.status_code == 200, r.text
    assert hashlib.sha256(r.content).hexdigest() == rec["output_sha256"]
    assert r.headers["x-content-type-options"] == "nosniff"
    return r.content, rec


def _result(services, pid: str, module: str, title: str = "Fördelning av timmar – Åsa & Örjan",
            status=ResultStatus.completed) -> str:
    fp = fingerprint_inputs([{"kind": "table", "ref": "t1"}], {"columns": ["Timmar"]})
    create = AnalysisResultCreate(
        module=module, kind="descriptive", title=title, status=status,
        status_explanation=None if status == ResultStatus.completed else "Hit the iteration limit",
        provenance=Provenance(engine=module, engine_version="1.0", deterministic=True, input_fingerprint=fp,
                              parameters={"columns": ["Timmar"], "alpha": 0.05}, seed=7),
        metrics=[Metric(key="mean", label="Medel för timmar", value=30.123456789012345, unit="h",
                        basis=MetricBasis.calculated),
                 Metric(key="max", label="Max", value=41.5, unit="h", basis=MetricBasis.measured),
                 Metric(key="skew", label="Skevhet", value=None, basis=MetricBasis.calculated,
                        note="Färre än 3 värden")],
        findings=[Finding(id="F1", finding_class=FindingClass.fact, statement="Timmar har 8 värden"),
                  Finding(id="F2", finding_class=FindingClass.limitation, statement="Ingen säsongsjustering")])
    payload = {"rows": [{"namn": f"Person {i} – ÅÄÖ", "timmar": 30 + i * 0.1, "saknas": None} for i in range(30)],
               "summary": {"n": 30, "note": "special <&> \"chars\""}}
    return services.results.record(pid, create, payload).id


# ---------------------------------------------------------------- capabilities
def test_capabilities_list_all_modules_formats_and_modes(client):
    cap = client.get(f"/api/v1{E}/capabilities").json()
    assert set(cap["modules"]) == {"workbook_xray", "data_studio", "rule_builder", "statistics_lab", "simulation_lab",
                                   "optimization_lab", "graph_studio", "scheduling_lab", "comparison_studio",
                                   "report_studio", "model_studio", "review_center"}
    assert [f["format"] for f in cap["formats"]] == ["pdf", "xlsx", "csv", "json", "html", "png", "svg"]
    assert set(cap["modes"]) == {"full", "view"}


# ---------------------------------------------------------------- X-Ray
def _xray_project(client, tmp_path: Path, name: str = "Export X-Ray") -> tuple[str, str, Path]:
    book = _schedule_book(tmp_path / "Schema – Åsa.xlsx")
    wb = openpyxl.load_workbook(book)
    hidden = wb.create_sheet("Stöd")
    hidden.sheet_state = "hidden"
    hidden["A1"] = 5
    wb["Schedule"]["H4"] = "=Stöd!A1*2"
    wb["Schedule"]["I4"] = "=INDIRECT(\"A\"&ROW())"
    wb["Schedule"]["J4"] = "=J4+1"
    wb["Schedule"]["K4"] = "=#REF!+1"
    wb.save(book)
    pid = _project(client, name)["id"]
    fid = _attach_path(client, pid, book)["id"]
    job = _xray(client, pid, fid)
    assert job["status"] == "succeeded", job
    return pid, fid, book


def test_xray_pdf_contains_every_required_section_and_is_reproducible(client, tmp_path):
    pid, fid, book = _xray_project(client, tmp_path)
    before = _sha(book)
    job = _export(client, pid, {"module": "workbook_xray", "source": {"kind": "xray", "file_id": fid},
                                "format": "pdf"})
    data, rec = _content(client, pid, job["result"]["export_id"])
    assert _sha(book) == before  # the workbook is never written
    n = check_pdf_structure(data)
    text = " ".join(pdf_text(data))
    for needle in ("Workbook X-Ray", "Contents", "Export X-Ray", "Workbook SHA-256", before, "WorkForge version",
                   "X-Ray engine version", "Analysis mode", "Limits", "Structure summary", "Formula cells per sheet",
                   "Sheet dependencies", "Sheet dependency list", "Formula groups", "Formula anomalies",
                   "Circular references", "Broken references", "Dynamic and volatile formulas",
                   "Hidden sheets and their dependencies", "large ranges", "Cached values",
                   "Diagnostics, warnings and limitations", f"Page 1 of {n}", "FULL REPORT", "G24"):
        assert needle in text, needle
    assert "INCOMPLETE ANALYSIS" in text  # INDIRECT leaves the graph incomplete; the PDF says so
    assert rec["analysis_complete"] is False and rec["module"] == "workbook_xray"
    assert rec["source_file_sha256"] == before and rec["format"] == "pdf" and rec["mode"] == "full"
    assert rec["settings"]["analysis"]["mode"] == "deep" and rec["settings"]["export"]["format"] == "pdf"
    assert rec["suggested_file_name"].startswith("WorkForge-Workbook-X-Ray-Schema-Asa") and \
        rec["suggested_file_name"].endswith(".pdf")
    # the same stored X-Ray exported again gives the same source fingerprint
    job2 = _export(client, pid, {"module": "workbook_xray", "source": {"kind": "xray", "file_id": fid},
                                 "format": "json"})
    _d, rec2 = _content(client, pid, job2["result"]["export_id"])
    assert rec2["source_sha256"] == rec["source_sha256"]


def test_xray_xlsx_csv_json_round_trip_match_the_stored_record(client, tmp_path):
    pid, fid, _book = _xray_project(client, tmp_path, "Round trip")
    stored = client.get(f"{P}/{pid}/files/{fid}/xray").json()
    findings = stored["xray"]["inconsistencies"] + stored["xray"]["run_breaks"]
    src = {"kind": "xray", "file_id": fid}

    data, _rec = _content(client, pid, _export(client, pid, {"module": "workbook_xray", "source": src,
                                                               "format": "json"})["result"]["export_id"])
    doc = json.loads(data)
    assert doc["schema"] == "workforge.analysis-export/1"
    assert doc["payload"] == stored  # exact engine payload, nothing rounded or dropped
    assert doc["complete"] is False and doc["status_reasons"]

    data, _rec = _content(client, pid, _export(client, pid, {"module": "workbook_xray", "source": src,
                                                               "format": "xlsx"})["result"]["export_id"])
    wb = load_workbook(io.BytesIO(data))
    assert {"Report", "Columns"} <= set(wb.sheetnames)
    sheet = next(wb[n] for n in wb.sheetnames if n.lower().startswith("all-anomaly") or "anomal" in n.lower())
    rows = list(sheet.iter_rows(values_only=True))
    header = rows[0]
    assert "Finding key" in header and "Class" in header
    keys = {r[header.index("Finding key")] for r in rows[1:]}
    assert keys == {f["finding_key"] for f in findings}

    data, _rec = _content(client, pid, _export(client, pid, {"module": "workbook_xray", "source": src,
                                                               "format": "csv"})["result"]["export_id"])
    z = zipfile.ZipFile(io.BytesIO(data))
    assert "metadata.json" in z.namelist() and "README.txt" in z.namelist()
    meta = json.loads(z.read("metadata.json"))
    assert meta["complete"] is False
    name = next(n for n in z.namelist() if "anomal" in n.lower())
    text = z.read(name).decode("utf-8-sig")
    got = list(csv.DictReader(io.StringIO(text)))
    assert {r["Finding key"] for r in got} == {f["finding_key"] for f in findings}


def test_xray_current_view_export_is_filtered_and_says_so(client, tmp_path):
    pid, fid, _book = _xray_project(client, tmp_path, "View")
    stored = client.get(f"{P}/{pid}/files/{fid}/xray").json()
    findings = stored["xray"]["inconsistencies"] + stored["xray"]["run_breaks"]
    g24 = next(f for f in findings if f["cell"] == "G24")
    view = {"table": "anomalies", "filters": [{"column": "cell", "op": "eq", "value": "G24"}],
            "sort": [{"column": "class", "desc": False}], "columns": ["key", "class", "sheet", "cell"],
            "description": "Klass: alla; sök: G24"}
    for fmt in ("pdf", "csv", "xlsx", "json", "html"):
        job = _export(client, pid, {"module": "workbook_xray", "source": {"kind": "xray", "file_id": fid},
                                    "mode": "view", "format": fmt, "view": view})
        data, rec = _content(client, pid, job["result"]["export_id"])
        assert rec["mode"] == "view" and rec["rows_exported"] == len([f for f in findings if f["cell"] == "G24"])
        assert rec["rows_total"] == len(findings) and rec["view"]["table"] == "anomalies"
        if fmt == "pdf":
            text = " ".join(pdf_text(data))
            assert "CURRENT VIEW" in text and "filtered" in text.lower() and g24["finding_key"] in text
        if fmt == "csv":
            z = zipfile.ZipFile(io.BytesIO(data))
            meta = json.loads(z.read("metadata.json"))
            assert meta["mode"] == "view" and meta["view_description"].startswith("CURRENT VIEW (filtered export)")
            assert "CURRENT VIEW (FILTERED)" in z.read("README.txt").decode("utf-8")
            rows = list(csv.reader(io.StringIO(z.read(meta["tables"][0]["file"]).decode("utf-8-sig"))))
            assert rows[0] == ["Finding key", "Class", "Sheet", "Cell"]
            assert [r[3] for r in rows[1:]] == ["G24"] * (len(rows) - 1)
        if fmt == "json":
            doc = json.loads(data)
            assert doc["mode"] == "view" and "filtered" in doc["view_description"].lower()
    bad = client.post(f"{P}/{pid}{E}", json={"module": "workbook_xray", "source": {"kind": "xray", "file_id": fid},
                                             "mode": "view", "format": "csv"})
    assert bad.status_code == 422
    job = _export(client, pid, {"module": "workbook_xray", "source": {"kind": "xray", "file_id": fid},
                                "mode": "view", "format": "csv",
                                "view": {"table": "anomalies", "filters": [{"column": "nope", "op": "eq"}]}}, ok=False)
    assert job["status"] == "failed" and job["error"]["code"] == "unknown_view_column"
    for fmt in ("png", "svg"):  # charts belong to the full report; refused before a job starts
        r = client.post(f"{P}/{pid}{E}", json={"module": "workbook_xray", "source": {"kind": "xray", "file_id": fid},
                                               "mode": "view", "format": fmt, "view": view})
        assert r.status_code == 422 and r.json()["error"]["code"] == "charts_not_in_view"


def test_xray_charts_as_png_and_svg(client, tmp_path):
    pid, fid, _book = _xray_project(client, tmp_path, "Charts")
    src = {"kind": "xray", "file_id": fid}
    data, rec = _content(client, pid, _export(client, pid, {"module": "workbook_xray", "source": src, "format": "png",
                                                              "chart_id": "anomaly_classes"})["result"]["export_id"])
    assert data.startswith(b"\x89PNG\r\n\x1a\n") and rec["media_type"] == "image/png"
    data, rec = _content(client, pid, _export(client, pid, {"module": "workbook_xray", "source": src, "format": "svg",
                                                              "chart_id": "formulas_per_sheet"})["result"]["export_id"])
    assert data.startswith(b"<svg") and b"Schedule" in data and b"<script" not in data
    data, rec = _content(client, pid, _export(client, pid, {"module": "workbook_xray", "source": src,
                                                              "format": "svg"})["result"]["export_id"])
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert rec["media_type"] == "application/zip" and len(names) >= 3 and all(n.endswith(".svg") for n in names)
    job = _export(client, pid, {"module": "workbook_xray", "source": src, "format": "png", "chart_id": "nope"},
                  ok=False)
    assert job["status"] == "failed" and job["error"]["code"] == "unknown_chart"


# ---------------------------------------------------------------- results-index modules
def test_every_results_module_exports_in_every_format(client, services):
    pid = _project(client, "Alla moduler")["id"]
    modules = {"statistics": "statistics_lab", "simulation": "simulation_lab", "optimization": "optimization_lab",
               "graph_intelligence": "graph_studio", "comparison": "comparison_studio",
               "model_studio": "model_studio", "data_intelligence": "data_studio", "report": "report_studio",
               "scheduling": "scheduling_lab"}
    for engine_module, module in modules.items():
        rid = _result(services, pid, engine_module)
        for fmt in ("pdf", "xlsx", "csv", "json", "html", "png", "svg"):
            job = _export(client, pid, {"module": module, "source": {"kind": "result", "result_id": rid},
                                        "format": fmt})
            data, rec = _content(client, pid, job["result"]["export_id"])
            assert rec["module"] == module and rec["analysis_complete"] is True and rec["size_bytes"] == len(data)
            if fmt == "pdf":
                text = " ".join(pdf_text(data))
                assert "Medel för timmar" in text and "(missing)" in text and repr(30.123456789012345) in text
            if fmt == "json":
                doc = json.loads(data)
                assert doc["payload"]["payload"]["rows"][0]["namn"] == "Person 0 – ÅÄÖ"
                assert doc["payload"]["payload"]["rows"][0]["saknas"] is None
                assert doc["payload"]["result"]["metrics"][0]["value"] == 30.123456789012345
            if fmt == "xlsx":
                wb = load_workbook(io.BytesIO(data))
                metrics = next(wb[n] for n in wb.sheetnames if n.lower().startswith("metrics"))
                vals = list(metrics.iter_rows(values_only=True))
                row = next(r for r in vals if r[0] == "mean")
                assert row[2] == 30.123456789012345
                skew = next(r for r in vals if r[0] == "skew")
                assert skew[2] is None  # missing stays missing (never 0)
    hist = client.get(f"{P}/{pid}{E}").json()
    assert len(hist) == len(modules) * 7 and hist[0]["created_at"] >= hist[-1]["created_at"]
    stats_only = client.get(f"{P}/{pid}{E}", params={"module": "statistics_lab"}).json()
    assert len(stats_only) == 7 and {h["module"] for h in stats_only} == {"statistics_lab"}
    # a result of another module is refused (no silent relabelling)
    rid = _result(services, pid, "statistics")
    job = _export(client, pid, {"module": "simulation_lab", "source": {"kind": "result", "result_id": rid},
                                "format": "json"}, ok=False)
    assert job["status"] == "failed" and job["error"]["code"] == "result_module_mismatch"


def test_incomplete_result_is_labelled_in_every_format(client, services):
    pid = _project(client, "Ofullständig")["id"]
    rid = _result(services, pid, "simulation", status=ResultStatus.partial)
    src = {"kind": "result", "result_id": rid}
    pdf, rec = _content(client, pid, _export(client, pid, {"module": "simulation_lab", "source": src,
                                                             "format": "pdf"})["result"]["export_id"])
    assert rec["analysis_complete"] is False
    text = " ".join(pdf_text(pdf))
    assert "INCOMPLETE ANALYSIS" in text and "Hit the iteration limit" in text and "INCOMPLETE" in text
    html, _r = _content(client, pid, _export(client, pid, {"module": "simulation_lab", "source": src,
                                                             "format": "html"})["result"]["export_id"])
    assert b"INCOMPLETE" in html and b"<script" not in html
    js, _r = _content(client, pid, _export(client, pid, {"module": "simulation_lab", "source": src,
                                                           "format": "json"})["result"]["export_id"])
    assert json.loads(js)["complete"] is False
    x, _r = _content(client, pid, _export(client, pid, {"module": "simulation_lab", "source": src,
                                                          "format": "xlsx"})["result"]["export_id"])
    report = [r for r in load_workbook(io.BytesIO(x))["Report"].iter_rows(values_only=True)]
    assert any("INCOMPLETE" in str(c) for r in report for c in r if c)


# ---------------------------------------------------------------- other stores
def test_data_studio_rule_builder_scheduling_review_and_report_sources(client, services, tmp_path):
    pid = _project(client, "Källor")["id"]
    # Data Studio: quality record
    staff = _staff_csv(tmp_path / "personal – Åsa.csv")
    fid = _attach_path(client, pid, staff)["id"]
    r = client.post(f"{P}/{pid}/files/{fid}/quality", json={"table_id": "data"})
    assert r.status_code == 202 and _poll(client, r.json()["id"])["status"] == "succeeded"
    data, rec = _content(client, pid, _export(client, pid, {"module": "data_studio", "source": {
        "kind": "quality", "file_id": fid, "table_id": "data"}, "format": "pdf"})["result"]["export_id"])
    assert "Missing values per column" in " ".join(pdf_text(data)) and rec["source_file_sha256"] == _sha(staff)
    # Rule Builder: rule run
    _create(client, pid, _hours_rule(fid))
    run = _run(client, pid)
    assert run["status"] == "succeeded", run
    data, _rec = _content(client, pid, _export(client, pid, {"module": "rule_builder", "source": {
        "kind": "rule_run", "run_id": run["result"]["run_id"]}, "format": "xlsx"})["result"]["export_id"])
    wb = load_workbook(io.BytesIO(data))
    rr = next(wb[n] for n in wb.sheetnames if n.lower().startswith("rule results"))
    rows = list(rr.iter_rows(values_only=True))
    assert rows[1][rows[0].index("Violations")] == 2  # E2 (26) and E4 (30) are above 24
    # Scheduling Lab: schedule run
    r = client.post(f"{P}/{pid}/scheduling/runs", json={"problem": _small_problem(),
                                                         "solver": {"time_limit_seconds": 3}})
    sjob = _poll(client, r.json()["id"], timeout=120)
    assert sjob["status"] == "succeeded", sjob
    data, rec = _content(client, pid, _export(client, pid, {"module": "scheduling_lab", "source": {
        "kind": "schedule_run", "run_id": sjob["result"]["run_id"]}, "format": "pdf"})["result"]["export_id"])
    assert "Assigned hours per employee" in " ".join(pdf_text(data))
    # Review Center: findings
    doc = write_json(tmp_path / "resp.json", response_doc(pid=pid, findings=[
        {"finding_id": "F001", "claim": "Formeln i G24 utelämnar kolumn F – Åsa", "category": "risk",
         "severity": "high"}]))
    assert do_import(client, pid, doc).status_code == 201
    data, _rec = _content(client, pid, _export(client, pid, {"module": "review_center", "source": {
        "kind": "review_findings"}, "format": "json"})["result"]["export_id"])
    assert json.loads(data)["payload"]["findings"][0]["claim"] == "Formeln i G24 utelämnar kolumn F – Åsa"
    # Report Studio: report definition
    rid = _result(services, pid, "statistics")
    rpt = client.post(f"{P}/{pid}/reports", json={"title": "Rapport – Q4", "sections": [
        {"type": "text", "heading": "Sammanfattning", "body": "Text"}, {"type": "result", "result_id": rid},
        {"type": "methodology"}]}).json()["id"]
    data, rec = _content(client, pid, _export(client, pid, {"module": "report_studio", "source": {
        "kind": "report", "report_id": rpt}, "format": "pdf"})["result"]["export_id"])
    assert "Sammanfattning" in " ".join(pdf_text(data)) and rec["analysis_complete"] is True
    # a source the module does not export is refused before a job starts
    r = client.post(f"{P}/{pid}{E}", json={"module": "review_center", "source": {"kind": "rule_run",
                                                                                 "run_id": "x"}, "format": "pdf"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "source_not_supported"


def test_history_is_local_audited_and_content_is_verified(client, services, tmp_path):
    pid = _project(client, "Historik")["id"]
    rid = _result(services, pid, "statistics")
    job = _export(client, pid, {"module": "statistics_lab", "source": {"kind": "result", "result_id": rid},
                                "format": "csv"})
    eid = job["result"]["export_id"]
    rec = client.get(f"{P}/{pid}{E}/{eid}").json()
    assert rec["settings"]["analysis"] == {"columns": ["Timmar"], "alpha": 0.05}
    assert rec["source"] == {"kind": "result", "result_id": rid, "file_id": None, "table_id": None, "run_id": None,
                             "report_id": None}
    acts = client.get(f"{P}/{pid}/activity").json()
    assert any(a["action"] == "analysis.exported" and a["target"] == eid for a in acts)
    # tampering with the stored file is detected
    path = services.layout.project_dir(pid) / "exports" / rec["file_name"]
    path.write_bytes(path.read_bytes() + b"x")
    r = client.get(f"{P}/{pid}{E}/{eid}/content")
    assert r.status_code == 422 and r.json()["error"]["code"] == "export_tampered"
    assert client.get(f"{P}/{pid}{E}/EXP-bad").status_code == 404
    assert client.get(f"{P}/{pid}{E}/EXP-20260101-00000000").status_code == 404


def test_export_job_can_be_cancelled(client, services, monkeypatch):
    import threading

    from app.storage import analysis_export_store as store
    pid = _project(client, "Avbryt")["id"]
    rid = _result(services, pid, "statistics")
    started, release = threading.Event(), threading.Event()
    real = store.render_pdf

    def slow(doc, tick=None):
        started.set()
        release.wait(10)
        return real(doc, tick)

    monkeypatch.setattr(store, "render_pdf", slow)
    r = client.post(f"{P}/{pid}{E}", json={"module": "statistics_lab", "source": {"kind": "result",
                                                                                 "result_id": rid}, "format": "pdf"})
    jid = r.json()["id"]
    assert started.wait(10)
    assert client.post(f"/api/v1/jobs/{jid}/cancel").status_code in (200, 202)
    release.set()
    job = _poll(client, jid)
    assert job["status"] == "cancelled"
    assert client.get(f"{P}/{pid}{E}").json() == []  # nothing recorded for a cancelled export


def test_review_findings_current_view_matches_the_findings_tab_filters(client, services, tmp_path):
    """The findings tab filters on the server (list_findings); its current view must select the same findings, with
    the column keys pinned in shared/contracts/review-findings-export-view.json."""
    from datetime import UTC, datetime

    from app.engines.export.adapters import Ctx, review_findings_document

    spec = json.loads((Path(__file__).resolve().parents[2] / "shared" / "contracts" /
                       "review-findings-export-view.json").read_text(encoding="utf-8"))
    pid = _project(client, "Granskning")["id"]
    doc = write_json(tmp_path / "resp.json", response_doc(pid=pid, findings=[
        {"finding_id": "F001", "claim": "Kolumn F saknas – Åsa", "category": "risk", "severity": "high"},
        {"finding_id": "F002", "claim": "Summan i rad 9", "category": "risk", "severity": "low"},
        {"finding_id": "F003", "claim": "Dolt blad", "category": "data_quality", "severity": "high"}]))
    assert do_import(client, pid, doc).status_code == 201
    findings = services.review_loop.list_findings(pid)
    d = review_findings_document(findings, [], Ctx("P", "1.0.0", datetime.now(UTC)))
    table = next(t for t in d.tables() if t.id == spec["table"])
    keys = [c.key for c in table.columns]
    assert table.key_column == spec["key_column"] and set(spec["fields"]) <= set(keys)
    by_id = {f.id: f for f in findings}
    for row in table.rows:
        f = by_id[row[keys.index("id")]]
        for col, field in spec["fields"].items():
            v = getattr(f, field)
            assert row[keys.index(col)] == getattr(v, "value", v), (col, field)

    imp = findings[0].import_id
    tab = services.review_loop.list_findings(pid, severity="high", category="risk", import_id=imp)
    view = {"table": "review_findings", "key_column": "id", "description": "Severity: high; Category: risk",
            "filters": [{"column": "severity", "op": "eq", "value": "high"},
                        {"column": "category", "op": "eq", "value": "risk"},
                        {"column": "import", "op": "eq", "value": imp}]}
    job = _export(client, pid, {"module": "review_center", "source": {"kind": "review_findings"}, "mode": "view",
                                "format": "csv", "view": view})
    data, rec = _content(client, pid, job["result"]["export_id"])
    assert rec["rows_exported"] == len(tab) == 1 and rec["rows_total"] == 3
    z = zipfile.ZipFile(io.BytesIO(data))
    rows = list(csv.reader(io.StringIO(z.read(next(n for n in z.namelist() if n.endswith(".csv"))).decode("utf-8-sig"))))
    assert [r[0] for r in rows[1:]] == [f.id for f in tab]
    assert "Severity: high" in z.read("README.txt").decode("utf-8")


def test_xray_xlsx_lists_every_formula_from_the_stored_index(client, tmp_path):
    """An analysis with a small max_formulas stores a capped record; the export reads the stored dependency index and
    still lists every formula and every formula without a cached value."""
    book = _schedule_book(tmp_path / "Index.xlsx")
    pid = _project(client, "Export index")["id"]
    fid = _attach_path(client, pid, book)["id"]
    assert _xray(client, pid, fid, {"max_formulas": 3})["status"] == "succeeded"
    stored = client.get(f"{P}/{pid}/files/{fid}/xray").json()["xray"]
    assert stored["formulas_truncated"] and len(stored["formulas"]) == 3 and stored["formula_count"] > 3
    job = _export(client, pid, {"module": "workbook_xray", "source": {"kind": "xray", "file_id": fid}, "format": "xlsx"})
    data, rec = _content(client, pid, job["result"]["export_id"])
    wb = load_workbook(io.BytesIO(data), read_only=True)
    formulas = list(wb["Formulas (all " + f"{stored['formula_count']:,})"[:28]].iter_rows(values_only=True))
    assert len(formulas) == stored["formula_count"] + 1 and formulas[0][-1] == "Cached value"
    missing_title = next(n for n in wb.sheetnames if n.startswith("Formula cells without a cach"))
    assert sum(1 for _r in wb[missing_title].iter_rows(values_only=True)) == \
        stored["value_states"]["missing_cache_total"] + 1
    report = [r for r in wb["Report"].iter_rows(values_only=True)]
    assert not any("formulas are listed" in str(r[1]) for r in report if r[0] == "Incomplete because")

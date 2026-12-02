"""Report Studio engine: resolver, epistemic grouping, missing results, caps and every renderer."""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from datetime import datetime, timezone
from xml.dom import minidom

import pytest
from openpyxl import load_workbook

from app.engines.reporting import render, report_file_name, resolve_report
from app.engines.reporting import resolve as resolve_mod
from app.engines.reporting.render_pdf import encode_winansi, pdf_string, wrap
from app.models.reports import (MethodologySection, ReportDefinition, ReportFormat, ResultSection,
                                ResultsTableSection, TextSection)
from app.models.results import (AnalysisResult, EvidenceRef, Finding, FindingClass, Metric, MetricBasis, Provenance,
                                ResultStatus)

NOW = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)
R1 = "RES-20261201-000000000001"
R2 = "RES-20261201-000000000002"
R3 = "RES-20261201-000000000003"
GONE = "RES-20261201-0000000000ff"
FP = "a" * 64


def _result(rid: str, metrics: list[Metric], findings: list[Finding] | None = None, module: str = "statistics",
            title: str = "Descriptive statistics of Hours") -> AnalysisResult:
    return AnalysisResult(
        id=rid, project_id="prj_0123456789abcdef", created_at=NOW, module=module, kind="descriptive", title=title,
        status=ResultStatus.completed, summary="Hours of 8 employees.",
        provenance=Provenance(engine=module, engine_version="1.2.0", deterministic=True, seed=42,
                              input_fingerprint=FP, parameters={"columns": ["Hours"], "alpha": 0.05},
                              inputs=[{"kind": "table", "ref": "pfl_1:data", "fingerprint": "b" * 64}]),
        metrics=metrics, findings=findings or [])


FINDINGS = [
    Finding(id="F-rec", finding_class=FindingClass.recommendation, statement="Rebalance the Ops shifts."),
    Finding(id="F-fact", finding_class=FindingClass.fact, statement="Hours has 8 values.",
            evidence=[EvidenceRef(kind="column", ref="data:Hours")]),
    Finding(id="F-lim", finding_class=FindingClass.limitation, statement="Only one month of data."),
    Finding(id="F-unv", finding_class=FindingClass.unverified, statement="A reviewer says <b>Ops</b> is overloaded."),
    Finding(id="F-calc", finding_class=FindingClass.calculation, statement="Mean is 30 h."),
    Finding(id="F-ass", finding_class=FindingClass.assumption, statement="Contract hours are 40 h."),
    Finding(id="F-inf", finding_class=FindingClass.inference, statement="Groups differ (p = 0.04)."),
]

METRICS = [
    Metric(key="Hours.mean", label="Mean of Hours", value=30.0, unit="h", basis=MetricBasis.calculated),
    Metric(key="Hours.skew", label="Skewness of Hours", value=None, basis=MetricBasis.calculated,
           note="Fewer than 3 values"),
    Metric(key="Hours.n", label="Values used", value=8, basis=MetricBasis.measured),
]


def _definition(sections) -> ReportDefinition:
    return ReportDefinition(id="rpt_0123456789abcdef", project_id="prj_0123456789abcdef", version=3,
                            created_at=NOW, updated_at=NOW, title="Workload review Q4",
                            description="Why Ops is <overloaded> & what to do.", audience="Management",
                            sections=sections)


def _store(*results: AnalysisResult):
    by_id = {r.id: r for r in results}
    return lambda rid: by_id.get(rid)


def _full_report():
    r1 = _result(R1, METRICS, FINDINGS)
    r2 = _result(R2, [Metric(key="Hours.mean", label="Mean of Hours", value=33.5, unit="h",
                             basis=MetricBasis.calculated),
                      Metric(key="Hours.n", label="Values used", value=9, unit="rows", basis=MetricBasis.measured),
                      Metric(key="Hours.skew", label="Skewness of Hours", value=0.4, basis=MetricBasis.estimated)],
                 module="graph", title="Second run")
    d = _definition([
        TextSection(heading="Summary", body="First paragraph with *markdown*.\n\n=SUM(A1) is not a formula"),
        ResultSection(result_id=R1),
        ResultsTableSection(result_ids=[R1, R2]),
        ResultSection(result_id=GONE),
        MethodologySection(),
    ])
    return resolve_report(d, "Ward A", _store(r1, r2), NOW)


# ---------------------------------------------------------------- resolver
def test_findings_are_grouped_in_fixed_epistemic_order():
    rep = _full_report()
    sec = rep.sections[1]
    assert [g.finding_class.value for g in sec.finding_groups] == [
        "fact", "calculation", "assumption", "inference", "recommendation", "unverified", "limitation"]
    assert [g.findings[0].id for g in sec.finding_groups] == ["F-fact", "F-calc", "F-ass", "F-inf", "F-rec",
                                                              "F-unv", "F-lim"]
    assert sec.finding_groups[0].findings[0].evidence == ["column: data:Hours"]


def test_not_computable_metric_has_reason_and_is_never_zero():
    sec = _full_report().sections[1]
    skew = next(m for m in sec.metrics if m.key == "Hours.skew")
    assert skew.value is None and not skew.computable
    assert skew.display == "not computable" and skew.not_computable_reason == "Fewer than 3 values"
    mean = next(m for m in sec.metrics if m.key == "Hours.mean")
    assert mean.display == "30" and mean.unit == "h" and mean.basis == MetricBasis.calculated


def test_missing_result_is_an_explicit_block():
    rep = _full_report()
    gone = rep.sections[3]
    assert gone.missing and gone.result is None and "not in the project's results index" in gone.missing_reason
    assert rep.missing_result_ids == [GONE]
    assert rep.included_result_ids == [R1, R2, GONE]
    meth = rep.sections[4]
    assert [e.result_id for e in meth.entries] == [R1, R2] and meth.missing_result_ids == [GONE]
    assert meth.entries[0].provenance.seed == 42 and meth.entries[0].provenance.engine_version == "1.2.0"


def test_results_table_compares_only_matching_unit_and_basis():
    table = _full_report().sections[2]
    rows = {r.key: r for r in table.rows}
    assert rows["Hours.mean"].comparable and [c.display for c in rows["Hours.mean"].cells] == ["30", "33.5"]
    assert not rows["Hours.n"].comparable and "Units differ" in rows["Hours.n"].reason
    assert rows["Hours.n"].cells == []
    assert not rows["Hours.skew"].comparable and "Bases differ" in rows["Hours.skew"].reason
    assert table.comparable


def test_results_table_with_nothing_comparable_says_why():
    r1 = _result(R1, [Metric(key="a", label="A", value=1, unit="h", basis=MetricBasis.measured)])
    r3 = _result(R3, [Metric(key="a", label="A", value=60, unit="min", basis=MetricBasis.measured)])
    rep = resolve_report(_definition([ResultsTableSection(result_ids=[R1, R3, GONE])]), "P", _store(r1, r3), NOW)
    t = rep.sections[0]
    assert not t.comparable
    assert any("No metric has the same unit and basis" in n for n in t.notes)
    assert any(GONE in n for n in t.notes)
    assert t.columns[2].missing


def test_metric_and_finding_caps_are_stated(monkeypatch):
    monkeypatch.setattr(resolve_mod, "MAX_METRIC_ROWS", 5)
    monkeypatch.setattr(resolve_mod, "MAX_FINDINGS_PER_GROUP", 2)
    metrics = [Metric(key=f"m{i}", label=f"M {i}", value=i, basis=MetricBasis.measured) for i in range(12)]
    findings = [Finding(id=f"F{i}", finding_class=FindingClass.fact, statement=f"fact {i}") for i in range(7)]
    rep = resolve_report(_definition([ResultSection(result_id=R1)]), "P", _store(_result(R1, metrics, findings)), NOW)
    sec = rep.sections[0]
    assert len(sec.metrics) == 5 and sec.metrics_omitted == 7
    assert len(sec.finding_groups[0].findings) == 2 and sec.finding_groups[0].omitted == 5
    assert len(rep.metric_table) == 12  # the flat table behind CSV/XLSX keeps every metric up to its own cap
    md = render(rep, ReportFormat.md).content.decode()
    assert "7 more rows omitted" in md and "5 more facts omitted" in md


# ---------------------------------------------------------------- PDF
def _pdf_objects(data: bytes) -> dict[int, bytes]:
    return {int(m.group(1)): m.group(2) for m in re.finditer(rb"(\d+) 0 obj\n(.*?)\nendobj\n", data, re.S)}


def _unescape(s: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(s):
        c = s[i]
        if c == 0x5C:
            nxt = s[i + 1:i + 4]
            if re.fullmatch(rb"[0-7]{3}", nxt):
                out.append(int(nxt, 8))
                i += 4
                continue
            out.append(s[i + 1])
            i += 2
            continue
        out.append(c)
        i += 1
    return bytes(out)


def pdf_text(data: bytes) -> list[str]:
    """Text of every page, from our own uncompressed content streams."""
    pages = []
    for body in _pdf_objects(data).values():
        m = re.match(rb"<< /Length (\d+) >>\nstream\n(.*)endstream$", body, re.S)
        if not m:
            continue
        stream = m.group(2)
        assert len(stream) == int(m.group(1))
        stream.decode("ascii")  # content streams are pure ASCII
        strings = re.findall(rb"\(((?:\\.|[^\\)])*)\) Tj", stream)
        pages.append(" ".join(_unescape(s).decode("cp1252") for s in strings))
    return pages


def check_pdf_structure(data: bytes) -> int:
    assert data.startswith(b"%PDF-1.4\n") and data.endswith(b"%%EOF\n")
    startxref = int(re.search(rb"startxref\n(\d+)\n%%EOF\n$", data).group(1))
    assert data[startxref:startxref + 5] == b"xref\n"
    header = re.match(rb"xref\n0 (\d+)\n", data[startxref:])
    count = int(header.group(1))
    table = data[startxref + header.end():]
    entries = [table[i * 20:(i + 1) * 20] for i in range(count)]
    assert entries[0] == b"0000000000 65535 f \n"
    for num, e in enumerate(entries[1:], start=1):
        assert len(e) == 20 and e.endswith(b" 00000 n \n")
        off = int(e[:10])
        assert data[off:off + len(f"{num} 0 obj\n")] == f"{num} 0 obj\n".encode()
    assert f"/Size {count}".encode() in data
    objs = _pdf_objects(data)
    pages_obj = objs[2].decode()
    kids = re.findall(r"(\d+) 0 R", pages_obj)
    n = int(re.search(r"/Count (\d+)", pages_obj).group(1))
    assert len(kids) == n
    assert sum(1 for o in objs.values() if b"/Type /Page " in o) == n
    assert b"/BaseFont /Helvetica /Encoding /WinAnsiEncoding" in data
    assert b"/BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding" in data
    return n


def test_pdf_is_structurally_valid_with_extractable_text():
    out = render(_full_report(), ReportFormat.pdf)
    assert out.media_type == "application/pdf" and out.notes == []
    n = check_pdf_structure(out.content)
    text = " ".join(pdf_text(out.content))
    for needle in ("Workload review Q4", "Facts (1)", "Calculations (1)", "Unverified statements (1)",
                   "Limitations (1)", "not computable: Fewer than 3 values", "MISSING RESULT " + GONE,
                   "Methodology", "Units differ", f"Page 1 of {n}", "Why Ops is <overloaded> & what to do."):
        assert needle in text, needle


def test_pdf_replaces_non_winansi_characters_and_counts_them():
    d = _definition([TextSection(body="Kanji 漢字 and emoji \U0001F600, euro €, åäö ok,"
                                       " (parens) and back\\slash, control \x07.")])
    rep = resolve_report(d, "P", _store(), NOW)
    out = render(rep, ReportFormat.pdf)
    check_pdf_structure(out.content)
    assert len(out.notes) == 1 and out.notes[0].startswith("4 character(s)")
    text = " ".join(pdf_text(out.content))
    assert "Kanji ?? and emoji ?, euro €, åäö ok, (parens) and back\\slash, control ?." in text
    assert "Rendering notes" in text and "4 character(s) outside" in text


def test_winansi_helpers():
    assert encode_winansi("a€漢\x01\t") == (b"a\x80?? ", 2)
    assert pdf_string(b"(a)\\\x80") == "\\(a\\)\\\\\\200"
    lines = wrap(b"x" * 300, False, 10, 100)
    assert len(lines) > 1 and b"".join(lines) == b"x" * 300


def test_pdf_paginates_long_reports_and_repeats_table_headers():
    metrics = [Metric(key=f"m{i}", label=f"Metric number {i} " + "long label " * 3, value=i * 1.5, unit="h",
                      basis=MetricBasis.measured) for i in range(150)]
    rep = resolve_report(_definition([ResultSection(result_id=R1), TextSection(body="word " * 3000)]), "P",
                         _store(_result(R1, metrics)), NOW)
    out = render(rep, ReportFormat.pdf).content
    n = check_pdf_structure(out)
    assert n >= 5
    pages = pdf_text(out)
    assert len(pages) == n
    assert all(f"Page {i} of {n}" in p for i, p in enumerate(pages, start=1))
    assert sum(1 for p in pages if "Metric Value Unit Basis" in p) >= 2  # header row repeated after page breaks


# ---------------------------------------------------------------- DOCX
def test_docx_is_valid_ooxml_with_headings_and_tables():
    out = render(_full_report(), ReportFormat.docx)
    z = zipfile.ZipFile(io.BytesIO(out.content))
    names = set(z.namelist())
    assert {"[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/styles.xml",
            "word/_rels/document.xml.rels"} <= names
    for name in names:
        minidom.parseString(z.read(name))  # every part is well-formed XML
    ct = z.read("[Content_Types].xml").decode()
    assert "/word/document.xml" in ct and "/word/styles.xml" in ct
    assert "styles.xml" in z.read("word/_rels/document.xml.rels").decode()
    styles = z.read("word/styles.xml").decode()
    for sid in ("Heading1", "Heading2", "Heading3"):
        assert f'w:styleId="{sid}"' in styles
    doc = z.read("word/document.xml").decode()
    assert 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"' in doc
    assert "<w:tbl>" in doc and 'w:val="Heading2"' in doc and 'w:val="Heading3"' in doc
    assert "Why Ops is &lt;overloaded&gt; &amp; what to do." in doc
    assert "A reviewer says &lt;b&gt;Ops&lt;/b&gt; is overloaded." in doc
    dom = minidom.parseString(z.read("word/document.xml"))
    for tc in dom.getElementsByTagName("w:tc"):
        assert tc.getElementsByTagName("w:p"), "every table cell needs a paragraph"


def test_docx_strips_characters_invalid_in_xml():
    rep = resolve_report(_definition([TextSection(body="bell \x07 and nul \x00 end")]), "P", _store(), NOW)
    z = zipfile.ZipFile(io.BytesIO(render(rep, ReportFormat.docx).content))
    doc = z.read("word/document.xml")
    minidom.parseString(doc)
    assert b"bell ? and nul ? end" in doc


# ---------------------------------------------------------------- XLSX
def test_xlsx_numbers_are_numbers_and_nothing_is_a_formula():
    out = render(_full_report(), ReportFormat.xlsx)
    wb = load_workbook(io.BytesIO(out.content))
    assert {"Report", "Text", "Results", "Metrics", "Findings", "Comparison", "Methodology",
            "Provenance"} <= set(wb.sheetnames)
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                assert cell.data_type != "f", (ws.title, cell.coordinate)
    text_rows = list(wb["Text"].iter_rows(values_only=True))
    assert text_rows[1][2].endswith("=SUM(A1) is not a formula")
    metrics = list(wb["Metrics"].iter_rows(values_only=True))
    header = metrics[0]
    rows = {r[header.index("Key")]: r for r in metrics[1:] if r[0] == R1}
    assert rows["Hours.mean"][header.index("Value")] == 30.0
    assert isinstance(rows["Hours.n"][header.index("Value")], int)
    skew = rows["Hours.skew"]
    assert skew[header.index("Value")] is None and skew[header.index("Computable")] is False
    assert skew[header.index("Reason")] == "not computable: Fewer than 3 values"
    findings = list(wb["Findings"].iter_rows(values_only=True))
    assert [r[2] for r in findings[1:]] == ["fact", "calculation", "assumption", "inference", "recommendation",
                                            "unverified", "limitation"]
    prov = list(wb["Provenance"].iter_rows(values_only=True))
    assert {r[0] for r in prov[1:]} == {R1, R2}
    assert any(r[1] == GONE and r[2] is True for r in wb["Results"].iter_rows(values_only=True))


def test_xlsx_text_starting_with_equals_stays_text():
    r = _result(R1, [Metric(key="f", label="=HYPERLINK(\"x\")", value="=1+1", basis=MetricBasis.measured)])
    rep = resolve_report(_definition([ResultSection(result_id=R1)]), "P", _store(r), NOW)
    wb = load_workbook(io.BytesIO(render(rep, ReportFormat.xlsx).content))
    row = list(wb["Metrics"].iter_rows(min_row=2, values_only=True))[0]
    assert row[3] == '=HYPERLINK("x")' and row[4] == "=1+1"
    assert all(c.data_type == "s" for c in wb["Metrics"][2] if isinstance(c.value, str))


# ---------------------------------------------------------------- HTML / Markdown / JSON / CSV
def test_html_is_self_contained_escaped_and_grouped():
    html = render(_full_report(), ReportFormat.html).content.decode()
    assert html.startswith("<!DOCTYPE html>") and "<style>" in html
    assert "<script" not in html.lower() and "src=" not in html and "href=" not in html and "@import" not in html
    assert "A reviewer says &lt;b&gt;Ops&lt;/b&gt; is overloaded." in html
    assert "Why Ops is &lt;overloaded&gt; &amp; what to do." in html
    order = [html.index(f"Findings: {label} (1)") for label in ("Facts", "Calculations", "Assumptions",
                                                                "Inferences", "Recommendations",
                                                                "Unverified statements", "Limitations")]
    assert order == sorted(order)
    assert 'class="missing"' in html and "@media print" in html
    assert "not computable: Fewer than 3 values" in html


def test_markdown_escapes_generated_text_and_neutralises_html_in_user_text():
    md = render(_full_report(), ReportFormat.md).content.decode()
    assert md.startswith("# Workload review Q4\n")
    assert "Why Ops is &lt;overloaded&gt; &amp; what to do." in md
    assert "A reviewer says \\<b\\>Ops\\</b\\> is overloaded." in md
    assert not re.search(r"(?m)^## Findings", md) and "### Findings: Facts (1)" in md
    assert "> **MISSING RESULT " + GONE in md


def test_json_is_the_schema_versioned_resolved_model():
    data = json.loads(render(_full_report(), ReportFormat.json).content)
    assert data["schema_version"] == "workforge.report/1"
    assert [s["type"] for s in data["sections"]] == ["text", "result", "results_table", "result", "methodology"]
    assert data["missing_result_ids"] == [GONE]


def test_csv_lists_every_metric_of_every_included_result_once():
    out = render(_full_report(), ReportFormat.csv)
    rows = list(csv.reader(io.StringIO(out.content.decode("utf-8-sig"))))
    assert rows[0][:8] == ["result_id", "module", "key", "label", "value", "unit", "basis", "direction"]
    body = rows[1:]
    assert [(r[0], r[2]) for r in body] == [(R1, "Hours.mean"), (R1, "Hours.skew"), (R1, "Hours.n"),
                                            (R2, "Hours.mean"), (R2, "Hours.n"), (R2, "Hours.skew")]
    skew = body[1]
    assert skew[4] == "" and skew[8] == "false" and skew[9] == "Fewer than 3 values"
    assert body[0][4] == "30.0" and body[0][5] == "h" and body[0][6] == "calculated"


def test_file_names_are_safe_for_the_save_dialog():
    pat = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,115}\.(pdf|docx|xlsx|html|md|json|csv)$")
    for title in ("Workload review Q4", "Överstunden / \"quotes\" <x>", "...", "漢字", "x" * 300):
        for fmt in ReportFormat:
            name = report_file_name(title, "rpt_0123456789abcdef", fmt)
            assert pat.match(name), name
    assert report_file_name("Överstunden", "rpt_0123456789abcdef", ReportFormat.pdf) == \
        "Overstunden_rpt_0123456789abcdef.pdf"


@pytest.mark.parametrize("fmt", list(ReportFormat))
def test_empty_report_renders_in_every_format(fmt):
    rep = resolve_report(_definition([]), "P", _store(), NOW)
    out = render(rep, fmt)
    assert out.content

"""Export engine: document model, renderers (PDF, XLSX, CSV, JSON, HTML, SVG, PNG) and the current-view rules."""

from __future__ import annotations

import csv
import io
import json
import re
import struct
import zipfile
import zlib
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree

import pytest
from openpyxl import load_workbook

from app.engines.export.chart import MAX_CATEGORIES, to_png, to_svg
from app.engines.export.document import (BulletBlock, ChartBlock, Column, ExportDocument, KeyValueBlock, Section,
                                         TableBlock, TextBlock, canonical_sha256)
from app.engines.export.render_data import render_charts, render_csv, render_html, render_json, render_xlsx
from app.engines.export.render_pdf import MAX_PDF_ROWS, render_pdf
from app.engines.export.view import apply_view, cell_text
from app.models.exports import ExportView
from tests.engines.reporting.test_reporting_engine import check_pdf_structure, pdf_text

REPO = Path(__file__).resolve().parents[4]
PARITY = REPO / "shared" / "fixtures" / "export-view-parity.json"
NOW = datetime(2026, 12, 7, 10, 30, tzinfo=UTC)


def _doc(sections: list[Section], complete: bool = True, payload=None) -> ExportDocument:
    payload = payload if payload is not None else {"x": 1}
    return ExportDocument(
        title="Analys – Åsa & Örjan", module="statistics_lab", module_label="Statistics Lab", source_label="Result R1",
        project_name="Projekt Ö", generated_at=NOW, workforge_version="1.0.0", engine="statistics", engine_version="1.0",
        mode="full", complete=complete, status_reasons=[] if complete else ["Budget exhausted after 10 000 cells."],
        metadata=[("Project", "Projekt Ö"), ("Seed", None)], parameters={"alpha": 0.05}, warnings=["Varning: få värden"],
        sections=sections, payload=payload, source_sha256=canonical_sha256(payload))


def _table(n: int, tid: str = "rows", title: str = "Rader") -> TableBlock:
    return TableBlock(id=tid, title=title, columns=[Column("key", "Nyckel"), Column("name", "Namn"),
                                                     Column("value", "Värde", "number", "h"),
                                                     Column("formula", "Formel", "formula_text")],
                      rows=[[f"r{i:05d}", f"Rad {i} – Å", (i * 0.1 if i % 7 else None), f"=SUM(A{i}:B{i})"]
                            for i in range(n)], key_column="key")


def _bar(n: int = 5, cid: str = "bars", missing: bool = True) -> ChartBlock:
    vals = [float(i + 1) for i in range(n)]
    if missing and n > 2:
        vals[2] = None  # type: ignore[call-overload]
    return ChartBlock(cid, "Timmar per blad", "hbar", categories=[f"Blad Ö{i} <&>" for i in range(n)],
                      series=[("Timmar", vals)], value_label="timmar", unit="h")


# ---------------------------------------------------------------- PDF
def test_pdf_toc_page_numbers_point_at_the_headings():
    sections = [Section(f"s{i}", f"Avsnitt {i}", [TextBlock("Inledning"), _table(60 + i * 40, f"t{i}", f"Tabell {i}")])
                for i in range(6)]
    data, notes = render_pdf(_doc(sections))
    n = check_pdf_structure(data)
    pages = pdf_text(data)
    assert len(pages) == n and notes == []
    toc_page = next(i for i, p in enumerate(pages) if "Contents" in p)
    for i in range(6):
        m = re.search(rf"Avsnitt {i} (\d+)", pages[toc_page])
        assert m, i
        target = int(m.group(1))
        first = next(k for k, p in enumerate(pages) if k > toc_page and f"Avsnitt {i}" in p)
        assert target == first + 1, (i, target, first + 1)
    assert all(f"Page {k + 1} of {n}" in p for k, p in enumerate(pages))
    assert all("WorkForge 1.0.0 | Statistics Lab" in p for p in pages[1:])  # running header


def test_pdf_long_table_repeats_header_keeps_rows_whole_and_caps_with_a_note():
    t = _table(MAX_PDF_ROWS + 250)
    data, notes = render_pdf(_doc([Section("a", "Lång tabell", [t])]))
    check_pdf_structure(data)
    pages = pdf_text(data)
    body_pages = [p for p in pages if "r00" in p or "r01" in p]
    assert len(body_pages) > 20
    assert all("Nyckel" in p for p in body_pages)  # header repeated on every page of the table
    text = " ".join(pages)
    assert f"r{MAX_PDF_ROWS - 1:05d}" in text and f"r{MAX_PDF_ROWS:05d}" not in text
    assert "250 more rows are not shown in the PDF" in text
    assert any("first 1,500 of 1,750 rows" in n for n in notes)
    # every row is printed whole on one page (key and name of a row are on the same page)
    for k in range(0, MAX_PDF_ROWS, 97):
        holder = [p for p in pages if f"r{k:05d}" in p]
        assert len(holder) == 1 and f"Rad {k} " in holder[0]


def test_pdf_marks_incomplete_missing_values_and_swedish_text():
    sec = [Section("a", "Översikt", [KeyValueBlock([("Medel", 1.5), ("Skevhet", None)]),
                                      BulletBlock(["Punkt ett – Åäö"]), _bar()])]
    data, notes = render_pdf(_doc(sec, complete=False))
    text = " ".join(pdf_text(data))
    assert "INCOMPLETE ANALYSIS. Budget exhausted after 10 000 cells." in text
    assert "Skevhet (missing)" in text and "Punkt ett – Åäö" in text
    assert "missing" in text and "FULL REPORT | INCOMPLETE" in text
    assert notes == []
    data, notes = render_pdf(_doc([Section("a", "Kanji 漢字", [TextBlock("☃")])]))
    assert any("replaced with '?'" in n for n in notes)
    assert "Rendering notes" in " ".join(pdf_text(data))


# ---------------------------------------------------------------- XLSX / CSV / JSON / HTML
def test_xlsx_keeps_types_exact_floats_missing_cells_and_formula_text():
    t = _table(40)
    t.rows.append(["exact", "x", 0.1 + 0.2, "=1+1"])
    data, notes = render_xlsx(_doc([Section("a", "Tabell", [t, _bar()])]))
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames[:2] == ["Report", "Columns"] and "Rader" in wb.sheetnames
    ws = wb["Rader"]
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0] == ("Nyckel", "Namn", "Värde (h)", "Formel")
    assert rows[1][2] is None  # i = 0 -> missing (never 0)
    assert rows[2][2] == 0.1 and rows[-1][2] == 0.1 + 0.2  # 0.30000000000000004 survives
    assert rows[-1][3] == "=1+1" and ws.cell(row=len(rows), column=4).data_type == "s"  # text, never a formula
    cols = list(wb["Columns"].iter_rows(values_only=True))
    assert ("rows", "Rader", "value", "Värde", "number", "h", 41) in cols
    chart = list(wb["Chart Timmar per blad"].iter_rows(values_only=True))
    assert chart[0] == ("Category", "Timmar") and chart[3][1] is None
    report = dict((r[0], r[1]) for r in wb["Report"].iter_rows(values_only=True))
    assert report["Analysis complete"] == "yes" and report["Seed"] is None


def test_csv_zip_and_json_round_trip():
    t = _table(25)
    doc = _doc([Section("a", "Tabell", [t, KeyValueBlock([("k", 1)])])], complete=False)
    data, notes, ext = render_csv(doc)
    assert ext == "zip"
    z = zipfile.ZipFile(io.BytesIO(data))
    meta = json.loads(z.read("metadata.json"))
    assert meta["complete"] is False and meta["tables"][0]["rows"] == 25
    raw = z.read(meta["tables"][0]["file"])
    assert raw.startswith("﻿".encode())
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    assert rows[0] == ["Nyckel", "Namn", "Värde (h)", "Formel"]
    assert rows[1][2] == "" and rows[2][2] == repr(0.1) and rows[3][1] == "Rad 2 – Å"
    assert "INCOMPLETE ANALYSIS" in z.read("README.txt").decode()

    payload = {"vals": [0.1 + 0.2, None, "Åsa"], "nested": {"deep": [1, 2]}}
    data, _n = render_json(_doc([Section("a", "T", [t])], payload=payload))
    out = json.loads(data)
    assert out["payload"] == payload and out["source_sha256"] == canonical_sha256(payload)
    assert out["sections"][0]["blocks"][0]["rows"][1][2] == 0.1
    assert out["complete"] is True and out["warnings"] == ["Varning: få värden"]


def test_html_is_self_contained_escaped_and_marks_status():
    t = _table(5)
    t.rows.append(["<script>alert(1)</script>", "x", 1.0, "=A1"])
    data, _n = render_html(_doc([Section("a", "T", [t, _bar()])], complete=False))
    html = data.decode()
    assert "<script" not in html.replace("&lt;script", "")
    assert "&lt;script&gt;" in html and "INCOMPLETE" in html and "<svg" in html
    # nothing is loaded from outside (the only URL is the SVG namespace identifier)
    assert not re.search(r"(src|href)\s*=", html) and "url(" not in html
    assert set(re.findall(r"https?://[^\s\"'<>]+", html)) <= {"http://www.w3.org/2000/svg"}
    assert "Content-Security-Policy" in html


# ---------------------------------------------------------------- charts
def _png_info(data: bytes) -> tuple[int, int, bytes]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat = 8, b""
    w = h = 0
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        (crc,) = struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])
        assert crc == zlib.crc32(kind + body) & 0xFFFFFFFF
        if kind == b"IHDR":
            w, h = struct.unpack(">II", body[:8])
        if kind == b"IDAT":
            idat += body
        pos += 12 + length
    return w, h, zlib.decompress(idat)


def test_png_and_svg_charts_are_valid_and_readable():
    spec = _bar(8)
    w, h, raw = _png_info(to_png(spec)[0])
    assert w >= 1000 and h > 100
    assert len(raw) in (h * (1 + w * 3), h * (1 + w * 4))
    svg = to_svg(spec)
    root = ElementTree.fromstring(svg)
    texts = [t.text for t in root.iter("{http://www.w3.org/2000/svg}text")]
    assert "Blad Ö0 <&>" in texts and "missing" in texts and "Timmar per blad" in texts
    many = _bar(MAX_CATEGORIES + 5, missing=False)
    assert f"first {MAX_CATEGORIES} of {MAX_CATEGORIES + 5}" in to_svg(many)
    matrix = ChartBlock("m", "Matris", "matrix", row_labels=["A", "B"], col_labels=["A", "B"],
                        matrix=[[None, 3.0], [1.0, None]], value_label="refs")
    ElementTree.fromstring(to_svg(matrix))
    _png_info(to_png(matrix)[0])
    _bytes, unknown = to_png(ChartBlock("u", "漢字", "hbar", categories=["x"], series=[("s", [1.0])]))
    assert unknown == 2


def test_render_charts_selects_one_or_zips_all():
    doc = _doc([Section("a", "T", [_bar(4, "one"), _bar(3, "two")])])
    data, _n, ext = render_charts(doc, "svg", "two")
    assert ext == "svg" and data.startswith(b"<svg")
    data, _n, ext = render_charts(doc, "png", None)
    assert ext == "zip" and len(zipfile.ZipFile(io.BytesIO(data)).namelist()) == 2
    with pytest.raises(LookupError, match="unknown_chart"):
        render_charts(doc, "png", "nope")
    with pytest.raises(LookupError, match="no_charts"):
        render_charts(_doc([Section("a", "T", [_table(2)])]), "png", None)


# ---------------------------------------------------------------- current view (shared with the frontend)
def test_view_rules_match_the_shared_parity_fixture():
    fx = json.loads(PARITY.read_text(encoding="utf-8"))
    cols, rows = fx["columns"], fx["rows"]
    ki = cols.index(fx["key_column"])
    for case in fx["cases"]:
        view = ExportView.model_validate(case["view"])
        if "error" in case:
            with pytest.raises(KeyError, match=case["error"]):
                apply_view(cols, rows, view, fx["key_column"])
            continue
        out_cols, out_rows = apply_view(cols, rows, view, fx["key_column"])
        assert out_cols == case.get("columns", cols), case["name"]
        k = out_cols.index(fx["key_column"]) if fx["key_column"] in out_cols else None
        keys = [r[k] for r in out_rows] if k is not None else []
        assert keys == case["keys"], case["name"]
        if "first_row" in case:
            assert out_rows[0] == case["first_row"], case["name"]
    assert ki == 0


def test_cell_text_matches_javascript_number_formatting():
    assert [cell_text(v) for v in (30.0, 1e-7, 1e21, 0.1, -3.0, 1e300, True, None)] == \
        ["30", "1e-7", "1e+21", "0.1", "-3", "1e+300", "true", ""]


def test_xray_anomalies_table_uses_the_shared_view_columns(tmp_path):
    """The X-Ray screen filters with the keys in shared/contracts/xray-export-view.json; the export must match."""
    import openpyxl

    from app.engines.export.adapters import Ctx, xray_document
    from app.engines.workbook_xray import analyze_workbook
    from app.models.xray import XRayRecord, XRayRequest

    spec = json.loads((REPO / "shared" / "contracts" / "xray-export-view.json").read_text(encoding="utf-8"))
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in range(1, 13):
        ws[f"A{r}"], ws[f"B{r}"] = r, r * 2
        ws[f"C{r}"] = f"=A{r}+B{r}" if r != 6 else f"=A{r}*B{r}"
    ws["C9"] = 5  # a constant inside the formula run (run break)
    path = tmp_path / "book.xlsx"
    wb.save(path)
    x = analyze_workbook(path)
    rec = XRayRecord(xray_id="xry_0000000000000002", file_id="pfl_1", project_id="p", created_at=NOW,
                     sha256=x.sha256, parameters=XRayRequest(), xray=x)
    doc = xray_document(rec, [], Ctx("P", "1.0.0", NOW), "book.xlsx")
    table = next(t for t in doc.tables() if t.id == spec["table"])
    keys = [c.key for c in table.columns]
    assert table.key_column == spec["key_column"] and set(spec["fields"]) <= set(keys)
    findings = {f.finding_key: f for f in list(x.inconsistencies) + list(x.run_breaks)}
    assert len(table.rows) == len(findings) >= 2
    for row in table.rows:
        f = findings[row[keys.index("key")]]
        for col, field in spec["fields"].items():
            assert row[keys.index(col)] == getattr(f, field), (col, field)


def test_renderers_tick_between_tables_and_a_tick_can_stop_rendering():
    from app.engines.export.render_data import MAX_HTML_ROWS, TICK_ROWS

    doc = _doc([Section("a", "T", [_table(TICK_ROWS * 2 + 10, "big", "Stor"), _table(5, "small", "Liten")])])
    seen: list[str] = []
    render_xlsx(doc, seen.append)
    assert [m for m in seen if m.startswith("XLSX: Stor")] == [f"XLSX: Stor ({n:,} of {TICK_ROWS * 2 + 10:,} rows)"
                                                             for n in (0, TICK_ROWS, TICK_ROWS * 2)]
    seen.clear()
    render_pdf(doc, seen.append)
    assert "PDF: Stor" in seen and "PDF: Liten" in seen

    class Stop(Exception):
        pass

    def stop(message: str) -> None:
        if "Liten" in message:
            raise Stop

    for fn in (render_pdf, render_xlsx, render_html):
        with pytest.raises(Stop):
            fn(doc, stop)
    html, notes = render_html(doc)
    assert any(f"first {MAX_HTML_ROWS:,} of {TICK_ROWS * 2 + 10:,} rows" in n for n in notes)
    assert f"r{MAX_HTML_ROWS - 1:05d}" in html.decode() and f"r{MAX_HTML_ROWS:05d}" not in html.decode()
    data, _n = render_json(doc)
    assert b'\n' not in data[:200] and json.loads(data)["sections"][0]["blocks"][0]["rows"][-1][0] == f"r{TICK_ROWS * 2 + 9:05d}"


def test_csv_escapes_text_a_spreadsheet_would_run_as_a_formula():
    t = TableBlock(id="t", title="Svar", columns=[Column("text", "Text"), Column("n", "Tal", "number")],
                   rows=[["=HYPERLINK(\"http://example.invalid\",\"x\")", -1.5], ["+1+1", float("-inf")],
                         ["-2", 3], ["@SUM(A1)", None], ["vanlig text", 0.0]], key_column=None)
    data, notes, _ext = render_csv(_doc([Section("a", "Svar", [t])]))
    z = zipfile.ZipFile(io.BytesIO(data))
    meta = json.loads(z.read("metadata.json"))
    rows = list(csv.reader(io.StringIO(z.read(meta["tables"][0]["file"]).decode("utf-8-sig"))))
    assert [r[0] for r in rows[1:]] == ["'=HYPERLINK(\"http://example.invalid\",\"x\")", "'+1+1", "'-2", "'@SUM(A1)",
                                        "vanlig text"]
    assert [r[1] for r in rows[1:]] == ["-1.5", "'-inf", "3", "", "0.0"]   # real numbers are not touched
    assert any("apostrophe" in n and "5 text field(s)" in n for n in notes)
    assert "apostrophe" in z.read("README.txt").decode()
    # the JSON export keeps the exact text
    out = json.loads(render_json(_doc([Section("a", "Svar", [t])]))[0])
    assert out["sections"][0]["blocks"][0]["rows"][0][0].startswith("=HYPERLINK")


def test_xray_export_lists_every_formula_and_unknown_from_the_index(tmp_path):
    """The record caps its formula list (max_formulas); with the stored index the export lists every formula and every
    formula without a cached value, and the 'only N formulas listed' reason no longer applies to the file."""
    import openpyxl

    from app.engines.export.adapters import Ctx, xray_document
    from app.engines.workbook_xray.engine import analyze_workbook_with_index
    from app.engines.workbook_xray.index import XRayIndex
    from app.models.xray import XRayRecord, XRayRequest

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Calc"
    for r in range(1, 21):
        ws[f"A{r}"] = r
        ws[f"B{r}"] = f"=A{r}*2"          # openpyxl stores no cached result: every formula is unknown
    path = tmp_path / "capped.xlsx"
    wb.save(path)
    x, idx_bytes = analyze_workbook_with_index(path, max_formulas=5)
    assert x.formulas_truncated and x.formula_count == 20 and len(x.formulas) == 5
    assert x.value_states.missing_cache_total == 20 and len(x.value_states.missing_cache_cells) == 20
    rec = XRayRecord(xray_id="xry_0000000000000003", file_id="pfl_1", project_id="p", created_at=NOW,
                     sha256=x.sha256, parameters=XRayRequest(max_formulas=5), xray=x)

    without = xray_document(rec, [], Ctx("P", "1.0.0", NOW), "capped.xlsx")
    assert not without.complete and any("formulas are listed" in r for r in without.status_reasons)
    t = next(t for t in without.tables() if t.id == "formulas")
    assert len(t.rows) == 5 and t.title == "Formulas (first 5 of 20)"

    doc = xray_document(rec, [], Ctx("P", "1.0.0", NOW), "capped.xlsx", index=XRayIndex(idx_bytes))
    assert doc.complete and doc.status_reasons == []
    formulas = next(t for t in doc.tables() if t.id == "formulas")
    keys = [c.key for c in formulas.columns]
    assert len(formulas.rows) == 20 and formulas.title == "Formulas (all 20)"
    assert [r[keys.index("cell")] for r in formulas.rows[:3]] == ["B1", "B2", "B3"]     # spreadsheet order
    assert {r[keys.index("cached_state")] for r in formulas.rows} == {"missing_cache"}
    assert formulas.rows[0][keys.index("normalized")] is not None                      # listed in the record
    assert formulas.rows[-1][keys.index("normalized")] is None                         # only in the index
    missing = next(t for t in doc.tables() if t.id == "missing_cache")
    assert len(missing.rows) == 20 and missing.title.endswith("(all 20)")
    assert missing.rows[0] == ["Calc", "B1", "=A1*2"]
    values = next(b for s in doc.sections if s.id == "values" for b in s.blocks if isinstance(b, KeyValueBlock))
    assert dict(values.items)["Formulas returning empty text (a known value, not missing)"] == 0


def test_chart_images_of_an_incomplete_analysis_say_so():
    from app.engines.export.render_data import render_charts

    incomplete = _doc([Section("a", "T", [_bar()])], complete=False)
    svg, _notes, ext = render_charts(incomplete, "svg", None)
    assert ext == "svg" and "INCOMPLETE ANALYSIS" in svg.decode() and "Budget exhausted" in svg.decode()
    complete = _doc([Section("a", "T", [_bar()])])
    assert "INCOMPLETE" not in render_charts(complete, "svg", None)[0].decode()
    png, _n, _e = render_charts(incomplete, "png", None)
    assert png.startswith(b"\x89PNG")

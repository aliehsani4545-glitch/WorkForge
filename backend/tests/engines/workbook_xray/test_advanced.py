"""Advanced Workbook X-Ray: anomaly classes, run breaks, cached values / unknowns, graph coverage, the dependency
index, priority expansion, architecture roles and Fast vs Deep. All workbooks are generated synthetic fixtures."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

import openpyxl
import pytest

from app.core.errors import ValidationFailed
from app.engines.workbook_xray import analyze_workbook
from app.engines.workbook_xray.anomalies import difference, finding_key, periodic
from app.engines.workbook_xray.engine import analyze_workbook_with_index
from app.engines.workbook_xray.index import XRayIndex, parse_target


def save(tmp_path: Path, build, name: str = "book.xlsx") -> Path:
    wb = openpyxl.Workbook()
    build(wb)
    path = tmp_path / name
    wb.save(path)
    return path


def by_cell(xray, kind_list: str = "inconsistencies"):
    return {(f.sheet, f.cell, f.direction): f for f in getattr(xray, kind_list)}


def inject_cached(path: Path, values: dict[str, tuple[str | None, str]]) -> None:
    """Rewrite sheet1.xml in place so that the formula cells named in ``values`` carry a cached result.

    values: cell -> (t attribute or None, <v> text). The test fixture is a generated file, never a user workbook.
    """
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    xml = parts["xl/worksheets/sheet1.xml"].decode("utf-8")
    for cell, (t, v) in values.items():
        m = re.search(rf'<c r="{cell}"( t="[a-z]+")?><f>(.*?)</f><v ?/>(</c>)?', xml)
        assert m, cell
        t_attr = f' t="{t}"' if t else ""
        xml = xml[:m.start()] + f'<c r="{cell}"{t_attr}><f>{m.group(2)}</f><v>{v}</v></c>' + xml[m.end():]
    parts["xl/worksheets/sheet1.xml"] = xml.encode("utf-8")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, data in parts.items():
            z.writestr(n, data)


# ---------------------------------------------------------------- classification helpers
def test_difference_kinds():
    assert difference("=R[0]C[-2]+R[0]C[-1]", "=R[0]C[-3]+R[0]C[-1]") == "offset_only"
    assert difference("=R[0]C2+R[0]C[-1]", "=R[0]C[-2]+R[0]C[-1]") == "anchor_change"
    assert difference("=SUM(R[0]C[-2]:R[0]C[-1])", "=R[0]C[-2]+R[0]C[-1]") == "function_change"
    assert difference("=R[0]C[-2]*2", "=R[0]C[-2]*3") == "literal_change"
    assert difference('=IF(R[0]C[-1]>0,"ja","nej")', '=IF(R[0]C[-1]>0,"yes","no")') == "text_literal_only"
    assert difference("=#REF!+R[0]C[-1]", "=R[0]C[-2]+R[0]C[-1]") == "error_literal"
    assert difference("=R[0]C[-2]+5", "=R[0]C[-2]+R[0]C[-1]") == "constant_replaces_reference"
    assert periodic(["a", "b", "a", "b", "a", "b"]) == 2 and periodic(["a", "a", "b", "a"]) is None


def test_regular_range_errors_get_high_and_critical(tmp_path):
    def build(wb):
        ws = wb.active
        for r in range(2, 22):
            ws[f"A{r}"], ws[f"B{r}"] = r, r * 2
            ws[f"D{r}"] = f"=A{r}+B{r}"
        ws["D8"] = "=A9+B8"          # shifted reference in the middle of the run
        ws["D14"] = "=#REF!+B14"     # deleted target
        ws["D17"] = "=A17+5"         # constant replaces a reference
    x = analyze_workbook(save(tmp_path, build))
    f = by_cell(x)
    assert f[("Sheet", "D8", "column")].anomaly_class == "high"
    assert f[("Sheet", "D8", "column")].difference == "offset_only"
    assert f[("Sheet", "D14", "column")].anomaly_class == "critical"
    assert f[("Sheet", "D17", "column")].anomaly_class == "high"
    assert f[("Sheet", "D17", "column")].difference == "constant_replaces_reference"
    for v in f.values():
        assert v.class_reason and v.explanation and v.finding_key == finding_key(v)
    assert x.anomaly_summary.by_class["critical"] == 1 and x.anomaly_summary.by_class["high"] == 2


def test_column_roles_are_likely_intentional_but_still_listed(tmp_path):
    """Each column keeps its own consistent formula; the row comparison across them is not a copy error."""
    def build(wb):
        ws = wb.active
        for r in range(2, 30):
            ws[f"A{r}"] = r
            ws[f"B{r}"] = f"=A{r}*2"
            ws[f"C{r}"] = f"=B{r}*2"
            ws[f"D{r}"] = f"=C{r}*2"
            ws[f"E{r}"] = f"=SUM(B{r}:D{r})"   # a summary column between columns that share one relative form
            ws[f"F{r}"] = f"=E{r}*2"
    x = analyze_workbook(save(tmp_path, build))
    rows = [v for v in x.inconsistencies if v.direction == "row" and v.cell.startswith("E")]
    assert len(rows) == 28   # nothing hidden: every candidate stays in the list
    assert {v.anomaly_class for v in rows} == {"likely_intentional"}
    assert all("role_by_orthogonal_runs" in v.signals for v in rows)
    assert "roles" in rows[0].class_reason


def test_totals_running_totals_and_periodic_patterns(tmp_path):
    def build(wb):
        ws = wb.active
        for r in range(2, 12):
            ws[f"A{r}"] = r
            ws[f"B{r}"] = f"=A{r}*3"
            ws[f"C{r}"] = f"=C{r - 1}+A{r}" if r > 2 else "=A2"         # running total: first cell differs
            ws[f"E{r}"] = f"=A{r}*2" if r % 2 == 0 else f"=A{r}+1"     # alternating by design
        ws["B12"] = "=SUM(B2:B11)"                                     # totals row closing the run
    x = analyze_workbook(save(tmp_path, build))
    f = by_cell(x)
    assert f[("Sheet", "B12", "column")].anomaly_class == "likely_intentional"
    assert "summary_formula" in f[("Sheet", "B12", "column")].signals
    assert f[("Sheet", "C2", "column")].anomaly_class == "likely_intentional"
    assert "recurrence_start" in f[("Sheet", "C2", "column")].signals
    periodic_hits = [v for k, v in f.items() if k[1].startswith("E") and k[2] == "column"]
    assert all(v.anomaly_class == "likely_intentional" and any(s.startswith("periodic") for s in v.signals)
               for v in periodic_hits)


def test_value_and_empty_cells_interrupting_a_formula_run(tmp_path):
    def build(wb):
        ws = wb.active
        for r in range(2, 20):
            for c in "ABC":
                ws[f"{c}{r}"] = r
            for c in "EFG":
                ws[f"{c}{r}"] = f"=A{r}*2"
        ws["E6"] = 42          # hard-coded number replaces the formula
        ws["E9"] = "note"      # a text value
        ws["E12"] = None       # a single empty cell
        for c in "EFG":        # a whole row of values across the formula columns: a section boundary
            ws[f"{c}15"] = "Section 2"
    x = analyze_workbook(save(tmp_path, build))
    b = {(v.cell, v.direction): v for v in x.run_breaks}
    assert b[("E6", "column")].anomaly_class == "high" and b[("E6", "column")].kind == "value_in_formula_run"
    assert b[("E6", "column")].value_kind == "number" and b[("E6", "column")].value_text == "42"
    assert b[("E6", "column")].formula == "" and b[("E6", "column")].expected_normalized == "=R[0]C[-4]*2"
    assert b[("E9", "column")].anomaly_class == "low"
    assert b[("E12", "column")].kind == "empty_in_formula_run" and b[("E12", "column")].anomaly_class == "low"
    assert {b[(f"{c}15", "column")].anomaly_class for c in "EFG"} == {"likely_intentional"}
    assert "formula_run_breaks" in {d.code for d in x.diagnostics}
    assert x.anomaly_summary.by_kind["value_in_formula_run"] >= 2


# ---------------------------------------------------------------- unknown values
def test_cached_states_distinguish_zero_empty_text_missing_and_unknown(tmp_path):
    def build(wb):
        ws = wb.active
        ws["A1"], ws["A2"], ws["A3"] = 0, 5, ""
        ws["B1"] = "=A1*1"       # cached 0
        ws["B2"] = "=A2*2"       # cached 10
        ws["B3"] = '=IF(A2>0,"","x")'  # cached empty text
        ws["B4"] = "=A2/0"       # cached error
        ws["B5"] = "=A9+1"       # no cached value; A9 is an empty cell (empty, not 0)
        ws["C5"] = "=B5*2"       # cached, but depends on the unknown B5
        ws["D5"] = "=C5+1"       # transitively depends on B5
    path = save(tmp_path, build)
    inject_cached(path, {"B1": (None, "0"), "B2": (None, "10"), "B3": ("str", ""), "B4": ("e", "#DIV/0!"),
                         "C5": (None, "2"), "D5": (None, "3")})
    x = analyze_workbook(path)
    v = x.value_states
    assert v.cached_values_read
    assert v.formula_cells == {"cached_empty_text": 1, "cached_error": 1, "cached_number": 3, "cached_zero": 1,
                               "missing_cache": 1}
    assert v.missing_cache_cells == ["Sheet!B5"] and v.missing_cache_total == 1
    assert v.depends_on_unknown == 2 and v.depends_on_unknown_by_sheet == {"Sheet": 2}
    assert v.referenced_empty_cells == 1 and v.referenced_empty_examples == ["Sheet!A9"]
    assert v.constant_cells["zero"] == 1 and v.constant_cells["number"] == 1
    assert "UNKNOWN" in v.explanation and "never estimates" in v.explanation
    assert "missing_cached_values" in {d.code for d in x.diagnostics}


def test_fast_mode_skips_unknown_propagation_and_says_so(tmp_path):
    def build(wb):
        ws = wb.active
        ws["A1"] = 1
        ws["B1"] = "=A1+1"
        ws["C1"] = "=B1+1"
    path = save(tmp_path, build)
    inject_cached(path, {"C1": (None, "3")})   # B1 has no cached value; C1 has one but depends on B1
    fast = analyze_workbook(path, mode="fast")
    assert fast.analysis.mode == "fast" and fast.analysis.unknown_propagation == "not_run"
    assert fast.analysis.range_expansion_limit == 1000 and fast.analysis.max_expanded_cells == 100_000
    assert not fast.analysis.complete
    assert any("Fast mode" in r for r in fast.analysis.incomplete_reasons)
    assert fast.value_states.depends_on_unknown == 0 and not fast.value_states.propagation_complete
    deep = analyze_workbook(path, mode="deep")
    assert deep.analysis.unknown_propagation == "cell_level" and deep.value_states.depends_on_unknown == 1
    with pytest.raises(ValidationFailed):
        analyze_workbook(path, mode="medium")


# ---------------------------------------------------------------- graph coverage, index, priority
def _large_range_book(wb):
    ws = wb.active
    ws.title = "Data"
    for r in range(1, 41):
        ws[f"A{r}"] = r
    ws["B5"] = "=A5*2"
    ws["C1"] = "=SUM(A1:B40)"      # 80 cells: larger than the limit used below
    ws["C2"] = "=SUM(A1:B40)"
    ws["C3"] = "=A1+C1"
    hidden = wb.create_sheet("Helper")
    hidden.sheet_state = "hidden"
    hidden["A1"] = "=Data!C3*2"


def test_graph_coverage_states_what_is_complete(tmp_path):
    x = analyze_workbook(save(tmp_path, _large_range_book), range_expansion_limit=50)
    cov = x.graph_coverage
    assert cov.formula_dependencies_complete and not cov.cell_listing_complete
    (rn,) = cov.range_nodes
    assert (rn.node, rn.cell_count, rn.reason, rn.referencing_formulas, rn.formula_cells_inside) == \
        ("Data!A1:B40", 80, "above_range_limit", 2, 1)
    assert "links to every formula cell" in cov.explanation


def test_dynamic_references_make_formula_dependencies_incomplete(tmp_path):
    def build(wb):
        ws = wb.active
        ws["A1"] = '=INDIRECT("B1")'
        ws["A2"] = "=B1"
    x = analyze_workbook(save(tmp_path, build))
    assert not x.graph_coverage.formula_dependencies_complete
    assert any("dynamic" in g for g in x.graph_coverage.formula_dependency_gaps)
    assert not x.analysis.complete


def test_index_queries_upstream_downstream_and_range_expansion(tmp_path):
    x, data = analyze_workbook_with_index(save(tmp_path, _large_range_book), range_expansion_limit=50)
    idx = XRayIndex(data)
    up = idx.graph("Data!C3", "upstream", 3, 100)
    ids = {n.id: n for n in up.nodes}
    assert {"Data!C3", "Data!A1", "Data!C1", "Data!A1:B40", "Data!B5"} <= set(ids)
    assert ids["Data!A1"].kind == "constant" and ids["Data!C1"].kind == "formula"
    assert ids["Data!A1:B40"].kind == "range" and ids["Data!A1:B40"].cell_count == 80
    assert any(e.source == "Data!A1:B40" and e.target == "Data!B5" and e.kind == "contains" for e in up.edges)
    down = idx.graph("Data!A5", "downstream", 3, 100)
    dids = {n.id for n in down.nodes}
    assert {"Data!B5", "Data!C1", "Data!C2", "Data!C3", "Helper!A1"} <= dids and down.complete
    detail = idx.range_detail("Data!A1:B40", 0, 10, {"Data!A1:B40": {"reason": "above_range_limit"}})
    assert (detail.cell_count, detail.formula_cells, detail.constant_cells, detail.empty_cells) == (80, 1, 40, 39)
    assert detail.referenced_exactly_by == ["Data!C1", "Data!C2"] and detail.referenced_exactly_total == 2
    assert detail.members_total == 41 and len(detail.members) == 10 and detail.members[0].kind == "formula"
    assert not detail.expanded_in_analysis and detail.reason == "above_range_limit"
    whole = idx.range_detail("Data!A:A", 0, 5, {})
    assert whole.cell_count == 1_048_576 and whole.constant_cells == 40
    assert [h.id for h in idx.search("C3", 5)] == ["Data!C3"]
    assert [h.kind for h in idx.search("help", 5)] == ["sheet"]
    with pytest.raises(KeyError):
        idx.graph("Nope!A1", "both", 1, 10)
    assert parse_target("'Data'!$a$1:b2", ["Data"]) == (0, (1, 1, 2, 2))


def test_index_marks_dynamic_upstream_incomplete_and_truncates(tmp_path):
    def build(wb):
        ws = wb.active
        for r in range(1, 30):
            ws[f"A{r}"] = r
            ws[f"B{r}"] = f"=A{r}"
        ws["C1"] = '=INDIRECT("A1")+B1'
    _x, data = analyze_workbook_with_index(save(tmp_path, build))
    idx = XRayIndex(data)
    q = idx.graph("Sheet!C1", "upstream", 2, 100)
    assert not q.complete and any("not static areas" in n for n in q.notes)
    t = idx.graph("Sheet!A1:A29", "downstream", 2, 5)
    assert t.truncated and len(t.nodes) == 5 and not t.complete


def test_priority_ranges_expand_first(tmp_path):
    path = save(tmp_path, _large_range_book)
    normal = analyze_workbook(path, range_expansion_limit=50)
    pri = analyze_workbook(path, range_expansion_limit=50, priority_ranges=["Data!A1:B40", "Data!Z1:Z9"])
    assert normal.graph_coverage.range_nodes_total == 1 and pri.graph_coverage.range_nodes_total == 0
    assert pri.analysis.priority_ranges_expanded == ["Data!A1:B40"]
    assert pri.analysis.priority_ranges_not_referenced == ["Data!Z1:Z9"]
    assert pri.dependency_graph.node_count > normal.dependency_graph.node_count
    with pytest.raises(ValidationFailed):
        analyze_workbook(path, priority_ranges=["NoSheet!A1:B2"])


def test_budget_exhaustion_is_reported_and_dependencies_stay_exact(tmp_path):
    def build(wb):
        ws = wb.active
        for r in range(1, 21):
            ws[f"A{r}"] = r
            ws[f"B{r}"] = f"=SUM(A1:A{r})"
        ws["C1"] = "=B20"
    x = analyze_workbook(save(tmp_path, build), max_expanded_cells=30)
    assert x.analysis.budget_exhausted and not x.analysis.complete
    assert x.graph_coverage.formula_dependencies_complete
    assert {r.reason for r in x.graph_coverage.range_nodes} == {"budget_exhausted"}


# ---------------------------------------------------------------- architecture, hidden sheets, cycles, broken refs
def test_architecture_roles_and_bottlenecks(tmp_path):
    def build(wb):
        inp = wb.active
        inp.title = "Inputs"
        for r in range(1, 11):
            inp[f"A{r}"] = r
        calc = wb.create_sheet("Calc")
        helper = wb.create_sheet("Helper")
        helper.sheet_state = "veryHidden"
        helper["A1"] = 3
        lists = wb.create_sheet("Lists")
        lists["A1"] = 7
        for r in range(1, 11):
            calc[f"A{r}"] = f"=Inputs!A{r}*Helper!$A$1+Lists!$A$1"
        report = wb.create_sheet("Report")
        report["A1"] = "=SUM(Calc!A1:A10)"
        notes = wb.create_sheet("Notes")
        notes["A1"] = "free text"
    x = analyze_workbook(save(tmp_path, build))
    roles = {s.name: s.role for s in x.architecture.sheets}
    # visibility is not a role: the very hidden Helper is an input that is also flagged as hidden support
    assert roles == {"Inputs": "input", "Calc": "central_calculation", "Helper": "input",
                     "Lists": "input", "Report": "output", "Notes": "isolated"}
    by = {s.name: s for s in x.architecture.sheets}
    assert by["Helper"].hidden_support and not any(s.hidden_support for n, s in by.items() if n != "Helper")
    assert {n: s.confidence for n, s in by.items()} == {
        "Inputs": "high", "Calc": "medium", "Helper": "high", "Lists": "high", "Notes": "high",
        "Report": "high"}   # an end point with one formula (medium), raised one step because its name agrees
    assert all(s.evidence for s in by.values()) and "betweenness" in x.architecture.method
    calc = next(s for s in x.architecture.sheets if s.name == "Calc")
    assert calc.precedent_sheets == ["Helper", "Inputs", "Lists"] and calc.dependent_sheets == ["Report"]
    assert calc.articulation_point and calc.layer == 1
    assert x.architecture.layers[0] == ["Helper", "Inputs", "Lists", "Notes"]
    cells = [b for b in x.architecture.bottlenecks if b.kind == "cell"]
    assert cells[0].ref in ("Helper!A1", "Lists!A1") and cells[0].value == 10
    assert "business" in x.architecture.disclaimer
    assert "hidden_sheet_referenced" in {d.code for d in x.diagnostics}


def test_circular_and_broken_references_still_reported(tmp_path):
    def build(wb):
        ws = wb.active
        ws["A1"] = "=B1+1"
        ws["B1"] = "=A1+1"
        ws["C1"] = "=Missing!A1"
        ws["C2"] = "=#REF!"
    x = analyze_workbook(save(tmp_path, build))
    assert [c.cells for c in x.cycles] == [["Sheet!A1", "Sheet!B1"]]
    assert {b.reason for b in x.broken_references} == {"missing_sheet", "ref_error"}
    sheet_cycles = x.architecture.sheet_cycles
    assert sheet_cycles == []


# ---------------------------------------------------------------- large workbook (>100k formulas)
@pytest.fixture(scope="session")
def large_book(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("large") / "large.xlsx"
    wb = openpyxl.Workbook(write_only=True)
    ws = wb.create_sheet("Big")
    for r in range(1, 25_001):
        row = [r, r * 2, f"=A{r}+B{r}", f"=C{r}*2", f"=D{r}-A{r}", f"=SUM(A{r}:E{r})"]
        if r == 12_345:
            row[3] = f"=C{r + 1}*2"   # one shifted reference
        ws.append(row)
    ws.append([None, None, "=SUM(C1:C25000)", None, None, None])
    wb.save(path)
    return path


def test_large_workbook_fast_and_deep(large_book):
    fast, idx_bytes = analyze_workbook_with_index(large_book, mode="fast", max_formulas=1000)
    assert fast.formula_count == 100_001 and fast.formulas_truncated
    hits = [f for f in fast.inconsistencies if f.cell == "D12345"]
    assert hits and hits[0].anomaly_class == "high"
    assert fast.value_states.missing_cache_total == 100_001
    assert idx_bytes is not None and len(idx_bytes) > 0
    idx = XRayIndex(idx_bytes)
    d = idx.range_detail("Big!C1:C25000", 0, 3, {})
    assert d.formula_cells == 25_000 and d.referenced_exactly_by == ["Big!C25001"]
    assert fast.graph_coverage.formula_dependencies_complete


def test_large_workbook_exports_to_every_format(large_book):
    """A 100k-formula X-Ray renders to PDF (capped tables, noted), XLSX and JSON within the test budget."""
    import io
    import json
    import time
    from datetime import UTC, datetime

    from openpyxl import load_workbook

    from app.engines.export.adapters import Ctx, xray_document
    from app.engines.export.render_data import render_json, render_xlsx
    from app.engines.export.render_pdf import MAX_PDF_ROWS, render_pdf
    from app.models.xray import XRayRecord, XRayRequest

    x = analyze_workbook(large_book, mode="fast")
    rec = XRayRecord(xray_id="xry_0000000000000001", file_id="pfl_1", project_id="p", created_at=datetime.now(UTC),
                     sha256=x.sha256,
                     parameters=XRayRequest(mode="fast"), xray=x)
    doc = xray_document(rec, [], Ctx("Synthetic", "1.0.0", datetime.now(UTC)), "large.xlsx")
    formulas = next(t for t in doc.tables() if t.id == "formulas")
    assert len(formulas.rows) == len(x.formulas) > MAX_PDF_ROWS
    started = time.perf_counter()
    pdf, notes = render_pdf(doc)
    assert pdf.startswith(b"%PDF") and any("first 1,500" in n for n in notes)
    data, _n = render_xlsx(doc)
    book = load_workbook(io.BytesIO(data), read_only=True)
    assert formulas.title == f"Formulas (first {len(x.formulas):,} of 100,001)"   # no index given: capped and said so
    ws = book[next(n for n in book.sheetnames if n.startswith("Formulas ("))]
    assert sum(1 for _r in ws.iter_rows(values_only=True)) == len(x.formulas) + 1  # every listed formula, not only the PDF's first 1,500
    js, _n = render_json(doc)
    assert json.loads(js)["payload"]["xray"]["formula_count"] == 100_001
    assert time.perf_counter() - started < 120


def test_error_code_inside_a_string_literal_is_not_an_error_literal():
    # "#N/A" typed as display text is a text difference, not a hard-coded error value
    assert difference('=IFERROR(R[0]C[-2]/R[0]C[-1],"#N/A")', '=IFERROR(R[0]C[-2]/R[0]C[-1],"")') == "text_literal_only"
    assert difference('=IF(R[0]C[-1]="","#REF!",R[0]C[-1])', '=IF(R[0]C[-1]="","",R[0]C[-1])') == "text_literal_only"
    # a bare error value outside quotes still is one, even when the formula also holds text
    assert difference('=IF(R[0]C[-1]>0,"ok",#N/A)', '=IF(R[0]C[-1]>0,"ok",R[0]C[-2])') == "error_literal"


def test_run_break_scan_reports_truncation_for_both_directions():
    from app.engines.workbook_xray.anomalies import run_breaks
    cells = {(r, c): ("=R[0]C[-1]*2", f"=X{r}*2") for r in range(1, 30) for c in (2, 3, 4)}
    del cells[(10, 2)]
    found, cut = run_breaks("S", cells, {(10, 2): ("number", "7")}, 2)
    assert cut == [] and any(f.cell == "B10" for f in found)
    _found, cut = run_breaks("S", cells, {}, 2, max_scan=10)
    assert cut == ["column", "row"]   # each direction gets its own share; the row pass is not skipped


def test_truncated_run_break_scan_marks_the_analysis_incomplete(tmp_path, monkeypatch):
    import app.engines.workbook_xray.engine as engine_mod
    from app.engines.workbook_xray.anomalies import run_breaks as real_run_breaks

    def build(wb):
        ws = wb.active
        for r in range(2, 20):
            ws[f"A{r}"] = r
            ws[f"B{r}"] = f"=A{r}*2"
    monkeypatch.setattr(engine_mod, "run_breaks", lambda *a, **k: real_run_breaks(*a, **k, max_scan=4))
    x = analyze_workbook(save(tmp_path, build))
    assert x.analysis.complete is False
    assert any("formula runs stopped at its limit" in r for r in x.analysis.incomplete_reasons)
    assert "formula_run_break_scan_truncated" in {d.code for d in x.diagnostics}
    assert x.anomaly_summary.note.startswith("NOT every cell was scanned")


def test_architecture_configuration_log_documentation_and_name_hints(tmp_path):
    """Settings read by many sheets are configuration; a constant-heavy end point is log/history (low confidence);
    an unreferenced read-me is documentation only because of its name (never high); a name that contradicts the
    structure lowers confidence and is listed as an alternative."""
    from app.engines.workbook_xray.architecture import name_hint

    def build(wb):
        settings = wb.active
        settings.title = "Grundinställning"
        for r in range(1, 21):
            settings[f"A{r}"], settings[f"B{r}"] = f"param {r}", r
        readers = []
        for i in range(5):
            ws = wb.create_sheet(f"Calc{i}")
            for r in range(1, 11):
                ws[f"A{r}"] = f"=Grundinställning!B{r}*{i + 1}"
            readers.append(ws.title)
        log = wb.create_sheet("History")
        log["A1"] = "=Calc0!A1"
        for r in range(2, 60):
            log[f"A{r}"], log[f"B{r}"] = f"entry {r}", r
        readme = wb.create_sheet("Read me")
        readme["A1"] = "How to use this workbook"
        report = wb.create_sheet("Input view")        # the name says input; structurally an output
        for r in range(1, 21):
            report[f"A{r}"] = "=" + "+".join(f"{n}!A{(r - 1) % 10 + 1}" for n in readers)
    x = analyze_workbook(save(tmp_path, build))
    by = {s.name: s for s in x.architecture.sheets}
    assert (by["Grundinställning"].role, by["Grundinställning"].confidence) == ("configuration", "high")
    assert by["Grundinställning"].name_hint == "configuration"
    assert (by["History"].role, by["History"].confidence) == ("log_history", "medium")   # low, raised by its name
    assert (by["Read me"].role, by["Read me"].confidence) == ("documentation", "medium")
    assert any("name suggests documentation" in e for e in by["Read me"].evidence)
    out = by["Input view"]
    assert out.role == "output" and out.confidence == "medium" and out.alternatives[0] == "input"
    assert any("does not show" in e for e in out.evidence)
    assert name_hint("Körlogg") == "log_history" and name_hint("Kalkyl") is None
    assert name_hint("Helper") is None and name_hint("Catalog") is None   # no generic or partial-word hints
    from app.engines.workbook_xray.architecture import classify_sheet
    from app.models.xray import SheetSummary
    calc = SheetSummary.model_construct(name="Plan data", state="visible", formula_count=500, constant_cell_count=20)
    role, conf, alts, ev, hint = classify_sheet(calc, ["A", "B"], ["C"], 0.0, 1.0, False)
    assert (role, conf, alts, hint) == ("intermediate_calculation", "medium", [], "input")   # 'data' never lowers
    assert any("loosely suggests" in e for e in ev)


def test_architecture_mentions_macros_for_unread_sheets(tmp_path):
    from app.engines.workbook_xray.architecture import build_architecture
    from app.models.xray import SheetEdge, SheetSummary

    import networkx as nx

    def sheet(name, f, c):
        return SheetSummary.model_construct(name=name, state="visible", formula_count=f, constant_cell_count=c)

    sheets = [sheet("Src", 0, 50), sheet("Sink", 0, 40)]
    edges = [SheetEdge.model_construct(source_sheet="Sink", target_sheet="Src", reference_count=1, external=False)]
    a = build_architecture(sheets, edges, nx.DiGraph(), {}, has_macros=True)
    sink = next(s for s in a.sheets if s.name == "Sink")
    assert sink.role == "log_history" and sink.confidence == "low"
    assert any("VBA macros" in e for e in sink.evidence)
    assert not any("VBA macros" in e for e in next(s for s in a.sheets if s.name == "Src").evidence)


def test_whole_column_priority_reserves_only_the_used_rows(tmp_path):
    """'Data!A:A' as a priority range used to reserve min(1,048,576, budget) cells, i.e. the whole budget, so no other
    range could be expanded. It now reserves only the used rows of the column."""
    def build(wb):
        data = wb.active
        data.title = "Data"
        for r in range(1, 11):
            data[f"A{r}"] = r
        data["B1"] = "=SUM(A1:A10)"
        other = wb.create_sheet("Other")
        for r in range(1, 51):
            other[f"A{r}"] = r
        other["B1"] = "=SUM(A1:A50)"
    x = analyze_workbook(save(tmp_path, build), max_expanded_cells=100, priority_ranges=["Data!A:A"])
    assert x.analysis.priority_ranges_expanded == ["Data!A1:A1048576"]
    assert not x.analysis.budget_exhausted                     # Other!A1:A50 still fits in the general budget
    assert "Other!A1:A50" not in {r.node for r in x.graph_coverage.range_nodes}

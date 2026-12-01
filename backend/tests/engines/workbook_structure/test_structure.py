"""Deep workbook structure analysis. Every fixture is synthetic and generated into tmp_path;
the analysed file must never change (hash before == hash after)."""

from __future__ import annotations

import datetime as dt
import hashlib
from pathlib import Path

import openpyxl
import pytest
from openpyxl.chart import BarChart, Reference
from openpyxl.worksheet.table import Table

from app.engines.workbook_structure import analyze_structure
from app.engines.workbook_structure.formulas import parse
from app.models.workbook_structure import RegionType, SheetCategory, WorkbookStructure

from tests.engines.file_intelligence.helpers import add_zip_part, inject_cached_values


def _rewrite_part(path: Path, part: str, old: str, new: str) -> None:
    """Replace text in one zip part (to write what Excel itself would store, e.g. an error cache)."""
    import zipfile
    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == part:
                text = data.decode("utf-8")
                assert old in text, text[-400:]
                data = text.replace(old, new).encode("utf-8")
            dst.writestr(item, data)
    tmp.replace(path)


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _analyse(path: Path) -> WorkbookStructure:
    before = _sha(path)
    r = analyze_structure(path)
    assert _sha(path) == before, "analysis must never modify the workbook"
    WorkbookStructure.model_validate_json(r.model_dump_json())  # strict round trip
    return r


def _sheet(r: WorkbookStructure, name: str):
    return next(s for s in r.sheets if s.name == name)


def _regions(r: WorkbookStructure, sheet: str):
    return [g for g in r.regions if g.sheet == sheet]


def _risk(r: WorkbookStructure, title_start: str):
    return [k for k in r.risks if k.title.startswith(title_start)]


# ------------------------------------------------------------------ parser
def test_parser_normalises_references_and_keeps_function_names_out():
    lk = {"DATA": "Data", "MY SHEET": "My sheet"}
    p = parse("=SUM(A1:B3)+Data!$C$5+LOG10(B2)", 5, 3, lk)
    assert p.normalized == "=SUM(R[-4]C[-2]:R[-2]C[-1])+'DATA'!R5C3+LOG10(R[-3]C[-1])"
    assert [(x.sheet, x.r1, x.c1, x.r2, x.c2) for x in p.refs] == [(None, 1, 1, 3, 2), ("Data", 5, 3, 5, 3), (None, 2, 2, 2, 2)]
    assert p.functions == ["SUM", "LOG10"]
    q = parse("='My sheet'!A:A + 3:4", 1, 1, lk)
    assert q.refs[0].whole == "column" and q.refs[0].sheet == "My sheet" and q.refs[1].whole == "row"
    # same relative formula in the next row normalises identically (one family)
    assert parse("=A2*2", 2, 2, {}).normalized == parse("=A3*2", 3, 2, {}).normalized


def test_parser_never_resolves_strings_external_or_unknown_sheets():
    p = parse('=IF(A1="B2 C3",1,[1]Ext!A1)+Nope!A1', 1, 2, {})
    assert [(x.r1, x.c1) for x in p.refs] == [(1, 1)]       # B2/C3 inside the string are not references
    assert p.has_external and p.unresolved_sheets == ["Nope"]
    assert '"B2 C3"' in p.normalized


# ------------------------------------------------------------------ fixtures
def _multi_region_book(path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(["Name", "Team", "Hours", "Start"])
    for i in range(30):
        ws.append([f"Person {i}", "A" if i % 2 else "B", 10 + i, dt.date(2027, 1, 1) + dt.timedelta(days=i)])
    # a second, unrelated block to the right after two blank columns
    ws["G1"], ws["H1"] = "Code", "Meaning"
    for i, (c, m) in enumerate([("D", "Day"), ("E", "Evening"), ("N", "Night"), ("L", "Leave")], start=2):
        ws.cell(i, 7, c)
        ws.cell(i, 8, m)
    # a third block below after blank rows
    ws["A40"], ws["B40"] = "Setting", "Value"
    ws["A41"], ws["B41"] = "Year", 2027
    ws["A42"], ws["B42"] = "Max hours", 40
    wb.save(path)
    return path


def test_worksheet_is_not_reported_as_an_excel_table_and_regions_are_separated(tmp_path):
    r = _analyse(_multi_region_book(tmp_path / "multi.xlsx"))
    assert r.features.excel_tables == 0
    regs = _regions(r, "Data")
    assert len(regs) >= 3, [g.range for g in regs]
    assert all(g.detection == "detected" for g in regs)
    assert not any(g.type == RegionType.excel_table for g in regs)
    main = next(g for g in regs if g.range.startswith("A1:"))
    assert main.range == "A1:D31"
    assert main.header_row == 1
    assert [c.header for c in main.columns] == ["Name", "Team", "Hours", "Start"]
    assert main.columns[2].dominant_type == "number" and main.columns[3].dominant_type == "date"
    assert any(g.range == "G1:H5" for g in regs)
    for g in regs:
        assert g.region_id == f"rg:Data!{g.range}"
        assert 0 <= g.confidence <= 1 and g.evidence
        assert g.needs_review == (g.confidence < 0.6)


def test_structured_table_is_declared_and_counted(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Staff"
    ws.append(["Id", "Name", "FTE"])
    for i in range(10):
        ws.append([i, f"P{i}", 1.0])
    ws.add_table(Table(displayName="StaffTable", ref="A1:C11"))
    path = tmp_path / "table.xlsx"
    wb.save(path)
    r = _analyse(path)
    assert r.features.excel_tables == 1
    assert _sheet(r, "Staff").excel_table_count == 1
    declared = [g for g in r.regions if g.detection == "declared"]
    assert len(declared) == 1 and declared[0].type == RegionType.excel_table and declared[0].range == "A1:C11"
    assert declared[0].confidence == 1.0 and not declared[0].needs_review


def test_dashboard_with_merged_title_and_chart_is_classified_by_content_not_name(tmp_path):
    wb = openpyxl.Workbook()
    data = wb.active
    data.title = "Dashboard"            # misleading name: this sheet holds raw records
    data.append(["Date", "Team", "Hours", "Cost"])
    for i in range(80):
        data.append([dt.date(2027, 1, 1) + dt.timedelta(days=i), "AB"[i % 2], 8, 100 + i])
    view = wb.create_sheet("Sheet2")    # neutral name: this is the dashboard
    view.merge_cells("A1:F2")
    view["A1"] = "Monthly overview"
    view["A4"], view["B4"] = "Total hours", "=SUM(Dashboard!C2:C81)"
    view["A5"], view["B5"] = "Total cost", "=SUM(Dashboard!D2:D81)"
    view["A6"], view["B6"] = "Average cost", "=AVERAGE(Dashboard!D2:D81)"
    view["D4"], view["E4"] = "Team A hours", '=SUMIF(Dashboard!B2:B81,"A",Dashboard!C2:C81)'
    view["D5"], view["E5"] = "Team B hours", '=SUMIF(Dashboard!B2:B81,"B",Dashboard!C2:C81)'
    chart = BarChart()
    chart.add_data(Reference(data, min_col=3, min_row=1, max_row=81), titles_from_data=True)
    view.add_chart(chart, "A10")
    path = tmp_path / "dash.xlsx"
    wb.save(path)
    r = _analyse(path)
    raw, dash = _sheet(r, "Dashboard"), _sheet(r, "Sheet2")
    assert raw.primary_category != SheetCategory.dashboard
    assert dash.primary_category in (SheetCategory.dashboard, SheetCategory.reporting, SheetCategory.output)
    assert dash.merged_range_count == 1 and dash.largest_merged_cells == 12
    assert dash.chart_count == 1
    name_ev = [e for c in raw.classifications for e in c.evidence if e.kind.startswith("name")]
    assert all(e.weight <= 0.1 for e in name_ev)
    # cross-sheet dependency derived from the formulas
    edge = next(e for e in r.dependency_edges if e.precedent_sheet == "Dashboard" and e.dependent_sheet == "Sheet2")
    assert edge.formula_cells == 5 and edge.reference_count == 7


def test_missing_caches_are_unknown_not_zero_and_impact_is_quantified(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Calc"
    for i in range(1, 11):
        ws.cell(i, 1, i)
        ws.cell(i, 2, f"=A{i}*2")        # stays without cache (unknown)
        ws.cell(i, 3, f"=B{i}+1")        # gets a cache, but depends on an unknown value
    ws["E1"] = "=SUM(A1:A10)"            # cached and independent of unknowns
    path = tmp_path / "missing.xlsx"
    wb.save(path)
    inject_cached_values(path, "xl/worksheets/sheet1.xml",
                         {**{f"B{i}+1": str(2 * i + 1) for i in range(1, 11)}, "SUM(A1:A10)": "55"})
    r = _analyse(path)
    st = r.cell_states
    assert st.formula_missing_cache == 10 and st.formula_cached == 11 and st.literal == 10
    assert r.missing_cache.missing_cache_cells == 10
    assert r.missing_cache.affected_downstream_formulas == 10     # C1:C10, not E1
    assert r.missing_cache.affected_by_sheet == {"Calc": 10}
    assert "recalculat" in r.missing_cache.recalculation.lower()
    risk = _risk(r, "Formulas without cached results")
    assert risk and risk[0].kind == "confirmed_issue" and risk[0].affected[0]["sheet"] == "Calc"
    col_b = next(c for g in _regions(r, "Calc") for c in g.columns if c.column == "B")
    assert col_b.unknown_count == 10


def test_broken_references_are_confirmed_only_when_present(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws["A1"] = 1
    ws["B1"] = "=Gone!A1+A1"
    ws["B2"] = "=#REF!+1"
    ws["B3"] = "=A1*3"
    path = tmp_path / "broken.xlsx"
    wb.save(path)
    _rewrite_part(path, "xl/worksheets/sheet1.xml",
                  '<c r="B2"><f>#REF!+1</f><v /></c>', '<c r="B2" t="e"><f>#REF!+1</f><v>#REF!</v></c>')
    r = _analyse(path)
    assert r.cell_states.formula_unresolved == 1
    risk = _risk(r, "Broken references")
    assert risk and risk[0].kind == "confirmed_issue"
    clean = tmp_path / "clean.xlsx"
    wb2 = openpyxl.Workbook()
    wb2.active["A1"], wb2.active["B1"] = 1, "=A1*2"
    wb2.save(clean)
    assert not _risk(_analyse(clean), "Broken references")


def test_sheet_loop_without_cell_cycle_is_not_called_circular(tmp_path):
    wb = openpyxl.Workbook()
    a = wb.active
    a.title = "A"
    b = wb.create_sheet("B")
    a["A1"] = 5
    b["A1"] = "=A!A1*2"
    a["B1"] = "=B!A1+1"                 # A -> B -> A on sheet level, but no cell depends on itself
    path = tmp_path / "loop.xlsx"
    wb.save(path)
    r = _analyse(path)
    assert any(set(c.sheets) == {"A", "B"} for c in r.sheet_cycles)
    assert r.cell_level_cycles_verified == "none_found"
    assert not _risk(r, "Circular reference verified")


def test_real_circular_reference_is_verified_on_the_cell_graph(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = "=B1+1"
    ws["B1"] = "=C1+1"
    ws["C1"] = "=A1+1"
    ws["D1"] = "=SUM(A1:C1)"           # depends on the cycle but is not part of it
    path = tmp_path / "cycle.xlsx"
    wb.save(path)
    r = _analyse(path)
    assert r.cell_level_cycles_verified == "found"
    risk = _risk(r, "Circular reference verified")
    assert risk and risk[0].kind == "confirmed_issue"


def test_repeated_formula_pattern_forms_one_family_and_a_break_is_flagged(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Roster"
    for i in range(1, 21):
        ws.cell(i, 1, i)
        ws.cell(i, 2, i * 2)
        ws.cell(i, 3, f"=A{i}+B{i}")
    ws["C10"] = "=A10*B10"              # the odd one out
    path = tmp_path / "pattern.xlsx"
    wb.save(path)
    r = _analyse(path)
    top = r.formula_families[0]
    assert top.cell_count == 19 and top.normalized == "=R[0]C[-2]+R[0]C[-1]"
    risk = _risk(r, "Formulas that break a repeated pattern")
    assert risk and risk[0].kind == "potential_risk"
    assert any(a["range"] == "C10" for a in risk[0].affected)


def test_hidden_and_very_hidden_sheets_feeding_visible_results(tmp_path):
    wb = openpyxl.Workbook()
    out = wb.active
    out.title = "Report"
    eng = wb.create_sheet("Engine")
    store = wb.create_sheet("Store")
    eng.sheet_state = "hidden"
    store.sheet_state = "veryHidden"
    for i in range(1, 31):
        store.cell(i, 1, i)
        eng.cell(i, 1, f"=Store!A{i}*1.25")
    out["A1"], out["B1"] = "Total", "=SUM(Engine!A1:A30)"
    path = tmp_path / "hidden.xlsx"
    wb.save(path)
    r = _analyse(path)
    assert r.features.hidden_sheets == 1 and r.features.very_hidden_sheets == 1
    assert _sheet(r, "Engine").state == "hidden" and _sheet(r, "Store").state == "veryHidden"
    assert any(c.category == "hidden_operational" for c in _sheet(r, "Engine").classifications)
    assert any("hidden_operational" in g.labels for g in _regions(r, "Engine"))
    risk = _risk(r, "Hidden sheets that the visible workbook depends on")
    assert risk and {a["sheet"] for a in risk[0].affected} >= {"Engine"}
    path_sheets = [p.sheets for p in r.propagation_paths]
    assert ["Store", "Engine", "Report"] in path_sheets


def test_volatile_functions_and_builtin_names_are_reported(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws.append(["Day", "Value"])
    for i in range(5):
        ws.append([i, i])
    ws["D1"] = "=TODAY()"
    ws["D2"] = '=INDIRECT("B2")'
    ws.auto_filter.ref = "A1:B6"
    ws.print_area = "A1:D6"
    path = tmp_path / "volatile.xlsx"
    wb.save(path)
    r = _analyse(path)
    assert _risk(r, "Volatile functions")
    names = {n.name for n in r.builtin_names}
    assert "Print_Area" in names
    assert r.features.defined_names_user == 0
    assert any("INDIRECT" in lim or "dynamic" in lim.lower() for lim in r.limitations)


def test_xlsm_macros_are_inventoried_never_run_and_file_untouched(tmp_path):
    wb = openpyxl.Workbook()
    wb.active["A1"] = 1
    path = tmp_path / "macro.xlsm"
    wb.save(path)
    add_zip_part(path, "xl/vbaProject.bin", b"\xd0\xcf\x11\xe0 synthetic VBA project, must not run")
    r = _analyse(path)
    assert r.features.vba_project and r.features.vba_project_bytes > 0
    risk = _risk(r, "VBA macros present")
    assert risk and risk[0].kind == "information"


def test_unsupported_features_are_counted_from_the_package(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = 1
    path = tmp_path / "features.xlsx"
    wb.save(path)
    add_zip_part(path, "xl/pivotTables/pivotTable1.xml", b"<pivotTableDefinition/>")
    add_zip_part(path, "xl/slicers/slicer1.xml", b"<slicers/>")
    add_zip_part(path, "xl/externalLinks/externalLink1.xml", b"<externalLink/>")
    r = _analyse(path)
    f = r.features
    assert f.pivot_tables == 1 and f.slicers == 1 and f.external_links == 1


def test_empty_workbook_and_timings(tmp_path):
    path = tmp_path / "empty.xlsx"
    openpyxl.Workbook().save(path)
    r = _analyse(path)
    assert r.regions == [] and r.cell_level_cycles_verified in ("none_found", "not_analysed")
    assert "total" in r.timings_ms


@pytest.mark.parametrize("rows", [2000])
def test_formula_heavy_sheet_is_analysed_quickly(tmp_path, rows):
    import time
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Heavy"
    other = wb.create_sheet("Inputs")
    for i in range(1, rows + 1):
        other.cell(i, 1, i)
        for c in range(1, 11):
            ws.cell(i, c, f"=Inputs!$A{i}*{c}+SUM(Inputs!$A$1:$A${rows})")
    path = tmp_path / "heavy.xlsx"
    wb.save(path)
    t = time.perf_counter()
    r = _analyse(path)
    assert time.perf_counter() - t < 30
    assert _sheet(r, "Heavy").formula_count == rows * 10
    assert r.formula_family_total == 10
    assert _risk(r, "Heavy formula scans") or _risk(r, "Formulas without cached results")

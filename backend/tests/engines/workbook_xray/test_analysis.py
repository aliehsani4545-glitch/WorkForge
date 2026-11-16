"""End-to-end analysis of generated workbooks and the bundled sample."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import openpyxl
import pytest
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.formula import ArrayFormula
from openpyxl.worksheet.table import Table

from app.core.errors import ValidationFailed
from app.engines.workbook_xray import analyze_workbook, compare_formula_pattern

SAMPLE = Path(__file__).resolve().parents[4] / "sample_data" / "workbook.xlsx"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(tmp_path: Path, build, name: str = "book.xlsx") -> Path:
    wb = openpyxl.Workbook()
    build(wb)
    path = tmp_path / name
    wb.save(path)
    return path


def column_book(ws, rows: range, col: str = "D", odd: dict[int, str] | None = None) -> None:
    for r in rows:
        ws[f"A{r}"], ws[f"B{r}"] = r, r * 2
        ws[f"{col}{r}"] = (odd or {}).get(r, f"=A{r}+B{r}")


def codes(xray) -> set[str]:
    return {d.code for d in xray.diagnostics}


# ---------------------------------------------------------------- sample workbook
def test_sample_workbook_smoke():
    xray = analyze_workbook(SAMPLE)
    flagged = [(i.sheet, i.cell, i.direction) for i in xray.inconsistencies]
    assert flagged == [("Schedule", "G24", "column")]
    inc = xray.inconsistencies[0]
    assert inc.expected_normalized == "=SUM(R[0]C[-5]:R[0]C[-1])"
    assert inc.normalized == "=SUM(R[0]C[-5]:R[0]C[-2])"
    assert inc.region == "G4:G33" and inc.matching_neighbors == 29 and inc.differing_neighbors == 0
    assert "29" in inc.explanation and inc.finding_class == "potential_problem"
    assert xray.formula_count == 30
    ranges = sorted((g.orientation, g.range) for g in xray.groups)
    assert ranges == [("column", "G25:G33"), ("column", "G4:G23"), ("single", "G24")]
    assert {s.name: s.state for s in xray.sheets} == {"Schedule": "visible", "Staff": "visible", "Config": "hidden"}
    (name,) = xray.named_ranges
    assert (name.name, name.value, name.valid, name.referenced_by_count) == ("OvertimeRate", "Config!$B$2", True, 0)
    assert xray.cycles == [] and xray.broken_references == []
    assert xray.function_usage == {"SUM": 30}
    assert xray.dependency_graph.complete
    assert "static_analysis_only" in codes(xray)


def test_compare_formula_pattern_on_sample():
    xray = analyze_workbook(SAMPLE)
    g24 = compare_formula_pattern(xray, "Schedule", "G24")
    assert g24.exists and g24.differs_from_column_majority is True
    assert g24.column_majority_count == 29
    assert g24.column_majority_normalized == "=SUM(R[0]C[-5]:R[0]C[-1])"
    assert g24.column_run[0] == "G4" and g24.column_run[-1] == "G33"
    assert g24.flagged_inconsistency is not None and g24.flagged_inconsistency.cell == "G24"
    assert len(g24.comparable_cells) == 20 and g24.comparable_cells[0]["cell"] == "G23"
    g10 = compare_formula_pattern(xray, "Schedule", "G10")
    assert g10.differs_from_column_majority is False and g10.flagged_inconsistency is None
    # path input gives the same answer
    assert compare_formula_pattern(SAMPLE, "schedule", "$G$24").differs_from_column_majority is True
    empty = compare_formula_pattern(xray, "Schedule", "B4")
    assert not empty.exists and empty.formula is None


def test_compare_on_truncated_xray(tmp_path):
    xray = analyze_workbook(SAMPLE, max_formulas=5)
    assert xray.formulas_truncated and len(xray.formulas) == 5 and xray.formula_count == 30
    assert "formulas_truncated" in codes(xray)
    # analysis still covers all formulas
    assert [i.cell for i in xray.inconsistencies] == ["G24"]
    with pytest.raises(ValidationFailed) as exc:
        compare_formula_pattern(xray, "Schedule", "G24")
    assert exc.value.code == "formulas_truncated"


def test_sample_file_unchanged_and_hash_matches():
    before = sha(SAMPLE)
    xray = analyze_workbook(SAMPLE)
    assert sha(SAMPLE) == before == xray.sha256


def test_serialisable():
    xray = analyze_workbook(SAMPLE)
    data = xray.model_dump(mode="json")
    json.dumps(data)
    assert type(xray).model_validate(data) == xray


# ---------------------------------------------------------------- inconsistencies
def test_isolated_formula_and_all_different_column_not_flagged(tmp_path):
    def build(wb):
        ws = wb.active
        ws["A1"], ws["B1"] = 1, 2
        ws["H10"] = "=A1*2"                     # isolated
        for r, f in zip(range(1, 6), ["=A1+1", "=B2*3", "=MAX(A1:A3)", "=A5-B1", "=$A$1"], strict=True):
            ws[f"D{r}"] = f                     # every formula differs
    xray = analyze_workbook(save(tmp_path, build))
    assert xray.inconsistencies == []
    singles = {g.range for g in xray.groups if g.orientation == "single"}
    assert {"H10", "D1", "D2", "D3", "D4", "D5"} <= singles


def test_column_inconsistency_true_positive_and_no_false_positives(tmp_path):
    path = save(tmp_path, lambda wb: column_book(wb.active, range(2, 12), odd={6: "=A6*B6"}))
    xray = analyze_workbook(path)
    assert [(i.cell, i.direction, i.matching_neighbors, i.differing_neighbors) for i in xray.inconsistencies] == \
        [("D6", "column", 9, 0)]
    assert xray.inconsistencies[0].expected_example_cell == "D5"


def test_inconsistency_at_end_of_run_and_two_errors(tmp_path):
    odd = {11: "=A11*B11", 5: "=A5-B5", 6: "=A6-B6"}
    xray = analyze_workbook(save(tmp_path, lambda wb: column_book(wb.active, range(2, 12), odd=odd)))
    assert sorted(i.cell for i in xray.inconsistencies) == ["D11", "D5", "D6"]


def test_two_equal_blocks_do_not_flag_each_other(tmp_path):
    def build(wb):
        ws = wb.active
        for r in range(1, 7):
            ws[f"D{r}"] = f"=A{r}+B{r}" if r <= 3 else f"=A{r}*B{r}"
    assert analyze_workbook(save(tmp_path, build)).inconsistencies == []


def test_row_direction_inconsistency(tmp_path):
    def build(wb):
        ws = wb.active
        for c in "BCDEFG":
            ws[f"{c}1"], ws[f"{c}2"] = 1, 2
            ws[f"{c}5"] = f"={c}1+{c}2"
        ws["E5"] = "=E1-E2"
    xray = analyze_workbook(save(tmp_path, build))
    assert [(i.cell, i.direction, i.region) for i in xray.inconsistencies] == [("E5", "row", "B5:G5")]
    rows = [g for g in xray.groups if g.orientation == "row"]
    assert sorted(g.range for g in rows) == ["B5:D5", "F5:G5"]
    cmp = compare_formula_pattern(xray, "Sheet", "E5")
    assert cmp.differs_from_row_majority is True and cmp.row_majority_count == 5
    assert cmp.differs_from_column_majority is None


def test_min_neighbors_parameter(tmp_path):
    def build(wb):
        ws = wb.active
        ws["D1"], ws["D2"], ws["D3"] = "=A1", "=A2*2", "=A3"
    path = save(tmp_path, build)
    assert [i.cell for i in analyze_workbook(path).inconsistencies] == ["D2"]
    assert analyze_workbook(path, min_neighbors=3).inconsistencies == []
    assert compare_formula_pattern(path, "Sheet", "D2", min_neighbors=3).flagged_inconsistency is None


def test_groups_cover_row_and_column(tmp_path):
    def build(wb):
        ws = wb.active
        for r in range(1, 4):
            for c in "BCD":
                ws[f"{c}{r}"] = "=$A$1"
    groups = analyze_workbook(save(tmp_path, build)).groups
    assert sorted((g.orientation, g.range) for g in groups) == [
        ("column", "B1:B3"), ("column", "C1:C3"), ("column", "D1:D3"),
        ("row", "B1:D1"), ("row", "B2:D2"), ("row", "B3:D3")]
    assert all(g.group_id == f"Sheet!{g.range}" for g in groups)


# ---------------------------------------------------------------- cycles
def test_two_cell_cycle_and_self_reference(tmp_path):
    def build(wb):
        ws = wb.active
        ws["A1"], ws["B1"] = "=B1+1", "=A1*2"
        ws["C5"] = "=C5+1"
        ws["D1"] = "=A1"   # depends on the cycle but is not in it
    xray = analyze_workbook(save(tmp_path, build))
    assert [c.cells for c in xray.cycles] == [["Sheet!A1", "Sheet!B1"], ["Sheet!C5"]]
    assert not xray.cycles_truncated and "circular_references" in codes(xray)


def test_cross_sheet_cycle(tmp_path):
    def build(wb):
        a = wb.active
        a.title = "Alpha"
        b = wb.create_sheet("Beta Sheet")
        a["A1"] = "='Beta Sheet'!B2+1"
        b["B2"] = "=Alpha!C3"
        a["C3"] = "=A1"
    xray = analyze_workbook(save(tmp_path, build))
    assert [c.cells for c in xray.cycles] == [["Alpha!A1", "Beta Sheet!B2", "Alpha!C3"]]
    edges = {(e.source_sheet, e.target_sheet): e.reference_count for e in xray.sheet_edges}
    assert edges == {("Alpha", "Beta Sheet"): 1, ("Beta Sheet", "Alpha"): 1}
    sums = {s.name: (s.outgoing_reference_count, s.incoming_reference_count) for s in xray.sheets}
    assert sums == {"Alpha": (1, 1), "Beta Sheet": (1, 1)}


def test_range_containing_own_cell_is_cycle(tmp_path):
    def build(wb):
        wb.active["A3"] = "=SUM(A1:A5)"
    xray = analyze_workbook(save(tmp_path, build))
    assert [c.cells for c in xray.cycles] == [["Sheet!A3"]]


def test_no_false_cycles_in_dag(tmp_path):
    def build(wb):
        ws = wb.active
        ws["A1"] = 1
        for r in range(2, 50):
            ws[f"A{r}"] = f"=A{r - 1}+SUM($A$1:A{r - 1})"
    xray = analyze_workbook(save(tmp_path, build))
    assert xray.cycles == [] and not xray.cycles_truncated


def test_max_cycles_truncation(tmp_path):
    def build(wb):
        ws = wb.active
        for r in range(1, 6):
            ws[f"A{r}"] = f"=A{r}"
    xray = analyze_workbook(save(tmp_path, build), max_cycles=2)
    assert len(xray.cycles) == 2 and xray.cycles_truncated


def test_whole_column_cycle_through_range_node(tmp_path):
    def build(wb):
        wb.active["A1"] = "=SUM(A:A)"
    xray = analyze_workbook(save(tmp_path, build))
    # the cycle runs through the range node, but only cell addresses are reported
    assert [c.cells for c in xray.cycles] == [["Sheet!A1"]]
    assert xray.dependency_graph.range_nodes == 1 and not xray.dependency_graph.complete


# ---------------------------------------------------------------- references
def test_broken_references(tmp_path):
    def build(wb):
        ws = wb.active
        ws["A1"] = "=#REF!+1"
        ws["A2"] = "=Missing!B2"
        ws["A3"] = "=NotAName*2"
        ws["A4"] = "=[1]Other!A1"
        ws["A5"] = "=A1048577"
        ws["A6"] = "=NoTable[Col]"
        ws["A7"] = "=LET(x,1,x+1)"   # LET parameter is not an undefined name
    xray = analyze_workbook(save(tmp_path, build))
    got = [(b.cell, b.reason) for b in xray.broken_references]
    assert got == [("A1", "ref_error"), ("A2", "missing_sheet"), ("A3", "undefined_name"),
                   ("A4", "external_reference"), ("A5", "out_of_bounds"), ("A6", "undefined_name")]
    assert "external_links" in codes(xray)
    ext = [e for e in xray.sheet_edges if e.external]
    assert [(e.source_sheet, e.target_sheet) for e in ext] == [("Sheet", "[1]Other")]
    a1 = next(f for f in xray.formulas if f.cell == "A1")
    assert a1.has_error_literal


def test_named_ranges_validity_and_usage(tmp_path):
    def build(wb):
        ws = wb.active
        ws.title = "Main"
        cfg = wb.create_sheet("Config")
        cfg["B2"] = 1.5
        cfg.sheet_state = "hidden"
        wb.defined_names["Rate"] = DefinedName("Rate", attr_text="Config!$B$2")
        wb.defined_names["Gone"] = DefinedName("Gone", attr_text="#REF!")
        wb.defined_names["Lost"] = DefinedName("Lost", attr_text="Nowhere!$A$1")
        wb.defined_names["Konst"] = DefinedName("Konst", attr_text="0.25")
        ws.defined_names["Local"] = DefinedName("Local", attr_text="Main!$C$1")
        ws["A1"] = "=10*Rate"
        ws["A2"] = "=rate+Local"
        ws["A3"] = "=Konst"
    xray = analyze_workbook(save(tmp_path, build))
    checks = {n.name: (n.scope, n.valid, n.reason, n.referenced_by_count) for n in xray.named_ranges}
    assert checks == {"Gone": (None, False, "ref_error", 0), "Konst": (None, True, None, 1),
                      "Lost": (None, False, "missing_sheet", 0), "Rate": (None, True, None, 2),
                      "Local": ("Main", True, None, 1)}
    assert xray.broken_references == []
    # named reference resolved to the hidden sheet
    edges = {(e.source_sheet, e.target_sheet): e.reference_count for e in xray.sheet_edges}
    assert edges == {("Main", "Config"): 2}
    hidden = [d for d in xray.diagnostics if d.code == "hidden_sheet_referenced"]
    assert len(hidden) == 1 and hidden[0].location["sheet"] == "Config"


def test_structured_reference_resolution(tmp_path):
    def build(wb):
        ws = wb.active
        ws.append(["Name", "Hours"])
        for i in range(3):
            ws.append([f"n{i}", i])
        ws.add_table(Table(displayName="T1", ref="A1:B4"))
        ws["D1"] = "=SUM(T1[Hours])"
    xray = analyze_workbook(save(tmp_path, build))
    assert xray.broken_references == []
    assert xray.dependency_graph.complete
    assert xray.dependency_graph.edge_count == 3   # D1 -> B2, B3, B4


def test_dynamic_references_and_volatile_counts(tmp_path):
    def build(wb):
        ws = wb.active
        ws["A1"] = '=INDIRECT("B1")'
        ws["A2"] = "=OFFSET(B1,1,0)"
        ws["A3"] = "=NOW()"
        ws["A4"] = "=RAND()+TODAY()"
        ws["A5"] = "=B1"
    xray = analyze_workbook(save(tmp_path, build))
    assert xray.volatile_cell_count == 4
    assert xray.dynamic_reference_cells == ["Sheet!A1", "Sheet!A2"]
    assert not xray.dependency_graph.complete
    assert any("dynamic" in r for r in xray.dependency_graph.incompleteness_reasons)
    assert "dynamic_references" in codes(xray)
    assert xray.function_usage == {"INDIRECT": 1, "NOW": 1, "OFFSET": 1, "RAND": 1, "TODAY": 1}


def test_range_expansion_limit(tmp_path):
    def build(wb):
        ws = wb.active
        ws["Z1"] = "=SUM(A1:A10)"
        ws["Z2"] = "=SUM(B1:B100)"
    path = save(tmp_path, build)
    xray = analyze_workbook(path, range_expansion_limit=50)
    g = xray.dependency_graph
    assert g.range_nodes == 1 and not g.complete and g.formula_nodes == 2
    assert g.node_count == 2 + 10 + 1 and g.edge_count == 10 + 1
    assert "large_ranges_not_expanded" in codes(xray)
    full = analyze_workbook(path, range_expansion_limit=1000).dependency_graph
    assert full.range_nodes == 0 and full.complete and full.edge_count == 110


def test_array_formulas(tmp_path):
    def build(wb):
        ws = wb.active
        ws["A1"] = ArrayFormula("A1:A2", "=SUM(B1:B2*C1:C2)")
    xray = analyze_workbook(save(tmp_path, build))
    assert xray.formulas[0].formula == "=SUM(B1:B2*C1:C2)"
    assert "array_formulas" in codes(xray)


def test_quoted_sheet_names_in_workbook(tmp_path):
    def build(wb):
        a = wb.active
        b = wb.create_sheet("O'Brien")
        b["A1"] = 3
        a["A1"] = "='O''Brien'!A1*2"
    xray = analyze_workbook(save(tmp_path, build))
    assert xray.broken_references == []
    assert xray.formulas[0].references[0].sheet == "O'Brien"
    assert [(e.source_sheet, e.target_sheet) for e in xray.sheet_edges] == [("Sheet", "O'Brien")]


# ---------------------------------------------------------------- errors / control
def test_unsupported_format(tmp_path):
    p = tmp_path / "data.csv"
    p.write_text("a,b\n1,2\n")
    with pytest.raises(ValidationFailed) as exc:
        analyze_workbook(p)
    assert exc.value.code == "unsupported_format"
    with pytest.raises(ValidationFailed) as exc:
        analyze_workbook(tmp_path / "old.xls")
    assert exc.value.code == "unsupported_format"


def test_corrupt_file(tmp_path):
    p = tmp_path / "bad.xlsx"
    p.write_bytes(b"not a zip")
    with pytest.raises(ValidationFailed) as exc:
        analyze_workbook(p)
    assert exc.value.code == "invalid_file"


def test_generated_file_unchanged(tmp_path):
    path = save(tmp_path, lambda wb: column_book(wb.active, range(1, 20)))
    before = sha(path)
    analyze_workbook(path)
    assert sha(path) == before


def test_cancel_check_propagates(tmp_path):
    path = save(tmp_path, lambda wb: column_book(wb.active, range(1, 30)))

    class Cancelled(Exception):
        pass

    calls = {"n": 0}

    def cancel():
        calls["n"] += 1
        if calls["n"] > 2:
            raise Cancelled

    with pytest.raises(Cancelled):
        analyze_workbook(path, cancel_check=cancel)


def test_progress_reported(tmp_path):
    seen = []
    analyze_workbook(SAMPLE, progress=lambda f, m: seen.append(f))
    assert seen[0] == 0.0 and seen[-1] == 1.0


def test_many_formulas_reasonable(tmp_path):
    def build(wb):
        ws = wb.active
        for r in range(1, 5001):
            ws.cell(row=r, column=1, value=r)
            ws.cell(row=r, column=2, value=f"=A{r}*2")
            ws.cell(row=r, column=3, value=f"=B{r}+SUM($A$1:$A$10)")
    xray = analyze_workbook(save(tmp_path, build))
    assert xray.formula_count == 10_000 and xray.inconsistencies == [] and xray.cycles == []
    assert xray.elapsed_ms < 60_000


def test_non_static_defined_name_marks_graph_incomplete(tmp_path):
    def build(wb):
        ws = wb.active
        wb.defined_names["Dyn"] = DefinedName("Dyn", attr_text="OFFSET(Sheet!$A$1,0,0,5,1)")
        wb.defined_names["Konst"] = DefinedName("Konst", attr_text="7")
        ws["C1"] = "=Konst*2"
    path = save(tmp_path, build)
    assert analyze_workbook(path).dependency_graph.complete   # constants have no precedents

    def build2(wb):
        build(wb)
        wb.active["C2"] = "=SUM(Dyn)"
    g = analyze_workbook(save(tmp_path, build2, "b2.xlsx")).dependency_graph
    assert not g.complete and any("defined names" in r for r in g.incompleteness_reasons)


def test_sheet_qualified_workbook_name_is_not_undefined(tmp_path):
    def build(wb):
        ws = wb.active
        ws["A1"] = 5
        wb.defined_names["Rate"] = DefinedName("Rate", attr_text="Sheet!$A$1")
        ws["B1"] = "=Sheet!Rate*2"
    xray = analyze_workbook(save(tmp_path, build))
    assert xray.broken_references == []
    assert xray.named_ranges[0].referenced_by_count == 1


def test_xlsm_is_supported(tmp_path):
    path = save(tmp_path, lambda wb: column_book(wb.active, range(1, 6), odd={3: "=A3*B3"}), "macro.xlsm")
    xray = analyze_workbook(path)
    assert xray.file_name == "macro.xlsm" and [i.cell for i in xray.inconsistencies] == ["D3"]


def test_totals_row_directly_below_a_run_is_flagged(tmp_path):
    # Documented behaviour of the contract rule: a SUM total directly below a run of row formulas
    # is a different pattern adjacent to a run of >= min_neighbors cells, so it is flagged as a
    # *potential* problem (Excel's own check behaves similarly). Pinned so changes are deliberate.
    def build(wb):
        ws = wb.active
        for r in range(2, 11):
            ws[f"B{r}"], ws[f"C{r}"] = r, 2
            ws[f"D{r}"] = f"=B{r}*C{r}"
        ws["D11"] = "=SUM(D2:D10)"
    xray = analyze_workbook(save(tmp_path, build))
    assert [(i.cell, i.matching_neighbors) for i in xray.inconsistencies] == [("D11", 9)]

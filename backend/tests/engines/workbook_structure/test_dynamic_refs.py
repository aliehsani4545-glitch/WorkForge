"""Dynamic references: INDIRECT/OFFSET and defined names are resolved only when every input is a literal."""

from __future__ import annotations

import hashlib
from pathlib import Path

import openpyxl
from openpyxl.workbook.defined_name import DefinedName

from app.engines.workbook_structure import analyze_structure


def _book(path: Path) -> Path:
    wb = openpyxl.Workbook()
    data = wb.active
    data.title = "Data"
    for r in range(1, 8):
        for c in range(1, 4):
            data.cell(r, c, r * 10 + c)
    cfg = wb.create_sheet("Config")
    cfg["A1"] = "C3"                 # literal text used to build a reference
    cfg["A2"] = '="Data!A1"'          # a formula: never followed
    cfg["A3"] = 2.5                  # not a whole number
    calc = wb.create_sheet("Calc")
    calc["A1"] = '=INDIRECT("Data!B2")'
    calc["A2"] = '=SUM(INDIRECT("\'Data\'!A1:"&Config!A1))'
    calc["A3"] = "=INDIRECT(Config!A2)"
    calc["A4"] = "=SUM(OFFSET(Data!A1,1,2,3,1))"
    calc["A5"] = '=INDIRECT("R1C1",FALSE)'
    calc["A6"] = "=SUM(Staff)"
    calc["A7"] = '=INDIRECT("Nope!A1")'
    calc["A8"] = "=OFFSET(Data!A1,Config!A3,0)"
    calc["A9"] = "=OFFSET(Data!A1,ROW(),0)"
    wb.defined_names["Staff"] = DefinedName("Staff", attr_text="Data!$A$1:$A$5")
    wb.save(path)
    return path


def test_dynamic_references_resolved_only_from_literals(tmp_path):
    p = _book(tmp_path / "dyn.xlsx")
    before = hashlib.sha256(p.read_bytes()).hexdigest()
    rep = analyze_structure(p).dynamic_references
    assert hashlib.sha256(p.read_bytes()).hexdigest() == before
    got = {(r.cell, r.function): (r.target, r.basis) for r in rep.resolved_examples}
    assert got[("Calc!A1", "INDIRECT")] == ("Data!B2", "dynamic_literal")
    assert got[("Calc!A2", "INDIRECT")] == ("Data!A1:C3", "dynamic_literal")
    assert got[("Calc!A4", "OFFSET")] == ("Data!C2:C4", "dynamic_literal")
    assert got[("Calc!A6", "NAME")] == ("Data!A1:A5", "defined_name")
    why = {u.cell: u.reason for u in rep.unresolved_examples}
    assert why == {"Calc!A3": "input_is_formula", "Calc!A5": "r1c1_style", "Calc!A7": "unknown_sheet",
                   "Calc!A8": "non_integer_offset", "Calc!A9": "computed_argument"}
    assert (rep.resolved, rep.unresolved, rep.defined_name_references) == (3, 5, 1)
    edges = {(e.precedent_sheet, e.dependent_sheet, e.basis): e.reference_count for e in rep.additional_sheet_edges}
    assert edges == {("Data", "Calc", "dynamic_literal"): 3, ("Data", "Calc", "defined_name"): 1}


def test_dynamic_edges_are_not_mixed_into_formula_edges(tmp_path):
    wb = openpyxl.Workbook()
    wb.active.title = "Data"
    wb.active["A1"] = 5
    wb.create_sheet("Calc")["A1"] = '=INDIRECT("Data!A1")'
    p = tmp_path / "only_dynamic.xlsx"
    wb.save(p)
    s = analyze_structure(p)
    assert s.dependency_edges == []  # the formula text names no Data reference
    assert [(e.precedent_sheet, e.dependent_sheet) for e in s.dynamic_references.additional_sheet_edges] == [
        ("Data", "Calc")]

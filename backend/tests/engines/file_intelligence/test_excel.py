"""Excel (.xlsx/.xlsm) inspection tests. Fixtures are generated into tmp_path."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import openpyxl
import pytest
from openpyxl.formatting.rule import CellIsRule
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table

from app.core.errors import ValidationFailed
from app.engines.file_intelligence import inspect_file
from app.engines.file_intelligence.excel import find_header_row

from .helpers import (
    add_zip_part,
    assert_invariants,
    codes,
    column,
    diag,
    inject_cached_values,
    sha256,
    table,
    write_bytes,
)


def _save(wb: openpyxl.Workbook, path: Path) -> Path:
    wb.save(path)
    return path


@pytest.fixture()
def schedule_book(tmp_path: Path) -> Path:
    """Title on row 1, blank row 2, header on row 3, weekly formulas in column G."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Schedule"
    ws["A1"] = "Week 2 schedule"
    ws.merge_cells("A1:G1")
    for c, h in enumerate(["Employee", "Mon", "Tue", "Wed", "Thu", "Fri", "Total"], start=1):
        ws.cell(row=3, column=c, value=h)
    for i, row in enumerate(range(4, 14)):
        ws.cell(row=row, column=1, value=f"Emp {i}")
        for c in range(2, 7):
            ws.cell(row=row, column=c, value=(i * c) % 9)
        ws.cell(row=row, column=7, value=f"=SUM(B{row}:F{row})")
    ws["I1"] = "=1+1"  # formula outside the table region, counted workbook-wide
    hidden = wb.create_sheet("Hidden")
    hidden["A1"] = "secret"
    hidden.sheet_state = "hidden"
    vh = wb.create_sheet("VeryHidden")
    vh["A1"] = "deeper"
    vh.sheet_state = "veryHidden"
    wb.defined_names["Rate"] = DefinedName("Rate", attr_text="Hidden!$A$1")
    ws.defined_names["LocalName"] = DefinedName("LocalName", attr_text="Schedule!$B$4:$B$13")
    dv = DataValidation(type="whole", operator="between", formula1="0", formula2="24")
    dv.add("B4:F13")
    ws.add_data_validation(dv)
    ws.conditional_formatting.add("G4:G13", CellIsRule(operator="greaterThan", formula=["40"]))
    ws.conditional_formatting.add("B4:F13", CellIsRule(operator="lessThan", formula=["0"]))
    wb.properties.creator = "tester"
    wb.properties.created = datetime(2025, 3, 1, 12, 0, 0)
    return _save(wb, tmp_path / "schedule.xlsx")


def test_workbook_metadata(schedule_book: Path) -> None:
    r = inspect_file(schedule_book)
    assert_invariants(r)
    wb = r.workbook
    assert r.format.value == "xlsx"
    assert wb.sheet_names == ["Schedule", "Hidden", "VeryHidden"]
    assert wb.hidden_sheets == ["Hidden"]
    assert wb.very_hidden_sheets == ["VeryHidden"]
    hidden_diag = diag(r, "hidden_sheets")
    assert hidden_diag.location == {"hidden": ["Hidden"], "very_hidden": ["VeryHidden"]}
    assert table(r, "sheet:Hidden").sheet_state == "hidden"
    assert table(r, "sheet:VeryHidden").sheet_state == "veryHidden"
    names = {(d.name, d.scope): d.value for d in wb.defined_names}
    assert names == {("Rate", None): "Hidden!$A$1", ("LocalName", "Schedule"): "Schedule!$B$4:$B$13"}
    assert wb.merged_cell_range_count == 1
    assert wb.data_validation_count == 1
    assert wb.conditional_format_count == 2
    assert wb.external_link_count == 0
    assert wb.has_macros is False
    assert wb.properties["creator"] == "tester"
    assert wb.properties["created"] == "2025-03-01T12:00:00"


def test_formula_counts_and_missing_cached_values(schedule_book: Path) -> None:
    """openpyxl-written files have NO cached values: all formulas are reported missing."""
    r = inspect_file(schedule_book)
    wb = r.workbook
    assert wb.formula_cell_count == 11  # 10 in G4:G13 plus I1
    assert wb.formulas_without_cached_value == 11
    assert diag(r, "formula_values_cached").level.value == "info"
    missing = diag(r, "formula_values_missing")
    assert missing.level.value == "warning"
    assert missing.location["total"] == 11
    assert "Schedule!G4" in missing.location["cells"]
    t = table(r, "sheet:Schedule")
    total = column(t, "Total")
    assert total.formula_count == 10
    assert total.null_count == 10  # missing cached value -> null, honestly
    assert total.inferred_type.value == "empty"
    assert t.value_source == "mixed"


def test_header_heuristic_on_row_three(schedule_book: Path) -> None:
    t = table(inspect_file(schedule_book), "sheet:Schedule")
    assert t.kind == "worksheet" and t.detection == "heuristic"
    assert t.header_row == 3
    assert [c.name for c in t.columns][:7] == ["Employee", "Mon", "Tue", "Wed", "Thu", "Fri", "Total"]
    assert t.columns[7].name == "Column H" and t.columns[8].name == "Column I"
    assert t.range == "A3:I13"
    assert t.row_count == 10
    assert t.preview[0][0] == "Emp 0"


def test_cached_values_are_used_when_present(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["a", "double"])
    ws.append([2, "=A2*2"])
    ws.append([3, "=A3*2"])
    ws.append([5, "=A4*2"])
    path = _save(wb, tmp_path / "cached.xlsx")
    inject_cached_values(path, "xl/worksheets/sheet1.xml", {"A2*2": "4", "A3*2": "6"})
    r = inspect_file(path)
    assert_invariants(r)
    assert r.workbook.formula_cell_count == 3
    assert r.workbook.formulas_without_cached_value == 1
    assert diag(r, "formula_values_missing").location["cells"] == ["Sheet!B4"]
    t = table(r, "sheet:Sheet")
    col = column(t, "double")
    assert col.formula_count == 3
    assert col.type_counts == {"integer": 2}
    assert col.null_count == 1
    assert [row[1] for row in t.preview] == [4, 6, None]
    assert t.value_source == "mixed"


def test_value_source_excel_cached_when_all_cells_are_formulas(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = "=1"
    ws["A2"] = "=2"
    path = _save(wb, tmp_path / "f.xlsx")
    inject_cached_values(path, "xl/worksheets/sheet1.xml", {"1": "1", "2": "2"})
    t = table(inspect_file(path), "sheet:Sheet")
    assert t.header_row is None
    assert t.value_source == "excel_cached"
    assert t.preview == [[1], [2]]
    assert "formula_values_missing" not in codes(inspect_file(path))


def test_excel_table_exact_detection_with_totals_row(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    ws["A1"] = "Report"
    ws.append([])
    ws.append(["Name", "Qty"])          # row 3: table header
    ws.append(["x", 1])
    ws.append(["y", 2])
    ws.append(["x", 1])                 # duplicate data row
    ws.append(["Total", "=SUBTOTAL(109,B4:B6)"])  # totals row 7
    tbl = Table(displayName="Sales", ref="A3:B7")
    tbl.totalsRowCount = 1
    ws.add_table(tbl)
    r = inspect_file(_save(wb, tmp_path / "t.xlsx"))
    assert_invariants(r)
    t = table(r, "table:Data!Sales")
    assert t.kind == "excel_table" and t.detection == "exact"
    assert t.range == "A3:B7" and t.header_row == 3 and t.sheet == "Data"
    assert [c.name for c in t.columns] == ["Name", "Qty"]
    assert t.row_count == 3
    assert t.duplicate_row_count == 1
    assert t.preview == [["x", 1], ["y", 2], ["x", 1]]
    assert t.value_source == "literal"


def test_no_header_uses_column_letters(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in range(3):
        ws.append([None, r, r * 1.5])
    t = table(inspect_file(_save(wb, tmp_path / "n.xlsx")), "sheet:Sheet")
    # used range starts at column B because column A has no cells
    assert t.header_row is None
    assert [c.name for c in t.columns] == ["Column B", "Column C"]
    assert t.range == "B1:C3"
    assert column(t, "Column C").inferred_type.value == "float"   # int 0 + floats -> float
    # 0, 1.5, 3.0: Excel stores 3.0 as "3", which openpyxl reads back as int
    assert column(t, "Column C").type_counts == {"integer": 2, "float": 1}


def test_empty_rows_duplicates_nulls_exact(tmp_path: Path) -> None:
    data = [
        ["id", "name", "when"],
        [1, "a", datetime(2025, 1, 1, 8, 0)],
        [2, None, None],
        [None, None, None],                     # empty row
        [1, "a", datetime(2025, 1, 1, 8, 0)],   # duplicate of row 2
        [True, "b", None],                      # True must not equal 1
        [2, None, None],                        # duplicate
        [None, None, None],                     # empty row
        [3, "c", datetime(2025, 1, 2, 9, 30)],
    ]
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in data:
        ws.append(row)
    t = table(inspect_file(_save(wb, tmp_path / "d.xlsx")), "sheet:Sheet")
    body = [tuple(r) for r in data[1:] if any(v is not None for v in r)]
    assert t.row_count == len(body) == 6
    assert t.empty_row_count == 2
    ref_dups = sum(1 for i, r in enumerate(body)
                   if any([(type(a), a) for a in r] == [(type(b), b) for b in o] for o in body[:i]))
    assert t.duplicate_row_count == ref_dups == 2
    idc = column(t, "id")
    assert idc.inferred_type.value == "mixed"
    assert idc.type_counts == {"integer": 5, "boolean": 1}  # 1, 2, 1, 2, 3 and True
    assert idc.distinct_count == 4  # 1, 2, 3, True
    assert column(t, "name").null_count == 2
    when = column(t, "when")
    assert when.null_count == 3 and when.inferred_type.value == "datetime"
    assert t.preview[0] == [1, "a", "2025-01-01T08:00:00"]


def test_numeric_text_diagnostic(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["code", "label"])
    for v in ["001", "17", "3,5", "x"]:
        ws.append([v, "text"])
    r = inspect_file(_save(wb, tmp_path / "nt.xlsx"))
    d = diag(r, "numeric_text")
    assert d.level.value == "info" and d.location["column"] == "code"
    assert column(table(r, "sheet:Sheet"), "code").inferred_type.value == "string"
    assert sum(1 for x in r.diagnostics if x.code == "numeric_text") == 1


def test_macro_detection_never_executes(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    wb.active["A1"] = "h"
    wb.active["A2"] = 1
    path = tmp_path / "macro.xlsm"
    wb.save(path)
    # Arbitrary payload: if anything tried to "run" it, nothing meaningful could happen;
    # the assertion is that it is only detected by name and the file is untouched.
    add_zip_part(path, "xl/vbaProject.bin", b"\xd0\xcf\x11\xe0 fake VBA project, must not run")
    before = sha256(path)
    r = inspect_file(path)
    assert_invariants(r)
    assert r.format.value == "xlsm"
    assert r.workbook.has_macros is True
    d = diag(r, "macros_present")
    assert d.level.value == "warning" and "NOT executed" in d.message
    assert sha256(path) == before
    assert table(r, "sheet:Sheet").row_count == 1


def test_large_sheet_diagnostic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.engines.file_intelligence.excel as excel_mod

    monkeypatch.setattr(excel_mod, "LARGE_SHEET_CELLS", 10)
    wb = openpyxl.Workbook()
    for i in range(4):
        wb.active.append([i, i, i])  # 12 cells > 10
    wb.create_sheet("Small").append([1])
    r = inspect_file(_save(wb, tmp_path / "big.xlsx"))
    large = [d for d in r.diagnostics if d.code == "large_sheet"]
    assert [d.location for d in large] == [{"sheet": "Sheet"}]
    assert table(r, "sheet:Sheet").row_count == 4


def test_empty_sheet(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    wb.create_sheet("Second")["B2"] = "only"
    r = inspect_file(_save(wb, tmp_path / "e.xlsx"))
    assert_invariants(r)
    empty = table(r, "sheet:Sheet")
    assert empty.row_count == 0 and empty.columns == [] and empty.range is None
    second = table(r, "sheet:Second")
    assert second.range == "B2:B2" and second.row_count == 1 and second.header_row is None


def test_corrupt_workbook_is_validation_error(tmp_path: Path) -> None:
    path = write_bytes(tmp_path / "bad.xlsx", b"this is not a zip file")
    with pytest.raises(ValidationFailed) as ei:
        inspect_file(path)
    assert ei.value.code == "invalid_file"


def test_preview_truncation(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["n"])
    for i in range(25):
        ws.append([i])
    r = inspect_file(_save(wb, tmp_path / "p.xlsx"), preview_rows=10)
    assert_invariants(r, preview_rows=10)
    t = table(r, "sheet:Sheet")
    assert t.preview_truncated and len(t.preview) == 10 and t.row_count == 25


@pytest.mark.parametrize("rows,expected", [
    ([("Title", None, None), (None, None, None), ("a", "b", "c"), (1, 2, 3)], 2),
    ([("a", "b", None), (1, 2, 3)], 0),          # 2 of 3 strings >= 50%
    ([("a", None, None), (1, 2, 3)], None),      # 1 of 3 strings < 50%
    ([("a", "b", "c"), (None, None, None)], None),  # next row empty
    ([(1, 2, 3), (4, 5, 6)], None),
])
def test_find_header_row(rows, expected) -> None:
    assert find_header_row(rows, 3) == expected

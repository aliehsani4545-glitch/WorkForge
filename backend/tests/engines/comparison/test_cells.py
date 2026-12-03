"""Cell-level workbook comparison: cached values, formulas, unknown values, caps. Synthetic workbooks only."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

import openpyxl
import pytest

from app.core.errors import ValidationFailed
from app.engines.comparison import compare_workbook_cells

CT = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
      '<Default Extension="xml" ContentType="application/xml"/>'
      '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
      '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
      '</Types>')
RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>')
WB = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
      '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
      '<sheets><sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>')
WB_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
           '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
           '</Relationships>')


def write_xlsx(path: Path, cells: str) -> Path:
    """A minimal workbook written by hand, so formula cells can carry cached values (<v>)."""
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             f'<sheetData>{cells}</sheetData></worksheet>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("_rels/.rels", RELS)
        z.writestr("xl/workbook.xml", WB)
        z.writestr("xl/_rels/workbook.xml.rels", WB_RELS)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    return path


LEFT = ('<row r="1"><c r="A1"><v>10</v></c><c r="B1"><f>A1*2</f><v>20</v></c><c r="C1" t="inlineStr"><is><t>x</t></is></c>'
        '<c r="D1" t="b"><v>1</v></c></row>'
        '<row r="2"><c r="A2"><v>5</v></c><c r="B2"><f>A2+1</f><v>6</v></c><c r="C2" t="inlineStr"><is><t>=not a formula</t></is></c></row>')
RIGHT = ('<row r="1"><c r="A1"><v>12</v></c><c r="B1"><f>A1*2</f><v>24</v></c><c r="C1" t="inlineStr"><is><t>x</t></is></c>'
         '<c r="D1"><v>1</v></c></row>'
         '<row r="2"><c r="B2"><f>A2+2</f><v>2</v></c><c r="C2" t="inlineStr"><is><t>=not a formula</t></is></c>'
         '<c r="E2"><v>7</v></c></row>')


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_cached_values_and_formulas_per_cell(tmp_path):
    left, right = write_xlsx(tmp_path / "a.xlsx", LEFT), write_xlsx(tmp_path / "b.xlsx", RIGHT)
    before = (sha(left), sha(right))
    r = compare_workbook_cells(left, right)
    by = {c.cell: c for c in r.changes}
    assert by["A1"].change == "value_changed" and by["A1"].numeric_diff == 2
    assert by["B1"].change == "value_changed" and by["B1"].left.formula == "=A1*2" and by["B1"].right.value == "24"
    assert by["D1"].change == "type_changed"  # TRUE vs 1: a boolean is not the number 1
    assert by["A2"].change == "removed"
    assert by["B2"].change == "formula_and_value_changed" and by["B2"].numeric_diff == -4
    assert by["E2"].change == "added"
    assert "C1" not in by and "C2" not in by  # text starting with '=' is text, not a formula
    s = r.sheets[0]
    assert (s.values_changed, s.formulas_changed, s.added, s.removed, s.type_changed, s.unknown) == (3, 1, 1, 1, 1, 0)
    assert r.changes_total == 6 and not r.changes_truncated
    assert r.left_stats.formula_cells == 2 and r.left_stats.formulas_without_cached_value == 0
    assert (sha(left), sha(right)) == before  # sources are never modified


def test_formula_without_cached_value_is_unknown_not_zero(tmp_path):
    for name, val in (("a", 1), ("b", 2)):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Data"
        ws["A1"] = val
        ws["B1"] = "=A1*2"  # openpyxl stores no cached value
        wb.save(tmp_path / f"{name}.xlsx")
    r = compare_workbook_cells(tmp_path / "a.xlsx", tmp_path / "b.xlsx")
    assert [c.cell for c in r.changes] == ["A1"]  # B1's value is unknown on both sides: not compared
    assert r.sheets[0].unknown == 1
    assert r.right_stats.formulas_without_cached_value == 1
    assert any(d.code == "unknown_cached_values" for d in r.diagnostics)


def test_formula_change_with_unknown_value_is_listed_as_formula_change(tmp_path):
    left = write_xlsx(tmp_path / "a.xlsx", '<row r="1"><c r="A1"><f>1+1</f></c></row>')
    right = write_xlsx(tmp_path / "b.xlsx", '<row r="1"><c r="A1"><f>1+2</f><v>3</v></c></row>')
    c = compare_workbook_cells(left, right).changes[0]
    assert c.change == "formula_changed" and c.left.value_known is False and c.left.value is None
    assert c.numeric_diff is None


def test_caps_and_truncation_notes(tmp_path):
    rows = "".join(f'<row r="{i}"><c r="A{i}"><v>{i}</v></c></row>' for i in range(1, 151))
    rows2 = "".join(f'<row r="{i}"><c r="A{i}"><v>{i + 1}</v></c></row>' for i in range(1, 151))
    left, right = write_xlsx(tmp_path / "a.xlsx", rows), write_xlsx(tmp_path / "b.xlsx", rows2)
    r = compare_workbook_cells(left, right, max_cells_per_sheet=100, max_listed_changes=10)
    assert r.sheets[0].left_truncated and r.sheets[0].cells_compared == 100
    assert r.changes_total == 100 and len(r.changes) == 10 and r.changes_truncated
    codes = {d.code for d in r.diagnostics}
    assert {"sheet_truncated", "changes_truncated"} <= codes


def test_rejects_non_workbook(tmp_path):
    p = tmp_path / "a.csv"
    p.write_text("a\n1\n")
    with pytest.raises(ValidationFailed):
        compare_workbook_cells(p, p)


def test_inserted_and_moved_rows_are_aligned_by_content():
    from app.engines.comparison.cells import align_rows

    def cells(rows):
        return {(r, c): (v, "n" if isinstance(v, (int, float)) else "s")
                for r, vals in rows.items() for c, v in enumerate(vals, start=1)}
    left = {1: ["Name", "Hours"], 2: ["Ann", 5], 3: ["Bo", 7], 4: ["Cy", 9], 5: ["Di", 4]}
    # A row inserted after the header; Di moved to the top; Bo and Cy only shifted.
    right = {1: ["Di", 4], 2: ["Name", "Hours"], 3: ["New", 1], 4: ["Ann", 5], 5: ["Bo", 7], 6: ["Cy", 9]}
    al = align_rows(cells(left), {}, cells(right), {})
    assert al.computed and al.inserted_rows == [3] and al.deleted_rows == []
    assert [(m.left_row, m.right_row) for m in al.moved_rows] == [(5, 1)]
    assert al.shifted_rows == 4 and al.cells_explained_by_shift == 8


def test_repeated_rows_are_never_called_moved():
    from app.engines.comparison.cells import align_rows

    def cells(rows):
        return {(r, c): (v, "s") for r, vals in rows.items() for c, v in enumerate(vals, start=1)}
    # (x, y) leaves the top and appears twice further down: which copy is "the" moved row is unknown.
    left = {1: ["x", "y"], 2: ["a", "b"], 3: ["c", "d"]}
    right = {1: ["a", "b"], 2: ["c", "d"], 3: ["x", "y"], 4: ["x", "y"]}
    al = align_rows(cells(left), {}, cells(right), {})
    assert not al.moved_rows and al.ambiguous_rows == 1
    assert al.deleted_rows == [1] and sorted(al.inserted_rows) == [3, 4]

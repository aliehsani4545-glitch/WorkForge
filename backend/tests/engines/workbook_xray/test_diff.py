"""Formula diff between two workbooks."""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest

from app.core.errors import ValidationFailed
from app.engines.workbook_xray import diff_workbook_formulas


def book(path: Path, formulas: dict[str, dict[str, str]]) -> Path:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for sheet, cells in formulas.items():
        ws = wb.create_sheet(sheet)
        for cell, f in cells.items():
            ws[cell] = f
    wb.save(path)
    return path


def test_diff_added_removed_changed(tmp_path):
    left = book(tmp_path / "l.xlsx", {"S": {"A1": "=B1+C1", "A2": "=B2", "A3": "=SUM(B1:B3)", "A4": "=B4"},
                                      "Old": {"A1": "=1"}})
    right = book(tmp_path / "r.xlsx", {"S": {"A1": "=sum( B1 )+C1", "A2": "=B2", "A3": "=sum(b1:b3)",
                                             "A4": "=B5", "A5": "=B5"},
                                       "New": {"A1": "=2"}})
    d = diff_workbook_formulas(left, right)
    assert d.sheets_added == ["New"] and d.sheets_removed == ["Old"]
    got = {(c.sheet, c.cell): (c.left, c.right, c.pattern_changed) for c in d.changes}
    assert got == {
        ("S", "A1"): ("=B1+C1", "=sum( B1 )+C1", True),       # real change (SUM added)
        ("S", "A3"): ("=SUM(B1:B3)", "=sum(b1:b3)", False),   # cosmetic only
        ("S", "A4"): ("=B4", "=B5", True),                    # reference moved at the same cell
        ("S", "A5"): (None, "=B5", True),
        ("Old", "A1"): ("=1", None, True),
        ("New", "A1"): (None, "=2", True),
    }
    assert (d.formulas_added, d.formulas_removed, d.formulas_changed) == (2, 1, 3)
    assert not d.changes_truncated and len(d.left_sha256) == 64


def test_diff_shifted_block_reports_cells_not_moves(tmp_path):
    # A block shifted down by one row: per-cell comparison sees one added cell, the overlapping cells
    # keep identical text, and the top cell changes to a different pattern.
    left = book(tmp_path / "l.xlsx", {"S": {f"C{r}": f"=A{r}+B{r}" for r in range(1, 4)}})
    right = book(tmp_path / "r.xlsx", {"S": {f"C{r}": f"=A{r}+B{r}" for r in range(2, 5)}})
    d = diff_workbook_formulas(left, right)
    assert [(c.cell, c.left, c.right) for c in d.changes] == [("C1", "=A1+B1", None), ("C4", None, "=A4+B4")]


def test_diff_truncation_and_identical(tmp_path):
    left = book(tmp_path / "l.xlsx", {"S": {f"A{r}": f"=B{r}" for r in range(1, 11)}})
    right = book(tmp_path / "r.xlsx", {"S": {f"A{r}": f"=C{r}" for r in range(1, 11)}})
    d = diff_workbook_formulas(left, right, max_changes=3)
    assert d.formulas_changed == 10 and len(d.changes) == 3 and d.changes_truncated
    assert any(x.code == "changes_truncated" for x in d.diagnostics)
    same = diff_workbook_formulas(left, left)
    assert same.changes == [] and same.formulas_changed == 0
    same.model_dump(mode="json")


def test_diff_unsupported(tmp_path):
    left = book(tmp_path / "l.xlsx", {"S": {"A1": "=1"}})
    with pytest.raises(ValidationFailed) as exc:
        diff_workbook_formulas(left, tmp_path / "x.ods")
    assert exc.value.code == "unsupported_format"

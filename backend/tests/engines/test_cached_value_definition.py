"""One definition of a "missing cached value" across every engine that reads Excel's cached formula results.

The fixture is a generated workbook whose sheet XML is rewritten so that one formula has each cached state:
no stored result, empty text (t="str" with an empty <v>), zero and text. openpyxl's data_only read returns None
for both the first and the second; every engine must report one missing value and one empty-text value, never
two missing values.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

import openpyxl
import pytest

from app.engines.comparison.cells import compare_workbook_cells
from app.engines.datasets.loader import load_table
from app.engines.file_intelligence.cached_values import empty_text_formula_cells, read_cached_states
from app.engines.file_intelligence.excel import inspect_excel
from app.engines.workbook_structure.engine import analyze_structure
from app.engines.workbook_xray import analyze_workbook


def _set_cache(xml: str, cell: str, t: str | None, v: str | None) -> str:
    """Give formula cell ``cell`` the cached result ``v`` (None: no <v> element at all) and type ``t``."""
    m = re.search(rf'<c r="{cell}"( t="[a-z]+")?><f>(.*?)</f>(<v ?/>|<v>.*?</v>)?</c>', xml)
    assert m, cell
    t_attr = f' t="{t}"' if t else ""
    v_xml = "" if v is None else f"<v>{v}</v>"
    return xml[:m.start()] + f'<c r="{cell}"{t_attr}><f>{m.group(2)}</f>{v_xml}</c>' + xml[m.end():]


@pytest.fixture()
def book(tmp_path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(["Value", "Result"])
    for r in range(2, 6):
        ws[f"A{r}"] = 2
    ws["B2"] = "=A2*2"                 # no stored result -> missing, unknown
    ws["B3"] = '=IF(A3>0,"","x")'      # stored result: empty text -> known value ""
    ws["B4"] = "=A4*0"                 # stored result: 0
    ws["B5"] = '="ok"'                 # stored result: text
    path = tmp_path / "cache_states.xlsx"
    wb.save(path)
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    xml = parts["xl/worksheets/sheet1.xml"].decode("utf-8")
    xml = _set_cache(xml, "B2", None, None)
    xml = _set_cache(xml, "B3", "str", "")
    xml = _set_cache(xml, "B4", None, "0")
    xml = _set_cache(xml, "B5", "str", "ok")
    parts["xl/worksheets/sheet1.xml"] = xml.encode("utf-8")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, data in parts.items():
            z.writestr(n, data)
    # the premise: openpyxl's value read cannot tell B2 from B3
    values = openpyxl.load_workbook(path, data_only=True, read_only=True)
    assert [values["Data"][f"B{r}"].value for r in (2, 3)] == [None, None]
    values.close()
    return path


def test_the_xml_reader_keeps_missing_and_empty_text_apart(book):
    states = read_cached_states(book, ["Data"])["Data"]
    assert states == {(2, 2): "missing_cache", (3, 2): "cached_empty_text", (4, 2): "cached_zero",
                      (5, 2): "cached_text"}
    assert empty_text_formula_cells(book) == {"Data": {(3, 2)}}


def test_unreadable_package_says_not_determined(tmp_path):
    bad = tmp_path / "x.xlsx"
    bad.write_bytes(b"not a zip")
    assert empty_text_formula_cells(bad) is None


def test_every_engine_reports_one_missing_and_one_empty_text(book):
    # File Explorer
    fx = inspect_excel(book, preview_rows=5, cancel_check=None, progress=None)
    assert fx.workbook.formula_cell_count == 4
    assert fx.workbook.formulas_without_cached_value == 1
    assert fx.workbook.formulas_with_empty_text_result == 1
    codes = {d.code: d for d in fx.diagnostics}
    assert codes["formula_values_missing"].location["cells"] == ["Data!B2"]
    assert "formula_values_empty_text" in codes

    # Workbook Structure
    st = analyze_structure(book)
    assert st.missing_cache.missing_cache_cells == 1
    assert st.missing_cache.empty_text_cells == 1

    # Workbook X-Ray
    xr = analyze_workbook(book)
    assert xr.value_states.missing_cache_total == 1
    assert xr.value_states.missing_cache_cells == ["Data!B2"]
    assert xr.value_states.formula_cells["cached_empty_text"] == 1

    # Comparison: the empty-text result is a known value, so only one cell is unknown on each side
    cmp = compare_workbook_cells(book, book)
    assert cmp.left_stats.formulas_without_cached_value == 1
    assert cmp.right_stats.formulas_without_cached_value == 1

    # Datasets: values stay null (no change of data semantics), but the counts are split
    table = load_table(book, "sheet:Data")
    diags = {d.code: d.message for d in table.diagnostics}
    assert diags["formula_values_missing"].startswith("1 formula cell(s) have no cached value")
    assert diags["formula_values_empty_text"].startswith("1 formula cell(s) return empty text")
    assert table.df["Result"].to_list()[:2] == [None, None]


def test_cross_validation_reads_cached_empty_text_as_a_known_value(book, monkeypatch):
    from app.storage.verification_context import ProjectVerificationContext

    ctx = ProjectVerificationContext(None, None, "prj_test")  # type: ignore[arg-type]
    monkeypatch.setattr(ctx, "_use", lambda file_id: None)
    monkeypatch.setattr(ctx, "_file", lambda file_id: {"name": book.name, "extension": "xlsx"})
    monkeypatch.setattr(ctx, "_path", lambda file_id: book)
    try:
        assert ctx.read_cell_cached_value("fil_x", "Data", "B3") == ""      # empty text: known
        assert ctx.read_cell_cached_value("fil_x", "Data", "B2") is None    # no stored result: unknown
        assert ctx.read_cell_cached_value("fil_x", "Data", "B4") == 0
    finally:
        ctx.close()

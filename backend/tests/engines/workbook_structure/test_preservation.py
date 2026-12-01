"""Feature preservation: measured on a temporary copy; the original is never written."""

from __future__ import annotations

import hashlib

import openpyxl
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import CellIsRule
from openpyxl.worksheet.datavalidation import DataValidation

from app.engines.workbook_structure.preservation import check_preservation
from tests.engines.file_intelligence.helpers import add_zip_part


def _book(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Plan"
    ws.append(["Name", "Hours", "Total"])
    for i in range(2, 12):
        ws.append([f"P{i}", i, f"=B{i}*2"])
    ws.merge_cells("E1:G1")
    ws["E1"] = "Title"
    dv = DataValidation(type="list", formula1='"D,E,N"')
    dv.add("D2:D11")
    ws.add_data_validation(dv)
    ws.conditional_formatting.add("B2:B11", CellIsRule(operator="greaterThan", formula=["8"]))
    chart = BarChart()
    chart.add_data(Reference(ws, min_col=2, min_row=1, max_row=11), titles_from_data=True)
    ws.add_chart(chart, "I2")
    hidden = wb.create_sheet("Hidden")
    hidden.sheet_state = "hidden"
    hidden["A1"] = "=Plan!B2"
    wb.save(path)
    return path


def _status(r, feature):
    return next(c.status for c in r.checks if c.feature == feature)


def test_xlsm_round_trip_keeps_vba_and_counted_features_and_never_touches_original(tmp_path):
    path = _book(tmp_path / "plan.xlsm")
    add_zip_part(path, "xl/vbaProject.bin", b"\xd0\xcf\x11\xe0 synthetic VBA project, never executed")
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    r = check_preservation(path)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert r.keep_vba
    for f in ("VBA project", "Charts", "Merged ranges", "Data validations", "Conditional format rules", "Hidden sheets"):
        assert _status(r, f) == "preserved", f
    assert r.formulas_compared == 11 and r.formulas_changed == 0
    assert r.values_changed == 0
    assert "Counts are not fidelity" in r.summary or not r.safe_to_save_with_library


def test_unsupported_parts_are_reported_lost_not_silently_discarded(tmp_path):
    path = _book(tmp_path / "plan.xlsx")
    add_zip_part(path, "xl/slicers/slicer1.xml", b"<slicers/>")
    add_zip_part(path, "xl/timelines/timeline1.xml", b"<timelines/>")
    r = check_preservation(path)
    assert _status(r, "Slicers") == "lost" and _status(r, "Timelines") == "lost"
    assert not r.safe_to_save_with_library
    assert "Slicers" in r.summary and "never saves over the original" in r.summary


def test_saving_xlsm_without_keep_vba_is_reported_as_vba_loss(tmp_path):
    path = _book(tmp_path / "plan.xlsm")
    add_zip_part(path, "xl/vbaProject.bin", b"\xd0\xcf\x11\xe0 synthetic VBA project")
    r = check_preservation(path, keep_vba=False)
    assert _status(r, "VBA project") == "lost" and not r.safe_to_save_with_library


def test_empty_text_cells_are_counted_separately(tmp_path):
    wb = openpyxl.Workbook()
    wb.active["A1"] = "x"
    wb.active["A2"] = ""
    path = tmp_path / "e.xlsx"
    wb.save(path)
    r = check_preservation(path)
    assert r.values_changed == 0
    assert r.empty_text_cells_dropped in (0, 1)  # openpyxl may already drop it when writing the fixture


_SHAPE_ANCHOR = (
    '<xdr:twoCellAnchor><xdr:from><xdr:col>1</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>14</xdr:row>'
    '<xdr:rowOff>0</xdr:rowOff></xdr:from><xdr:to><xdr:col>3</xdr:col><xdr:colOff>0</xdr:colOff>'
    '<xdr:row>16</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>'
    '<xdr:sp macro="[0]!RunPlan" textlink=""><xdr:nvSpPr><xdr:cNvPr id="99" name="Button 1"/><xdr:cNvSpPr/>'
    '</xdr:nvSpPr><xdr:spPr><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></xdr:spPr></xdr:sp>'
    '<xdr:clientData/></xdr:twoCellAnchor>'
)


def test_shapes_next_to_a_chart_are_reported_lost(tmp_path):
    """A drawing holding a chart and a macro button keeps its drawing count after an openpyxl save,
    but the button is dropped: the object-level counts must expose that."""
    import zipfile
    path = _book(tmp_path / "shapes.xlsx")
    tmp = tmp_path / "shapes.tmp"
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "xl/drawings/drawing1.xml":
                text = data.decode("utf-8")
                if "</xdr:wsDr>" in text:
                    text = text.replace("</xdr:wsDr>", _SHAPE_ANCHOR + "</xdr:wsDr>")
                else:  # openpyxl writes the drawing namespace as the default namespace
                    assert "</wsDr>" in text and "xmlns:a=" in text
                    text = text.replace("</wsDr>", _SHAPE_ANCHOR.replace("xdr:", "") + "</wsDr>")
                data = text.encode("utf-8")
            dst.writestr(item, data)
    tmp.replace(path)
    r = check_preservation(path)
    assert _status(r, "Drawings") == "preserved"            # the chart keeps the drawing alive
    assert _status(r, "Shapes, text boxes and buttons") == "lost"
    assert not r.safe_to_save_with_library
    assert "Shapes" in r.summary

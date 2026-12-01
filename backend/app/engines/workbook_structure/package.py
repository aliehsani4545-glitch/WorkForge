"""Feature inventory read from the workbook package (zip parts), independent of openpyxl's object model.

openpyxl drops or rewrites some parts when it loads and saves a workbook, so its object model
cannot be used to decide what a file *contains*. This module counts parts and a few attributes
directly. XML is parsed with the standard library (no entity expansion or network access); part
sizes are bounded before parsing.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

from app.models.workbook_structure import BuiltInName, FeatureInventory

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
MAX_XML_BYTES = 50 * 1024 * 1024


@dataclass
class PackageFacts:
    features: FeatureInventory
    builtin_names: list[BuiltInName]
    user_names: list[tuple[str, str | None, str]]  # (name, sheet scope, value)


def _count(names: list[str], pattern: str) -> int:
    rx = re.compile(pattern)
    return sum(1 for n in names if rx.fullmatch(n))


def _read(z: zipfile.ZipFile, name: str) -> bytes | None:
    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_XML_BYTES:
        return None
    return z.read(info)


_OBJ = {
    "drawing_frames": re.compile(rb"<(?:\w+:)?graphicFrame[ >]"),      # charts, SmartArt
    "drawing_pictures": re.compile(rb"<(?:\w+:)?pic[ >]"),
    "drawing_shapes": re.compile(rb"<(?:\w+:)?sp[ >]"),                # text boxes, buttons, autoshapes
    "drawing_groups": re.compile(rb"<(?:\w+:)?grpSp[ >]"),
    "drawing_connectors": re.compile(rb"<(?:\w+:)?cxnSp[ >]"),
}


def _drawing_objects(z: zipfile.ZipFile, names: list[str]) -> dict[str, int]:
    """Anchored objects by kind across all DrawingML parts, plus legacy VML shapes (comments, form controls)."""
    out = dict.fromkeys(_OBJ, 0)
    out["vml_shapes"] = 0
    for name in names:
        if re.fullmatch(r"xl/drawings/drawing\d+\.xml", name):
            data = _read(z, name) or b""
            for k, rx in _OBJ.items():
                out[k] += len(rx.findall(data))
        elif re.fullmatch(r"xl/drawings/vmlDrawing\d+\.vml", name):
            data = _read(z, name) or b""
            out["vml_shapes"] += len(re.findall(rb"<v:shape[ >]", data))
    return out


def _nonempty_drawings(z: zipfile.ZipFile, names: list[str]) -> int:
    """Drawing parts that anchor at least one object (empty drawing shells are not content)."""
    rx = re.compile(r"xl/drawings/drawing\d+\.xml")
    n = 0
    for name in names:
        if rx.fullmatch(name):
            data = _read(z, name)
            if data is None or b"Anchor" in data:
                n += 1
    return n


def read_package(path: Path) -> PackageFacts:
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        wb_xml = _read(z, "xl/workbook.xml") or b""
        root = ET.fromstring(wb_xml) if wb_xml else None
        sheet_names: list[str] = []
        hidden = very_hidden = 0
        builtin: list[BuiltInName] = []
        user: list[tuple[str, str | None, str]] = []
        full_calc = False
        wb_protection = False
        if root is not None:
            for sh in root.findall("m:sheets/m:sheet", NS):
                sheet_names.append(sh.get("name", ""))
                state = sh.get("state", "visible")
                hidden += state == "hidden"
                very_hidden += state == "veryHidden"
            for dn in root.findall("m:definedNames/m:definedName", NS):
                name = dn.get("name", "")
                local = dn.get("localSheetId")
                scope = sheet_names[int(local)] if local is not None and local.isdigit() and int(local) < len(
                    sheet_names) else None
                value = (dn.text or "").strip()
                if name.startswith("_xlnm."):
                    builtin.append(BuiltInName(name=name[6:], sheet=scope, value=value))
                else:
                    user.append((name, scope, value))
            calc = root.find("m:calcPr", NS)
            full_calc = calc is not None and calc.get("fullCalcOnLoad") in ("1", "true")
            wb_protection = root.find("m:workbookProtection", NS) is not None

        merged = dv = cf = protection = form_controls = 0
        for n in names:
            if not re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n):
                continue
            data = _read(z, n)
            if data is None:
                continue
            text = data.decode("utf-8", errors="replace")
            m = re.search(r'<mergeCells[^>]*count="(\d+)"', text)
            merged += int(m.group(1)) if m else text.count("<mergeCell ")
            dv += len(re.findall(r"<dataValidation[ >]", text))
            cf += len(re.findall(r"<cfRule[ >]", text))
            protection += "<sheetProtection" in text
            form_controls += len(re.findall(r"<control ", text))

        vba = "xl/vbaProject.bin" in names
        features = FeatureInventory(
            sheets=len(sheet_names), hidden_sheets=hidden, very_hidden_sheets=very_hidden,
            defined_names_user=len(user), defined_names_builtin=len(builtin),
            excel_tables=_count(names, r"xl/tables/table\d+\.xml"),
            charts=_count(names, r"xl/charts/chart\d+\.xml"),
            drawings=_nonempty_drawings(z, names), **_drawing_objects(z, names),
            images=_count(names, r"xl/media/.+"),
            pivot_tables=_count(names, r"xl/pivotTables/pivotTable\d+\.xml"),
            pivot_caches=_count(names, r"xl/pivotCache/pivotCacheDefinition\d+\.xml"),
            slicers=_count(names, r"xl/slicers/slicer\d+\.xml"),
            timelines=_count(names, r"xl/timelines/timeline\d+\.xml"),
            external_links=_count(names, r"xl/externalLinks/externalLink\d+\.xml"),
            comments=_count(names, r"xl/comments\d*\.xml"),
            threaded_comments=_count(names, r"xl/threadedComments/threadedComment\d+\.xml"),
            vba_project=vba, vba_project_bytes=z.getinfo("xl/vbaProject.bin").file_size if vba else 0,
            ole_objects=_count(names, r"xl/embeddings/.+"),
            activex_controls=_count(names, r"xl/activeX/activeX\d+\.xml"),
            form_controls=form_controls + _count(names, r"xl/ctrlProps/ctrlProp\d+\.xml"),
            custom_xml_parts=_count(names, r"customXml/item\d+\.xml"),
            printer_settings=_count(names, r"xl/printerSettings/.+"),
            calc_chain="xl/calcChain.xml" in names, full_calc_on_load=full_calc,
            merged_ranges=merged, data_validations=dv, conditional_formats=cf,
            sheet_protection=protection, workbook_protection=wb_protection)
    return PackageFacts(features=features, builtin_names=builtin, user_names=user)

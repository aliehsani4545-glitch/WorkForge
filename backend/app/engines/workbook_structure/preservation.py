"""Measure which workbook features survive a standard library save.

The original is never written. openpyxl loads the original and saves to a file in a private
temporary directory, which is reopened and compared with the original at package level (zip parts,
feature counts) and at cell level (every formula text and literal value). VBA is carried as an
opaque binary part when ``keep_vba`` is set; it is never executed. The temporary file is deleted.
"""

from __future__ import annotations

import re
import tempfile
import time
import warnings
import zipfile
from pathlib import Path

import openpyxl

from app.models.workbook_structure import FeatureCheck, FeaturePreservation

from .package import read_package

# Feature inventory fields compared before/after (label, field).
_FIELDS = [
    ("Sheets", "sheets"), ("Hidden sheets", "hidden_sheets"), ("Very hidden sheets", "very_hidden_sheets"),
    ("User defined names", "defined_names_user"), ("Built-in names (print areas, filters)", "defined_names_builtin"),
    ("Structured Excel tables", "excel_tables"), ("Charts", "charts"), ("Drawings", "drawings"),
    ("Chart/SmartArt frames in drawings", "drawing_frames"), ("Pictures in drawings", "drawing_pictures"),
    ("Shapes, text boxes and buttons", "drawing_shapes"), ("Grouped shapes", "drawing_groups"),
    ("Connectors", "drawing_connectors"), ("Legacy VML shapes (comments, controls)", "vml_shapes"), ("Images", "images"),
    ("Pivot tables", "pivot_tables"), ("Pivot caches", "pivot_caches"), ("Slicers", "slicers"),
    ("Timelines", "timelines"), ("External links", "external_links"), ("Comments", "comments"),
    ("Threaded comments", "threaded_comments"), ("VBA project", "vba_project"),
    ("VBA project size (bytes)", "vba_project_bytes"), ("OLE objects", "ole_objects"),
    ("ActiveX controls", "activex_controls"), ("Form controls", "form_controls"),
    ("Custom XML parts", "custom_xml_parts"), ("Printer settings", "printer_settings"),
    ("Calculation chain", "calc_chain"), ("Recalculate on open", "full_calc_on_load"),
    ("Merged ranges", "merged_ranges"), ("Data validations", "data_validations"),
    ("Conditional format rules", "conditional_formats"), ("Sheet protection", "sheet_protection"),
    ("Workbook protection", "workbook_protection"),
]
# Parts whose loss is expected: Excel rebuilds the calculation chain; docProps is metadata.
# Parts that a save may drop or rewrite without losing content: Excel rebuilds the calculation chain;
# docProps is metadata; shared strings may be written inline (string values are verified cell by
# cell). Empty drawing shells (no anchored object) and their relationship entries are filtered out in
# _dropped(); drawing *content* is compared by object counts in the feature checks.
_REBUILT = ("xl/calcChain.xml", "docProps/", "xl/sharedStrings.xml")


def _kind(name: str) -> str:
    """Group numbered parts (chart12.xml, sheet3.xml.rels) so that renumbering is not reported as loss."""
    return re.sub(r"\d+(?=\.)", "N", name)


def _dropped(before: set[str], after: set[str], empty_before: int, empty_after: int) -> list[str]:
    """Part kinds with fewer parts after the save. Empty drawing shells are subtracted from the drawing
    count, and sheet relationship parts are adjusted by the same number (each shell is linked from one)."""
    from collections import Counter
    kb = Counter(_kind(n) for n in before if not n.startswith(_REBUILT))
    ka = Counter(_kind(n) for n in after)
    shells = max(0, empty_before - empty_after)
    for kind in ("xl/drawings/drawingN.xml", "xl/worksheets/_rels/sheetN.xml.rels"):
        if kind in kb:
            kb[kind] = max(0, kb[kind] - shells)
    out = []
    for kind in sorted(kb):
        if ka[kind] < kb[kind]:
            out.append(kind if kb[kind] == 1 and "N" not in kind else f"{kind}: {kb[kind]} -> {ka[kind]} parts")
    return out


def _empty_shells(path: Path) -> int:
    """Drawing parts that anchor nothing (a save may drop them without losing content)."""
    with zipfile.ZipFile(path) as z:
        return sum(1 for n in z.namelist() if re.fullmatch(r"xl/drawings/drawing\d+\.xml", n)
                   and b"Anchor" not in z.read(n))


def _cells(path: Path) -> tuple[dict[tuple[str, int, int], str], dict[tuple[str, int, int], object]]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(path, read_only=False, keep_vba=False, data_only=False, keep_links=True)
    formulas: dict[tuple[str, int, int], str] = {}
    values: dict[tuple[str, int, int], object] = {}
    for ws in wb.worksheets:
        for (r, c), cell in ws._cells.items():
            v = cell.value
            if v is None:
                continue
            if cell.data_type == "f":
                formulas[(ws.title, r, c)] = str(getattr(v, "text", v))
            else:
                values[(ws.title, r, c)] = v
    return formulas, values


def check_preservation(path: Path, *, keep_vba: bool | None = None) -> FeaturePreservation:
    """Save the workbook with openpyxl to a private temporary file and compare it with the original."""
    t0 = time.perf_counter()
    keep = path.suffix.lower() == ".xlsm" if keep_vba is None else keep_vba
    with tempfile.TemporaryDirectory(prefix="wf-preserve-") as tmp:
        out = Path(tmp) / ("roundtrip" + path.suffix.lower())
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            wb = openpyxl.load_workbook(path, keep_vba=keep, keep_links=True)
            wb.save(out)
            wb.close()
        result = compare_workbooks(path, out, keep_vba=keep)
    return result.model_copy(update={"seconds": round(time.perf_counter() - t0, 3)})


def compare_workbooks(original: Path, written: Path, *, keep_vba: bool,
                      exclude: set[tuple[str, int, int]] | frozenset[tuple[str, int, int]] = frozenset(),
                      intended: frozenset[str] = frozenset()) -> FeaturePreservation:
    """Compare a written workbook with its original: feature counts, package parts, and every formula and
    literal value cell by cell. ``exclude`` lists (sheet, row, column) cells that were changed on purpose and
    ``intended`` names feature checks (labels) changed on purpose; both are reported, neither counts as a loss."""
    t0 = time.perf_counter()
    before = read_package(original).features
    after = read_package(written).features
    with zipfile.ZipFile(original) as z:
        parts_before = set(z.namelist())
    with zipfile.ZipFile(written) as z:
        parts_after = set(z.namelist())
    f1, v1 = _cells(original)
    f2, v2 = _cells(written)
    for d in (f1, v1, f2, v2):
        for k in exclude:
            d.pop(k, None)
    checks: list[FeatureCheck] = []
    for label, field in _FIELDS:
        a, b = getattr(before, field), getattr(after, field)
        if not a and not b:
            status = "not_present"
        elif a == b:
            status = "preserved"
        elif not b:
            status = "lost"
        else:
            status = "changed"
        checks.append(FeatureCheck(feature=label, before=str(a), after=str(b), status=status))
    dropped = _dropped(parts_before, parts_after, _empty_shells(original), _empty_shells(written))
    f_changed = sum(1 for k, t in f1.items() if f2.get(k) != t) + sum(1 for k in f2 if k not in f1)
    empty_dropped = sum(1 for k, t in v1.items() if t == "" and k not in v2)
    v_changed = sum(1 for k, t in v1.items() if v2.get(k) != t and not (t == "" and k not in v2)) + sum(
        1 for k in v2 if k not in v1)
    bad = [c for c in checks if c.status in ("lost", "changed") and c.feature != "Calculation chain"
           and c.feature not in intended]
    safe = not bad and not dropped and f_changed == 0 and v_changed == 0 and empty_dropped == 0
    scope = f" (excluding {len(exclude)} cell(s) changed on purpose)" if exclude else ""
    if safe:
        summary = ("A save with openpyxl kept every feature WorkForge counts, every formula and every literal value"
                   f"{scope}. Counts are not fidelity: chart and shape formatting, cell styles, column widths and print "
                   "layout are not compared, and cached formula results are not kept (Excel recalculates them).")
    else:
        lost = ", ".join(c.feature for c in bad) or "no counted feature"
        summary = (f"A save with openpyxl would NOT preserve this workbook{scope}. Affected features: {lost}; "
                   f"package parts reduced: {'; '.join(dropped) or 'none'}; {f_changed} formula(s) and {v_changed} "
                   f"value(s) changed; {empty_dropped} empty-text cell(s) not written back. WorkForge never saves "
                   "over the original and must warn about these losses before writing any modified copy.")
    return FeaturePreservation(
        library=f"openpyxl {openpyxl.__version__}", keep_vba=keep_vba, checks=checks, dropped_parts=dropped[:50],
        dropped_part_count=len(dropped), formulas_compared=len(f1), formulas_changed=f_changed,
        values_compared=len(v1), values_changed=v_changed, empty_text_cells_dropped=empty_dropped,
        safe_to_save_with_library=safe, summary=summary, seconds=round(time.perf_counter() - t0, 3))

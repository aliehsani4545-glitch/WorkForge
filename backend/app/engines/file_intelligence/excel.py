"""Excel (.xlsx / .xlsm) inspection with openpyxl.

Safety and honesty
------------------
* Macros are **never executed**. openpyxl cannot run VBA; the workbook is also
  loaded with ``keep_vba=False``. Macro presence is detected by looking for a
  ``vbaProject.bin`` part in the zip container.
* Formula values are **never recalculated**. The workbook is opened twice:
  once with formulas (``data_only=False``, full mode: metadata, merged cells,
  tables, validations, formula detection) and once with Excel's cached values
  (``data_only=True``, read-only streaming). Profiles and previews use the
  cached values. Files written by tools other than Excel (e.g. openpyxl) often
  have *no* cached values; those cells are null and counted in
  ``formulas_without_cached_value``. A formula whose cached result is empty
  text is *not* missing (openpyxl also returns None for it): an XML pass
  (``cached_values.empty_text_formula_cells``) separates the two and counts it
  in ``formulas_with_empty_text_result``.

Memory trade-off
----------------
The formula workbook is loaded in full (non read-only) mode because read-only
worksheets do not expose merged cells, tables, data validations or conditional
formatting. In addition, each sheet's used range of cached values is held in
memory while that sheet is profiled. Memory is therefore roughly proportional
to the number of populated cells; sheets above ``LARGE_SHEET_CELLS`` cells get a
``large_sheet`` diagnostic.

Header heuristic (worksheet tables)
-----------------------------------
Within the first ``HEADER_SCAN_ROWS`` rows of the used range, the header row is
the first row where (a) at least one cell is a non-empty string, (b) non-empty
strings fill at least half of the used range's columns, and (c) the next row has
at least one non-empty cell. Rows above it (titles) are excluded from the
table. If no row qualifies, there is no header and columns are named after
their Excel letters (``Column A``...). Limitations: one table per sheet is
assumed; side-by-side blocks, multi-row headers and sparse header rows (<50%
filled) are not recognised. Declared Excel tables (``ws.tables``) are reported
separately and exactly.
"""

from __future__ import annotations

import warnings
import zipfile
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.utils import get_column_letter, range_boundaries
from openpyxl.utils.exceptions import InvalidFileException

from app.core.errors import ValidationFailed
from app.models.files import (
    DefinedName,
    Diagnostic,
    DiagnosticLevel,
    FileFormat,
    TableInspection,
    WorkbookMetadata,
)

from .cached_values import MISSING_DEFINITION, empty_text_formula_cells
from .jsonsafe import to_json_safe
from .profiling import CANCEL_EVERY_ROWS, ProfileResult, profile_python_rows
from .result import CancelCheck, FormatResult, Progress

HEADER_SCAN_ROWS = 20
LARGE_SHEET_CELLS = 1_000_000
MAX_LISTED_CELLS = 20


def detect_macros(path: Path) -> bool:
    """True if the zip container holds a ``vbaProject.bin`` part (never executed)."""
    with zipfile.ZipFile(path, "r") as zf:
        return any(name.lower().endswith("vbaproject.bin") for name in zf.namelist())


def _value_source(result: ProfileResult) -> str:
    if result.formula_cells == 0:
        return "literal"
    return "excel_cached" if result.literal_cells == 0 else "mixed"


def _header_names(cells: list[Any], first_col: int) -> list[str]:
    raw: list[str] = []
    for offset, v in enumerate(cells):
        text = "" if v is None else str(to_json_safe(v)).strip()
        raw.append(text or f"Column {get_column_letter(first_col + offset)}")
    out: list[str] = []
    used: set[str] = set()
    for name in raw:
        candidate, k = name, 2
        while candidate in used:
            candidate = f"{name} ({k})"
            k += 1
        used.add(candidate)
        out.append(candidate)
    return out


def find_header_row(rows: list[tuple[Any, ...]], width: int) -> int | None:
    """Return the 0-based index (into ``rows``) of the heuristic header row, or None."""
    limit = min(HEADER_SCAN_ROWS, len(rows) - 1)
    for i in range(limit):
        strings = sum(1 for v in rows[i] if isinstance(v, str) and v.strip())
        if strings and strings * 2 >= width and any(v is not None for v in rows[i + 1]):
            return i
    return None


class _SheetGrid:
    """Cached values and formula flags of a sheet's used range."""

    def __init__(self, min_row: int, min_col: int, values: list[tuple[Any, ...]],
                 flags: list[tuple[bool, ...]]) -> None:
        self.min_row, self.min_col = min_row, min_col
        self.values, self.flags = values, flags
        self.width = len(values[0]) if values else 0

    def block(self, r1: int, r2: int, c1: int, c2: int) -> tuple[list[tuple], list[tuple]]:
        """Absolute 1-based inclusive bounds; cells outside the used range are None."""
        vals: list[tuple] = []
        flgs: list[tuple] = []
        for r in range(r1, r2 + 1):
            ri = r - self.min_row
            if 0 <= ri < len(self.values):
                row_v, row_f = self.values[ri], self.flags[ri]
            else:
                row_v, row_f = (), ()
            v_out, f_out = [], []
            for c in range(c1, c2 + 1):
                ci = c - self.min_col
                inside = 0 <= ci < len(row_v)
                v_out.append(row_v[ci] if inside else None)
                f_out.append(row_f[ci] if inside else False)
            vals.append(tuple(v_out))
            flgs.append(tuple(f_out))
        return vals, flgs


def _load(path: Path, *, data_only: bool, read_only: bool, diagnostics: list[Diagnostic]):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            wb = openpyxl.load_workbook(path, data_only=data_only, read_only=read_only,
                                        keep_vba=False, keep_links=True)
        except (zipfile.BadZipFile, InvalidFileException, KeyError, OSError, ValueError) as exc:
            raise ValidationFailed(f"Not a readable Excel workbook: {exc}", code="invalid_file") from exc
    for w in caught:
        msg = str(w.message)
        if not any(d.code == "reader_warning" and d.message.endswith(msg) for d in diagnostics):
            diagnostics.append(Diagnostic(level=DiagnosticLevel.info, code="reader_warning",
                                          message=f"openpyxl: {msg}"))
    return wb


def inspect_excel(path: Path, *, preview_rows: int, cancel_check: CancelCheck,
                  progress: Progress) -> FormatResult:
    """Inspect a ``.xlsx`` / ``.xlsm`` workbook (see module docstring)."""
    fmt = FileFormat.xlsm if path.suffix.lower() == ".xlsm" else FileFormat.xlsx
    diagnostics: list[Diagnostic] = []
    try:
        has_macros = detect_macros(path)
    except zipfile.BadZipFile as exc:
        raise ValidationFailed(f"Not a readable Excel workbook: {exc}", code="invalid_file") from exc
    if has_macros:
        diagnostics.append(Diagnostic(
            level=DiagnosticLevel.warning, code="macros_present",
            message="The workbook contains VBA macros (vbaProject.bin). They were NOT executed."))
    if cancel_check is not None:
        cancel_check()

    wb_f = _load(path, data_only=False, read_only=False, diagnostics=diagnostics)
    wb_v = None
    try:
        wb_v = _load(path, data_only=True, read_only=True, diagnostics=diagnostics)
        return _inspect_loaded(path, fmt, wb_f, wb_v, has_macros, diagnostics,
                               preview_rows=preview_rows, cancel_check=cancel_check,
                               progress=progress)
    finally:
        if wb_v is not None:
            wb_v.close()
        wb_f.close()


def _inspect_loaded(path: Path, fmt: FileFormat, wb_f: Any, wb_v: Any, has_macros: bool,
                    diagnostics: list[Diagnostic], *, preview_rows: int,
                    cancel_check: CancelCheck, progress: Progress) -> FormatResult:
    tables: list[TableInspection] = []
    hidden: list[str] = []
    very_hidden: list[str] = []
    defined: list[DefinedName] = [
        DefinedName(name=name, value=str(dn.attr_text), scope=None, hidden=bool(dn.hidden))
        for name, dn in wb_f.defined_names.items()]
    formula_total = missing_total = empty_text_total = merged_total = dv_total = cf_total = 0
    missing_cells: list[str] = []
    # openpyxl returns None both for a missing cached value and for a cached empty text; the XML pass tells them
    # apart (see cached_values.MISSING_DEFINITION). None means the split could not be made.
    empty_text = empty_text_formula_cells(path, [ws.title for ws in wb_f.worksheets], cancel_check)

    for chart in wb_f.chartsheets:
        diagnostics.append(Diagnostic(
            level=DiagnosticLevel.info, code="chartsheet", location={"sheet": chart.title},
            message=f"Sheet '{chart.title}' is a chart sheet and holds no cell data."))
        if chart.sheet_state == "hidden":
            hidden.append(chart.title)
        elif chart.sheet_state == "veryHidden":
            very_hidden.append(chart.title)

    sheets = wb_f.worksheets
    for idx, ws in enumerate(sheets):
        if cancel_check is not None:
            cancel_check()
        if progress:
            progress(idx / max(len(sheets), 1), f"Reading sheet '{ws.title}'")
        state = ws.sheet_state if ws.sheet_state in ("visible", "hidden", "veryHidden") else "visible"
        if state == "hidden":
            hidden.append(ws.title)
        elif state == "veryHidden":
            very_hidden.append(ws.title)
        defined.extend(DefinedName(name=name, value=str(dn.attr_text), scope=ws.title,
                                   hidden=bool(dn.hidden)) for name, dn in ws.defined_names.items())
        merged_total += len(ws.merged_cells.ranges)
        dv_total += len(ws.data_validations.dataValidation)
        cf_total += sum(len(cf.rules) for cf in ws.conditional_formatting)

        # formula coordinates from the in-memory cell map (does not create cells)
        formula_coords = {coord for coord, cell in ws._cells.items() if cell.data_type == "f"}
        loc = {"sheet": ws.title}
        if not ws._cells:
            tables.append(TableInspection(
                table_id=f"sheet:{ws.title}", name=ws.title, kind="worksheet", detection="heuristic",
                sheet=ws.title, sheet_state=state, range=None, header_row=None, row_count=0,
                column_count=0, columns=[], duplicate_row_count=0, empty_row_count=0, preview=[],
                preview_truncated=False, value_source="literal"))
            continue

        min_row, max_row, min_col, max_col = ws.min_row, ws.max_row, ws.min_column, ws.max_column
        width = max_col - min_col + 1
        if (max_row - min_row + 1) * width > LARGE_SHEET_CELLS:
            diagnostics.append(Diagnostic(
                level=DiagnosticLevel.warning, code="large_sheet", location=loc,
                message=(f"Sheet '{ws.title}' spans {(max_row - min_row + 1) * width:,} cells; "
                         "inspection holds the used range in memory and may be slow.")))

        values: list[tuple[Any, ...]] = []
        flags: list[tuple[bool, ...]] = []
        sheet_empty_text = empty_text.get(ws.title, set()) if empty_text is not None else set()
        ws_v = wb_v[ws.title]
        for offset, row in enumerate(ws_v.iter_rows(min_row=min_row, max_row=max_row, min_col=min_col,
                                                    max_col=max_col, values_only=True)):
            if cancel_check is not None and offset % CANCEL_EVERY_ROWS == 0:
                cancel_check()
            r = min_row + offset
            row = tuple(row) + (None,) * (width - len(row)) if len(row) < width else tuple(row[:width])
            f_row = tuple((r, c) in formula_coords for c in range(min_col, max_col + 1))
            for c_off, is_f in enumerate(f_row):
                if is_f:
                    formula_total += 1
                    if row[c_off] is None and (r, min_col + c_off) in sheet_empty_text:
                        empty_text_total += 1     # a known result: empty text, not a missing value
                    elif row[c_off] is None:
                        missing_total += 1
                        if len(missing_cells) < MAX_LISTED_CELLS:
                            missing_cells.append(f"{ws.title}!{get_column_letter(min_col + c_off)}{r}")
            values.append(row)
            flags.append(f_row)
        if len(values) != max_row - min_row + 1:  # pragma: no cover - defensive alignment check
            raise ValidationFailed(f"Sheet '{ws.title}': cached-value rows misaligned with formula rows",
                                   code="invalid_file")
        grid = _SheetGrid(min_row, min_col, values, flags)

        header_idx = find_header_row(values, width)
        if header_idx is None:
            header_row = None
            names = [f"Column {get_column_letter(c)}" for c in range(min_col, max_col + 1)]
            data_v, data_f = values, flags
            first_data_row = min_row
        else:
            header_row = min_row + header_idx
            names = _header_names(list(values[header_idx]), min_col)
            data_v, data_f = values[header_idx + 1:], flags[header_idx + 1:]
            first_data_row = header_row
            if any(v is not None for row in values[:header_idx] for v in row):
                diagnostics.append(Diagnostic(
                    level=DiagnosticLevel.info, code="rows_above_header", location=loc,
                    message=(f"Sheet '{ws.title}': {header_idx} row(s) above the detected header row "
                             f"{header_row} (e.g. titles) are excluded from the table.")))
        rng = f"{get_column_letter(min_col)}{first_data_row}:{get_column_letter(max_col)}{max_row}"
        result = profile_python_rows(names, data_v, formulas=data_f, preview_rows=preview_rows,
                                     cancel_check=cancel_check, location=loc, check_numeric_text=True)
        diagnostics.extend(result.diagnostics)
        tables.append(TableInspection(
            table_id=f"sheet:{ws.title}", name=ws.title, kind="worksheet", detection="heuristic",
            sheet=ws.title, sheet_state=state, range=rng, header_row=header_row,
            row_count=result.row_count, column_count=len(names), columns=result.columns,
            duplicate_row_count=result.duplicate_row_count, empty_row_count=result.empty_row_count,
            preview=result.preview, preview_truncated=result.preview_truncated,
            value_source=_value_source(result)))

        for tbl in ws.tables.values():
            tname = str(tbl.displayName or tbl.name)
            if cancel_check is not None:
                cancel_check()
            c1, r1, c2, r2 = range_boundaries(tbl.ref)
            header_count = 1 if tbl.headerRowCount is None else int(tbl.headerRowCount)
            totals = int(tbl.totalsRowCount or 0)
            data_start = r1 + header_count
            data_end = r2 - totals
            declared = [str(c.name) for c in tbl.tableColumns] if tbl.tableColumns else []
            if len(declared) == c2 - c1 + 1:
                tnames = _header_names(declared, c1)
            elif header_count:
                tnames = _header_names(list(grid.block(r1, r1, c1, c2)[0][0]), c1)
            else:
                tnames = [f"Column {get_column_letter(c)}" for c in range(c1, c2 + 1)]
            tv, tf = grid.block(data_start, data_end, c1, c2) if data_end >= data_start else ([], [])
            tloc = {"sheet": ws.title, "table": tname}
            tres = profile_python_rows(tnames, tv, formulas=tf, preview_rows=preview_rows,
                                       cancel_check=cancel_check, location=tloc,
                                       check_numeric_text=True)
            diagnostics.extend(tres.diagnostics)
            tables.append(TableInspection(
                table_id=f"table:{ws.title}!{tname}", name=tname, kind="excel_table", detection="exact",
                sheet=ws.title, sheet_state=state, range=tbl.ref,
                header_row=r1 if header_count else None, row_count=tres.row_count,
                column_count=len(tnames), columns=tres.columns,
                duplicate_row_count=tres.duplicate_row_count, empty_row_count=tres.empty_row_count,
                preview=tres.preview, preview_truncated=tres.preview_truncated,
                value_source=_value_source(tres)))

    if hidden or very_hidden:
        diagnostics.append(Diagnostic(
            level=DiagnosticLevel.warning, code="hidden_sheets",
            location={"hidden": hidden, "very_hidden": very_hidden},
            message=(f"{len(hidden) + len(very_hidden)} sheet(s) are hidden "
                     f"(hidden: {hidden}, veryHidden: {very_hidden}); they were inspected too.")))
    if formula_total:
        diagnostics.append(Diagnostic(
            level=DiagnosticLevel.info, code="formula_values_cached",
            message=(f"{formula_total} formula cell(s): shown values are Excel's cached results from "
                     "the last save. WorkForge does NOT recalculate formulas.")))
    if missing_total:
        diagnostics.append(Diagnostic(
            level=DiagnosticLevel.warning, code="formula_values_missing",
            location={"cells": missing_cells, "listed": len(missing_cells), "total": missing_total},
            message=(f"{missing_total} formula cell(s) have no cached value (e.g. the file was "
                     "generated by a program and never saved in Excel). Their values are UNKNOWN: they appear "
                     "as missing (null) in previews and profiles, which does not mean empty or zero. "
                     "Recalculate a copy in Excel or LibreOffice to obtain them; WorkForge never "
                     "recalculates or runs macros.")))
    if empty_text_total:
        diagnostics.append(Diagnostic(
            level=DiagnosticLevel.info, code="formula_values_empty_text",
            location={"total": empty_text_total},
            message=(f"{empty_text_total} formula cell(s) have a cached result of empty text (\"\"). That is a known "
                     "value, not a missing one, so they are not counted as missing; like empty cells, they show as "
                     "empty in previews and profiles. " + MISSING_DEFINITION)))
    if formula_total and empty_text is None:
        diagnostics.append(Diagnostic(
            level=DiagnosticLevel.warning, code="empty_text_not_separated",
            message=("The workbook's cell XML could not be read, so formulas that return empty text could not be "
                     "told apart from formulas without a cached value; both are counted as missing.")))
    ext = len(getattr(wb_f, "_external_links", []) or [])
    if ext:
        diagnostics.append(Diagnostic(
            level=DiagnosticLevel.info, code="external_links",
            message=f"The workbook references {ext} external workbook(s); links were not followed."))

    props = wb_f.properties
    properties = {k: to_json_safe(getattr(props, attr, None)) for k, attr in (
        ("creator", "creator"), ("created", "created"), ("modified", "modified"),
        ("last_modified_by", "lastModifiedBy"), ("title", "title"))}
    workbook = WorkbookMetadata(
        sheet_names=list(wb_f.sheetnames), hidden_sheets=hidden, very_hidden_sheets=very_hidden,
        defined_names=defined, formula_cell_count=formula_total,
        formulas_without_cached_value=missing_total,
        formulas_with_empty_text_result=empty_text_total if empty_text is not None else None,
        has_macros=has_macros,
        external_link_count=ext, merged_cell_range_count=merged_total,
        data_validation_count=dv_total, conditional_format_count=cf_total, properties=properties)
    return FormatResult(format=fmt, tables=tables, diagnostics=diagnostics, workbook=workbook)

"""Load a workbook once (formulas + cached values) into compact per-sheet arrays.

States (see :class:`app.models.workbook_structure.CellState`) are decided per cell:
a formula whose cached value is missing is *unknown*; it is never treated as empty or zero.
The workbook is opened read-only in effect: it is never saved, and macros are not loaded.
"""

from __future__ import annotations

import datetime as dt
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import openpyxl
from openpyxl.utils import range_boundaries
from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula

from app.engines.file_intelligence.cached_values import empty_text_formula_cells

from .formulas import ParsedFormula, parse

EMPTY, LITERAL, F_CACHED, F_MISSING, F_ERROR, F_UNRESOLVED, F_UNSUPPORTED = range(7)
STATE_NAMES = ["empty", "literal", "formula_cached", "formula_missing_cache", "formula_error",
               "formula_unresolved", "formula_unsupported"]
T_NONE, T_TEXT, T_NUMBER, T_DATE, T_BOOL, T_ERROR = range(6)
TYPE_NAMES = ["empty", "text", "number", "date", "bool", "error"]
EXCEL_ERRORS = frozenset({"#REF!", "#NAME?", "#DIV/0!", "#VALUE!", "#N/A", "#NUM!", "#NULL!", "#SPILL!", "#CALC!"})

CancelCheck = Callable[[], None] | None


@dataclass
class FormulaCell:
    sheet: int
    row: int
    col: int
    text: str
    parsed: ParsedFormula
    family: int = -1


@dataclass
class SheetData:
    index: int
    name: str
    state: str
    r0: int                      # first row of the used range (1-based)
    c0: int
    rows: int
    cols: int
    states: np.ndarray           # int8 [rows, cols]
    types: np.ndarray            # int8 value type of literal or cached value
    text_len: np.ndarray         # int16 length of literal text
    covered: np.ndarray          # bool: inside a merged range (any cell)
    dv: np.ndarray               # bool: covered by a data validation
    merged: list[tuple[int, int, int, int]] = field(default_factory=list)  # (r1, c1, r2, c2)
    cf_ranges: list[tuple[int, int, int, int]] = field(default_factory=list)
    tables: list[tuple[str, tuple[int, int, int, int]]] = field(default_factory=list)
    texts: dict[tuple[int, int], str] = field(default_factory=dict)  # literal text by (row, col)
    values: dict[tuple[int, int], object] = field(default_factory=dict)  # literal/cached values (small)
    formulas: list[int] = field(default_factory=list)  # indexes into Workbook.formulas
    chart_count: int = 0
    dv_count: int = 0
    cf_count: int = 0
    freeze: str | None = None
    autofilter: str | None = None
    print_area: str | None = None
    ws: object = None            # openpyxl worksheet (styles are read lazily)

    def used_range(self) -> str | None:
        if self.rows == 0:
            return None
        from openpyxl.utils import get_column_letter as L
        return f"{L(self.c0)}{self.r0}:{L(self.c0 + self.cols - 1)}{self.r0 + self.rows - 1}"


@dataclass
class WorkbookData:
    sheets: list[SheetData]
    formulas: list[FormulaCell]
    sheet_pos: dict[str, int]
    empty_text_formulas: int | None = None   # formulas whose cached result is empty text; None: not determined


def _vtype(v: object) -> int:
    if v is None:
        return T_NONE
    if isinstance(v, bool):
        return T_BOOL
    if isinstance(v, (int, float)):
        return T_NUMBER
    if isinstance(v, (dt.datetime, dt.date, dt.time, dt.timedelta)):
        return T_DATE
    if isinstance(v, str):
        return T_ERROR if v in EXCEL_ERRORS else T_TEXT
    return T_TEXT


def _clip(bounds: tuple[int, int, int, int], sd: SheetData) -> tuple[int, int, int, int] | None:
    c1, r1, c2, r2 = bounds
    a, b = max(r1, sd.r0) - sd.r0, max(c1, sd.c0) - sd.c0
    c, d = min(r2, sd.r0 + sd.rows - 1) - sd.r0, min(c2, sd.c0 + sd.cols - 1) - sd.c0
    if a > c or b > d:
        return None
    return a, b, c, d


def load(path: Path, cancel_check: CancelCheck = None,
         progress: Callable[[float, str], None] | None = None) -> WorkbookData:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb_f = openpyxl.load_workbook(path, read_only=False, keep_vba=False, data_only=False, keep_links=True)
        wb_v = openpyxl.load_workbook(path, read_only=True, keep_vba=False, data_only=True, keep_links=True)
    lookup = {name.upper(): name for name in wb_f.sheetnames}
    # openpyxl returns None for a cached empty text too; it is a known value, not a missing one
    empty_text = empty_text_formula_cells(path, list(wb_f.sheetnames), cancel_check)
    empty_text_seen = 0
    sheets: list[SheetData] = []
    formulas: list[FormulaCell] = []
    worksheets = wb_f.worksheets
    for si, ws in enumerate(worksheets):
        if cancel_check is not None:
            cancel_check()
        if progress is not None:
            progress(si / max(1, len(worksheets)), f"Reading sheet '{ws.title}'")
        coords = [k for k, c in ws._cells.items() if c.value is not None]
        merged = [(r.min_row, r.min_col, r.max_row, r.max_col) for r in ws.merged_cells.ranges]
        if coords:
            r0 = min(min(r for r, _ in coords), min((m[0] for m in merged), default=10**9))
            c0 = min(min(c for _, c in coords), min((m[1] for m in merged), default=10**9))
            r1 = max(max(r for r, _ in coords), max((m[2] for m in merged), default=0))
            c1 = max(max(c for _, c in coords), max((m[3] for m in merged), default=0))
        else:
            r0 = c0 = 1
            r1 = c1 = 0
        rows, cols = max(0, r1 - r0 + 1), max(0, c1 - c0 + 1)
        state = ws.sheet_state if ws.sheet_state in ("visible", "hidden", "veryHidden") else "visible"
        sd = SheetData(index=si, name=ws.title, state=state, r0=r0, c0=c0, rows=rows, cols=cols,
                       states=np.zeros((rows, cols), np.int8), types=np.zeros((rows, cols), np.int8),
                       text_len=np.zeros((rows, cols), np.int16), covered=np.zeros((rows, cols), bool),
                       dv=np.zeros((rows, cols), bool), merged=merged, ws=ws)
        sd.freeze = ws.freeze_panes
        sd.autofilter = ws.auto_filter.ref if ws.auto_filter and ws.auto_filter.ref else None
        pa = ws.print_area
        sd.print_area = (pa if isinstance(pa, str) else ",".join(pa)) if pa else None
        sd.chart_count = len(getattr(ws, "_charts", []) or [])
        sd.dv_count = len(ws.data_validations.dataValidation)
        sd.cf_count = sum(len(cf.rules) for cf in ws.conditional_formatting)
        for cf in ws.conditional_formatting:
            for rng in str(cf.sqref).split():
                try:
                    sd.cf_ranges.append(range_boundaries(rng))
                except ValueError:
                    pass
        for name, tbl in ws.tables.items():
            # openpyxl's TableList.items() yields (name, ref) pairs; a loaded Table object is also accepted
            ref = tbl if isinstance(tbl, str) else tbl.ref
            sd.tables.append((str(name), range_boundaries(ref)))
        if rows:
            for m in merged:
                cl = _clip((m[1], m[0], m[3], m[2]), sd)
                if cl:
                    sd.covered[cl[0]:cl[2] + 1, cl[1]:cl[3] + 1] = True
            for dv in ws.data_validations.dataValidation:
                for rng in str(dv.sqref).split():
                    try:
                        cl = _clip(range_boundaries(rng), sd)
                    except ValueError:
                        cl = None
                    if cl:
                        sd.dv[cl[0]:cl[2] + 1, cl[1]:cl[3] + 1] = True
            cached: dict[tuple[int, int], object] = {}
            ws_v = wb_v[ws.title]
            for row in ws_v.iter_rows(min_row=r0, max_row=r1, min_col=c0, max_col=c1):
                for c in row:
                    v = getattr(c, "value", None)
                    if v is not None:
                        cached[(c.row, c.column)] = v
            for rc in (empty_text or {}).get(ws.title, ()):
                if rc not in cached:
                    cached[rc] = ""
                    empty_text_seen += 1
            ii: list[int] = []
            jj: list[int] = []
            st_l: list[int] = []
            ty_l: list[int] = []
            tl_i: list[int] = []
            tl_j: list[int] = []
            tl_v: list[int] = []
            cells_map = ws._cells
            values = sd.values
            for (r, c) in coords:
                cell = cells_map[(r, c)]
                v = cell.value
                i, j = r - r0, c - c0
                ii.append(i)
                jj.append(j)
                if isinstance(v, (ArrayFormula, DataTableFormula)):
                    st_l.append(F_UNSUPPORTED)
                    ty_l.append(T_NONE)
                    continue
                if cell.data_type == "f" or (isinstance(v, str) and v.startswith("=") and len(v) > 1):
                    text = str(v)
                    p = parse(text, r, c, lookup, details=False)
                    cv = cached.get((r, c))
                    if p.unresolved_sheets:
                        st = F_UNRESOLVED
                    elif cv is None:
                        st = F_MISSING
                    elif isinstance(cv, str) and cv in EXCEL_ERRORS:
                        st = F_ERROR
                    else:
                        st = F_CACHED
                    st_l.append(st)
                    ty_l.append(_vtype(cv))
                    sd.formulas.append(len(formulas))
                    formulas.append(FormulaCell(si, r, c, text, p))
                    if cv is not None and len(values) < 200_000:
                        values[(r, c)] = cv
                else:
                    st_l.append(LITERAL)
                    t = _vtype(v)
                    ty_l.append(t)
                    if t == T_TEXT:
                        s = str(v)
                        tl_i.append(i)
                        tl_j.append(j)
                        tl_v.append(min(len(s), 32_000))
                        sd.texts[(r, c)] = s[:200]
                    if len(values) < 200_000:
                        values[(r, c)] = v
            if ii:
                sd.states[ii, jj] = st_l
                sd.types[ii, jj] = ty_l
            if tl_i:
                sd.text_len[tl_i, tl_j] = tl_v
        sheets.append(sd)
    wb_v.close()
    return WorkbookData(sheets=sheets, formulas=formulas, sheet_pos={s.name: s.index for s in sheets},
                        empty_text_formulas=empty_text_seen if empty_text is not None else None)

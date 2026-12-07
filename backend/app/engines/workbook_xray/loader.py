"""Safe workbook loading and extraction of formula cells / workbook facts.

The workbook is opened with ``keep_vba=False`` and ``data_only=False`` (formula
text), never saved, and macros are never executed (openpyxl cannot run VBA).
"""

from __future__ import annotations

import warnings
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl
from openpyxl.utils import range_boundaries
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet.formula import ArrayFormula

from app.core.errors import ValidationFailed

from .graph import TableInfo, WorkbookModel
from .references import NameContext

SUPPORTED_EXTENSIONS = frozenset({".xlsx", ".xlsm"})
CANCEL_EVERY_CELLS = 5_000
LITERAL_NAME_TYPES = frozenset({"NUMBER", "TEXT", "LOGICAL", "ERROR"})


@dataclass
class RawFormula:
    sheet: str
    row: int
    col: int
    text: str
    is_array: bool = False


@dataclass
class DefinedNameInfo:
    name: str
    value: str
    scope: str | None              # None = workbook scope, else sheet title
    destinations: list[tuple[str, str]] | None   # None if not a static range
    error: str | None = None       # 'ref_error' / 'missing_sheet'


@dataclass
class SheetInfo:
    name: str
    state: str
    dimensions: str | None
    constant_cells: int


@dataclass
class LoadedWorkbook:
    sheets: list[SheetInfo]
    formulas: list[RawFormula]
    names: list[DefinedNameInfo]
    ctx: NameContext
    model: WorkbookModel
    data_table_cells: list[str] = field(default_factory=list)
    # sheet -> (row, col) -> (value kind, text <= 100 chars) for non-empty, non-formula cells
    constants: dict[str, dict[tuple[int, int], tuple[str, str]]] = field(default_factory=dict)


def value_kind(value: object) -> str:
    """number / zero / text / empty_text / bool / error / date for a literal cell value."""
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "zero" if value == 0 else "number"
    if isinstance(value, str):
        if value == "":
            return "empty_text"
        if value.upper() in ("#REF!", "#NAME?", "#DIV/0!", "#VALUE!", "#N/A", "#NUM!", "#NULL!", "#SPILL!", "#CALC!"):
            return "error"
        return "text"
    return "date" if hasattr(value, "isoformat") else "text"


def check_path(path: Path) -> Path:
    path = Path(path)
    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise ValidationFailed(f"Unsupported format '{path.suffix or path.name}'. Workbook X-Ray supports "
                               f".xlsx and .xlsm.", code="unsupported_format")
    if not path.is_file():
        raise ValidationFailed(f"File not found: {path.name}", code="file_not_found")
    return path


def _open(path: Path) -> openpyxl.Workbook:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return openpyxl.load_workbook(path, read_only=False, keep_vba=False, data_only=False, keep_links=True)
    except (InvalidFileException, zipfile.BadZipFile, KeyError, OSError, ValueError, TypeError) as exc:
        raise ValidationFailed(f"Not a readable Excel workbook: {exc}", code="invalid_file") from exc


def _destinations(dn) -> list[tuple[str, str]] | None:
    try:
        dests = list(dn.destinations)
    except Exception:
        return None
    return dests or None


def load(path: Path, cancel_check: Callable[[], None] | None = None) -> LoadedWorkbook:
    wb = _open(path)
    try:
        return _extract(wb, cancel_check)
    finally:
        try:
            wb.close()
        except Exception:
            pass


def _extract(wb: openpyxl.Workbook, cancel_check: Callable[[], None] | None) -> LoadedWorkbook:
    ctx = NameContext()
    model = WorkbookModel()
    for ws in wb.worksheets:
        ctx.sheets[ws.title.lower()] = ws.title
        model.sheets[ws.title.lower()] = ws.title
        model.sheet_order.append(ws.title)

    names: list[DefinedNameInfo] = []

    def add_name(dn, scope: str | None) -> None:
        value = dn.attr_text or ""
        dests = _destinations(dn)
        error = None
        if "#REF!" in value.upper():
            error, dests = "ref_error", None
        elif dests:
            for sheet, _coord in dests:
                if not sheet.startswith("[") and sheet.lower() not in model.sheets:
                    error = "missing_sheet"
                    break
        names.append(DefinedNameInfo(dn.name, value, scope, dests, error))
        key = dn.name.lower()
        upper = value.upper()
        static: list[tuple[str, str]] | None
        if error is not None:
            static = []                       # broken; reported via named_ranges
        elif "OFFSET(" in upper or "INDIRECT(" in upper:
            static = None
        elif dests:
            static = dests
        elif dn.type in LITERAL_NAME_TYPES:
            static = []                       # constant: no precedents
        else:
            static = None                     # formula / name-of-name: not resolvable statically
        if scope is None:
            ctx.workbook_names.add(key)
            model.workbook_names[key] = static
        else:
            ctx.sheet_names.setdefault(scope.lower(), set()).add(key)
            model.sheet_names.setdefault(scope.lower(), {})[key] = static

    for name, dn in sorted(wb.defined_names.items(), key=lambda kv: kv[0].lower()):
        add_name(dn, None)
    for ws in wb.worksheets:
        for name, dn in sorted(ws.defined_names.items(), key=lambda kv: kv[0].lower()):
            add_name(dn, ws.title)

    sheets: list[SheetInfo] = []
    formulas: list[RawFormula] = []
    data_tables: list[str] = []
    constants_by_sheet: dict[str, dict[tuple[int, int], tuple[str, str]]] = {}
    for ws in wb.worksheets:
        consts: dict[tuple[int, int], tuple[str, str]] = {}
        constants_by_sheet[ws.title] = consts
        for table in ws.tables.values():  # TableList.items() yields (name, ref) strings
            tname = table.displayName or table.name
            try:
                c1, r1, c2, r2 = range_boundaries(table.ref)
            except (ValueError, TypeError):
                continue
            cols = [tc.name for tc in (table.tableColumns or [])]
            header = 1 if table.headerRowCount is None else int(table.headerRowCount)
            totals = int(table.totalsRowCount or 0)
            model.tables[tname.lower()] = TableInfo(tname, ws.title, c1, r1, c2, r2, cols, header, totals)
            ctx.tables.add(tname.lower())

        constants = 0
        count = 0
        for (row, col), cell in sorted(ws._cells.items()):
            count += 1
            if cancel_check is not None and count % CANCEL_EVERY_CELLS == 0:
                cancel_check()
            value = cell.value
            if value is None:
                continue
            if isinstance(value, ArrayFormula):
                text = value.text or ""
                if not text.startswith("="):
                    text = "=" + text
                formulas.append(RawFormula(ws.title, row, col, text, is_array=True))
            elif isinstance(value, str) and cell.data_type == "f" and value.startswith("="):
                formulas.append(RawFormula(ws.title, row, col, value))
            elif cell.data_type == "f":
                data_tables.append(f"{ws.title}!{cell.coordinate}")   # DataTableFormula etc.
            else:
                constants += 1
                consts[(row, col)] = (value_kind(value), str(value)[:100])
        dims = ws.dimensions if ws._cells else None
        sheets.append(SheetInfo(ws.title, ws.sheet_state, dims, constants))
    return LoadedWorkbook(sheets, formulas, names, ctx, model, data_tables, constants_by_sheet)

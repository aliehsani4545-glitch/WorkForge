"""Cell-level comparison of two workbooks: cached values and formulas per sheet and cell.

Read-only and static:

* Each workbook is opened twice with openpyxl in read-only mode (``keep_vba=False``): once for the stored
  formulas, once for the cached values (``data_only=True``). Macros are never executed and nothing is
  recalculated; the files are never written.
* A formula cell without a cached value has an **unknown** value (``value_known=False``). It is never read
  as 0 or as empty; such cells are counted as "unknown" and are not listed as value changes.
* Formulas are detected from the cell type (``data_type == 'f'``, or an array formula object), never from
  a leading ``=`` (a text value can start with ``=``).
* Values are equal only when they have the same type and value (``True`` and ``1`` differ; ``1`` and ``1.0``
  are the same number). Numbers are compared exactly as stored.
* Caps: at most ``max_cells_per_sheet`` non-empty cells are read per sheet and workbook (the sheet is then
  marked truncated and its later cells are not compared) and at most ``max_listed_changes`` changed cells
  are listed (all are counted). Every truncation is stated in the diagnostics.
* A sheet that exists on one side only is compared against an empty sheet (its cells are added/removed).
"""

from __future__ import annotations

import datetime as dt
import warnings
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException

from app.core.errors import ValidationFailed
from app.engines.file_intelligence.cached_values import empty_text_formula_cells
from app.engines.file_intelligence.hashing import sha256_file
from app.engines.workbook_xray.loader import check_path
from app.models.comparison import (CellChange, CellSnapshot, MovedRow, RowAlignment, SheetCellSummary,
                                   WorkbookCellComparison, WorkbookSideStats)
from app.models.files import Diagnostic, DiagnosticLevel

ERROR_VALUES = {"#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A", "#GETTING_DATA", "#SPILL!",
                "#CALC!", "#FIELD!", "#BLOCKED!", "#CONNECT!", "#UNKNOWN!", "#BUSY!", "#PYTHON!"}
MAX_TEXT = 500
CHECK_EVERY = 2000

Cells = dict[tuple[int, int], Any]


def _open(path: Path, data_only: bool) -> Any:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return openpyxl.load_workbook(path, read_only=True, data_only=data_only, keep_vba=False, keep_links=True)
    except (InvalidFileException, zipfile.BadZipFile, KeyError, OSError, ValueError, TypeError) as exc:
        raise ValidationFailed(f"Could not read workbook {path.name}: {type(exc).__name__}",
                               code="workbook_unreadable") from exc


def _read(path: Path, data_only: bool, cap: int, cancel: Callable[[], None] | None
          ) -> tuple[list[str], dict[str, Cells], dict[str, bool]]:
    """Sheet order, non-empty cells per worksheet ((row, col) -> (value, data_type)) and truncation flags."""
    wb = _open(path, data_only)
    try:
        order: list[str] = []
        sheets: dict[str, Cells] = {}
        truncated: dict[str, bool] = {}
        for ws in wb.worksheets:
            if not hasattr(ws, "iter_rows"):
                continue
            order.append(ws.title)
            cells: Cells = {}
            trunc = False
            try:
                ws.reset_dimensions()  # a stale <dimension> element must not hide cells
            except AttributeError:
                pass
            n = 0
            for row in ws.iter_rows(min_row=1, min_col=1):
                for cell in row:
                    v = getattr(cell, "value", None)
                    r, c = getattr(cell, "row", None), getattr(cell, "column", None)
                    if v is None or r is None or c is None:
                        continue
                    if len(cells) >= cap:
                        trunc = True
                        break
                    cells[(r, c)] = (v, getattr(cell, "data_type", None))
                    n += 1
                    if cancel and n % CHECK_EVERY == 0:
                        cancel()
                if trunc:
                    break
            sheets[ws.title] = cells
            truncated[ws.title] = trunc
        # Chartsheets have no cells; they are listed so a missing chartsheet is not silent.
        return order, sheets, truncated
    finally:
        wb.close()


def _add_empty_text(path: Path, formulas: dict[str, Cells], values: dict[str, Cells],
                    cancel: Callable[[], None] | None) -> None:
    """Formula cells whose cached result is empty text get the value "" (openpyxl reads them as None, which would
    make them look unknown). See cached_values.MISSING_DEFINITION."""
    empty = empty_text_formula_cells(path, list(formulas), cancel)
    for sheet, cells in (empty or {}).items():
        f_cells, v_cells = formulas.get(sheet, {}), values.setdefault(sheet, {})
        for rc in cells:
            if rc in f_cells and rc not in v_cells:
                v_cells[rc] = ("", "s")


def _formula_text(entry: Any) -> str | None:
    if entry is None:
        return None
    v, dtype = entry
    text = getattr(v, "text", None)  # ArrayFormula / DataTableFormula objects
    if text is not None:
        return str(text) if str(text).startswith("=") else f"={text}"
    if dtype == "f" and isinstance(v, str):
        return v
    return None


def _clip(text: str) -> str:
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT - 1] + "…"


def _value(entry: Any) -> tuple[Any, str]:
    """(comparable value, value type) of a cached value."""
    if entry is None:
        return None, "empty"
    v, dtype = entry
    if dtype == "e" or (isinstance(v, str) and v in ERROR_VALUES and dtype != "s"):
        return str(v), "error"
    if isinstance(v, bool):
        return v, "bool"
    if isinstance(v, (int, float)):
        return v, "number"
    if isinstance(v, (dt.datetime, dt.date, dt.time, dt.timedelta)):
        return v, "date"
    return str(v), "text"


def _as_text(v: Any, vtype: str) -> str | None:
    if v is None:
        return None
    if vtype == "number" and isinstance(v, float):
        return repr(v)
    if vtype == "date" and hasattr(v, "isoformat"):
        return v.isoformat()
    if vtype == "bool":
        return "TRUE" if v else "FALSE"
    return _clip(str(v))


def _snapshot(formula_entry: Any, value_entry: Any) -> tuple[CellSnapshot, Any, str]:
    formula = _formula_text(formula_entry)
    v, vtype = _value(value_entry)
    if formula is not None and value_entry is None:
        return CellSnapshot(value=None, value_type="unknown", value_known=False, formula=_clip(formula)), None, "unknown"
    if formula is None and formula_entry is not None and value_entry is None:
        # A constant seen in the formula view but not in the value view: read it from the formula view.
        v, vtype = _value(formula_entry)
    return (CellSnapshot(value=_as_text(v, vtype), value_type=vtype, value_known=True,  # type: ignore[arg-type]
                         formula=_clip(formula) if formula else None), v, vtype)


def _stats(f: dict[str, Cells], v: dict[str, Cells], ft: dict[str, bool], vt: dict[str, bool]) -> WorkbookSideStats:
    non_empty = formulas = no_cache = errors = 0
    for name, cells in f.items():
        values = v.get(name, {})
        for key, entry in cells.items():
            non_empty += 1
            if _formula_text(entry) is not None:
                formulas += 1
                if key not in values:
                    no_cache += 1
            if _value(values.get(key))[1] == "error":
                errors += 1
    return WorkbookSideStats(sheets=len(f), non_empty_cells=non_empty, formula_cells=formulas,
                             formulas_without_cached_value=no_cache, error_values=errors,
                             truncated_sheets=sum(1 for s in f if ft.get(s) or vt.get(s)))


MAX_ALIGN_ROWS = 20_000
MAX_LISTED_ROWS = 500


def _row_signatures(f: Cells, v: Cells) -> dict[int, tuple[Any, ...]]:
    """Per row: (column, value type, value text) of every non-empty cell, from the cached values; a formula
    without a cached value contributes its formula text (references in it may shift with the row)."""
    rows: dict[int, list[tuple[Any, ...]]] = {}
    for key in sorted(set(f) | set(v)):
        snap, _val, vtype = _snapshot(f.get(key), v.get(key))
        if vtype == "empty" and snap.formula is None:
            continue
        item = (key[1], "f", snap.formula) if not snap.value_known else (key[1], vtype, snap.value)
        rows.setdefault(key[0], []).append(item)
    return {r: tuple(items) for r, items in rows.items()}


def align_rows(lf: Cells, lv: Cells, rf: Cells, rv: Cells) -> RowAlignment:
    """Deterministic content alignment (difflib's longest matching blocks, no junk heuristic)."""
    from difflib import SequenceMatcher
    ls, rs = _row_signatures(lf, lv), _row_signatures(rf, rv)
    if len(ls) > MAX_ALIGN_ROWS or len(rs) > MAX_ALIGN_ROWS:
        return RowAlignment(computed=False, reason=f"More than {MAX_ALIGN_ROWS} non-empty rows on one side.")
    lrows, rrows = sorted(ls), sorted(rs)
    a, b = [ls[r] for r in lrows], [rs[r] for r in rrows]
    sm = SequenceMatcher(None, a, b, autojunk=False)
    inserted: list[int] = []
    deleted: list[int] = []
    shifted = cells_shifted = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for i, j in zip(range(i1, i2), range(j1, j2)):
                if lrows[i] != rrows[j]:
                    shifted += 1
                    cells_shifted += len(a[i])
        elif tag == "insert":
            inserted += rrows[j1:j2]
        elif tag == "delete":
            deleted += lrows[i1:i2]
        # "replace": rows changed in place; the cell comparison lists them
    if not inserted and not deleted:
        return RowAlignment(computed=True, shifted_rows=shifted, cells_explained_by_shift=cells_shifted)
    lcount: dict[tuple[Any, ...], int] = {}
    rcount: dict[tuple[Any, ...], int] = {}
    for s in a:
        lcount[s] = lcount.get(s, 0) + 1
    for s in b:
        rcount[s] = rcount.get(s, 0) + 1
    r_at = {rs[r]: r for r in inserted}
    moved: list[MovedRow] = []
    ambiguous = 0
    for lr in list(deleted):
        sig = ls[lr]
        if sig in r_at:
            if lcount[sig] == 1 and rcount[sig] == 1 and len(sig) >= 2:
                moved.append(MovedRow(left_row=lr, right_row=r_at[sig]))
                deleted.remove(lr)
                inserted.remove(r_at[sig])
            else:
                ambiguous += 1
    return RowAlignment(computed=True, inserted_rows=inserted[:MAX_LISTED_ROWS], deleted_rows=deleted[:MAX_LISTED_ROWS],
                        moved_rows=moved[:MAX_LISTED_ROWS], shifted_rows=shifted,
                        cells_explained_by_shift=cells_shifted, ambiguous_rows=ambiguous)


def compare_workbook_cells(left: Path, right: Path, *, max_cells_per_sheet: int = 200_000,
                           max_listed_changes: int = 5_000,
                           cancel_check: Callable[[], None] | None = None) -> WorkbookCellComparison:
    left, right = check_path(Path(left)), check_path(Path(right))
    lsha, rsha = sha256_file(left, cancel_check), sha256_file(right, cancel_check)
    l_order, l_f, l_ft = _read(left, False, max_cells_per_sheet, cancel_check)
    _, l_v, l_vt = _read(left, True, max_cells_per_sheet, cancel_check)
    r_order, r_f, r_ft = _read(right, False, max_cells_per_sheet, cancel_check)
    _, r_v, r_vt = _read(right, True, max_cells_per_sheet, cancel_check)
    _add_empty_text(left, l_f, l_v, cancel_check)
    _add_empty_text(right, r_f, r_v, cancel_check)

    order = list(l_order) + [s for s in r_order if s not in set(l_order)]
    sheets: list[SheetCellSummary] = []
    changes: list[CellChange] = []
    total = 0
    unknown_total = 0
    for name in order:
        lf, lv, rf, rv = l_f.get(name, {}), l_v.get(name, {}), r_f.get(name, {}), r_v.get(name, {})
        keys = sorted(set(lf) | set(lv) | set(rf) | set(rv))
        cnt = {"values_changed": 0, "formulas_changed": 0, "added": 0, "removed": 0, "type_changed": 0, "unknown": 0}
        for i, key in enumerate(keys):
            if cancel_check and i % CHECK_EVERY == 0:
                cancel_check()
            ls, lval, ltype = _snapshot(lf.get(key), lv.get(key))
            rs, rval, rtype = _snapshot(rf.get(key), rv.get(key))
            l_empty = ltype == "empty" and ls.formula is None
            r_empty = rtype == "empty" and rs.formula is None
            change: str | None = None
            if l_empty and r_empty:
                continue
            if l_empty:
                change = "added"
            elif r_empty:
                change = "removed"
            else:
                formula_changed = ls.formula != rs.formula
                if not ls.value_known or not rs.value_known:
                    if formula_changed:
                        change = "formula_changed"
                    else:
                        cnt["unknown"] += 1
                        continue
                    cnt["unknown"] += 1
                elif ltype != rtype:
                    change = "type_changed"
                else:
                    value_changed = lval != rval
                    if formula_changed and value_changed:
                        change = "formula_and_value_changed"
                    elif formula_changed:
                        change = "formula_changed"
                    elif value_changed:
                        change = "value_changed"
            if change is None:
                continue
            if change == "added":
                cnt["added"] += 1
            elif change == "removed":
                cnt["removed"] += 1
            elif change == "type_changed":
                cnt["type_changed"] += 1
            else:
                if change in ("formula_changed", "formula_and_value_changed"):
                    cnt["formulas_changed"] += 1
                if change in ("value_changed", "formula_and_value_changed"):
                    cnt["values_changed"] += 1
            total += 1
            if len(changes) < max_listed_changes:
                diff = (float(rval) - float(lval)) if (ltype == rtype == "number" and ls.value_known and rs.value_known
                                                     and change in ("value_changed", "formula_and_value_changed")) else None
                changes.append(CellChange(sheet=name, cell=f"{get_column_letter(key[1])}{key[0]}", change=change,  # type: ignore[arg-type]
                                          left=ls, right=rs, numeric_diff=diff))
        unknown_total += cnt["unknown"]
        both = name in l_f and name in r_f
        sheets.append(SheetCellSummary(sheet=name, in_left=name in l_f, in_right=name in r_f, cells_compared=len(keys),
                                       left_truncated=l_ft.get(name, False) or l_vt.get(name, False),
                                       right_truncated=r_ft.get(name, False) or r_vt.get(name, False),
                                       row_alignment=align_rows(lf, lv, rf, rv) if both and any(cnt.values()) else None,
                                       **cnt))

    diags = [Diagnostic(level=DiagnosticLevel.info, code="static_cached_values",
                        message="Cached values and stored formulas were read without recalculation; macros were not "
                                "executed and the files were not modified.")]
    if unknown_total:
        diags.append(Diagnostic(level=DiagnosticLevel.warning, code="unknown_cached_values",
                                message=f"{unknown_total} formula cell(s) have no cached value on at least one side; "
                                        f"their values are unknown and were not compared (never treated as 0)."))
    trunc_sheets = [s.sheet for s in sheets if s.left_truncated or s.right_truncated]
    if trunc_sheets:
        diags.append(Diagnostic(level=DiagnosticLevel.warning, code="sheet_truncated",
                                message=f"Only the first {max_cells_per_sheet} non-empty cells were read on "
                                        f"{len(trunc_sheets)} sheet(s) ({', '.join(trunc_sheets[:10])}); later cells "
                                        f"were not compared."))
    if total > max_listed_changes:
        diags.append(Diagnostic(level=DiagnosticLevel.warning, code="changes_truncated",
                                message=f"{total} changed cells found; only the first {max_listed_changes} are listed."))
    return WorkbookCellComparison(left_file=left.name, right_file=right.name, left_sha256=lsha, right_sha256=rsha,
                                  left_stats=_stats(l_f, l_v, l_ft, l_vt), right_stats=_stats(r_f, r_v, r_ft, r_vt),
                                  sheets=sheets, changes=changes, changes_total=total,
                                  changes_truncated=total > max_listed_changes, max_cells_per_sheet=max_cells_per_sheet,
                                  diagnostics=diags)

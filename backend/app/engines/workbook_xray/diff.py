"""Formula diff between two workbooks, compared per (sheet, cell).

A change is reported when the stored formula text differs. ``pattern_changed``
is True when the normalised (relative R1C1) forms differ, i.e. the change is
not merely cosmetic (case / whitespace / ``_xlfn.`` prefix). Because both
sides are compared at the *same* cell, a reference that moved (e.g. ``=B4`` ->
``=B5`` in one cell) is a pattern change; rows/columns inserted before a block
show up as added/removed/changed cells, not as moves (no move detection).
Added and removed formulas always have ``pattern_changed=True``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from app.engines.file_intelligence.hashing import sha256_file
from app.models.files import Diagnostic, DiagnosticLevel
from app.models.xray import FormulaChange, WorkbookFormulaDiff

from .formula import parse_formula
from .loader import LoadedWorkbook, check_path, load
from .patterns import addr


def _formula_map(wb: LoadedWorkbook) -> dict[tuple[str, int, int], tuple[str, str]]:
    out: dict[tuple[str, int, int], tuple[str, str]] = {}
    for rf in wb.formulas:
        pf = parse_formula(rf.text, rf.sheet, rf.row, rf.col, wb.ctx)
        out[(rf.sheet, rf.row, rf.col)] = (rf.text, pf.normalized)
    return out


def diff_workbook_formulas(left: Path, right: Path, *, max_changes: int = 10_000,
                           cancel_check: Callable[[], None] | None = None) -> WorkbookFormulaDiff:
    left, right = check_path(Path(left)), check_path(Path(right))
    lsha, rsha = sha256_file(left, cancel_check), sha256_file(right, cancel_check)
    lwb, rwb = load(left, cancel_check), load(right, cancel_check)
    lmap, rmap = _formula_map(lwb), _formula_map(rwb)
    lsheets, rsheets = lwb.model.sheet_order, rwb.model.sheet_order
    order = {s: i for i, s in enumerate(lsheets)}
    for s in rsheets:
        order.setdefault(s, len(order))

    added = removed = changed = 0
    changes: list[FormulaChange] = []
    for key in sorted(set(lmap) | set(rmap), key=lambda k: (order[k[0]], k[1], k[2])):
        lv, rv = lmap.get(key), rmap.get(key)
        if lv is not None and rv is not None:
            if lv[0] == rv[0]:
                continue
            changed += 1
            pattern = lv[1] != rv[1]
        elif lv is None:
            added += 1
            pattern = True
        else:
            removed += 1
            pattern = True
        if len(changes) < max_changes:
            changes.append(FormulaChange(sheet=key[0], cell=addr(key[1], key[2]),
                                         left=lv[0] if lv else None, right=rv[0] if rv else None,
                                         pattern_changed=pattern))
    total = added + removed + changed
    diagnostics = [Diagnostic(level=DiagnosticLevel.info, code="static_analysis_only",
                              message="Formula text was compared statically per cell; formulas were not evaluated.")]
    if total > max_changes:
        diagnostics.append(Diagnostic(level=DiagnosticLevel.warning, code="changes_truncated",
                                      message=f"{total} formula changes found; only the first {max_changes} are "
                                              f"listed."))
    return WorkbookFormulaDiff(
        left_file=left.name, right_file=right.name, left_sha256=lsha, right_sha256=rsha,
        sheets_added=[s for s in rsheets if s not in set(lsheets)],
        sheets_removed=[s for s in lsheets if s not in set(rsheets)],
        formulas_added=added, formulas_removed=removed, formulas_changed=changed,
        changes=changes, changes_truncated=total > max_changes, diagnostics=diagnostics)

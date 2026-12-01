"""Which workbook formulas depend on the imported person block, and what a person change means for them.

The person block is taken from the import's grid geometry: the person lines (rows when people are
rows, columns when days are rows) across the label line and the day span. Every formula of the
workbook is parsed with WorkForge's own formula parser (the one the structure analysis uses); each
reference into the block is classified:

* ``range_ends_at_last_person``: a range over two or more person lines whose last line is the last
  person line. A person appended after that line is outside the range unless it is extended.
* ``range_extends_past_block``: such a range that continues past the last person line.
* ``partial_block``: a range over two or more person lines that stops before the last one (for
  example a team subtotal).
* ``whole_lines``: whole-column (people as rows) or whole-row references; they include new lines.
* ``per_person_family``: one relative formula form whose members each read one person line, for
  several person lines (a per-person copy or calculation). A new person has no member until the
  formulas are copied; a removed person's members keep reading the old line.
* ``specific_person``: formulas reading one particular person line.

Only what is measured is stated. What Excel would do when a row or column is *inserted* inside a
range is not claimed. References through INDIRECT/OFFSET, through defined names, or from macros are
not traced; they are counted and reported as such.
"""

from __future__ import annotations

import re
import time
import warnings
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import openpyxl
from openpyxl.utils import get_column_letter as L
from openpyxl.utils import range_boundaries

from app.engines.workbook_structure.formulas import parse
from app.models.schedule_impact import FormulaDependent, WorkbookImpact
from app.models.schedule_import import ImportProvenance
from app.models.scheduling import AbsenceChange, AddEmployeeChange, RemoveEmployeeChange, ScenarioChange

_COUNTS = re.compile(r"\b(COUNT|COUNTA|COUNTIF|COUNTIFS|COUNTBLANK|ROWS|COLUMNS)\s*\(", re.I)
_DYNAMIC = re.compile(r"\b(INDIRECT|OFFSET)\s*\(", re.I)
EXAMPLE_LIMIT = 300

KIND_TEXT = {
    "range_ends_at_last_person": "Ranges over the person block that end at the last person line: a person added "
                                 "after that line is not included unless the range is extended",
    "range_extends_past_block": "Ranges over the person block that continue past the last person line: a person "
                                "added inside that span is included",
    "partial_block": "Ranges over some person lines that stop before the last one (for example subtotals of a "
                     "group): check whether a new person belongs to the group",
    "whole_lines": "Whole-column or whole-row references: new person lines are included automatically",
    "per_person_family": "One formula form repeated for each person line: a new person has no such formulas until "
                         "they are copied; a removed person's formulas keep reading the old line",
    "specific_person": "Formulas that read one particular person line",
    "indirect": "Formulas that read the formulas above, so the same change reaches them through those cells",
}
MAX_LEVELS = 3


@dataclass
class _Group:
    cells: int = 0
    families: set[str] = field(default_factory=set)
    lines: set[int] = field(default_factory=set)
    example: tuple[str, str] | None = None
    counts: bool = False


def _formulas(path: Path, cancel_check=None):
    """Yield (sheet, row, col, text) for every formula. Read-only; macros are never loaded."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(path, read_only=True, data_only=False, keep_vba=False, keep_links=True)
    try:
        names: dict[str, tuple[str, int, int, int, int]] = {}
        try:
            for name, dn in wb.defined_names.items():
                for title, coord in dn.destinations:
                    try:
                        c1, r1, c2, r2 = range_boundaries(coord.replace("$", ""))
                    except (ValueError, TypeError):
                        continue
                    if None not in (c1, r1, c2, r2):
                        names[name] = (title, r1, c1, r2, c2)
        except Exception:  # noqa: BLE001 - names are optional evidence
            pass
        yield ("__names__", 0, 0, names)
        for ws in wb.worksheets:
            if cancel_check is not None:
                cancel_check()
            for row in ws.iter_rows():
                for c in row:
                    v = getattr(c, "value", None)
                    if v is None:
                        continue
                    if isinstance(v, str):
                        if v.startswith("="):
                            yield (ws.title, c.row, c.column, v)
                    elif type(v).__name__ in ("ArrayFormula", "DataTableFormula"):
                        text = getattr(v, "text", None)
                        if isinstance(text, str):
                            yield (ws.title, c.row, c.column, text if text.startswith("=") else "=" + text)
    finally:
        wb.close()


def analyse_workbook(path: Path, source: ImportProvenance, changes: list[ScenarioChange], *,
                     cancel_check=None, progress=None) -> WorkbookImpact:
    t0 = time.perf_counter()
    g = source.geometry
    base = WorkbookImpact(status="analysed", file_id=source.file_id, file_name=source.file_name,
                          sha256=source.sha256, sheet=source.sheet, layout=source.layout)
    assert g is not None
    rows_are_people = source.layout == "people_rows"
    lines = sorted(set(g.employee_index.values())) or sorted(set(g.person_indexes))
    excluded_lines = len(set(g.person_indexes) - set(lines))
    first, last = lines[0], lines[-1]
    line_set = set(lines)
    cross_lo = min(g.axis_first, g.label_index) if g.label_index else g.axis_first
    cross_hi = g.axis_last
    if rows_are_people:
        block = f"{L(cross_lo)}{first}:{L(cross_hi)}{last}"
    else:
        block = f"{L(first)}{cross_lo}:{L(last)}{cross_hi}"
    removed = {c.employee_id: g.employee_index[c.employee_id] for c in changes
               if isinstance(c, RemoveEmployeeChange) and c.employee_id in g.employee_index}
    absent_lines = {g.employee_index[c.employee_id] for c in changes
                    if isinstance(c, AbsenceChange) and c.employee_id in g.employee_index}
    removed_lines = set(removed.values())

    groups: dict[tuple[str, str], _Group] = defaultdict(_Group)
    single: dict[tuple[str, str], _Group] = defaultdict(_Group)  # (sheet, family) -> one-line readers
    scanned = dynamic = 0
    reads_removed = 0
    names: dict[str, tuple[str, int, int, int, int]] = {}
    name_hits: dict[str, int] = defaultdict(int)
    grid_upper = source.sheet.upper()
    lookup: dict[str, str] = {}
    pending: list[tuple[str, int, int, str]] = []

    gen = _formulas(path, cancel_check)
    _tag, _r, _c, names = next(gen)  # type: ignore[assignment]
    block_names = {n: v for n, v in names.items() if v[0].upper() == grid_upper and _hits_block(
        v[1], v[2], v[3], v[4], rows_are_people, first, last, cross_lo, cross_hi)}
    name_res = {n: re.compile(r"(?<![\w.])" + re.escape(n) + r"(?![\w(])", re.I) for n in block_names}
    for item in gen:
        pending.append(item)  # type: ignore[arg-type]
    sheets = {s for s, *_ in pending} | {source.sheet}
    lookup = {s.upper(): s for s in sheets}
    # sheet names that hold no formula are still valid reference targets
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wbn = openpyxl.load_workbook(path, read_only=True, keep_vba=False)
        try:
            lookup.update({s.upper(): s for s in wbn.sheetnames})
        finally:
            wbn.close()
    total = len(pending)
    parsed_all: list[tuple[str, int, int, str, list]] = []
    direct: dict[str, set[tuple[int, int]]] = defaultdict(set)
    for n, (sheet, row, col, text) in enumerate(pending):
        if cancel_check is not None and n % 20000 == 0:
            cancel_check()
            if progress is not None:
                progress(0.3 + 0.6 * n / max(1, total), "Classifying formulas that read the person block")
        scanned += 1
        for nm, rx in name_res.items():
            if rx.search(text):
                name_hits[nm] += 1
        if _DYNAMIC.search(text):
            dynamic += 1
        parsed = parse(text, row, col, lookup, details=False)
        parsed_all.append((sheet, row, col, parsed.normalized[:500], parsed.refs))
        kinds: dict[str, set[int]] = {}
        one_line: set[int] = set()
        for ref in parsed.refs:
            target = ref.sheet if ref.sheet is not None else sheet
            if target.upper() != grid_upper:
                continue
            if rows_are_people:
                l1, l2, x1, x2 = ref.r1, ref.r2, ref.c1, ref.c2
                whole = ref.whole == "column"
            else:
                l1, l2, x1, x2 = ref.c1, ref.c2, ref.r1, ref.r2
                whole = ref.whole == "row"
            if x2 < cross_lo or x1 > cross_hi or l2 < first or l1 > last:
                continue
            covered = {ln for ln in lines if l1 <= ln <= l2} if (l2 - l1) < 100000 else set(lines)
            if not covered:
                continue
            if whole:
                kinds.setdefault("whole_lines", set()).update(covered)
            elif len(covered) >= 2:
                k = ("range_ends_at_last_person" if l2 == last else
                     "range_extends_past_block" if l2 > last else "partial_block")
                kinds.setdefault(k, set()).update(covered)
            else:
                one_line |= covered
        if not kinds and not one_line:
            continue
        direct[sheet].add((row, col))
        cell = f"{sheet}!{L(col)}{row}"
        counts = bool(_COUNTS.search(text))
        fam = parsed.normalized[:500]
        for k, covered in kinds.items():
            gr = groups[(sheet, k)]
            gr.cells += 1
            gr.families.add(fam)
            gr.lines |= covered
            gr.counts |= counts
            if gr.example is None:
                gr.example = (cell, text[:EXAMPLE_LIMIT])
        if one_line:
            gr = single[(sheet, fam)]
            gr.cells += 1
            gr.lines |= one_line
            gr.counts |= counts
            if gr.example is None:
                gr.example = (cell, text[:EXAMPLE_LIMIT])
            if one_line & removed_lines:
                reads_removed += 1

    # one-line readers: a family reading several person lines is a per-person family
    for (sheet, fam), gr in single.items():
        k = "per_person_family" if len(gr.lines) >= 2 else "specific_person"
        tgt = groups[(sheet, k)]
        tgt.cells += gr.cells
        tgt.families.add(fam)
        tgt.lines |= gr.lines
        tgt.counts |= gr.counts
        if tgt.example is None:
            tgt.example = gr.example

    indirect, more_levels = _indirect(parsed_all, direct, pending)
    deps: list[FormulaDependent] = []
    order = list(KIND_TEXT)
    for (sheet, k), gr in sorted(groups.items(), key=lambda kv: (order.index(kv[0][1]), -kv[1].cells, kv[0][0])):
        affects = ["add_employee", "remove_employee"] if k != "specific_person" else ["remove_employee"]
        if absent_lines & gr.lines:
            affects.append("absence")
        expl = KIND_TEXT[k]
        if k == "per_person_family":
            expl += f" ({len(gr.lines)} of {len(lines)} person lines have members)"
        ex_cell, ex_text = gr.example or ("", "")
        deps.append(FormulaDependent(kind=k, sheet=sheet, formula_cells=gr.cells, families=len(gr.families),  # type: ignore[arg-type]
                                     person_lines_read=len(gr.lines), example_cell=ex_cell, example_formula=ex_text,
                                     counts_people=gr.counts, affects=affects, explanation=expl))  # type: ignore[arg-type]
    for (level, sheet), gr in sorted(indirect.items(), key=lambda kv: (kv[0][0], -kv[1].cells, kv[0][1])):
        ex_cell, ex_text = gr.example or ("", "")
        deps.append(FormulaDependent(kind="indirect", sheet=sheet, formula_cells=gr.cells, families=len(gr.families),
                                     person_lines_read=0, example_cell=ex_cell, example_formula=ex_text,
                                     level=level, affects=["add_employee", "remove_employee"],
                                     explanation=KIND_TEXT["indirect"] + f" (level {level})"))

    notes: list[str] = []
    if excluded_lines:
        notes.append(f"{excluded_lines} line(s) of the grid were not imported as people; ranges are classified by the "
                     "imported person lines only.")
    if more_levels:
        notes.append(f"Indirect dependents are followed for {MAX_LEVELS} levels; further levels are not listed.")
    if any(isinstance(c, AddEmployeeChange) for c in changes):
        notes.append(f"An added person is assumed to get a new line after the last person line ({_line_name(rows_are_people, last)}). "
                     "Inserting the person inside the block instead changes which ranges include them; WorkForge does "
                     "not simulate Excel's insert behaviour.")
    if removed:
        notes.append(f"{reads_removed} formula cell(s) read a removed person's line on their own (ranges that "
                     "include the line are listed separately).")
    for nm, n in sorted(name_hits.items()):
        title, r1, c1, r2, c2 = block_names[nm]
        end = r2 if rows_are_people else c2
        notes.append(f"{n} formula cell(s) use the defined name '{nm}', which points into the person block "
                     f"({L(c1)}{r1}:{L(c2)}{r2})" + (" and ends at the last person line" if end == last else "")
                     + ". References through names are not classified above.")
    if dynamic:
        notes.append(f"{dynamic} formula cell(s) use INDIRECT or OFFSET; where they point cannot be determined "
                     "without evaluating them, so they are not classified.")
    if path.suffix.lower() in (".xlsm", ".xlsb"):
        notes.append("The workbook contains a macro project. Macros are never run or analysed; what they read or "
                     "write is unknown.")
    if not deps:
        notes.append("No formula reads the person block directly.")
    return base.model_copy(update={
        "person_block": block, "person_lines": len(lines), "last_person_line": last, "formulas_scanned": scanned,
        "dependents": deps, "removed_lines": removed, "reads_of_removed_lines": reads_removed,
        "seconds": round(time.perf_counter() - t0, 2), "notes": notes})


def _indirect(parsed_all, direct: dict[str, set[tuple[int, int]]], pending
              ) -> tuple[dict[tuple[int, str], _Group], bool]:
    """Formulas reading cells of the previous level's formulas: levels 2 .. MAX_LEVELS. Returns the groups and
    whether a further level exists (not listed)."""
    out: dict[tuple[int, str], _Group] = {}
    seen = {(s, r, c) for s, cells in direct.items() for r, c in cells}
    frontier = {s: set(cells) for s, cells in direct.items() if cells}
    for level in range(2, MAX_LEVELS + 2):
        if not frontier:
            break
        grids: dict[str, tuple[int, int, np.ndarray]] = {}
        for s, cells in frontier.items():
            r0 = min(r for r, _ in cells)
            c0 = min(c for _, c in cells)
            r1 = max(r for r, _ in cells)
            c1 = max(c for _, c in cells)
            a = np.zeros((r1 - r0 + 2, c1 - c0 + 2), np.int32)
            for r, c in cells:
                a[r - r0 + 1, c - c0 + 1] = 1
            grids[s.upper()] = (r0, c0, a.cumsum(0).cumsum(1))
        new: dict[str, set[tuple[int, int]]] = defaultdict(set)
        for i, (sheet, row, col, norm, refs) in enumerate(parsed_all):
            if (sheet, row, col) in seen:
                continue
            for ref in refs:
                tgt = (ref.sheet or sheet).upper()
                g = grids.get(tgt)
                if g is None:
                    continue
                r0, c0, p = g
                h, w = p.shape[0] - 1, p.shape[1] - 1
                a1, b1 = max(ref.r1 - r0, 0), max(ref.c1 - c0, 0)
                a2, b2 = min(ref.r2 - r0, h - 1), min(ref.c2 - c0, w - 1)
                if a1 > a2 or b1 > b2:
                    continue
                if p[a2 + 1, b2 + 1] - p[a1, b2 + 1] - p[a2 + 1, b1] + p[a1, b1] > 0:
                    new[sheet].add((row, col))
                    if level > MAX_LEVELS:
                        return out, True
                    gr = out.setdefault((level, sheet), _Group())
                    gr.cells += 1
                    gr.families.add(norm)
                    if gr.example is None:
                        gr.example = (f"{sheet}!{L(col)}{row}", pending[i][3][:EXAMPLE_LIMIT])
                    break
        for s, cells in new.items():
            seen.update((s, r, c) for r, c in cells)
        frontier = dict(new)
    return out, False


def _line_name(rows_are_people: bool, line: int) -> str:
    return f"row {line}" if rows_are_people else f"column {L(line)}"


def _hits_block(r1: int, c1: int, r2: int, c2: int, rows_are_people: bool, first: int, last: int,
                cross_lo: int, cross_hi: int) -> bool:
    l1, l2, x1, x2 = (r1, r2, c1, c2) if rows_are_people else (c1, c2, r1, r2)
    return not (x2 < cross_lo or x1 > cross_hi or l2 < first or l1 > last)

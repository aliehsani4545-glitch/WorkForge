"""Engine 03 - Workbook X-Ray: static formula analysis of .xlsx / .xlsm files.

Formulas are analysed as *text*; nothing is evaluated and macros are never
executed. ``max_formulas`` limits only the ``formulas`` list in the result:
groups, inconsistencies, graph, counts and broken references always cover every
formula cell of the workbook.
"""

from __future__ import annotations

import time
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path

from openpyxl.utils import coordinate_to_tuple, get_column_letter

from app.core.errors import ValidationFailed
from app.engines.file_intelligence.hashing import sha256_file
from app.models.files import Diagnostic, DiagnosticLevel
from app.models.xray import (
    BrokenReference,
    ExcelTableDef,
    FormulaCell,
    FormulaPatternComparison,
    NamedRangeCheck,
    SheetEdge,
    SheetSummary,
    WorkbookXRay,
)

from .formula import ParsedFormula, parse_formula
from .graph import MAX_EXPANDED_CELLS, DependencyGraphBuilder, resolve
from .loader import check_path, load
from .patterns import SheetCells, addr, compare_cell, compute_groups, compute_inconsistencies
from .references import NAME_RE, ParsedRef

ENGINE_VERSION = "1.0"
CancelCheck = Callable[[], None] | None
Progress = Callable[[float | None, str | None], None] | None
MAX_LISTED = 20
CANCEL_EVERY = 2_000


def _diag(level: DiagnosticLevel, code: str, message: str, location: dict | None = None) -> Diagnostic:
    return Diagnostic(level=level, code=code, message=message, location=location)


def _listing(items: list[str]) -> str:
    shown = ", ".join(items[:MAX_LISTED])
    return shown + (f" (and {len(items) - MAX_LISTED} more)" if len(items) > MAX_LISTED else "")


def analyze_workbook(path: Path, *, max_formulas: int = 100_000, max_cycles: int = 100,
                     range_expansion_limit: int = 10_000, min_neighbors: int = 2,
                     cancel_check: CancelCheck = None, progress: Progress = None) -> WorkbookXRay:
    """Statically analyse every formula in the workbook at ``path`` (never modified)."""
    started = time.perf_counter()
    path = check_path(Path(path))
    if max_formulas < 0 or max_cycles < 0 or range_expansion_limit < 1 or min_neighbors < 1:
        raise ValidationFailed("max_formulas/max_cycles must be >= 0, range_expansion_limit and min_neighbors "
                               ">= 1", code="invalid_argument")

    def report(fraction: float, message: str) -> None:
        if progress is not None:
            progress(fraction, message)

    report(0.0, "Hashing file")
    digest = sha256_file(path, cancel_check)
    report(0.05, "Loading workbook")
    wb = load(path, cancel_check)
    model, ctx = wb.model, wb.ctx
    states = {s.name: s.state for s in wb.sheets}
    diagnostics: list[Diagnostic] = [_diag(
        DiagnosticLevel.info, "static_analysis_only",
        "Formulas were analysed statically as text. They were not evaluated and no macros were executed; "
        "dependencies created at run time (INDIRECT, OFFSET, macros) are not visible.")]

    # ---------------------------------------------------------------- parse
    report(0.3, "Parsing formulas")
    parsed: list[tuple[str, int, int, ParsedFormula]] = []
    cells_by_sheet: dict[str, SheetCells] = defaultdict(dict)
    parse_errors: list[str] = []
    for i, rf in enumerate(wb.formulas):
        if cancel_check is not None and i % CANCEL_EVERY == 0:
            cancel_check()
        pf = parse_formula(rf.text, rf.sheet, rf.row, rf.col, ctx)
        parsed.append((rf.sheet, rf.row, rf.col, pf))
        cells_by_sheet[rf.sheet][(rf.row, rf.col)] = (pf.normalized, rf.text)
        if pf.parse_error:
            parse_errors.append(f"{rf.sheet}!{addr(rf.row, rf.col)}")

    # ---------------------------------------------------------------- patterns
    report(0.5, "Comparing formula patterns")
    groups, inconsistencies = [], []
    for sheet in model.sheet_order:
        cells = cells_by_sheet.get(sheet)
        if not cells:
            continue
        groups.extend(compute_groups(sheet, cells, cancel_check))
        inconsistencies.extend(compute_inconsistencies(sheet, cells, min_neighbors, cancel_check))

    # ---------------------------------------------------------------- references + graph
    report(0.65, "Building dependency graph")
    formula_index: dict[str, dict[int, list[int]]] = defaultdict(lambda: defaultdict(list))
    for sheet, row, col, _pf in parsed:  # parsed is ordered by sheet, row, col -> rows sorted
        formula_index[sheet][col].append(row)
    builder = DependencyGraphBuilder(formula_index, range_expansion_limit, cancel_check)

    broken: list[BrokenReference] = []
    edges: Counter[tuple[str, str, bool]] = Counter()
    outgoing: Counter[str] = Counter()
    incoming: Counter[str] = Counter()
    name_refs: Counter[tuple[str | None, str]] = Counter()
    function_usage: Counter[str] = Counter()
    hidden_refs: dict[str, list[str]] = defaultdict(list)
    dynamic_cells: list[str] = []
    external_cells: list[str] = []
    array_cells = [f"{rf.sheet}!{addr(rf.row, rf.col)}" for rf in wb.formulas if rf.is_array]
    volatile = 0
    formula_cells: list[FormulaCell] = []
    extra_reasons: list[str] = []
    workbook_name_keys = set(model.workbook_names)

    for i, (sheet, row, col, pf) in enumerate(parsed):
        if cancel_check is not None and i % CANCEL_EVERY == 0:
            cancel_check()
        cell = addr(row, col)
        node = f"{sheet}!{cell}"
        builder.add_formula(node)
        function_usage.update(pf.functions)
        volatile += pf.is_volatile
        if pf.has_dynamic_reference:
            dynamic_cells.append(node)
        if pf.parse_error:
            extra_reasons.append("formulas that could not be tokenised")
        cell_names: set[tuple[str | None, str]] = set()
        has_external = False
        hidden_here: set[str] = set()

        def brk(reason: str, detail: str) -> None:
            broken.append(BrokenReference(sheet=sheet, cell=cell, formula=pf.formula, reason=reason,  # type: ignore[arg-type]
                                          detail=detail))

        for ref in pf.refs:
            areas, unresolved = resolve(ref, sheet, row, col, model)
            if unresolved:
                extra_reasons.append(unresolved)
            _check_ref(ref, sheet, pf, model, ctx, brk)
            if ref.kind == "external":
                has_external = True
            if ref.kind == "named":
                key = (ref.target or ref.raw).lower()
                tsheet = model.canonical(ref.sheet) if ref.sheet else None
                scope_sheet = tsheet or sheet
                if key in model.sheet_names.get(scope_sheet.lower(), {}):
                    cell_names.add((scope_sheet, key))
                elif key in workbook_name_keys:
                    cell_names.add((None, key))
            for area in areas:
                builder.add_area(node, area)
                if area.external:
                    edges[(sheet, area.sheet, True)] += 1
                    outgoing[sheet] += 1
                elif area.sheet != sheet:
                    edges[(sheet, area.sheet, False)] += 1
                    outgoing[sheet] += 1
                    incoming[area.sheet] += 1
                if not area.external and states.get(area.sheet, "visible") != "visible" and area.sheet != sheet:
                    hidden_here.add(area.sheet)
        name_refs.update(cell_names)
        for h in sorted(hidden_here):
            hidden_refs[h].append(node)
        if has_external:
            external_cells.append(node)
        if len(formula_cells) < max_formulas:
            formula_cells.append(FormulaCell(
                sheet=sheet, cell=cell, row=row, column=col, formula=pf.formula, normalized=pf.normalized,
                references=[r.model() for r in pf.refs], functions=pf.functions, is_volatile=pf.is_volatile,
                has_dynamic_reference=pf.has_dynamic_reference, has_error_literal=pf.has_error_literal))

    if dynamic_cells:
        extra_reasons.append("dynamic references (INDIRECT/OFFSET) cannot be resolved statically")
    report(0.85, "Detecting cycles")
    cycles, cycles_truncated = builder.cycles(max_cycles)
    graph_summary = builder.summary(extra_reasons)

    # ---------------------------------------------------------------- names
    named_ranges = [NamedRangeCheck(
        name=n.name, value=n.value, scope=n.scope, valid=n.error is None, reason=n.error,
        referenced_by_count=name_refs.get((n.scope, n.name.lower()), 0)) for n in wb.names]

    # ---------------------------------------------------------------- summaries
    per_sheet_formulas = Counter(s for s, _r, _c, _p in parsed)
    sheets = [SheetSummary(name=s.name, state=s.state, dimensions=s.dimensions,  # type: ignore[arg-type]
                           formula_count=per_sheet_formulas.get(s.name, 0), constant_cell_count=s.constant_cells,
                           outgoing_reference_count=outgoing.get(s.name, 0),
                           incoming_reference_count=incoming.get(s.name, 0)) for s in wb.sheets]
    order = {s: i for i, s in enumerate(model.sheet_order)}
    sheet_edges = [SheetEdge(source_sheet=src, target_sheet=tgt, reference_count=n, external=ext)
                   for (src, tgt, ext), n in sorted(edges.items(),
                                                     key=lambda kv: (order.get(kv[0][0], 0), kv[0][2],
                                                                     order.get(kv[0][1], 0), kv[0][1]))]

    # ---------------------------------------------------------------- diagnostics
    if dynamic_cells:
        diagnostics.append(_diag(DiagnosticLevel.warning, "dynamic_references",
                                 f"{len(dynamic_cells)} formula cell(s) use INDIRECT or OFFSET, whose targets cannot "
                                 f"be resolved statically; the dependency graph is incomplete for them: "
                                 f"{_listing(dynamic_cells)}.", {"cells": dynamic_cells[:MAX_LISTED]}))
    if external_cells:
        diagnostics.append(_diag(DiagnosticLevel.info, "external_links",
                                 f"{len(external_cells)} formula cell(s) reference other workbooks; those values "
                                 f"cannot be verified from this file: {_listing(external_cells)}.",
                                 {"cells": external_cells[:MAX_LISTED]}))
    for hidden, nodes in hidden_refs.items():
        diagnostics.append(_diag(DiagnosticLevel.warning, "hidden_sheet_referenced",
                                 f"{len(nodes)} formula cell(s) reference the {states[hidden]} sheet '{hidden}' "
                                 f"(directly or through a defined name): {_listing(nodes)}.",
                                 {"sheet": hidden, "cells": nodes[:MAX_LISTED]}))
    if cycles:
        diagnostics.append(_diag(DiagnosticLevel.warning, "circular_references",
                                 f"{len(cycles)}{'+' if cycles_truncated else ''} circular reference group(s) found "
                                 f"in the static dependency graph.",
                                 {"cycles": [c.cells[:MAX_LISTED] for c in cycles[:MAX_LISTED]]}))
    if len(parsed) > max_formulas:
        diagnostics.append(_diag(DiagnosticLevel.warning, "formulas_truncated",
                                 f"The workbook has {len(parsed)} formula cells; only the first {max_formulas} are "
                                 f"listed. Groups, inconsistencies, graph and counts cover all formulas."))
    if builder.range_nodes:
        diagnostics.append(_diag(DiagnosticLevel.info, "large_ranges_not_expanded",
                                 f"{len(builder.range_nodes)} range(s) were kept as single graph nodes instead of "
                                 f"being expanded into cells (limit {range_expansion_limit} cells per range, "
                                 f"{MAX_EXPANDED_CELLS} expanded cells per workbook).",
                                 {"ranges": sorted(builder.range_nodes)[:MAX_LISTED]}))
    if array_cells:
        diagnostics.append(_diag(DiagnosticLevel.info, "array_formulas",
                                 f"{len(array_cells)} array formula(s) found; analysed by their formula text: "
                                 f"{_listing(array_cells)}.", {"cells": array_cells[:MAX_LISTED]}))
    if parse_errors:
        diagnostics.append(_diag(DiagnosticLevel.warning, "formula_parse_error",
                                 f"{len(parse_errors)} formula(s) could not be tokenised and were compared as plain "
                                 f"text without reference extraction: {_listing(parse_errors)}.",
                                 {"cells": parse_errors[:MAX_LISTED]}))
    if wb.data_table_cells:
        diagnostics.append(_diag(DiagnosticLevel.info, "data_table_formulas",
                                 f"{len(wb.data_table_cells)} what-if data-table cell(s) were not analysed: "
                                 f"{_listing(wb.data_table_cells)}.", {"cells": wb.data_table_cells[:MAX_LISTED]}))

    report(1.0, "Done")
    return WorkbookXRay(
        file_name=path.name, sha256=digest, sheets=sheets, formula_count=len(parsed), formulas=formula_cells,
        formulas_truncated=len(parsed) > max_formulas, groups=groups, inconsistencies=inconsistencies,
        sheet_edges=sheet_edges, dependency_graph=graph_summary, cycles=cycles, cycles_truncated=cycles_truncated,
        broken_references=broken, named_ranges=named_ranges, volatile_cell_count=volatile,
        dynamic_reference_cells=dynamic_cells, function_usage=dict(sorted(function_usage.items())),
        diagnostics=diagnostics, elapsed_ms=round((time.perf_counter() - started) * 1000, 3),
        engine_version=ENGINE_VERSION,
        excel_tables=[ExcelTableDef(name=t.name, sheet=t.sheet,
                                    ref=f"{get_column_letter(t.min_col)}{t.min_row}:{get_column_letter(t.max_col)}{t.max_row}",
                                    columns=list(t.columns), header_rows=t.header_rows, totals_rows=t.totals_rows)
                      for t in sorted(model.tables.values(), key=lambda t: t.name.lower())])


def _check_ref(ref: ParsedRef, sheet: str, pf: ParsedFormula, model, ctx, brk) -> None:
    if ref.kind == "error":
        brk("ref_error", f"Reference '{ref.raw}' is #REF! (its target was deleted)")
        return
    if ref.kind == "external":
        brk("external_reference", f"'{ref.raw}' points to external workbook '{ref.external_workbook}'")
        return
    if ref.sheet is not None and model.sheet_span(ref.sheet) is None:
        brk("missing_sheet", f"'{ref.raw}' refers to sheet '{ref.sheet}', which does not exist in this workbook")
        return
    if ref.out_of_bounds:
        brk("out_of_bounds", f"'{ref.raw}' lies outside Excel's grid (max row 1048576, max column XFD)")
        return
    if ref.kind == "named":
        name = ref.target or ref.raw
        if pf.defines_local_names:
            return  # LET/LAMBDA parameters look like names; not checked
        if NAME_RE.match(name) and not ctx.is_defined_name(name, sheet, model.canonical(ref.sheet)
                                                            if ref.sheet else None):
            brk("undefined_name", f"Name '{name}' is not defined in this workbook")
        return
    if ref.kind == "structured":
        tname = (ref.target or ref.raw).partition("[")[0]
        if tname and tname.lower() not in model.tables:
            brk("undefined_name", f"Table '{tname}' is not defined in this workbook")


def compare_formula_pattern(path_or_xray: Path | str | WorkbookXRay, sheet: str, cell: str, *,
                            min_neighbors: int = 2) -> FormulaPatternComparison:
    """Compare the formula at ``sheet!cell`` with the contiguous formula cells in its column and row."""
    if isinstance(path_or_xray, WorkbookXRay):
        xray = path_or_xray
    else:
        xray = analyze_workbook(Path(path_or_xray), max_formulas=10**12, min_neighbors=min_neighbors)
    try:
        row, col = coordinate_to_tuple(cell.replace("$", "").upper())
    except (ValueError, TypeError) as exc:
        raise ValidationFailed(f"Invalid cell address '{cell}'", code="invalid_argument") from exc
    titles = {s.name.lower(): s.name for s in xray.sheets}
    title = titles.get(sheet.lower())
    if title is None:
        raise ValidationFailed(f"Sheet '{sheet}' does not exist in the workbook", code="sheet_not_found")
    cells: SheetCells = {(f.row, f.column): (f.normalized, f.formula) for f in xray.formulas if f.sheet == title}
    if xray.formulas_truncated and (row, col) not in cells:
        raise ValidationFailed(f"{title}!{addr(row, col)} is not in the X-Ray's (truncated) formula list; rerun "
                               f"the analysis with a larger max_formulas or pass the file path.",
                               code="formulas_truncated")
    return compare_cell(title, cells, row, col, min_neighbors)

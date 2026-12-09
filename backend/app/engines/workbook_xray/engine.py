"""Engine 03 - Workbook X-Ray: static formula analysis of .xlsx / .xlsm files.

Formulas are analysed as *text*; nothing is evaluated and macros are never
executed. ``max_formulas`` limits only the ``formulas`` list in the result:
groups, inconsistencies, graph, counts and broken references always cover every
formula cell of the workbook.
"""

from __future__ import annotations

import time
import zipfile
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path

from openpyxl.utils import coordinate_to_tuple, get_column_letter

from app.core.errors import ValidationFailed
from app.engines.file_intelligence.hashing import sha256_file
from app.models.files import Diagnostic, DiagnosticLevel
from app.models.xray import (
    AnomalySummary,
    BrokenReference,
    GraphCoverage,
    ValueStateReport,
    XRayAnalysisInfo,
    ExcelTableDef,
    FormulaCell,
    FormulaPatternComparison,
    NamedRangeCheck,
    SheetEdge,
    SheetSummary,
    WorkbookXRay,
)

from .anomalies import CLASS_ORDER, MAX_RUN_BREAK_SCAN, classify, run_breaks
from .architecture import build_architecture
from app.engines.file_intelligence.cached_values import read_cached_states
from .formula import ParsedFormula, parse_formula
from .graph import MAX_EXPANDED_CELLS, DependencyGraphBuilder, resolve
from .index import FLAG_DYNAMIC, FLAG_PARSE_ERROR, FLAG_UNRESOLVED, IndexBuilder, parse_target
from .loader import check_path, load
from .patterns import SheetCells, addr, compare_cell, compute_groups, compute_inconsistencies
from .references import NAME_RE, ParsedRef

ENGINE_VERSION = "2.0"
FAST_RANGE_LIMIT = 1_000
FAST_MAX_EXPANDED = 100_000
FAST_MAX_LISTED = 10_000
MAX_LISTED_MISSING = 200
MAX_LISTED_DEPENDS = 5_000
CancelCheck = Callable[[], None] | None
Progress = Callable[[float | None, str | None], None] | None
MAX_LISTED = 20
CANCEL_EVERY = 2_000


def _diag(level: DiagnosticLevel, code: str, message: str, location: dict | None = None) -> Diagnostic:
    return Diagnostic(level=level, code=code, message=message, location=location)


def _occupied_lookup(sheet: str, by_upper: list[tuple[str, str]], cells_by_sheet: dict[str, SheetCells],
                     constants: dict) -> Callable[[str, int, int], bool | None]:
    """Whether a cell holds a formula or a constant. The qualifier is the text a normalized formula writes before
    '!' (upper case, possibly with operator text in front); '' is the formula's own sheet. None = sheet not known."""
    def occupied(qualifier: str, row: int, col: int) -> bool | None:
        if qualifier:
            q = qualifier.upper().strip("'")
            name = next((s for up, s in by_upper if q.endswith(up)), None)
            if name is None:
                return None
        else:
            name = sheet
        return (row, col) in cells_by_sheet.get(name, {}) or (row, col) in constants.get(name, {})
    return occupied


def _has_vba(path: Path) -> bool:
    """True when the package holds a VBA project (it is only detected, never read or run)."""
    try:
        with zipfile.ZipFile(path) as zf:
            return any(n.lower().endswith("vbaproject.bin") for n in zf.namelist())
    except (zipfile.BadZipFile, OSError):
        return False


def _cell_sort_key(node: str) -> tuple[str, int, int]:
    """'Sheet!B12' -> (sheet, row, column) so that cell lists sort like a spreadsheet, not as text."""
    sheet, _, cell = node.rpartition("!")
    letters = cell.rstrip("0123456789")
    digits = cell[len(letters):]
    col = 0
    for ch in letters.upper():
        col = col * 26 + (ord(ch) - 64)
    return sheet, int(digits) if digits else 0, col


def _listing(items: list[str]) -> str:
    shown = ", ".join(items[:MAX_LISTED])
    return shown + (f" (and {len(items) - MAX_LISTED} more)" if len(items) > MAX_LISTED else "")


def analyze_workbook(path: Path, *, max_formulas: int = 100_000, max_cycles: int = 100,
                     range_expansion_limit: int = 10_000, min_neighbors: int = 2, mode: str = "deep",
                     priority_ranges: list[str] | None = None, max_expanded_cells: int | None = None,
                     cancel_check: CancelCheck = None, progress: Progress = None) -> WorkbookXRay:
    """Statically analyse every formula in the workbook at ``path`` (never modified)."""
    return analyze_workbook_with_index(
        path, max_formulas=max_formulas, max_cycles=max_cycles, range_expansion_limit=range_expansion_limit,
        min_neighbors=min_neighbors, mode=mode, priority_ranges=priority_ranges,
        max_expanded_cells=max_expanded_cells, cancel_check=cancel_check, progress=progress, build_index=False)[0]


def analyze_workbook_with_index(path: Path, *, max_formulas: int = 100_000, max_cycles: int = 100,
                                range_expansion_limit: int = 10_000, min_neighbors: int = 2, mode: str = "deep",
                                priority_ranges: list[str] | None = None, max_expanded_cells: int | None = None,
                                cancel_check: CancelCheck = None, progress: Progress = None,
                                build_index: bool = True) -> tuple[WorkbookXRay, bytes | None]:
    """Like :func:`analyze_workbook`, also returning the persisted dependency index (``index.py``) when asked.

    ``mode='fast'`` lists at most 10,000 formulas in the record (the index keeps all of them), caps range
    expansion at 1,000 cells per range and 100,000 cells in total and skips the
    cell-level propagation of unknown (missing cached) values; ``'deep'`` uses the given limits. Both modes read
    cached values, classify every anomaly and keep every formula-to-formula dependency (ranges that are not
    expanded still link to every formula cell inside them).
    """
    started = time.perf_counter()
    path = check_path(Path(path))
    if max_formulas < 0 or max_cycles < 0 or range_expansion_limit < 1 or min_neighbors < 1:
        raise ValidationFailed("max_formulas/max_cycles must be >= 0, range_expansion_limit and min_neighbors "
                               ">= 1", code="invalid_argument")
    if mode not in ("fast", "deep"):
        raise ValidationFailed("mode must be 'fast' or 'deep'", code="invalid_argument")
    budget = MAX_EXPANDED_CELLS if max_expanded_cells is None else max_expanded_cells
    if mode == "fast":
        range_expansion_limit = min(range_expansion_limit, FAST_RANGE_LIMIT)
        budget = min(budget, FAST_MAX_EXPANDED)
        max_formulas = min(max_formulas, FAST_MAX_LISTED)   # the index still holds every formula
    steps: dict[str, float] = {}
    t_step = time.perf_counter()

    def step(name: str) -> None:
        nonlocal t_step
        now = time.perf_counter()
        steps[name] = round(now - t_step, 3)
        t_step = now

    def report(fraction: float, message: str) -> None:
        if progress is not None:
            progress(fraction, message)

    report(0.0, "Hashing file")
    digest = sha256_file(path, cancel_check)
    step("hash")
    report(0.03, "Loading workbook (no progress is available while the file is read)")
    wb = load(path, cancel_check)
    model, ctx = wb.model, wb.ctx
    states = {s.name: s.state for s in wb.sheets}
    step("load")
    report(0.2, "Reading cached formula values")
    cached_ok = True
    try:
        cached = read_cached_states(path, model.sheet_order, cancel_check)
    except (KeyError, OSError, ValueError, SyntaxError) as exc:  # unreadable package part: values stay unknown
        cached, cached_ok = {}, False
        cached_error = f"{type(exc).__name__}"
    step("cached_values")
    diagnostics: list[Diagnostic] = [_diag(
        DiagnosticLevel.info, "static_analysis_only",
        "Formulas were analysed statically as text. They were not evaluated and no macros were executed; "
        "dependencies created at run time (INDIRECT, OFFSET, macros) are not visible.")]

    # ---------------------------------------------------------------- parse
    report(0.25, "Parsing formulas")
    parsed: list[tuple[str, int, int, ParsedFormula]] = []
    cells_by_sheet: dict[str, SheetCells] = defaultdict(dict)
    parse_errors: list[str] = []
    n_formulas = max(1, len(wb.formulas))
    for i, rf in enumerate(wb.formulas):
        if cancel_check is not None and i % CANCEL_EVERY == 0:
            cancel_check()
            report(0.25 + 0.25 * i / n_formulas, f"Parsing formulas ({i:,} of {len(wb.formulas):,})")
        pf = parse_formula(rf.text, rf.sheet, rf.row, rf.col, ctx)
        parsed.append((rf.sheet, rf.row, rf.col, pf))
        cells_by_sheet[rf.sheet][(rf.row, rf.col)] = (pf.normalized, rf.text)
        if pf.parse_error:
            parse_errors.append(f"{rf.sheet}!{addr(rf.row, rf.col)}")

    # ---------------------------------------------------------------- patterns
    step("parse")
    report(0.5, "Comparing and classifying formula patterns")
    groups, inconsistencies, breaks = [], [], []
    breaks_truncated: list[str] = []   # "Sheet (row direction)" for every scan that stopped at its cap
    by_upper = sorted(((s.upper(), s) for s in model.sheet_order), key=lambda t: -len(t[0]))
    for sheet in model.sheet_order:
        cells = cells_by_sheet.get(sheet)
        if not cells:
            continue
        occupied = _occupied_lookup(sheet, by_upper, cells_by_sheet, wb.constants)
        groups.extend(compute_groups(sheet, cells, cancel_check))
        inconsistencies.extend(classify(f, cells, min_neighbors, occupied)
                               for f in compute_inconsistencies(sheet, cells, min_neighbors, cancel_check))
        sheet_breaks, cut = run_breaks(sheet, cells, wb.constants.get(sheet, {}), min_neighbors, cancel_check)
        breaks.extend(sheet_breaks)
        breaks_truncated.extend(f"{sheet} ({d} direction)" for d in cut)
    step("patterns")

    # ---------------------------------------------------------------- references + graph
    report(0.65, "Building dependency graph")
    formula_index: dict[str, dict[int, list[int]]] = defaultdict(lambda: defaultdict(list))
    for sheet, row, col, _pf in parsed:  # parsed is ordered by sheet, row, col -> rows sorted
        formula_index[sheet][col].append(row)
    sheet_titles = list(model.sheet_order)
    priority_areas: list[tuple[str, tuple[int, int, int, int]]] = []
    priority_labels: list[str] = []
    for text in priority_ranges or []:
        t = parse_target(text, sheet_titles)
        if t is None:
            raise ValidationFailed(f"Priority range '{text}' is not a range of this workbook (use 'Sheet!A1:B9')",
                                   code="invalid_priority_range")
        si, b = t
        priority_areas.append((sheet_titles[si], b))
        priority_labels.append(f"{sheet_titles[si]}!{addr(b[1], b[0])}:{addr(b[3], b[2])}")
    used_extent: dict[str, tuple[int, int]] = {}
    for sheet in sheet_titles:
        cells_here = list(cells_by_sheet.get(sheet, {})) + list(wb.constants.get(sheet, {}))
        if cells_here:
            used_extent[sheet] = (max(r for r, _c in cells_here), max(c for _r, c in cells_here))
    builder = DependencyGraphBuilder(formula_index, range_expansion_limit, cancel_check, budget, priority_areas,
                                     used_extent)
    index = IndexBuilder(sheet_titles) if build_index else None
    range_refs: Counter[str] = Counter()
    empty_refs: set[str] = set()
    formula_keys = {(sh, r, c) for sh, r, c, _p in parsed}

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
    pending_areas: list[tuple[str, tuple[int, int, int, int]]] = []
    workbook_name_keys = set(model.workbook_names)

    n_parsed = max(1, len(parsed))
    for i, (sheet, row, col, pf) in enumerate(parsed):
        if cancel_check is not None and i % CANCEL_EVERY == 0:
            cancel_check()
            report(0.6 + 0.2 * i / n_parsed, f"Building dependency graph ({i:,} of {len(parsed):,} formulas)")
        cell = addr(row, col)
        node = f"{sheet}!{cell}"
        builder.add_formula(node)
        unresolved_here = False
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
                unresolved_here = True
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
                if not area.external and area.bounds is not None:
                    c1, r1, c2, r2 = area.bounds
                    if (c1, r1) == (c2, r2):
                        if (area.sheet, r1, c1) not in formula_keys and \
                                (r1, c1) not in wb.constants.get(area.sheet, {}):
                            empty_refs.add(f"{area.sheet}!{addr(r1, c1)}")
                    else:
                        range_refs[f"{area.sheet}!{addr(r1, c1)}:{addr(r2, c2)}"] += 1
                    if index is not None:
                        pending_areas.append((area.sheet, area.bounds))
                if area.external:
                    edges[(sheet, area.sheet, True)] += 1
                    outgoing[sheet] += 1
                elif area.sheet != sheet:
                    edges[(sheet, area.sheet, False)] += 1
                    outgoing[sheet] += 1
                    incoming[area.sheet] += 1
                if not area.external and states.get(area.sheet, "visible") != "visible" and area.sheet != sheet:
                    hidden_here.add(area.sheet)
        if index is not None:
            flags = ((FLAG_DYNAMIC if pf.has_dynamic_reference else 0) | (FLAG_PARSE_ERROR if pf.parse_error else 0)
                     | (FLAG_UNRESOLVED if unresolved_here else 0))
            k = index.add_formula(sheet, row, col, pf.formula, cached.get(sheet, {}).get((row, col), "not_read"),
                                  flags)
            for tsheet, bounds in pending_areas:
                index.add_ref(k, tsheet, bounds)
            pending_areas.clear()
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
    step("graph")
    report(0.82, "Detecting cycles")
    cycles, cycles_truncated = builder.cycles(max_cycles)
    graph_summary = builder.summary(extra_reasons)
    step("cycles")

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

    # ---------------------------------------------------------------- unknown values
    report(0.88, "Checking cached values and unknown results")
    formula_states: Counter[str] = Counter()
    missing_nodes: list[str] = []
    for sheet, row, col, _pf in parsed:
        st = cached.get(sheet, {}).get((row, col), "missing_cache" if cached_ok and sheet in cached else "not_read")
        formula_states[st] += 1
        if st == "missing_cache":
            missing_nodes.append(f"{sheet}!{addr(row, col)}")
    constant_states: Counter[str] = Counter(k for consts in wb.constants.values() for k, _t in consts.values())
    depends_unknown: Counter[str] = Counter()
    depends_unknown_cells: list[str] = []
    propagation = "not_run"
    if mode == "deep" and missing_nodes:
        propagation = "cell_level"
        missing_set = set(missing_nodes)
        seen: set[str] = set(missing_set)
        frontier = list(missing_set)
        rg = builder.g
        while frontier:
            if cancel_check is not None:
                cancel_check()
            nxt: list[str] = []
            for n in frontier:
                for p_ in rg.predecessors(n):
                    if p_ not in seen:
                        seen.add(p_)
                        nxt.append(p_)
            frontier = nxt
        for n in seen - missing_set:
            if ":" in n or n.startswith("["):
                continue
            sh, _, ad = n.rpartition("!")
            depends_unknown[sh] += 1
            depends_unknown_cells.append(n)
    elif mode == "deep":
        propagation = "cell_level"
    dyn_gap = bool(dynamic_cells) or any("cannot be resolved" in r or "could not be resolved" in r
                                         for r in graph_summary.incompleteness_reasons)
    value_states = ValueStateReport(
        cached_values_read=cached_ok, formula_cells=dict(sorted(formula_states.items())),
        constant_cells=dict(sorted(constant_states.items())), missing_cache_cells=missing_nodes[:MAX_LISTED_MISSING],
        missing_cache_total=len(missing_nodes), depends_on_unknown=sum(depends_unknown.values()),
        depends_on_unknown_by_sheet=dict(sorted(depends_unknown.items())),
        depends_on_unknown_cells=sorted(depends_unknown_cells, key=_cell_sort_key)[:MAX_LISTED_DEPENDS],
        referenced_empty_cells=len(empty_refs), referenced_empty_examples=sorted(empty_refs)[:MAX_LISTED],
        propagation_complete=propagation == "cell_level" and not dyn_gap,
        explanation=(
            "Zero, empty cell, empty text, missing cached value and unknown result are kept apart. A formula without a "
            "cached value has an UNKNOWN result: X-Ray does not evaluate formulas and never estimates a value. "
            + (f"{len(missing_nodes):,} formula cell(s) have no cached value; "
               + (f"{sum(depends_unknown.values()):,} other formula cell(s) depend on them (directly or through other "
                  "cells), so their stored values may be stale. "
                  if propagation == "cell_level" else
                  "Fast mode does not trace which other formulas depend on them (run Deep analysis). ")
               if missing_nodes else "Every formula cell has a cached value. ")
            + ("Cached values could not be read from the file; every formula result is unknown. " if not cached_ok
               else "")
            + "Open and recalculate the workbook in Excel (or the program that made it) to refresh stored values."))
    step("unknown_values")

    # ---------------------------------------------------------------- anomaly summary
    all_findings = inconsistencies + breaks
    by_class = {c: 0 for c in CLASS_ORDER}
    by_kind: Counter[str] = Counter()
    by_sheet: dict[str, Counter[str]] = defaultdict(Counter)
    for f in all_findings:
        by_class[f.anomaly_class or "medium"] += 1
        by_kind[f.kind] += 1
        by_sheet[f.sheet][f.anomaly_class or "medium"] += 1
    anomaly_summary = AnomalySummary(
        by_class=by_class, by_kind=dict(sorted(by_kind.items())),
        unique_cells=len({(f.sheet, f.cell) for f in all_findings}),
        by_sheet={k: dict(v) for k, v in sorted(by_sheet.items())},
        note=("NOT every cell was scanned for breaks in formula runs (scan limit reached: "
              + ", ".join(breaks_truncated) + "); findings there may be missing. " if breaks_truncated else
              "Every candidate is listed; none is hidden. ")
             + "'Likely intentional' means the formula structure explains "
             "the deviation (for example each column keeps its own consistent formula); it is still shown so it can "
             "be reviewed and approved as an exception.")

    # ---------------------------------------------------------------- coverage + architecture
    gaps = [r for r in graph_summary.incompleteness_reasons if "single" not in r and "budget" not in r]
    range_list = builder.range_node_list()
    coverage = GraphCoverage(
        formula_dependencies_complete=not gaps, formula_dependency_gaps=gaps,
        cell_listing_complete=not builder.range_nodes, range_nodes_total=len(builder.range_nodes),
        range_nodes=range_list, range_nodes_truncated=len(builder.range_nodes) > len(range_list),
        explanation=(
            "A range that is not expanded stays one node, but it links to every formula cell inside it, so every "
            "formula-to-formula dependency (and every cycle) is still in the graph. What such a range does not list "
            "are its individual constant and empty cells. Use the dependency explorer to expand any range on demand: "
            "it answers from the stored reference index, which has no expansion budget. Gaps in formula "
            "dependencies come only from references that cannot be resolved statically (listed here)."))
    sheets_for_arch = sheets
    architecture = build_architecture(sheets_for_arch, sheet_edges, builder.g, dict(range_refs),
                                      has_macros=_has_vba(path))
    step("architecture")

    incomplete: list[str] = []
    if gaps:
        incomplete.append("Some dependencies cannot be resolved statically: " + "; ".join(gaps) + ".")
    if builder.budget_exhausted:
        incomplete.append(f"The expanded-cell budget ({budget:,} cells) was exhausted; later ranges are single nodes "
                          "(dependencies stay exact, cell listing is partial).")
    if cycles_truncated:
        incomplete.append(f"Only the first {max_cycles} circular-reference groups are listed.")
    if len(parsed) > max_formulas:
        incomplete.append(f"Only {max_formulas:,} of {len(parsed):,} formulas are listed in the formula table.")
    if not cached_ok:
        incomplete.append("Cached values could not be read; every formula result is unknown.")
    if parse_errors:
        incomplete.append(f"{len(parse_errors)} formula(s) could not be tokenised.")
    if breaks_truncated:
        incomplete.append(f"The scan for constants or gaps inside formula runs stopped at its limit "
                          f"({MAX_RUN_BREAK_SCAN // 2:,} formula cells per direction) in: "
                          + ", ".join(breaks_truncated) + ".")
    if propagation == "not_run" and missing_nodes:
        incomplete.append("Fast mode: the effect of missing cached values on other formulas was not traced.")
    analysis_info = XRayAnalysisInfo(
        mode=mode, range_expansion_limit=range_expansion_limit, max_expanded_cells=budget,  # type: ignore[arg-type]
        expanded_cells_used=builder.expanded_cells, budget_exhausted=builder.budget_exhausted,
        priority_ranges=priority_labels,
        priority_ranges_expanded=[priority_labels[i] for i in sorted(builder.priority_hits)],
        priority_ranges_not_referenced=[priority_labels[i] for i in range(len(priority_labels))
                                        if i not in builder.priority_hits],
        max_cycles=max_cycles, cached_values_read=cached_ok, unknown_propagation=propagation,  # type: ignore[arg-type]
        complete=not incomplete, incomplete_reasons=incomplete, step_seconds=steps)
    if missing_nodes:
        diagnostics.append(_diag(DiagnosticLevel.warning, "missing_cached_values",
                                 f"{len(missing_nodes)} formula cell(s) have no cached value; their results are unknown "
                                 f"(not 0, not empty): {_listing(missing_nodes)}.",
                                 {"cells": missing_nodes[:MAX_LISTED]}))
    if not cached_ok:
        diagnostics.append(_diag(DiagnosticLevel.warning, "cached_values_unreadable",
                                 f"Cached values could not be read ({cached_error}); every formula result is unknown."))
    if breaks_truncated:
        diagnostics.append(_diag(DiagnosticLevel.warning, "formula_run_break_scan_truncated",
                                 "The scan for constants or gaps inside formula runs stopped at its limit in: "
                                 + ", ".join(breaks_truncated) + ". Breaks in the unscanned cells are not listed.",
                                 {"scopes": breaks_truncated}))
    if breaks:
        diagnostics.append(_diag(DiagnosticLevel.info, "formula_run_breaks",
                                 f"{len(breaks)} constant or empty cell(s) interrupt a run of identical formulas."))

    xray_index: bytes | None = None
    if index is not None:
        report(0.94, "Writing the dependency index")
        for sheet, consts in wb.constants.items():
            for (r, c), (kind, _text) in consts.items():
                index.add_constant(sheet, r, c, kind)
        xray_index = index.to_bytes()
        step("index")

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
                      for t in sorted(model.tables.values(), key=lambda t: t.name.lower())],
        run_breaks=breaks, anomaly_summary=anomaly_summary, analysis=analysis_info, graph_coverage=coverage,
        value_states=value_states, architecture=architecture), xray_index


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

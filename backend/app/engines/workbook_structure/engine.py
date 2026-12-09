"""Workbook Structure Intelligence: entry point :func:`analyze_structure`.

Static analysis only: the workbook is opened, never saved, formulas are never evaluated and VBA is
never loaded or executed. Every conclusion is derived from measured structure (cells, styles,
merged ranges, validations, formula references); sheet names are used only as weak, labelled hints.
"""

from __future__ import annotations

import re
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path

import numpy as np
from openpyxl.utils import get_column_letter as L

from app.engines.file_intelligence.hashing import sha256_file
from app.models.workbook_structure import (CellStateCounts, Classification, Evidence, MissingCacheImpact,
                                           Region, RegionType, SheetCategory, SheetStructure, StructureRisk,
                                           WorkbookStructure)

from . import deps
from .dynamic import resolve_dynamic
from .cells import F_CACHED, F_ERROR, F_MISSING, F_UNRESOLVED, F_UNSUPPORTED, LITERAL, STATE_NAMES, load
from .package import read_package
from .regions import build_region, features, split_blocks

CancelCheck = Callable[[], None] | None
Progress = Callable[[float, str], None] | None

NAME_HINTS = [
    (re.compile(r"dashboard|översikt|oversikt|vy\b|vy$|veckovy|rapport|report|summary|sammanst", re.I),
     SheetCategory.dashboard),
    (re.compile(r"inställ|instaell|settings|config|parametr", re.I), SheetCategory.configuration),
    (re.compile(r"logg|log\b|register|historik|history|ångra|angra", re.I), SheetCategory.historical_records),
    (re.compile(r"läs mig|las mig|readme|instruktion|hjälp|help", re.I), SheetCategory.documentation),
    (re.compile(r"motor|engine|beräkn|berakn|calc", re.I), SheetCategory.calculation_engine),
    (re.compile(r"data$|lista|list|kod|codes|lookup|referens", re.I), SheetCategory.reference_data),
]
RECALC_TEXT = (
    "WorkForge does not recalculate formulas. A Python re-implementation of Excel's calculation engine "
    "would have to support every function used (this workbook relies on SUMPRODUCT, COUNTIFS, INDEX/MATCH, "
    "CHOOSE, WEEKNUM and others) and Excel's exact semantics, and would silently diverge where it does not; "
    "macros, which may write values, are never run. The reliable way to obtain values is to open a COPY of "
    "the file in Excel (or LibreOffice) yourself, let it recalculate, save it, and attach that copy. Until "
    "then the affected values are reported as unknown, never as empty or zero.")


def _counts(arr: np.ndarray) -> CellStateCounts:
    c = np.bincount(arr.ravel().astype(np.int64), minlength=7)
    return CellStateCounts(**{STATE_NAMES[i]: int(c[i]) for i in range(7)})


def _add(a: CellStateCounts, b: CellStateCounts) -> CellStateCounts:
    return CellStateCounts(**{k: getattr(a, k) + getattr(b, k) for k in CellStateCounts.model_fields})


def analyze_structure(path: Path, *, cancel_check: CancelCheck = None, progress: Progress = None) -> WorkbookStructure:
    t0 = time.perf_counter()
    timings: dict[str, float] = {}

    def lap(name: str, since: float) -> float:
        now = time.perf_counter()
        timings[name] = round((now - since) * 1000, 1)
        return now

    def report(f: float, msg: str) -> None:
        if progress is not None:
            progress(f, msg)

    path = Path(path)
    report(0.0, "Hashing file")
    digest = sha256_file(path, cancel_check)
    t = lap("hash", t0)
    pkg = read_package(path)
    t = lap("package", t)
    report(0.05, "Loading workbook")
    wb = load(path, cancel_check, (lambda f, m: report(0.05 + 0.45 * f, m)) if progress else None)
    t = lap("load_and_parse", t)
    report(0.5, "Resolving references")
    rt = deps.ref_table(wb)
    cov = deps.coverage(wb, rt)
    cov_cross = deps.coverage(wb, rt, cross_only=True)
    roles = deps.cell_roles(wb, cov)
    t = lap("references", t)
    if cancel_check is not None:
        cancel_check()
    fams, fam_total, inconsistent, fam_examples = deps.families(wb)
    t = lap("families", t)
    edges = deps.sheet_edges(wb, rt)
    dynamic_report = resolve_dynamic(wb, pkg.user_names)
    t = lap("dynamic_references", t)
    report(0.6, "Propagating unknown values")
    affected, rounds, converged = deps.propagate_unknown(wb, rt)
    t = lap("unknown_propagation", t)
    if cancel_check is not None:
        cancel_check()

    # Per-sheet reference totals.
    inbound = Counter()
    outbound = Counter()
    inbound_from: dict[int, set[int]] = defaultdict(set)
    cross = rt.src_sheet != rt.tgt_sheet
    for tgt, src in zip(rt.tgt_sheet[cross].tolist(), rt.src_sheet[cross].tolist(), strict=True):
        inbound[tgt] += 1
        outbound[src] += 1
        inbound_from[tgt].add(src)

    # Regions.
    report(0.7, "Detecting regions")
    regions: list[Region] = []
    sheet_regions: dict[int, list[Region]] = defaultdict(list)
    ref_src_rows = np.asarray([wb.formulas[i].row for i in rt.formula.tolist()], np.int64) if rt.formula.size else \
        np.zeros(0, np.int64)
    ref_src_cols = np.asarray([wb.formulas[i].col for i in rt.formula.tolist()], np.int64) if rt.formula.size else \
        np.zeros(0, np.int64)
    for sd in wb.sheets:
        if cancel_check is not None:
            cancel_check()
        tin = np.flatnonzero((rt.tgt_sheet == sd.index) & (rt.r1 >= 0))
        t_r1, t_r2, t_c1, t_c2 = rt.r1[tin], rt.r2[tin], rt.c1[tin], rt.c2[tin]
        t_src, t_cross = rt.src_sheet[tin], cross[tin]
        sout = np.flatnonzero((rt.src_sheet == sd.index) & cross)
        s_rows, s_cols = ref_src_rows[sout], ref_src_cols[sout]
        for b in split_blocks(sd):
            f = features(sd, b)
            # inbound references into the block (from anywhere) and their source sheets
            sel = ~(t_r2 < b.r1) & ~(t_r1 > b.r2) & ~(t_c2 < b.c1) & ~(t_c1 > b.c2)
            n_in = int(sel.sum())
            n_in_sheets = len(set(t_src[sel & t_cross].tolist()))
            out_sel = (s_rows >= b.r1 + sd.r0) & (s_rows <= b.r2 + sd.r0) & (s_cols >= b.c1 + sd.c0) & \
                (s_cols <= b.c2 + sd.c0)
            region = build_region(sd, b, f, inbound=n_in, inbound_sheets=n_in_sheets, outbound=int(out_sel.sum()))
            regions.append(region)
            sheet_regions[sd.index].append(region)
    t = lap("regions", t)
    region_of = _region_locator(wb, sheet_regions)
    for e in edges:
        e.precedent_regions = region_of(e.precedent_sheet, e.precedent_ranges[0])
        e.dependent_regions = region_of(e.dependent_sheet, e.dependent_ranges[0])

    # Sheets.
    sheets: list[SheetStructure] = []
    affected_by_sheet: Counter[str] = Counter()
    stale = 0
    for fi in np.flatnonzero(affected).tolist():
        f = wb.formulas[fi]
        sd = wb.sheets[f.sheet]
        if sd.states[f.row - sd.r0, f.col - sd.c0] == F_CACHED:
            affected_by_sheet[sd.name] += 1
            stale += 1
    fam_count_by_sheet: Counter[int] = Counter()
    seen_fam: set[int] = set()
    for f in wb.formulas:
        if f.family not in seen_fam:
            seen_fam.add(f.family)
            fam_count_by_sheet[f.sheet] += 1
    for sd in wb.sheets:
        regs = sheet_regions[sd.index]
        states = _counts(sd.states)
        read = cov_cross[sd.index] > 0
        is_formula = sd.states >= F_CACHED
        lit_text = (sd.states == LITERAL) & (sd.text_len > 0)
        mean_text = float(sd.text_len[lit_text].mean()) if lit_text.any() else 0.0
        cls = _classify_sheet(sd, regs, states, inbound[sd.index], outbound[sd.index],
                              len(inbound_from[sd.index]), read_formula_cells=int((read & is_formula).sum()),
                              read_input_cells=int((read & ~is_formula).sum()), roles=roles[sd.index],
                              mean_text=mean_text)
        largest_merge = max(((m[2] - m[0] + 1) * (m[3] - m[1] + 1) for m in sd.merged), default=0)
        sheets.append(SheetStructure(
            name=sd.name, state=sd.state, used_range=sd.used_range(), classifications=cls,
            primary_category=SheetCategory(cls[0].category) if cls else SheetCategory.unknown,
            regions=[r.region_id for r in regs], cell_states=states, cell_roles=roles[sd.index],
            formula_count=len(sd.formulas), formula_family_count=fam_count_by_sheet[sd.index],
            merged_range_count=len(sd.merged), largest_merged_cells=largest_merge,
            data_validation_count=sd.dv_count, conditional_format_count=sd.cf_count, chart_count=sd.chart_count,
            excel_table_count=len(sd.tables), freeze_panes=sd.freeze, autofilter=sd.autofilter,
            print_area=sd.print_area, inbound_references=inbound[sd.index], outbound_references=outbound[sd.index],
            unknown_downstream_formulas=affected_by_sheet[sd.name]))
    t = lap("sheets", t)

    report(0.85, "Analysing dependencies")
    names = [s.name for s in wb.sheets]
    cycles = deps.sheet_cycles(names, edges)
    cell_cycle = deps.cell_cycles(wb, rt)
    t = lap("cycles", t)
    # Sources: sheets classified as inputs/configuration, or (structurally) sheets whose literal cells
    # are read from other sheets while they read no other sheet. Sinks: dashboards/outputs/reports, or
    # visible sheets with formulas that read other sheets and that no other sheet reads.
    reads_other = {e.dependent_sheet for e in edges if e.dependent_sheet != e.precedent_sheet}
    read_by_other = {e.precedent_sheet for e in edges if e.dependent_sheet != e.precedent_sheet}
    sources = [s.name for s in sheets if s.primary_category in (SheetCategory.data_input, SheetCategory.configuration)
               or any(c.category == SheetCategory.data_input.value for c in s.classifications)
               or (s.name in read_by_other and s.name not in reads_other and s.cell_roles.input > 0)]
    sinks = [s.name for s in sheets if s.primary_category in (SheetCategory.dashboard, SheetCategory.output,
                                                             SheetCategory.reporting)
             or (s.state == "visible" and s.name in reads_other and s.name not in read_by_other)]
    paths = deps.propagation_paths(sources, sinks, edges)

    total_states = CellStateCounts()
    for s in sheets:
        total_states = _add(total_states, s.cell_states)
    unresolved_feats = sum(1 for f in wb.formulas if f.parsed.has_structured or f.parsed.dynamic)
    missing = MissingCacheImpact(
        missing_cache_cells=total_states.formula_missing_cache, empty_text_cells=wb.empty_text_formulas,
        affected_downstream_formulas=stale,
        affected_by_sheet=dict(affected_by_sheet.most_common()), rounds=rounds,
        complete=converged and unresolved_feats == 0,
        explanation=(f"{total_states.formula_missing_cache} formula cells have no cached result, so their values are "
                     f"unknown. {stale} other formulas read them (directly or through other formulas) and still "
                     "carry an older cached value that may no longer match their inputs."
                     + (f" {wb.empty_text_formulas} formula cells return empty text (\"\"): a known value, not counted "
                        "as missing." if wb.empty_text_formulas else "")),
        recalculation=RECALC_TEXT)

    risks = _risks(wb, sheets, regions, edges, cycles, cell_cycle, pkg, missing, inconsistent, rt, fams,
                   fam_examples)
    t = lap("risks", t)
    limitations = [
        "Formulas are analysed statically as text; nothing is recalculated and macros are never executed.",
        "Dependency edges come only from references written in the formula text. INDIRECT/OFFSET targets and "
        "defined names are resolved separately (dynamic_references) and only when every input is a literal; "
        "anything computed stays unresolved with its reason. Structured table references and external workbooks "
        "are not resolved." + (f" {unresolved_feats} formulas use dynamic or structured references."
                               if unresolved_feats else " None were found in this workbook."),
        "Region boundaries come from layout analysis (blank rows/columns, headings, merged cells, validations); "
        "regions marked 'needs review' should be checked by a person.",
    ]
    if cell_cycle == "not_analysed":
        limitations.append("The workbook is too large to verify cell-level circular references within the "
                           "analysis budget; none are claimed.")
    timings["total"] = round((time.perf_counter() - t0) * 1000, 1)
    report(1.0, "Done")
    return WorkbookStructure(
        file_name=path.name, sha256=digest, sheets=sheets, regions=regions, formula_families=fams,
        formula_family_total=fam_total, dependency_edges=edges, propagation_paths=paths, sheet_cycles=cycles,
        cell_level_cycles_verified=cell_cycle, missing_cache=missing, risks=risks,
        builtin_names=pkg.builtin_names, features=pkg.features, cell_states=total_states, timings_ms=timings,
        limitations=limitations, dynamic_references=dynamic_report)


def _region_locator(wb, sheet_regions):
    from openpyxl.utils import range_boundaries

    def find(sheet: str, rng: str) -> list[str]:
        try:
            c1, r1, c2, r2 = range_boundaries(rng)
        except ValueError:
            return []
        out = []
        for reg in sheet_regions[wb.sheet_pos[sheet]]:
            a1, b1, a2, b2 = range_boundaries(reg.range)
            if not (b2 < r1 or r2 < b1 or a2 < c1 or c2 < a1):
                out.append(reg.region_id)
        return out[:10]
    return find


def _classify_sheet(sd, regs: list[Region], states: CellStateCounts, inbound: int, outbound: int,
                    inbound_sheets: int, *, read_formula_cells: int, read_input_cells: int, roles,
                    mean_text: float) -> list[Classification]:
    ev: dict[SheetCategory, list[Evidence]] = defaultdict(list)

    def add(c: SheetCategory, kind: str, detail: str, w: float) -> None:
        ev[c].append(Evidence(kind=kind, detail=detail, weight=round(w, 3)))

    filled = states.literal + states.formula_cached + states.formula_missing_cache + states.formula_error + \
        states.formula_unresolved + states.formula_unsupported
    formulas = filled - states.literal
    fshare = formulas / max(1, filled)
    hidden = sd.state != "visible"
    area_by_type: Counter[str] = Counter()
    for r in regs:
        area_by_type[r.type.value] += r.cell_states.literal + (sum(r.cell_states.model_dump().values()) -
                                                               r.cell_states.empty - r.cell_states.literal)
    total_area = max(1, sum(area_by_type.values()))

    def share(t: RegionType) -> float:
        return area_by_type[t.value] / total_area

    if hidden and not (inbound or outbound) and states.literal and not formulas:
        ev[SheetCategory.unknown].append(Evidence(
            kind="hidden_unreferenced_storage", weight=0.4,
            detail="hidden, literal values only, not read by any formula (if macros exist they may use it; "
                   "not verifiable statically)"))
    if filled == 0:
        return [Classification(category=SheetCategory.unknown.value, confidence=0.9,
                               evidence=[Evidence(kind="empty", detail="the sheet has no cell content", weight=1)])]
    # calculation engine: formula-heavy AND its formula results are read elsewhere (or it is hidden)
    if fshare >= 0.6:
        add(SheetCategory.calculation_engine, "formula_share", f"{fshare:.0%} of filled cells are formulas", 0.3)
    if formulas >= 1000:
        add(SheetCategory.calculation_engine, "formula_count", f"{formulas} formulas", 0.2)
    if read_formula_cells and fshare >= 0.4:
        add(SheetCategory.calculation_engine, "results_read_elsewhere",
            f"{read_formula_cells} of {formulas} formula cells are read by other sheets (intermediate results)",
            0.3 * min(1.0, read_formula_cells / max(1.0, 0.2 * formulas)))
    elif not hidden and fshare >= 0.4:
        add(SheetCategory.calculation_engine, "results_not_read", "its formula results are not read by other "
                                                                    "sheets (an end point, not an engine)", -0.3)
    if hidden and fshare >= 0.5:
        add(SheetCategory.calculation_engine, "hidden_sheet", "formula-heavy and hidden", 0.1)
    # data input: other sheets read its non-formula cells (filled or still empty input rows)
    if sd.dv_count:
        add(SheetCategory.data_input, "data_validation", f"{sd.dv_count} data validation rule(s) on input cells", 0.25)
    if read_input_cells >= 10:
        add(SheetCategory.data_input, "inputs_read_elsewhere",
            f"{read_input_cells} non-formula cells (entries or empty entry rows) are read by other sheets",
            0.4 * min(1.0, read_input_cells / 100))
    lit_share = states.literal / max(1, filled)
    if share(RegionType.data_table) + share(RegionType.schedule_matrix) + share(RegionType.excel_table) >= 0.4 and             lit_share >= 0.3:
        add(SheetCategory.data_input, "tabular_entries", "mostly tabular areas of literal entries", 0.15)
    if sd.autofilter:
        add(SheetCategory.data_input, "autofilter", f"autofilter on {sd.autofilter} (list layout)", 0.1)
    if sd.freeze and (read_input_cells or lit_share >= 0.3):
        add(SheetCategory.data_input, "freeze_panes", f"frozen panes at {sd.freeze} (entry layout)", 0.05)
    # configuration
    if share(RegionType.configuration) >= 0.3:
        add(SheetCategory.configuration, "settings_regions", f"{share(RegionType.configuration):.0%} of content is "
                                                             "label/value settings", 0.4)
    if inbound_sheets >= 3:
        add(SheetCategory.configuration, "read_by_many_sheets", f"read by formulas on {inbound_sheets} sheets", 0.3)
    # reference data
    if share(RegionType.lookup) >= 0.3:
        add(SheetCategory.reference_data, "lookup_regions", "literal tables read by lookup formulas", 0.5)
    # history
    if share(RegionType.log) >= 0.3:
        add(SheetCategory.historical_records, "log_regions", "dated rows of literal records", 0.5)
    # dashboard / output / reporting
    if not hidden and (share(RegionType.dashboard) >= 0.3):
        add(SheetCategory.dashboard, "dashboard_regions", f"{share(RegionType.dashboard):.0%} of content in "
                                                          "dashboard-like regions", 0.35)
    if not hidden and sd.chart_count:
        add(SheetCategory.dashboard, "charts", f"{sd.chart_count} chart(s)", 0.2)
        add(SheetCategory.reporting, "charts", f"{sd.chart_count} chart(s)", 0.3)
    if not hidden and len(sd.merged) >= 20:
        add(SheetCategory.dashboard, "merged_layout", f"{len(sd.merged)} merged ranges", 0.1)
    if outbound and roles.output > roles.intermediate and fshare >= 0.3:
        add(SheetCategory.output, "end_results", f"pulls {outbound} references from other sheets; {roles.output} of its "
                                                 f"formulas are not read by any formula", 0.45)
        if not hidden:
            add(SheetCategory.dashboard, "end_results_visible", "a visible end point of the calculation", 0.25)
    if sd.print_area and not hidden and outbound:
        add(SheetCategory.reporting, "print_area", f"print area {sd.print_area}", 0.15)
    # documentation
    if share(RegionType.documentation) >= 0.4:
        add(SheetCategory.documentation, "long_text", "mostly long explanatory text", 0.6)
    elif formulas == 0 and inbound == 0 and states.literal and mean_text >= 20:
        add(SheetCategory.documentation, "prose", f"text only (mean {mean_text:.0f} characters), no formulas, not "
                                                  "read by any formula" + (" (hidden, so less likely to be read)"
                                                                           if hidden else ""), 0.3 if hidden else 0.6)
    # hidden operational
    if hidden and (inbound or outbound):
        add(SheetCategory.hidden_operational, "hidden_with_dependencies",
            f"hidden, with {inbound} incoming and {outbound} outgoing references", 0.8)
    # weak name hints (never decisive)
    for rx, cat in NAME_HINTS:
        if rx.search(sd.name):
            add(cat, "sheet_name", f"the sheet name '{sd.name}' suggests it (name only, weak evidence)", 0.1)

    out = []
    for cat, evs in ev.items():
        s = sum(e.weight for e in evs)
        structural = sum(e.weight for e in evs if e.kind != "sheet_name")
        if structural <= 0:
            continue  # a name alone never classifies a sheet
        out.append(Classification(category=cat.value, confidence=round(min(1.0, s), 2), evidence=evs))
    out.sort(key=lambda c: -c.confidence)
    out = [c for c in out if c.confidence >= 0.3] or out[:1]
    if not out:
        out = [Classification(category=SheetCategory.unknown.value, confidence=0.3,
                              evidence=[Evidence(kind="no_pattern", detail="no structural pattern matched", weight=0)])]
    return out[:4]


def _risks(wb, sheets, regions, edges, cycles, cell_cycle, pkg, missing, inconsistent, rt, fams,
           fam_examples) -> list[StructureRisk]:
    risks: list[StructureRisk] = []

    def add(**kw) -> None:
        risks.append(StructureRisk(risk_id=f"WSR-{len(risks) + 1:03d}", **kw))

    by_name = {s.name: s for s in sheets}
    # Confirmed: missing caches.
    if missing.missing_cache_cells:
        worst = sorted(((s.cell_states.formula_missing_cache, s.name) for s in sheets), reverse=True)[:5]
        add(kind="confirmed_issue", severity="high", title="Formulas without cached results",
            evidence=[f"{n} on '{name}'" for n, name in worst if n],
            affected=[{"sheet": name, "range": by_name[name].used_range or ""} for n, name in worst if n],
            consequence="Their values are unknown to any tool that does not recalculate; "
                        f"{missing.affected_downstream_formulas} dependent formulas may show stale cached values.",
            count=missing.missing_cache_cells)
    # Confirmed: error results and unresolved sheets.
    err_cells = []
    for sd in wb.sheets:
        for fi in sd.formulas:
            f = wb.formulas[fi]
            stt = sd.states[f.row - sd.r0, f.col - sd.c0]
            if stt in (F_ERROR, F_UNRESOLVED):
                v = sd.values.get((f.row, f.col))
                err_cells.append((sd.name, f"{L(f.col)}{f.row}", str(v) if stt == F_ERROR else "missing sheet"))
    ref_err = [c for c in err_cells if c[2] in ("#REF!", "missing sheet")]
    other_err = [c for c in err_cells if c not in ref_err]
    if ref_err:
        add(kind="confirmed_issue", severity="high", title="Broken references (#REF! or missing sheet)",
            evidence=[f"{s}!{c}: {v}" for s, c, v in ref_err[:10]],
            affected=[{"sheet": s, "range": c} for s, c, _ in ref_err[:50]],
            consequence="These formulas cannot produce a valid result.", count=len(ref_err))
    if other_err:
        cnt = Counter(v for _, _, v in other_err)
        add(kind="information", severity="low", title="Cached Excel error values",
            evidence=[f"{v}: {n}" for v, n in cnt.most_common()],
            affected=[{"sheet": s, "range": c} for s, c, _ in other_err[:50]],
            consequence="Errors such as #N/A are often intentional (NA(), lookups without match); check those "
                        "that feed totals.", count=len(other_err))
    # Potential: inconsistent formulas in repeated runs.
    if inconsistent:
        sample = inconsistent[:10]
        add(kind="potential_risk", severity="medium", title="Formulas that break a repeated pattern",
            evidence=[f"{wb.sheets[wb.formulas[i].sheet].name}!{L(wb.formulas[i].col)}{wb.formulas[i].row}: "
                      f"{wb.formulas[i].text[:120]}" for i, _, _ in sample],
            affected=[{"sheet": wb.sheets[wb.formulas[i].sheet].name,
                       "range": f"{L(wb.formulas[i].col)}{wb.formulas[i].row}"} for i, _, _ in inconsistent[:50]],
            consequence="A cell whose formula differs from the cells above and below it in the same run can be a "
                        "deliberate exception or a copy error; it is not verified as wrong.",
            count=len(inconsistent))
    # Potential: sheet-level loops.
    for c in cycles:
        add(kind="potential_risk", severity="low" if cell_cycle == "none_found" else "medium",
            title="Sheets that read each other", evidence=[" <-> ".join(c.sheets),
                                                          f"cell-level circular references: {cell_cycle}"],
            affected=[{"sheet": s, "range": by_name[s].used_range or ""} for s in c.sheets],
            consequence="Changes ripple back and forth between these sheets; reordering or deleting areas on one "
                        "of them can break the other.")
    if cell_cycle == "found":
        add(kind="confirmed_issue", severity="high", title="Circular reference verified on the cell graph",
            evidence=["a cycle exists among formula cells"], affected=[],
            consequence="Excel needs iterative calculation for these cells, and results can depend on the order "
                        "of evaluation.")
    # Potential: hidden operational dependencies.
    hidden_ops = [s for s in sheets if s.state != "visible" and (s.inbound_references or s.outbound_references)]
    if hidden_ops:
        add(kind="potential_risk", severity="medium", title="Hidden sheets that the visible workbook depends on",
            evidence=[f"'{s.name}' ({s.state}): {s.inbound_references} incoming, {s.outbound_references} outgoing "
                      "references" for s in hidden_ops[:10]],
            affected=[{"sheet": s.name, "range": s.used_range or ""} for s in hidden_ops],
            consequence="Users cannot see these calculations; editing or deleting them (or unhiding and sorting) "
                        "changes visible results without warning.", count=len(hidden_ops))
    # Potential: performance (volatile, whole columns, heavy scans).
    volatile = sum(1 for f in wb.formulas if f.parsed.volatile)
    whole = sum(1 for f in wb.formulas if any(r.whole for r in f.parsed.refs))
    if volatile:
        add(kind="potential_risk", severity="low", title="Volatile functions",
            evidence=[f"{volatile} formulas use TODAY/NOW/RAND/OFFSET/INDIRECT"], affected=[],
            consequence="They recalculate on every change, and results change with the date.", count=volatile)
    heavy = [f for f in fams if f.cells_scanned_per_eval * f.cell_count >= 5_000_000]
    if heavy or whole:
        total = sum(f.cells_scanned_per_eval * f.cell_count for f in fams)
        add(kind="potential_risk", severity="medium" if heavy else "low", title="Heavy formula scans",
            evidence=[f"{f.cell_count} x '{f.example_formula[:80]}' on {f.sheet} reads {f.cells_scanned_per_eval} "
                      "cells each" for f in heavy[:5]] + ([f"{whole} formulas reference whole columns/rows"]
                                                           if whole else []) +
                     [f"about {total:,} cell reads per full recalculation (listed families)"],
            affected=[{"sheet": f.sheet, "range": f.ranges[0]} for f in heavy[:20]],
            consequence="Recalculation time grows with these scans; adding rows to the scanned ranges makes it "
                        "slower.", count=len(heavy))
    # Potential: merged cells inside data regions.
    merged_data = [r for r in regions if r.type in (RegionType.data_table, RegionType.schedule_matrix) and any(
        e.kind == "merged_layout" for a in r.alternatives for e in a.evidence)]
    big_merges = [s for s in sheets if s.merged_range_count >= 100]
    if big_merges:
        add(kind="potential_risk", severity="low", title="Large merged-cell structures",
            evidence=[f"'{s.name}': {s.merged_range_count} merged ranges (largest {s.largest_merged_cells} cells)"
                      for s in big_merges],
            affected=[{"sheet": s.name, "range": s.used_range or ""} for s in big_merges],
            consequence="Merged cells block sorting, filtering, copying and row/column insertion inside them.",
            count=len(big_merges))
    del merged_data
    # Potential: fixed ranges ending at a data region's last row (insert-row risk).
    region_ends = defaultdict(list)
    for r in regions:
        if r.type in (RegionType.data_table, RegionType.schedule_matrix, RegionType.log, RegionType.excel_table):
            region_ends[r.sheet].append(r)
    fixed = 0
    examples = []
    from openpyxl.utils import range_boundaries
    for fam, ex_index in zip(fams, fam_examples, strict=True):
        ex_sheet = fam.sheet
        f = wb.formulas[ex_index]
        for ref in f.parsed.refs:
            tgt = ref.sheet or ex_sheet
            for reg in region_ends.get(tgt, []):
                _c1, _r1, _c2, r2 = range_boundaries(reg.range)
                if ref.whole is None and ref.r2 == r2 and ref.r2 > ref.r1:
                    fixed += fam.cell_count
                    if len(examples) < 5:
                        examples.append(f"{fam.example_cell} reads {tgt} rows {ref.r1}-{ref.r2}; region "
                                        f"{reg.range} ends at row {r2}")
                    break
    if fixed:
        add(kind="potential_risk", severity="medium", title="Fixed ranges that stop at the last data row",
            evidence=examples, affected=[],
            consequence="Rows added below these regions will not be counted by these formulas unless the ranges "
                        "are extended.", count=fixed)
    # Macros and unsupported features.
    if pkg.features.vba_project:
        add(kind="information", severity="medium", title="VBA macros present (never executed by WorkForge)",
            evidence=[f"vbaProject.bin, {pkg.features.vba_project_bytes:,} bytes"], affected=[],
            consequence="Macros can write values or restructure sheets when run in Excel; their effect is not part "
                        "of this static analysis.")
    if pkg.features.full_calc_on_load:
        add(kind="information", severity="informational", title="Workbook asks Excel to recalculate on open",
            evidence=["calcPr fullCalcOnLoad=1"], affected=[],
            consequence="Cached values may differ from what Excel shows after opening.")
    return risks

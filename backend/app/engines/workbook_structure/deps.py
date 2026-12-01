"""Dependency analysis over the parsed formulas.

* **Sheet edges** with evidence: how many references and formula cells, which ranges are read and
  where the reading formulas sit, plus one example formula.
* **Cell roles** (input / intermediate / output) from a 2-D reference-coverage count per sheet
  (difference arrays: O(references + cells)).
* **Unknown-value propagation**: formulas without a cached value are unknown; a formula that reads
  an unknown cell (directly or transitively) has a cached value that may be stale. Computed to a
  fixpoint with vectorised 2-D prefix sums.
* **Formula families**: formulas sharing one relative (R1C1) form on a sheet; inconsistent
  members of repeated runs.
* **Sheet-level cycles** (strongly connected components). A sheet-level cycle is *not* a circular
  reference: cell-level cycles are verified separately and only claimed when found.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import numpy as np
from openpyxl.utils import get_column_letter as L

from app.models.workbook_structure import (CellRoleCounts, DependencyEdge, FormulaFamily, PropagationPath,
                                           SheetCycle)

from .cells import F_CACHED, F_ERROR, F_MISSING, F_UNRESOLVED, LITERAL, WorkbookData
from .formulas import add_details, ref_cells

MAX_LISTED_FAMILIES = 500


@dataclass
class RefTable:
    """All resolved references as parallel arrays (one row per reference)."""
    formula: np.ndarray   # index into WorkbookData.formulas
    src_sheet: np.ndarray
    tgt_sheet: np.ndarray
    r1: np.ndarray        # clipped to the target's used range, 0-based relative to it
    c1: np.ndarray
    r2: np.ndarray
    c2: np.ndarray
    raw_cells: np.ndarray  # cells read before clipping (performance estimate)


def ref_table(wb: WorkbookData) -> RefTable:
    cols: dict[str, list[int]] = defaultdict(list)
    for fi, f in enumerate(wb.formulas):
        for ref in f.parsed.refs:
            t = wb.sheet_pos[ref.sheet] if ref.sheet is not None else f.sheet
            sd = wb.sheets[t]
            max_row = sd.r0 + sd.rows - 1
            max_col = sd.c0 + sd.cols - 1
            raw = ref_cells(ref, max_row, max_col)
            r1, c1 = max(ref.r1, sd.r0), max(ref.c1, sd.c0)
            r2, c2 = min(ref.r2, max_row), min(ref.c2, max_col)
            cols["formula"].append(fi)
            cols["src"].append(f.sheet)
            cols["tgt"].append(t)
            cols["raw"].append(raw)
            if sd.rows == 0 or r1 > r2 or c1 > c2:
                cols["r1"].append(-1)
                cols["c1"].append(-1)
                cols["r2"].append(-2)
                cols["c2"].append(-2)
            else:
                cols["r1"].append(r1 - sd.r0)
                cols["c1"].append(c1 - sd.c0)
                cols["r2"].append(r2 - sd.r0)
                cols["c2"].append(c2 - sd.c0)

    def arr(key: str) -> np.ndarray:
        return np.asarray(cols.get(key, []), dtype=np.int64)
    return RefTable(arr("formula"), arr("src"), arr("tgt"), arr("r1"), arr("c1"), arr("r2"), arr("c2"), arr("raw"))


def coverage(wb: WorkbookData, rt: RefTable, *, cross_only: bool = False) -> list[np.ndarray]:
    """Per sheet: how many references (only those from other sheets with ``cross_only``) cover each cell."""
    out = []
    for sd in wb.sheets:
        diff = np.zeros((sd.rows + 1, sd.cols + 1), np.int32)
        sel = (rt.tgt_sheet == sd.index) & (rt.r1 >= 0)
        if cross_only:
            sel &= rt.src_sheet != sd.index
        if sel.any():
            r1, c1, r2, c2 = rt.r1[sel], rt.c1[sel], rt.r2[sel], rt.c2[sel]
            np.add.at(diff, (r1, c1), 1)
            np.add.at(diff, (r1, c2 + 1), -1)
            np.add.at(diff, (r2 + 1, c1), -1)
            np.add.at(diff, (r2 + 1, c2 + 1), 1)
        cov = diff.cumsum(axis=0).cumsum(axis=1)[:sd.rows, :sd.cols]
        out.append(cov)
    return out


def cell_roles(wb: WorkbookData, cov: list[np.ndarray]) -> list[CellRoleCounts]:
    out = []
    for sd, c in zip(wb.sheets, cov, strict=True):
        lit = sd.states == LITERAL
        frm = sd.states >= F_CACHED
        read = c > 0
        out.append(CellRoleCounts(input=int((lit & read).sum()), intermediate=int((frm & read).sum()),
                                  output=int((frm & ~read).sum()), unreferenced_literal=int((lit & ~read).sum())))
    return out


def propagate_unknown(wb: WorkbookData, rt: RefTable, max_rounds: int = 200) -> tuple[np.ndarray, int, bool]:
    """Boolean per formula: depends (transitively) on an unknown value. Returns (affected, rounds, converged)."""
    n = len(wb.formulas)
    unknown_cell = [sd.states == F_MISSING for sd in wb.sheets]
    affected = np.zeros(n, bool)
    if n == 0 or rt.formula.size == 0:
        return affected, 0, True
    valid = rt.r1 >= 0
    rounds = 0
    while rounds < max_rounds:
        rounds += 1
        hit = np.zeros(rt.formula.size, bool)
        for sd in wb.sheets:
            sel = np.flatnonzero((rt.tgt_sheet == sd.index) & valid)
            if sel.size == 0 or not unknown_cell[sd.index].any():
                continue
            p = np.zeros((sd.rows + 1, sd.cols + 1), np.int64)
            p[1:, 1:] = unknown_cell[sd.index].cumsum(0).cumsum(1)
            r1, c1, r2, c2 = rt.r1[sel], rt.c1[sel], rt.r2[sel] + 1, rt.c2[sel] + 1
            cnt = p[r2, c2] - p[r1, c2] - p[r2, c1] + p[r1, c1]
            hit[sel] = cnt > 0
        new = np.zeros(n, bool)
        new[rt.formula[hit]] = True
        newly = new & ~affected
        if not newly.any():
            return affected, rounds, True
        affected |= newly
        for fi in np.flatnonzero(newly):
            f = wb.formulas[fi]
            sd = wb.sheets[f.sheet]
            unknown_cell[f.sheet][f.row - sd.r0, f.col - sd.c0] = True
    return affected, rounds, False


def families(wb: WorkbookData) -> tuple[list[FormulaFamily], int, list[tuple[int, int, int]], list[int]]:
    """Families (largest first), inconsistent cells (formula index, expected family, actual family) and
    the example formula index of every listed family. Function lists, flags, depth and token counts are
    computed once per family and shared by its members (they share one relative form)."""
    keys: dict[tuple[int, str], int] = {}
    members: list[list[int]] = []
    for fi, f in enumerate(wb.formulas):
        k = (f.sheet, f.parsed.normalized)
        fam = keys.get(k)
        if fam is None:
            fam = keys[k] = len(members)
            members.append([])
        members[fam].append(fi)
        f.family = fam
    for idxs in members:
        ex = wb.formulas[idxs[0]].parsed
        add_details(ex, wb.formulas[idxs[0]].text)
        for i in idxs[1:]:
            p = wb.formulas[i].parsed
            p.functions, p.volatile, p.dynamic, p.has_structured = ex.functions, ex.volatile, ex.dynamic,                 ex.has_structured
            p.depth, p.tokens = ex.depth, ex.tokens
    # Inconsistency: a formula whose vertical neighbours above and below share a different family,
    # inside a run of at least 3 formulas of that family in the column.
    inconsistent: list[tuple[int, int, int]] = []
    for sd in wb.sheets:
        by_cell = {(wb.formulas[i].row, wb.formulas[i].col): i for i in sd.formulas}
        for (r, c), i in by_cell.items():
            up, down = by_cell.get((r - 1, c)), by_cell.get((r + 1, c))
            if up is None or down is None:
                continue
            fu, fd, fm = wb.formulas[up].family, wb.formulas[down].family, wb.formulas[i].family
            if fu == fd != fm:
                up2, down2 = by_cell.get((r - 2, c)), by_cell.get((r + 2, c))
                if (up2 is not None and wb.formulas[up2].family == fu) or (
                        down2 is not None and wb.formulas[down2].family == fu):
                    inconsistent.append((i, fu, fm))
    order = sorted(range(len(members)), key=lambda k: -len(members[k]))
    out: list[FormulaFamily] = []
    examples: list[int] = []
    for k in order[:MAX_LISTED_FAMILIES]:
        idxs = members[k]
        examples.append(idxs[0])
        ex = wb.formulas[idxs[0]]
        sd = wb.sheets[ex.sheet]
        rows = [wb.formulas[i].row for i in idxs]
        cols = [wb.formulas[i].col for i in idxs]
        rng = f"{L(min(cols))}{min(rows)}:{L(max(cols))}{max(rows)}"
        scanned = 0
        targets = []
        for ref in ex.parsed.refs:
            t = wb.sheets[wb.sheet_pos[ref.sheet]] if ref.sheet else sd
            scanned += ref_cells(ref, t.r0 + t.rows - 1, t.c0 + t.cols - 1)
            if ref.sheet and ref.sheet not in targets and ref.sheet != sd.name:
                targets.append(ref.sheet)
        out.append(FormulaFamily(
            family_id=f"ff:{sd.name}:{k}", sheet=sd.name, normalized=ex.parsed.normalized[:2000],
            example_cell=f"{sd.name}!{L(ex.col)}{ex.row}", example_formula=ex.text[:2000], cell_count=len(idxs),
            ranges=[rng], functions=ex.parsed.functions[:30], complexity=ex.parsed.tokens * max(1, ex.parsed.depth),
            nesting_depth=ex.parsed.depth, cells_scanned_per_eval=scanned, target_sheets=targets))
    return out, len(members), inconsistent, examples


def sheet_edges(wb: WorkbookData, rt: RefTable) -> list[DependencyEdge]:
    groups: dict[tuple[int, int], list[int]] = defaultdict(list)
    cross = np.flatnonzero(rt.src_sheet != rt.tgt_sheet)
    for i in cross:
        groups[(int(rt.tgt_sheet[i]), int(rt.src_sheet[i]))].append(int(i))
    edges = []
    for (tgt, src), refs in groups.items():
        sd_t, sd_s = wb.sheets[tgt], wb.sheets[src]
        fset = sorted({int(rt.formula[i]) for i in refs})
        valid = [i for i in refs if rt.r1[i] >= 0]
        if valid:
            pr = (f"{L(int(rt.c1[valid].min()) + sd_t.c0)}{int(rt.r1[valid].min()) + sd_t.r0}:"
                  f"{L(int(rt.c2[valid].max()) + sd_t.c0)}{int(rt.r2[valid].max()) + sd_t.r0}")
        else:
            pr = "(outside the used range)"
        rows = [wb.formulas[i].row for i in fset]
        cols = [wb.formulas[i].col for i in fset]
        ex = wb.formulas[fset[0]]
        edges.append(DependencyEdge(
            precedent_sheet=sd_t.name, dependent_sheet=sd_s.name, reference_count=len(refs), formula_cells=len(fset),
            precedent_ranges=[pr], dependent_ranges=[f"{L(min(cols))}{min(rows)}:{L(max(cols))}{max(rows)}"],
            example_cell=f"{sd_s.name}!{L(ex.col)}{ex.row}", example_formula=ex.text[:500]))
    edges.sort(key=lambda e: -e.reference_count)
    return edges


def sccs(nodes: list[str], edges: list[DependencyEdge]) -> list[list[str]]:
    """Tarjan's strongly connected components with more than one sheet (iterative)."""
    adj: dict[str, list[str]] = defaultdict(list)
    for e in edges:
        adj[e.precedent_sheet].append(e.dependent_sheet)
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on: set[str] = set()
    stack: list[str] = []
    out: list[list[str]] = []
    counter = 0
    for start in nodes:
        if start in index:
            continue
        work = [(start, 0)]
        while work:
            v, i = work.pop()
            if i == 0:
                index[v] = low[v] = counter
                counter += 1
                stack.append(v)
                on.add(v)
            recurse = False
            for j in range(i, len(adj[v])):
                w = adj[v][j]
                if w not in index:
                    work.append((v, j + 1))
                    work.append((w, 0))
                    recurse = True
                    break
                if w in on:
                    low[v] = min(low[v], index[w])
            if recurse:
                continue
            if low[v] == index[v]:
                comp = []
                while True:
                    w = stack.pop()
                    on.discard(w)
                    comp.append(w)
                    if w == v:
                        break
                if len(comp) > 1:
                    out.append(sorted(comp))
            if work:
                u = work[-1][0]
                low[u] = min(low[u], low[v])
    return out


def sheet_cycles(nodes: list[str], edges: list[DependencyEdge]) -> list[SheetCycle]:
    return [SheetCycle(sheets=c, note="These sheets read each other's cells (a sheet-level loop). This is not by "
                                      "itself a circular reference: the cells involved may be different.")
            for c in sccs(nodes, edges)]


def propagation_paths(sources: list[str], sinks: list[str], edges: list[DependencyEdge],
                      max_paths: int = 12) -> list[PropagationPath]:
    """Simple paths from input/configuration sheets to output/dashboard sheets, strongest edges first."""
    adj: dict[str, list[DependencyEdge]] = defaultdict(list)
    for e in edges:
        adj[e.precedent_sheet].append(e)
    for v in adj.values():
        v.sort(key=lambda e: -e.reference_count)
    sink_set = set(sinks)
    paths: list[PropagationPath] = []
    for s in sources:
        stack = [(s, [s], 10**12)]
        found = 0
        while stack and found < 3 and len(paths) < max_paths:
            v, path, weakest = stack.pop()
            if v in sink_set and len(path) > 1:
                paths.append(PropagationPath(
                    sheets=path, weakest_edge_references=weakest,
                    explanation=" -> ".join(path) + ": a change on '" + path[0] + "' is read by formulas on '"
                                + path[1] + "'" + ("".join(f", then on '{p}'" for p in path[2:]))
                                + " (derived from formula references, not from sheet names)."))
                found += 1
                continue
            if len(path) >= 6:
                continue
            for e in reversed(adj[v][:6]):
                if e.dependent_sheet not in path:
                    stack.append((e.dependent_sheet, path + [e.dependent_sheet], min(weakest, e.reference_count)))
    return paths


def cell_cycles(wb: WorkbookData, rt: RefTable, budget_cells: int = 60_000_000) -> str:
    """Verify cell-level circular references on the formula-to-formula graph (Kahn's algorithm:
    a cycle exists iff some formulas can never be ordered). Returns 'found', 'none_found' or
    'not_analysed' (graph larger than the budget)."""
    n = len(wb.formulas)
    if n == 0 or rt.formula.size == 0:
        return "none_found"
    pos = []
    for sd in wb.sheets:
        m = np.full((sd.rows, sd.cols), -1, np.int64)
        for fi in sd.formulas:
            f = wb.formulas[fi]
            m[f.row - sd.r0, f.col - sd.c0] = fi
        pos.append(m)
    srcs: list[np.ndarray] = []
    dsts: list[np.ndarray] = []
    valid = rt.r1 >= 0
    single = valid & (rt.r1 == rt.r2) & (rt.c1 == rt.c2)
    for sd in wb.sheets:
        sel = np.flatnonzero(single & (rt.tgt_sheet == sd.index))
        if sel.size:
            pre = pos[sd.index][rt.r1[sel], rt.c1[sel]]
            ok = pre >= 0
            srcs.append(pre[ok])
            dsts.append(rt.formula[sel][ok])
    spent = 0
    for i in np.flatnonzero(valid & ~single).tolist():
        m = pos[int(rt.tgt_sheet[i])][rt.r1[i]:rt.r2[i] + 1, rt.c1[i]:rt.c2[i] + 1]
        spent += m.size
        if spent > budget_cells:
            return "not_analysed"
        pre = m[m >= 0]
        if pre.size:
            srcs.append(pre)
            dsts.append(np.full(pre.size, rt.formula[i], np.int64))
    if not srcs:
        return "none_found"
    src = np.concatenate(srcs)
    dst = np.concatenate(dsts)
    if np.any(src == dst):
        return "found"
    order = np.argsort(src, kind="stable")
    src, dst = src[order], dst[order]
    starts = np.searchsorted(src, np.arange(n + 1))
    indeg = np.bincount(dst, minlength=n)
    queue = list(np.flatnonzero(indeg == 0).tolist())
    removed = 0
    while queue:
        v = queue.pop()
        removed += 1
        nb = dst[starts[v]:starts[v + 1]]
        if nb.size:
            np.subtract.at(indeg, nb, 1)
            queue.extend(np.unique(nb[indeg[nb] == 0]).tolist())
    return "none_found" if removed == n else "found"


def state_flags(wb: WorkbookData) -> dict[str, int]:
    out = defaultdict(int)
    for sd in wb.sheets:
        out["errors"] += int((sd.states == F_ERROR).sum())
        out["unresolved"] += int((sd.states == F_UNRESOLVED).sum())
    return dict(out)

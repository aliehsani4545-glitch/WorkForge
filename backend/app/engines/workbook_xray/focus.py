"""Focused, cell-level analysis of chosen sheets or ranges from the stored dependency index (Workbook X-Ray).

The main analysis keeps every formula-to-formula dependency but represents large ranges as single nodes once its
expansion budget is used up, so the constant and empty cells inside them are not listed one by one. A focused
analysis answers, for the cells the user chooses, exactly and without any budget:

* upstream: every formula cell the target depends on (transitively), by sheet, and how many of them have no cached
  value or a dynamic reference;
* downstream: every formula cell that depends on the target;
* unknown values: which target cells depend on a formula without a cached value (never treated as 0);
* inputs: the distinct formula, constant and empty cells the target's formulas read directly, every cell of every
  range included.

How: the index stores each formula's reference *areas*. A two-level graph links a formula to the formulas it reads
directly (single-cell references) and to each distinct area it reads; an area links to the formula cells inside it.
Closures over this graph are exact. The workbook is never opened: the caller checks that the file still has the hash
of the X-Ray the index belongs to.

Coverage is counted in distinct formula cells of the targets: *analysed* (finished unit, no dynamic or unresolved
reference upstream), *approximate* (finished unit, but a dynamic or unresolved reference upstream may hide
dependencies) and *not analysed* (unit not run yet). The three always add up to the targets' formula cells. Work is
split into units of ``unit_size`` formula cells; every finished unit is returned through ``on_unit`` so the caller
can save it, and a later run skips the units it already has.
"""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from app.core.errors import ValidationFailed
from app.models.xray import FocusCoverage, FocusInputs, FocusUnit, XRayFocusRequest

from .index import (FLAG_DYNAMIC, FLAG_UNRESOLVED, MAX_COL, MAX_ROW, ROW_MASK, SHEET_SHIFT, STATE_CODES, XRayIndex,
                    addr, key, parse_target)

CancelCheck = Callable[[], None] | None
Progress = Callable[[float, str], None] | None
COL_MASK = (1 << 14) - 1
CANCEL_EVERY = 2_000
METHOD = ("Answered from the stored dependency index of this X-Ray, without opening the workbook and without an "
          "expansion budget. Each formula links to the formulas it reads directly and to every distinct range it "
          "reads; a range links to every formula cell inside it, so upstream and downstream closures are exact for "
          "static references. Dynamic references (INDIRECT, OFFSET), defined names that are not static ranges, "
          "unresolved structured references and other workbooks are not in the index: cells whose upstream contains "
          "one are counted as approximate. Unknown values are cached values that are missing, never 0. Inputs count "
          "distinct cells read directly, every cell of every range included.")


@dataclass
class FocusGraph:
    n: int                      # formula nodes 0..n-1; area nodes n..n+len(areas)-1
    up_ptr: np.ndarray          # node -> nodes it reads
    up_nbr: np.ndarray
    down_ptr: np.ndarray        # node -> nodes that read it
    down_nbr: np.ndarray
    areas: np.ndarray           # (A, 5): sheet, c1, r1, c2, r2
    single_ptr: np.ndarray      # formula -> keys of single cells it reads (any kind)
    single_keys: np.ndarray
    f_colmajor: np.ndarray      # formula keys as sheet | col | row (sorted) for column-interval counts
    c_colmajor: np.ndarray
    depends_unknown: np.ndarray  # bool per formula: reachable from a formula without a cached value
    tainted: np.ndarray          # bool per formula: it or its upstream has a dynamic / unresolved reference
    sheet_of: np.ndarray


def _colmajor(keys: np.ndarray) -> np.ndarray:
    sheet = keys >> SHEET_SHIFT
    row = (keys >> 14) & ROW_MASK
    col = keys & COL_MASK
    return np.sort((sheet << 35) | (col << 21) | row)


def _csr(src: np.ndarray, dst: np.ndarray, n_nodes: int) -> tuple[np.ndarray, np.ndarray]:
    order = np.argsort(src, kind="stable")
    ptr = np.zeros(n_nodes + 1, dtype=np.int64)
    np.cumsum(np.bincount(src, minlength=n_nodes), out=ptr[1:])
    return ptr, dst[order].astype(np.int32)


def _gather(ptr: np.ndarray, nbr: np.ndarray, nodes: np.ndarray) -> np.ndarray:
    """Concatenated neighbour lists of ``nodes`` in a CSR graph."""
    nodes = np.asarray(nodes, dtype=np.int64)
    lo, hi = ptr[nodes], ptr[nodes + 1]
    lens = hi - lo
    total = int(lens.sum())
    if total == 0:
        return np.zeros(0, dtype=nbr.dtype)
    return nbr[np.repeat(lo - np.concatenate([[0], np.cumsum(lens)[:-1]]), lens) + np.arange(total)]


def closure(start: np.ndarray, ptr: np.ndarray, nbr: np.ndarray, n_nodes: int,
            cancel_check: CancelCheck = None) -> np.ndarray:
    """Boolean mask of every node reachable from ``start`` (``start`` included)."""
    seen = np.zeros(n_nodes, dtype=bool)
    start = np.asarray(start, dtype=np.int64)
    seen[start] = True
    frontier = start
    while len(frontier):
        if cancel_check is not None:
            cancel_check()
        nb = _gather(ptr, nbr, frontier)
        if len(nb) == 0:
            break
        nb = np.unique(nb)
        nb = nb[~seen[nb]]
        seen[nb] = True
        frontier = nb.astype(np.int64)
    return seen


def build_graph(idx: XRayIndex, cancel_check: CancelCheck = None, progress: Progress = None) -> FocusGraph:
    fk = idx.f_keys
    n = len(fk)

    def report(fraction: float, message: str) -> None:
        if progress is not None:
            progress(fraction, message)

    report(0.0, "Linking references to formula cells")
    src_pos = np.searchsorted(fk, idx.r_src).astype(np.int64)
    single = (idx.r_c1 == idx.r_c2) & (idx.r_r1 == idx.r_r2)
    s_keys = ((idx.r_sheet[single].astype(np.int64) << SHEET_SHIFT) | (idx.r_r1[single].astype(np.int64) << 14)
              | idx.r_c1[single].astype(np.int64))
    s_src = src_pos[single]
    p = np.minimum(np.searchsorted(fk, s_keys), max(n - 1, 0))
    is_f = (fk[p] == s_keys) if n else np.zeros(len(s_keys), dtype=bool)
    e_src, e_dst = [s_src[is_f]], [p[is_f].astype(np.int64)]
    order = np.argsort(s_src, kind="stable")
    single_keys = s_keys[order]                     # full int64 keys, grouped by reading formula
    single_ptr = np.zeros(n + 1, dtype=np.int64)
    np.cumsum(np.bincount(s_src, minlength=n), out=single_ptr[1:])

    multi = ~single
    areas_all = np.stack([idx.r_sheet[multi], idx.r_c1[multi], idx.r_r1[multi], idx.r_c2[multi], idx.r_r2[multi]],
                         axis=1).astype(np.int64)
    if len(areas_all):
        areas, inv = np.unique(areas_all, axis=0, return_inverse=True)
        inv = inv.reshape(-1)
    else:
        areas, inv = np.zeros((0, 5), dtype=np.int64), np.zeros(0, dtype=np.int64)
    a_n = len(areas)
    e_src.append(src_pos[multi])
    e_dst.append(n + inv.astype(np.int64))
    cols = fk & COL_MASK
    a_src: list[np.ndarray] = []
    a_dst: list[np.ndarray] = []
    for a, (si, c1, r1, c2, r2) in enumerate(areas):
        if cancel_check is not None and a % CANCEL_EVERY == 0:
            cancel_check()
            report(0.1 + 0.6 * a / max(a_n, 1), f"Expanding ranges ({a:,} of {a_n:,})")
        lo = np.searchsorted(fk, key(int(si), int(r1), 0))
        hi = np.searchsorted(fk, key(int(si), int(r2) + 1, 0)) if r2 < MAX_ROW else \
            np.searchsorted(fk, (int(si) + 1) << SHEET_SHIFT)
        if hi <= lo:
            continue
        c = cols[lo:hi]
        sel = np.nonzero((c >= c1) & (c <= c2))[0]
        if len(sel):
            a_src.append(np.full(len(sel), n + a, dtype=np.int64))
            a_dst.append(sel + lo)
    e_src.extend(a_src)
    e_dst.extend(a_dst)
    report(0.75, "Building the dependency graph")
    n_nodes = n + a_n
    src = np.concatenate(e_src) if e_src else np.zeros(0, dtype=np.int64)
    dst = np.concatenate(e_dst) if e_dst else np.zeros(0, dtype=np.int64)
    pair = np.unique(src * n_nodes + dst)
    src, dst = pair // max(n_nodes, 1), pair % max(n_nodes, 1)
    up_ptr, up_nbr = _csr(src, dst, n_nodes)
    down_ptr, down_nbr = _csr(dst, src, n_nodes)
    if cancel_check is not None:
        cancel_check()
    report(0.85, "Propagating unknown values and dynamic references")
    missing = np.nonzero(idx.f_state == STATE_CODES.index("missing_cache"))[0]
    first = np.unique(_gather(down_ptr, down_nbr, missing))   # one step: cells that read an unknown
    depends_unknown = closure(first, down_ptr, down_nbr, n_nodes, cancel_check)[:n] if len(first) else \
        np.zeros(n, dtype=bool)
    dyn = np.nonzero((idx.f_flags & (FLAG_DYNAMIC | FLAG_UNRESOLVED)) != 0)[0]
    tainted = closure(dyn, down_ptr, down_nbr, n_nodes, cancel_check)[:n] if len(dyn) else np.zeros(n, dtype=bool)
    report(1.0, "Dependency graph ready")
    return FocusGraph(n=n, up_ptr=up_ptr, up_nbr=up_nbr, down_ptr=down_ptr, down_nbr=down_nbr, areas=areas,
                      single_ptr=single_ptr, single_keys=single_keys, f_colmajor=_colmajor(fk),
                      c_colmajor=_colmajor(idx.c_keys), depends_unknown=depends_unknown, tainted=tainted,
                      sheet_of=(fk >> SHEET_SHIFT).astype(np.int32))


# ---------------------------------------------------------------- targets and units
@dataclass
class UnitPlan:
    unit_id: str
    target: str
    sheet: str
    positions: np.ndarray


def resolve_targets(idx: XRayIndex, targets: list[str]) -> list[tuple[str, int, tuple[int, int, int, int]]]:
    """(label as resolved, sheet index, (c1, r1, c2, r2)) per target; a bare sheet name means the whole sheet."""
    lower = {s.lower(): i for i, s in enumerate(idx.sheets)}
    out = []
    for t in targets:
        text = t.strip()
        bare = text[1:-1].replace("''", "'") if len(text) >= 2 and text[0] == text[-1] == "'" else text
        if bare.lower() in lower:
            si, b = lower[bare.lower()], (1, 1, MAX_COL - 1, MAX_ROW)
        else:
            parsed = parse_target(text, idx.sheets)
            if parsed is None:
                raise ValidationFailed(f"Not a sheet or range of this workbook: {t!r}", code="invalid_target",
                                       details={"target": t})
            si, b = parsed
        c1, r1, c2, r2 = b
        out.append((f"{idx.sheets[si]}!{addr(r1, c1)}:{addr(r2, min(c2, MAX_COL - 1))}", si, b))
    return out


def positions_in(idx: XRayIndex, si: int, bounds: tuple[int, int, int, int]) -> np.ndarray:
    c1, r1, c2, r2 = bounds
    fk = idx.f_keys
    lo = np.searchsorted(fk, key(si, r1, 0))
    hi = np.searchsorted(fk, key(si, r2 + 1, 0)) if r2 < MAX_ROW else np.searchsorted(fk, (si + 1) << SHEET_SHIFT)
    c = fk[lo:hi] & COL_MASK
    return (np.nonzero((c >= c1) & (c <= c2))[0] + lo).astype(np.int64)


def plan_units(idx: XRayIndex, request: XRayFocusRequest) -> tuple[list[str], list[UnitPlan], np.ndarray]:
    """(resolved targets, units, mask of distinct target formula cells)."""
    resolved = resolve_targets(idx, request.targets)
    units: list[UnitPlan] = []
    mask = np.zeros(len(idx.f_keys), dtype=bool)
    for ti, (label, si, b) in enumerate(resolved):
        pos = positions_in(idx, si, b)
        mask[pos] = True
        for ci, start in enumerate(range(0, len(pos), request.unit_size)):
            units.append(UnitPlan(f"{ti}:{ci}", label, idx.sheets[si], pos[start:start + request.unit_size]))
    return [r[0] for r in resolved], units, mask


# ---------------------------------------------------------------- one unit
def _cell(idx: XRayIndex, k: int) -> str:
    return f"{idx.sheets[k >> SHEET_SHIFT]}!{addr((k >> 14) & ROW_MASK, k & COL_MASK)}"


def _count_sorted(arr: np.ndarray, lo: int, hi: int) -> int:
    return int(np.searchsorted(arr, hi, "right") - np.searchsorted(arr, lo, "left"))


def _inputs(g: FocusGraph, positions: np.ndarray, area_ids: np.ndarray) -> FocusInputs:
    """Distinct cells read directly: per (sheet, column) the union of row intervals of every range and single cell."""
    intervals: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    for si, c1, r1, c2, r2 in g.areas[area_ids]:
        for c in range(int(c1), int(c2) + 1):
            intervals[(int(si), c)].append((int(r1), int(r2)))
    for k in np.unique(_gather(g.single_ptr, g.single_keys, positions)):
        k = int(k)
        intervals[(k >> SHEET_SHIFT, k & COL_MASK)].append(((k >> 14) & ROW_MASK, (k >> 14) & ROW_MASK))
    cells = formulas = constants = 0
    for (si, c), iv in intervals.items():
        iv.sort()
        merged: list[list[int]] = []
        for a, b in iv:
            if merged and a <= merged[-1][1] + 1:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        base = (si << 35) | (c << 21)
        for a, b in merged:
            cells += b - a + 1
            formulas += _count_sorted(g.f_colmajor, base | a, base | b)
            constants += _count_sorted(g.c_colmajor, base | a, base | b)
    return FocusInputs(formula_cells=formulas, constant_cells=constants, empty_cells=cells - formulas - constants,
                       ranges_read=int(len(area_ids)))


def _by_sheet(idx: XRayIndex, g: FocusGraph, mask: np.ndarray) -> dict[str, int]:
    counts = np.bincount(g.sheet_of[mask], minlength=len(idx.sheets))
    return {idx.sheets[i]: int(c) for i, c in enumerate(counts) if c}


def analyze_unit(idx: XRayIndex, g: FocusGraph, unit: UnitPlan, request: XRayFocusRequest,
                 cancel_check: CancelCheck = None) -> FocusUnit:
    started = time.perf_counter()
    pos = unit.positions
    n, n_nodes, limit = g.n, len(g.up_ptr) - 1, request.list_limit
    in_unit = np.zeros(n, dtype=bool)
    in_unit[pos] = True
    keys = idx.f_keys

    def examples(mask: np.ndarray) -> list[str]:
        return [_cell(idx, int(k)) for k in keys[np.nonzero(mask)[0][:limit]]] if limit else []

    up_n = up_missing = None
    up_sheets: dict[str, int] = {}
    up_dyn: list[str] = []
    if request.direction in ("upstream", "both"):
        up = closure(pos, g.up_ptr, g.up_nbr, n_nodes, cancel_check)[:n]
        dyn_up = up & ((idx.f_flags & (FLAG_DYNAMIC | FLAG_UNRESOLVED)) != 0)
        up &= ~in_unit
        up_n, up_sheets = int(up.sum()), _by_sheet(idx, g, up)
        up_missing = int(np.sum(up & (idx.f_state == STATE_CODES.index("missing_cache"))))
        up_dyn = examples(dyn_up)
    down_n = None
    down_sheets: dict[str, int] = {}
    down_ex: list[str] = []
    if request.direction in ("downstream", "both"):
        down = closure(pos, g.down_ptr, g.down_nbr, n_nodes, cancel_check)[:n] & ~in_unit
        down_n, down_sheets, down_ex = int(down.sum()), _by_sheet(idx, g, down), examples(down)
    direct = _gather(g.up_ptr, g.up_nbr, pos)
    area_ids = np.unique(direct[direct >= n]) - n
    dep = np.zeros(n, dtype=bool)
    dep[pos] = g.depends_unknown[pos]
    first, last = int(keys[pos[0]]), int(keys[pos[-1]])
    return FocusUnit(
        unit_id=unit.unit_id, target=unit.target, sheet=unit.sheet,
        area=f"{_cell(idx, first)}:{addr((last >> 14) & ROW_MASK, last & COL_MASK)}", formula_cells=int(len(pos)),
        approximate_cells=int(g.tainted[pos].sum()),
        missing_cache_cells=int(np.sum(idx.f_state[pos] == STATE_CODES.index("missing_cache"))),
        depends_on_unknown_cells=int(dep.sum()), depends_on_unknown_examples=examples(dep),
        depends_on_unknown_with_cache=int(np.sum(dep[pos] & (idx.f_state[pos] != STATE_CODES.index("missing_cache")))),
        upstream_formulas=up_n, upstream_by_sheet=up_sheets, upstream_missing_cache=up_missing,
        upstream_dynamic_examples=up_dyn, downstream_formulas=down_n, downstream_by_sheet=down_sheets,
        downstream_examples=down_ex, inputs=_inputs(g, pos, area_ids), seconds=round(time.perf_counter() - started, 3))


# ---------------------------------------------------------------- run and coverage
def coverage(idx: XRayIndex, g: FocusGraph, units: list[UnitPlan], done: set[str], target_mask: np.ndarray
             ) -> FocusCoverage:
    done_mask = np.zeros(len(idx.f_keys), dtype=bool)
    for u in units:
        if u.unit_id in done:
            done_mask[u.positions] = True
    total = int(target_mask.sum())
    analysed = int(np.sum(target_mask & done_mask & ~g.tainted))
    approximate = int(np.sum(target_mask & done_mask & g.tainted))
    not_analysed = int(np.sum(target_mask & ~done_mask))
    assert analysed + approximate + not_analysed == total
    n_done = sum(1 for u in units if u.unit_id in done)
    frac = (analysed + approximate) / total if total else 1.0
    parts = [f"{total:,} distinct formula cells in the targets: {analysed:,} analysed at cell level"]
    if approximate:
        parts.append(f"{approximate:,} approximate (a dynamic or unresolved reference upstream may hide "
                     "dependencies)")
    if not_analysed:
        parts.append(f"{not_analysed:,} not analysed yet ({len(units) - n_done:,} of {len(units):,} units left; "
                     "resume to continue)")
    outside = len(idx.f_keys) - total
    text = "; ".join(parts) + (f". {outside:,} formula cells of the workbook are outside the targets (covered by the "
                               "main X-Ray, not by this focused analysis)." if outside else ".")
    return FocusCoverage(target_formula_cells=total, analysed=analysed, approximate=approximate,
                         not_analysed=not_analysed, units_total=len(units), units_done=n_done,
                         fraction_analysed=round(frac, 6), workbook_formula_cells=len(idx.f_keys),
                         outside_targets=outside, explanation=text)


def run_units(idx: XRayIndex, g: FocusGraph, units: list[UnitPlan], request: XRayFocusRequest, done: set[str],
              on_unit: Callable[[FocusUnit], None], cancel_check: CancelCheck = None, progress: Progress = None
              ) -> None:
    """Analyse every unit not in ``done``, in order; ``on_unit`` receives each finished unit (save it there)."""
    todo = [u for u in units if u.unit_id not in done]
    for i, u in enumerate(todo):
        if cancel_check is not None:
            cancel_check()
        if progress is not None:
            progress(i / max(len(todo), 1), f"Unit {i + 1:,} of {len(todo):,}: {u.target} ({len(u.positions):,} "
                                            "formula cells)")
        on_unit(analyze_unit(idx, g, u, request, cancel_check))


def unknown_summary(idx: XRayIndex, g: FocusGraph) -> tuple[int, int]:
    """(formula cells depending on an unknown value, of those with a cached value) for the whole workbook."""
    has_cache = idx.f_state != STATE_CODES.index("missing_cache")
    return int(g.depends_unknown.sum()), int(np.sum(g.depends_unknown & has_cache))


__all__ = ["METHOD", "FocusGraph", "UnitPlan", "build_graph", "closure", "coverage", "plan_units", "positions_in",
           "resolve_targets", "run_units", "unknown_summary"]

"""Static dependency graph (networkx DiGraph) and cycle detection.

Nodes are qualified addresses ``'Sheet!A1'`` (sheet title as in the workbook,
unquoted). Edges point from a formula cell to each precedent.

* Single cells become cell nodes.
* Ranges with at most ``range_expansion_limit`` cells are expanded into cell
  nodes, as long as the global ``MAX_EXPANDED_CELLS`` budget lasts.
* Larger ranges (and whole rows / columns) are kept as one range node
  ``'Sheet!A1:B20000'``. To keep cycle detection sound, a range node gets
  edges to every *formula* cell inside it (found by bisecting a per-column
  index), so ``=SUM(A:A)`` in ``A1`` is still a cycle (through the range node).
* Named references are resolved to their static destinations; structured
  references to the table area they name (``Table[Col]``, ``[@Col]``,
  ``#All``/``#Data``/``#Headers``/``#Totals``/``#This Row``) when possible.
* External references become leaf nodes ``'[book]Sheet!A1'``.
* Dynamic references (INDIRECT/OFFSET) cannot be resolved; the graph is then
  marked incomplete.

Cycles: one representative cycle per non-trivial strongly connected component
(size > 1, or a self-loop), found with ``nx.find_cycle`` on the component
subgraph and rotated to start at its smallest node. Components are processed in
sorted order and at most ``max_cycles`` are reported. An SCC can contain more
cycles than the one reported; every cell on any cycle is in some reported SCC
unless the list is truncated.
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from dataclasses import dataclass, field

import networkx as nx
from openpyxl.utils import get_column_letter, range_boundaries

from app.models.xray import DependencyCycle, DependencyGraphSummary, RangeNodeInfo

from .references import MAX_COL, MAX_ROW, ParsedRef

MAX_EXPANDED_CELLS = 500_000
_STRUCT_ITEM_RE = re.compile(r"\[([^\[\]]*)\]")


def addr(row: int, col: int) -> str:
    return f"{get_column_letter(min(col, MAX_COL))}{row}"


@dataclass
class TableInfo:
    name: str
    sheet: str
    min_col: int
    min_row: int
    max_col: int
    max_row: int
    columns: list[str]
    header_rows: int
    totals_rows: int


@dataclass
class Area:
    sheet: str          # canonical title, or external label for external areas
    bounds: tuple[int, int, int, int] | None   # (c1, r1, c2, r2); None for opaque external targets
    external: bool = False
    label: str | None = None


@dataclass
class WorkbookModel:
    """Workbook facts needed for resolution (keys lower-case)."""

    sheets: dict[str, str] = field(default_factory=dict)                 # lower -> title
    sheet_order: list[str] = field(default_factory=list)
    # name -> [(sheet, coord)]; [] for constants, None for names that are not statically resolvable
    workbook_names: dict[str, list[tuple[str, str]] | None] = field(default_factory=dict)
    sheet_names: dict[str, dict[str, list[tuple[str, str]] | None]] = field(default_factory=dict)
    tables: dict[str, TableInfo] = field(default_factory=dict)

    def canonical(self, sheet: str | None) -> str | None:
        return None if sheet is None else self.sheets.get(sheet.lower())

    def name_destinations(self, name: str, formula_sheet: str, target_sheet: str | None
                          ) -> tuple[bool, list[tuple[str, str]] | None]:
        """(defined?, destinations). Destinations are None for names that are not static ranges/constants.

        Sheet scope (the prefixed sheet, else the formula's sheet) wins over workbook scope; a
        sheet-qualified reference to a workbook-scope name falls back to the workbook name.
        """
        key = name.lower()
        scope = (target_sheet or formula_sheet).lower()
        if key in self.sheet_names.get(scope, {}):
            return True, self.sheet_names[scope][key]
        if key in self.workbook_names:
            return True, self.workbook_names[key]
        return False, None

    def sheet_span(self, sheet: str) -> list[str] | None:
        """Canonical sheets of 'A' or a 3D span 'A:C' (workbook order); None if any end is missing."""
        if ":" in sheet and sheet.lower() not in self.sheets:
            a, _, b = sheet.partition(":")
            ca, cb = self.canonical(a), self.canonical(b)
            if ca is None or cb is None:
                return None
            ia, ib = sorted((self.sheet_order.index(ca), self.sheet_order.index(cb)))
            return self.sheet_order[ia:ib + 1]
        c = self.canonical(sheet)
        return None if c is None else [c]


def _table_area(ref: ParsedRef, formula_sheet: str, row: int, col: int, wb: WorkbookModel) -> Area | None:
    raw = ref.target or ref.raw
    tname, _, spec = raw.partition("[")
    spec = "[" + spec if spec else ""
    table: TableInfo | None = None
    if tname:
        table = wb.tables.get(tname.lower())
    else:
        for t in wb.tables.values():
            if t.sheet == formula_sheet and t.min_row <= row <= t.max_row and t.min_col <= col <= t.max_col:
                table = t
                break
    if table is None:
        return None
    inner = spec[1:-1] if spec.startswith("[") and spec.endswith("]") else ""
    this_row = inner.startswith("@")
    if this_row:
        inner = inner[1:]
    items = _STRUCT_ITEM_RE.findall(inner) if "[" in inner else ([inner] if inner else [])
    specials = {i.strip().lower() for i in items if i.strip().startswith("#")}
    cols = [i for i in items if not i.strip().startswith("#")]
    data_r1 = table.min_row + table.header_rows
    data_r2 = table.max_row - table.totals_rows
    if "#this row" in specials or this_row:
        if not (data_r1 <= row <= data_r2):
            return None
        r1 = r2 = row
    elif "#all" in specials:
        r1, r2 = table.min_row, table.max_row
    elif specials == {"#headers"}:
        if not table.header_rows:
            return None
        r1, r2 = table.min_row, data_r1 - 1
    elif specials == {"#totals"}:
        if not table.totals_rows:
            return None
        r1, r2 = data_r2 + 1, table.max_row
    elif specials - {"#data"}:
        return None   # combinations like [#Headers],[#Data] are not resolved
    else:
        r1, r2 = data_r1, data_r2
    lowered = [c.lower() for c in table.columns]
    if not cols:
        c1, c2 = table.min_col, table.max_col
    else:
        try:
            idx = [lowered.index(c.strip().lower()) for c in cols]
        except ValueError:
            return None
        c1, c2 = table.min_col + min(idx), table.min_col + max(idx)
    if r2 < r1:
        return None
    return Area(table.sheet, (c1, r1, c2, r2))


def resolve(ref: ParsedRef, formula_sheet: str, row: int, col: int, wb: WorkbookModel
            ) -> tuple[list[Area], str | None]:
    """Static areas a reference points to, plus an incompleteness reason if unresolved."""
    if ref.kind == "error":
        return [], None
    if ref.kind == "external":
        label = f"[{ref.external_workbook}]{ref.sheet or ''}"
        return [Area(label, ref.bounds(), external=True, label=f"{label}!{ref.target}")], None
    if ref.kind == "structured":
        area = _table_area(ref, formula_sheet, row, col, wb)
        return ([area], None) if area else ([], "structured references that could not be resolved")
    if ref.kind == "named":
        defined, dests = wb.name_destinations(ref.target or ref.raw, formula_sheet,
                                              wb.canonical(ref.sheet) if ref.sheet else None)
        if not defined:
            return [], None  # undefined name: reported as a broken reference
        if dests is None:
            return [], "defined names whose targets cannot be resolved statically (formulas, OFFSET/INDIRECT, "                        "names referring to names)"
        areas: list[Area] = []
        for dsheet, coord in dests:
            if dsheet.startswith("["):
                areas.append(Area(dsheet, None, external=True, label=f"{dsheet}!{coord.replace('$', '')}"))
                continue
            cs = wb.canonical(dsheet)
            if cs is None:
                continue
            try:
                c1, r1, c2, r2 = range_boundaries(coord.replace("$", ""))
            except (ValueError, TypeError):
                continue
            areas.append(Area(cs, (c1 or 1, r1 or 1, c2 or MAX_COL, r2 or MAX_ROW)))
        return areas, None
    bounds = ref.bounds()
    if bounds is None or ref.out_of_bounds:
        return [], None
    sheets = wb.sheet_span(ref.sheet) if ref.sheet else [formula_sheet]
    if sheets is None:
        return [], None  # missing sheet: reported as a broken reference
    return [Area(s, bounds) for s in sheets], None


class DependencyGraphBuilder:
    def __init__(self, formula_index: dict[str, dict[int, list[int]]], range_expansion_limit: int,
                 cancel_check: Callable[[], None] | None = None,
                 max_expanded_cells: int = MAX_EXPANDED_CELLS,
                 priority_areas: list[tuple[str, tuple[int, int, int, int]]] | None = None,
                 used_extent: dict[str, tuple[int, int]] | None = None) -> None:
        """``used_extent``: sheet -> (last used row, last used column). A priority range reserves budget only for
        its cells inside the used range, so a whole-column priority ('Calc!A:C') does not take the entire budget
        from every other range."""
        self.g: nx.DiGraph = nx.DiGraph()
        self.formula_index = formula_index   # sheet -> col -> sorted formula rows
        self.limit = range_expansion_limit
        self.max_expanded = max_expanded_cells
        self.priority = list(priority_areas or [])
        reserved = 0
        for ps, (c1, r1, c2, r2) in self.priority:
            if used_extent is not None:
                last_row, last_col = used_extent.get(ps, (0, 0))
                r2, c2 = min(r2, last_row), min(c2, last_col)
            if r2 >= r1 and c2 >= c1:
                reserved += (c2 - c1 + 1) * (r2 - r1 + 1)
        self.reserved = min(reserved, max_expanded_cells)
        self.budget = max_expanded_cells - self.reserved
        self.cancel_check = cancel_check
        self.range_nodes: set[str] = set()
        self.range_info: dict[str, dict] = {}
        self.priority_hits: set[int] = set()
        self.expanded_cells = 0
        self.budget_exhausted = False
        self.formula_nodes = 0
        self.reasons: dict[str, None] = {}
        self._ops = 0

    def add_reason(self, reason: str) -> None:
        self.reasons.setdefault(reason, None)

    def add_formula(self, node: str) -> None:
        self.g.add_node(node)
        self.formula_nodes += 1

    def _tick(self, n: int = 1) -> None:
        self._ops += n
        if self._ops >= 20_000:
            self._ops = 0
            if self.cancel_check is not None:
                self.cancel_check()

    def _priority_index(self, sheet: str, bounds: tuple[int, int, int, int]) -> int | None:
        c1, r1, c2, r2 = bounds
        for i, (ps, (pc1, pr1, pc2, pr2)) in enumerate(self.priority):
            if ps == sheet and pc1 <= c1 and pr1 <= r1 and c2 <= pc2 and r2 <= pr2:
                return i
        return None

    def add_area(self, src: str, area: Area) -> None:
        if area.external or area.bounds is None:
            self.g.add_edge(src, area.label or area.sheet)
            return
        c1, r1, c2, r2 = area.bounds
        size = (c2 - c1 + 1) * (r2 - r1 + 1)
        if size == 1:
            self.g.add_edge(src, f"{area.sheet}!{addr(r1, c1)}")
            self._tick()
            return
        sheet = area.sheet
        rnode = f"{sheet}!{addr(r1, c1)}:{addr(r2, c2)}"
        if rnode in self.range_info:   # same range already kept as one node: reuse it
            self.range_info[rnode]["refs"] += 1
            self.g.add_edge(src, rnode)
            return
        pidx = self._priority_index(sheet, area.bounds) if self.priority else None
        expand = False
        if pidx is not None and size <= self.reserved + self.budget:
            take = min(size, self.reserved)        # reserved cells first, then the general budget
            self.reserved -= take
            self.budget -= size - take
            self.priority_hits.add(pidx)
            expand = True
        elif size <= self.limit and size <= self.budget:
            self.budget -= size
            expand = True
        if expand:
            self.expanded_cells += size
            self.g.add_edges_from((src, f"{sheet}!{addr(r, c)}")
                                  for r in range(r1, r2 + 1) for c in range(c1, c2 + 1))
            self._tick(size)
            return
        whole = (r1 == 1 and r2 == MAX_ROW) or (c1 == 1 and c2 == MAX_COL)
        if whole:
            reason = "whole_column_or_row"
            self.add_reason("whole columns/rows kept as single range nodes (every formula cell inside stays linked)")
        elif size > self.limit:
            reason = "above_range_limit"
            self.add_reason(f"ranges larger than {self.limit} cells kept as single nodes (every formula cell inside "
                            "stays linked)")
        else:
            reason = "budget_exhausted"
            self.budget_exhausted = True
            self.add_reason("expanded-cell budget exhausted; further ranges kept as single nodes (every formula cell "
                            "inside stays linked)")
        self.g.add_edge(src, rnode)
        self.range_nodes.add(rnode)
        inside = 0
        for col, rows in self.formula_index.get(sheet, {}).items():
            if c1 <= col <= c2:
                lo, hi = bisect_left(rows, r1), bisect_right(rows, r2)
                inside += hi - lo
                self.g.add_edges_from((rnode, f"{sheet}!{addr(r, col)}") for r in rows[lo:hi])
                self._tick(hi - lo + 1)
        self.range_info[rnode] = {"sheet": sheet, "range": f"{addr(r1, c1)}:{addr(r2, c2)}", "cells": size,
                                  "reason": reason, "refs": 1, "inside": inside}

    def cycles(self, max_cycles: int) -> tuple[list[DependencyCycle], bool]:
        """Representative cycles. Range nodes are traversed but not listed (cells are 'Sheet!A1' only)."""
        comps: list[list[str]] = []
        for comp in nx.strongly_connected_components(self.g):
            if len(comp) > 1:
                comps.append(sorted(comp))
            else:
                (n,) = comp
                if self.g.has_edge(n, n):
                    comps.append([n])
        comps.sort()
        out: list[DependencyCycle] = []
        for comp in comps[:max_cycles]:
            if self.cancel_check is not None:
                self.cancel_check()
            if len(comp) == 1:
                out.append(DependencyCycle(cells=comp))
                continue
            sub = self.g.subgraph(comp)
            edges = nx.find_cycle(sub, source=comp[0])
            nodes = [u for u, _v in edges if u not in self.range_nodes] or [u for u, _v in edges]
            k = nodes.index(min(nodes))
            out.append(DependencyCycle(cells=nodes[k:] + nodes[:k]))
        return out, len(comps) > max_cycles

    def summary(self, extra_reasons: list[str]) -> DependencyGraphSummary:
        for r in extra_reasons:
            self.add_reason(r)
        reasons = list(self.reasons)
        return DependencyGraphSummary(node_count=self.g.number_of_nodes(), edge_count=self.g.number_of_edges(),
                                      formula_nodes=self.formula_nodes, range_nodes=len(self.range_nodes),
                                      complete=not reasons, incompleteness_reasons=reasons)

    def range_node_list(self, cap: int = 500) -> list[RangeNodeInfo]:
        items = sorted(self.range_info.items(), key=lambda kv: (-kv[1]["cells"], kv[0]))
        return [RangeNodeInfo(node=k, sheet=v["sheet"], range=v["range"], cell_count=v["cells"],
                              reason=v["reason"], referencing_formulas=v["refs"],
                              formula_cells_inside=v["inside"]) for k, v in items[:cap]]

"""Formula groups (runs of identical normalised forms) and inconsistency detection.

Two different "runs" are used:

* **Groups** are maximal runs of adjacent cells (same column or same row) that
  share one *identical normalised form*. A cell may belong to a column group
  and a row group; formulas in no run of length >= 2 become ``single`` groups.
* The **region** used for inconsistency detection is the maximal run of
  contiguous *formula* cells (any form) in the same column (or row) containing
  the cell.

Inconsistency rule (``FormulaInconsistency`` docstring, plus one guard)
-----------------------------------------------------------------------
For a formula cell X in a region, a candidate expected form F (F != X's form)
must satisfy all of:

1. at least ``min_neighbors`` cells of the region have form F;
2. those cells lie on both sides of X (the immediate neighbours before and
   after X both have form F) **or** a run of F of length >= ``min_neighbors``
   is directly adjacent to X;
3. guard (not in the docstring): F occurs strictly more often in the region
   than X's own form. Without it, the two boundary cells of two equally long
   blocks (``A,A,A,B,B,B``) would flag each other although each is consistent
   with its own block.

Candidates are tried in order of descending count (ties: first occurrence in
the region). Cost is linear in the number of formula cells: each region's form
counts and runs are computed once.
"""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from openpyxl.utils import get_column_letter

from app.models.xray import FormulaGroup, FormulaInconsistency, FormulaPatternComparison

# sheet -> (row, col) -> (normalized, formula)
SheetCells = dict[tuple[int, int], tuple[str, str]]
MAX_CANDIDATES = 3
MAX_COMPARABLE = 20


def addr(row: int, col: int) -> str:
    return f"{get_column_letter(col)}{row}"


def _rng(a: tuple[int, int], b: tuple[int, int]) -> str:
    return addr(*a) if a == b else f"{addr(*a)}:{addr(*b)}"


@dataclass
class _Region:
    """Contiguous formula cells along one line. ``coords[i]`` is (row, col)."""

    direction: str
    coords: list[tuple[int, int]]
    norms: list[str]
    formulas: list[str]

    def __post_init__(self) -> None:
        self.counts = Counter(self.norms)
        self.ranked = [f for f, _ in self.counts.most_common()]  # ties keep first-occurrence order
        # runs of identical form: run_start[i], run_end[i] (inclusive indices)
        n = len(self.norms)
        self.run_start = [0] * n
        self.run_end = [0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and self.norms[j + 1] == self.norms[i]:
                j += 1
            for k in range(i, j + 1):
                self.run_start[k], self.run_end[k] = i, j
            i = j + 1

    @property
    def range(self) -> str:
        return _rng(self.coords[0], self.coords[-1])

    def expected_for(self, i: int, min_neighbors: int) -> tuple[str, int] | None:
        """(expected form, example index) if cell i is inconsistent, else None."""
        x = self.norms[i]
        own = self.counts[x]
        tried = 0
        for f in self.ranked:
            if f == x:
                continue
            cnt = self.counts[f]
            if cnt < min_neighbors or cnt <= own or tried >= MAX_CANDIDATES:
                break
            tried += 1
            before = i - 1 if i > 0 and self.norms[i - 1] == f else None
            after = i + 1 if i + 1 < len(self.norms) and self.norms[i + 1] == f else None
            both_sides = before is not None and after is not None
            run_before = before is not None and (self.run_end[before] - self.run_start[before] + 1) >= min_neighbors
            run_after = after is not None and (self.run_end[after] - self.run_start[after] + 1) >= min_neighbors
            if both_sides or run_before or run_after:
                example = before if before is not None else after
                return f, example  # type: ignore[return-value]
        return None

    def majority(self) -> tuple[str, int]:
        f = self.ranked[0]
        return f, self.counts[f]


def _lines(cells: SheetCells, direction: str) -> dict[int, list[int]]:
    lines: dict[int, list[int]] = {}
    for (r, c) in cells:
        if direction == "column":
            lines.setdefault(c, []).append(r)
        else:
            lines.setdefault(r, []).append(c)
    for v in lines.values():
        v.sort()
    return lines


def _coord(direction: str, fixed: int, pos: int) -> tuple[int, int]:
    return (pos, fixed) if direction == "column" else (fixed, pos)


def _make_region(cells: SheetCells, direction: str, fixed: int, positions: list[int]) -> _Region:
    coords = [_coord(direction, fixed, p) for p in positions]
    return _Region(direction, coords, [cells[c][0] for c in coords], [cells[c][1] for c in coords])


def iter_regions(cells: SheetCells, direction: str,
                 cancel_check: Callable[[], None] | None = None) -> Iterable[_Region]:
    for fixed, positions in sorted(_lines(cells, direction).items()):
        if cancel_check is not None:
            cancel_check()
        start = 0
        for k in range(1, len(positions) + 1):
            if k == len(positions) or positions[k] != positions[k - 1] + 1:
                yield _make_region(cells, direction, fixed, positions[start:k])
                start = k


def compute_groups(sheet: str, cells: SheetCells,
                   cancel_check: Callable[[], None] | None = None) -> list[FormulaGroup]:
    groups: list[FormulaGroup] = []
    in_run: set[tuple[int, int]] = set()
    for direction in ("column", "row"):
        for region in iter_regions(cells, direction, cancel_check):
            i = 0
            n = len(region.norms)
            while i < n:
                j = region.run_end[i]
                if j > i:
                    a, b = region.coords[i], region.coords[j]
                    in_run.update(region.coords[i:j + 1])
                    rng = _rng(a, b)
                    groups.append(FormulaGroup(group_id=f"{sheet}!{rng}", sheet=sheet, normalized=region.norms[i],
                                               example_formula=region.formulas[i], orientation=direction,
                                               range=rng, cell_count=j - i + 1))
                i = j + 1
    for coord in sorted(cells):
        if coord not in in_run:
            a = addr(*coord)
            groups.append(FormulaGroup(group_id=f"{sheet}!{a}", sheet=sheet, normalized=cells[coord][0],
                                       example_formula=cells[coord][1], orientation="single", range=a,
                                       cell_count=1))
    return groups


def _inconsistency(sheet: str, region: _Region, i: int, min_neighbors: int) -> FormulaInconsistency | None:
    hit = region.expected_for(i, min_neighbors)
    if hit is None:
        return None
    expected, ex = hit
    matching = region.counts[expected]
    others = len(region.norms) - 1
    cell = addr(*region.coords[i])
    ex_cell = addr(*region.coords[ex])
    explanation = (
        f"The formula in {sheet}!{cell} ({region.formulas[i]}) differs in pattern from {matching} of the "
        f"{others} other contiguous formula cells in {region.direction} {region.range}, which share the pattern "
        f"of {ex_cell} ({region.formulas[ex]}). This is a potential problem, not proof of an error.")
    return FormulaInconsistency(
        sheet=sheet, cell=cell, formula=region.formulas[i], normalized=region.norms[i],
        expected_normalized=expected, expected_example_cell=ex_cell, expected_example_formula=region.formulas[ex],
        direction=region.direction, region=region.range,  # type: ignore[arg-type]
        matching_neighbors=matching, differing_neighbors=others - matching, explanation=explanation)


def compute_inconsistencies(sheet: str, cells: SheetCells, min_neighbors: int,
                            cancel_check: Callable[[], None] | None = None) -> list[FormulaInconsistency]:
    found: list[tuple[tuple[int, int, int], FormulaInconsistency]] = []
    for d_idx, direction in enumerate(("column", "row")):
        for region in iter_regions(cells, direction, cancel_check):
            if len(region.norms) < 2 or len(region.counts) < 2:
                continue
            for i in range(len(region.norms)):
                inc = _inconsistency(sheet, region, i, min_neighbors)
                if inc is not None:
                    r, c = region.coords[i]
                    found.append(((r, c, d_idx), inc))
    found.sort(key=lambda t: t[0])
    return [inc for _, inc in found]


def _region_at(cells: SheetCells, direction: str, row: int, col: int) -> tuple[_Region, int]:
    fixed, pos = (col, row) if direction == "column" else (row, col)
    if direction == "column":
        positions = sorted(r for (r, c) in cells if c == fixed)
    else:
        positions = sorted(c for (r, c) in cells if r == fixed)
    k = bisect_left(positions, pos)
    lo = k
    while lo > 0 and positions[lo - 1] == positions[lo] - 1:
        lo -= 1
    hi = k
    while hi + 1 < len(positions) and positions[hi + 1] == positions[hi] + 1:
        hi += 1
    return _make_region(cells, direction, fixed, positions[lo:hi + 1]), k - lo


def compare_cell(sheet: str, cells: SheetCells, row: int, col: int, min_neighbors: int) -> FormulaPatternComparison:
    """Deterministic pattern comparison for one cell (see module docstring for the rule)."""
    cell = addr(row, col)
    if (row, col) not in cells:
        return FormulaPatternComparison(sheet=sheet, cell=cell, exists=False, formula=None, normalized=None)
    norm, formula = cells[(row, col)]
    result = FormulaPatternComparison(sheet=sheet, cell=cell, exists=True, formula=formula, normalized=norm)
    flagged: FormulaInconsistency | None = None
    evidence: list[tuple[int, tuple[int, int], str, str]] = []
    for direction in ("column", "row"):
        region, i = _region_at(cells, direction, row, col)
        run = [addr(*c) for c in region.coords]
        if direction == "column":
            result.column_run = run
        else:
            result.row_run = run
        if len(region.norms) >= 2:
            maj, cnt = region.majority()
            if direction == "column":
                result.column_majority_normalized, result.column_majority_count = maj, cnt
                result.differs_from_column_majority = norm != maj
            else:
                result.row_majority_normalized, result.row_majority_count = maj, cnt
                result.differs_from_row_majority = norm != maj
            for k, c in enumerate(region.coords):
                if k != i:
                    evidence.append((abs(k - i), c, region.formulas[k], region.norms[k]))
            if flagged is None:
                flagged = _inconsistency(sheet, region, i, min_neighbors)
    result.flagged_inconsistency = flagged
    evidence.sort(key=lambda t: (t[0], t[1]))
    seen: set[tuple[int, int]] = set()
    for _, c, f, nm in evidence:
        if c in seen:
            continue
        seen.add(c)
        result.comparable_cells.append({"cell": addr(*c), "formula": f, "normalized": nm})
        if len(result.comparable_cells) >= MAX_COMPARABLE:
            break
    return result

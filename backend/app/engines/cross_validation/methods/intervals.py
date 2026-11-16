"""interval_overlap: do two intervals of the same group overlap?

Overlap predicate (shared by the sweep line and the brute-force tests):

* ``allow_touching=True``:  a.start < b.end and b.start < a.end
  (an interval ending exactly when another starts does not overlap);
* ``allow_touching=False``: a.start <= b.end and b.start <= a.end.

Start and end must be datetime columns (date and time already combined).
Time-only and date-only columns are rejected rather than guessed at. Rows with a
null start, end or group, and rows with end < start, are reported and excluded.
Row indices are 0-based positions in the loaded table.
"""

from __future__ import annotations

import heapq
from collections.abc import Iterable, Iterator
from typing import Any

import polars as pl

from app.engines.file_intelligence.jsonsafe import to_json_safe
from app.models.reviews import VerificationStatus as S

from ..outcome import MethodResult, NotVerifiable, ev
from ..providers import FileRef, VerificationContext
from ._common import as_text_key, entity_text, load, require_columns, table_ref

MAX_PAIRS = 200
MAX_INVALID_LISTED = 100

Interval = tuple[int, Any, Any]  # (row index, start, end)


def overlaps(a_start: Any, a_end: Any, b_start: Any, b_end: Any, allow_touching: bool) -> bool:
    if allow_touching:
        return a_start < b_end and b_start < a_end
    return a_start <= b_end and b_start <= a_end


def iter_overlaps(intervals: Iterable[Interval], allow_touching: bool) -> Iterator[tuple[int, int]]:
    """Yield every overlapping pair ``(i, j)`` with ``i < j`` (row indices), in sweep order.

    Sweep line: intervals sorted by start; an active interval is dropped once it
    ends before the current start (or exactly at it, when touching is allowed),
    because no later interval (start >= current start) can overlap it.
    """
    items = sorted(intervals, key=lambda t: (t[1], t[2], t[0]))
    active: list[Interval] = []
    for idx, s, e in items:
        if allow_touching:
            active = [a for a in active if a[2] > s]
        else:
            active = [a for a in active if a[2] >= s]
        for a_idx, a_s, a_e in active:
            if overlaps(a_s, a_e, s, e, allow_touching):
                yield (min(a_idx, idx), max(a_idx, idx))
        active.append((idx, s, e))


def sweep_overlaps(intervals: Iterable[Interval], allow_touching: bool) -> list[tuple[int, int]]:
    """All overlapping pairs, sorted (unbounded; the method itself keeps only the smallest MAX_PAIRS)."""
    return sorted(iter_overlaps(intervals, allow_touching))


def _check_datetime(table, column: str) -> None:
    dtype = table.df.schema[column]
    if isinstance(dtype, pl.Datetime):
        return
    if dtype == pl.Time:
        raise NotVerifiable(
            f"Column {column!r} holds times of day only. Intervals that may cross midnight cannot be compared "
            "without a date; WorkForge does not guess one.",
            [f"A column combining date and time for {column!r} is required (e.g. a datetime column)"])
    if dtype == pl.Date:
        raise NotVerifiable(
            f"Column {column!r} holds dates only; whether an interval's end date is inclusive is undefined, so "
            "overlap is not decided on dates.",
            [f"A datetime (date and time) column for {column!r} is required"])
    raise NotVerifiable(
        f"Column {column!r} is not a datetime column (dtype {dtype}); text values are not parsed.",
        [f"A datetime (date and time) column for {column!r} is required"])


def run(params: dict[str, Any], ctx: VerificationContext, file: FileRef | None) -> MethodResult:
    s_col, e_col, g_col = params["start_column"], params["end_column"], params["group_column"]
    id_cols: list[str] = list(params.get("id_columns") or [])
    touching = bool(params["allow_touching"])
    prop = f"At least one pair of intervals for the same {g_col} overlaps"
    table = load(ctx, params)
    require_columns(table, [s_col, e_col, g_col, *id_cols])
    refs = [table_ref(params, column=c) for c in (s_col, e_col, g_col)]
    try:
        _check_datetime(table, s_col)
        _check_datetime(table, e_col)
    except NotVerifiable as exc:
        exc.tested_proposition, exc.data_references = prop, refs
        raise
    s_dt, e_dt = table.df.schema[s_col], table.df.schema[e_col]
    if (getattr(s_dt, "time_zone", None) is None) != (getattr(e_dt, "time_zone", None) is None):
        raise NotVerifiable("One interval column is time-zone aware and the other is not; they are not compared.",
                            ["Start and end columns with the same time-zone handling are required"],
                            tested_proposition=prop, data_references=refs)
    df = table.df.select(pl.col(s_col).alias("__s__"), pl.col(e_col).alias("__e__"),
                         pl.col(g_col).alias("__g__"), *[pl.col(c).alias(f"__id{i}__") for i, c in enumerate(id_cols)]
                         ).with_row_index("__row__")
    if params.get("entities"):
        wanted: set[str] = set()
        for v in params["entities"]:
            wanted.update({str(v), entity_text(v)})
        df = df.filter(as_text_key(df.get_column("__g__")).is_in(sorted(wanted)))
    null_mask = pl.col("__s__").is_null() | pl.col("__e__").is_null() | pl.col("__g__").is_null()
    nulls = df.filter(null_mask)
    rest = df.filter(~null_mask)
    reversed_ = rest.filter(pl.col("__e__") < pl.col("__s__"))
    valid = rest.filter(pl.col("__e__") >= pl.col("__s__"))
    limitations: list[str] = []
    evidence = []
    if nulls.height:
        limitations.append(f"{nulls.height} rows with a null start, end or {g_col!r} were excluded.")
        evidence.append(ev(f"Rows excluded: null start/end/group (max {MAX_INVALID_LISTED})",
                           [int(i) for i in nulls.get_column("__row__").head(MAX_INVALID_LISTED)]))
    if reversed_.height:
        limitations.append(f"{reversed_.height} rows with end before start were excluded.")
        evidence.append(ev(f"Rows excluded: end before start (max {MAX_INVALID_LISTED})",
                           [{"row": int(r["__row__"]), "start": to_json_safe(r["__s__"]),
                             "end": to_json_safe(r["__e__"])}
                            for r in reversed_.head(MAX_INVALID_LISTED).iter_rows(named=True)]))
    by_row: dict[int, dict[str, Any]] = {}
    groups: dict[Any, list[Interval]] = {}
    for r in valid.iter_rows(named=True):
        idx = int(r["__row__"])
        by_row[idx] = r
        groups.setdefault(r["__g__"], []).append((idx, r["__s__"], r["__e__"]))
    total = 0

    def counted() -> Iterator[tuple[int, int, Any]]:
        nonlocal total
        for g, items in groups.items():
            for i, j in iter_overlaps(items, touching):
                total += 1
                yield (i, j, g)

    # memory stays O(MAX_PAIRS) however many pairs overlap; the count covers all of them
    pairs = [(g, i, j) for i, j, g in heapq.nsmallest(MAX_PAIRS, counted(), key=lambda t: (t[0], t[1]))]
    details = {"intervals_checked": valid.height, "groups_checked": len(groups),
               "excluded_null_rows": nulls.height, "excluded_reversed_rows": reversed_.height,
               "overlapping_pair_count": total, "allow_touching": touching}
    criteria = {"rule": "CONFIRMED if at least one overlapping pair exists within a group, CONTRADICTED if none",
                "overlap_definition": ("a.start < b.end and b.start < a.end" if touching
                                       else "a.start <= b.end and b.start <= a.end"),
                "allow_touching": touching, "group_column": g_col}

    def describe(i: int) -> dict[str, Any]:
        r = by_row[i]
        out = {"row": i, "start": to_json_safe(r["__s__"]), "end": to_json_safe(r["__e__"])}
        if id_cols:
            out["ids"] = {c: to_json_safe(r[f"__id{k}__"]) for k, c in enumerate(id_cols)}
        return out

    shown = [{"group": to_json_safe(g), "a": describe(i), "b": describe(j)} for g, i, j in pairs]
    base = dict(tested_proposition=prop, criteria=criteria, calculation_details=details, limitations=limitations)
    if valid.height == 0:
        raise NotVerifiable("No valid intervals remain after excluding null and reversed intervals.",
                            ["Rows with non-null start, end and group, and end >= start, are required"],
                            tested_proposition=prop, evidence=evidence, calculation_details=details,
                            data_references=refs, limitations=limitations)
    if pairs:
        if total > MAX_PAIRS:
            limitations.append(f"Only the first {MAX_PAIRS} of {total} overlapping pairs are listed.")
        evidence.insert(0, ev(f"Overlapping pairs (max {MAX_PAIRS})", shown))
        row_refs = [table_ref(params, row=i) for _, a, b in pairs[:20] for i in (a, b)]
        return MethodResult(status=S.CONFIRMED, status_reason=(
            f"{total} overlapping interval pair(s) found among {valid.height} intervals in {len(groups)} "
            f"group(s) of {g_col!r}."), evidence=evidence, data_references=refs + row_refs, **base)
    evidence.insert(0, ev("Intervals checked", {"intervals": valid.height, "groups": len(groups),
                                                "overlapping_pairs": 0}))
    return MethodResult(status=S.CONTRADICTED, status_reason=(
        f"No overlapping pair among {valid.height} valid intervals in {len(groups)} group(s) of {g_col!r}."),
        evidence=evidence, data_references=refs, **base)


__all__ = ["iter_overlaps", "overlaps", "run", "sweep_overlaps"]

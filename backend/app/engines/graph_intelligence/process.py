"""Graphs from tables that are not edge lists: event logs (process analysis) and entity columns.

Event log -> directly-follows graph. Rows need a case, an activity and a time; rows missing any of them, or
with a time that is not a date, datetime or number, are skipped and counted (never guessed). Within a case,
events are sorted by time; events with the same time keep their row order, and how often that happened is
reported, because their real order is unknown. Edge a -> b counts how often b directly followed a; its
durations are the times between the two events (hours for dates and datetimes, the column's own units for
numbers). Start/End nodes mark each case's first and last activity.

Entity columns -> undirected co-occurrence graph. The listed columns' values in one row are linked pairwise;
a node is a (column, value) pair. Nothing is inferred beyond the rows themselves.
"""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import date, datetime, time, timezone
from itertools import combinations
from typing import Any

from app.core.errors import ValidationFailed
from app.engines.datasets import LoadedTable
from app.models.graph import EntityGraphSource, EventLogGraphSource, GraphData, GraphEvidence
from app.models.results import FindingClass, Severity

from .common import FindingList, GraphAccumulator, GraphTooLarge
from .table import _number, _text

START, END = "__start__", "__end__"
EPOCH = datetime(1970, 1, 1)


def _check_columns(table: LoadedTable, wanted: list[tuple[str, str]]) -> None:
    columns = list(table.df.columns)
    for label, col in wanted:
        if col not in columns:
            raise ValidationFailed(f"The {label} column '{col}' is not in table '{table.table_id}'",
                                   code="unknown_column", details={"column": col, "available": columns[:200]})


def _when(value: Any) -> tuple[str, float] | None:
    """(unit, ordinal) for ordering and durations: hours since epoch for dates/datetimes, else the number."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        # Wall-clock arithmetic (no local-time conversion, so no daylight-saving jumps); aware times in UTC.
        naive = value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value
        return "hours", (naive - EPOCH).total_seconds() / 3600.0
    if isinstance(value, date):
        return "hours", (datetime.combine(value, time()) - EPOCH).total_seconds() / 3600.0
    if isinstance(value, str):
        text = value.strip()
        try:
            return _when(datetime.fromisoformat(text))
        except ValueError:
            pass
    n = _number(value)
    return None if n is None else ("units", n)


def build_event_log_graph(table: LoadedTable, spec: EventLogGraphSource, *, file_label: str,
                          cancel_check: Callable[[], None] | None = None) -> tuple[GraphData, FindingList]:
    _check_columns(table, [("case", spec.case_column), ("activity", spec.activity_column),
                           ("timestamp", spec.timestamp_column)])
    df = table.df
    cases_col = df.get_column(spec.case_column).to_list()
    acts_col = df.get_column(spec.activity_column).to_list()
    times_col = df.get_column(spec.timestamp_column).to_list()
    skipped = {"missing_case": 0, "missing_activity": 0, "invalid_time": 0}
    units: set[str] = set()
    events: dict[str, list[tuple[float, int, str]]] = defaultdict(list)
    for i in range(df.height):
        if cancel_check is not None and i % 20000 == 0:
            cancel_check()
        case, act = _text(cases_col[i]), _text(acts_col[i])
        if case is None:
            skipped["missing_case"] += 1
            continue
        if act is None:
            skipped["missing_activity"] += 1
            continue
        w = _when(times_col[i])
        if w is None:
            skipped["invalid_time"] += 1
            continue
        units.add(w[0])
        events[case].append((w[1], i, act[:200]))
    if len(units) > 1:
        raise ValidationFailed(f"The time column '{spec.timestamp_column}' mixes dates and plain numbers; they "
                               "cannot be ordered together", code="mixed_time_types")
    unit = next(iter(units), "hours")
    acc = GraphAccumulator(directed=True, max_nodes=spec.max_nodes)
    findings = FindingList("graph.build")
    durations: dict[tuple[str, str], list[float]] = defaultdict(list)
    case_sets: dict[tuple[str, str], set[str]] = defaultdict(set)
    variants: Counter[tuple[str, ...]] = Counter()
    ties = 0
    stopped = False
    try:
        if spec.include_start_end:
            acc.node(START, "Start", "boundary", {}, GraphEvidence(kind="table", ref="start",
                                                                   detail="Start of every case"))
            acc.node(END, "End", "boundary", {}, GraphEvidence(kind="table", ref="end", detail="End of every case"))
        for case in sorted(events):
            evs = sorted(events[case])
            ties += sum(1 for a, b in zip(evs, evs[1:]) if a[0] == b[0])
            variants[tuple(e[2] for e in evs)] += 1
            for t, i, act in evs:
                acc.node(f"act:{act}", act, "activity", {},
                         GraphEvidence(kind="row", ref=f"{table.table_id}:{i}"[:500],
                                       detail=f"{file_label}, table {table.table_id}, data row {i}: case {case[:80]}"))
            for (t1, i1, a1), (t2, i2, a2) in zip(evs, evs[1:]):
                key = (f"act:{a1}", f"act:{a2}")
                acc.edge(*key, "directly_follows", 1.0,
                         GraphEvidence(kind="row", ref=f"{table.table_id}:{i1}->{i2}"[:500],
                                       detail=f"case {case[:80]}: '{a1[:60]}' (row {i1}) then '{a2[:60]}' (row {i2})"))
                durations[key].append(t2 - t1)
                case_sets[key].add(case)
            if spec.include_start_end and evs:
                acc.edge(START, f"act:{evs[0][2]}", "case_start", 1.0)
                acc.edge(f"act:{evs[-1][2]}", END, "case_end", 1.0)
    except GraphTooLarge:
        stopped = True
    for key, ds in durations.items():
        e = acc.edges.get(key)
        if e is None:
            continue
        e.attrs.update(cases=len(case_sets[key]), duration_unit=unit,
                       duration_mean=round(statistics.fmean(ds), 6), duration_median=round(statistics.median(ds), 6),
                       duration_max=round(max(ds), 6))
    n_events = sum(len(v) for v in events.values())
    limitations: list[str] = []
    total_skipped = sum(skipped.values())
    if total_skipped:
        parts = [f"{v} with {k.replace('_', ' ')}" for k, v in skipped.items() if v]
        msg = f"{total_skipped} of {df.height} rows were skipped ({', '.join(parts)})."
        limitations.append(msg)
        findings.add(FindingClass.fact, Severity.low, msg, tag="skipped")
    if ties:
        msg = (f"{ties} pair(s) of consecutive events in the same case have the same time; they are ordered by row "
               "position, which may not be their real order.")
        limitations.append(msg)
        findings.add(FindingClass.limitation, Severity.low, msg, tag="ties")
    if stopped:
        msg = f"The node cap ({spec.max_nodes}) was reached; some activities are not in the graph."
        limitations.append(msg)
        findings.add(FindingClass.limitation, Severity.medium, msg, tag="cap")
    if table.truncated:
        limitations.append("The table was truncated when loaded; later rows are not in the graph.")
    if variants:
        (top, top_n), = variants.most_common(1)
        findings.add(FindingClass.fact, Severity.info,
                     f"{len(events)} cases, {n_events} events, {len(variants)} distinct activity sequence(s); the "
                     f"most common ({top_n} case(s)) is: {' → '.join(top)[:600]}.", tag="variants")
    semantics = (f"a -> b: in a case ({spec.case_column}), activity b directly followed activity a "
                 f"(ordered by {spec.timestamp_column}); weight = number of times")
    graph = acc.build(source_kind="table", edge_semantics=semantics, weight_meaning="strength",
                      complete=not limitations, limitations=limitations,
                      stats={"builder": "event_log", "rows": df.height, "cases": len(events), "events": n_events,
                             "variants": len(variants), "timestamp_ties": ties, "duration_unit": unit,
                             "rows_skipped": total_skipped, **{f"skipped_{k}": v for k, v in skipped.items()}},
                      aggregate="sum")
    return graph, findings


def build_entity_graph(table: LoadedTable, spec: EntityGraphSource, *, file_label: str,
                       cancel_check: Callable[[], None] | None = None) -> tuple[GraphData, FindingList]:
    _check_columns(table, [("entity", c) for c in spec.columns])
    df = table.df
    series = [df.get_column(c).to_list() for c in spec.columns]
    acc = GraphAccumulator(directed=False, max_nodes=spec.max_nodes)
    findings = FindingList("graph.build")
    lone = 0
    stopped_at: int | None = None
    for i in range(df.height):
        if cancel_check is not None and i % 20000 == 0:
            cancel_check()
        present = [(c, v) for c, s in zip(spec.columns, series) if (v := _text(s[i])) is not None]
        if len(present) < 2:
            lone += 1
            continue
        ev = GraphEvidence(kind="row", ref=f"{table.table_id}:{i}"[:500],
                           detail=(f"{file_label}, table {table.table_id}, data row {i}: "
                                   + ", ".join(f"{c}={v[:60]}" for c, v in present))[:2000])
        try:
            for c, v in present:
                acc.node(f"{c}:{v}"[:600], v[:300], c[:100], {"column": c[:300]}, ev)
            for (c1, v1), (c2, v2) in combinations(present, 2):
                acc.edge(f"{c1}:{v1}"[:600], f"{c2}:{v2}"[:600], f"{c1} – {c2}"[:100], 1.0, ev)
        except GraphTooLarge:
            stopped_at = i
            break
    limitations: list[str] = []
    if lone:
        msg = f"{lone} of {df.height} rows have fewer than two of the entity columns filled and add no link."
        limitations.append(msg)
        findings.add(FindingClass.fact, Severity.low, msg, tag="skipped")
    if stopped_at is not None:
        msg = f"The node cap ({spec.max_nodes}) was reached at data row {stopped_at}; later rows are not in the graph."
        limitations.append(msg)
        findings.add(FindingClass.limitation, Severity.medium, msg, tag="cap")
    if table.truncated:
        limitations.append("The table was truncated when loaded; later rows are not in the graph.")
    graph = acc.build(source_kind="table", edge_semantics=(
        f"u - v (undirected): the values u and v appear in the same row (columns {', '.join(spec.columns)}); "
        "weight = number of rows"), weight_meaning="strength", complete=not limitations, limitations=limitations,
        stats={"builder": "entities", "rows": df.height, "rows_without_link": lone}, aggregate="sum")
    return graph, findings

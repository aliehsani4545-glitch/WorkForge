"""Edge-list graphs from one table of an attached file.

Each data row becomes one edge source -> target (or both ways, for an undirected row). Rows are skipped,
counted and reported (never guessed) when an endpoint is empty, a weight is missing or not a finite
number, or a direction value is not recognised. Repeated edges are merged: ``count`` is the number of
rows and the weight is combined with the stated aggregate. Data row indices in evidence are 0-based
positions in the loaded table (header excluded, empty rows dropped), the same as Data Intelligence.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from app.core.errors import ValidationFailed
from app.engines.datasets import LoadedTable
from app.models.graph import GraphData, GraphEvidence, TableGraphSource
from app.models.results import FindingClass, Severity

from .common import FindingList, GraphAccumulator, GraphTooLarge

FORWARD = {"forward", "->", "directed", "out", "outgoing", "source->target"}
BACKWARD = {"backward", "<-", "reverse", "reversed", "in", "incoming", "target->source"}
BOTH = {"both", "<->", "undirected", "bidirectional", "mutual", "two-way"}


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, float):
        if math.isnan(value):
            return None
        if value.is_integer():
            return str(int(value))
    text = str(value).strip()
    return text or None


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        f = float(value)
    else:
        try:
            f = float(str(value).strip().replace(",", "."))
        except ValueError:
            return None
    return f if math.isfinite(f) else None


def build_table_graph(table: LoadedTable, spec: TableGraphSource, *, file_label: str,
                      cancel_check: Callable[[], None] | None = None) -> tuple[GraphData, FindingList]:
    columns = list(table.df.columns)
    for label, col in (("source", spec.source_column), ("target", spec.target_column),
                       ("weight", spec.weight_column), ("type", spec.type_column),
                       ("direction", spec.direction_column)):
        if col is not None and col not in columns:
            raise ValidationFailed(f"The {label} column '{col}' is not in table '{table.table_id}'",
                                   code="unknown_column", details={"column": col, "available": columns[:200]})
    aggregate = spec.aggregate or ("sum" if spec.weight_meaning == "strength" else "min")
    acc = GraphAccumulator(directed=spec.directed, max_nodes=spec.max_nodes)
    findings = FindingList("graph.build")
    skipped = {"missing_endpoint": 0, "invalid_weight": 0, "unknown_direction": 0}
    unknown_directions: dict[str, int] = {}
    negative = 0
    used = 0
    stopped_at: int | None = None
    cols = [spec.source_column, spec.target_column, spec.weight_column, spec.type_column, spec.direction_column]
    series = [table.df.get_column(c).to_list() if c else None for c in cols]
    n = table.df.height
    for i in range(n):
        if cancel_check is not None and i % 20000 == 0:
            cancel_check()
        src, tgt = _text(series[0][i]), _text(series[1][i])  # type: ignore[index]
        if src is None or tgt is None:
            skipped["missing_endpoint"] += 1
            continue
        weight: float | None = None
        if series[2] is not None:
            weight = _number(series[2][i])
            if weight is None:
                skipped["invalid_weight"] += 1
                continue
            if weight < 0:
                negative += 1
        kind = _text(series[3][i]) if series[3] is not None else None
        kind = (kind or "related")[:100]
        arcs = [(src, tgt)]
        if series[4] is not None:
            d = (_text(series[4][i]) or "").lower()
            if d in FORWARD:
                pass
            elif d in BACKWARD:
                arcs = [(tgt, src)]
            elif d in BOTH:
                arcs = [(src, tgt), (tgt, src)]
            else:
                skipped["unknown_direction"] += 1
                unknown_directions[d or "(empty)"] = unknown_directions.get(d or "(empty)", 0) + 1
                continue
        ev = GraphEvidence(kind="row", ref=f"{table.table_id}:{i}"[:500],
                           detail=f"{file_label}, table {table.table_id}, data row {i} (0-based): "
                                  f"{spec.source_column}={src[:100]}, {spec.target_column}={tgt[:100]}"[:2000])
        try:
            for name in (src, tgt):
                acc.node(name, name, "entity", {}, ev)
            for u, v in arcs:
                acc.edge(u, v, kind, weight, ev)
        except GraphTooLarge:
            stopped_at = i
            break
        used += 1
    limitations: list[str] = []
    total_skipped = sum(skipped.values())
    if total_skipped:
        parts = [f"{v} with {k.replace('_', ' ')}" for k, v in skipped.items() if v]
        msg = f"{total_skipped} of {n} rows were skipped ({', '.join(parts)})."
        if unknown_directions:
            msg += " Unrecognised direction values: " + ", ".join(
                f"'{k[:40]}' x{v}" for k, v in sorted(unknown_directions.items())[:10]) + "."
        limitations.append(msg)
        findings.add(FindingClass.fact, Severity.low, msg, tag="skipped")
    if stopped_at is not None:
        msg = (f"The node cap ({spec.max_nodes}) was reached at data row {stopped_at}; "
               f"{n - stopped_at} rows from there on are not in the graph.")
        limitations.append(msg)
        findings.add(FindingClass.limitation, Severity.medium, msg, tag="cap")
    if table.truncated:
        limitations.append("The table was truncated when loaded; later rows are not in the graph.")
    if negative:
        findings.add(FindingClass.fact, Severity.low,
                     f"{negative} rows have a negative weight; weighted path analyses are not computable on "
                     "this graph.", tag="negative")
    semantics = (f"u -> v: a row with {spec.source_column} = u and {spec.target_column} = v"
                 + (" (direction column applied)" if spec.direction_column else "")
                 if spec.directed else
                 f"u - v (undirected): a row linking {spec.source_column} and {spec.target_column}")
    graph = acc.build(source_kind="table", edge_semantics=semantics,
                      weight_meaning=spec.weight_meaning if spec.weight_column else "none",
                      complete=not limitations, limitations=limitations,
                      stats={"rows": n, "rows_used": used, "rows_skipped": total_skipped, "aggregate": aggregate,
                             "negative_weights": negative, **{f"skipped_{k}": v for k, v in skipped.items()}},
                      aggregate=aggregate)
    return graph, findings

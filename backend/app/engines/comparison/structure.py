"""Structural comparisons: findings (new / removed risks), graphs (relationship changes), saved models
(changed assumptions and constraints) and date columns. Pure functions.

Findings are paired in two steps and each pair records its basis:
1. ``same_id``: the stable finding id (WorkForge ids are derived from the rule, constraint or check);
2. ``same_class_and_evidence``: the same class and the same set of evidence references, when ids differ.
Anything else is new (current side only) or removed (baseline only). A pair whose severity differs is reported
as severity_changed. Text similarity is never used: it would pair findings that only sound alike.

Graphs are compared only when their edge semantics and direction agree; otherwise the diff is withheld and the
reason given, because the same pair of nodes would mean different relationships.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

from app.models.comparison import (FindingChange, FindingsDiff, GraphDiff, GraphEdgeChange, ModelChange, ModelDiff)
from app.models.graph import GraphData
from app.models.results import Finding, Metric, MetricBasis

_SEV_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
MAX_LISTED = 2000


def _brief(f: Finding) -> dict[str, Any]:
    return {"id": f.id, "finding_class": f.finding_class.value, "severity": f.severity.value,
            "statement": f.statement[:500]}


def findings_diff(baseline: list[Finding], current: list[Finding], side_index: int) -> FindingsDiff:
    base = {f.id: f for f in baseline}
    cur = {f.id: f for f in current}
    pairs: list[tuple[Finding, Finding, str]] = []
    for fid in sorted(set(base) & set(cur)):
        pairs.append((base[fid], cur[fid], "same_id"))
    rest_b = [f for fid, f in sorted(base.items()) if fid not in cur]
    rest_c = [f for fid, f in sorted(cur.items()) if fid not in base]

    def ev_key(f: Finding) -> tuple[str, frozenset[tuple[str, str]]] | None:
        refs = frozenset((e.kind, e.ref) for e in f.evidence)
        return (f.finding_class.value, refs) if refs else None

    by_key: dict[Any, list[Finding]] = {}
    for f in rest_c:
        k = ev_key(f)
        if k is not None:
            by_key.setdefault(k, []).append(f)
    removed: list[Finding] = []
    used: set[str] = set()
    for f in rest_b:
        k = ev_key(f)
        cands = [c for c in by_key.get(k, []) if c.id not in used] if k is not None else []
        if len(cands) == 1 and sum(1 for g in rest_b if ev_key(g) == k) == 1:  # unambiguous both ways
            pairs.append((f, cands[0], "same_class_and_evidence"))
            used.add(cands[0].id)
        else:
            removed.append(f)
    new = [f for f in rest_c if f.id not in used]
    persisting, severity_changed = [], []
    for b, c, basis in pairs:
        rb, rc = _SEV_RANK[b.severity.value], _SEV_RANK[c.severity.value]
        change = "persisting" if rb == rc else "severity_raised" if rc > rb else "severity_lowered"
        ch = FindingChange(change=change, basis=basis, baseline=_brief(b), current=_brief(c))
        (persisting if change == "persisting" else severity_changed).append(ch)
    return FindingsDiff(
        side_index=side_index,
        new=[FindingChange(change="new", basis="unmatched", current=_brief(f)) for f in new][:MAX_LISTED],
        removed=[FindingChange(change="removed", basis="unmatched", baseline=_brief(f)) for f in removed][:MAX_LISTED],
        severity_changed=severity_changed[:MAX_LISTED], persisting=persisting[:MAX_LISTED],
        counts={"new": len(new), "removed": len(removed), "severity_changed": len(severity_changed),
                "persisting": len(persisting),
                "new_high": sum(1 for f in new if _SEV_RANK[f.severity.value] >= 3),
                "removed_high": sum(1 for f in removed if _SEV_RANK[f.severity.value] >= 3)})


def graph_diff(a: GraphData, b: GraphData) -> GraphDiff:
    reasons = []
    if a.directed != b.directed:
        reasons.append("one graph is directed and the other is not")
    if a.edge_semantics != b.edge_semantics:
        reasons.append(f"the edges mean different things ('{a.edge_semantics[:150]}' vs '{b.edge_semantics[:150]}')")
    if reasons:
        return GraphDiff(comparable=False, reason="; ".join(reasons) + ". The relationship diff is not computed.")
    an, bn = {n.id: n for n in a.nodes}, {n.id: n for n in b.nodes}
    ae = {(e.source, e.target): e for e in a.edges}
    be = {(e.source, e.target): e for e in b.edges}
    added = sorted(set(be) - set(ae))
    removed = sorted(set(ae) - set(be))
    changed: list[GraphEdgeChange] = []
    for k in sorted(set(ae) & set(be)):
        x, y = ae[k], be[k]
        if x.kind != y.kind or x.weight != y.weight or x.count != y.count:
            changed.append(GraphEdgeChange(source=k[0], target=k[1], change="changed", kind_before=x.kind,
                                           kind_after=y.kind, weight_before=x.weight, weight_after=y.weight,
                                           count_before=x.count, count_after=y.count))
    weights_comparable = a.weight_meaning == b.weight_meaning
    edge_changes = ([GraphEdgeChange(source=s, target=t, change="added", kind_after=be[(s, t)].kind,
                                     weight_after=be[(s, t)].weight, count_after=be[(s, t)].count) for s, t in added]
                    + [GraphEdgeChange(source=s, target=t, change="removed", kind_before=ae[(s, t)].kind,
                                       weight_before=ae[(s, t)].weight, count_before=ae[(s, t)].count)
                       for s, t in removed] + changed)
    return GraphDiff(
        comparable=True,
        reason=None if weights_comparable else (f"Weights mean '{a.weight_meaning}' in the baseline and "
                                                f"'{b.weight_meaning}' in the current graph; weight changes are listed "
                                                "but must not be read as stronger or weaker."),
        nodes_added=sorted(set(bn) - set(an))[:MAX_LISTED], nodes_removed=sorted(set(an) - set(bn))[:MAX_LISTED],
        edges=edge_changes[:MAX_LISTED],
        counts={"nodes_added": len(set(bn) - set(an)), "nodes_removed": len(set(an) - set(bn)),
                "edges_added": len(added), "edges_removed": len(removed), "edges_changed": len(changed)},
        complete=a.complete and b.complete)


# ---------------------------------------------------------------- models
def _key_of(item: Any) -> str | None:
    if isinstance(item, dict):
        for k in ("id", "name", "employee_id", "shift_id", "code"):
            v = item.get(k)
            if isinstance(v, (str, int)) and not isinstance(v, bool):
                return str(v)
    return None


def _js(v: Any) -> str:
    return json.dumps(v, sort_keys=True, ensure_ascii=False, default=str)[:600]


def _walk(a: Any, b: Any, path: str, out: list[ModelChange]) -> None:
    if a == b:
        return
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b), key=str):
            p = f"{path}.{k}" if path else str(k)
            if k not in a:
                out.append(ModelChange(path=p, change="added", after=_js(b[k])))
            elif k not in b:
                out.append(ModelChange(path=p, change="removed", before=_js(a[k])))
            else:
                _walk(a[k], b[k], p, out)
        return
    if isinstance(a, list) and isinstance(b, list):
        ka, kb = [_key_of(x) for x in a], [_key_of(x) for x in b]
        if a and b and all(ka) and all(kb) and len(set(ka)) == len(ka) and len(set(kb)) == len(kb):
            da, db = dict(zip(ka, a)), dict(zip(kb, b))
            for k in sorted(set(da) | set(db)):
                p = f"{path}[{k}]"
                if k not in da:
                    out.append(ModelChange(path=p, change="added", after=_js(db[k])))
                elif k not in db:
                    out.append(ModelChange(path=p, change="removed", before=_js(da[k])))
                else:
                    _walk(da[k], db[k], p, out)
            return
    out.append(ModelChange(path=path or "(model)", change="changed", before=_js(a), after=_js(b)))


IGNORED_MODEL_FIELDS = {"id", "project_id", "version", "created_at", "updated_at", "name", "description"}


def model_diff(family_a: str, a: dict[str, Any], family_b: str, b: dict[str, Any]) -> ModelDiff:
    if family_a != family_b:
        return ModelDiff(comparable=False, reason=(
            f"A {family_a} model and a {family_b} model describe different problems; their parts are not compared."))
    out: list[ModelChange] = []
    _walk({k: v for k, v in a.items() if k not in IGNORED_MODEL_FIELDS},
          {k: v for k, v in b.items() if k not in IGNORED_MODEL_FIELDS}, "", out)
    sections: dict[str, int] = {}
    for c in out:
        top = c.path.split(".")[0].split("[")[0]
        sections[top] = sections.get(top, 0) + 1
    return ModelDiff(comparable=True, changes=out[:MAX_LISTED], change_count=len(out), sections=sections)


# ---------------------------------------------------------------- dates
def _as_dt(v: Any) -> datetime | None:
    if isinstance(v, datetime):
        return v.replace(tzinfo=None) if v.tzinfo is None else v
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day)
    return None


def date_metrics(column: str, key: str, values: Iterable[Any]) -> list[Metric]:
    """Earliest and latest date (ISO text) and the span in days of a date/datetime column; empty if none."""
    vals = [d for d in (_as_dt(v) for v in values) if d is not None]
    if not vals:
        return []
    lo, hi = min(vals), max(vals)
    span = round((hi - lo).total_seconds() / 86400.0, 6)
    return [Metric(key=f"{key}.earliest"[:120], label=f"Earliest {column}"[:200], value=lo.isoformat(),
                   basis=MetricBasis.measured, group=column[:80]),
            Metric(key=f"{key}.latest"[:120], label=f"Latest {column}"[:200], value=hi.isoformat(),
                   basis=MetricBasis.measured, group=column[:80]),
            Metric(key=f"{key}.span_days"[:120], label=f"Span of {column}"[:200], value=span, unit="days",
                   basis=MetricBasis.calculated, group=column[:80])]

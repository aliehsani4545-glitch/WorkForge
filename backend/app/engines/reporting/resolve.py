"""Resolve a report definition against the results index into a ``ResolvedReport`` (pure function).

``fetch`` returns the stored ``AnalysisResult`` for an id, or ``None`` when it is not in the results index.
Nothing here touches storage, so the resolver and every renderer can be tested on hand-made data.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from datetime import datetime

from app.models.reports import (ComparisonCell, ComparisonColumn, ComparisonRow, FindingGroup, MethodologyEntry,
                                MethodologySection, ReportDefinition, ResolvedFinding, ResolvedMethodologySection,
                                ReportMetricRow, ResolvedMetric, ResolvedProvenance, ResolvedReport, ResolvedReportInfo,
                                ResolvedResultSection, ResolvedResultsTableSection, ResolvedTextSection, ResultHeader,
                                ResultSection, ResultsTableSection, TextSection)
from app.models.results import AnalysisResult, Finding, FindingClass, Metric

ENGINE_VERSION = "1.0.0"

# Caps that keep every rendered document bounded. Anything beyond a cap is counted and stated, never dropped silently.
MAX_METRIC_ROWS = 200
MAX_FINDINGS_PER_GROUP = 100
MAX_COMPARISON_ROWS = 200
MAX_PARAMETERS_TEXT = 4000
MAX_METRIC_TABLE_ROWS = 50_000

CLASS_ORDER: tuple[FindingClass, ...] = (
    FindingClass.fact, FindingClass.calculation, FindingClass.assumption, FindingClass.inference,
    FindingClass.recommendation, FindingClass.unverified, FindingClass.limitation)

CLASS_LABELS: dict[FindingClass, str] = {
    FindingClass.fact: "Facts",
    FindingClass.calculation: "Calculations",
    FindingClass.assumption: "Assumptions",
    FindingClass.inference: "Inferences",
    FindingClass.recommendation: "Recommendations",
    FindingClass.unverified: "Unverified statements",
    FindingClass.limitation: "Limitations",
}

CLASS_DESCRIPTIONS: dict[FindingClass, str] = {
    FindingClass.fact: "Directly observed in the input data.",
    FindingClass.calculation: "Follows from a deterministic calculation on the input.",
    FindingClass.assumption: "Taken as given by the analysis; not verified by it.",
    FindingClass.inference: "A conclusion that goes beyond the data (for example a statistical test).",
    FindingClass.recommendation: "A suggested action. WorkForge never applies recommendations automatically.",
    FindingClass.unverified: "Not verified by WorkForge (for example a statement from an external reviewer).",
    FindingClass.limitation: "What the analysis cannot show.",
}

MISSING_REASON = ("This result is not in the project's results index. It may have been removed with project data, "
                  "or the report was copied from another project. Nothing from it is reported.")

DEFAULT_HEADINGS = {"text": "Notes", "results_table": "Results side by side", "methodology": "Methodology"}


def format_value(value: float | int | str | bool | None) -> str:
    """How a metric value is written in documents. ``None`` is never shown as 0."""
    if value is None:
        return "not computable"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN (not a number)"
        if math.isinf(value):
            return "infinite" if value > 0 else "minus infinite"
        if value == int(value) and abs(value) < 1e15:
            return str(int(value))
        return f"{value:.6g}"
    return str(value)


def _metric(m: Metric) -> ResolvedMetric:
    computable = m.value is not None
    return ResolvedMetric(
        key=m.key, label=m.label, value=m.value, display=format_value(m.value), computable=computable,
        not_computable_reason=None if computable else (m.note or "No reason was recorded by the analysis."),
        unit=m.unit, basis=m.basis, direction=m.direction, group=m.group, note=m.note)


def _finding(f: Finding) -> ResolvedFinding:
    ev = [f"{e.kind}: {e.ref}" + (f" ({e.detail})" if e.detail else "") for e in f.evidence]
    return ResolvedFinding(id=f.id, finding_class=f.finding_class, severity=f.severity, statement=f.statement,
                           evidence=ev)


def group_findings(findings: list[Finding]) -> list[FindingGroup]:
    """Findings grouped by class in the fixed epistemic order; empty classes are left out."""
    groups = []
    for cls in CLASS_ORDER:
        items = [f for f in findings if f.finding_class == cls]
        if not items:
            continue
        groups.append(FindingGroup(finding_class=cls, label=CLASS_LABELS[cls], description=CLASS_DESCRIPTIONS[cls],
                                   findings=[_finding(f) for f in items[:MAX_FINDINGS_PER_GROUP]],
                                   omitted=max(0, len(items) - MAX_FINDINGS_PER_GROUP)))
    return groups


def _provenance(r: AnalysisResult) -> ResolvedProvenance:
    p = r.provenance
    text = json.dumps(p.parameters, sort_keys=True, ensure_ascii=False, default=str)
    if len(text) > MAX_PARAMETERS_TEXT:
        text = text[:MAX_PARAMETERS_TEXT] + f" ... ({len(text) - MAX_PARAMETERS_TEXT} more characters omitted)"
    return ResolvedProvenance(engine=p.engine, engine_version=p.engine_version, deterministic=p.deterministic,
                              seed=p.seed, input_fingerprint=p.input_fingerprint, parameters=p.parameters,
                              parameters_text=text, inputs=list(p.inputs))


def _header(r: AnalysisResult) -> ResultHeader:
    return ResultHeader(id=r.id, module=r.module, kind=r.kind, title=r.title, status=r.status,
                        status_explanation=r.status_explanation, quality=r.quality, summary=r.summary,
                        created_at=r.created_at)


def _comparison(section: ResultsTableSection, sid: str, results: dict[str, AnalysisResult | None]
                ) -> ResolvedResultsTableSection:
    ids = list(dict.fromkeys(section.result_ids))
    columns = [ComparisonColumn(result_id=i, title=results[i].title if results[i] else None,
                                module=results[i].module if results[i] else None, missing=results[i] is None)
               for i in ids]
    present = [results[i] for i in ids if results[i] is not None]
    notes: list[str] = []
    missing = [i for i in ids if results[i] is None]
    if missing:
        notes.append("Missing result(s), not compared: " + ", ".join(missing) + ". " + MISSING_REASON)
    by_result = [{m.key: m for m in r.metrics} for r in present]  # type: ignore[union-attr]
    # Keys in first-seen order over the present results.
    keys: list[str] = []
    seen: set[str] = set()
    for r in present:
        for m in r.metrics:  # type: ignore[union-attr]
            if m.key not in seen:
                seen.add(m.key)
                keys.append(m.key)
    if section.metric_keys is not None:
        wanted = list(dict.fromkeys(section.metric_keys))
        absent = [k for k in wanted if k not in seen]
        if absent:
            notes.append("Requested metric key(s) found in none of the results: " + ", ".join(absent) + ".")
        keys = [k for k in wanted if k in seen]
    rows: list[ComparisonRow] = []
    for key in keys:
        metrics = [(r, idx.get(key)) for r, idx in zip(present, by_result)]
        have = [(r, m) for r, m in metrics if m is not None]
        first = have[0][1]
        units = {m.unit for _, m in have}
        bases = {m.basis for _, m in have}
        reason = None
        if len(have) < 2:
            reason = "Reported by only one of the available results; there is nothing to compare it with."
        elif len(units) > 1:
            reason = "Units differ: " + "; ".join(f"{r.id}: {m.unit or 'no unit'}" for r, m in have) + "."
        elif len(bases) > 1:
            reason = ("Bases differ (values were obtained differently): "
                      + "; ".join(f"{r.id}: {m.basis.value}" for r, m in have) + ".")
        comparable = reason is None
        cells: list[ComparisonCell] = []
        if comparable:
            for col in columns:
                if col.missing:
                    cells.append(ComparisonCell(present=False, display="missing result"))
                    continue
                m = next((mm for rr, mm in metrics if rr.id == col.result_id), None)
                if m is None:
                    cells.append(ComparisonCell(present=False, display="not reported"))
                else:
                    disp = format_value(m.value)
                    if m.value is None:
                        disp += f" ({m.note or 'no reason recorded'})"
                    cells.append(ComparisonCell(present=True, value=m.value, display=disp))
        rows.append(ComparisonRow(key=key, label=first.label, unit=first.unit if len(units) == 1 else None,
                                  basis=first.basis if len(bases) == 1 else None, comparable=comparable,
                                  reason=reason, cells=cells))
    omitted = max(0, len(rows) - MAX_COMPARISON_ROWS)
    rows = rows[:MAX_COMPARISON_ROWS]
    if len(present) < 2:
        notes.append("Fewer than two results are available, so nothing is compared side by side.")
    any_comparable = any(r.comparable for r in rows)
    if len(present) >= 2 and not any_comparable:
        notes.append("No metric has the same unit and basis in two or more of these results, so no values are "
                     "shown side by side.")
    return ResolvedResultsTableSection(id=sid, heading=section.heading or DEFAULT_HEADINGS["results_table"],
                                       columns=columns, rows=rows, rows_omitted=omitted, comparable=any_comparable,
                                       notes=notes)


def resolve_report(definition: ReportDefinition, project_name: str,
                   fetch: Callable[[str], AnalysisResult | None], generated_at: datetime) -> ResolvedReport:
    # Every referenced result id, in first-use order, fetched once.
    order: list[str] = []
    for s in definition.sections:
        if isinstance(s, ResultSection):
            order.append(s.result_id)
        elif isinstance(s, ResultsTableSection):
            order.extend(s.result_ids)
    order = list(dict.fromkeys(order))
    results: dict[str, AnalysisResult | None] = {}
    for rid in order:
        r = fetch(rid)
        results[rid] = r if (r is not None and r.id == rid) else None
    missing = [i for i in order if results[i] is None]

    sections = []
    notes: list[str] = []
    for n, s in enumerate(definition.sections, start=1):
        sid = s.id or f"s{n}"
        if isinstance(s, TextSection):
            sections.append(ResolvedTextSection(id=sid, heading=s.heading or DEFAULT_HEADINGS["text"], body=s.body))
        elif isinstance(s, ResultSection):
            r = results[s.result_id]
            if r is None:
                sections.append(ResolvedResultSection(
                    id=sid, heading=s.heading or f"Missing result {s.result_id}", result_id=s.result_id, missing=True,
                    missing_reason=MISSING_REASON, include_metrics=s.include_metrics,
                    include_findings=s.include_findings, include_provenance=s.include_provenance))
                continue
            metrics = [_metric(m) for m in r.metrics] if s.include_metrics else []
            sections.append(ResolvedResultSection(
                id=sid, heading=s.heading or r.title, result_id=r.id, missing=False, result=_header(r),
                include_metrics=s.include_metrics, include_findings=s.include_findings,
                include_provenance=s.include_provenance, metrics=metrics[:MAX_METRIC_ROWS],
                metrics_omitted=max(0, len(metrics) - MAX_METRIC_ROWS),
                finding_groups=group_findings(r.findings) if s.include_findings else [],
                provenance=_provenance(r) if s.include_provenance else None))
        elif isinstance(s, ResultsTableSection):
            sections.append(_comparison(s, sid, results))
        elif isinstance(s, MethodologySection):
            entries = [MethodologyEntry(result_id=r.id, title=r.title, module=r.module, kind=r.kind,
                                        created_at=r.created_at, status=r.status, quality=r.quality,
                                        provenance=_provenance(r))
                       for r in (results[i] for i in order) if r is not None]
            mnotes = []
            if not order:
                mnotes.append("The report includes no analysis results, so there is no methodology to describe.")
            sections.append(ResolvedMethodologySection(id=sid, heading=s.heading or DEFAULT_HEADINGS["methodology"],
                                                       entries=entries, missing_result_ids=missing, notes=mnotes))
    table: list[ReportMetricRow] = []
    total = 0
    for rid in order:
        r = results[rid]
        if r is None:
            continue
        for m in r.metrics:
            total += 1
            if len(table) < MAX_METRIC_TABLE_ROWS:
                table.append(ReportMetricRow(result_id=r.id, module=r.module, **_metric(m).model_dump()))
    if total > len(table):
        notes.append(f"The metric table is capped at {MAX_METRIC_TABLE_ROWS} rows; {total - len(table)} more rows "
                     "omitted.")
    if missing:
        notes.append(f"{len(missing)} referenced result(s) are missing from the results index: {', '.join(missing)}.")
    info = ResolvedReportInfo(id=definition.id, title=definition.title, description=definition.description,
                              audience=definition.audience, version=definition.version,
                              created_at=definition.created_at, updated_at=definition.updated_at)
    return ResolvedReport(engine_version=ENGINE_VERSION, generated_at=generated_at, project_id=definition.project_id,
                          project_name=project_name, report=info, sections=sections, included_result_ids=order,
                          missing_result_ids=missing, metric_table=table,
                          metric_table_omitted=total - len(table), notes=notes)

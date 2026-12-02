"""Flatten a ``ResolvedReport`` into a short list of document blocks (pure function).

Markdown, HTML, DOCX and PDF render the same blocks, so the documents say the same thing in every format.
Blocks carry plain text only; every renderer escapes it for its own format.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from app.models.reports import (ResolvedMethodologySection, ResolvedProvenance, ResolvedReport, ResolvedResultSection,
                                ResolvedResultsTableSection, ResolvedTextSection)

Tone = Literal["normal", "meta", "note", "warning", "missing"]


@dataclass(frozen=True)
class Heading:
    level: int  # 1..3
    text: str


@dataclass(frozen=True)
class Paragraph:
    text: str
    tone: Tone = "normal"
    user_text: bool = False  # written by a person (report author); kept as plain text


@dataclass(frozen=True)
class BulletList:
    items: list[str]


@dataclass(frozen=True)
class Table:
    header: list[str] | None  # None = key/value table without a header row
    rows: list[list[str]]
    caption: str | None = None
    widths: list[float] | None = field(default=None)  # relative column widths (optional)


Block = Heading | Paragraph | BulletList | Table

READING_GUIDE = (
    "How to read this report: findings are grouped by class (facts, calculations, assumptions, inferences, "
    "recommendations, unverified statements, limitations) and the classes are never mixed. Every metric states "
    "its unit and its basis (measured, calculated, estimated, simulated, optimised, bound or assumed). A metric "
    "without a value is shown as not computable, with the reason, and never as 0. Recommendations are never "
    "applied automatically.")


def _provenance_rows(p: ResolvedProvenance) -> list[list[str]]:
    rows = [["Engine", f"{p.engine} {p.engine_version}"],
            ["Deterministic", "yes" if p.deterministic else "no"],
            ["Seed", "none" if p.seed is None else str(p.seed)],
            ["Input fingerprint (SHA-256)", p.input_fingerprint],
            ["Parameters", p.parameters_text]]
    for i, inp in enumerate(p.inputs, start=1):
        text = f"{inp.kind}: {inp.ref}"
        if inp.label:
            text += f" ({inp.label})"
        text += f"; fingerprint {inp.fingerprint}" if inp.fingerprint else "; no fingerprint recorded"
        rows.append([f"Input {i}", text])
    if not p.inputs:
        rows.append(["Inputs", "none recorded"])
    return rows


def _result(s: ResolvedResultSection) -> list[Block]:
    out: list[Block] = [Heading(2, s.heading)]
    if s.missing or s.result is None:
        out.append(Paragraph(f"MISSING RESULT {s.result_id}. {s.missing_reason or ''}".strip(), tone="missing"))
        return out
    r = s.result
    meta = [["Result", r.id], ["Module / kind", f"{r.module} / {r.kind}"], ["Title", r.title],
            ["Status", r.status.value + (f": {r.status_explanation}" if r.status_explanation else "")]]
    if r.quality:
        meta.append(["Quality", r.quality])
    meta.append(["Created", r.created_at.isoformat(timespec="seconds")])
    out.append(Table(None, meta, widths=[1, 3]))
    if r.summary:
        out.append(Paragraph(r.summary))
    if s.include_metrics:
        out.append(Heading(3, "Metrics"))
        if not s.metrics:
            out.append(Paragraph("This result reports no metrics.", tone="note"))
        else:
            rows = []
            for m in s.metrics:
                value = m.display if m.computable else f"not computable: {m.not_computable_reason}"
                rows.append([m.label, value, m.unit or "no unit", m.basis.value, m.direction.value.replace("_", " "),
                             m.key])
            out.append(Table(["Metric", "Value", "Unit", "Basis", "Direction", "Key"], rows,
                             widths=[2.2, 2, 0.9, 1, 1.2, 1.7]))
            if s.metrics_omitted:
                out.append(Paragraph(f"{s.metrics_omitted} more rows omitted (all metrics are in the CSV, XLSX and "
                                     "JSON formats of this report up to their own limits).", tone="note"))
    if s.include_findings:
        if not s.finding_groups:
            out.append(Heading(3, "Findings"))
            out.append(Paragraph("This result records no findings.", tone="note"))
        for g in s.finding_groups:
            out.append(Heading(3, f"Findings: {g.label} ({len(g.findings) + g.omitted})"))
            out.append(Paragraph(g.description, tone="meta"))
            items = []
            for f in g.findings:
                text = f"[{g.label} | {f.severity.value}] {f.statement}"
                if f.evidence:
                    text += " Evidence: " + "; ".join(f.evidence)
                items.append(text)
            out.append(BulletList(items))
            if g.omitted:
                out.append(Paragraph(f"{g.omitted} more {g.label.lower()} omitted.", tone="note"))
    if s.include_provenance and s.provenance is not None:
        out.append(Heading(3, "Provenance"))
        out.append(Table(None, _provenance_rows(s.provenance), widths=[1, 3]))
    return out


def _comparison(s: ResolvedResultsTableSection) -> list[Block]:
    out: list[Block] = [Heading(2, s.heading)]
    cols = [f"{c.result_id}" + (f" ({c.title})" if c.title else " (missing)") for c in s.columns]
    out.append(BulletList([f"Column {i}: {c}" for i, c in enumerate(cols, start=1)]))
    comparable = [r for r in s.rows if r.comparable]
    others = [r for r in s.rows if not r.comparable]
    if comparable:
        header = ["Metric", "Unit", "Basis"] + [f"Column {i}" for i in range(1, len(s.columns) + 1)]
        rows = [[r.label, r.unit or "no unit", r.basis.value if r.basis else ""] + [c.display for c in r.cells]
                for r in comparable]
        out.append(Table(header, rows))
    if others:
        out.append(Heading(3, "Not shown side by side"))
        out.append(BulletList([f"{r.label} ({r.key}): {r.reason}" for r in others]))
    if s.rows_omitted:
        out.append(Paragraph(f"{s.rows_omitted} more rows omitted.", tone="note"))
    for n in s.notes:
        out.append(Paragraph(n, tone="warning"))
    return out


def _methodology(s: ResolvedMethodologySection, report: ResolvedReport) -> list[Block]:
    out: list[Block] = [Heading(2, s.heading),
                        Paragraph(f"Generated by WorkForge Report Studio {report.engine_version} on "
                                  f"{report.generated_at.isoformat(timespec='seconds')} from report version "
                                  f"{report.report.version}. All analyses ran locally; no AI or network service "
                                  "was used. Each result below can be reproduced from its engine version, "
                                  "parameters, seed and input fingerprints.", tone="meta")]
    for e in s.entries:
        out.append(Heading(3, f"{e.title} ({e.result_id})"))
        rows = [["Module / kind", f"{e.module} / {e.kind}"], ["Status", e.status.value],
                ["Created", e.created_at.isoformat(timespec="seconds")]]
        if e.quality:
            rows.append(["Quality", e.quality])
        out.append(Table(None, rows + _provenance_rows(e.provenance), widths=[1, 3]))
    for rid in s.missing_result_ids:
        out.append(Paragraph(f"MISSING RESULT {rid}: no methodology can be given for it.", tone="missing"))
    for n in s.notes:
        out.append(Paragraph(n, tone="note"))
    return out


def report_blocks(report: ResolvedReport) -> list[Block]:
    info = report.report
    out: list[Block] = [Heading(1, info.title)]
    if info.description:
        out.append(Paragraph(info.description, user_text=True))
    meta = [["Project", f"{report.project_name} ({report.project_id})"],
            ["Audience", info.audience or "not stated"],
            ["Report", f"{info.id}, version {info.version}, updated {info.updated_at.isoformat(timespec='seconds')}"],
            ["Generated", report.generated_at.isoformat(timespec="seconds")],
            ["Results included", str(len(report.included_result_ids))
             + (f" ({len(report.missing_result_ids)} missing)" if report.missing_result_ids else "")]]
    out.append(Table(None, meta, widths=[1, 3]))
    out.append(Paragraph(READING_GUIDE, tone="meta"))
    for n in report.notes:
        out.append(Paragraph(n, tone="warning"))
    if not report.sections:
        out.append(Paragraph("This report has no sections yet.", tone="note"))
    for s in report.sections:
        if isinstance(s, ResolvedTextSection):
            out.append(Heading(2, s.heading))
            paragraphs = [p.strip("\n") for p in s.body.replace("\r\n", "\n").split("\n\n")]
            paragraphs = [p for p in paragraphs if p.strip()]
            if not paragraphs:
                out.append(Paragraph("(empty)", tone="note"))
            out.extend(Paragraph(p, user_text=True) for p in paragraphs)
        elif isinstance(s, ResolvedResultSection):
            out.extend(_result(s))
        elif isinstance(s, ResolvedResultsTableSection):
            out.extend(_comparison(s))
        elif isinstance(s, ResolvedMethodologySection):
            out.extend(_methodology(s, report))
    return out

"""XLSX renderer (openpyxl; pure function of a ``ResolvedReport``).

Sheets: Report (overview), Text, Results, Metrics, Findings, Comparison, Methodology, Provenance. Numeric metric
values are written as numbers; a value that is not computable is an empty cell with "not computable" and its
reason beside it. No cell is ever a formula: strings that start with '=' are stored as text.
"""

from __future__ import annotations

import io
import math
from typing import Any

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.worksheet import Worksheet

from app.engines.reporting.blocks import READING_GUIDE
from app.models.reports import (ResolvedMethodologySection, ResolvedReport, ResolvedResultSection,
                                ResolvedResultsTableSection, ResolvedTextSection)

MAX_CELL_CHARS = 32_000  # Excel's limit is 32,767 characters per cell
_HEADER_FONT = Font(bold=True)
_HEADER_FILL = PatternFill("solid", fgColor="EEF0F2")


def _clean(value: Any) -> Any:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return repr(value)  # labelled as text, never a misleading number
        return value
    text = ILLEGAL_CHARACTERS_RE.sub("?", str(value))
    if len(text) > MAX_CELL_CHARS:
        text = text[:MAX_CELL_CHARS] + " ... (truncated)"
    return text


def _append(ws: Worksheet, row: list[Any]) -> None:
    ws.append([_clean(v) for v in row])
    for cell in ws[ws.max_row]:
        if isinstance(cell.value, str):
            cell.data_type = "s"  # never a formula, even when the text starts with '='


def _sheet(wb: Workbook, title: str, header: list[str], widths: list[int]) -> Worksheet:
    ws = wb.create_sheet(title)
    _append(ws, header)
    for i, cell in enumerate(ws[1]):
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        ws.column_dimensions[cell.column_letter].width = widths[i] if i < len(widths) else 18
    ws.freeze_panes = "A2"
    return ws


def render_xlsx(report: ResolvedReport) -> bytes:
    wb = Workbook()
    overview = wb.active
    overview.title = "Report"
    info = report.report
    for row in (["Title", info.title], ["Description", info.description], ["Audience", info.audience or "not stated"],
                ["Project", f"{report.project_name} ({report.project_id})"], ["Report id", info.id],
                ["Report version", info.version], ["Generated", report.generated_at.isoformat(timespec="seconds")],
                ["Engine version", report.engine_version], ["Schema", report.schema_version],
                ["Results included", len(report.included_result_ids)],
                ["Missing results", ", ".join(report.missing_result_ids) or "none"],
                ["How to read", READING_GUIDE]):
        _append(overview, row)
    for note in report.notes:
        _append(overview, ["Note", note])
    _append(overview, [])
    _append(overview, ["Section", "Type", "Heading"])
    for n, s in enumerate(report.sections, start=1):
        _append(overview, [n, s.type, s.heading])
    overview.column_dimensions["A"].width = 20
    overview.column_dimensions["B"].width = 90
    overview.column_dimensions["C"].width = 50
    for cell in overview["A"]:
        cell.font = _HEADER_FONT
    for cell in overview["B"]:
        cell.alignment = Alignment(wrap_text=True, vertical="top")

    text = _sheet(wb, "Text", ["Section", "Heading", "Text"], [9, 30, 100])
    results = _sheet(wb, "Results", ["Section", "Result id", "Missing", "Title", "Module", "Kind", "Status",
                                     "Status explanation", "Quality", "Summary", "Created"],
                     [9, 26, 9, 40, 14, 16, 14, 40, 16, 60, 22])
    metrics = _sheet(wb, "Metrics", ["Result id", "Module", "Key", "Label", "Value", "Computable", "Reason", "Unit",
                                     "Basis", "Direction", "Group", "Note"],
                     [26, 14, 28, 34, 16, 11, 40, 10, 12, 18, 16, 40])
    findings = _sheet(wb, "Findings", ["Section", "Result id", "Class", "Class label", "Severity", "Finding id",
                                       "Statement", "Evidence"], [9, 26, 14, 22, 10, 14, 80, 60])
    comparison = _sheet(wb, "Comparison", ["Section", "Key", "Label", "Unit", "Basis", "Comparable", "Reason",
                                           "Result id", "Value", "Shown as"], [9, 28, 34, 10, 12, 11, 50, 26, 16, 30])
    methodology = _sheet(wb, "Methodology", ["Section", "Result id", "Title", "Module", "Kind", "Status", "Quality",
                                             "Created", "Missing"], [9, 26, 40, 14, 16, 14, 16, 22, 9])
    provenance = _sheet(wb, "Provenance", ["Result id", "Engine", "Engine version", "Deterministic", "Seed",
                                           "Input fingerprint", "Parameters (JSON)", "Inputs"],
                        [26, 18, 14, 13, 10, 66, 80, 80])

    prov_seen: set[str] = set()

    def add_provenance(rid: str, p: Any) -> None:
        if rid in prov_seen:
            return
        prov_seen.add(rid)
        inputs = "; ".join(f"{i.kind}: {i.ref}" + (f" [{i.fingerprint}]" if i.fingerprint else "")
                           for i in p.inputs) or "none recorded"
        _append(provenance, [rid, p.engine, p.engine_version, p.deterministic, p.seed, p.input_fingerprint,
                             p.parameters_text, inputs])

    for n, s in enumerate(report.sections, start=1):
        if isinstance(s, ResolvedTextSection):
            _append(text, [n, s.heading, s.body])
        elif isinstance(s, ResolvedResultSection):
            r = s.result
            if s.missing or r is None:
                _append(results, [n, s.result_id, True, None, None, None, None, s.missing_reason])
                continue
            _append(results, [n, r.id, False, r.title, r.module, r.kind, r.status.value, r.status_explanation,
                              r.quality, r.summary, r.created_at.isoformat(timespec="seconds")])
            for g in s.finding_groups:
                for f in g.findings:
                    _append(findings, [n, r.id, g.finding_class.value, g.label, f.severity.value, f.id, f.statement,
                                       "; ".join(f.evidence)])
                if g.omitted:
                    _append(findings, [n, r.id, g.finding_class.value, g.label, None, None,
                                       f"{g.omitted} more rows omitted", None])
            if s.provenance is not None:
                add_provenance(r.id, s.provenance)
        elif isinstance(s, ResolvedResultsTableSection):
            for row in s.rows:
                if not row.comparable:
                    _append(comparison, [n, row.key, row.label, row.unit, row.basis.value if row.basis else None,
                                         False, row.reason])
                    continue
                for col, cell in zip(s.columns, row.cells):
                    _append(comparison, [n, row.key, row.label, row.unit, row.basis.value if row.basis else None,
                                         True, None, col.result_id,
                                         cell.value if cell.present else None, cell.display])
            if s.rows_omitted:
                _append(comparison, [n, None, f"{s.rows_omitted} more rows omitted"])
            for note in s.notes:
                _append(comparison, [n, None, None, None, None, None, note])
        elif isinstance(s, ResolvedMethodologySection):
            for e in s.entries:
                _append(methodology, [n, e.result_id, e.title, e.module, e.kind, e.status.value, e.quality,
                                      e.created_at.isoformat(timespec="seconds"), False])
                add_provenance(e.result_id, e.provenance)
            for rid in s.missing_result_ids:
                _append(methodology, [n, rid, None, None, None, None, None, None, True])

    for m in report.metric_table:
        _append(metrics, [m.result_id, m.module, m.key, m.label, m.value, m.computable,
                          None if m.computable else f"not computable: {m.not_computable_reason}", m.unit,
                          m.basis.value, m.direction.value, m.group, m.note])
    if report.metric_table_omitted:
        _append(metrics, [None, None, None, f"{report.metric_table_omitted} more rows omitted"])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()

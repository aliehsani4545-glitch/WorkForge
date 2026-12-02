"""Report Studio engine (Engine 11): resolve report definitions against the results index and render them.

Everything here is a pure function: ``resolve_report`` turns a definition plus a result lookup into a
``ResolvedReport``; each renderer turns a ``ResolvedReport`` into bytes. No storage, no network, no AI.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass

from app.engines.reporting.render_docx import render_docx
from app.engines.reporting.render_pdf import render_pdf_with_notes
from app.engines.reporting.render_text import render_csv, render_html, render_json, render_markdown
from app.engines.reporting.render_xlsx import render_xlsx
from app.engines.reporting.resolve import ENGINE_VERSION, format_value, group_findings, resolve_report
from app.models.reports import ReportFormat, ResolvedReport

__all__ = ["ENGINE_VERSION", "MEDIA_TYPES", "Rendered", "format_value", "group_findings", "render",
           "report_file_name", "resolve_report"]

MEDIA_TYPES: dict[ReportFormat, str] = {
    ReportFormat.pdf: "application/pdf",
    ReportFormat.docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ReportFormat.xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ReportFormat.html: "text/html; charset=utf-8",
    ReportFormat.md: "text/markdown; charset=utf-8",
    ReportFormat.json: "application/json",
    ReportFormat.csv: "text/csv; charset=utf-8",
}


@dataclass(frozen=True)
class Rendered:
    content: bytes
    media_type: str
    file_name: str
    notes: list[str]


def _plain(fn: Callable[[ResolvedReport], bytes]) -> Callable[[ResolvedReport], tuple[bytes, list[str]]]:
    return lambda r: (fn(r), [])


_RENDERERS: dict[ReportFormat, Callable[[ResolvedReport], tuple[bytes, list[str]]]] = {
    ReportFormat.pdf: render_pdf_with_notes,
    ReportFormat.docx: _plain(render_docx),
    ReportFormat.xlsx: _plain(render_xlsx),
    ReportFormat.html: _plain(render_html),
    ReportFormat.md: _plain(render_markdown),
    ReportFormat.json: _plain(render_json),
    ReportFormat.csv: _plain(render_csv),
}


def report_file_name(title: str, report_id: str, fmt: ReportFormat) -> str:
    """ASCII-only file name: '<title slug>_<report id>.<ext>' (matches the desktop Save dialog's safe-name rule)."""
    ascii_title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^A-Za-z0-9]+", "-", ascii_title).strip("-")[:60].strip("-")
    base = f"{slug}_{report_id}" if slug else report_id
    return f"{base}.{fmt.value}"


def render(report: ResolvedReport, fmt: ReportFormat) -> Rendered:
    content, notes = _RENDERERS[fmt](report)
    return Rendered(content=content, media_type=MEDIA_TYPES[fmt],
                    file_name=report_file_name(report.report.title, report.report.id, fmt), notes=notes)

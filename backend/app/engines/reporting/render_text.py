"""Markdown, HTML, JSON and CSV renderers (pure functions of a ``ResolvedReport``)."""

from __future__ import annotations

import csv
import html
import io
import math
import re

from app.engines.reporting.blocks import Block, BulletList, Heading, Paragraph, Table, report_blocks
from app.models.reports import ResolvedReport

# ---------------------------------------------------------------- Markdown
_MD_SPECIAL = re.compile(r"([\\`*_{}\[\]<>#+!|~])")


def md_escape(text: str) -> str:
    """Escape Markdown syntax so generated text (statements, labels) renders literally."""
    text = _MD_SPECIAL.sub(r"\\\1", text)
    text = re.sub(r"(?m)^(\s*)([-=])", r"\1\\\2", text)          # list markers / setext underlines
    text = re.sub(r"(?m)^(\s*\d+)\.", r"\1\\.", text)             # ordered list markers
    return text


def _md_user(text: str) -> str:
    """User-written text is kept as written (it may be Markdown), but raw HTML is neutralised."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _md_cell(text: str) -> str:
    return md_escape(text).replace("\r", " ").replace("\n", " ")


def render_markdown(report: ResolvedReport) -> bytes:
    lines: list[str] = []
    for b in report_blocks(report):
        if isinstance(b, Heading):
            lines += ["#" * b.level + " " + md_escape(b.text).replace("\n", " "), ""]
        elif isinstance(b, Paragraph):
            text = _md_user(b.text) if b.user_text else md_escape(b.text)
            if b.tone == "missing":
                text = f"> **{text}**"
            elif b.tone == "warning":
                text = f"> {text}"
            elif b.tone in ("meta", "note"):
                text = f"*{text}*"
            lines += [text, ""]
        elif isinstance(b, BulletList):
            lines += [f"- {md_escape(i).replace(chr(10), ' ')}" for i in b.items] + [""]
        elif isinstance(b, Table):
            header = b.header or ["Field", "Value"]
            lines.append("| " + " | ".join(_md_cell(h) for h in header) + " |")
            lines.append("|" + "|".join(" --- " for _ in header) + "|")
            for row in b.rows:
                lines.append("| " + " | ".join(_md_cell(c) for c in row) + " |")
            lines.append("")
    return ("\n".join(lines).rstrip() + "\n").encode("utf-8")


# ---------------------------------------------------------------- HTML
_CSS = """
:root{color-scheme:light}
body{font-family:Segoe UI,Helvetica,Arial,sans-serif;font-size:14px;line-height:1.45;color:#1b1f24;
max-width:960px;margin:24px auto;padding:0 16px;background:#fff}
h1{font-size:26px;margin:0 0 12px}h2{font-size:20px;margin:28px 0 8px;border-bottom:1px solid #d0d7de;
padding-bottom:4px}h3{font-size:16px;margin:18px 0 6px}
table{border-collapse:collapse;width:100%;margin:8px 0 12px;font-size:13px}
th,td{border:1px solid #d0d7de;padding:4px 6px;text-align:left;vertical-align:top;word-break:break-word}
th{background:#f3f4f6}td.k{width:28%;color:#57606a;background:#fafbfc}
p.meta,p.note{color:#57606a;font-style:italic}p.warning{background:#fff8e1;border-left:4px solid #d4a72c;
padding:6px 8px}p.missing{background:#ffebe9;border-left:4px solid #cf222e;padding:6px 8px;font-weight:600}
p.user{white-space:pre-wrap}ul{margin:4px 0 12px;padding-left:22px}li{margin:2px 0}
@media print{body{margin:0;max-width:none}h2{break-after:avoid}table,li{break-inside:avoid}}
"""


def _h(text: str) -> str:
    return html.escape(text, quote=True)


def render_html(report: ResolvedReport) -> bytes:
    parts = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">',
             '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">',
             '<meta name="viewport" content="width=device-width, initial-scale=1">',
             f"<title>{_h(report.report.title)}</title>",
             f'<meta name="generator" content="WorkForge Report Studio {_h(report.engine_version)}">',
             f"<style>{_CSS}</style></head><body>"]
    for b in report_blocks(report):
        if isinstance(b, Heading):
            parts.append(f"<h{b.level}>{_h(b.text)}</h{b.level}>")
        elif isinstance(b, Paragraph):
            cls = "user" if b.user_text else b.tone
            parts.append(f'<p class="{cls}">{_h(b.text)}</p>')
        elif isinstance(b, BulletList):
            parts.append("<ul>" + "".join(f"<li>{_h(i)}</li>" for i in b.items) + "</ul>")
        elif isinstance(b, Table):
            rows = []
            if b.header:
                rows.append("<thead><tr>" + "".join(f"<th>{_h(h)}</th>" for h in b.header) + "</tr></thead>")
            body = []
            for row in b.rows:
                if b.header is None:
                    body.append("<tr>" + "".join(f'<td class="k">{_h(c)}</td>' if i == 0 else f"<td>{_h(c)}</td>"
                                                 for i, c in enumerate(row)) + "</tr>")
                else:
                    body.append("<tr>" + "".join(f"<td>{_h(c)}</td>" for c in row) + "</tr>")
            rows.append("<tbody>" + "".join(body) + "</tbody>")
            parts.append("<table>" + "".join(rows) + "</table>")
    parts.append("</body></html>")
    return "\n".join(parts).encode("utf-8")


# ---------------------------------------------------------------- JSON
def render_json(report: ResolvedReport) -> bytes:
    return report.model_dump_json(indent=2).encode("utf-8")


# ---------------------------------------------------------------- CSV
CSV_COLUMNS = ["result_id", "module", "key", "label", "value", "unit", "basis", "direction", "computable", "reason"]


def _csv_text(value: str | None) -> str:
    """Text cells that a spreadsheet would read as a formula are prefixed with an apostrophe."""
    if value is None:
        return ""
    if value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _csv_value(value: float | int | str | bool | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return _csv_text(repr(value))
    if isinstance(value, (int, float)):
        return repr(value) if isinstance(value, float) else str(value)
    return _csv_text(value)


def render_csv(report: ResolvedReport) -> bytes:
    """All metrics of every included result (each result once, in first-use order)."""
    buf = io.StringIO()
    w = csv.writer(buf)  # default line terminator: CRLF
    w.writerow(CSV_COLUMNS)
    for m in report.metric_table:
        w.writerow([m.result_id, m.module, _csv_text(m.key), _csv_text(m.label), _csv_value(m.value),
                    _csv_text(m.unit), m.basis.value, m.direction.value, "true" if m.computable else "false",
                    _csv_text(m.not_computable_reason)])
    if report.metric_table_omitted:
        w.writerow(["", "", "", f"{report.metric_table_omitted} more rows omitted", "", "", "", "", "", ""])
    return buf.getvalue().encode("utf-8-sig")

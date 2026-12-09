"""XLSX, CSV, JSON, HTML, SVG and PNG renderers for export documents (pure functions; stdlib + openpyxl only).

* XLSX (openpyxl write-only): a "Report" sheet (metadata, status, warnings, notes), a "Columns" sheet (every column
  with its data type and unit), one sheet per table with typed cells (numbers stay numbers, text that starts with
  '=' is stored as text and never becomes a formula) and one sheet per chart with its data. Missing values are
  empty cells.
* CSV: always a ZIP (both modes) with one CSV per table (UTF-8 with BOM), ``metadata.json`` (status, warnings,
  parameters, view filters) and ``README.txt``. Numbers are written with full precision (``repr``); an empty field
  means no value (missing, unknown or not computable), never 0. Text that a spreadsheet would run as a formula (it
  starts with =, +, -, @, tab or carriage return) gets a leading apostrophe, as in the Report Studio CSV, so that
  opening the file cannot run formulas or DDE commands from imported text. The README says so; the JSON and XLSX
  exports keep such text exactly.
* JSON: the whole document plus the exact engine payload (``payload``) and its SHA-256.
* HTML: one self-contained file (inline CSS, inline SVG charts, no scripts, no external resources).
* SVG / PNG: charts; several charts become a ZIP with one file per chart.
"""

from __future__ import annotations

import csv
import html
import io
import json
import math
import re
import unicodedata
import zipfile
from dataclasses import replace
from typing import Any

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill

from app.engines.export.chart import to_png, to_svg
from app.engines.export.document import (EXPORT_SCHEMA, BulletBlock, ChartBlock, ExportDocument, KeyValueBlock,
                                         TableBlock, TextBlock, Tick, display, json_safe)

MAX_CELL_CHARS = 32_000
MAX_HTML_ROWS = 5_000      # per table; a browser page with 100k table rows is unusable (XLSX/CSV/JSON hold all)
TICK_ROWS = 5_000          # rows between progress/cancel ticks while writing XLSX
_BOLD = Font(bold=True)
_FILL = PatternFill("solid", fgColor="EEF0F2")


def slug(text: str, limit: int = 40) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Za-z0-9]+", "-", ascii_text).strip("-")[:limit].strip("-") or "table"


def _meta_rows(doc: ExportDocument) -> list[tuple[str, Any]]:
    rows: list[tuple[str, Any]] = [("Title", doc.title), ("Module", doc.module_label),
                                   ("Mode", "Full report" if doc.mode == "full" else "Current view (filtered)"),
                                   ("Analysis complete", "yes" if doc.complete else "NO - INCOMPLETE ANALYSIS")]
    rows += [("Incomplete because", r) for r in doc.status_reasons]
    if doc.view_description:
        rows.append(("Current view", doc.view_description))
    rows += list(doc.metadata)
    rows.append(("Source payload SHA-256", doc.source_sha256))
    rows += [("Warning", w) for w in doc.warnings]
    rows.append(("Missing values", "An empty cell means no value (missing, unknown or not computable); it is never 0."))
    return rows


# ---------------------------------------------------------------- XLSX
def render_xlsx(doc: ExportDocument, tick: Tick | None = None) -> tuple[bytes, list[str]]:
    wb = Workbook(write_only=True)
    notes: list[str] = []
    counters = {"illegal": 0, "truncated": 0}

    def clean(v: Any) -> Any:
        if v is None or isinstance(v, bool):
            return v
        if isinstance(v, (int, float)):
            if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
                return repr(v)
            return v
        if isinstance(v, (dict, list)):
            v = json.dumps(json_safe(v), ensure_ascii=False, default=str)
        text = str(v)
        cleaned = ILLEGAL_CHARACTERS_RE.sub("?", text)
        if cleaned != text:
            counters["illegal"] += 1
        if len(cleaned) > MAX_CELL_CHARS:
            counters["truncated"] += 1
            cleaned = cleaned[:MAX_CELL_CHARS] + " ... (truncated)"
        return cleaned

    def row(ws, values: list[Any], header: bool = False) -> None:  # type: ignore[no-untyped-def]
        cells = []
        for v in values:
            c = WriteOnlyCell(ws, value=clean(v))
            if isinstance(c.value, str):
                c.data_type = "s"     # never a formula
            elif isinstance(c.value, float) and not isinstance(c.value, bool):
                # openpyxl writes '%.16g', which loses the 17th significant digit of some doubles; repr() is the
                # shortest text that reads back as exactly the same double (Excel parses it the same way).
                c._value = repr(c.value)
                c.data_type = "n"
            if header:
                c.font, c.fill = _BOLD, _FILL
            cells.append(c)
        ws.append(cells)

    used: set[str] = set()

    def title(base: str) -> str:
        t = re.sub(r"[\[\]:*?/\\]", " ", base).strip()[:28] or "Sheet"
        name, n = t, 2
        while name.lower() in used:
            name = f"{t[:25]} {n}"
            n += 1
        used.add(name.lower())
        return name

    rep = wb.create_sheet(title("Report"))
    rep.column_dimensions["A"].width = 28
    rep.column_dimensions["B"].width = 100
    for k, v in _meta_rows(doc):
        row(rep, [k, v])
    cols = wb.create_sheet(title("Columns"))
    row(cols, ["Table", "Sheet", "Column", "Label", "Type", "Unit", "Rows"], header=True)
    tables = doc.tables()
    sheet_names: list[str] = []
    for t in tables:
        sheet_names.append(title(t.title))
        for c in t.columns:
            row(cols, [t.id, sheet_names[-1], c.key, c.label, c.type, c.unit, len(t.rows)])
    for t, name in zip(tables, sheet_names):
        ws = wb.create_sheet(name)
        ws.freeze_panes = "A2"
        row(ws, [c.label + (f" ({c.unit})" if c.unit else "") for c in t.columns], header=True)
        for n, r in enumerate(t.rows):
            if tick is not None and n % TICK_ROWS == 0:
                tick(f"XLSX: {t.title} ({n:,} of {len(t.rows):,} rows)")
            row(ws, list(r))
    for ch in doc.charts():
        ws = wb.create_sheet(title("Chart " + ch.title))
        if ch.chart == "matrix":
            row(ws, [""] + ch.col_labels, header=True)
            for label, vals in zip(ch.row_labels, ch.matrix):
                row(ws, [label] + list(vals))
        else:
            row(ws, ["Category"] + [name for name, _v in ch.series], header=True)
            for i, cat in enumerate(ch.categories):
                row(ws, [cat] + [vals[i] if i < len(vals) else None for _n, vals in ch.series])
    if counters["illegal"]:
        notes.append(f"{counters['illegal']} text value(s) contained characters XLSX cannot store; they were "
                     "replaced with '?'. The JSON export holds the original text.")
    if counters["truncated"]:
        notes.append(f"{counters['truncated']} text value(s) were longer than Excel's cell limit and were "
                     "truncated; the JSON export holds the full text.")
    if notes:
        nws = wb.create_sheet(title("Rendering notes"))
        for n in notes:
            row(nws, [n])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), notes


# ---------------------------------------------------------------- CSV
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_text(text: str, escaped: list[int] | None = None) -> str:
    """Text a spreadsheet would read as a formula gets a leading apostrophe (CSV/DDE injection guard)."""
    if text[:1] in FORMULA_PREFIXES:
        if escaped is not None:
            escaped[0] += 1
        return "'" + text
    return text


def csv_value(v: Any, escaped: list[int] | None = None) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return repr(v) if math.isfinite(v) else csv_text(repr(v), escaped)   # -1.5 stays a number; -inf is text
    if isinstance(v, int):
        return str(v)
    if isinstance(v, (dict, list)):
        return json.dumps(json_safe(v), ensure_ascii=False, default=str)
    return csv_text(str(v), escaped)


def table_csv(t: TableBlock, escaped: list[int] | None = None) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow([csv_text(c.label + (f" ({c.unit})" if c.unit else ""), escaped) for c in t.columns])
    for r in t.rows:
        w.writerow([csv_value(v, escaped) for v in r])
    return ("﻿" + buf.getvalue()).encode("utf-8")


def render_csv(doc: ExportDocument) -> tuple[bytes, list[str], str]:
    """(bytes, notes, 'zip'): one CSV per table plus metadata.json and README.txt, so that the status, warnings and
    (for a current-view export) the statement that the rows are filtered always travel with the data."""
    tables = doc.tables()
    notes: list[str] = []
    escaped = [0]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        names = []
        for i, t in enumerate(tables, start=1):
            name = f"{i:02d}_{slug(t.title)}.csv"
            names.append({"file": name, "table": t.id, "title": t.title, "rows": len(t.rows),
                          "columns": [{"key": c.key, "label": c.label, "type": c.type, "unit": c.unit}
                                      for c in t.columns]})
            z.writestr(name, table_csv(t, escaped))
        if escaped[0]:
            notes.append(f"{escaped[0]:,} text field(s) start with =, +, -, @, tab or carriage return (for example "
                         "formula text). In the CSV files they begin with an added apostrophe (') so that a "
                         "spreadsheet program does not run them as formulas. The JSON and XLSX exports hold the "
                         "exact text.")
        meta = {"schema": EXPORT_SCHEMA, "title": doc.title, "module": doc.module, "mode": doc.mode,
                "complete": doc.complete, "status_reasons": doc.status_reasons, "warnings": doc.warnings,
                "view_description": doc.view_description, "metadata": [[k, display(v)] for k, v in doc.metadata],
                "parameters": json_safe(doc.parameters), "source_sha256": doc.source_sha256, "tables": names,
                "notes": notes}
        z.writestr("metadata.json", json.dumps(meta, ensure_ascii=False, indent=2))
        readme = [doc.title, "", "Full report" if doc.mode == "full" else
                  f"CURRENT VIEW (FILTERED): {doc.view_description or ''}",
                  "COMPLETE" if doc.complete else "INCOMPLETE ANALYSIS: " + " ".join(doc.status_reasons), ""]
        readme += [f"Warning: {w}" for w in doc.warnings]
        readme += ["", "An empty field means no value (missing, unknown or not computable); it is never 0.", *notes]
        z.writestr("README.txt", "\r\n".join(readme))
    return buf.getvalue(), notes, "zip"


# ---------------------------------------------------------------- JSON
def _block_json(b: Any) -> dict[str, Any]:
    if isinstance(b, TableBlock):
        return {"type": "table", "id": b.id, "title": b.title, "note": b.note,
                "columns": [{"key": c.key, "label": c.label, "type": c.type, "unit": c.unit} for c in b.columns],
                "rows": json_safe(b.rows)}
    if isinstance(b, ChartBlock):
        return {"type": "chart", "id": b.id, "title": b.title, "chart": b.chart, "categories": b.categories,
                "series": [{"name": n, "values": json_safe(v)} for n, v in b.series], "value_label": b.value_label,
                "unit": b.unit, "row_labels": b.row_labels, "col_labels": b.col_labels, "matrix": json_safe(b.matrix),
                "note": b.note}
    if isinstance(b, KeyValueBlock):
        return {"type": "key_values", "title": b.title, "items": [[k, json_safe(v)] for k, v in b.items]}
    if isinstance(b, BulletBlock):
        return {"type": "bullets", "items": b.items}
    return {"type": "text", "text": b.text, "tone": b.tone}


def render_json(doc: ExportDocument, tick: Tick | None = None) -> tuple[bytes, list[str]]:
    out = {"schema": EXPORT_SCHEMA, "title": doc.title, "module": doc.module, "module_label": doc.module_label,
           "mode": doc.mode, "view_description": doc.view_description, "complete": doc.complete,
           "status_reasons": doc.status_reasons, "generated_at": doc.generated_at.isoformat(),
           "workforge_version": doc.workforge_version, "engine": doc.engine, "engine_version": doc.engine_version,
           "project_name": doc.project_name, "source_label": doc.source_label,
           "source_file_name": doc.source_file_name, "source_file_sha256": doc.source_file_sha256,
           "metadata": [[k, json_safe(v)] for k, v in doc.metadata], "parameters": json_safe(doc.parameters),
           "warnings": doc.warnings,
           "sections": [{"id": s.id, "title": s.title, "level": s.level, "blocks": [_block_json(b) for b in s.blocks]}
                        for s in doc.sections],
           "source_sha256": doc.source_sha256, "payload": json_safe(doc.payload)}
    notes = []
    if tick is not None:
        tick("JSON: writing")
    # Compact separators: the full engine payload of a large workbook is hundreds of MB with indentation.
    text = json.dumps(out, ensure_ascii=False, separators=(",", ":"), allow_nan=False, default=str)
    if '"NaN"' in text or '"Infinity"' in text or '"-Infinity"' in text:
        notes.append("Non-finite numbers (NaN, Infinity) are written as the strings 'NaN', 'Infinity', '-Infinity'.")
    return text.encode("utf-8"), notes


# ---------------------------------------------------------------- HTML
_CSS = """body{font-family:Segoe UI,Helvetica,Arial,sans-serif;color:#111827;margin:32px auto;max-width:1100px;
padding:0 16px;line-height:1.45}h1{font-size:24px}h2{font-size:18px;border-bottom:1px solid #d1d5db;padding-bottom:4px;
margin-top:32px}h3{font-size:15px;margin-top:20px}table{border-collapse:collapse;width:100%;font-size:12px;margin:8px 0}
th,td{border:1px solid #d1d5db;padding:3px 6px;text-align:left;vertical-align:top}th{background:#f3f4f6}
td.num{text-align:right;font-variant-numeric:tabular-nums}td.missing{color:#991b1b;font-style:italic}
.banner{padding:10px 14px;margin:12px 0;border-left:5px solid;font-weight:600}.incomplete{background:#fef2f2;
border-color:#b91c1c}.view{background:#fffbeb;border-color:#d97706}.meta{color:#4b5563}.warning{background:#fffbeb;
padding:6px 10px;border-left:3px solid #d97706}.note{color:#4b5563}code,.formula{font-family:Consolas,monospace}
nav ol{columns:2}.chart{overflow-x:auto;margin:12px 0}"""


def render_html(doc: ExportDocument, tick: Tick | None = None) -> tuple[bytes, list[str]]:
    e = html.escape
    notes: list[str] = []
    parts = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">',
             '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; '
             'img-src data:">', f"<title>{e(doc.title)}</title><style>{_CSS}</style></head><body>",
             f"<h1>{e(doc.title)}</h1>",
             f'<p class="meta">{e(doc.module_label)} | '
             f'{"Full report: everything the engine produced." if doc.mode == "full" else "Current view: a filtered export of what was on screen."}</p>']
    if not doc.complete:
        parts.append(f'<div class="banner incomplete">INCOMPLETE ANALYSIS. {e(" ".join(doc.status_reasons))}</div>')
    if doc.mode == "view" and doc.view_description:
        parts.append(f'<div class="banner view">{e(doc.view_description)}</div>')
    parts.append("<table>" + "".join(f"<tr><th>{e(str(k))}</th><td>{e(display(v))}</td></tr>" for k, v in doc.metadata)
                 + "</table>")
    if len(doc.sections) >= 3:
        parts.append("<nav><h2>Contents</h2><ol>" + "".join(
            f'<li><a href="#{e(s.id)}">{e(s.title)}</a></li>' for s in doc.sections if s.level == 1) + "</ol></nav>")
    for s in doc.sections:
        tag = "h2" if s.level == 1 else "h3"
        parts.append(f'<{tag} id="{e(s.id)}">{e(s.title)}</{tag}>')
        for b in s.blocks:
            if isinstance(b, TextBlock):
                parts.append(f'<p class="{e(b.tone)}">{e(b.text)}</p>')
            elif isinstance(b, BulletBlock):
                parts.append("<ul>" + "".join(f"<li>{e(i)}</li>" for i in b.items) + "</ul>")
            elif isinstance(b, KeyValueBlock):
                if b.title:
                    parts.append(f"<h3>{e(b.title)}</h3>")
                parts.append("<table>" + "".join(f"<tr><th>{e(str(k))}</th><td>{e(display(v))}</td></tr>"
                                                 for k, v in b.items) + "</table>")
            elif isinstance(b, TableBlock):
                if tick is not None:
                    tick(f"HTML: {b.title}")
                parts.append(f"<h3>{e(b.title)} ({len(b.rows):,} rows)</h3>")
                if b.note:
                    parts.append(f'<p class="meta">{e(b.note)}</p>')
                head = "".join(f"<th>{e(c.label + (f' ({c.unit})' if c.unit else ''))}</th>" for c in b.columns)
                body = []
                rows = b.rows
                if len(rows) > MAX_HTML_ROWS:
                    notes.append(f"Table '{b.title}': the HTML page shows the first {MAX_HTML_ROWS:,} of {len(rows):,} "
                                 "rows; XLSX, CSV and JSON hold every row.")
                    parts.append(f'<p class="warning">The first {MAX_HTML_ROWS:,} of {len(rows):,} rows are shown; '
                                 "the XLSX, CSV and JSON exports hold every row.</p>")
                    rows = rows[:MAX_HTML_ROWS]
                for r in rows:
                    cells = []
                    for i, v in enumerate(r):
                        ctype = b.columns[i].type if i < len(b.columns) else "text"
                        cls = ' class="missing"' if v is None else (
                            ' class="num"' if ctype in ("integer", "number") else
                            ' class="formula"' if ctype == "formula_text" else "")
                        cells.append(f"<td{cls}>{e(display(v, ctype))}</td>")
                    body.append("<tr>" + "".join(cells) + "</tr>")
                parts.append(f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>")
            elif isinstance(b, ChartBlock):
                parts.append(f'<div class="chart">{to_svg(b)}</div>')
    if doc.warnings:
        parts.append("<h2>Warnings</h2>" + "".join(f'<p class="warning">{e(w)}</p>' for w in doc.warnings))
    parts.append(f'<p class="meta">Generated by WorkForge {e(doc.workforge_version)} on '
                 f'{e(doc.generated_at.isoformat(timespec="seconds"))}. Source payload SHA-256 {e(doc.source_sha256)}. '
                 "A value shown as (missing) is missing, unknown or not computable; it is never 0.</p>")
    if notes:
        parts.append("<h2>Rendering notes</h2>" + "".join(f'<p class="warning">{e(n)}</p>' for n in notes))
    parts.append("</body></html>")
    return "\n".join(parts).encode("utf-8"), notes


# ---------------------------------------------------------------- SVG / PNG
def chart_status(doc: ExportDocument) -> tuple[str, str] | None:
    """(title prefix, note) stamped on chart images of an incomplete analysis or a filtered view; None otherwise."""
    if not doc.complete:
        first = doc.status_reasons[0] if doc.status_reasons else "see the full report"
        more = f" (+{len(doc.status_reasons) - 1} more reason(s) in the report)" if len(doc.status_reasons) > 1 else ""
        return "INCOMPLETE ANALYSIS", f"Incomplete analysis: {first}{more}"
    if doc.mode == "view":
        return "CURRENT VIEW (FILTERED)", f"Filtered view: {doc.view_description or 'see the report'}"
    return None


def render_charts(doc: ExportDocument, fmt: str, chart_id: str | None) -> tuple[bytes, list[str], str]:
    charts = doc.charts()
    if not charts:
        raise LookupError("no_charts")
    if chart_id:
        charts = [c for c in charts if c.id == chart_id]
        if not charts:
            raise LookupError("unknown_chart")
    notes: list[str] = []
    files: list[tuple[str, bytes]] = []
    status = chart_status(doc)
    for c in charts:
        name = slug(c.title)
        if status:   # a bare chart image must not look complete or unfiltered when the result is not
            c = replace(c, title=f"{status[0]}: {c.title}", note=status[1] + (f" {c.note}" if c.note else ""))
        if fmt == "svg":
            files.append((f"{name}.svg", to_svg(c).encode("utf-8")))
        else:
            data, unknown = to_png(c)
            if unknown:
                notes.append(f"Chart '{c.title}': {unknown} character(s) have no glyph in the PNG font and are drawn "
                             "as boxes; the SVG export shows them.")
            files.append((f"{name}.png", data))
    if len(files) == 1:
        return files[0][1], notes, fmt
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        seen: set[str] = set()
        for i, (name, data) in enumerate(files, start=1):
            n = f"{i:02d}_{name}"
            seen.add(n)
            z.writestr(n, data)
    return buf.getvalue(), notes, "zip"

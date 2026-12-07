"""PDF renderer for export documents, built on Report Studio's dependency-free PDF writer.

Adds what long analysis reports need: a header line on every page (WorkForge version, module, title, date), the mode
label and "Page i of N" in the footer, a table of contents with page numbers (two passes, so the numbers are exact),
vector charts, a red INCOMPLETE banner on page 1 when the analysis hit a limit, an amber CURRENT VIEW banner for
filtered exports, tables that keep their header with at least two rows and repeat it after a page break, and a
row cap per table (the note names the formats that hold every row). Characters outside WinAnsi are replaced with
'?' and counted in a rendering note.
"""

from __future__ import annotations

from app.engines.export.chart import layout, pdf_ops, svg_measure
from app.engines.export.document import (BulletBlock, ChartBlock, ExportDocument, KeyValueBlock, TableBlock,
                                         TextBlock, Tick, display)
from app.engines.reporting.blocks import Heading
from app.engines.reporting.render_pdf import (CONTENT_W, MARGIN_B, MARGIN_L, MARGIN_R, MARGIN_T, PAGE_H, PAGE_W,
                                              _Pdf, encode_winansi, pdf_string, text_width)

MAX_PDF_ROWS = 1500
TOC_LINES_PER_PAGE = 44
TOC_LEAD = 14.0


class _DocPdf(_Pdf):
    def __init__(self, encode) -> None:  # type: ignore[no-untyped-def]
        super().__init__()
        self.enc = encode
        self.heading_pages: list[tuple[str, int]] = []

    def banner(self, text: str, rgb_fill: str, rgb_bar: str) -> None:
        from app.engines.reporting.render_pdf import wrap
        lines = wrap(self.enc(text), True, 10, CONTENT_W - 20)
        h = len(lines) * 13 + 10
        self.layout.ensure(h + 6)
        top = self.layout.y
        self.layout.ops.append(f"{rgb_fill} rg {MARGIN_L} {top - h:.2f} {CONTENT_W} {h:.2f} re f 0 g")
        self.layout.ops.append(f"{rgb_bar} rg {MARGIN_L} {top - h:.2f} 4 {h:.2f} re f 0 g")
        y = top - 5
        for line in lines:
            y -= 11
            self.layout.text(MARGIN_L + 12, y, line, True, 10)
            y -= 2
        self.layout.y = top - h - 8

    def section_heading(self, title: str, level: int) -> None:
        self.heading(Heading(level, title), self.enc(title))
        if level <= 2:
            self.heading_pages.append((("    " if level == 2 else "") + title, len(self.layout.pages)))

    def chart(self, spec: ChartBlock) -> None:
        _p, _w, h = layout(spec, svg_measure, CONTENT_W)
        max_h = PAGE_H - MARGIN_T - MARGIN_B - 10
        scale = min(1.0, max_h / h)
        self.layout.ensure(h * scale + 8)
        top = self.layout.y
        ops, _h = pdf_ops(spec, MARGIN_L, top, CONTENT_W, self.enc)
        if scale < 1.0:
            ops = [f"q {scale:.4f} 0 0 {scale:.4f} {MARGIN_L * (1 - scale):.2f} {top * (1 - scale):.2f} cm"] + ops + ["Q"]
        self.layout.ops.extend(ops)
        self.layout.y = top - h * scale - 10

    def kv(self, items: list[tuple[str, object]]) -> None:
        rows = [[self.enc(str(k)), self.enc(display(v))] for k, v in items]
        self.layout.ensure(60)
        self.table(None, rows, [1, 2.6])

    def data_table(self, t: TableBlock, notes: list[str]) -> None:
        rows = t.rows
        if len(rows) > MAX_PDF_ROWS:
            notes.append(f"Table '{t.title}': the PDF shows the first {MAX_PDF_ROWS:,} of {len(rows):,} rows; XLSX, CSV, "
                         "JSON and HTML hold every row.")
            rows = rows[:MAX_PDF_ROWS]
        header = [self.enc(c.label + (f" ({c.unit})" if c.unit else "")) for c in t.columns]
        body = [[self.enc(display(v, t.columns[i].type) if i < len(t.columns) else display(v))
                 for i, v in enumerate(r)] for r in rows]
        if not body:
            self.paragraph("note", self.enc("No rows."), False)
            return
        self.layout.ensure(90)  # the header row and at least two rows stay together
        self.table(header, body, None)
        if len(t.rows) > MAX_PDF_ROWS:
            self.paragraph("warning", self.enc(f"{len(t.rows) - MAX_PDF_ROWS:,} more rows are not shown in the PDF; "
                                               "they are in the XLSX, CSV, JSON and HTML exports."), False)

    def toc(self, entries: list[tuple[str, int]], offset: int) -> None:
        self.section_heading_plain("Contents")
        for title, page in entries:
            self.layout.ensure(TOC_LEAD)
            self.layout.y -= TOC_LEAD
            data = self.enc(title)
            num = f"{page + offset}".encode("ascii")
            self.layout.text(MARGIN_L, self.layout.y, data[:110], False, 10)
            self.layout.text(PAGE_W - MARGIN_R - text_width(num, False, 10), self.layout.y, num, False, 10)
        self.layout.new_page()

    def section_heading_plain(self, title: str) -> None:
        self.heading(Heading(1, title), self.enc(title))

    def add_headers(self, header: bytes) -> None:
        from app.engines.reporting.render_pdf import wrap
        line = wrap(header, False, 7.5, CONTENT_W)[0]
        for i, ops in enumerate(self.layout.pages):
            if i == 0:
                continue
            ops.insert(0, f"BT 0.45 g /F1 7.5 Tf {MARGIN_L} {PAGE_H - 34:.2f} Td ({pdf_string(line)}) Tj 0 g ET")
            ops.insert(1, f"0.8 G 0.4 w {MARGIN_L} {PAGE_H - 38:.2f} m {PAGE_W - MARGIN_R} {PAGE_H - 38:.2f} l S 0 G")


def _render(doc: ExportDocument, toc_entries: list[tuple[str, int]] | None, toc_pages: int, tick: Tick | None = None
            ) -> tuple[bytes, list[tuple[str, int]], list[str], int]:
    replaced = 0

    def enc(text: str) -> bytes:
        nonlocal replaced
        data, n = encode_winansi(text)
        replaced += n
        return data

    notes: list[str] = []
    pdf = _DocPdf(enc)
    pdf.section_heading_plain(doc.title)
    mode_text = ("Full report: everything the engine produced." if doc.mode == "full"
                 else "Current view: a filtered export of what was on screen.")
    pdf.paragraph("meta", enc(f"{doc.module_label} | {mode_text}"), False)
    if not doc.complete:
        pdf.banner("INCOMPLETE ANALYSIS. " + " ".join(doc.status_reasons), "1 0.93 0.93", "0.8 0 0")
    if doc.mode == "view" and doc.view_description:
        pdf.banner(doc.view_description, "1 0.97 0.88", "0.85 0.55 0")
    pdf.kv(doc.metadata)
    if toc_entries is not None:
        pdf.toc(toc_entries, toc_pages)
    first_section_page = len(pdf.layout.pages)
    for section in doc.sections:
        pdf.section_heading(section.title, section.level)
        for b in section.blocks:
            if isinstance(b, TextBlock):
                pdf.paragraph(b.tone, enc(b.text), False)
            elif isinstance(b, BulletBlock):
                pdf.bullets([enc(i) for i in b.items])
            elif isinstance(b, KeyValueBlock):
                if b.title:
                    pdf.heading(Heading(3, b.title), enc(b.title))
                pdf.kv(b.items)
            elif isinstance(b, TableBlock):
                if tick is not None:
                    tick(f"PDF: {b.title}")
                pdf.heading(Heading(3, b.title), enc(b.title))
                if b.note:
                    pdf.paragraph("meta", enc(b.note), False)
                pdf.data_table(b, notes)
            elif isinstance(b, ChartBlock):
                pdf.chart(b)
    if doc.notes or notes or replaced:
        all_notes = list(doc.notes) + notes
        if replaced:
            all_notes.append(f"{replaced} character(s) outside the PDF's WinAnsi character set were replaced with '?'. "
                             "The HTML, XLSX, CSV and JSON formats contain the original text.")
        pdf.section_heading("Rendering notes", 1)
        for n in all_notes:
            pdf.paragraph("warning", encode_winansi(n)[0], False)
        notes = all_notes
    headings = [(t, p - first_section_page) for t, p in pdf.heading_pages]
    header = enc(f"WorkForge {doc.workforge_version} | {doc.module_label} | {doc.title} | generated "
                 f"{doc.generated_at.isoformat(timespec='seconds')}")
    pdf.add_headers(header)
    footer = enc(("FULL REPORT" if doc.mode == "full" else "CURRENT VIEW (FILTERED)")
                 + ("" if doc.complete else " | INCOMPLETE") + f" | {doc.title}")
    created = doc.generated_at.strftime("%Y%m%d%H%M%S")
    return pdf.finish(enc(doc.title), footer, created), headings, notes, first_section_page


def render_pdf(doc: ExportDocument, tick: Tick | None = None) -> tuple[bytes, list[str]]:
    """Render; documents with three or more sections get a table of contents with exact page numbers."""
    data, headings, notes, _first = _render(doc, None, 0, tick)
    if len(doc.sections) < 3:
        return data, notes
    # TOC entries are page numbers relative to the first section page; pass k uses the offset measured in pass k-1.
    offset = 2 + max(0, (len(headings) - 1) // TOC_LINES_PER_PAGE)
    for _ in range(4):
        data, rel, notes, first = _render(doc, headings, offset, tick)
        if rel == headings and first == offset:
            break
        headings, offset = rel, first
    return data, notes

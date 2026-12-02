"""A minimal, dependency-free PDF writer for reports (pure function of a ``ResolvedReport``).

- PDF 1.4, A4 portrait, the standard fonts Helvetica and Helvetica-Bold with ``/WinAnsiEncoding`` (no embedding).
- Text is encoded per character to Windows-1252 (WinAnsi). Control characters and characters outside WinAnsi are
  replaced with ``?``; the number replaced is stated in a rendering note at the end of the document.
- Content streams are uncompressed and pure ASCII: bytes of 128 and above are written as octal escapes, and
  ``\\``, ``(`` and ``)`` are backslash-escaped.
- Line wrapping uses the Helvetica AFM widths for ASCII; other characters use a conservative (wide) width, so
  lines never overflow. Tables wrap cell text, repeat their header row after a page break and cap very tall
  cells. Every page has a footer with "Page i of N".
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.engines.reporting.blocks import Block, BulletList, Heading, Paragraph, Table, report_blocks
from app.models.reports import ResolvedReport

PAGE_W, PAGE_H = 595, 842
MARGIN_L, MARGIN_R, MARGIN_T, MARGIN_B = 50, 50, 56, 60
CONTENT_W = PAGE_W - MARGIN_L - MARGIN_R
FOOTER_Y = 30

BODY_SIZE, BODY_LEAD = 10.0, 13.0
CELL_SIZE, CELL_LEAD, CELL_PAD = 8.5, 11.0, 3.0
HEADING = {1: (18.0, 0.0, 8.0), 2: (14.0, 14.0, 6.0), 3: (11.5, 9.0, 4.0)}  # size, space before, space after

# Helvetica / Helvetica-Bold advance widths (1/1000 em) for character codes 32..126 (Adobe AFM).
_HELV = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556,
         556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667,
         556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556,
         556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722,
         500, 500, 500, 334, 260, 334, 584]
_HELV_BOLD = [278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556,
              556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278,
              556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584,
              556, 333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556,
              333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584]
_WIDE = {False: 722, True: 778}  # conservative width for codes outside 32..126


def encode_winansi(text: str) -> tuple[bytes, int]:
    """Encode to WinAnsi (cp1252) one character at a time; returns the bytes and how many were replaced by '?'."""
    out = bytearray()
    replaced = 0
    for ch in text:
        if ch == "\t":
            out += b" "
            continue
        code = ord(ch)
        if code < 32 or code == 127:
            out += b"?"
            replaced += 1
            continue
        try:
            out += ch.encode("cp1252")
        except UnicodeEncodeError:
            out += b"?"
            replaced += 1
    return bytes(out), replaced


def pdf_string(data: bytes) -> str:
    """A PDF literal string body (without the parentheses), ASCII only."""
    parts = []
    for b in data:
        if b in (0x5C, 0x28, 0x29):
            parts.append("\\" + chr(b))
        elif b < 32 or b >= 127:
            parts.append(f"\\{b:03o}")
        else:
            parts.append(chr(b))
    return "".join(parts)


def text_width(data: bytes, bold: bool, size: float) -> float:
    table = _HELV_BOLD if bold else _HELV
    total = 0
    for b in data:
        total += table[b - 32] if 32 <= b <= 126 else _WIDE[bold]
    return total * size / 1000.0


def wrap(data: bytes, bold: bool, size: float, max_width: float) -> list[bytes]:
    """Greedy word wrap of one line of encoded text; words wider than the line are broken by character."""
    if max_width <= 0:
        return [data]
    lines: list[bytes] = []
    current = b""
    for word in data.split(b" "):
        candidate = word if not current else current + b" " + word
        if text_width(candidate, bold, size) <= max_width:
            current = candidate
            continue
        if current:
            lines.append(current)
            current = b""
        if text_width(word, bold, size) > max_width:
            # Break by character with a running width (linear in the word length).
            start, run = 0, 0.0
            for i in range(len(word)):
                w = text_width(word[i:i + 1], bold, size)
                if run + w > max_width and i > start:
                    lines.append(word[start:i])
                    start, run = i, 0.0
                run += w
            word = word[start:]
        current = word
    lines.append(current)
    return lines


@dataclass
class _Layout:
    pages: list[list[str]] = field(default_factory=list)
    y: float = 0.0

    def __post_init__(self) -> None:
        self.new_page()

    @property
    def ops(self) -> list[str]:
        return self.pages[-1]

    def new_page(self) -> None:
        self.pages.append([])
        self.y = PAGE_H - MARGIN_T

    def ensure(self, height: float) -> None:
        if self.y - height < MARGIN_B and self.y < PAGE_H - MARGIN_T:
            self.new_page()

    def text(self, x: float, y: float, data: bytes, bold: bool, size: float, color: str | None = None) -> None:
        font = "F2" if bold else "F1"
        prefix = f"{color} " if color else ""
        suffix = " 0 g" if color else ""
        self.ops.append(f"BT {prefix}/{font} {size:g} Tf {x:.2f} {y:.2f} Td ({pdf_string(data)}) Tj{suffix} ET")


class _Pdf:
    def __init__(self) -> None:
        self.layout = _Layout()

    # ------------------------------------------------------------ blocks
    def heading(self, b: Heading, text: bytes) -> None:
        size, before, after = HEADING.get(b.level, HEADING[3])
        lines = wrap(text, True, size, CONTENT_W)
        lead = size * 1.25
        if self.layout.y < PAGE_H - MARGIN_T:
            self.layout.y -= before
        # Keep the heading with at least three lines of what follows.
        self.layout.ensure(lead * len(lines) + after + 3 * BODY_LEAD)
        for line in lines:
            self.layout.ensure(lead)
            self.layout.y -= size
            self.layout.text(MARGIN_L, self.layout.y, line, True, size)
            self.layout.y -= lead - size
        if b.level <= 2:
            self.layout.ops.append(f"0.75 G 0.6 w {MARGIN_L} {self.layout.y - 2:.2f} m {PAGE_W - MARGIN_R} "
                                   f"{self.layout.y - 2:.2f} l S 0 G")
        self.layout.y -= after

    def paragraph(self, tone: str, text: bytes, user: bool) -> None:
        bold = tone == "missing"
        color = {"meta": "0.35 g", "note": "0.35 g", "missing": "0.65 0 0 rg", "warning": "0.45 0.3 0 rg"}.get(tone)
        indent = 10 if tone in ("missing", "warning") else 0
        width = CONTENT_W - indent
        lines: list[bytes] = []
        for raw in text.split(b"\n") if user else [text.replace(b"\n", b" ")]:
            lines.extend(wrap(raw, bold, BODY_SIZE, width))
        for line in lines:
            self.layout.ensure(BODY_LEAD)
            self.layout.y -= BODY_LEAD
            if indent:
                bar = "0.8 0 0 RG" if tone == "missing" else "0.83 0.65 0.17 RG"
                self.layout.ops.append(f"{bar} 2 w {MARGIN_L + 2} {self.layout.y - 3:.2f} m {MARGIN_L + 2} "
                                       f"{self.layout.y + BODY_LEAD - 3:.2f} l S 0 G 1 w")
            self.layout.text(MARGIN_L + indent, self.layout.y, line, bold, BODY_SIZE, color)
        self.layout.y -= 5

    def bullets(self, items: list[bytes]) -> None:
        bullet = b"\x95"
        for item in items:
            lines = wrap(item.replace(b"\n", b" "), False, BODY_SIZE, CONTENT_W - 14)
            for i, line in enumerate(lines):
                self.layout.ensure(BODY_LEAD)
                self.layout.y -= BODY_LEAD
                if i == 0:
                    self.layout.text(MARGIN_L + 3, self.layout.y, bullet, False, BODY_SIZE)
                self.layout.text(MARGIN_L + 14, self.layout.y, line, False, BODY_SIZE)
            self.layout.y -= 2
        self.layout.y -= 4

    def table(self, header: list[bytes] | None, rows: list[list[bytes]], widths: list[float] | None) -> None:
        if header:
            ncol = len(header)
        else:
            ncol = max((len(r) for r in rows), default=1)
        if widths and len(widths) == ncol:
            rel = widths
        else:
            rel = []
            for c in range(ncol):
                cells = ([header[c]] if header else []) + [r[c] for r in rows if c < len(r)]
                natural = max((text_width(x, False, CELL_SIZE) for x in cells), default=20.0)
                rel.append(min(max(natural, 40.0), 260.0))
        total = sum(rel) or 1.0
        col_w = [CONTENT_W * w / total for w in rel]
        max_lines = int((PAGE_H - MARGIN_T - MARGIN_B - 3 * CELL_LEAD) // CELL_LEAD) // 2

        def cell_lines(data: bytes, bold: bool, w: float) -> list[bytes]:
            out: list[bytes] = []
            for raw in data.split(b"\n"):
                out.extend(wrap(raw, bold, CELL_SIZE, w - 2 * CELL_PAD))
            if len(out) > max_lines:
                out = out[:max_lines - 1] + [b"... (cell text truncated in PDF)"]
            return out

        def draw_row(cells: list[bytes], is_header: bool) -> None:
            cells = cells + [b""] * (ncol - len(cells))
            wrapped = [cell_lines(c, is_header or (header is None and i == 0), col_w[i]) for i, c in enumerate(cells)]
            height = max(len(w) for w in wrapped) * CELL_LEAD + 2 * CELL_PAD
            if self.layout.y - height < MARGIN_B:
                self.layout.new_page()
                if header and not is_header:
                    draw_row(header, True)
            top = self.layout.y
            x = float(MARGIN_L)
            if is_header:
                self.layout.ops.append(f"0.93 g {MARGIN_L} {top - height:.2f} {CONTENT_W} {height:.2f} re f 0 g")
            for i, lines in enumerate(wrapped):
                self.layout.ops.append(f"0.6 G 0.5 w {x:.2f} {top - height:.2f} {col_w[i]:.2f} {height:.2f} re S 0 G")
                y = top - CELL_PAD - CELL_SIZE
                bold = is_header or (header is None and i == 0)
                for line in lines:
                    self.layout.text(x + CELL_PAD, y, line, bold, CELL_SIZE)
                    y -= CELL_LEAD
                x += col_w[i]
            self.layout.y = top - height

        self.layout.ensure(2 * (CELL_LEAD + 2 * CELL_PAD))
        if header:
            draw_row(header, True)
        for r in rows:
            draw_row(r, False)
        self.layout.y -= 8

    # ------------------------------------------------------------ assembly
    def finish(self, title: bytes, footer: bytes, created: str) -> bytes:
        pages = self.layout.pages
        n = len(pages)
        for i, ops in enumerate(pages, start=1):
            label = f"Page {i} of {n}".encode("ascii")
            short = footer if text_width(footer, False, 8) < CONTENT_W - 80 else wrap(footer, False, 8, CONTENT_W - 90)[0]
            ops.append(f"0.6 G 0.5 w {MARGIN_L} {FOOTER_Y + 12} m {PAGE_W - MARGIN_R} {FOOTER_Y + 12} l S 0 G")
            ops.append(f"BT 0.4 g /F1 8 Tf {MARGIN_L} {FOOTER_Y} Td ({pdf_string(short)}) Tj 0 g ET")
            ops.append(f"BT 0.4 g /F1 8 Tf {PAGE_W - MARGIN_R - text_width(label, False, 8):.2f} {FOOTER_Y} Td "
                       f"({pdf_string(label)}) Tj 0 g ET")
        objects: list[bytes] = []
        first_page = 6
        kids = " ".join(f"{first_page + 2 * i} 0 R" for i in range(n))
        objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
        objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode("ascii"))
        objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        objects.append(f"<< /Title ({pdf_string(title)}) /Producer (WorkForge Report Studio) "
                       f"/CreationDate (D:{created}Z) >>".encode("ascii"))
        for i, ops in enumerate(pages):
            content_id = first_page + 2 * i + 1
            objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] /Resources << /Font "
                           f"<< /F1 3 0 R /F2 4 0 R >> >> /Contents {content_id} 0 R >>".encode("ascii"))
            stream = ("\n".join(ops) + "\n").encode("ascii")
            objects.append(b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream
                           + b"endstream")
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for num, body in enumerate(objects, start=1):
            offsets.append(len(out))
            out += f"{num} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
        xref_at = len(out)
        out += f"xref\n0 {len(objects) + 1}\n".encode("ascii")
        out += b"0000000000 65535 f \n"
        for off in offsets:
            out += f"{off:010d} 00000 n \n".encode("ascii")
        out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info 5 0 R >>\nstartxref\n{xref_at}\n%%EOF\n"
                .encode("ascii"))
        return bytes(out)


def render_pdf_with_notes(report: ResolvedReport) -> tuple[bytes, list[str]]:
    blocks = report_blocks(report)
    replaced = 0

    def enc(text: str) -> bytes:
        nonlocal replaced
        data, n = encode_winansi(text)
        replaced += n
        return data

    # Encode everything first, so the rendering note can state the exact count.
    encoded: list[tuple[Block, object]] = []
    for b in blocks:
        if isinstance(b, Heading):
            encoded.append((b, enc(b.text)))
        elif isinstance(b, Paragraph):
            encoded.append((b, enc(b.text)))
        elif isinstance(b, BulletList):
            encoded.append((b, [enc(i) for i in b.items]))
        elif isinstance(b, Table):
            encoded.append((b, ([enc(h) for h in b.header] if b.header else None,
                                [[enc(c) for c in r] for r in b.rows])))
    title = enc(report.report.title)
    notes: list[str] = []
    if replaced:
        notes.append(f"{replaced} character(s) outside the PDF's WinAnsi character set (or control characters) were "
                     "replaced with '?'. The HTML, DOCX, Markdown and JSON formats contain the original text.")
    pdf = _Pdf()
    for b, data in encoded:
        if isinstance(b, Heading):
            pdf.heading(b, data)  # type: ignore[arg-type]
        elif isinstance(b, Paragraph):
            pdf.paragraph(b.tone, data, b.user_text)  # type: ignore[arg-type]
        elif isinstance(b, BulletList):
            pdf.bullets(data)  # type: ignore[arg-type]
        elif isinstance(b, Table):
            header, rows = data  # type: ignore[misc]
            pdf.table(header, rows, b.widths)
    if notes:
        pdf.heading(Heading(2, "Rendering notes"), b"Rendering notes")
        for n in notes:
            pdf.paragraph("warning", encode_winansi(n)[0], False)
    footer = title + b" | " + report.report.id.encode("ascii")
    created = report.generated_at.strftime("%Y%m%d%H%M%S")
    return pdf.finish(title, footer, created), notes


def render_pdf(report: ResolvedReport) -> bytes:
    return render_pdf_with_notes(report)[0]

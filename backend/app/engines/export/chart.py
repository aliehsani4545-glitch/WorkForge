"""One chart specification, three outputs: SVG (vector), PDF drawing operators (vector) and PNG (raster, stdlib only).

A chart is laid out once into primitives (rectangles, lines, text) by :func:`layout`, using a text-measuring function
of the target, then drawn by a small backend. Horizontal bars carry long category labels (sheet names) readably;
a count matrix (sheet x sheet) stays readable for many sheets because columns are numbered and the numbers are
explained in a key under the chart. Charts are illustrations: every value shown is also in a table of the export.
"""

from __future__ import annotations

import math
import struct
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from xml.sax.saxutils import escape

from app.engines.export.document import ChartBlock
from app.engines.export.font5x7 import ADVANCE, HEIGHT, glyph

PALETTE = ["#2563eb", "#d97706", "#059669", "#7c3aed", "#dc2626"]
MAX_CATEGORIES = 40
Measure = Callable[[str, float, bool], float]


@dataclass
class Rect:
    x: float
    y: float
    w: float
    h: float
    fill: str
    stroke: str | None = None


@dataclass
class Line:
    x1: float
    y1: float
    x2: float
    y2: float
    stroke: str
    width: float = 1.0


@dataclass
class Text:
    x: float
    y: float          # baseline
    text: str
    size: float
    anchor: str = "start"   # start | middle | end
    color: str = "#111827"
    bold: bool = False


Prim = Rect | Line | Text


def fmt(v: float | None) -> str:
    if v is None:
        return "missing"
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return repr(v)
    if float(v).is_integer() and abs(v) < 1e15:
        return f"{int(v):,}"
    return f"{v:,.6g}"


def _fit(text: str, size: float, bold: bool, max_w: float, measure: Measure) -> str:
    if measure(text, size, bold) <= max_w:
        return text
    while text and measure(text + "...", size, bold) > max_w:
        text = text[:-1]
    return text + "..."


def layout(spec: ChartBlock, measure: Measure, width: float = 760.0) -> tuple[list[Prim], float, float]:
    """Primitives in a top-left coordinate system (y grows downwards), plus (width, height)."""
    prims: list[Prim] = []
    title_size, label_size, small = 13.0, 9.0, 8.0
    y = 18.0
    prims.append(Text(0, y, spec.title, title_size, bold=True))
    y += 10
    if spec.chart == "matrix":
        return _matrix(spec, measure, width, prims, y + 6, label_size, small)
    cats = spec.categories[:MAX_CATEGORIES]
    series = [(name, vals[:MAX_CATEGORIES]) for name, vals in spec.series]
    if len(series) > 1:
        x = 0.0
        y += 14
        for i, (name, _v) in enumerate(series):
            prims.append(Rect(x, y - 8, 9, 9, PALETTE[i % len(PALETTE)]))
            prims.append(Text(x + 13, y, name, small))
            x += 13 + measure(name, small, False) + 18
    y += 10
    label_w = min(260.0, max([measure(c, label_size, False) for c in cats] + [40.0]) + 8)
    plot_x, plot_w = label_w, width - label_w - 70
    vals = [v for _n, vs in series for v in vs if v is not None and not (isinstance(v, float) and math.isnan(v))]
    vmax = max([0.0] + [float(v) for v in vals])
    vmin = min([0.0] + [float(v) for v in vals])
    span = (vmax - vmin) or 1.0
    bar_h = 14.0 if len(series) == 1 else 9.0
    group_h = bar_h * len(series) + 6
    top = y + 4
    zero_x = plot_x + (0 - vmin) / span * plot_w
    for i, cat in enumerate(cats):
        gy = top + i * group_h
        prims.append(Text(label_w - 6, gy + group_h / 2 + 3, _fit(cat, label_size, False, label_w - 8, measure),
                          label_size, anchor="end"))
        for si, (_name, vs) in enumerate(series):
            v = vs[i] if i < len(vs) else None
            by = gy + si * bar_h + 2
            if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
                prims.append(Text(zero_x + 4, by + bar_h - 3, "missing", small, color="#b91c1c"))
                continue
            x1 = plot_x + (float(v) - vmin) / span * plot_w
            left, w = (zero_x, x1 - zero_x) if x1 >= zero_x else (x1, zero_x - x1)
            prims.append(Rect(left, by, max(w, 0.8), bar_h - 2, PALETTE[si % len(PALETTE)]))
            prims.append(Text(max(x1, zero_x) + 4, by + bar_h - 4, fmt(v), small, color="#374151"))
    bottom = top + len(cats) * group_h
    prims.append(Line(zero_x, top - 2, zero_x, bottom, "#6b7280", 0.8))
    prims.append(Line(plot_x, bottom, plot_x + plot_w, bottom, "#9ca3af", 0.6))
    for k in range(5):
        tv = vmin + span * k / 4
        tx = plot_x + plot_w * k / 4
        prims.append(Line(tx, bottom, tx, bottom + 3, "#9ca3af", 0.6))
        prims.append(Text(tx, bottom + 13, fmt(tv), small, anchor="middle", color="#4b5563"))
    y = bottom + 26
    axis = spec.value_label + (f" ({spec.unit})" if spec.unit else "")
    if axis:
        prims.append(Text(plot_x + plot_w / 2, y, axis, small, anchor="middle", color="#374151"))
        y += 12
    if len(spec.categories) > MAX_CATEGORIES:
        prims.append(Text(0, y + 4, f"Showing the first {MAX_CATEGORIES} of {len(spec.categories)} categories; all "
                                    "values are in the table.", small, color="#92400e"))
        y += 14
    if spec.note:
        prims.append(Text(0, y + 4, _fit(spec.note, small, False, width, measure), small, color="#4b5563"))
        y += 14
    return prims, width, y + 6


def _matrix(spec: ChartBlock, measure: Measure, width: float, prims: list[Prim], y: float, label_size: float,
            small: float) -> tuple[list[Prim], float, float]:
    rows, cols = spec.row_labels[:MAX_CATEGORIES], spec.col_labels[:MAX_CATEGORIES]
    vals = [v for r in spec.matrix for v in r if v is not None]
    vmax = max([1.0] + [float(v) for v in vals])
    label_w = min(200.0, max([measure(f"{i + 1} {r}", label_size, False) for i, r in enumerate(rows)] + [40.0]) + 8)
    cell = max(12.0, min(30.0, (width - label_w) / max(1, len(cols))))
    num_size = min(8.0, cell * 0.42)
    prims.append(Text(label_w + len(cols) * cell / 2, y + 2, spec.value_label or "", small, anchor="middle",
                      color="#374151"))
    y += 12
    for j in range(len(cols)):
        prims.append(Text(label_w + j * cell + cell / 2, y + 2, str(j + 1), num_size, anchor="middle",
                          color="#374151"))
    y += 6
    for i, r in enumerate(rows):
        ry = y + i * cell
        prims.append(Text(label_w - 4, ry + cell / 2 + 3, _fit(f"{i + 1} {r}", label_size, False, label_w - 6,
                                                                measure), label_size, anchor="end"))
        for j in range(len(cols)):
            v = spec.matrix[i][j] if i < len(spec.matrix) and j < len(spec.matrix[i]) else None
            t = 0.0 if not v else math.sqrt(float(v) / vmax)
            shade = _mix("#ffffff", "#1d4ed8", t)
            prims.append(Rect(label_w + j * cell, ry, cell, cell, shade, "#e5e7eb"))
            if v:
                prims.append(Text(label_w + j * cell + cell / 2, ry + cell / 2 + num_size / 3, fmt(v), num_size,
                                  anchor="middle", color="#ffffff" if t > 0.55 else "#111827"))
    y += len(rows) * cell + 14
    key = "Columns: " + "; ".join(f"{j + 1} = {c}" for j, c in enumerate(cols))
    words, line = key.split(" "), ""
    for w in words:
        cand = (line + " " + w).strip()
        if measure(cand, small, False) > width and line:
            prims.append(Text(0, y, line, small, color="#374151"))
            y += 11
            line = w
        else:
            line = cand
    if line:
        prims.append(Text(0, y, line, small, color="#374151"))
        y += 11
    if spec.note:
        prims.append(Text(0, y + 3, _fit(spec.note, small, False, width, measure), small, color="#4b5563"))
        y += 14
    return prims, width, y + 6


def _rgb(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def _mix(a: str, b: str, t: float) -> str:
    ra, rb = _rgb(a), _rgb(b)
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(ra, rb))


# ---------------------------------------------------------------- SVG
def svg_measure(text: str, size: float, bold: bool) -> float:
    from app.engines.reporting.render_pdf import encode_winansi, text_width
    return text_width(encode_winansi(text)[0], bold, size)


def to_svg(spec: ChartBlock) -> str:
    prims, w, h = layout(spec, svg_measure)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{h:.0f}" viewBox="0 0 {w:.0f} {h:.0f}" '
           f'font-family="Helvetica, Arial, sans-serif" role="img" aria-label="{escape(spec.title, {chr(34): "&quot;"})}">',
           f'<rect x="0" y="0" width="{w:.0f}" height="{h:.0f}" fill="#ffffff"/>']
    for p in prims:
        if isinstance(p, Rect):
            stroke = f' stroke="{p.stroke}" stroke-width="0.5"' if p.stroke else ""
            out.append(f'<rect x="{p.x:.1f}" y="{p.y:.1f}" width="{p.w:.1f}" height="{p.h:.1f}" fill="{p.fill}"{stroke}/>')
        elif isinstance(p, Line):
            out.append(f'<line x1="{p.x1:.1f}" y1="{p.y1:.1f}" x2="{p.x2:.1f}" y2="{p.y2:.1f}" stroke="{p.stroke}" '
                       f'stroke-width="{p.width}"/>')
        else:
            weight = ' font-weight="bold"' if p.bold else ""
            out.append(f'<text x="{p.x:.1f}" y="{p.y:.1f}" font-size="{p.size:g}" text-anchor="{p.anchor}" '
                       f'fill="{p.color}"{weight}>{escape(p.text)}</text>')
    out.append("</svg>")
    return "\n".join(out)


# ---------------------------------------------------------------- PDF
def pdf_ops(spec: ChartBlock, x0: float, y_top: float, width: float, encode: Callable[[str], bytes]
            ) -> tuple[list[str], float]:
    """PDF operators drawing the chart with its top-left corner at (x0, y_top) in PDF coordinates (y up)."""
    from app.engines.reporting.render_pdf import pdf_string, text_width
    prims, _w, h = layout(spec, svg_measure, width)
    ops: list[str] = []

    def col(c: str) -> str:
        r, g, b = _rgb(c)
        return f"{r / 255:.3f} {g / 255:.3f} {b / 255:.3f}"

    for p in prims:
        if isinstance(p, Rect):
            ops.append(f"{col(p.fill)} rg {x0 + p.x:.2f} {y_top - p.y - p.h:.2f} {p.w:.2f} {p.h:.2f} re f")
            if p.stroke:
                ops.append(f"{col(p.stroke)} RG 0.4 w {x0 + p.x:.2f} {y_top - p.y - p.h:.2f} {p.w:.2f} {p.h:.2f} re S")
        elif isinstance(p, Line):
            ops.append(f"{col(p.stroke)} RG {p.width} w {x0 + p.x1:.2f} {y_top - p.y1:.2f} m {x0 + p.x2:.2f} "
                       f"{y_top - p.y2:.2f} l S")
        else:
            data = encode(p.text)
            tw = text_width(data, p.bold, p.size)
            x = x0 + p.x - (tw if p.anchor == "end" else tw / 2 if p.anchor == "middle" else 0)
            font = "F2" if p.bold else "F1"
            ops.append(f"BT {col(p.color)} rg /{font} {p.size:g} Tf {x:.2f} {y_top - p.y:.2f} Td ({pdf_string(data)}) "
                       f"Tj ET")
    ops.append("0 g 0 G 1 w")
    return ops, h


# ---------------------------------------------------------------- PNG (stdlib)
class _Raster:
    def __init__(self, w: int, h: int) -> None:
        self.w, self.h = w, h
        self.px = bytearray(b"\xff" * (w * h * 3))
        self.unknown_glyphs = 0

    def rect(self, x: float, y: float, w: float, h: float, color: str) -> None:
        r, g, b = _rgb(color)
        x1, y1 = max(0, int(round(x))), max(0, int(round(y)))
        x2, y2 = min(self.w, int(round(x + w))), min(self.h, int(round(y + h)))
        row = bytes((r, g, b)) * max(0, x2 - x1)
        for yy in range(y1, y2):
            o = (yy * self.w + x1) * 3
            self.px[o:o + len(row)] = row

    def line(self, x1: float, y1: float, x2: float, y2: float, color: str, width: float) -> None:
        t = max(1, int(round(width)))
        if abs(x1 - x2) < 0.5:
            self.rect(x1 - t / 2, min(y1, y2), t, abs(y2 - y1) + 1, color)
        elif abs(y1 - y2) < 0.5:
            self.rect(min(x1, x2), y1 - t / 2, abs(x2 - x1) + 1, t, color)
        else:
            n = int(max(abs(x2 - x1), abs(y2 - y1))) + 1
            for k in range(n + 1):
                self.rect(x1 + (x2 - x1) * k / n, y1 + (y2 - y1) * k / n, t, t, color)

    def text(self, x: float, y: float, s: str, scale: int, color: str, anchor: str, bold: bool) -> None:
        w = len(s) * ADVANCE * scale
        x = x - (w if anchor == "end" else w / 2 if anchor == "middle" else 0)
        top = y - HEIGHT * scale
        for i, ch in enumerate(s):
            rows, known = glyph(ch)
            if not known:
                self.unknown_glyphs += 1
            gx = x + i * ADVANCE * scale
            for ry, bits in enumerate(rows):
                for rx, bit in enumerate(bits):
                    if bit == "#":
                        self.rect(gx + rx * scale, top + ry * scale, scale + (1 if bold else 0), scale, color)

    def png(self) -> bytes:
        raw = bytearray()
        stride = self.w * 3
        for yy in range(self.h):
            raw.append(0)
            raw += self.px[yy * stride:(yy + 1) * stride]

        def chunk(tag: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def _png_scale(size: float) -> int:
    """Raster pixels per font pixel: 2 for labels (10x14 px glyphs), 3 for titles."""
    return 3 if size >= 12 else 2


def png_measure(text: str, size: float, bold: bool) -> float:
    return len(text) * ADVANCE * _png_scale(size) * PNG_UNIT_INV


PNG_ZOOM = 2            # raster pixels per layout unit
PNG_UNIT_INV = 1 / PNG_ZOOM


def to_png(spec: ChartBlock) -> tuple[bytes, int]:
    """(PNG bytes, number of characters drawn as a box because the bitmap font has no glyph for them)."""
    prims, w, h = layout(spec, png_measure, 760.0)
    z = PNG_ZOOM
    r = _Raster(int(w * z) + 2, int(h * z) + 2)
    for p in prims:
        if isinstance(p, Rect):
            r.rect(p.x * z, p.y * z, p.w * z, p.h * z, p.fill)
            if p.stroke:
                for (a, b, c, d) in ((p.x, p.y, p.x + p.w, p.y), (p.x, p.y + p.h, p.x + p.w, p.y + p.h),
                                     (p.x, p.y, p.x, p.y + p.h), (p.x + p.w, p.y, p.x + p.w, p.y + p.h)):
                    r.line(a * z, b * z, c * z, d * z, p.stroke, 1)
        elif isinstance(p, Line):
            r.line(p.x1 * z, p.y1 * z, p.x2 * z, p.y2 * z, p.stroke, max(1.0, p.width * z * 0.6))
        else:
            r.text(p.x * z, p.y * z, p.text, _png_scale(p.size), p.color, p.anchor, p.bold)
    return r.png(), r.unknown_glyphs

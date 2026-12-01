"""Best-effort PDF text extraction with the standard library only (no PDF library is installed).

What it does
------------
* Finds the objects of the file (including compressed object streams), the page tree (``/Catalog`` ->
  ``/Pages`` -> ``/Kids``) and each page's content streams.
* Decompresses ``/FlateDecode`` streams with a hard size cap per stream and in total. Streams with any other
  filter are skipped.
* Reads the text-showing operators (``Tj``, ``TJ``, ``'``, ``"``) of each page and decodes strings through the
  font's ``/ToUnicode`` CMap when there is one, otherwise as Windows-1252 (an approximation of the standard
  encodings for simple fonts).

What it does not do (reported as diagnostics, never hidden)
-----------------------------------------------------------
* No OCR: a scanned PDF has no text (``extraction = none``).
* Encrypted PDFs: page count only, no text.
* Text inside form XObjects, annotations and form fields is not read; reading order follows the content
  stream, not the visual layout; custom font encodings without ``/ToUnicode`` may decode wrongly.

Nothing in the PDF is executed (JavaScript, actions and embedded files are never read).
"""

from __future__ import annotations

import re
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field

from app.core.errors import ValidationFailed
from app.models.files import DiagnosticLevel

MAX_STREAM_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BYTES = 256 * 1024 * 1024
MAX_OBJECTS = 500_000
MAX_PAGES = 20_000
MAX_TREE_DEPTH = 64

_OBJ_RE = re.compile(rb"(\d{1,10})\s+(\d{1,5})\s+obj\b")
_WS = b" \t\r\n\x00\x0c"
_DELIM = b"()<>[]{}/%"


@dataclass
class PdfText:
    page_count: int
    pages_text: list[str]
    diagnostics: list[tuple[DiagnosticLevel, str, str]] = field(default_factory=list)


@dataclass
class _Obj:
    head: bytes
    stream: bytes | None = None


def _ref(d: bytes, key: bytes) -> int | None:
    m = re.search(rb"/" + key + rb"\s+(\d+)\s+\d+\s+R", d)
    return int(m.group(1)) if m else None


def _refs(d: bytes, key: bytes) -> list[int]:
    m = re.search(rb"/" + key + rb"\s*\[([^\]]*)\]", d)
    if m:
        return [int(x) for x in re.findall(rb"(\d+)\s+\d+\s+R", m.group(1))]
    r = _ref(d, key)
    return [r] if r is not None else []


def _int(d: bytes, key: bytes) -> int | None:
    m = re.search(rb"/" + key + rb"\s+(\d+)(?!\s+\d+\s+R)", d)
    return int(m.group(1)) if m else None


def _is_type(d: bytes, name: bytes) -> bool:
    return re.search(rb"/Type\s*/" + name + rb"(?![A-Za-z0-9])", d) is not None


class _Budget:
    def __init__(self) -> None:
        self.used = 0
        self.truncated = False
        self.skipped_filters: set[str] = set()


def _decode_stream(obj: _Obj, budget: _Budget) -> bytes | None:
    if obj.stream is None:
        return None
    m = re.search(rb"/Filter\s*(\[[^\]]*\]|/\w+)", obj.head)
    names = [f.decode("latin-1") for f in re.findall(rb"/(\w+)", m.group(1))] if m else []
    if not names:
        data = obj.stream
    elif names in (["FlateDecode"], ["Fl"]):
        if re.search(rb"/Predictor\s+(1[0-9]|[2-9])", obj.head):
            budget.skipped_filters.add("FlateDecode with predictor")
            return None
        room = min(MAX_STREAM_BYTES, MAX_TOTAL_BYTES - budget.used)
        if room <= 0:
            budget.truncated = True
            return None
        d = zlib.decompressobj()
        try:
            data = d.decompress(obj.stream, room)
        except zlib.error:
            try:  # some writers omit the zlib header
                data = zlib.decompressobj(-15).decompress(obj.stream, room)
            except zlib.error:
                return None
        if d.unconsumed_tail:
            budget.truncated = True
    else:
        budget.skipped_filters.update(names)
        return None
    budget.used += len(data)
    return data


def _parse_objects(raw: bytes, cancel_check: Callable[[], None] | None) -> dict[int, _Obj]:
    objs: dict[int, _Obj] = {}
    pos = 0
    while True:
        m = _OBJ_RE.search(raw, pos)
        if not m:
            break
        if len(objs) >= MAX_OBJECTS:
            raise ValidationFailed("PDF has too many objects to inspect", code="file_too_large")
        if cancel_check is not None and len(objs) % 5000 == 0:
            cancel_check()
        num, start = int(m.group(1)), m.end()
        s_idx = raw.find(b"stream", start)
        e_idx = raw.find(b"endobj", start)
        if e_idx < 0:
            e_idx = len(raw)
        if 0 <= s_idx < e_idx and raw[s_idx - 3:s_idx] != b"end":
            data_start = s_idx + 6
            if raw[data_start:data_start + 2] == b"\r\n":
                data_start += 2
            elif raw[data_start:data_start + 1] in (b"\n", b"\r"):
                data_start += 1
            head = raw[start:s_idx]
            length = _int(head, b"Length")
            end = data_start + length if length is not None and raw[data_start + length:data_start + length + 12] \
                .lstrip(_WS).startswith(b"endstream") else raw.find(b"endstream", data_start)
            if end < 0:
                end = len(raw)
            objs[num] = _Obj(head, raw[data_start:end].rstrip(b"\r\n") if length is None else raw[data_start:end])
            e2 = raw.find(b"endobj", end)
            pos = e2 + 6 if e2 >= 0 else len(raw)
        else:
            objs[num] = _Obj(raw[start:e_idx])
            pos = e_idx + 6
    return objs


def _expand_object_streams(objs: dict[int, _Obj], budget: _Budget) -> None:
    for obj in [o for o in objs.values() if _is_type(o.head, b"ObjStm")]:
        data = _decode_stream(obj, budget)
        n, first = _int(obj.head, b"N"), _int(obj.head, b"First")
        if data is None or n is None or first is None:
            continue
        nums = [int(x) for x in data[:first].split()]
        pairs = list(zip(nums[0::2], nums[1::2], strict=False))[:n]
        for i, (num, off) in enumerate(pairs):
            end = first + pairs[i + 1][1] if i + 1 < len(pairs) else len(data)
            if num not in objs and len(objs) < MAX_OBJECTS:
                objs[num] = _Obj(data[first + off:end])


def _page_ids(objs: dict[int, _Obj]) -> list[int]:
    catalog = next((o for o in objs.values() if _is_type(o.head, b"Catalog")), None)
    root = _ref(catalog.head, b"Pages") if catalog else None
    pages: list[int] = []
    seen: set[int] = set()

    def walk(num: int, depth: int) -> None:
        if num in seen or depth > MAX_TREE_DEPTH or len(pages) >= MAX_PAGES or num not in objs:
            return
        seen.add(num)
        head = objs[num].head
        if _is_type(head, b"Pages"):
            for kid in _refs(head, b"Kids"):
                walk(kid, depth + 1)
        elif _is_type(head, b"Page"):
            pages.append(num)

    if root is not None:
        walk(root, 0)
    if not pages:  # damaged page tree: fall back to every page object in object order
        pages = sorted(n for n, o in objs.items() if _is_type(o.head, b"Page"))[:MAX_PAGES]
    return pages


# ---------------------------------------------------------------- fonts / CMaps
@dataclass
class _Font:
    width: int = 1
    cmap: dict[int, str] | None = None


def _hex(b: bytes) -> bytes:
    h = re.sub(rb"[^0-9A-Fa-f]", b"", b)
    if len(h) % 2:
        h += b"0"
    return bytes.fromhex(h.decode("ascii"))


def _utf16(b: bytes) -> str:
    try:
        return b.decode("utf-16-be")
    except UnicodeDecodeError:
        return ""


def _parse_cmap(data: bytes) -> tuple[dict[int, str], int]:
    cmap: dict[int, str] = {}
    width = 0
    for block in re.findall(rb"begincodespacerange(.*?)endcodespacerange", data, re.S):
        for lo in re.findall(rb"<([0-9A-Fa-f\s]+)>", block)[:1]:
            width = max(width, len(_hex(lo)))
    for block in re.findall(rb"beginbfchar(.*?)endbfchar", data, re.S):
        for src, dst in re.findall(rb"<([0-9A-Fa-f\s]*)>\s*<([0-9A-Fa-f\s]*)>", block):
            s = _hex(src)
            width = width or len(s)
            cmap[int.from_bytes(s, "big")] = _utf16(_hex(dst))
    for block in re.findall(rb"beginbfrange(.*?)endbfrange", data, re.S):
        for lo, hi, rest in re.findall(rb"<([0-9A-Fa-f\s]*)>\s*<([0-9A-Fa-f\s]*)>\s*(\[[^\]]*\]|<[0-9A-Fa-f\s]*>)",
                                        block):
            a, b = int.from_bytes(_hex(lo), "big"), int.from_bytes(_hex(hi), "big")
            width = width or len(_hex(lo))
            if b < a or b - a > 65535:
                continue
            if rest.startswith(b"["):
                for i, d in enumerate(re.findall(rb"<([0-9A-Fa-f\s]*)>", rest)[:b - a + 1]):
                    cmap[a + i] = _utf16(_hex(d))
            else:
                base = _hex(rest[1:-1])
                start = int.from_bytes(base, "big")
                for i in range(b - a + 1):
                    cmap[a + i] = _utf16((start + i).to_bytes(max(len(base), 2), "big"))
    return cmap, width or 1


def _resources(objs: dict[int, _Obj], page: int) -> bytes:
    num: int | None = page
    for _ in range(MAX_TREE_DEPTH):
        if num is None or num not in objs:
            return b""
        head = objs[num].head
        ref = _ref(head, b"Resources")
        if ref is not None:
            return objs[ref].head if ref in objs else b""
        i = head.find(b"/Resources")
        if i >= 0:
            return head[i:]
        num = _ref(head, b"Parent")
    return b""


def _page_fonts(objs: dict[int, _Obj], page: int, cache: dict[int, _Font], budget: _Budget) -> dict[bytes, _Font]:
    res = _resources(objs, page)
    font_ref = _ref(res, b"Font")
    if font_ref is not None:
        fdict = objs[font_ref].head if font_ref in objs else b""
    else:
        m = re.search(rb"/Font\s*<<(.*?)>>", res, re.S)
        fdict = m.group(1) if m else b""
    fonts: dict[bytes, _Font] = {}
    for name, num_b in re.findall(rb"/([^\s/<>\[\]()]+)\s+(\d+)\s+\d+\s+R", fdict):
        num = int(num_b)
        if num not in cache:
            font = _Font()
            head = objs[num].head if num in objs else b""
            if b"/Identity-H" in head or b"/Identity-V" in head or _is_type(head, b"Font") and b"/Type0" in head:
                font.width = 2
            tu = _ref(head, b"ToUnicode")
            if tu is not None and tu in objs:
                data = _decode_stream(objs[tu], budget)
                if data:
                    font.cmap, w = _parse_cmap(data)
                    font.width = w
            cache[num] = font
        fonts[name] = cache[num]
    return fonts


# ---------------------------------------------------------------- content streams
def _literal(data: bytes, i: int) -> tuple[bytes, int]:
    """Parse a literal string starting after '(' at ``i``; returns (bytes, index after ')')."""
    out = bytearray()
    depth = 1
    n = len(data)
    while i < n:
        c = data[i]
        if c == 0x5C:  # backslash
            i += 1
            if i >= n:
                break
            e = data[i]
            esc = {0x6E: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12}.get(e)
            if esc is not None:
                out.append(esc)
            elif 0x30 <= e <= 0x37:
                j = i
                while j < n and j < i + 3 and 0x30 <= data[j] <= 0x37:
                    j += 1
                out.append(int(data[i:j], 8) & 0xFF)
                i = j - 1
            elif e in (0x0D, 0x0A):
                if e == 0x0D and i + 1 < n and data[i + 1] == 0x0A:
                    i += 1
            else:
                out.append(e)
        elif c == 0x28:
            depth += 1
            out.append(c)
        elif c == 0x29:
            depth -= 1
            if depth == 0:
                return bytes(out), i + 1
            out.append(c)
        else:
            out.append(c)
        i += 1
    return bytes(out), n


class _Stats:
    undecodable = 0


def _decode(s: bytes, font: _Font | None, stats: _Stats) -> str:
    if font and font.cmap:
        w = font.width
        out = []
        for k in range(0, len(s) - w + 1, w):
            code = int.from_bytes(s[k:k + w], "big")
            ch = font.cmap.get(code)
            if ch is None:
                stats.undecodable += 1
            else:
                out.append(ch)
        return "".join(out)
    if font and font.width == 2:
        stats.undecodable += len(s) // 2
        return ""
    return s.decode("cp1252", errors="replace")


def content_text(data: bytes, fonts: dict[bytes, _Font], stats: _Stats) -> str:
    """Text shown by a content stream, in stream order."""
    out: list[str] = []
    operands: list[object] = []
    font: _Font | None = None
    i, n = 0, len(data)
    array_stack: list[list[object]] = []

    def push(v: object) -> None:
        (array_stack[-1] if array_stack else operands).append(v)

    while i < n:
        c = data[i]
        if c in _WS:
            i += 1
        elif c == 0x25:  # % comment
            j = data.find(b"\n", i)
            i = n if j < 0 else j + 1
        elif c == 0x28:
            s, i = _literal(data, i + 1)
            push(s)
        elif c == 0x3C and data[i + 1:i + 2] != b"<":
            j = data.find(b">", i)
            j = n if j < 0 else j
            push(_hex(data[i + 1:j]))
            i = j + 1
        elif c == 0x3C or c == 0x3E:
            i += 2 if data[i + 1:i + 2] in (b"<", b">") else 1
        elif c == 0x5B:
            array_stack.append([])
            i += 1
        elif c == 0x5D:
            arr = array_stack.pop() if array_stack else []
            push(arr)
            i += 1
        elif c == 0x2F:  # name
            j = i + 1
            while j < n and data[j] not in _WS and data[j] not in _DELIM:
                j += 1
            push(("name", data[i + 1:j]))
            i = j
        else:
            j = i
            while j < n and data[j] not in _WS and data[j] not in _DELIM:
                j += 1
            tok = data[i:j] or data[i:i + 1]
            i = max(j, i + 1)
            try:
                push(float(tok))
                continue
            except ValueError:
                pass
            op = tok
            if op == b"Tf" and len(operands) >= 2 and isinstance(operands[-2], tuple):
                font = fonts.get(operands[-2][1])  # type: ignore[index]
            elif op == b"Tj" and operands and isinstance(operands[-1], bytes):
                out.append(_decode(operands[-1], font, stats))
            elif op in (b"'", b'"') and operands and isinstance(operands[-1], bytes):
                out.append("\n" + _decode(operands[-1], font, stats))
            elif op == b"TJ" and operands and isinstance(operands[-1], list):
                for part in operands[-1]:
                    if isinstance(part, bytes):
                        out.append(_decode(part, font, stats))
                    elif isinstance(part, float) and part < -200:
                        out.append(" ")
            elif op in (b"T*", b"ET"):
                out.append("\n")
            elif op in (b"Td", b"TD") and len(operands) >= 2 and isinstance(operands[-1], float) \
                    and operands[-1] != 0:
                out.append("\n")
            elif op == b"Td" and len(operands) >= 2 and isinstance(operands[-2], float) and operands[-2] > 0:
                out.append(" ")
            elif op == b"Tm":
                out.append("\n")
            elif op == b"ID":  # inline image data: skip to EI
                m = re.compile(rb"[\s]EI(?=[\s]|$)").search(data, i)
                i = m.end() if m else n
            operands = []
    text = "".join(out)
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def extract_pdf_text(raw: bytes, cancel_check: Callable[[], None] | None = None) -> PdfText:
    if b"%PDF-" not in raw[:1024]:
        raise ValidationFailed("Not a PDF file (no %PDF header)", code="invalid_file")
    budget = _Budget()
    objs = _parse_objects(raw, cancel_check)
    _expand_object_streams(objs, budget)
    pages = _page_ids(objs)
    result = PdfText(page_count=len(pages), pages_text=[])
    if re.search(rb"/Encrypt\s+(\d+\s+\d+\s+R|<<)", raw):
        result.diagnostics.append((DiagnosticLevel.warning, "pdf_encrypted",
                                   "The PDF is encrypted; its text was not read (only the page count)."))
        return result
    cache: dict[int, _Font] = {}
    stats = _Stats()
    for page in pages:
        if cancel_check is not None:
            cancel_check()
        fonts = _page_fonts(objs, page, cache, budget)
        parts = []
        for c in _refs(objs[page].head, b"Contents"):
            if c in objs:
                data = _decode_stream(objs[c], budget)
                if data:
                    parts.append(data)
        result.pages_text.append(content_text(b"\n".join(parts), fonts, stats))
    result.diagnostics.append((
        DiagnosticLevel.info, "pdf_text_best_effort",
        "PDF text is extracted on a best-effort basis: reading order follows the content streams, text in form "
        "XObjects, annotations and form fields is not read, and there is no OCR for scanned pages."))
    if not any(t.strip() for t in result.pages_text) and pages:
        result.diagnostics.append((DiagnosticLevel.warning, "pdf_no_text",
                                   "No text was found. The PDF may be scanned images; OCR is not available."))
    if stats.undecodable:
        result.diagnostics.append((DiagnosticLevel.warning, "pdf_undecodable_glyphs",
                                   f"{stats.undecodable} glyphs could not be mapped to characters (font without a "
                                   "ToUnicode map); the extracted text is incomplete."))
    if budget.skipped_filters:
        result.diagnostics.append((DiagnosticLevel.warning, "pdf_unsupported_filter",
                                   "Some streams use unsupported filters and were skipped: "
                                   + ", ".join(sorted(budget.skipped_filters))))
    if budget.truncated:
        result.diagnostics.append((DiagnosticLevel.warning, "pdf_stream_truncated",
                                   "Some streams exceeded the decompression limit and were truncated."))
    return result

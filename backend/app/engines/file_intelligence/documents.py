"""Document readers (TXT, Markdown, XML, DOCX, PDF): text, structure and counts, read-only.

Documents hold no data tables, so ``tables`` is always empty and the dataset loader refuses them
(``not_tabular``). Only counts, headings and a capped preview are returned; the full text is never kept in the
inspection record.

Safety
------
* XML (and every DOCX part) is refused when it declares a DTD or entities (``<!DOCTYPE`` / ``<!ENTITY``), before
  any parsing: no entity expansion, no external resources. Legitimate DOCX parts never contain a DTD.
* DOCX is read in memory with the same member checks as the review-archive reader (unsafe names, member count,
  declared size, compression ratio, capped reads). Only ``word/document.xml`` and ``word/styles.xml`` are
  decompressed. A macro part (``vbaProject.bin``) is reported and never read or executed.
* PDF: see :mod:`.pdftext`.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

from app.core.errors import ValidationFailed
from app.engines.review_protocol.zip_reader import _read_capped, _unsafe_reason
from app.models.files import (
    Diagnostic,
    DiagnosticLevel,
    DocumentHeading,
    DocumentInspection,
    FileFormat,
)

from .delimited import detect_encoding
from .result import CancelCheck, FormatResult, Progress

PREVIEW_CHARS = 4000
MAX_HEADINGS = 200
MAX_XML_BYTES = 256 * 1024 * 1024
DOCX_MAX_MEMBERS = 5000
DOCX_MAX_DECLARED_BYTES = 512 * 1024 * 1024
DOCX_MAX_PART_BYTES = 256 * 1024 * 1024
DOCX_MAX_RATIO = 200
DOCX_RATIO_FLOOR = 1024 * 1024

_DTD_RE = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)
_WORD_RE = re.compile(r"\w+(?:[-'’]\w+)*", re.UNICODE)
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


# ---------------------------------------------------------------- shared helpers
def text_stats(text: str) -> tuple[int, int, int, int]:
    """(characters, words, lines, paragraphs). Paragraphs are runs of non-blank lines."""
    lines = text.splitlines()
    paragraphs, in_par = 0, False
    for line in lines:
        if line.strip():
            if not in_par:
                paragraphs += 1
            in_par = True
        else:
            in_par = False
    return len(text), len(_WORD_RE.findall(text)), len(lines), paragraphs


def _document(kind: str, text: str, *, extraction: str = "complete", headings: Iterable[DocumentHeading] = (),
              **extra: object) -> DocumentInspection:
    chars, words, lines, paragraphs = text_stats(text)
    heads = list(headings)
    return DocumentInspection(
        kind=kind, extraction=extraction, char_count=chars, word_count=words, line_count=lines,
        paragraph_count=extra.pop("paragraph_count", paragraphs),  # type: ignore[arg-type]
        headings=heads[:MAX_HEADINGS], headings_truncated=len(heads) > MAX_HEADINGS,
        preview=text[:PREVIEW_CHARS], preview_truncated=len(text) > PREVIEW_CHARS, **extra)  # type: ignore[arg-type]


def _read_text(path: Path, cancel_check: CancelCheck) -> tuple[str, str, list[Diagnostic]]:
    encoding = detect_encoding(path, cancel_check)
    diagnostics: list[Diagnostic] = []
    if encoding not in ("utf-8", "utf-8-sig"):
        diagnostics.append(Diagnostic(level=DiagnosticLevel.warning, code="encoding_fallback",
                                      message=f"The file is not valid UTF-8; it was read as {encoding}."))
    return path.read_bytes().decode(encoding), encoding, diagnostics


def parse_safe_xml(raw: bytes, part: str) -> ET.Element:
    """Parse XML that declares no DTD or entities. Raises ``ValidationFailed`` (``xml_dtd_refused`` /
    ``parse_error``)."""
    if _DTD_RE.search(raw):
        raise ValidationFailed(
            f"{part} declares a DTD or entities, which WorkForge refuses to process (they can expand without "
            "limit or load external resources).", code="xml_dtd_refused", details={"part": part})
    try:
        return ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValidationFailed(f"{part} is not well-formed XML: {exc}", code="parse_error",
                               details={"part": part}) from None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else "?"


# ---------------------------------------------------------------- TXT / Markdown
def inspect_text(path: Path, *, preview_rows: int, cancel_check: CancelCheck, progress: Progress) -> FormatResult:
    """Plain text: counts and preview."""
    del preview_rows, progress
    text, encoding, diagnostics = _read_text(path, cancel_check)
    return FormatResult(format=FileFormat.txt, tables=[], diagnostics=diagnostics, encoding=encoding,
                        document=_document("text", text))


_ATX_RE = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
_SETEXT_RE = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")


def markdown_structure(text: str) -> tuple[list[DocumentHeading], int]:
    """Headings (ATX and setext, outside fenced code) and the number of pipe tables."""
    headings: list[DocumentHeading] = []
    tables = 0
    fence: str | None = None
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = _FENCE_RE.match(line)
        if fence is not None:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
            continue
        if m:
            fence = m.group(1)
            continue
        atx = _ATX_RE.match(line)
        if atx:
            headings.append(DocumentHeading(level=len(atx.group(1)), text=(atx.group(2) or "").strip()))
            continue
        prev = lines[i - 1] if i else ""
        if i and _SETEXT_RE.match(line) and prev.strip() and "|" not in prev \
                and not _ATX_RE.match(prev):
            headings.append(DocumentHeading(level=1 if line.strip()[0] == "=" else 2, text=prev.strip()))
        if "|" in prev and "|" in line and _TABLE_SEP_RE.match(line):
            tables += 1
    return headings, tables


def inspect_markdown(path: Path, *, preview_rows: int, cancel_check: CancelCheck,
                     progress: Progress) -> FormatResult:
    """Markdown: headings, pipe-table count, counts and preview (the source text, never rendered)."""
    del preview_rows, progress
    text, encoding, diagnostics = _read_text(path, cancel_check)
    headings, tables = markdown_structure(text)
    return FormatResult(format=FileFormat.md, tables=[], diagnostics=diagnostics, encoding=encoding,
                        document=_document("markdown", text, headings=headings, table_count=tables))


# ---------------------------------------------------------------- XML
def inspect_xml(path: Path, *, preview_rows: int, cancel_check: CancelCheck, progress: Progress) -> FormatResult:
    """XML without DTD: root element, element-name frequencies, text content."""
    del preview_rows, progress
    if path.stat().st_size > MAX_XML_BYTES:
        raise ValidationFailed("XML file is too large to inspect", code="file_too_large",
                               details={"max_bytes": MAX_XML_BYTES})
    root = parse_safe_xml(path.read_bytes(), path.name)
    if cancel_check is not None:
        cancel_check()
    counts: Counter[str] = Counter()
    parts: list[str] = []
    for el in root.iter():
        counts[_local(el.tag)] += 1
        if el.text and el.text.strip():
            parts.append(el.text.strip())
        if el.tail and el.tail.strip():
            parts.append(el.tail.strip())
    text = "\n".join(parts)
    return FormatResult(format=FileFormat.xml, tables=[], encoding="utf-8", document=_document(
        "xml", text, xml_root=_local(root.tag), xml_element_counts=dict(counts.most_common(50)),
        paragraph_count=len(parts)))


# ---------------------------------------------------------------- DOCX
def _docx_parts(path: Path) -> tuple[bytes, bytes | None, bool, int]:
    """(document.xml, styles.xml or None, macros present, member count) with archive safety checks."""
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ValidationFailed(
            "Not a readable DOCX (ZIP) file. Password-protected and legacy .doc files are not supported.",
            code="invalid_file", details={"reason": str(exc)[:200]}) from None
    with zf:
        infos = zf.infolist()
        if len(infos) > DOCX_MAX_MEMBERS:
            raise ValidationFailed("DOCX has too many parts", code="too_many_members",
                                   details={"members": len(infos), "max": DOCX_MAX_MEMBERS})
        if sum(i.file_size for i in infos) > DOCX_MAX_DECLARED_BYTES:
            raise ValidationFailed("DOCX declares more uncompressed data than allowed", code="zip_bomb")
        by_name: dict[str, zipfile.ZipInfo] = {}
        for info in infos:
            reason = _unsafe_reason(info.orig_filename)
            if reason:
                raise ValidationFailed("DOCX contains an unsafe part name", code="unsafe_member_path",
                                       details={"reason": reason})
            if info.flag_bits & 0x1:
                raise ValidationFailed("DOCX contains an encrypted part", code="encrypted_member")
            by_name[info.filename] = info
        macros = any(n.lower().endswith("vbaproject.bin") for n in by_name)

        def read(name: str) -> bytes | None:
            info = by_name.get(name)
            if info is None:
                return None
            if info.file_size > DOCX_RATIO_FLOOR and info.compress_size and \
                    info.file_size / info.compress_size > DOCX_MAX_RATIO:
                raise ValidationFailed("DOCX part has a suspicious compression ratio", code="zip_bomb",
                                       details={"part": name})
            return _read_capped(zf, info, DOCX_MAX_PART_BYTES)

        document = read("word/document.xml")
        if document is None:
            raise ValidationFailed("The archive has no word/document.xml; it is not a Word document.",
                                   code="invalid_file")
        return document, read("word/styles.xml"), macros, len(infos)


_HEADING_NAME_RE = re.compile(r"^heading\s*([1-9])$", re.IGNORECASE)


def _heading_styles(styles: bytes | None) -> dict[str, int]:
    """styleId -> heading level, from the style's canonical (English) name or its outline level, so localised
    style ids (e.g. "Rubrik1") are recognised."""
    if styles is None:
        return {}
    out: dict[str, int] = {}
    root = parse_safe_xml(styles, "word/styles.xml")
    for st in root.iter(f"{W}style"):
        sid = st.get(f"{W}styleId")
        name_el = st.find(f"{W}name")
        name = name_el.get(f"{W}val", "") if name_el is not None else ""
        lvl_el = st.find(f"{W}pPr/{W}outlineLvl")
        if not sid:
            continue
        m = _HEADING_NAME_RE.match(name.strip())
        if m:
            out[sid] = int(m.group(1))
        elif name.strip().lower() == "title":
            out[sid] = 1
        elif lvl_el is not None and (lvl_el.get(f"{W}val") or "").isdigit() and int(lvl_el.get(f"{W}val")) < 9:
            out[sid] = int(lvl_el.get(f"{W}val")) + 1
    return out


def _paragraph_text(p: ET.Element) -> str:
    out: list[str] = []
    for el in p.iter():
        tag = el.tag
        if tag == f"{W}t":  # w:delText (tracked deletions) is deliberately not read
            out.append(el.text or "")
        elif tag == f"{W}tab":
            out.append("\t")
        elif tag in (f"{W}br", f"{W}cr"):
            out.append("\n")
    return "".join(out)


def inspect_docx(path: Path, *, preview_rows: int, cancel_check: CancelCheck, progress: Progress) -> FormatResult:
    """Word (.docx): paragraphs, headings (by style), table count, counts and preview of the main body text."""
    del preview_rows
    if progress:
        progress(0.2, "Reading document parts")
    document, styles, macros, members = _docx_parts(path)
    heading_styles = _heading_styles(styles)
    root = parse_safe_xml(document, "word/document.xml")
    if cancel_check is not None:
        cancel_check()
    body = root.find(f"{W}body")
    paragraphs: list[str] = []
    headings: list[DocumentHeading] = []
    tables = 0
    if body is not None:
        tables = sum(1 for _ in body.iter(f"{W}tbl"))
        for p in body.iter(f"{W}p"):
            text = _paragraph_text(p)
            paragraphs.append(text)
            style = p.find(f"{W}pPr/{W}pStyle")
            lvl_el = p.find(f"{W}pPr/{W}outlineLvl")
            level = heading_styles.get(style.get(f"{W}val", "")) if style is not None else None
            if level is None and lvl_el is not None and (lvl_el.get(f"{W}val") or "").isdigit():
                v = int(lvl_el.get(f"{W}val"))
                level = v + 1 if v < 9 else None
            if level and text.strip():
                headings.append(DocumentHeading(level=level, text=text.strip()))
    diagnostics = [Diagnostic(
        level=DiagnosticLevel.info, code="docx_main_body_only",
        message="Only the main body text was read (including tables). Headers, footers, footnotes, comments and "
                "text boxes outside the body are not included.", location={"parts": members})]
    if macros:
        diagnostics.append(Diagnostic(level=DiagnosticLevel.warning, code="macros_present",
                                      message="The document contains a macro project. It was not read or run."))
    text = "\n".join(paragraphs)
    return FormatResult(format=FileFormat.docx, tables=[], diagnostics=diagnostics, document=_document(
        "docx", text, headings=headings, table_count=tables,
        paragraph_count=sum(1 for t in paragraphs if t.strip())))


# ---------------------------------------------------------------- PDF
def inspect_pdf(path: Path, *, preview_rows: int, cancel_check: CancelCheck, progress: Progress) -> FormatResult:
    """PDF: page count and best-effort text (see :mod:`.pdftext`)."""
    from .pdftext import extract_pdf_text

    del preview_rows
    if progress:
        progress(0.2, "Reading PDF")
    res = extract_pdf_text(path.read_bytes(), cancel_check)
    text = "\n\n".join(res.pages_text)
    diagnostics = [Diagnostic(level=d[0], code=d[1], message=d[2]) for d in res.diagnostics]
    extraction = "none" if not text.strip() else "partial"
    return FormatResult(format=FileFormat.pdf, tables=[], diagnostics=diagnostics, document=_document(
        "pdf", text, extraction=extraction, page_count=res.page_count,
        pages_with_text=sum(1 for t in res.pages_text if t.strip()) if res.pages_text else 0))

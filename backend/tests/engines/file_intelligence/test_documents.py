"""Document inspection (TXT, Markdown, XML, DOCX, PDF): structure, counts, safety refusals. All fixtures are
generated here; no real documents are used."""

from __future__ import annotations

import zipfile
import zlib
from pathlib import Path

import pytest

from app.core.errors import ValidationFailed
from app.engines.datasets.loader import list_tables, load_table
from app.engines.file_intelligence import engine
from app.engines.file_intelligence.engine import inspect_file
from app.engines.file_intelligence.pdftext import extract_pdf_text


def codes(insp) -> set[str]:
    return {d.code for d in insp.diagnostics}


# ---------------------------------------------------------------- text / markdown
def test_plain_text_counts_and_encoding_fallback(tmp_path):
    p = tmp_path / "notes.txt"
    p.write_text("Första raden med fem ord\n\nAndra stycket.\n", encoding="utf-8")
    insp = inspect_file(p)
    assert insp.format == "txt" and insp.tables == [] and insp.encoding == "utf-8"
    d = insp.document
    assert d.kind == "text" and d.extraction == "complete"
    assert (d.word_count, d.line_count, d.paragraph_count) == (7, 3, 2)
    assert d.preview.startswith("Första") and not d.preview_truncated

    q = tmp_path / "legacy.txt"
    q.write_bytes("Café € euro".encode("cp1252"))
    insp = inspect_file(q)
    assert insp.encoding == "cp1252" and "encoding_fallback" in codes(insp)
    assert "€" in insp.document.preview


def test_long_text_preview_is_capped(tmp_path):
    p = tmp_path / "long.txt"
    p.write_text("word " * 5000, encoding="utf-8")
    d = inspect_file(p).document
    assert d.word_count == 5000 and len(d.preview) == 4000 and d.preview_truncated


def test_markdown_headings_tables_and_fenced_code(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text(
        "# Staffing plan\n\nIntro.\n\n## Weekdays ##\n\n| Day | Staff |\n|---|:--:|\n| Mon | 4 |\n\n"
        "```\n# not a heading\n| a | b |\n|---|---|\n```\n\nSummary\n=======\n\nDetails\n-------\n",
        encoding="utf-8")
    d = inspect_file(p).document
    assert d.kind == "markdown"
    assert [(h.level, h.text) for h in d.headings] == [(1, "Staffing plan"), (2, "Weekdays"), (1, "Summary"),
                                                        (2, "Details")]
    assert d.table_count == 1


# ---------------------------------------------------------------- XML
def test_xml_root_elements_and_text(tmp_path):
    p = tmp_path / "staff.xml"
    p.write_text('<?xml version="1.0"?><roster xmlns="urn:x"><person id="1"><name>Ada</name></person>'
                 '<person id="2"><name>Bo</name></person></roster>', encoding="utf-8")
    d = inspect_file(p).document
    assert d.kind == "xml" and d.xml_root == "roster"
    assert d.xml_element_counts == {"person": 2, "name": 2, "roster": 1}
    assert d.preview == "Ada\nBo"


@pytest.mark.parametrize("payload", [
    # billion laughs
    '<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;">]>'
    '<lolz>&lol2;</lolz>',
    # external entity
    '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY xxe SYSTEM "file:///c:/windows/win.ini">]><r>&xxe;</r>',
    '<?xml version="1.0"?><!doctype r SYSTEM "http://example.invalid/r.dtd"><r/>',
])
def test_xml_with_dtd_or_entities_is_refused(tmp_path, payload):
    p = tmp_path / "evil.xml"
    p.write_text(payload, encoding="utf-8")
    with pytest.raises(ValidationFailed) as exc:
        inspect_file(p)
    assert exc.value.code == "xml_dtd_refused"


def test_malformed_xml(tmp_path):
    p = tmp_path / "bad.xml"
    p.write_text("<a><b></a>", encoding="utf-8")
    with pytest.raises(ValidationFailed) as exc:
        inspect_file(p)
    assert exc.value.code == "parse_error"


# ---------------------------------------------------------------- DOCX
W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _para(text: str, style: str | None = None) -> str:
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{ppr}<w:r><w:t>{text}</w:t></w:r></w:p>"


def make_docx(path: Path, body: str, *, styles: str | None = None, extra: dict[str, bytes] | None = None) -> Path:
    document = f'<?xml version="1.0" encoding="UTF-8"?><w:document {W_NS}><w:body>{body}</w:body></w:document>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", document)
        if styles is not None:
            z.writestr("word/styles.xml", f'<?xml version="1.0"?><w:styles {W_NS}>{styles}</w:styles>')
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return path


def test_docx_paragraphs_localised_heading_styles_tables_and_macros(tmp_path):
    styles = ('<w:style w:type="paragraph" w:styleId="Rubrik1"><w:name w:val="heading 1"/></w:style>'
              '<w:style w:type="paragraph" w:styleId="Underrubrik"><w:name w:val="Subtitle"/>'
              '<w:pPr><w:outlineLvl w:val="1"/></w:pPr></w:style>')
    body = (_para("Schema 2027", "Rubrik1") + _para("Inledning med fyra ord")
            + _para("Detaljer", "Underrubrik")
            + "<w:tbl><w:tr><w:tc>" + _para("cell text") + "</w:tc></w:tr></w:tbl>"
            + '<w:p><w:r><w:t>raderad</w:t></w:r><w:del><w:r><w:delText>gammal</w:delText></w:r></w:del></w:p>')
    p = make_docx(tmp_path / "plan.docx", body, styles=styles, extra={"word/vbaProject.bin": b"\x00macro"})
    insp = inspect_file(p)
    d = insp.document
    assert insp.format == "docx" and insp.tables == [] and d.kind == "docx" and d.extraction == "complete"
    assert [(h.level, h.text) for h in d.headings] == [(1, "Schema 2027"), (2, "Detaljer")]
    assert d.table_count == 1 and d.paragraph_count == 5
    assert "cell text" in d.preview and "gammal" not in d.preview
    assert {"macros_present", "docx_main_body_only"} <= codes(insp)


def test_docx_part_with_dtd_is_refused(tmp_path):
    p = tmp_path / "evil.docx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/document.xml", '<?xml version="1.0"?><!DOCTYPE d [<!ENTITY e "x">]><d>&e;</d>')
    with pytest.raises(ValidationFailed) as exc:
        inspect_file(p)
    assert exc.value.code == "xml_dtd_refused"


def test_docx_unsafe_member_and_not_a_zip(tmp_path):
    p = make_docx(tmp_path / "trav.docx", _para("x"), extra={"../escape.txt": b"x"})
    with pytest.raises(ValidationFailed) as exc:
        inspect_file(p)
    assert exc.value.code == "unsafe_member_path"

    q = tmp_path / "fake.docx"
    q.write_bytes(b"\xd0\xcf\x11\xe0 legacy or password-protected OLE file")
    with pytest.raises(ValidationFailed) as exc:
        inspect_file(q)
    assert exc.value.code == "invalid_file"

    r = tmp_path / "nodoc.docx"
    with zipfile.ZipFile(r, "w") as z:
        z.writestr("other.xml", "<a/>")
    with pytest.raises(ValidationFailed) as exc:
        inspect_file(r)
    assert exc.value.code == "invalid_file"


# ---------------------------------------------------------------- PDF
def make_pdf(pages: list[bytes], *, flate: bool = False, fonts: str = "", extra_objs: list[bytes] | None = None,
             encrypt: bool = False) -> bytes:
    """Minimal PDF: catalog 1, pages 2, then for each page a page object and a content stream. ``extra_objs``
    are appended as objects 100, 101, ..."""
    objs: dict[int, bytes] = {}
    kids = []
    for i, content in enumerate(pages):
        page_num, content_num = 3 + 2 * i, 4 + 2 * i
        kids.append(f"{page_num} 0 R")
        objs[page_num] = (f"<< /Type /Page /Parent 2 0 R /Resources << /Font << {fonts} >> >> "
                          f"/Contents {content_num} 0 R >>").encode()
        data = zlib.compress(content) if flate else content
        filt = b" /Filter /FlateDecode" if flate else b""
        objs[content_num] = b"<< /Length %d%s >>\nstream\n" % (len(data), filt) + data + b"\nendstream"
    objs[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objs[2] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(pages)} >>".encode()
    for k, o in enumerate(extra_objs or []):
        objs[100 + k] = o
    out = b"%PDF-1.7\n"
    for num in sorted(objs):
        out += b"%d 0 obj\n" % num + objs[num] + b"\nendobj\n"
    out += b"trailer\n<< /Root 1 0 R" + (b" /Encrypt 99 0 R" if encrypt else b"") + b" >>\n%%EOF\n"
    return out


def test_pdf_literal_text_two_pages_with_flate(tmp_path):
    p1 = b"BT /F1 12 Tf 72 700 Td (Hello \\(staff\\) plan) Tj 0 -14 Td [(Second) -300 (line)] TJ ET"
    p2 = b"BT /F1 12 Tf (Page two) Tj T* (more) ' ET"
    p = tmp_path / "doc.pdf"
    p.write_bytes(make_pdf([p1, p2], flate=True, fonts="/F1 100 0 R",
                           extra_objs=[b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]))
    insp = inspect_file(p)
    d = insp.document
    assert insp.format == "pdf" and d.kind == "pdf" and d.extraction == "partial"
    assert d.page_count == 2 and d.pages_with_text == 2
    assert "Hello (staff) plan" in d.preview and "Second line" in d.preview and "Page two" in d.preview
    assert "pdf_text_best_effort" in codes(insp)


def test_pdf_cid_font_through_tounicode_cmap():
    cmap = (b"/CIDInit /ProcSet findresource begin begincmap 1 begincodespacerange <0000> <FFFF> endcodespacerange "
            b"2 beginbfchar <0001> <0057> <0002> <00F6> endbfchar 1 beginbfrange <0003> <0004> <0072> endbfrange "
            b"endcmap end")
    font = b"<< /Type /Font /Subtype /Type0 /BaseFont /X /Encoding /Identity-H /ToUnicode 101 0 R >>"
    stream = b"<< /Length %d >>\nstream\n" % len(cmap) + cmap + b"\nendstream"
    pdf = make_pdf([b"BT /F2 10 Tf <0001000200030004> Tj ET"], fonts="/F2 100 0 R", extra_objs=[font, stream])
    res = extract_pdf_text(pdf)
    assert res.pages_text == ["Wörs"]
    assert not any(code == "pdf_undecodable_glyphs" for _, code, _ in res.diagnostics)


def test_pdf_without_text_and_encrypted_and_not_a_pdf(tmp_path):
    scanned = extract_pdf_text(make_pdf([b"q 100 0 0 100 0 0 cm /Im1 Do Q"]))
    assert scanned.page_count == 1 and scanned.pages_text == [""]
    assert any(code == "pdf_no_text" for _, code, _ in scanned.diagnostics)

    p = tmp_path / "scan.pdf"
    p.write_bytes(make_pdf([b"q Q"]))
    assert inspect_file(p).document.extraction == "none"

    enc = extract_pdf_text(make_pdf([b"BT (secret) Tj ET"], encrypt=True))
    assert enc.page_count == 1 and enc.pages_text == []
    assert any(code == "pdf_encrypted" for _, code, _ in enc.diagnostics)

    with pytest.raises(ValidationFailed) as exc:
        extract_pdf_text(b"PK\x03\x04 not a pdf")
    assert exc.value.code == "invalid_file"


def test_pdf_cid_font_without_tounicode_is_reported():
    font = b"<< /Type /Font /Subtype /Type0 /Encoding /Identity-H >>"
    res = extract_pdf_text(make_pdf([b"BT /F3 9 Tf <00410042> Tj ET"], fonts="/F3 100 0 R", extra_objs=[font]))
    assert res.pages_text == [""]
    assert any(code == "pdf_undecodable_glyphs" for _, code, _ in res.diagnostics)


def test_pdf_decompression_is_capped(monkeypatch):
    from app.engines.file_intelligence import pdftext

    monkeypatch.setattr(pdftext, "MAX_STREAM_BYTES", 1000)
    res = extract_pdf_text(make_pdf([b"BT (x) Tj ET " + b" " * 50_000], flate=True))
    assert any(code == "pdf_stream_truncated" for _, code, _ in res.diagnostics)


# ---------------------------------------------------------------- not datasets
@pytest.mark.parametrize("name", ["a.txt", "a.md", "a.xml", "a.docx", "a.pdf"])
def test_documents_are_not_loaded_as_datasets(tmp_path, name):
    p = tmp_path / name
    p.write_bytes(b"x")
    for call in (lambda: load_table(p, "data"), lambda: list_tables(p)):
        with pytest.raises(ValidationFailed) as exc:
            call()
        assert exc.value.code == "not_tabular"


def test_extension_sets_are_disjoint():
    assert not set(engine.SUPPORTED_EXTENSIONS) & set(engine.DOCUMENT_EXTENSIONS)

"""A hand-written WordprocessingML (DOCX) renderer (pure function of a ``ResolvedReport``).

The package holds ``[Content_Types].xml``, ``_rels/.rels``, ``word/document.xml``, ``word/styles.xml`` (Normal,
Title, Heading1-3, note styles and a bordered table style), ``word/_rels/document.xml.rels`` and
``docProps/core.xml``. All text is XML-escaped; characters that XML 1.0 does not allow are replaced with '?'.
"""

from __future__ import annotations

import io
import re
import zipfile
from xml.sax.saxutils import escape

from app.engines.reporting.blocks import BulletList, Heading, Paragraph, Table, report_blocks
from app.models.reports import ResolvedReport

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_INVALID_XML = re.compile("[^\u0009\u000a\u000d -퟿-�\U00010000-\U0010ffff]")
TEXT_WIDTH_TWIPS = 9638  # A4 with 2 cm margins

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>"""

ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
</Relationships>"""

DOCUMENT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""


def _pstyle(sid: str, name: str, size: int, bold: bool = False, before: int = 0, after: int = 120,
            outline: int | None = None, color: str | None = None, italic: bool = False) -> str:
    ppr = f'<w:spacing w:before="{before}" w:after="{after}"/>'
    if outline is not None:
        ppr = f'<w:keepNext/>{ppr}<w:outlineLvl w:val="{outline}"/>'
    rpr = ("<w:b/>" if bold else "") + ("<w:i/>" if italic else "") + (f'<w:color w:val="{color}"/>' if color else "")
    rpr += f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>'
    return (f'<w:style w:type="paragraph" w:styleId="{sid}"><w:name w:val="{name}"/><w:basedOn w:val="Normal"/>'
            f'<w:next w:val="Normal"/><w:qFormat/><w:pPr>{ppr}</w:pPr><w:rPr>{rpr}</w:rPr></w:style>')


STYLES = (
    f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:styles xmlns:w="{W_NS}">'
    '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Calibri" '
    'w:cs="Calibri"/><w:sz w:val="21"/><w:szCs w:val="21"/><w:lang w:val="en-GB"/></w:rPr></w:rPrDefault>'
    '<w:pPrDefault><w:pPr><w:spacing w:after="100" w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault>'
    '</w:docDefaults>'
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
    + _pstyle("Title", "Title", 40, bold=True, after=200)
    + _pstyle("Heading1", "heading 1", 32, bold=True, before=360, after=120, outline=0)
    + _pstyle("Heading2", "heading 2", 26, bold=True, before=280, after=100, outline=1)
    + _pstyle("Heading3", "heading 3", 22, bold=True, before=200, after=80, outline=2)
    + _pstyle("ReportMeta", "Report Meta", 19, italic=True, color="57606A")
    + _pstyle("ReportNote", "Report Note", 19, italic=True, color="57606A")
    + _pstyle("ReportWarning", "Report Warning", 21, color="7A5200")
    + _pstyle("ReportMissing", "Report Missing", 21, bold=True, color="B00020")
    + _pstyle("ReportBullet", "Report Bullet", 21, after=60)
    + '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/>'
    '<w:tblPr><w:tblInd w:w="0" w:type="dxa"/><w:tblCellMar><w:top w:w="0" w:type="dxa"/>'
    '<w:left w:w="108" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/><w:right w:w="108" w:type="dxa"/>'
    '</w:tblCellMar></w:tblPr></w:style>'
    '<w:style w:type="table" w:styleId="ReportTable"><w:name w:val="Report Table"/><w:basedOn w:val="TableNormal"/>'
    '<w:pPr><w:spacing w:after="0"/></w:pPr><w:rPr><w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr>'
    '<w:tblPr><w:tblBorders><w:top w:val="single" w:sz="4" w:space="0" w:color="A0A7AF"/>'
    '<w:left w:val="single" w:sz="4" w:space="0" w:color="A0A7AF"/>'
    '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="A0A7AF"/>'
    '<w:right w:val="single" w:sz="4" w:space="0" w:color="A0A7AF"/>'
    '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="A0A7AF"/>'
    '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="A0A7AF"/></w:tblBorders></w:tblPr></w:style>'
    '</w:styles>')


def xml_text(text: str) -> str:
    return escape(_INVALID_XML.sub("?", text))


def _run(text: str, bold: bool = False) -> str:
    """One run; line breaks inside the text become <w:br/>."""
    rpr = "<w:rPr><w:b/></w:rPr>" if bold else ""
    pieces = text.replace("\r\n", "\n").split("\n")
    inner = "<w:br/>".join(f'<w:t xml:space="preserve">{xml_text(p)}</w:t>' for p in pieces)
    return f"<w:r>{rpr}{inner}</w:r>"


def _para(text: str, style: str | None = None, bold: bool = False) -> str:
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{ppr}{_run(text, bold)}</w:p>"


def _table(t: Table) -> str:
    ncol = len(t.header) if t.header else max((len(r) for r in t.rows), default=1)
    rel = t.widths if t.widths and len(t.widths) == ncol else [1.0] * ncol
    total = sum(rel)
    widths = [int(TEXT_WIDTH_TWIPS * w / total) for w in rel]
    parts = ['<w:tbl><w:tblPr><w:tblStyle w:val="ReportTable"/>'
             f'<w:tblW w:w="{TEXT_WIDTH_TWIPS}" w:type="dxa"/><w:tblLayout w:type="fixed"/></w:tblPr><w:tblGrid>']
    parts += [f'<w:gridCol w:w="{w}"/>' for w in widths]
    parts.append("</w:tblGrid>")

    def row(cells: list[str], header: bool) -> str:
        cells = cells + [""] * (ncol - len(cells))
        trpr = "<w:trPr><w:tblHeader/></w:trPr>" if header else ""
        tcs = []
        for i, c in enumerate(cells[:ncol]):
            shade = '<w:shd w:val="clear" w:color="auto" w:fill="EEF0F2"/>' if header else ""
            tcs.append(f'<w:tc><w:tcPr><w:tcW w:w="{widths[i]}" w:type="dxa"/>{shade}</w:tcPr>'
                       f'{_para(c, bold=header or (t.header is None and i == 0))}</w:tc>')
        return f"<w:tr>{trpr}{''.join(tcs)}</w:tr>"

    if t.header:
        parts.append(row(t.header, True))
    parts += [row(r, False) for r in t.rows]
    parts.append("</w:tbl>")
    # Word requires a paragraph between consecutive tables; it also gives the table some space after.
    parts.append('<w:p><w:pPr><w:spacing w:after="60"/></w:pPr></w:p>')
    return "".join(parts)


_TONE_STYLE = {"normal": None, "meta": "ReportMeta", "note": "ReportNote", "warning": "ReportWarning",
               "missing": "ReportMissing"}


def render_docx(report: ResolvedReport) -> bytes:
    body: list[str] = []
    for b in report_blocks(report):
        if isinstance(b, Heading):
            body.append(_para(b.text, "Title" if b.level == 1 else f"Heading{b.level}"))
        elif isinstance(b, Paragraph):
            body.append(_para(b.text, None if b.user_text else _TONE_STYLE[b.tone]))
        elif isinstance(b, BulletList):
            body += [_para("• " + i, "ReportBullet") for i in b.items]
        elif isinstance(b, Table):
            body.append(_table(b))
    sect = ('<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" w:bottom="1134" '
            'w:left="1134" w:header="567" w:footer="567" w:gutter="0"/></w:sectPr>')
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                f'<w:document xmlns:w="{W_NS}" xmlns:r="{R_NS}"><w:body>{"".join(body)}{sect}</w:body></w:document>')
    created = report.generated_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f"<dc:title>{xml_text(report.report.title)}</dc:title><dc:creator>WorkForge Report Studio</dc:creator>"
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{created}</dcterms:created></cp:coreProperties>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, data in (("[Content_Types].xml", CONTENT_TYPES), ("_rels/.rels", ROOT_RELS),
                           ("word/document.xml", document), ("word/styles.xml", STYLES),
                           ("word/_rels/document.xml.rels", DOCUMENT_RELS), ("docProps/core.xml", core)):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data.encode("utf-8"))
    return buf.getvalue()

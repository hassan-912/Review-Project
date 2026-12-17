"""Small, in-memory Word exports for draft letters and travel plans."""

from io import BytesIO
import re
import unicodedata
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile


_CONTENT_TYPES = """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""
_RELS = """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""
_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")

# Widths in twips, totalling the printable width of A4 with 2.5 cm margins.
_COLUMNS = (("Date", 1450), ("City", 1450), ("Plan", 3022),
            ("Transport", 1550), ("Overnight", 1600))


def _package(body: str) -> bytes:
    document = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{body}<w:sectPr>'
        '<w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1417" w:right="1417" w:bottom="1417" w:left="1417" '
        'w:header="708" w:footer="708" w:gutter="0"/>'
        '</w:sectPr></w:body></w:document>'
    )
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _CONTENT_TYPES)
        archive.writestr("_rels/.rels", _RELS)
        archive.writestr("word/document.xml", document)
    return buffer.getvalue()


def _paragraph(text: str, *, bold: bool = False, before: int = 0) -> str:
    text = _INVALID_XML.sub("", text)
    arabic = any(c.isalpha() and "ARABIC" in unicodedata.name(c, "") for c in text)
    direction = '<w:bidi/>' if arabic else ''
    rtl = '<w:rtl/>' if arabic else ''
    weight = '<w:b/><w:bCs/>' if bold else ''
    content = escape(text.replace("\r\n", "\n").replace("\r", "\n"))
    content = content.replace("\n", '</w:t><w:br/><w:t xml:space="preserve">')
    content = content.replace("\t", '</w:t><w:tab/><w:t xml:space="preserve">')
    return (
        f'<w:p><w:pPr>{direction}<w:spacing w:before="{before}" w:after="0"/></w:pPr>'
        '<w:r><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri" w:eastAsia="Calibri"/>'
        f'{weight}<w:sz w:val="22"/><w:szCs w:val="22"/>{rtl}</w:rPr>'
        f'<w:t xml:space="preserve">{content}</w:t></w:r></w:p>'
    )


def letter_docx(text: str, title: str = '') -> bytes:
    """Turn each nonblank line into a paragraph, preserving gaps between lines."""
    parts = [_paragraph(title, bold=True)] if title else []
    before = 0
    for line in _INVALID_XML.sub("", text).splitlines():
        if not line.strip():
            before += 240
            continue
        parts.append(_paragraph(line, before=before))
        before = 0
    return _package("".join(parts) or "<w:p/>")


def _row(day: dict | None = None) -> str:
    header = day is None
    parts = ["<w:tr>"]
    if header:
        parts.append("<w:trPr><w:tblHeader/></w:trPr>")
    for label, width in _COLUMNS:
        value = label if header else day.get(label.lower())
        paragraph = _paragraph("" if value is None else str(value), bold=header)
        parts.append(
            f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/></w:tcPr>'
            f'{paragraph}</w:tc>'
        )
    return "".join(parts) + "</w:tr>"


def plan_docx(days: list[dict], title: str = '', notes: list[str] = ()) -> bytes:
    """Export a travel plan with a repeated header row and optional notes."""
    borders = "".join(
        f'<w:{edge} w:val="single" w:sz="4" w:color="808080"/>'
        for edge in ("top", "left", "bottom", "right", "insideH", "insideV")
    )
    grid = "".join(f'<w:gridCol w:w="{width}"/>' for _, width in _COLUMNS)
    parts = [_paragraph(title, bold=True)] if title else []
    parts.append(
        '<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/>'
        f'<w:tblBorders>{borders}</w:tblBorders></w:tblPr>'
        f'<w:tblGrid>{grid}</w:tblGrid>'
    )
    parts.append(_row())
    parts.extend(_row(day) for day in days)
    parts.append("</w:tbl>")
    parts.extend(_paragraph(note, before=120) for note in notes)
    return _package("".join(parts))

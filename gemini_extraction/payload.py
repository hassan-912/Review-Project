"""Uploads prepared as inline Gemini parts, with per-page text kept locally for quote grounding."""
from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field
from io import BytesIO

import pymupdf
from PIL import Image, ImageOps

MAX_SIDE = 2048
JPEG_QUALITY = 85


@dataclass
class SourceFile:
    file_id: str
    filename: str
    category: str
    mime: str
    data: bytes
    pages: int
    printed: list[str] | None = None  # every page's own text: sent instead of the PDF
    _text: dict[int, str] = field(default_factory=dict, repr=False)

    def page_text(self, page: int) -> str:
        """Native PDF text; local OCR for scans, run only when a check needs it (then cached)."""
        if page not in self._text:
            self._text[page] = _read_page(self, page)
        return self._text[page]


def _ocr_text(image_bytes: bytes) -> str:
    from narrative_reviewer.packet import _bilingual_lines
    return '\n'.join(line['text'] for line in _bilingual_lines(image_bytes))


def _ocr_enabled() -> bool:
    """Local OCR of scans for the "printed on the page" check costs minutes on office laptops.
    Off by default: scanned values can still reach high confidence through the MRZ or the local readers."""
    from settings import setting
    return (setting('GEMINI_GROUNDING_OCR') or '').strip().casefold() == 'yes'


def _read_page(item: SourceFile, page: int) -> str:
    if item.mime != 'application/pdf':
        return _ocr_text(item.data) if page == 1 and _ocr_enabled() else ''
    with pymupdf.open(stream=item.data, filetype='pdf') as pdf:
        if not 1 <= page <= len(pdf):
            return ''
        text = pdf[page - 1].get_text()
        if len(text.strip()) >= 30 or not _ocr_enabled():
            return text
        return _ocr_text(pdf[page - 1].get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False).tobytes('png'))


def _jpeg(raw: bytes) -> bytes:
    with Image.open(BytesIO(raw)) as image:
        image = ImageOps.exif_transpose(image).convert('RGB')
        if max(image.size) > MAX_SIDE:
            image.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
        output = BytesIO()
        image.save(output, format='JPEG', quality=JPEG_QUALITY, optimize=True)
        return output.getvalue()


def lighter_scan(raw: bytes) -> bytes:
    """A heavy scan-only PDF as grey 150 dpi pages, which stay readable at a fraction of the upload.
    Anything with text, annotations or already light pages is returned unchanged."""
    with pymupdf.open(stream=raw, filetype='pdf') as source:
        if len(raw) <= 150_000 * len(source) or any(page.get_text().strip() or list(page.annots() or []) for page in source):
            return raw
        with pymupdf.open() as target:
            for page in source:
                pixmap = page.get_pixmap(dpi=150, alpha=False, colorspace=pymupdf.csGRAY)
                target.new_page(width=page.rect.width, height=page.rect.height).insert_image(
                    pymupdf.Rect(0, 0, page.rect.width, page.rect.height), stream=pixmap.tobytes('jpg', jpg_quality=50))
            light = target.tobytes(garbage=3, deflate=True)
    return light if len(light) < len(raw) * .8 else raw


def shrink_pdf(raw: bytes, dpi: int = 150) -> bytes:
    """Re-render an oversized (usually scanned) PDF as JPEG pages; used only above the inline limit."""
    with pymupdf.open(stream=raw, filetype='pdf') as source, pymupdf.open() as target:
        for page in source:
            pixmap = page.get_pixmap(dpi=dpi, alpha=False)
            image = target.new_page(width=page.rect.width, height=page.rect.height)
            image.insert_image(image.rect, stream=pixmap.tobytes('jpg', jpg_quality=75))
        return target.tobytes(garbage=3, deflate=True)


def printed_pages(raw: bytes, category: str) -> list[str] | None:
    """The text of a digital PDF, a few KB instead of megabytes of layout and fonts. None means send the PDF:
    scans, pages with little text, fillable forms, notes, pages that are mostly a picture, and bank statements
    (an empty debit or credit cell only shows in the layout)."""
    if category in ('passport', 'bank_statement'):
        return None
    pages = []
    with pymupdf.open(stream=raw, filetype='pdf') as pdf:
        for page in pdf:
            text = page.get_text(sort=True).strip()
            covered = max((abs(pymupdf.Rect(info['bbox']) & page.rect) for info in page.get_image_info()), default=0)
            if len(text) < 200 or '\ufffd' in text or covered > .5 * abs(page.rect) or any(page.widgets()) or any(page.annots()):
                # A short last page of a digital document is fine as long as it holds no picture.
                if not (pages and text and not covered and '\ufffd' not in text):
                    return None
            pages.append(re.sub(r'[ \t]{3,}', '   ', text)[:20_000])
    return pages or None


def prepare_files(uploaded: dict[str, list[tuple[str, bytes]]], limit_bytes: int | None = None) -> list[SourceFile]:
    """Run after document_ingestion.normalize_uploads: inputs are PDFs or images."""
    files = []
    for category, group in uploaded.items():
        for name, raw in group:
            file_id = f'F{len(files) + 1}'
            if name.lower().endswith('.pdf'):
                # Passports keep every detail: the number and the machine-readable lines are tiny.
                data = raw if category == 'passport' else lighter_scan(raw)
                if limit_bytes and len(data) * 4 // 3 > limit_bytes:  # the limit is on the base64 size
                    data = shrink_pdf(data)
                with pymupdf.open(stream=data, filetype='pdf') as pdf:
                    pages = len(pdf)
                files.append(SourceFile(file_id, name, category, 'application/pdf', data, pages, printed_pages(raw, category)))
            else:
                files.append(SourceFile(file_id, name, category, 'image/jpeg', _jpeg(raw), 1))
    return files


def batches(files: list[SourceFile], limit_bytes: int, max_files: int | None = None) -> list[list[SourceFile]]:
    """Requests of at most max_files files and limit_bytes, in upload order; a file is never split."""
    groups: list[list[SourceFile]] = []
    size = 0
    for item in files:
        encoded = sum(map(len, item.printed)) if item.printed else len(item.data) * 4 // 3
        if groups and size + encoded <= limit_bytes and (max_files is None or len(groups[-1]) < max_files):
            groups[-1].append(item)
            size += encoded
        else:
            groups.append([item])
            size = encoded
    return groups


def parts(batch: list[SourceFile]) -> list[dict]:
    result = []
    for item in batch:
        unit = 'page' if item.pages == 1 else 'pages'
        result.append({'text': f'File {item.file_id} (upload slot: {item.category}, {item.pages} {unit})'})
        if item.printed:
            result.append({'text': '\n'.join(f'[File {item.file_id}, page {number}, printed text]\n{text}' for number, text in enumerate(item.printed, 1))})
            continue
        part = {'inlineData': {'mimeType': item.mime, 'data': base64.b64encode(item.data).decode()}}
        if level := scan_resolution():
            # Files sent as PDF or image (text PDFs go as printed text above). Off unless set, until measured.
            part['mediaResolution'] = {'level': level}
        result.append(part)
    return result


def scan_resolution() -> str | None:
    """GEMINI_SCAN_RESOLUTION = low, medium, high or ultra_high (Gemini 3 per-part setting); empty keeps Google's default."""
    from settings import setting
    value = (setting('GEMINI_SCAN_RESOLUTION', '') or '').strip().lower()
    return f'MEDIA_RESOLUTION_{value.upper()}' if value in ('low', 'medium', 'high', 'ultra_high') else None

import base64
from io import BytesIO

import pymupdf
from PIL import Image

from gemini_extraction import payload


def png(width, height):
    output = BytesIO()
    Image.new('RGB', (width, height), 'white').save(output, format='PNG')
    return output.getvalue()


def one_line_pdf(text, pages=1):
    with pymupdf.open() as document:
        for _ in range(pages):
            document.new_page().insert_text((72, 72), text)
        return document.tobytes()


def test_large_image_is_downscaled_to_2048_long_side():
    [item] = payload.prepare_files({'passport': [('scan.png', png(4000, 3000))]})
    with Image.open(BytesIO(item.data)) as image:
        assert max(image.size) == 2048 and image.format == 'JPEG'
    assert (item.file_id, item.mime, item.pages, item.category) == ('F1', 'image/jpeg', 1, 'passport')


def test_small_image_keeps_its_size():
    [item] = payload.prepare_files({'hotel': [('small.png', png(800, 600))]})
    with Image.open(BytesIO(item.data)) as image:
        assert image.size == (800, 600)


def test_pdf_text_is_kept_per_page_and_pdf_sent_unchanged():
    raw = one_line_pdf('Booking reference ABC123 for two nights', pages=2)
    [item] = payload.prepare_files({'hotel': [('booking.pdf', raw)]})
    assert item.data == raw and item.mime == 'application/pdf' and item.pages == 2
    assert 'ABC123' in item.page_text(1) and 'ABC123' in item.page_text(2)


def test_scans_are_not_ocrd_unless_enabled(monkeypatch):
    calls = []
    monkeypatch.setattr(payload, '_ocr_text', lambda image: calls.append(1) or 'OCR TEXT')
    monkeypatch.setattr(payload, '_ocr_enabled', lambda: False)
    [item] = payload.prepare_files({'passport': [('scan.png', png(800, 600))]})
    assert item.page_text(1) == '' and calls == []


def test_page_text_falls_back_to_local_ocr_only_when_asked(monkeypatch):
    calls = []
    monkeypatch.setattr(payload, '_ocr_text', lambda image: calls.append(1) or 'OCR TEXT')
    monkeypatch.setattr(payload, '_ocr_enabled', lambda: True)
    [item] = payload.prepare_files({'passport': [('scan.png', png(800, 600))]})
    assert calls == []
    assert item.page_text(1) == 'OCR TEXT' and item.page_text(1) == 'OCR TEXT'
    assert calls == [1]


def test_file_ids_follow_upload_order():
    files = payload.prepare_files({'passport': [('a.png', png(10, 10))], 'hotel': [('b.png', png(10, 10)), ('c.png', png(10, 10))]})
    assert [(item.file_id, item.filename) for item in files] == [('F1', 'a.png'), ('F2', 'b.png'), ('F3', 'c.png')]


def fake(file_id, size):
    return payload.SourceFile(file_id, file_id + '.pdf', 'hotel', 'application/pdf', b'x' * size, 1)


def test_one_batch_when_it_fits_and_files_never_split():
    # The limit applies to the base64-encoded request size (4/3 of the raw bytes).
    mb = 1024 * 1024
    three = [fake(f'F{i}', 4 * mb) for i in range(1, 4)]
    assert [[item.file_id for item in batch] for batch in payload.batches(three, 18 * mb)] == [['F1', 'F2', 'F3']]
    four = three + [fake('F4', 4 * mb)]
    assert [[item.file_id for item in batch] for batch in payload.batches(four, 18 * mb)] == [['F1', 'F2', 'F3'], ['F4']]


def test_parts_label_each_file_before_its_data():
    item = payload.SourceFile('F1', 'p.pdf', 'passport', 'application/pdf', b'%PDF', 2)
    parts = payload.parts([item])
    assert parts[0] == {'text': 'File F1 (upload slot: passport, 2 pages)'}
    assert parts[1] == {'inlineData': {'mimeType': 'application/pdf', 'data': base64.b64encode(b'%PDF').decode()}}


def test_pdf_is_shrunk_when_its_base64_size_exceeds_the_limit(monkeypatch):
    calls = []
    monkeypatch.setattr(payload, 'shrink_pdf', lambda raw: calls.append(len(raw)) or raw)
    raw = one_line_pdf('x')
    payload.prepare_files({'bank_statement': [('b.pdf', raw)]}, limit_bytes=len(raw) * 4 // 3 - 1)
    payload.prepare_files({'bank_statement': [('b.pdf', raw)]}, limit_bytes=len(raw) * 4 // 3 + 1)
    assert calls == [len(raw)]

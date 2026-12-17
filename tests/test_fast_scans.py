"""Slow OCR is skipped only where Gemini reads the same scans, and runs when Gemini fails."""
from io import BytesIO

import pymupdf
import pytest
from PIL import Image

import gemini_extraction
import hr_extractor
import narrative_reviewer.packet as packet_module
import offline_ocr
import review_pipeline


def scan(pages=1, size=(300, 400), noise=False):
    with pymupdf.open() as document:
        for _ in range(pages):
            image = Image.effect_noise(size, 90).convert('RGB') if noise else Image.new('RGB', size, 'white')
            buffer = BytesIO(); image.save(buffer, 'PNG')
            page = document.new_page(); page.insert_image(page.rect, stream=buffer.getvalue())
        return document.tobytes()


@pytest.mark.parametrize('status,expected', [('completed', 0), ('timeout', 0), ('unavailable', 1)])
def test_employment_scans_are_read_locally_only_when_gemini_fails_quickly(monkeypatch, status, expected):
    calls = []
    monkeypatch.setattr(offline_ocr, 'arabic_image_lines', lambda raw: calls.append(1) or [])
    monkeypatch.setattr(review_pipeline, 'exchange_rates', lambda: None)
    monkeypatch.setattr(gemini_extraction, 'start_extraction', lambda *a, **k: object())
    monkeypatch.setattr(gemini_extraction, 'finish_extraction', lambda p, d, r=None: dict(status=status, model='m', documents=[]))
    review_pipeline.review_documents({'employment': [('register.pdf', scan())]}, gemini={})
    assert len(calls) == expected


def test_nothing_sent_to_gemini_means_one_full_local_reading(monkeypatch):
    calls = []
    monkeypatch.setattr(offline_ocr, 'arabic_image_lines', lambda raw: calls.append(1) or [])
    monkeypatch.setattr(review_pipeline, 'exchange_rates', lambda: None)
    monkeypatch.setattr(gemini_extraction, 'start_extraction', lambda *a, **k: dict(status='daily_limit', model='m', documents=[]))
    monkeypatch.setattr(gemini_extraction, 'finish_extraction', lambda p, d, r=None: p)
    review_pipeline.review_documents({'employment': [('register.pdf', scan())]}, gemini={})
    assert len(calls) == 1


def test_scanned_employment_values_are_always_provisional():
    """The reason skipping is safe: no rule accepts these values."""
    line = lambda text, x, y: dict(text=text, page=1, confidence=.99, method='local_arabic_ocr', region_normalized=[x, y, x + .1, y + .01])
    record = hr_extractor.parse_hr_lines([line('leave request', .4, .05), line('01/05/2027', .6, .2), line('10/05/2027', .2, .2)], 'a.pdf')
    assert record['fields'] and all(field['status'] != 'extracted' for field in record['fields'])


def test_heavy_scans_are_shrunk_to_fit_and_never_read_with_ocr(monkeypatch):
    monkeypatch.setattr(packet_module, '_bilingual_lines', lambda raw: pytest.fail('OCR must not run'))
    heavy = scan(2, (1700, 2200), noise=True)
    assert len(heavy) > 800_000
    light = packet_module._lighter_scan(heavy)
    with pymupdf.open(stream=light, filetype='pdf') as document:
        assert len(document) == 2 and len(light) < len(heavy)
    packet = packet_module.build_packet({'supporting': [('contract.pdf', heavy)]}, visual_scans=True)
    assert len(packet['attachments']) == 1 and packet['documents'][0]['context_mode'] == 'pdf_visual'


def test_pdf_with_text_is_never_re_encoded():
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), 'Readable text')
        raw = document.tobytes() + b'\n%' + b'0' * 500_000
    assert packet_module._lighter_scan(raw) == raw

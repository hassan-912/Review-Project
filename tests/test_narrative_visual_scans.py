from io import BytesIO

import pymupdf
from PIL import Image

import offline_ocr
from narrative_reviewer import packet as packet_module


def scanned_pdf():
    image = BytesIO()
    Image.new('RGB', (400, 300), 'white').save(image, format='PNG')
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_image(page.rect, stream=image.getvalue())
        return document.tobytes()


def test_scans_are_attached_without_local_ocr(monkeypatch):
    def no_ocr(*args, **kwargs):
        raise AssertionError('local OCR must not run when scans are sent to Gemini')
    monkeypatch.setattr(offline_ocr, 'image_lines', no_ocr)
    monkeypatch.setattr(offline_ocr, 'arabic_image_lines', no_ocr)
    raw = scanned_pdf()
    built = packet_module.build_packet({'supporting': [('family-record.pdf', raw)]}, visual_scans=True)
    [document] = built['documents']
    assert document['context_mode'] == 'pdf_visual' and len(built['attachments']) == 1


def test_without_permission_scans_still_use_local_ocr(monkeypatch):
    calls = []
    monkeypatch.setattr(offline_ocr, 'image_lines', lambda raw: calls.append('en') or [])
    monkeypatch.setattr(offline_ocr, 'arabic_image_lines', lambda raw: calls.append('ar') or [])
    packet_module.build_packet({'supporting': [('family-record.pdf', scanned_pdf())]}, visual_scans=False)
    assert 'en' in calls


def test_scans_over_the_inline_budget_fall_back_to_local_ocr(monkeypatch):
    calls = []
    monkeypatch.setattr(offline_ocr, 'image_lines', lambda raw: calls.append('en') or [])
    monkeypatch.setattr(offline_ocr, 'arabic_image_lines', lambda raw: [])
    monkeypatch.setattr(packet_module, 'VISUAL_BUDGET', 10)
    packet_module.build_packet({'supporting': [('family-record.pdf', scanned_pdf())]}, visual_scans=True)
    assert calls == ['en']

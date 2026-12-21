"""Schengen one box: Gemini says what every file is and reads it; nothing is read locally."""
import pymupdf
import pytest

import gemini_extraction
import review_pipeline
import uploads
from gemini_extraction.validate import misfiled


def pdf(text='Page'):
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), text)
        return document.tobytes()


GEMINI = dict(client=1, session=2, attempt_id='a', on_wait=None)


@pytest.fixture
def no_local(monkeypatch):
    def never(*args, **kwargs):
        raise AssertionError('nothing may be read locally in the one box')
    monkeypatch.setattr(review_pipeline, 'extract_documents', never)
    monkeypatch.setattr(review_pipeline, 'extract_booking_costs', never)
    monkeypatch.setattr(review_pipeline, 'exchange_rates', lambda: None)


def gemini(monkeypatch, finish):
    sent = {}
    def start(uploaded, **kwargs):
        sent['uploaded'] = uploaded
        return 'pending'
    monkeypatch.setattr(gemini_extraction, 'start_extraction', start)
    monkeypatch.setattr(gemini_extraction, 'finish_extraction', lambda pending, data, reread=None: finish(data))
    return sent


def test_files_are_sorted_by_what_gemini_found_and_nothing_is_read_locally(no_local, monkeypatch):
    def finish(data):
        data.passport.passport_number = 'A12345678'
        return {'status': 'completed', 'model': 'm', 'requests_left': 3, 'resets_at': None, 'documents': [
            {'filename': 'scan1.pdf', 'doc_type': 'passport', 'pages': [1]},
            {'filename': 'scan1.pdf', 'doc_type': 'insurance', 'pages': [2]},
            {'filename': 'b.pdf', 'doc_type': 'hotel_booking', 'pages': [1]}]}
    sent = gemini(monkeypatch, finish)
    files = [('scan1.pdf', pdf('a')), ('b.pdf', pdf('b')), ('c.pdf', pdf('c'))]
    result = review_pipeline.review_documents({'unsorted': files}, gemini=GEMINI)
    assert list(sent['uploaded']) == ['unsorted']
    sources = {category: [name for name, _ in group] for category, group in result['source_files'].items()}
    # A file holding several documents goes under its first one; a file Gemini found nothing in is supporting.
    assert sources == {'passport': ['scan1.pdf'], 'hotel': ['b.pdf'], 'supporting': ['c.pdf']}
    assert result['extraction'].passport.passport_number == 'A12345678'
    assert result['extraction_engine'] == 'gemini'


@pytest.mark.parametrize('status', ['daily_limit', 'timeout', 'unavailable', 'blocked_free_tier'])
def test_no_gemini_reading_means_no_review_and_no_half_report(no_local, monkeypatch, status):
    gemini(monkeypatch, lambda data: {'status': status, 'model': 'm', 'documents': []})
    with pytest.raises(uploads.ReviewNotRead) as raised:
        review_pipeline.review_documents({'unsorted': [('a.pdf', pdf())]}, gemini=GEMINI)
    assert raised.value.status['status'] == status


def test_nothing_sent_to_gemini_means_no_review(no_local, monkeypatch):
    monkeypatch.setattr(gemini_extraction, 'start_extraction', lambda uploaded, **kwargs: {'status': 'daily_limit', 'model': 'm'})
    with pytest.raises(uploads.ReviewNotRead):
        review_pipeline.review_documents({'unsorted': [('a.pdf', pdf())]}, gemini=GEMINI)
    with pytest.raises(uploads.ReviewNotRead):
        review_pipeline.review_documents({'unsorted': [('a.pdf', pdf())]}, gemini=None)


def test_the_one_box_is_allowed_for_schengen_only():
    assert 'unsorted' in uploads.allowed_upload_categories('schengen', 'tourism')
    assert 'unsorted' not in uploads.allowed_upload_categories('usa', None)


def test_one_box_files_are_main_documents_for_gemini():
    from gemini_extraction.client import PRIORITY
    from gemini_extraction.service import ESSENTIAL
    assert 'unsorted' in PRIORITY and 'unsorted' in ESSENTIAL


def test_a_contract_gemini_calls_a_hotel_booking_is_set_aside_in_the_one_box():
    class Doc:
        category, doc_type, fields = 'unsorted', 'hotel_booking', {'hotel_name': 1}
    assert misfiled(Doc())

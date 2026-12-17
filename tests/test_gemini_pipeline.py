import pymupdf
import pytest

import gemini_extraction
import review_pipeline
from extractor import VisaDocumentExtraction


def pdf():
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), 'Passport page')
        return document.tobytes()


@pytest.fixture
def pipeline(monkeypatch):
    seen = {}
    monkeypatch.setattr(review_pipeline, 'extract_documents',
                        lambda uploaded, **kwargs: VisaDocumentExtraction(extraction_mode='local'))
    real = review_pipeline.run_validation
    def validate(data):
        seen['passport_number'] = data.passport.passport_number
        return real(data)
    monkeypatch.setattr(review_pipeline, 'run_validation', validate)
    monkeypatch.setattr(review_pipeline, 'exchange_rates', lambda: None)
    return seen


def run(gemini):
    return review_pipeline.review_documents({'passport': [('p.pdf', pdf())]}, gemini=gemini)


def fake_gemini(monkeypatch, finish, order=None):
    def start(uploaded, **kwargs):
        assert set(kwargs) == {'client', 'session', 'attempt_id', 'on_wait'} and 'passport' in uploaded
        if order is not None: order.append('gemini sent')
        return 'pending'
    def done(pending, data, reread=None):
        assert pending == 'pending'
        if order is not None: order.append('gemini collected')
        return finish(data)
    monkeypatch.setattr(gemini_extraction, 'start_extraction', start)
    monkeypatch.setattr(gemini_extraction, 'finish_extraction', done)


def test_gemini_result_replaces_local_values_before_validation(pipeline, monkeypatch):
    def finish(data):
        data.passport.passport_number = 'A12345678'
        return {'status': 'completed', 'model': 'gemini-3.8-flash', 'documents': [], 'requests_left': 19, 'resets_at': None}
    fake_gemini(monkeypatch, finish)
    result = run(dict(client=1, session=2, attempt_id='a', on_wait=None))
    assert pipeline['passport_number'] == 'A12345678'
    assert result['extraction_engine'] == 'gemini' and result['gemini_extraction']['requests_left'] == 19


@pytest.mark.parametrize('status', ['unavailable', 'daily_limit', 'blocked_free_tier', 'not_ready'])
def test_gemini_problems_fall_back_to_local_and_are_reported(pipeline, monkeypatch, status):
    fake_gemini(monkeypatch, lambda data: {'status': status, 'model': 'm', 'documents': []})
    result = run(dict(client=1, session=2, attempt_id='a', on_wait=None))
    assert result['extraction_engine'] == 'local' and result['gemini_extraction']['status'] == status
    assert pipeline['passport_number'] is None


def test_no_gemini_argument_means_today_s_local_path(pipeline, monkeypatch):
    def never(*args, **kwargs):
        raise AssertionError('Gemini must not run')
    monkeypatch.setattr(gemini_extraction, 'run_extraction', never)
    monkeypatch.setattr(gemini_extraction, 'start_extraction', never)
    result = run(None)
    assert result['extraction_engine'] == 'local' and result['gemini_extraction'] is None


def test_gemini_is_sent_before_the_local_reading_and_collected_after(pipeline, monkeypatch):
    """Network time overlaps the slow local OCR instead of adding to it."""
    order = []
    def local(uploaded, **kwargs):
        order.append('local reading')
        return VisaDocumentExtraction(extraction_mode='local')
    monkeypatch.setattr(review_pipeline, 'extract_documents', local)
    fake_gemini(monkeypatch, lambda data: {'status': 'timeout', 'model': 'm', 'documents': []}, order)
    result = run(dict(client=1, session=2, attempt_id='a', on_wait=None))
    # The time is already spent, so no second, slow local reading is started.
    assert order == ['gemini sent', 'local reading', 'gemini collected']
    assert result['extraction_engine'] == 'local' and result['gemini_extraction']['status'] == 'timeout'

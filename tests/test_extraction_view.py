from datetime import datetime, timezone

import pytest
from streamlit.testing.v1 import AppTest

import extraction_view


def field(name, value, confidence, reasons=(), page=1, quote=None):
    return dict(doc_key='F1:1', field=name, value=value, normalized=value, confidence=confidence,
                reasons=list(reasons), page=page, quote=quote, box=None)


STATUS = {'status': 'completed', 'model': 'gemini-3.8-flash', 'requests_left': 18, 'resets_at': None, 'documents': [
    dict(doc_key='F1:1', file_id='F1', filename='passport.jpg', category='passport', doc_type='passport', pages=[1], language='en',
         fields={'passport_number': field('passport_number', 'A12345678', 'high', ['confirmed by the MRZ check digits']),
                 'date_of_birth': field('date_of_birth', '31/02/1990', 'low', ['"31/02/1990" could not be read as a day/month/year date']),
                 'surname': field('surname', 'حسن', 'medium')}, extras={})]}


def app(status, lang):
    def script(status, lang):
        from extraction_view import render_extracted_data
        render_extracted_data({'gemini_extraction': status, 'source_files': {}}, lang)
    return AppTest.from_function(script, args=(status, lang), default_timeout=20).run()


@pytest.mark.parametrize('lang,heading,check', [('en', 'Extracted data', 'Check'), ('ar', 'البيانات المستخرجة', 'تحقق')])
def test_panel_lists_documents_and_confidence_labels_in_english_and_arabic(lang, heading, check):
    at = app(STATUS, lang)
    assert not at.exception
    assert at.subheader[0].value == heading
    # An expander with an icon is reported as a status container by AppTest.
    labels = [getattr(child, 'label', '') for child in at.main.children.values()]
    assert any('passport.jpg' in label for label in labels)
    table = at.dataframe[0].value
    assert table.iloc[0][table.columns[2]] == check  # low rows first


def test_low_confidence_reasons_are_shown_and_counted():
    at = app(STATUS, 'en')
    table = at.dataframe[0].value
    assert 'could not be read' in table.iloc[0][table.columns[5]]
    assert table.iloc[2][table.columns[5]] == ''  # high rows need no reason
    assert any('1 value(s) need checking' in warning.value for warning in at.warning)
    assert any('gemini-3.8-flash' in caption.value for caption in at.caption)


@pytest.mark.parametrize('status,text', [('unavailable', 'local reading was used'), ('blocked_free_tier', 'free tier'),
                                         ('daily_limit', 'used up'), ('not_ready', 'database update')])
def test_local_fallback_notices(status, text):
    at = app({'status': status, 'model': 'm', 'documents': [], 'resets_at': '2026-11-18T08:00:00+00:00'}, 'en')
    assert text in at.warning[0].value and not at.dataframe


def test_no_gemini_status_renders_nothing():
    at = app(None, 'en')
    assert not at.subheader and not at.warning


def test_requests_left_counter_text(monkeypatch):
    import gemini_gate
    monkeypatch.setattr(gemini_gate, 'requests_left',
                        lambda model: dict(left_today=14, limit=20, resets_at=datetime(2026, 11, 18, 8, tzinfo=timezone.utc)))
    import settings
    import gemini_usage
    monkeypatch.setattr(gemini_usage, 'setting', lambda name, default='': {'GEMINI_BILLING_TIER': 'paid'}.get(name, default))
    monkeypatch.setattr(settings, 'setting', lambda name, default='': {'GEMINI_API_KEY': 'k', 'GEMINI_BILLING_TIER': 'paid'}.get(name, default))
    extraction_view._requests_left.clear()
    def script():
        from extraction_view import render_requests_left
        render_requests_left('en')
    at = AppTest.from_function(script, default_timeout=20).run()
    texts = [caption.value for caption in at.caption]
    assert any('14 / 20' in text and 'gemini-3.8-flash' in text and '10:00 Cairo' in text for text in texts)


def test_status_message_resets_in_cairo_time():
    message = extraction_view.status_message({'status': 'daily_limit', 'resets_at': '2026-11-18T08:00:00+00:00'}, 'en')
    assert '18 Nov 10:00 Cairo' in message

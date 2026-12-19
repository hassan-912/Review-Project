"""A broken upload must never lose the main documents, nor look like a clean review."""
import pytest

from gemini_extraction.client import request_groups
from gemini_extraction.payload import SourceFile
from gemini_extraction.service import incomplete
from test_gemini_extraction_client import PASSPORT, gemini_reply, paid, streamed  # noqa: F401


def source(number, category, size, printed=None):
    return SourceFile(f'F{number}', f'{number}.pdf', category, 'application/pdf', b'x' * size, 1, printed)


def test_digital_documents_and_passport_travel_together_without_the_scans():
    files = [source(1, 'supporting', 900_000), source(2, 'employment', 1_100_000), source(3, 'passport', 270_000),
             source(4, 'flight', 9, ['text']), source(5, 'visa_form', 9, ['text']), source(6, 'employment', 1_100_000)]
    assert [[item.file_id for item in group] for group in request_groups(files)] == [['F5', 'F4', 'F3'], ['F2'], ['F6'], ['F1']]


@pytest.mark.parametrize('status,expected', [
    (None, False), (dict(status='completed', missed=['invoice.pdf'], essential_files=['p.pdf']), False),
    (dict(status='completed', missed=['p.pdf'], essential_files=['p.pdf']), True), (dict(status='timeout'), True),
    (dict(status='not_configured'), False),
    # Gemini was set up but did not read the file: the local reader alone misses most problems.
    (dict(status='blocked_free_tier'), True), (dict(status='daily_limit'), True), (dict(status='not_ready'), True)])
def test_a_review_without_a_main_document_is_incomplete(status, expected):
    assert incomplete(status) is expected


@pytest.mark.parametrize('lang,text', [('en', 'NOT complete'), ('ar', 'غير مكتملة')])
def test_an_unread_passport_is_shown_instead_of_no_errors(lang, text):
    from streamlit.testing.v1 import AppTest
    def page(lang):
        from extraction_view import render_incomplete
        from report_view import render_findings
        result = dict(gemini_extraction=dict(status='completed', missed=['p.pdf'], essential_files=['p.pdf']))
        render_incomplete(result, lang)
        render_findings([], result, lang)
    at = AppTest.from_function(page, args=(lang,), default_timeout=20).run()
    assert not at.exception and text in at.error[0].value and 'p.pdf' in at.error[0].value and not at.info


def test_extra_papers_do_not_hold_the_report(paid, monkeypatch):
    import json, threading, time
    import httpx
    from gemini_extraction import client
    monkeypatch.setattr(client, 'EXTRA_PAPERS_S', .3)
    hold = threading.Event()
    def handler(request):
        if 'passport' in json.loads(request.content)['contents'][0]['parts'][0]['text']:
            return streamed(gemini_reply([PASSPORT]))
        hold.wait(5)
        return streamed(gemini_reply([]))
    files = [source(1, 'passport', 10), source(2, 'supporting', 10)]
    started = time.monotonic()
    reply = client.extract(files, lambda usage: None, transport=httpx.MockTransport(handler), deadline=started + 60)
    hold.set()
    assert time.monotonic() - started < 3 and reply.lost == ['F2'] and len(reply.documents) == 1 and not reply.timed_out

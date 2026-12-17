import json

import httpx
import pytest

import gemini_usage
from gemini_extraction import client as extraction
from gemini_extraction.payload import SourceFile

PAID = {'GEMINI_API_KEY': 'test-key', 'GEMINI_BILLING_TIER': 'paid', 'GEMINI_EXTRACTION_MODEL': 'gemini-3.8-flash'}


@pytest.fixture
def paid(monkeypatch):
    values = dict(PAID)
    lookup = lambda name, default='': values.get(name, default)
    monkeypatch.setattr(extraction, 'setting', lookup)
    monkeypatch.setattr(gemini_usage, 'setting', lookup)
    return values


def files():
    return [SourceFile('F1', 'passport.pdf', 'passport', 'application/pdf', b'%PDF-1', 2),
            SourceFile('F2', 'hotel.jpg', 'hotel', 'image/jpeg', b'\xff\xd8', 1)]


def gemini_reply(documents, unreadable=()):
    text = json.dumps({'documents': documents, 'unreadable': list(unreadable)})
    return {'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': text}]}}],
            'usageMetadata': {'promptTokenCount': 900, 'candidatesTokenCount': 300, 'thoughtsTokenCount': 20, 'cachedContentTokenCount': 0}}


def streamed(payload, status=200):
    """Extraction reads replies as a stream of server-sent events."""
    if status != 200:
        return httpx.Response(status, json=payload)
    return httpx.Response(200, content=('data: ' + json.dumps(payload) + '\r\n\r\n').encode(),
                          headers={'content-type': 'text/event-stream'})


PASSPORT = {'file_id': 'F1', 'pages': [1], 'doc_type': 'passport', 'language': 'en',
            'fields': [{'name': 'passport_number', 'value': 'A12345678', 'page': 1, 'quote': 'Passport No. A12345678'}]}


def run(handler, usage=None):
    return extraction.extract(files(), (usage if usage is not None else []).append, transport=httpx.MockTransport(handler))


def test_request_has_every_file_schema_and_extraction_model(paid):
    seen = []
    def handler(request):
        seen.append(request)
        return streamed(gemini_reply([PASSPORT]))
    reply = run(handler)
    [request] = seen
    body = json.loads(request.content)
    assert request.url.path.endswith('/gemini-3.8-flash:streamGenerateContent') and request.headers['x-goog-api-key'] == 'test-key'
    assert sum('inlineData' in part for part in body['contents'][0]['parts']) == 2
    assert body['generationConfig']['thinkingConfig'] == {'thinkingLevel': 'LOW'}
    assert body['generationConfig']['responseMimeType'] == 'application/json'
    assert 'documents' in body['generationConfig']['responseJsonSchema']['properties']
    assert reply.documents[0].fields[0].value == 'A12345678'


def test_extraction_thinking_is_independent_of_review(paid):
    paid.update(GEMINI_EXTRACTION_THINKING_LEVEL=' medium ', GEMINI_REVIEW_THINKING_LEVEL='HIGH')
    def handler(request):
        config = json.loads(request.content)['generationConfig']
        assert config['thinkingConfig'] == {'thinkingLevel': 'MEDIUM'}
        return streamed(gemini_reply([PASSPORT]))
    run(handler)


def test_invalid_thinking_stops_before_sending_files(paid):
    paid['GEMINI_EXTRACTION_THINKING_LEVEL'] = 'typo'
    with pytest.raises(ValueError, match='GEMINI_EXTRACTION_THINKING_LEVEL'):
        run(lambda request: pytest.fail('Unexpected Gemini request'))


def test_reply_with_unknown_file_id_is_rejected(paid):
    with pytest.raises(extraction.ExtractionUnavailable):
        run(lambda request: streamed(gemini_reply([{**PASSPORT, 'file_id': 'F9'}])))


def test_unknown_field_names_are_dropped_not_fatal(paid):
    document = {**PASSPORT, 'fields': PASSPORT['fields'] + [{'name': 'check_in', 'value': '21/11/2026'}]}
    reply = run(lambda request: streamed(gemini_reply([document])))
    assert [reading.name for reading in reply.documents[0].fields] == ['passport_number']
    assert 'check_in' in reply.limitations[0] and 'passport.pdf' in reply.limitations[0]


def test_usage_is_recorded_before_validation_fails(paid):
    usage = []
    broken = gemini_reply([PASSPORT])
    broken['candidates'][0]['content']['parts'][0]['text'] = '{"documents": "not a list"}'
    with pytest.raises(extraction.ExtractionUnavailable):
        run(lambda request: streamed(broken), usage)
    assert usage[0]['input_tokens'] == 900


def test_cut_off_reply_is_unavailable(paid):
    reply = gemini_reply([PASSPORT])
    reply['candidates'][0]['finishReason'] = 'MAX_TOKENS'
    with pytest.raises(extraction.ExtractionUnavailable):
        run(lambda request: streamed(reply))


def test_free_tier_sends_nothing(paid):
    paid['GEMINI_BILLING_TIER'] = ''
    calls = []
    with pytest.raises(ValueError, match='gemini_free_tier_blocked'):
        run(lambda request: calls.append(request) or httpx.Response(200, json={}))
    assert calls == []


def test_pages_outside_the_file_are_clamped(paid):
    document = {**PASSPORT, 'pages': [1, 7]}
    reply = run(lambda request: streamed(gemini_reply([document])))
    assert reply.documents[0].pages == [1]


def test_files_are_split_into_parallel_requests_and_partial_failures_keep_the_rest(paid):
    paid['GEMINI_FILES_PER_REQUEST'] = '1'
    def handler(request):
        body = json.loads(request.content)
        labels = [part['text'] for part in body['contents'][0]['parts'] if part.get('text', '').startswith('File ')]
        if labels == ['File F2 (upload slot: hotel, 1 page)']:
            return streamed({'error': {}}, status=400)
        return streamed(gemini_reply([PASSPORT]))
    usage = []
    reply = run(handler, usage)
    assert [document.file_id for document in reply.documents] == ['F1']
    assert any('hotel.jpg' in note and 'local reading was kept' in note for note in reply.limitations)
    assert len(reply.timings) == 2 and len(usage) == 2


def test_all_requests_failing_is_unavailable(paid):
    with pytest.raises(extraction.ExtractionUnavailable):
        run(lambda request: streamed({'error': {}}, status=400))

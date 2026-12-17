"""Flash-Lite sometimes ends normally with an empty answer: only the empty files are asked for again, once."""
import json

from test_gemini_extraction_client import PASSPORT, gemini_reply, paid, run, streamed  # noqa: F401

HOTEL = {'file_id': 'F2', 'pages': [1], 'doc_type': 'hotel_booking', 'language': 'en',
         'fields': [{'name': 'check_in', 'value': '2027-01-20', 'page': 1, 'quote': '20 Jan 2027'}]}


def answers(*replies):
    seen, queue = [], list(replies)
    def handler(request):
        seen.append(sum('inlineData' in part for part in json.loads(request.content)['contents'][0]['parts']))
        return streamed(queue.pop(0))
    return seen, handler


def test_only_empty_files_are_asked_for_again(paid):
    paid['GEMINI_EXTRACTION_MODEL'] = 'gemini-3.5-flash-lite'
    seen, handler = answers(gemini_reply([PASSPORT]), gemini_reply([HOTEL]))
    usage = []
    reply = run(handler, usage)
    assert seen == [2, 1] and reply.missed == [] and len(reply.documents) == 2 and len(usage) == 2


def test_a_file_still_empty_after_the_second_try_is_reported(paid):
    paid['GEMINI_EXTRACTION_MODEL'] = 'gemini-3.5-flash-lite'
    seen, handler = answers(gemini_reply([PASSPORT]), gemini_reply([]))
    assert run(handler).missed == ['F2'] and seen == [2, 1]


def test_models_with_few_daily_requests_are_not_asked_twice(paid):
    seen, handler = answers(gemini_reply([PASSPORT]))
    assert run(handler).missed == ['F2'] and seen == [2]


def test_answers_received_before_the_deadline_are_kept(paid):
    import threading, time
    import httpx
    from gemini_extraction import client
    from gemini_extraction.payload import SourceFile
    paid['GEMINI_FILES_PER_REQUEST'] = '1'
    hold = threading.Event()
    order = []
    def handler(request):
        text = json.loads(request.content)['contents'][0]['parts'][0]['text']
        order.append(text)
        if 'passport' in text:
            return streamed(gemini_reply([PASSPORT]))
        hold.wait(5)
        return streamed(gemini_reply([]))
    files = [SourceFile('F2', 'contract.pdf', 'supporting', 'application/pdf', b'x', 1),
             SourceFile('F1', 'passport.pdf', 'passport', 'application/pdf', b'x', 1)]
    started = time.monotonic()
    reply = client.extract(files, lambda usage: None, transport=httpx.MockTransport(handler), deadline=started + .5)
    took = time.monotonic() - started
    hold.set()
    assert took < 3 and reply.timed_out and reply.missed == ['F2'] and len(reply.documents) == 1


def test_a_cut_off_stream_means_overloaded_and_switches_model(paid):
    import httpx
    paid['GEMINI_EXTRACTION_MODEL'] = 'gemini-3.5-flash-lite'
    models = []
    def handler(request):
        models.append(request.url.path.split('/')[-1].split(':')[0])
        if len(models) == 1:  # text arrives, then the stream ends with no finish reason and no usage
            chunk = {'candidates': [{'content': {'parts': [{'text': '{"documents": [{"file_id": "F1"'}]}}]}
            return httpx.Response(200, content=('data: ' + json.dumps(chunk) + '\n\n').encode())
        return streamed(gemini_reply([PASSPORT, HOTEL]))
    reply = run(handler)
    assert models == ['gemini-3.5-flash-lite', 'gemini-3.1-flash-lite']
    assert reply.missed == [] and reply.timings[0]['model'] == 'gemini-3.1-flash-lite'

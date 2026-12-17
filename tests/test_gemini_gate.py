import httpx
import pytest

import accounts
import gemini_gate


class FakeRPC:
    def __init__(self, replies=None):
        self.replies = list(replies or [])
        self.calls = 0

    def take(self, model, purpose, rpm, rpd):
        self.calls += 1
        return self.replies.pop(0) if self.replies else {'allowed': True, 'wait_seconds': 0, 'left_today': 10}


@pytest.fixture
def rpc(monkeypatch):
    fake = FakeRPC()
    monkeypatch.setattr(accounts, 'take_gemini_request', fake.take)
    monkeypatch.setattr(gemini_gate, 'setting', lambda name, default='': default)
    return fake


def client_returning(replies):
    replies = list(replies)
    return httpx.Client(transport=httpx.MockTransport(lambda request: replies.pop(0)))


def test_waits_for_the_minute_window_then_sends(rpc):
    rpc.replies = [{'allowed': False, 'wait_seconds': 12, 'left_today': 7},
                   {'allowed': True, 'wait_seconds': 0, 'left_today': 6}]
    slept, shown = [], []
    assert gemini_gate.take_slot('gemini-3.8-flash', 'extraction', wait=slept.append, on_wait=shown.append) == 6
    assert slept == [12] and shown == [12]


def test_daily_limit_raises_with_reset_time(rpc):
    rpc.replies = [{'allowed': False, 'wait_seconds': 0, 'left_today': 0, 'resets_at': '2026-11-18T08:00:00+00:00'}]
    with pytest.raises(gemini_gate.DailyLimitReached) as error:
        gemini_gate.take_slot('gemini-3.8-flash', 'extraction', wait=lambda seconds: None)
    assert error.value.resets_at.hour == 8


def test_waiting_longer_than_the_limit_gives_up(rpc):
    rpc.replies = [{'allowed': False, 'wait_seconds': 50, 'left_today': 7}] * 3
    with pytest.raises(gemini_gate.GateTimeout):
        gemini_gate.take_slot('m', 'extraction', wait=lambda seconds: None, max_wait_s=90)


def test_retries_only_when_nothing_was_generated(rpc):
    replies = [httpx.Response(503, json={}), httpx.Response(429, json={'error': {}}),
               httpx.Response(200, json={'candidates': [{}]})]
    slept = []
    response, payload = gemini_gate.send(client_returning(replies), 'm', 'extraction', {}, 'k', wait=slept.append)
    assert response.status_code == 200 and payload['candidates'] == [{}] and payload['_timing']['sent_bytes'] == 2
    assert rpc.calls == 3 and slept == [2, 4]


def test_google_retry_delay_is_honoured(rpc):
    retry = {'error': {'details': [{'@type': 'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '7s'}]}}
    replies = [httpx.Response(429, json=retry), httpx.Response(200, json={'candidates': [{}]})]
    slept = []
    gemini_gate.send(client_returning(replies), 'm', 'extraction', {}, 'k', wait=slept.append)
    assert slept == [7]


def test_never_resends_a_response_with_usage(rpc):
    replies = [httpx.Response(500, json={'usageMetadata': {'promptTokenCount': 10}})]
    response, _ = gemini_gate.send(client_returning(replies), 'm', 'extraction', {}, 'k', wait=lambda seconds: None)
    assert response.status_code == 500 and rpc.calls == 1


def test_gives_up_after_three_attempts(rpc):
    replies = [httpx.Response(503, json={})] * 3
    response, _ = gemini_gate.send(client_returning(replies), 'm', 'extraction', {}, 'k', wait=lambda seconds: None)
    assert response.status_code == 503 and rpc.calls == 3


def test_retry_stops_when_no_retries_requested(rpc):
    replies = [httpx.Response(429, json={})]
    response, _ = gemini_gate.send(client_returning(replies), 'm', 'review', {}, 'k', wait=lambda seconds: None, attempts=1)
    assert response.status_code == 429 and rpc.calls == 1


def sse(*chunks):
    import json
    body = ''.join('data: ' + json.dumps(chunk) + '\r\n\r\n' for chunk in chunks)
    return httpx.Response(200, content=body.encode(), headers={'content-type': 'text/event-stream'})


def test_stream_joins_chunks_and_skips_thoughts(rpc):
    seen = []
    def handler(request):
        seen.append(request)
        return sse({'candidates': [{'content': {'parts': [{'text': 'plan', 'thought': True}]}}]},
                   {'candidates': [{'content': {'parts': [{'text': '{"documents":'}]}}]},
                   {'candidates': [{'content': {'parts': [{'text': ' []}'}]}, 'finishReason': 'STOP'}],
                    'usageMetadata': {'promptTokenCount': 5, 'candidatesTokenCount': 2}})
    client = httpx.Client(transport=httpx.MockTransport(handler))
    response, payload = gemini_gate.send(client, 'gemini-3.8-flash', 'extraction', {'a': 1}, 'k', stream=True, wait=lambda s: None)
    assert 'streamGenerateContent' in str(seen[0].url) and 'alt=sse' in str(seen[0].url)
    assert payload['candidates'][0] == {'finishReason': 'STOP', 'content': {'parts': [{'text': '{"documents": []}'}]}}
    assert payload['usageMetadata']['promptTokenCount'] == 5 and payload['_timing']['first_chunk_s'] is not None


def test_stream_error_status_is_retried_like_a_normal_request(rpc):
    replies = [httpx.Response(503, json={}), sse({'candidates': [{'content': {'parts': [{'text': 'x'}]}, 'finishReason': 'STOP'}]})]
    client = httpx.Client(transport=httpx.MockTransport(lambda request: replies.pop(0)))
    response, payload = gemini_gate.send(client, 'm', 'extraction', {}, 'k', stream=True, wait=lambda s: None)
    assert response.status_code == 200 and rpc.calls == 2


DAILY = {'error': {'details': [{'@type': 'type.googleapis.com/google.rpc.QuotaFailure',
                                'violations': [{'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'}]},
                               {'@type': 'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '40s'}]}}


def test_googles_daily_refusal_stops_at_once_and_is_remembered(rpc):
    slept = []
    with pytest.raises(gemini_gate.DailyLimitReached) as error:
        gemini_gate.send(client_returning([httpx.Response(429, json=DAILY)]), 'm', 'extraction', {}, 'key', wait=slept.append)
    assert slept == [] and rpc.calls == 1
    # The local counter may still say requests are left; the next review must not try again today.
    left = gemini_gate.requests_left('m')
    assert left['left_today'] == 0 and left['resets_at'] == error.value.resets_at
    assert gemini_gate.requests_left('other')['left_today'] == 20


def test_daily_refusal_is_forgotten_after_the_reset():
    from datetime import datetime, timedelta, timezone
    gemini_gate._refused_until['m'] = datetime.now(timezone.utc) - timedelta(seconds=1)
    assert gemini_gate.requests_left('m')['left_today'] == 20

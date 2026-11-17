"""Shared Gemini request limits and the only safe retry: when Google generated nothing.

Every HTTP attempt takes one slot from the database-backed counter (public.take_gemini_request),
so per-minute and per-day limits hold across all staff and server workers.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime

import httpx

import accounts
from settings import setting

GEMINI_URL = 'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
BACKOFF = (2, 4, 8)


class DailyLimitReached(Exception):
    def __init__(self, resets_at: datetime | None):
        super().__init__('gemini_daily_limit')
        self.resets_at = resets_at


class GateTimeout(Exception):
    """The per-minute window stayed full for longer than the caller is willing to wait."""


def _limit(name: str, default: int) -> int:
    value = int(setting(name, str(default)) or default)
    if value < 1:
        raise ValueError(f'{name} must be positive')
    return value


def limits() -> tuple[int, int]:
    return _limit('GEMINI_RPM', 5), _limit('GEMINI_RPD', 20)


def _when(value) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def take_slot(model: str, purpose: str, *, wait=None, on_wait=None, max_wait_s: int = 90) -> int:
    """Reserve one request; wait out the per-minute window. Returns requests left today."""
    wait = wait or time.sleep
    rpm, rpd = limits()
    waited = 0
    while True:
        reply = accounts.take_gemini_request(model, purpose, rpm, rpd)
        if reply.get('allowed'):
            return int(reply.get('left_today', 0))
        if int(reply.get('left_today', 0)) <= 0:
            raise DailyLimitReached(_when(reply.get('resets_at')))
        seconds = max(1, int(reply.get('wait_seconds') or 1))
        if waited + seconds > max_wait_s:
            raise GateTimeout(f'Gemini per-minute limit still full after {waited}s')
        if on_wait:
            on_wait(seconds)
        wait(seconds)
        waited += seconds


def requests_left(model: str) -> dict:
    _, rpd = limits()
    reply = accounts.gemini_requests_left(model, rpd)
    return dict(left_today=int(reply.get('left_today', 0)), limit=rpd, resets_at=_when(reply.get('resets_at')))


def _retry_delay(payload: dict, attempt: int) -> int:
    for detail in (payload.get('error') or {}).get('details') or []:
        if str(detail.get('@type', '')).endswith('RetryInfo'):
            match = re.fullmatch(r'(\d+(?:\.\d+)?)s', str(detail.get('retryDelay', '')))
            if match:
                return max(1, round(float(match.group(1))))
    return BACKOFF[min(attempt, len(BACKOFF) - 1)]


def _json(response: httpx.Response) -> dict:
    if len(response.content) > 2_000_000:
        raise ValueError('Gemini response exceeds the safe size')
    try:
        payload = response.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


STREAM_URL = 'https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse'
MAX_STREAM_SECONDS = 600
MAX_STREAM_BYTES = 2_000_000


def _collect_stream(response: httpx.Response, started: float) -> dict:
    """Join server-sent chunks into the same shape as a generateContent reply, plus timings."""
    texts, finish, usage, first, size = [], None, None, None, 0
    for line in response.iter_lines():
        if not line.startswith('data:'):
            continue
        if first is None:
            first = time.monotonic() - started
        if time.monotonic() - started > MAX_STREAM_SECONDS:
            raise httpx.ReadTimeout('Gemini stream exceeded its total time limit')
        try:
            chunk = json.loads(line[5:].strip())
        except ValueError:
            continue
        candidate = (chunk.get('candidates') or [{}])[0]
        for part in (candidate.get('content') or {}).get('parts') or []:
            if part.get('text') and not part.get('thought'):
                texts.append(part['text'])
                size += len(part['text'])
        if size > MAX_STREAM_BYTES:
            raise ValueError('Gemini response exceeds the safe size')
        finish = candidate.get('finishReason') or finish
        usage = chunk.get('usageMetadata') or usage
    payload = {'_timing': {'first_chunk_s': round(first, 1) if first is not None else None,
                           'total_s': round(time.monotonic() - started, 1)}}
    if texts or finish:
        payload['candidates'] = [{'finishReason': finish, 'content': {'parts': [{'text': ''.join(texts)}]}}]
    if usage:
        payload['usageMetadata'] = usage
    return payload


def send(client: httpx.Client, model: str, purpose: str, body: dict, api_key: str, *, wait=None,
         on_wait=None, attempts: int = 3, retry_on=(429, 500, 503), stream: bool = False) -> tuple[httpx.Response, dict]:
    """POST through the gate. Re-send only if Google returned neither candidates nor usage.

    stream=True reads the reply as Google writes it, so a slow but working reply is never cut off
    by a single read timeout; the reply is returned in the same shape as a normal request.
    """
    wait = wait or time.sleep
    headers = {'x-goog-api-key': api_key}
    sent_bytes = len(json.dumps(body))
    for attempt in range(attempts):
        take_slot(model, purpose, wait=wait, on_wait=on_wait)
        started = time.monotonic()
        if stream:
            with client.stream('POST', STREAM_URL.format(model=model), headers=headers, json=body) as response:
                if response.status_code == 200:
                    payload = _collect_stream(response, started)
                else:
                    response.read()
                    payload = _json(response)
        else:
            response = client.post(GEMINI_URL.format(model=model), headers=headers, json=body)
            payload = _json(response)
        payload.setdefault('_timing', {'first_chunk_s': None, 'total_s': round(time.monotonic() - started, 1)})
        payload['_timing']['sent_bytes'] = sent_bytes
        generated = bool(payload.get('candidates') or payload.get('usageMetadata'))
        if response.status_code not in retry_on or generated or attempt + 1 == attempts:
            return response, payload
        delay = _retry_delay(payload, attempt)
        if on_wait:
            on_wait(delay)
        wait(delay)
    raise AssertionError('unreachable')

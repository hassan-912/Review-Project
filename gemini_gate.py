"""Shared Gemini request limits and the only safe retry: when Google generated nothing.

Every HTTP attempt takes one slot from the database-backed counter (public.take_gemini_request),
so per-minute and per-day limits hold across all staff and server workers.
"""
from __future__ import annotations

import gzip
import json
import logging
import re
import socket
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

import accounts
from settings import setting

logger = logging.getLogger(__name__)

GEMINI_URL = 'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
BACKOFF = (2, 4, 8)



class DailyLimitReached(Exception):
    def __init__(self, resets_at: datetime | None):
        super().__init__('gemini_daily_limit')
        self.resets_at = resets_at


class GateTimeout(Exception):
    """The per-minute window stayed full for longer than the caller is willing to wait."""


# Google's own daily refusal, remembered until its reset: the local counter can be behind it.
_refused_until: dict[str, datetime] = {}
_refused_lock = threading.Lock()


def _google_reset() -> datetime:
    now = datetime.now(ZoneInfo('America/Los_Angeles'))
    return (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def refused_until(model: str) -> datetime | None:
    with _refused_lock:
        until = _refused_until.get(model)
        if until and datetime.now(until.tzinfo) >= until:
            del _refused_until[model]
            return None
        return until


def _remember_refusal(model: str) -> datetime:
    until = _google_reset()
    with _refused_lock:
        _refused_until[model] = until
    return until


def _daily_refusal(payload: dict) -> bool:
    return any('PerDay' in str(violation.get('quotaId', ''))
               for detail in (payload.get('error') or {}).get('details') or [] if isinstance(detail, dict)
               for violation in detail.get('violations') or [] if isinstance(violation, dict))


def _limit(name: str, default: int) -> int:
    value = int(setting(name, str(default)) or default)
    if value < 1:
        raise ValueError(f'{name} must be positive')
    return value


def limits(model: str = '') -> tuple[int, int]:
    if 'flash-lite' in model:
        return _limit('GEMINI_LITE_RPM', 10), _limit('GEMINI_LITE_RPD', 500)
    return _limit('GEMINI_RPM', 5), _limit('GEMINI_RPD', 20)


def _when(value) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def take_slot(model: str, purpose: str, *, wait=None, on_wait=None, max_wait_s: int = 90) -> int:
    """Reserve one request; wait out the per-minute window. Returns requests left today."""
    wait = wait or time.sleep
    rpm, rpd = limits(model)
    waited = 0
    while True:
        if until := refused_until(model):  # also after a wait: another request may have been refused
            raise DailyLimitReached(until)
        reply = accounts.take_gemini_request(model, purpose, rpm, rpd)
        if reply.get('allowed'):
            logger.info('gate: slot acquired for %s/%s (%d left today, waited %ds)', model, purpose, int(reply.get('left_today', 0)), waited)
            return int(reply.get('left_today', 0))
        if int(reply.get('left_today', 0)) <= 0:
            raise DailyLimitReached(_when(reply.get('resets_at')))
        seconds = max(1, int(reply.get('wait_seconds') or 1))
        if waited + seconds > max_wait_s:
            raise GateTimeout(f'Gemini per-minute limit still full after {waited}s')
        logger.info('gate: rate-limited, waiting %ds (total waited %ds)', seconds, waited)
        if on_wait:
            on_wait(seconds)
        wait(seconds)
        waited += seconds


def requests_left(model: str) -> dict:
    _, rpd = limits(model)
    if until := refused_until(model):
        return dict(left_today=0, limit=rpd, resets_at=until)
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
# One streamed reply may not run longer than this; the review itself has a shorter total budget.
MAX_STREAM_SECONDS = 180


def max_stream_seconds() -> int:
    try:
        return int(setting('GEMINI_MAX_STREAM_S') or MAX_STREAM_SECONDS)
    except (TypeError, ValueError):
        return MAX_STREAM_SECONDS
MAX_STREAM_BYTES = 2_000_000


def _collect_stream(response: httpx.Response, started: float, limit: float | None = None) -> dict:
    """Join server-sent chunks into the same shape as a generateContent reply, plus timings."""
    texts, finish, usage, first, size = [], None, None, None, 0
    limit = min(limit or max_stream_seconds(), max_stream_seconds())
    for line in response.iter_lines():
        if not line.startswith('data:'):
            continue
        if first is None:
            first = time.monotonic() - started
        if time.monotonic() - started > limit:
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
    if not finish:
        payload['_cut'] = True  # an overloaded model starts answering, then the stream just ends
    return payload


def _pieces(packed: bytes, stop):
    for at in range(0, len(packed), 32_768):
        if stop is not None and stop.is_set():
            raise httpx.WriteError('The review stopped waiting')
        yield packed[at:at + 32_768]


def _request(body: dict, api_key: str, stop=None) -> dict:
    """Headers and content for one POST. Large requests are gzipped, which removes the base64 overhead of
    the documents, and written in small pieces so the write timeout means "stuck", not "slow connection"."""
    raw = json.dumps(body, ensure_ascii=False).encode()
    headers = {'x-goog-api-key': api_key, 'content-type': 'application/json'}
    if len(raw) < 100_000:
        return dict(headers=headers, content=raw)
    packed = gzip.compress(raw, 1)
    headers.update({'content-encoding': 'gzip', 'content-length': str(len(packed))})
    return dict(headers=headers, content=_pieces(packed, stop))


def upload_transport() -> httpx.HTTPTransport:
    """A small send buffer: otherwise the system accepts megabytes at once and the wait for a reply
    starts counting while a slow connection is still uploading."""
    return httpx.HTTPTransport(trust_env=False, socket_options=[(socket.SOL_SOCKET, socket.SO_SNDBUF, 131_072)])


def send(client: httpx.Client, model: str, purpose: str, body: dict, api_key: str, *, wait=None,
         on_wait=None, attempts: int = 3, retry_on=(429, 500, 503), stream: bool = False, stop=None, max_s: float | None = None) -> tuple[httpx.Response, dict]:
    """POST through the gate. Re-send only if Google returned neither candidates nor usage.

    stream=True reads the reply as Google writes it, so a slow but working reply is never cut off
    by a single read timeout; the reply is returned in the same shape as a normal request.
    """
    wait = wait or time.sleep
    sent_bytes = len(json.dumps(body))
    for attempt in range(attempts):
        if stop is not None and stop.is_set():
            raise httpx.WriteError('The review stopped waiting')
        take_slot(model, purpose, wait=wait, on_wait=on_wait)
        started = time.monotonic()
        logger.info('send: %s/%s attempt %d/%d (%d bytes, stream=%s)', model, purpose, attempt + 1, attempts, sent_bytes, stream)
        if stream:
            with client.stream('POST', STREAM_URL.format(model=model), **_request(body, api_key, stop)) as response:
                if response.status_code == 200:
                    payload = _collect_stream(response, started, max_s)
                else:
                    response.read()
                    payload = _json(response)
        else:
            response = client.post(GEMINI_URL.format(model=model), **_request(body, api_key, stop))
            payload = _json(response)
        payload.setdefault('_timing', {'first_chunk_s': None, 'total_s': round(time.monotonic() - started, 1)})
        payload['_timing']['sent_bytes'] = sent_bytes
        elapsed = round(time.monotonic() - started, 1)
        cut = bool(payload.get('_cut')) and not payload.get('usageMetadata')
        generated = not cut and bool(payload.get('candidates') or payload.get('usageMetadata'))
        logger.info('send: %s/%s attempt %d status=%d generated=%s elapsed=%.1fs', model, purpose, attempt + 1, response.status_code, generated, elapsed)
        if response.status_code == 429 and _daily_refusal(payload):
            until = _remember_refusal(model)
            if 429 in retry_on:  # waiting cannot help before the reset
                raise DailyLimitReached(until)
        if (response.status_code not in retry_on and not cut) or generated or attempt + 1 == attempts:
            return response, payload
        delay = _retry_delay(payload, attempt)
        if on_wait:
            on_wait(delay)
        wait(delay)
    raise AssertionError('unreachable')

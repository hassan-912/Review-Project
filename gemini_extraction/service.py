"""One accounted Gemini extraction per review attempt; any failure keeps the local reading."""
from __future__ import annotations

import time
import uuid
from dataclasses import asdict

import accounts
import gemini_gate
from gemini_usage import (allocate_files, cost_snapshot, exchange_snapshot, extraction_model, pricing_snapshot,
                          require_paid_tier)
from settings import setting

from .bridge import apply
from .client import ExtractionUnavailable, extract, inline_limit_bytes
from .payload import prepare_files
from .validate import check


def _status(status: str, model: str | None, **extra) -> dict:
    return {**dict(status=status, model=model, documents=[], requests_left=None, resets_at=None), **extra}


def run_extraction(uploaded, data, *, client, session, attempt_id, on_wait=None) -> dict:
    """Mutates `data` only when Gemini succeeds. Returns a status dict for the report screen."""
    if not setting('GEMINI_API_KEY'):
        return _status('not_configured', None)
    try:
        model = extraction_model()
        require_paid_tier()
    except ValueError as error:
        return _status('blocked_free_tier' if str(error) == 'gemini_free_tier_blocked' else 'not_configured', None)
    try:
        # Fails before the 17 Nov 2026 migration is applied: nothing is reserved or sent then.
        left = gemini_gate.requests_left(model)
    except Exception:
        return _status('not_ready', model)
    if left['left_today'] <= 0:
        return _status('daily_limit', model, resets_at=left['resets_at'].isoformat() if left['resets_at'] else None)
    files = prepare_files(uploaded, inline_limit_bytes())
    weights = [dict(document_id=item.file_id, filename=item.filename, categories=[item.category],
                    context_mode='inline_file', weight=len(item.data)) for item in files]
    rates = {**pricing_snapshot(model=model), **exchange_snapshot()}
    event_id = str(uuid.uuid4())
    try:
        actor = accounts.reserve_gemini_usage(client, session, attempt_id,
                                              dict(id=event_id, model=model, purpose='extraction', files=weights, **rates))
    except accounts.AccountError as error:
        if str(error) == 'access_revoked':
            raise
        return _status('unavailable', model)  # ledger or quota problem: keep the local reading
    start = time.monotonic()
    saved: dict = {}
    cost = dict(cost_usd=None, cost_egp=None)
    complete = False

    def record(usage):
        nonlocal saved, cost
        # Several batches add up to one ledger row for this attempt.
        for key, value in usage.items():
            if key == 'usage_known':
                saved[key] = saved.get(key, True) and value
            elif value is not None:
                saved[key] = (saved.get(key) or 0) + value
        cost = cost_snapshot(saved, rates)
        accounts.finish_gemini_usage(event_id, actor.user_id, {**saved, **cost, 'files': allocate_files(weights, saved, cost)})

    try:
        reply = extract(files, record, on_wait=on_wait)
        docs = check(reply, files, data.local_results)
        names = {item.file_id: item.filename for item in files}
        unreadable = {}
        for row in reply.unreadable:
            unreadable.setdefault(names[row.file_id], set()).update(row.pages or [0])  # 0 = whole file
        apply(data, docs, unreadable)
        data.review_limitations += reply.limitations
        data.review_limitations += [f'{names[row.file_id]}: pages {row.pages or "all"} could not be read ({row.reason})'
                                    for row in reply.unreadable]
        data.review_provenance['factual_engine'] = 'gemini_extraction'
        data.review_provenance['external_ai_requests'] = data.review_provenance.get('external_ai_requests', 0) + 1
        complete = True
        after = gemini_gate.requests_left(model)
        return _status('completed', model, documents=[asdict(doc) for doc in docs], requests_left=after['left_today'],
                       timings=reply.timings,
                       resets_at=after['resets_at'].isoformat() if after['resets_at'] else None)
    except gemini_gate.DailyLimitReached as error:
        return _status('daily_limit', model, resets_at=error.resets_at.isoformat() if error.resets_at else None)
    except ExtractionUnavailable:
        return _status('unavailable', model)
    except accounts.AccountError as error:
        # Only revoked access stops the review; a counter/ledger problem falls back to the local reading.
        if str(error) == 'access_revoked':
            raise
        return _status('unavailable', model)
    except Exception as error:
        from monitoring import capture_error
        capture_error(error, 'gemini_extraction')
        return _status('unavailable', model)
    finally:
        accounts.finish_gemini_usage(event_id, actor.user_id, dict(
            status='completed' if complete else 'failed', latency_ms=round((time.monotonic() - start) * 1000),
            **saved, **cost, files=allocate_files(weights, saved, cost)))

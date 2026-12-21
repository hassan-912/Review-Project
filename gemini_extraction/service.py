"""One accounted Gemini extraction per review attempt; any failure keeps the local reading."""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import asdict

import accounts
import gemini_gate
from gemini_usage import (allocate_files, cost_snapshot, exchange_snapshot, extraction_model, pricing_snapshot,
                          require_paid_tier)
from settings import setting
from time_budget import budget_s, start as start_work, wait as wait_for

from .bridge import apply
from .client import ExtractionUnavailable, extract, inline_limit_bytes
from .payload import prepare_files
from .validate import check, misfiled


def reading_budget_s() -> float:
    """Total time a review may wait for the Gemini reading before keeping the local reading."""
    return budget_s('GEMINI_EXTRACTION_BUDGET_S', 150)


# Without these no main check can run, so a review that could not read one of them is not complete.
ESSENTIAL = ('unsorted', 'passport', 'visa_form', 'flight', 'hotel', 'insurance', 'appointment', 'cover_letter', 'travel_plan')


def unread_essentials(status: dict | None) -> list[str]:
    return [name for name in (status or {}).get('missed') or [] if name in (status.get('essential_files') or [])]


def incomplete(status: dict | None) -> bool:
    """Gemini should have read this client file but did not, or did not read a main document.
    Only 'not_configured' (no key: the local-only setup) is a complete local review."""
    return bool(status) and (status.get('status') not in ('completed', 'not_configured') or bool(unread_essentials(status)))


def _status(status: str, model: str | None, **extra) -> dict:
    return {**dict(status=status, model=model, documents=[], requests_left=None, resets_at=None), **extra}


class _Pending:
    """A Gemini reading already sent; collected after the local reading is ready."""

    def __init__(self, model, files, weights, rates, event_id, actor):
        self.model, self.files, self.weights, self.rates = model, files, weights, rates
        self.event_id, self.actor = event_id, actor
        self.started = time.monotonic()
        self.saved: dict = {}
        self.cost = dict(cost_usd=None, cost_egp=None)
        self.abandoned = threading.Event()
        self.future = None
        self.lock = threading.Lock()

    def record(self, usage):
        # Several batches add up to one ledger row for this attempt.
        with self.lock:
            for key, value in usage.items():
                if key == 'usage_known':
                    self.saved[key] = self.saved.get(key, True) and value
                elif value is not None:
                    self.saved[key] = (self.saved.get(key) or 0) + value
            self.cost = cost_snapshot(self.saved, self.rates)
            self._save(self._usage())

    def _usage(self):
        return {**self.saved, **self.cost, 'files': allocate_files(self.weights, self.saved, self.cost)}

    def _save(self, values):
        """An accounting problem must never cost the person their review."""
        try:
            accounts.finish_gemini_usage(self.event_id, self.actor.user_id, values)
        except Exception as error:
            from monitoring import capture_error
            capture_error(error, 'gemini_usage_ledger')

    def close(self, complete):
        with self.lock:
            values = dict(status='completed' if complete else 'failed', latency_ms=round((time.monotonic() - self.started) * 1000))
            # After a timeout the worker may still report its usage, so only the status is written here.
            self._save(values if self.abandoned.is_set() else {**values, **self._usage()})


def start_extraction(uploaded, *, client, session, attempt_id, on_wait=None):
    """Check limits, reserve usage and send the files now, so Gemini works while the local
    reading runs. Returns a status dict (nothing sent) or a pending reading for finish_extraction."""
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
    pending = _Pending(model, files, weights, rates, event_id, actor)

    def safe_wait(seconds):
        # The worker may outlive the review; it must not draw on a finished page.
        if on_wait and not pending.abandoned.is_set():
            try:
                on_wait(seconds)
            except Exception:
                pass

    pending.future = start_work(lambda: extract(files, pending.record, on_wait=safe_wait,
                                                deadline=pending.started + reading_budget_s()))
    return pending


def abandon(pending):
    """The review failed before the reading was collected: close its usage record."""
    if isinstance(pending, _Pending):
        pending.abandoned.set()
        pending.close(False)


def finish_extraction(pending, data, reread=None) -> dict:
    """Wait for whatever is left of the budget, then validate against the local reading and apply.
    Mutates `data` only when Gemini succeeds. Returns a status dict for the report screen.

    reread(filenames) -> a fresh local reading; used for scanned employment files Gemini gave nothing for."""
    if isinstance(pending, dict):
        return pending
    model, files, complete = pending.model, pending.files, False
    try:
        try:
            reply = wait_for(pending.future, reading_budget_s() + 5 - (time.monotonic() - pending.started))
        except TimeoutError:
            pending.abandoned.set()
            return _status('timeout', model, budget_s=round(reading_budget_s()))
        names = {item.file_id: item.filename for item in files}
        missed = [item for item in files if item.file_id in set(reply.missed)]
        lost = {item.filename for item in missed if item.category == 'employment'}
        # After a timeout nobody should wait minutes more for OCR values that no rule accepts.
        if lost and reread is not None and not reply.timed_out:
            fresh = reread(lost)
            for name in type(data).model_fields:
                setattr(data, name, getattr(fresh, name))
        docs = check(reply, files, data.local_results)
        unsupported = list(dict.fromkeys(doc.filename for doc in docs if misfiled(doc)))
        docs = [doc for doc in docs if not misfiled(doc)]
        unreadable = {}
        for row in reply.unreadable:
            unreadable.setdefault(names[row.file_id], set()).update(row.pages or [0])  # 0 = whole file
        apply(data, docs, unreadable)
        data.review_limitations += reply.limitations
        data.review_limitations += [f'{names[row.file_id]}: pages {row.pages or "all"} could not be read ({row.reason})'
                                    for row in reply.unreadable]
        data.review_limitations += [f'{name}: pages all could not be read (unsupported document type)' for name in unsupported]
        data.review_provenance['factual_engine'] = 'gemini_extraction'
        data.review_provenance['external_ai_requests'] = data.review_provenance.get('external_ai_requests', 0) + 1
        complete = True
        after = gemini_gate.requests_left(model)
        return _status('completed', model, documents=[asdict(doc) for doc in docs], requests_left=after['left_today'],
                       timings=reply.timings, missed=[item.filename for item in missed],
                       not_read=[names[file_id] for file_id in reply.lost],
                       essential_files=[item.filename for item in files if item.category in ESSENTIAL],
                       core_files=[item.filename for item in files if item.category != 'supporting'],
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
        pending.close(complete)


def run_extraction(uploaded, data, *, client, session, attempt_id, on_wait=None) -> dict:
    """Start and finish in one call (used where no local reading needs to overlap)."""
    return finish_extraction(start_extraction(uploaded, client=client, session=session,
                                              attempt_id=attempt_id, on_wait=on_wait), data)

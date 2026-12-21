"""One Gemini extraction request per batch of files (normally one per client file)."""
from __future__ import annotations

import logging
import threading
import time
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

import httpx

import gemini_gate
from gemini_usage import LITE_MODELS, extraction_model, extraction_models, provider_usage, require_paid_tier, thinking_level
from settings import setting
from truth_schema import FIELDS

from .payload import SourceFile, batches, parts
from .prompt import SYSTEM
from .schema import ExtractionReply, ModelReply, gemini_schema

MAX_OUTPUT_TOKENS = 32768
logger = logging.getLogger(__name__)


class ExtractionUnavailable(Exception):
    """Gemini could not produce a usable extraction; the review keeps the local reading."""


def inline_limit_bytes() -> int:
    return int(float(setting('GEMINI_INLINE_LIMIT_MB', '18') or 18) * 1024 * 1024)


def _body(batch: list[SourceFile], level: str) -> dict:
    return dict(
        systemInstruction={'parts': [{'text': SYSTEM}]},
        contents=[{'role': 'user', 'parts': parts(batch) + [{'text': 'Extract every document in these files.'}]}],
        generationConfig={'responseMimeType': 'application/json', 'responseJsonSchema': gemini_schema(),
                          'maxOutputTokens': MAX_OUTPUT_TOKENS, 'thinkingConfig': {'thinkingLevel': level}})


def _reply(payload: dict, batch: list[SourceFile]) -> tuple[ModelReply, list[str]]:
    candidates = payload.get('candidates') or []
    if len(candidates) != 1 or candidates[0].get('finishReason') != 'STOP':
        raise ExtractionUnavailable('Gemini extraction did not finish')
    text = ''.join(part.get('text', '') for part in candidates[0].get('content', {}).get('parts', []) if not part.get('thought'))
    try:
        reply = ModelReply.model_validate_json(text)
    except ValueError:
        raise ExtractionUnavailable('Gemini extraction reply did not match the schema') from None
    known = {item.file_id: item for item in batch}
    limitations = []
    for document in reply.documents:
        if document.file_id not in known:
            raise ExtractionUnavailable('Gemini named a file that was not sent')
        allowed = FIELDS[document.doc_type]
        dropped = sorted({reading.name for reading in document.fields if reading.name not in allowed})
        if dropped:
            limitations.append(f'{known[document.file_id].filename}: ignored fields not used for {document.doc_type}: {", ".join(dropped)}')
        document.fields = [reading for reading in document.fields if reading.name in allowed]
        document.pages = [page for page in document.pages if 1 <= page <= known[document.file_id].pages] or [1]
    for item in reply.unreadable:
        if item.file_id not in known:
            raise ExtractionUnavailable('Gemini named a file that was not sent')
    return reply, limitations


SCAN_REQUEST_BYTES = 1_500_000
# Once the main documents are read, extra papers (certificates, contracts) get this much longer.
EXTRA_PAPERS_S = 45


def request_groups(files: list[SourceFile]) -> list[list[SourceFile]]:
    """The documents the checks depend on go first and never share a request with heavy supporting scans:
    an upload that breaks is lost completely, and on a slow office line the scans take minutes."""
    main = sorted((item for item in files if item.category in PRIORITY), key=lambda item: PRIORITY.index(item.category))
    text = [item for item in main if item.printed]
    passport = [item for item in main if item.category == 'passport' and not item.printed] if text else []
    scans = [item for item in main if item not in text and item not in passport]
    rest = [item for item in files if item.category not in PRIORITY]
    each = files_per_request()
    if each:
        return [group for part in (text, passport, scans, rest) for group in batches(part, inline_limit_bytes(), each)]
    # Printed text is a few KB, so every digital document fits in one request together with the passport.
    limit, many = min(inline_limit_bytes(), SCAN_REQUEST_BYTES), max(1, len(files))
    return [group for part in (text + passport, scans, rest) for group in batches(part, limit, many)]


def files_per_request() -> int:
    """0 (the default) keeps all digital documents together in one request, which Flash-Lite reads more
    completely, and sends scans separately. A number limits every request to that many files."""
    return max(0, int(setting('GEMINI_FILES_PER_REQUEST', '0') or 0))


def _run_batch(batch: list[SourceFile], model: str, key: str, transport, on_wait, level: str, stop=None, busy=None) -> tuple[dict, list[SourceFile]]:
    """One answered request. An overloaded or unreachable model is followed by the other Flash-Lite, then itself."""
    body = _body(batch, level)
    models = extraction_models()
    order = (*models, model) if len(models) > 1 else (model, model)
    busy = set() if busy is None else busy  # models found overloaded earlier in this review
    if len(models) > 1 and model in busy and models[1] not in busy:
        order = (models[1], model, models[1])
    if len(models) > 1 and all(item.printed for item in batch):
        order = order[:2] * 4  # only text: trying again costs seconds, and these documents matter most
    for attempt, name in enumerate(order, 1):
        if attempt > 2 and stop is not None and stop.wait(min(4 * (attempt - 2), 15)):
            raise httpx.WriteError('The review stopped waiting')
        last = attempt == len(order)
        try:
            # 60 s without a single byte means the request is stuck, not slow: send it once more.
            with httpx.Client(timeout=httpx.Timeout(60, connect=15, write=120), trust_env=False,
                              follow_redirects=False, transport=transport or gemini_gate.upload_transport()) as client:
                response, payload = gemini_gate.send(client, name, 'extraction', body, key, on_wait=on_wait, stream=True, stop=stop,
                                                     attempts=1 if len(models) > 1 else 3)
        except gemini_gate.DailyLimitReached:
            if last or len(models) == 1:
                raise
            continue
        except httpx.TransportError as error:
            logger.warning('Gemini extraction request %d failed: %s files=%d', attempt, type(error).__name__, len(batch))
            if last or (stop is not None and stop.is_set()):
                raise
            continue
        overloaded = response.status_code in (429, 500, 503) or payload.get('_cut')
        if overloaded:
            busy.add(name)
        if not overloaded or last or len(models) == 1:
            break
        logger.warning('Gemini %s is overloaded: switching model', name)
    payload['_status'] = response.status_code
    payload['_model'] = name
    return payload, batch


# Order of importance for the checks.
PRIORITY = ('unsorted', 'passport', 'visa_form', 'flight', 'hotel', 'insurance', 'appointment', 'cover_letter', 'travel_plan',
            'bank_statement', 'employment')


def _has_values(document) -> bool:
    return bool(document.fields or document.transactions or document.stays)


def _empty_files(payload: dict, batch: list[SourceFile]) -> list[SourceFile]:
    if payload.get('_status') != 200:
        return []
    try:
        reply, _ = _reply(payload, batch)
    except ExtractionUnavailable:
        return batch
    done = {document.file_id for document in reply.documents if _has_values(document)} | {item.file_id for item in reply.unreadable}
    return [item for item in batch if item.file_id not in done]


def extract(files: list[SourceFile], usage_sink, *, transport=None, on_wait=None, deadline=None) -> ExtractionReply:
    """Raises gemini_gate.DailyLimitReached, ValueError('gemini_free_tier_blocked') or ExtractionUnavailable.

    Files are sent in several smaller requests at once. If some requests fail, the files they
    carried keep their local reading and are listed in limitations; all failing raises.
    deadline (time.monotonic) keeps the answers received by then and stops the other uploads.
    """
    require_paid_tier()
    key = setting('GEMINI_API_KEY')
    if not key:
        raise ExtractionUnavailable('gemini_config_missing')
    model = extraction_model()
    level = thinking_level('extraction')
    groups = request_groups(files)
    stop, busy = threading.Event(), set()
    lock = threading.Lock()
    context = _script_context()
    result = ExtractionReply()
    errors: list[BaseException] = []

    def bill(payload):
        with lock:
            # Recorded before validating, and even if the review has stopped waiting, so costs stay correct.
            usage_sink(provider_usage(payload.get('usageMetadata', {})))

    def run(batch):
        _attach_context(context)
        first, _ = _run_batch(batch, model, key, transport, on_wait, level, stop, busy)
        bill(first)
        sent = [(first, batch)]
        # Flash-Lite sometimes ends normally with an empty answer: ask once more for just those files.
        # Supporting files are often contracts or certificates with nothing to extract, so they are not repeated.
        empty = [item for item in _empty_files(first, batch) if item.category in PRIORITY] if model in LITE_MODELS else []
        if empty:
            logger.warning('Gemini extraction returned nothing for %d of %d files: asking once more', len(empty), len(batch))
            try:
                second = _run_batch(empty, model, key, transport, on_wait, level, stop, busy)
                bill(second[0])
                sent.append(second)
                first['_asked_again'] = True
            except (httpx.HTTPError, gemini_gate.GateTimeout, gemini_gate.DailyLimitReached, ValueError) as error:
                logger.warning('Gemini second request failed: %s', type(error).__name__)
        return sent

    pool = ThreadPoolExecutor(max_workers=min(len(groups), 3) or 1)
    try:
        futures = [pool.submit(run, batch) for batch in groups]
        outcomes = []
        extra_deadline = None
        for future, group in zip(futures, groups):
            if extra_deadline is None and outcomes and all(item.category not in PRIORITY for item in group):
                extra_deadline = time.monotonic() + EXTRA_PAPERS_S
                deadline = extra_deadline if deadline is None else min(deadline, extra_deadline)
            try:
                outcomes.append(future.result(None if deadline is None else max(0.0, deadline - time.monotonic())))
            except FutureTimeout:
                # Late extra papers do not make the whole reading late.
                result.timed_out = result.timed_out or extra_deadline is None or deadline < extra_deadline
                outcomes.append(None)
            except (httpx.HTTPError, gemini_gate.GateTimeout, gemini_gate.DailyLimitReached, ValueError) as error:
                logger.warning('Gemini extraction batch lost: %s files=%d', type(error).__name__, len(groups[len(outcomes)]))
                errors.append(error)
                outcomes.append(None)
    finally:
        stop.set()
        pool.shutdown(wait=False, cancel_futures=True)
    answers = []
    for outcome, batch in zip(outcomes, groups):
        if outcome is None:
            names = ', '.join(item.filename for item in batch)
            result.lost += [item.file_id for item in batch]
            result.limitations.append(f'Gemini could not read {names}; their local reading was kept.')
        else:
            answers += outcome
    for payload, batch in answers:
        names = ', '.join(item.filename for item in batch)
        timing = payload.get('_timing', {})
        logger.info('Gemini extraction request: files=%d sent_mb=%.1f first_reply_s=%s total_s=%s status=%s',
                    len(batch), (timing.get('sent_bytes') or 0) / 1048576, timing.get('first_chunk_s'),
                    timing.get('total_s'), payload.get('_status'))
        result.timings.append({'files': len(batch), **timing, 'status': payload.get('_status'), 'model': payload.get('_model')})
        if payload.get('_status') != 200:
            result.limitations.append(f'Gemini could not read {names} (HTTP {payload.get("_status")}); their local reading was kept.')
            continue
        try:
            reply, limitations = _reply(payload, batch)
        except ExtractionUnavailable as error:
            if payload.get('_asked_again'):
                continue  # the second answer decides
            result.limitations.append(f'Gemini could not read {names} ({error}); their local reading was kept.')
            continue
        result.documents += reply.documents
        result.unreadable += reply.unreadable
        result.limitations += limitations
    # A file counts as read only if Gemini returned at least one value from it.
    read = {document.file_id for document in result.documents if _has_values(document)}
    result.missed = [item.file_id for item in files if item.file_id not in read]
    if not result.documents and not result.unreadable:
        if result.timed_out:
            raise TimeoutError('Gemini extraction exceeded its time budget')
        daily = next((error for error in errors if isinstance(error, gemini_gate.DailyLimitReached)), None)
        if daily is not None:
            raise daily
        # Never forward request objects (they carry the API key) into telemetry.
        raise ExtractionUnavailable('Gemini extraction unavailable')
    return result


def _script_context():
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        return get_script_run_ctx(suppress_warning=True)
    except Exception:
        return None


def _attach_context(context):
    """Lets the per-minute countdown appear on the page from worker threads."""
    if context is None:
        return
    try:
        from streamlit.runtime.scriptrunner import add_script_run_ctx
        add_script_run_ctx(threading.current_thread(), context)
    except Exception:
        pass

"""One Gemini extraction request per batch of files (normally one per client file)."""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor

import httpx

import gemini_gate
from gemini_usage import extraction_model, provider_usage, require_paid_tier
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


def _body(batch: list[SourceFile]) -> dict:
    return dict(
        systemInstruction={'parts': [{'text': SYSTEM}]},
        contents=[{'role': 'user', 'parts': parts(batch) + [{'text': 'Extract every document in these files.'}]}],
        generationConfig={'responseFormat': {'text': {'mimeType': 'APPLICATION_JSON', 'schema': gemini_schema()}},
                          'maxOutputTokens': MAX_OUTPUT_TOKENS, 'thinkingConfig': {'thinkingLevel': 'LOW'}})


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


def files_per_request() -> int:
    """Smaller requests answer much faster than one large one; they run in parallel."""
    return max(1, int(setting('GEMINI_FILES_PER_REQUEST', '4') or 4))


def _run_batch(batch: list[SourceFile], model: str, key: str, transport, on_wait) -> tuple[dict, list[SourceFile]]:
    with httpx.Client(timeout=httpx.Timeout(120, connect=15), trust_env=False,
                      follow_redirects=False, transport=transport) as client:
        response, payload = gemini_gate.send(client, model, 'extraction', _body(batch), key, on_wait=on_wait, stream=True)
    payload['_status'] = response.status_code
    return payload, batch


def extract(files: list[SourceFile], usage_sink, *, transport=None, on_wait=None) -> ExtractionReply:
    """Raises gemini_gate.DailyLimitReached, ValueError('gemini_free_tier_blocked') or ExtractionUnavailable.

    Files are sent in several smaller requests at once. If some requests fail, the files they
    carried keep their local reading and are listed in limitations; all failing raises.
    """
    require_paid_tier()
    key = setting('GEMINI_API_KEY')
    if not key:
        raise ExtractionUnavailable('gemini_config_missing')
    model = extraction_model()
    groups = batches(files, inline_limit_bytes(), files_per_request())
    lock = threading.Lock()
    context = _script_context()
    result = ExtractionReply()
    errors: list[BaseException] = []

    def run(batch):
        _attach_context(context)
        return _run_batch(batch, model, key, transport, on_wait)

    with ThreadPoolExecutor(max_workers=min(len(groups), 4) or 1) as pool:
        futures = [pool.submit(run, batch) for batch in groups]
        outcomes = []
        for future in futures:
            try:
                outcomes.append(future.result())
            except (httpx.HTTPError, gemini_gate.GateTimeout, gemini_gate.DailyLimitReached, ValueError) as error:
                errors.append(error)
                outcomes.append(None)
    for outcome, batch in zip(outcomes, groups):
        names = ', '.join(item.filename for item in batch)
        if outcome is None:
            result.limitations.append(f'Gemini could not read {names}; their local reading was kept.')
            continue
        payload, _ = outcome
        timing = payload.get('_timing', {})
        logger.info('Gemini extraction request: files=%d sent_mb=%.1f first_reply_s=%s total_s=%s status=%s',
                    len(batch), (timing.get('sent_bytes') or 0) / 1048576, timing.get('first_chunk_s'),
                    timing.get('total_s'), payload.get('_status'))
        result.timings.append({'files': len(batch), **timing, 'status': payload.get('_status')})
        with lock:
            # Record usage before validating, so a malformed reply is still billed correctly.
            usage_sink(provider_usage(payload.get('usageMetadata', {})))
        if payload.get('_status') != 200:
            result.limitations.append(f'Gemini could not read {names} (HTTP {payload.get("_status")}); their local reading was kept.')
            continue
        try:
            reply, limitations = _reply(payload, batch)
        except ExtractionUnavailable as error:
            result.limitations.append(f'Gemini could not read {names} ({error}); their local reading was kept.')
            continue
        result.documents += reply.documents
        result.unreadable += reply.unreadable
        result.limitations += limitations
    if not result.documents and not result.unreadable:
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

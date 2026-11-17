"""One Gemini extraction request per batch of files (normally one per client file)."""
from __future__ import annotations

import httpx

import gemini_gate
from gemini_usage import extraction_model, provider_usage, require_paid_tier
from settings import setting
from truth_schema import FIELDS

from .payload import SourceFile, batches, parts
from .prompt import SYSTEM
from .schema import ExtractionReply, ModelReply, gemini_schema

MAX_OUTPUT_TOKENS = 32768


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


def extract(files: list[SourceFile], usage_sink, *, transport=None, on_wait=None) -> ExtractionReply:
    """Raises gemini_gate.DailyLimitReached, ValueError('gemini_free_tier_blocked') or ExtractionUnavailable."""
    require_paid_tier()
    key = setting('GEMINI_API_KEY')
    if not key:
        raise ExtractionUnavailable('gemini_config_missing')
    model = extraction_model()
    result = ExtractionReply()
    try:
        with httpx.Client(timeout=httpx.Timeout(240, connect=15), trust_env=False,
                          follow_redirects=False, transport=transport) as client:
            for batch in batches(files, inline_limit_bytes()):
                response, payload = gemini_gate.send(client, model, 'extraction', _body(batch), key, on_wait=on_wait)
                # Record usage before validating, so a malformed reply is still billed correctly.
                usage_sink(provider_usage(payload.get('usageMetadata', {})))
                if response.status_code != 200:
                    raise ExtractionUnavailable(f'Gemini extraction unavailable (HTTP {response.status_code})')
                reply, limitations = _reply(payload, batch)
                result.documents += reply.documents
                result.unreadable += reply.unreadable
                result.limitations += limitations
    except (httpx.HTTPError, gemini_gate.GateTimeout):
        # Never forward request objects (they carry the API key) into telemetry.
        raise ExtractionUnavailable('Gemini extraction unavailable') from None
    return result

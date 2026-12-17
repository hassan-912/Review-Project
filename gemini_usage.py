"""Provider usage, immutable pricing snapshots and labelled file allocations."""
from datetime import datetime, timezone
from decimal import Decimal
import json
import math
from settings import setting


PRICE_SOURCE='https://ai.google.dev/gemini-api/docs/pricing'
_UTC=timezone.utc
_FLASH=[(None,dict(input_rate=.75,cached_rate=.075,output_rate=3.75)),
        (datetime(2027,1,1,tzinfo=_UTC),dict(input_rate=1.5,cached_rate=.15,output_rate=7.5))]
# Paid Standard rates per 1M tokens, checked against Google's pricing page on 2026-11-17.
# Each entry applies from its date. Never reprice saved events when these change.
PRICES={
    'gemini-3.8-flash':_FLASH,
    'gemini-3.6-flash':_FLASH,
    # Input rate from Google's model page, output and cache from price listings, on 2026-12-16.
    'gemini-3.5-flash-lite':[(None,dict(input_rate=.30,cached_rate=.03,output_rate=2.5))],
    'gemini-3.1-flash-lite':[(None,dict(input_rate=.25,cached_rate=.025,output_rate=1.5))],
    'gemini-4-hydrogen':[(None,dict(input_rate=1.5,cached_rate=.075,output_rate=7.5))],
    'gemini-4-carbon':[(None,dict(input_rate=2.0,cached_rate=.10,output_rate=10.0)),
                       (datetime(2026,12,1,tzinfo=_UTC),dict(input_rate=4.0,cached_rate=.20,output_rate=20.0))],
}
MODELS=tuple(PRICES)
LITE_MODELS=('gemini-3.5-flash-lite','gemini-3.1-flash-lite')
# Flash-Lite reads the documents (large free daily allowance); Flash reasons about the whole file.
DEFAULT_EXTRACTION_MODEL='gemini-3.5-flash-lite'
# 4 Hydrogen was overloaded on the free tier in December 2026; GEMINI_REVIEW_MODEL can still select it.
DEFAULT_REVIEW_MODEL='gemini-3.6-flash'
DEFAULT_FALLBACK_MODEL='gemini-3.5-flash-lite'


def _verified(model):
    if model not in PRICES:
        raise ValueError('Configure verified pricing before changing the Gemini model')
    return model


def extraction_model():
    return _verified(setting('GEMINI_EXTRACTION_MODEL') or DEFAULT_EXTRACTION_MODEL)


def extraction_models():
    """The reader, then the other Flash-Lite for when Google says the first one is overloaded.
    Usage stays on the reader's ledger row at its (higher) price, so costs are never understated."""
    primary=extraction_model()
    return tuple(dict.fromkeys((primary,*LITE_MODELS))) if primary in LITE_MODELS else (primary,)


def review_models():
    """Review model (GEMINI_MODEL is the older name for it) plus an optional quota-only fallback."""
    primary=_verified(setting('GEMINI_REVIEW_MODEL') or setting('GEMINI_MODEL') or DEFAULT_REVIEW_MODEL)
    fallback=_verified(setting('GEMINI_FALLBACK_MODEL') or DEFAULT_FALLBACK_MODEL)
    return tuple(dict.fromkeys((primary,fallback)))


def seconds_for(index: int) -> int:
    """How long one review model may take. The first gives way early enough for the backup to finish in the same wait."""
    return 130 if len(configured_models()) == 1 else (95, 75, 60)[min(index, 2)]


def configured_model():
    return review_models()[0]


def configured_models():
    """Review model, its backup, then the Flash-Lite reader: the two Flash models allow only 20 free requests a day each."""
    reader=extraction_model()
    return tuple(dict.fromkeys((*review_models(),*((reader,) if reader in LITE_MODELS else ()))))


def thinking_level(purpose: str) -> str:
    """Only accept levels shared by the configured models and quota fallback."""
    name = {'extraction': 'GEMINI_EXTRACTION_THINKING_LEVEL', 'review': 'GEMINI_REVIEW_THINKING_LEVEL'}[purpose]
    level = (setting(name) or '').strip().upper() or 'LOW'
    if level not in ('LOW', 'MEDIUM', 'HIGH'):
        raise ValueError(f'{name} must be LOW, MEDIUM or HIGH')
    return level


def require_paid_tier():
    """Free-tier content is used to improve Google products; client files need a paid project,
    unless the office has explicitly accepted that with GEMINI_ALLOW_FREE_TIER=yes."""
    if (setting('GEMINI_BILLING_TIER') or '').strip().casefold()=='paid':
        return
    if (setting('GEMINI_ALLOW_FREE_TIER') or '').strip().casefold()=='yes':
        return
    raise ValueError('gemini_free_tier_blocked')


def pricing_snapshot(now=None,model=DEFAULT_REVIEW_MODEL):
    now=now or datetime.now(_UTC)
    if model not in PRICES:raise ValueError('Unverified Gemini model price')
    rates=[rate for start,rate in PRICES[model] if start is None or now>=start][-1]
    return dict(rates,price_source=PRICE_SOURCE)


def exchange_snapshot():
    override=setting('USD_EGP_RATE')
    if override:
        value=float(override)
        if not math.isfinite(value) or value<=0:raise ValueError('Invalid USD_EGP_RATE')
        return dict(usd_egp=value,fx_date=datetime.now(timezone.utc).date().isoformat(),fx_source='server setting')
    from finance_review import exchange_rates
    snapshot=exchange_rates()
    if snapshot and snapshot['rates'].get('USD') and snapshot['rates'].get('EGP'):
        return dict(usd_egp=snapshot['rates']['EGP']/snapshot['rates']['USD'],
                    fx_date=snapshot['date'],fx_source='open.er-api.com cross rate')
    return dict(usd_egp=None,fx_date=None,fx_source='unavailable')


def file_weights(context,attachments=()):
    sizes={item['document_id']:len(item['data'])*3//4 for item in attachments}
    return [dict(document_id=d['id'],filename=d['filename'],categories=d['categories'],
                 context_mode=d['context_mode'],
                 weight=len(json.dumps(d,ensure_ascii=False,separators=(',',':')).encode('utf-8'))+sizes.get(d['id'],0))
            for d in context['documents']]


def provider_usage(metadata):
    def count(key,default=None):
        value=metadata.get(key,default)
        return value if type(value) is int and value>=0 else None
    prompt=count('promptTokenCount');visible=count('candidatesTokenCount')
    thoughts=count('thoughtsTokenCount',0);cached=count('cachedContentTokenCount',0)
    known=prompt is not None and visible is not None and thoughts is not None and cached is not None and cached<=prompt
    return dict(input_tokens=prompt,output_tokens=visible,thinking_tokens=thoughts,cached_input_tokens=cached,
                billable_output_tokens=visible+thoughts if visible is not None and thoughts is not None else None,
                usage_known=known)


def cost_snapshot(usage,rates):
    if not usage.get('usage_known'):return dict(cost_usd=None,cost_egp=None)
    d=lambda value:Decimal(str(value))
    usd=((usage['input_tokens']-usage['cached_input_tokens'])*d(rates['input_rate'])+
         usage['cached_input_tokens']*d(rates['cached_rate'])+
         usage['billable_output_tokens']*d(rates['output_rate']))/d(1000000)
    return dict(cost_usd=float(usd),cost_egp=float(usd*d(rates['usd_egp'])) if rates.get('usd_egp') else None)


def allocate_files(files,usage,cost):
    """Shared prompt and output cannot be measured per file. Allocate by context bytes."""
    total=sum(f['weight'] for f in files) or 1
    return [{**{k:v for k,v in f.items() if k!='weight'},'allocation':'estimated by context byte share',
             **{key:(usage.get(key)*f['weight']/total if usage.get(key) is not None else None)
                for key in ('input_tokens','output_tokens','thinking_tokens','billable_output_tokens','cached_input_tokens')},
             **{key:(cost[key]*f['weight']/total if cost.get(key) is not None else None)
                for key in ('cost_usd','cost_egp')}} for f in files]

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

import accounts
import gemini_gate
import gemini_usage
from extractor import VisaDocumentExtraction
from gemini_extraction import service
from gemini_extraction.client import ExtractionUnavailable
from gemini_extraction.schema import ExtractionReply

RESET = datetime(2026, 11, 18, 8, tzinfo=timezone.utc)


@pytest.fixture
def env(monkeypatch):
    values = {'GEMINI_API_KEY': 'k', 'GEMINI_BILLING_TIER': 'paid'}
    lookup = lambda name, default='': values.get(name, default)
    monkeypatch.setattr(service, 'setting', lookup)
    monkeypatch.setattr(gemini_usage, 'setting', lookup)
    monkeypatch.setattr(service, 'exchange_snapshot', lambda: dict(usd_egp=50, fx_date='2026-11-17', fx_source='test'))
    monkeypatch.setattr(gemini_gate, 'requests_left', lambda model: dict(left_today=10, limit=20, resets_at=RESET))
    ledger = SimpleNamespace(reserved=[], saved=[])
    monkeypatch.setattr(accounts, 'reserve_gemini_usage', lambda c, s, a, event: ledger.reserved.append(event) or SimpleNamespace(user_id='u'))
    monkeypatch.setattr(accounts, 'finish_gemini_usage', lambda event_id, user, values: ledger.saved.append(values))
    monkeypatch.setattr(service, 'prepare_files', lambda uploaded, limit: [])
    return SimpleNamespace(values=values, ledger=ledger)


def run():
    return service.run_extraction({}, VisaDocumentExtraction(extraction_mode='local'), client=None, session=None, attempt_id='a')


def test_not_configured_and_free_tier_send_nothing(env):
    env.values['GEMINI_BILLING_TIER'] = ''
    assert run()['status'] == 'blocked_free_tier' and env.ledger.reserved == []
    env.values['GEMINI_API_KEY'] = ''
    assert run()['status'] == 'not_configured'


def test_missing_migration_reserves_nothing(env, monkeypatch):
    def missing(model):
        raise RuntimeError('function public.gemini_requests_left does not exist')
    monkeypatch.setattr(gemini_gate, 'requests_left', missing)
    assert run()['status'] == 'not_ready' and env.ledger.reserved == []


def test_daily_limit_before_and_during(env, monkeypatch):
    monkeypatch.setattr(gemini_gate, 'requests_left', lambda model: dict(left_today=0, limit=20, resets_at=RESET))
    assert run()['status'] == 'daily_limit' and env.ledger.reserved == []
    monkeypatch.setattr(gemini_gate, 'requests_left', lambda model: dict(left_today=3, limit=20, resets_at=RESET))
    def limited(files, sink, on_wait=None, deadline=None):
        raise gemini_gate.DailyLimitReached(RESET)
    monkeypatch.setattr(service, 'extract', limited)
    status = run()
    assert status['status'] == 'daily_limit' and status['resets_at'].startswith('2026-11-18T08')
    assert env.ledger.reserved[0]['purpose'] == 'extraction' and env.ledger.saved[-1]['status'] == 'failed'


def test_unavailable_keeps_data_untouched(env, monkeypatch):
    monkeypatch.setattr(service, 'extract', lambda files, sink, on_wait=None, deadline=None: (_ for _ in ()).throw(ExtractionUnavailable('x')))
    data = VisaDocumentExtraction(extraction_mode='local')
    status = service.run_extraction({}, data, client=None, session=None, attempt_id='a')
    assert status['status'] == 'unavailable' and data.review_provenance == {}


def test_completed_records_usage_cost_and_documents(env, monkeypatch):
    def fake_extract(files, sink, on_wait=None, deadline=None):
        sink(dict(input_tokens=1000, output_tokens=100, thinking_tokens=0, cached_input_tokens=0,
                  billable_output_tokens=100, usage_known=True))
        return ExtractionReply(limitations=['hotel.pdf: ignored fields'])
    monkeypatch.setattr(service, 'extract', fake_extract)
    data = VisaDocumentExtraction(extraction_mode='local')
    status = service.run_extraction({}, data, client=None, session=None, attempt_id='a')
    assert status['status'] == 'completed' and status['requests_left'] == 10
    final = env.ledger.saved[-1]
    assert final['status'] == 'completed' and final['input_tokens'] == 1000 and final['cost_usd'] > 0
    assert env.ledger.reserved[0]['model'] == 'gemini-3.5-flash-lite'
    assert 'hotel.pdf: ignored fields' in data.review_limitations
    assert not any(key in final for key in ('prompt', 'response', 'document_text'))


@pytest.mark.parametrize('where', ['reserve', 'counter'])
def test_ledger_or_counter_errors_fall_back_instead_of_stopping_the_review(env, monkeypatch, where):
    def broken(*args, **kwargs):
        raise accounts.AccountError('quota_unavailable')
    if where == 'reserve':
        monkeypatch.setattr(accounts, 'reserve_gemini_usage', broken)
    else:
        monkeypatch.setattr(service, 'extract', broken)
    assert run()['status'] == 'unavailable'


def test_revoked_access_still_stops_the_review(env, monkeypatch):
    def revoked(*args, **kwargs):
        raise accounts.AccountError('access_revoked')
    monkeypatch.setattr(service, 'extract', revoked)
    with pytest.raises(accounts.AccountError, match='access_revoked'):
        run()

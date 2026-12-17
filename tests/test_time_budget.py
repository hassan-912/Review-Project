"""A slow Gemini must never hold the review: past the budget the local reading is kept."""
import time
import pytest
import time_budget


def test_fast_work_returns_its_result():
    assert time_budget.run_within(lambda: 42, 5) == 42


def test_slow_work_times_out_quickly():
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        time_budget.run_within(lambda: time.sleep(3), 0.3)
    assert time.monotonic() - started < 7


def test_budget_setting_has_a_floor(monkeypatch):
    monkeypatch.setattr(time_budget, 'setting', lambda name, default=None: '1')
    assert time_budget.budget_s('X', 150) == 15.0
    monkeypatch.setattr(time_budget, 'setting', lambda name, default=None: 'bad')
    assert time_budget.budget_s('X', 150) == 150.0


def test_extraction_timeout_keeps_the_local_reading(monkeypatch):
    from types import SimpleNamespace
    import gemini_extraction.service as service
    monkeypatch.setattr(service, 'setting', lambda name, default=None: 'key' if name == 'GEMINI_API_KEY' else default)
    monkeypatch.setattr(service, 'extraction_model', lambda: 'gemini-3.8-flash')
    monkeypatch.setattr(service, 'require_paid_tier', lambda: None)
    monkeypatch.setattr(service.gemini_gate, 'requests_left', lambda model: dict(left_today=10, resets_at=None))
    monkeypatch.setattr(service, 'prepare_files', lambda uploaded, limit: [])
    monkeypatch.setattr(service, 'pricing_snapshot', lambda model: {})
    monkeypatch.setattr(service, 'exchange_snapshot', lambda: {})
    monkeypatch.setattr(service.accounts, 'reserve_gemini_usage', lambda *a: SimpleNamespace(user_id='u'))
    finished = []
    monkeypatch.setattr(service.accounts, 'finish_gemini_usage', lambda *a: finished.append(a))
    monkeypatch.setattr(service, 'reading_budget_s', lambda: 0.3)
    monkeypatch.setattr(service, 'extract', lambda *a, **k: time.sleep(8))
    data = SimpleNamespace(review_provenance={}, review_limitations=[])
    started = time.monotonic()
    status = service.run_extraction([], data, client=None, session=None, attempt_id='a')
    assert status['status'] == 'timeout' and time.monotonic() - started < 7
    assert data.review_provenance == {} and finished[-1][2]['status'] == 'failed'

from datetime import datetime, timezone

import pytest

import gemini_usage as g


def at(year, month, day):
    return datetime(year, month, day, tzinfo=timezone.utc)


def test_prices_follow_their_dates():
    assert g.pricing_snapshot(at(2026, 11, 17), model='gemini-4-carbon')['input_rate'] == 2.0
    assert g.pricing_snapshot(at(2026, 12, 1), model='gemini-4-carbon')['output_rate'] == 20.0
    assert g.pricing_snapshot(at(2026, 12, 1), model='gemini-4-carbon')['cached_rate'] == 0.2
    assert g.pricing_snapshot(at(2027, 1, 1), model='gemini-3.8-flash')['cached_rate'] == 0.15
    assert g.pricing_snapshot(at(2027, 6, 1), model='gemini-4-hydrogen')['input_rate'] == 1.5
    assert g.pricing_snapshot(at(2027, 6, 1), model='gemini-4-hydrogen')['output_rate'] == 7.5
    with pytest.raises(ValueError):
        g.pricing_snapshot(model='gemini-9-unknown')


def settings(monkeypatch, values):
    monkeypatch.setattr(g, 'setting', lambda name, default='': values.get(name) or default)


def test_models_come_from_settings(monkeypatch):
    values = {'GEMINI_EXTRACTION_MODEL': 'gemini-3.8-flash', 'GEMINI_REVIEW_MODEL': 'gemini-4-carbon'}
    settings(monkeypatch, values)
    assert g.extraction_model() == 'gemini-3.8-flash'
    assert g.review_models() == ('gemini-4-carbon', 'gemini-3.6-flash')
    values['GEMINI_FALLBACK_MODEL'] = 'gemini-4-hydrogen'
    assert g.review_models() == ('gemini-4-carbon', 'gemini-4-hydrogen')
    values['GEMINI_REVIEW_MODEL'] = 'gemini-9-unknown'
    with pytest.raises(ValueError):
        g.review_models()


def test_defaults_and_legacy_alias(monkeypatch):
    # Existing deployments keep their review model and quota fallback unless they opt in.
    settings(monkeypatch, {})
    assert g.extraction_model() == 'gemini-3.8-flash'
    assert g.review_models() == ('gemini-3.8-flash', 'gemini-3.6-flash')
    settings(monkeypatch, {'GEMINI_MODEL': 'gemini-3.6-flash'})
    assert g.review_models() == ('gemini-3.6-flash',)


def test_free_tier_blocks_client_files(monkeypatch):
    settings(monkeypatch, {})
    with pytest.raises(ValueError, match='gemini_free_tier_blocked'):
        g.require_paid_tier()
    settings(monkeypatch, {'GEMINI_BILLING_TIER': 'Paid'})
    g.require_paid_tier()


def test_free_tier_needs_an_explicit_yes(monkeypatch):
    settings(monkeypatch, {'GEMINI_ALLOW_FREE_TIER': 'true'})
    with pytest.raises(ValueError, match='gemini_free_tier_blocked'):
        g.require_paid_tier()
    settings(monkeypatch, {'GEMINI_ALLOW_FREE_TIER': 'Yes'})
    g.require_paid_tier()

"""A dropped connection at the final access check must not throw away a finished review."""
from types import SimpleNamespace

import pytest

import accounts
import app


@pytest.fixture
def no_sleep(monkeypatch):
    waits = []
    monkeypatch.setattr(app.time, 'sleep', waits.append)
    monkeypatch.setattr(app.accounts, 'ensure_service_available', lambda: {})
    return waits


def test_short_network_drop_is_retried_until_access_is_confirmed(monkeypatch, no_sleep):
    replies = [accounts.AccountError('auth_unavailable'), accounts.AccountError('service_unavailable'),
               SimpleNamespace(approved=True)]
    def refresh(force=False):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply
    monkeypatch.setattr(app, '_refresh_actor', refresh)
    assert app.confirm_access_with_retry().approved and no_sleep == [2, 4]


def test_revoked_access_is_never_retried(monkeypatch, no_sleep):
    monkeypatch.setattr(app, '_refresh_actor', lambda force=False: SimpleNamespace(approved=False))
    with pytest.raises(accounts.AccountError, match='access_revoked'):
        app.confirm_access_with_retry()
    assert no_sleep == []


def test_server_still_unreachable_raises_after_the_retries(monkeypatch, no_sleep):
    def down(force=False):
        raise accounts.AccountError('auth_unavailable')
    monkeypatch.setattr(app, '_refresh_actor', down)
    with pytest.raises(accounts.AccountError, match='auth_unavailable'):
        app.confirm_access_with_retry()
    assert no_sleep == [2, 4, 8]


@pytest.mark.parametrize('code,kept', [('auth_unavailable', True), ('access_revoked', False)])
def test_a_dropped_connection_never_replaces_the_finished_report(monkeypatch, code, kept):
    import narrative_reviewer.ui as ui
    monkeypatch.setattr(ui, 'setting', lambda *a: 'key')
    shown = []
    monkeypatch.setattr(ui.st, 'warning', shown.append)
    monkeypatch.setattr(ui.st, 'subheader', lambda *a, **k: None)
    result = dict(narrative_requested=True, narrative_autorun=True)

    def authorize():
        raise accounts.AccountError(code)
    if kept:
        ui.render_narrative_review(result, 'en', authorize, lambda *a, **k: None)
        assert len(shown) == 1 and result['narrative_autorun']  # it runs again once the connection is back
    else:
        with pytest.raises(accounts.AccountError, match=code):
            ui.render_narrative_review(result, 'en', authorize, lambda *a, **k: None)


def test_page_errors_are_logged_without_their_message():
    try:
        raise ValueError('client name and token')
    except ValueError as exc:
        place = app._error_place(exc)
    assert place.startswith('ValueError at test_review_access_retry.py:') and 'client name' not in place

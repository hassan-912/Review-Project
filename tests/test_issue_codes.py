"""Issue codes saved with a finished review: codes only, and safe before the migration (invented data only)."""
from types import SimpleNamespace
from unittest.mock import Mock

import accounts


def _actor(monkeypatch):
    monkeypatch.setattr(accounts, 'verified_actor', lambda *a, **kw: SimpleNamespace(user_id='uid'))


def issue(key, field, affects=True, found='FICTIONAL PERSON'):
    return SimpleNamespace(message_key=key, field_name=field, affects_score=affects, found_value=found)


def test_codes_are_key_and_field_only_never_values():
    codes = accounts.issue_code_list([issue('identity.mismatch', 'full_name'), issue('identity.mismatch', 'full_name'),
        issue('date.return_date vs check_out_date', 'return_date'), issue('evidence.incomplete', 'x', affects=False)])
    assert codes == ['date.return_date vs check_out_date:return_date', 'identity.mismatch:full_name']
    assert not any('FICTIONAL' in code for code in codes)


def test_finish_saves_clean_codes(monkeypatch):
    _actor(monkeypatch)
    db = Mock(); monkeypatch.setattr(accounts, 'admin_client', lambda: db)
    accounts.finish_attempt(Mock(), object(), 'request', 80.0, issue_codes=['b.key:field', 'b.key:field', 'FICTIONAL NAME', 'a.key'])
    assert db.table.return_value.update.call_args.args[0] == {'status': 'completed', 'score': 80.0, 'issue_codes': ['a.key', 'b.key:field']}


def test_finish_without_codes_does_not_touch_the_column(monkeypatch):
    _actor(monkeypatch)
    db = Mock(); monkeypatch.setattr(accounts, 'admin_client', lambda: db)
    accounts.finish_attempt(Mock(), object(), 'request', 80.0)
    assert 'issue_codes' not in db.table.return_value.update.call_args.args[0]


def test_finish_still_completes_before_the_column_exists(monkeypatch):
    _actor(monkeypatch)
    db = Mock(); monkeypatch.setattr(accounts, 'admin_client', lambda: db)
    sent = []

    def update(values):
        sent.append(values)
        query = Mock()
        query.eq.return_value.eq.return_value.execute.side_effect = (
            RuntimeError('column review_attempts.issue_codes does not exist') if 'issue_codes' in values else None)
        return query
    db.table.return_value.update.side_effect = update
    accounts.finish_attempt(Mock(), object(), 'request', 80.0, issue_codes=['a.key'])
    assert sent[-1] == {'status': 'completed', 'score': 80.0}


def test_team_list_works_before_the_column_exists(monkeypatch):
    monkeypatch.setattr(accounts, 'verified_actor', lambda *a, **kw: None)
    db = Mock(); monkeypatch.setattr(accounts, 'admin_client', lambda: db)

    def select(columns):
        query = Mock()
        result = query.order.return_value.limit.return_value.execute
        if 'issue_codes' in columns:
            result.side_effect = RuntimeError('column does not exist')
        else:
            result.return_value.data = [dict(request_id='r')]
        return query
    db.table.return_value.select.side_effect = select
    assert accounts.team_attempts(Mock(), object()) == [dict(request_id='r')]

"""Team feedback: saving votes, admin examples, false-alarm rates and the two report controls. Invented data only."""
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import pytest
from streamlit.testing.v1 import AppTest

import accounts
import admin_dashboard
from accounts import AccountError

REQ = '00000000-0000-4000-8000-0000000000a1'
FID = '00000000-0000-4000-8000-0000000000f1'
CAIRO = ZoneInfo('Africa/Cairo')


def staff(monkeypatch, role='user', attempt_found=True):
    monkeypatch.setattr(accounts, 'verified_actor', lambda *a, **kw: accounts.Actor('uid-1', 'tester@example.com', True, role, 'test.reviewer'))
    db = Mock()
    db.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [{}] if attempt_found else []
    db.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [{}] if attempt_found else []
    monkeypatch.setattr(accounts, 'admin_client', lambda: db)
    return db


def inserted(db):
    return db.table.return_value.insert.call_args.args[0]


def test_staff_vote_is_saved_with_their_own_id(monkeypatch):
    db = staff(monkeypatch)
    accounts.save_feedback(Mock(), object(), REQ, 'identity.mismatch:full_name', 'rule', 'false_alarm', '  name is the same  ')
    row = inserted(db)
    assert row == dict(request_id=REQ, rule_code='identity.mismatch:full_name', source='rule', verdict='false_alarm',
                       note='name is the same', created_by='uid-1')
    # staff are limited to their own review
    db.table.return_value.select.return_value.eq.return_value.eq.assert_called_with('user_id', 'uid-1')


def test_a_missed_mistake_needs_a_document_type(monkeypatch):
    db = staff(monkeypatch)
    accounts.save_feedback(Mock(), object(), REQ, 'missed:hotel', 'rule', 'missed', 'التاريخ غلط')
    assert inserted(db)['rule_code'] == 'missed:hotel'
    with pytest.raises(AccountError, match='feedback_failed'):
        accounts.save_feedback(Mock(), object(), REQ, 'identity.mismatch', 'rule', 'missed')


@pytest.mark.parametrize('code,source,verdict', [('Bad Code!', 'rule', 'correct'), ('ok', 'human', 'correct'),
                                                 ('ok', 'ai', 'maybe'), ('missed:hotel', 'rule', 'correct')])
def test_invalid_votes_are_refused_before_the_database(monkeypatch, code, source, verdict):
    db = staff(monkeypatch)
    with pytest.raises(AccountError):
        accounts.save_feedback(Mock(), object(), REQ, code, source, verdict)
    db.table.return_value.insert.assert_not_called()


def test_feedback_on_someone_elses_review_is_refused(monkeypatch):
    db = staff(monkeypatch, attempt_found=False)
    with pytest.raises(AccountError, match='feedback_failed'):
        accounts.save_feedback(Mock(), object(), REQ, 'flight.dates', 'ai', 'correct')
    db.table.return_value.insert.assert_not_called()


def test_long_notes_are_cut(monkeypatch):
    db = staff(monkeypatch)
    accounts.save_feedback(Mock(), object(), REQ, 'flight.dates', 'ai', 'false_alarm', 'x' * 900)
    assert len(inserted(db)['note']) == accounts.FEEDBACK_NOTE_MAX


def test_only_admins_list_or_approve(monkeypatch):
    monkeypatch.setattr(accounts, 'verified_actor', Mock(side_effect=AccountError('access_revoked')))
    db = Mock(); monkeypatch.setattr(accounts, 'admin_client', lambda: db)
    with pytest.raises(AccountError):
        accounts.list_feedback(Mock(), object())
    with pytest.raises(AccountError):
        accounts.approve_example(Mock(), object(), FID, 'A hotel name in a different script is not a mismatch.')
    db.table.assert_not_called()


def test_approving_saves_the_cleaned_example(monkeypatch):
    staff(monkeypatch, role='admin')
    db = accounts.admin_client()
    accounts.approve_example(Mock(), object(), FID, '  A hotel name in   Arabic and English is the same hotel. ')
    db.table.return_value.update.assert_called_with({'example_text': 'A hotel name in Arabic and English is the same hotel.', 'example_approved': True})
    with pytest.raises(AccountError, match='example_invalid'):
        accounts.approve_example(Mock(), object(), FID, 'short')
    accounts.approve_example(Mock(), object(), FID, '', approved=False)
    db.table.return_value.update.assert_called_with({'example_text': None, 'example_approved': False})


def test_approved_examples_newest_first_and_never_fail():
    db = Mock()
    chain = db.table.return_value.select.return_value.eq.return_value.order.return_value.limit
    chain.return_value.execute.return_value.data = [{'example_text': ' newest '}, {'example_text': ''}, {'example_text': 'older'}]
    assert accounts.approved_examples(db, limit=5) == ['newest', 'older']
    db.table.return_value.select.return_value.eq.assert_called_with('example_approved', True)
    db.table.return_value.select.return_value.eq.return_value.order.assert_called_with('created_at', desc=True)
    chain.assert_called_with(5)
    broken = Mock(); broken.table.side_effect = RuntimeError('table missing')
    assert accounts.approved_examples(broken) == []


# ---------------------------------------------------------------- dashboard numbers

NOW = datetime(2026, 12, 20, 12, tzinfo=CAIRO)


def vote(verdict, code='flight.dates', who='a', req='r1', days_ago=1, source='rule', **extra):
    return {**dict(id=f'{who}{req}{code}{days_ago}', request_id=req, rule_code=code, source=source, verdict=verdict,
                   created_by=who, created_at=(NOW - timedelta(days=days_ago)).isoformat(), note='', example_approved=False), **extra}


def test_false_alarm_rate_counts_each_persons_latest_vote_once():
    rows = [vote('correct', who='a', days_ago=3), vote('false_alarm', who='a', days_ago=2),  # changed mind -> one false alarm
            vote('correct', who='b'), vote('correct', who='c', req='r2'),
            vote('false_alarm', code='hotel.city', who='a'),
            vote('correct', code='old.check', days_ago=40),  # outside 30 days
            vote('missed', code='missed:hotel')]  # not a vote on a check
    rates = admin_dashboard.feedback_rates(rows, now=NOW)
    assert [(r['code'], r['correct'], r['false_alarm']) for r in rates] == [('hotel.city', 0, 1), ('flight.dates', 2, 1)]
    assert rates[1]['rate'] == pytest.approx(1 / 3)


def test_rule_and_ai_findings_are_counted_apart():
    rates = admin_dashboard.feedback_rates([vote('correct'), vote('false_alarm', who='b', source='ai')], now=NOW)
    assert {(r['source'], r['rate']) for r in rates} == {('rule', 0), ('ai', 1)}


def test_notes_waiting_are_notes_and_missed_mistakes_not_yet_approved():
    plain = vote('correct')
    noted = vote('false_alarm', note='same name in Arabic')
    missed = vote('missed', code='missed:hotel', note='')
    done = vote('false_alarm', note='x', example_approved=True, example_text='An approved example.')
    waiting, approved = admin_dashboard.feedback_notes([plain, noted, missed, done])
    assert waiting == [noted, missed] and approved == [done]


def test_ai_checks_on_one_document_keep_different_labels():
    first, second = (admin_dashboard.feedback_label(f'ai.{code}:hotel', 'en') for code in ('date_conflict', 'name_conflict'))
    assert first != second and first.endswith('Hotel bookings')


def test_missed_label_is_the_document_type():
    assert admin_dashboard.feedback_label('missed:hotel', 'en') == 'Hotel bookings'
    assert admin_dashboard.feedback_label('missed:hotel', 'ar') == 'حجوزات الإقامة'


# ---------------------------------------------------------------- report controls

def _feedback_app():
    import accounts, feedback, streamlit as st
    st.session_state.setdefault('saved', [])
    accounts.save_feedback = lambda client, session, *args: st.session_state.saved.append(args)
    feedback.render_feedback('identity.mismatch:full_name', 'ai', '00000000-0000-4000-8000-0000000000a1', 'card1', 'en')
    feedback.render_missed('00000000-0000-4000-8000-0000000000a1', 'ar')


def test_correct_saves_once_and_shows_it_was_saved(monkeypatch):
    app = AppTest.from_function(_feedback_app).run()
    assert not app.exception
    app.button(key='feedback_ok_card1').click().run()
    assert app.session_state.saved == [('00000000-0000-4000-8000-0000000000a1', 'identity.mismatch:full_name', 'ai', 'correct', '')]
    assert any('Saved: correct' in caption.value for caption in app.caption)
    assert not [b for b in app.button if b.key == 'feedback_ok_card1']


def test_missed_mistake_needs_a_note_then_saves_with_the_document_type():
    app = AppTest.from_function(_feedback_app).run()
    send = [b for b in app.button if 'إرسال' in b.label][-1]
    send.click().run()
    assert app.session_state.saved == [] and app.error
    app.selectbox[0].select('flight')
    app.text_area[0].input('رقم الرحلة مختلف')
    [b for b in app.button if 'إرسال' in b.label][-1].click().run()
    assert app.session_state.saved == [('00000000-0000-4000-8000-0000000000a1', 'missed:flight', 'rule', 'missed', 'رقم الرحلة مختلف')]
    assert app.text_area[0].value == ''  # the form starts empty for the next one


def test_false_alarm_sends_the_optional_note():
    app = AppTest.from_function(_feedback_app).run()
    app.text_input(key='feedback_note_card1').input('same hotel, Arabic spelling')
    [b for b in app.button if b.label == 'Send'][0].click().run()
    assert app.session_state.saved == [('00000000-0000-4000-8000-0000000000a1', 'identity.mismatch:full_name', 'ai', 'false_alarm',
                                        'same hotel, Arabic spelling')]
    assert any('Saved: false alarm' in caption.value for caption in app.caption)


def test_a_failed_save_says_so_and_keeps_the_buttons():
    def app_fn():
        import accounts, feedback
        from accounts import AccountError
        def fail(*args): raise AccountError('feedback_failed')
        accounts.save_feedback = fail
        feedback.render_feedback('flight.dates', 'rule', '00000000-0000-4000-8000-0000000000a1', 'card2', 'en')
    app = AppTest.from_function(app_fn).run()
    app.button(key='feedback_ok_card2').click().run()
    assert 'not saved' in app.error[0].value and app.button(key='feedback_ok_card2')


def _admin_app():
    import accounts, admin_dashboard, streamlit as st
    from datetime import datetime, timedelta, timezone
    st.session_state.setdefault('lang', 'en')
    when = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    accounts.list_feedback = lambda *a, **kw: [
        dict(id='00000000-0000-4000-8000-0000000000f1', request_id='r1', rule_code='flight.dates', source='ai', verdict='false_alarm',
             created_by='u1', created_at=when, note='dates match', example_text=None, example_approved=False, username='test.reviewer'),
        dict(id='00000000-0000-4000-8000-0000000000f2', request_id='r1', rule_code='missed:hotel', source='rule', verdict='missed',
             created_by='u1', created_at=when, note='الفندق غلط', example_text='An approved example text.', example_approved=True, username='test.reviewer')]
    admin_dashboard.render_feedback_section(object(), object())


def test_admin_section_shows_rates_notes_and_approved_examples():
    app = AppTest.from_function(_admin_app).run()
    assert not app.exception
    assert len(app.dataframe) == 1 and app.text_area  # one waiting note with an example box
    assert any('Approved examples (1)' in e.label for e in app.expander)

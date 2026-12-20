"""The team's verdict on each finding of a review (Correct / False alarm) and the mistakes it missed.
Saved with accounts.save_feedback; admins turn notes into approved examples in the admin dashboard."""
from __future__ import annotations

import streamlit as st

import accounts
from accounts import AccountError
from i18n import STRINGS, _add, t
from uploads import CATEGORIES

_add('feedback_question', 'Was this right?', 'هل الملاحظة صحيحة؟')
_add('feedback_correct', 'Correct', 'صحيحة')
_add('feedback_false_alarm', 'False alarm', 'ليست خطأ')
_add('feedback_note', 'Why is it not a mistake? (optional)', 'لماذا ليست خطأ؟ (اختياري)')
_add('feedback_send', 'Send', 'إرسال')
_add('feedback_saved_correct', 'Saved: correct', 'تم الحفظ: صحيحة')
_add('feedback_saved_false_alarm', 'Saved: false alarm', 'تم الحفظ: ليست خطأ')
_add('feedback_failed', 'Your feedback was not saved. Try again.', 'لم يُحفظ رأيك. حاول مرة أخرى.')
_add('feedback_privacy', 'Do not write client names, passport numbers or dates.', 'لا تكتب أسماء العملاء أو أرقام الجوازات أو التواريخ.')
_add('missed_open', 'Add a mistake it missed', 'إضافة خطأ لم تكتشفه المراجعة')
_add('missed_document', 'Document', 'المستند')
_add('missed_note', 'What is the mistake? (in Arabic)', 'ما هو الخطأ؟')
_add('missed_note_needed', 'Write what the mistake is before sending.', 'اكتب الخطأ قبل الإرسال.')
_add('missed_saved', 'Saved. Missed mistakes sent for this review: {count}', 'تم الحفظ. الأخطاء المضافة لهذه المراجعة: {count}')

NOTE_MAX = accounts.FEEDBACK_NOTE_MAX


def _save(request_id, rule_code, source, verdict, note='', error_key=''):
    """Runs in a click callback, before the page is drawn. True when saved; otherwise the reason is kept
    under ``error_key`` and shown beside the control."""
    try:
        accounts.save_feedback(st.session_state.get('auth_client'), st.session_state.get('supabase_session'),
                               request_id, rule_code, source, verdict, note)
        st.session_state.pop(error_key, None)
        return True
    except (AccountError, ValueError) as exc:
        reason = str(exc)
        st.session_state[error_key] = reason if isinstance(exc, AccountError) and reason in STRINGS else 'feedback_failed'
        return False


def _vote(request_id, issue_code, source, verdict, key):
    state = st.session_state
    note = state.get(f'feedback_note_{key}', '') if verdict == 'false_alarm' else ''
    if _save(request_id, issue_code, source, verdict, note, f'feedback_error_{key}'):
        state[f'feedback_done_{request_id}_{key}'] = verdict


def _show_error(error_key, lang):
    if reason := st.session_state.get(error_key):
        st.error(t(reason, lang), icon=':material/error:')


@st.fragment
def render_feedback(issue_code, source, request_id, key, lang):
    """Correct / False alarm under one finding. ``source`` is 'rule' or 'ai'; ``key`` must be unique on the page.
    A click reruns only this row, and the choice is kept for the rest of the session."""
    if not issue_code or not request_id:
        return
    done = st.session_state.get(f'feedback_done_{request_id}_{key}')
    with st.container(horizontal=True, vertical_alignment='center', gap='small', key=f'feedback_{key}'):
        if done:
            st.caption(':material/check: ' + t('feedback_saved_' + done, lang))
            return
        st.caption(t('feedback_question', lang))
        args = (request_id, issue_code, source)
        st.button(t('feedback_correct', lang), key=f'feedback_ok_{key}', type='tertiary', icon=':material/thumb_up:',
                  on_click=_vote, args=args + ('correct', key))
        with st.popover(t('feedback_false_alarm', lang), type='tertiary', icon=':material/thumb_down:', key=f'feedback_no_{key}'):
            with st.form(f'feedback_form_{key}', border=False):
                st.text_input(t('feedback_note', lang), max_chars=NOTE_MAX, help=t('feedback_privacy', lang), key=f'feedback_note_{key}')
                st.form_submit_button(t('feedback_send', lang), type='primary', width='stretch',
                                      on_click=_vote, args=args + ('false_alarm', key))
    _show_error(f'feedback_error_{key}', lang)


def _missed(request_id):
    state = st.session_state
    round_ = state.get(f'missed_round_{request_id}', 0)
    document, note = state.get(f'missed_doc_{request_id}_{round_}'), state.get(f'missed_note_{request_id}_{round_}', '').strip()
    error_key = f'missed_error_{request_id}'
    if not note:
        state[error_key] = 'missed_note_needed'
    elif _save(request_id, f'missed:{document}', 'rule', 'missed', note, error_key):
        state[f'missed_count_{request_id}'] = state.get(f'missed_count_{request_id}', 0) + 1
        # New widget keys empty the form; a failed save keeps what was typed.
        state[f'missed_round_{request_id}'] = round_ + 1


@st.fragment
def render_missed(request_id, lang):
    """'Add a mistake it missed': document type and a short Arabic note. Can be sent more than once."""
    if not request_id:
        return
    round_ = st.session_state.get(f'missed_round_{request_id}', 0)
    with st.popover(t('missed_open', lang), icon=':material/add_comment:', key=f'missed_{request_id}'):
        with st.form(f'missed_form_{request_id}', border=False):
            st.selectbox(t('missed_document', lang), CATEGORIES, format_func=lambda c: t('doc_' + c, lang), key=f'missed_doc_{request_id}_{round_}')
            st.text_area(t('missed_note', lang), max_chars=NOTE_MAX, height=96, help=t('feedback_privacy', lang), key=f'missed_note_{request_id}_{round_}')
            st.form_submit_button(t('feedback_send', lang), type='primary', width='stretch', on_click=_missed, args=(request_id,))
        _show_error(f'missed_error_{request_id}', lang)
        if count := st.session_state.get(f'missed_count_{request_id}'):
            st.caption(':material/check: ' + t('missed_saved', lang, count=count))

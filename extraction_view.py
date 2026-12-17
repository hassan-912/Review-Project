"""What the report says about the Gemini reading: problems only, plus the requests-left counter."""
from __future__ import annotations

import streamlit as st

import gemini_strings  # noqa: F401  (registers strings)
from i18n import t


def _reset_text(value: str | None) -> str:
    if not value:
        return '—'
    from datetime import datetime
    from zoneinfo import ZoneInfo
    try:
        return datetime.fromisoformat(value).astimezone(ZoneInfo('Africa/Cairo')).strftime('%d %b %H:%M') + ' Cairo'
    except ValueError:
        return value


def status_message(status: dict | None, lang: str) -> str | None:
    """The one sentence staff see when Gemini did not read this file."""
    if not status or status.get('status') in (None, 'completed', 'not_configured'):
        return None
    return t('gemini_status_' + status['status'], lang, reset=_reset_text(status.get('resets_at')))


def render_incomplete(result: dict, lang: str = 'en') -> None:
    """Above the corrections: an empty list means nothing when the main documents were not read."""
    from gemini_extraction.service import incomplete, unread_essentials
    status = result.get('gemini_extraction')
    if incomplete(status):
        files = unread_essentials(status)
        st.error(t('review_incomplete_files' if files else 'review_incomplete', lang, files=', '.join(files)), icon=':material/error:')


def render_reading_problems(result: dict, lang: str = 'en') -> None:
    """Only what staff must act on: Gemini did not run, or files nobody could read."""
    status = result.get('gemini_extraction')
    if status is None:
        return
    if message := status_message(status, lang):
        st.warning(message, icon=':material/info:')
    elif missed := [name for name in status.get('missed') or [] if name in status.get('core_files', [name])
                    and name not in status.get('essential_files', [])]:
        # Extra supporting papers (school certificates, contracts) are not worth a message.
        st.caption(t('gemini_partial', lang, files=', '.join(missed)))
    if extra := [name for name in status.get('not_read') or [] if name not in status.get('core_files', [])]:
        st.caption(t('extra_papers_not_read', lang, files=', '.join(extra)))


@st.cache_data(ttl=30, max_entries=8, show_spinner=False)
def _requests_left(model: str) -> dict:
    import gemini_gate
    return gemini_gate.requests_left(model)


def render_requests_left(lang: str = 'en') -> None:
    """One caption per configured model; silent until Gemini extraction is set up."""
    from settings import setting
    from gemini_usage import require_paid_tier
    try:
        # Only once Gemini extraction is fully set up (paid key); before that there is nothing to count.
        require_paid_tier()
    except ValueError:
        return
    if not setting('GEMINI_API_KEY'):
        return
    try:
        from gemini_usage import extraction_model, review_models
        models = list(dict.fromkeys([extraction_model(), review_models()[0]]))
        for model in models:
            left = _requests_left(model)
            st.caption(t('gemini_requests_left', lang, left=left['left_today'], limit=left['limit'], model=model,
                         reset=_reset_text(left['resets_at'].isoformat() if left['resets_at'] else None)))
    except Exception:
        # Before the migration is applied (or when Supabase is unreachable) the counter is just hidden.
        return

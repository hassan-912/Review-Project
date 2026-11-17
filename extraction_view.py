"""Report section listing every value Gemini read, its confidence and where it is printed."""
from __future__ import annotations

import streamlit as st

import gemini_strings  # noqa: F401  (registers strings)
from i18n import isolated_value, t
from monitoring import capture_error

BADGE = {'high': 'green', 'medium': 'orange', 'low': 'red'}
ICON = {'high': ':material/check_circle:', 'medium': ':material/help:', 'low': ':material/error:'}
ORDER = {'low': 0, 'medium': 1, 'high': 2}


def _label(prefix: str, key: str, lang: str) -> str:
    from i18n import STRINGS
    return t(prefix + key, lang) if prefix + key in STRINGS else key.replace('_', ' ')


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


def rows(document: dict, lang: str) -> list[dict]:
    fields = sorted(document['fields'].values(), key=lambda field: ORDER[field['confidence']])
    return [{
        t('extracted_col_field', lang): _label('xfield_', field['field'], lang),
        t('extracted_col_value', lang): '' if field['value'] is None else isolated_value(field['value'], lang),
        t('extracted_col_confidence', lang): t('confidence_' + field['confidence'], lang),
        t('extracted_col_page', lang): field['page'],
        t('extracted_col_source', lang): field['quote'] or '',
        t('extracted_reasons', lang): '; '.join(field['reasons']) if field['confidence'] != 'high' else '',
    } for field in fields]


def _show_on_document(document: dict, result: dict, lang: str, index: int):
    located = [field for field in document['fields'].values() if field['page'] and (field['quote'] or field['box'])]
    if not located or not result.get('source_files'):
        return
    labels = {field['field']: _label('xfield_', field['field'], lang) for field in located}
    choice = st.selectbox(t('extracted_show_on_document', lang), [None, *labels], key=f'extracted_show_{index}',
                          format_func=lambda key: '—' if key is None else labels[key])
    if choice is None:
        return  # crops are rendered only on request
    field = next(item for item in located if item['field'] == choice)
    from evidence import render_source
    try:
        image = render_source(dict(source_file=document['filename'], page=field['page'], text=field['quote'] or '',
                                   value=field['value'], box=field['box'], local_source=True), result['source_files'])
    except Exception as error:
        capture_error(error, 'extracted_field_crop')
        image = None
    if image:
        st.image(image[0], width='content')
    else:
        st.caption(t('error_region_unavailable', lang))


def render_extracted_data(result: dict, lang: str = 'en') -> None:
    status = result.get('gemini_extraction')
    if status is None:
        return
    st.subheader(t('extracted_heading', lang))
    if message := status_message(status, lang):
        st.warning(message, icon=':material/info:')
        return
    if status.get('status') != 'completed':
        return
    documents = status.get('documents') or []
    low = sum(field['confidence'] == 'low' for document in documents for field in document['fields'].values())
    st.caption(t('extracted_engine_gemini', lang, model=status.get('model') or 'Gemini'))
    if low:
        st.warning(t('extracted_low_count', lang, count=low), icon=':material/error:')
    for index, document in enumerate(documents):
        confidences = [field['confidence'] for field in document['fields'].values()]
        worst = min(confidences, key=ORDER.get) if confidences else 'medium'
        pages = ', '.join(str(page) for page in document['pages'])
        title = f"{_label('doctype_', document['doc_type'], lang)} · {document['filename']} · {t('extracted_pages', lang, pages=pages)}"
        with st.expander(title, expanded=worst == 'low', icon=ICON[worst]):
            if not document['fields']:
                st.caption(t('extracted_no_fields', lang))
                continue
            # Field, value and confidence stay pinned so they remain visible on phones and in RTL.
            pinned = {t(key, lang): st.column_config.TextColumn(pinned=True)
                      for key in ('extracted_col_field', 'extracted_col_value', 'extracted_col_confidence')}
            st.dataframe(rows(document, lang), hide_index=True, column_config=pinned, key=f'extracted_table_{index}')
            _show_on_document(document, result, lang, index)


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

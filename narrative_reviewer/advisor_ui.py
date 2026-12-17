"""Whole-file consistency, recommendations and draft documents, shown at the top of the report."""
import streamlit as st

import narrative_reviewer.advisor_strings  # noqa: F401  (registers strings)
from i18n import STRINGS, t

COLOR = {'match': 'green', 'mismatch': 'red', 'unclear': 'orange'}
ICON = {'match': ':material/check_circle:', 'mismatch': ':material/error:', 'unclear': ':material/help:'}
PRIORITY = {'must_fix': 'red', 'should_fix': 'orange', 'optional': 'gray'}


def _label(prefix, key, lang):
    for name in (prefix + key, 'doc_' + key):
        if name in STRINGS:
            return t(name, lang)
    return key.replace('_', ' ')


def _checks(advice, lang):
    for index, check in enumerate(advice['checks']):
        if check['status'] == 'match':
            continue
        title = f"{_label('advice_topic_', check['topic'], lang)} · {t('advice_status_' + check['status'], lang)}"
        with st.expander(title, icon=ICON[check['status']], expanded=check['status'] == 'mismatch', key=f'advice_check_{index}'):
            sure = all(fact['certain'] for fact in check['facts'])
            st.dataframe([{
                t('advice_col_document', lang): _label('doctype_', fact['document'], lang),
                t('extracted_col_field', lang): _label('xfield_', fact['field'], lang),
                t('extracted_col_value', lang): fact['value'],
                t('advice_col_file', lang): f"{fact['file']}" + (f" · {t('page', lang)} {fact['page']}" if fact['page'] else ''),
                **({} if sure else {t('advice_col_certain', lang): t('advice_yes' if fact['certain'] else 'advice_check_it', lang)}),
            } for fact in check['facts']], hide_index=True, width='stretch', key=f'advice_facts_{index}')


def _recommendations(advice, lang):
    for index, item in enumerate(advice['recommendations']):
        with st.container(border=True, key=f'advice_recommendation_{index}'):
            st.badge(t('advice_' + item['priority'], lang), color=PRIORITY[item['priority']])
            st.text(_label('doctype_', item['document'], lang) + ': ' + item['action'])


def _drafts(advice, lang):
    from draft_export import letter_docx, plan_docx
    letter, plan = advice['motivation_letter'], advice['travel_plan']
    if not letter and not plan:
        return
    st.subheader(t('advice_drafts', lang))
    names = ([('letter', t('advice_letter', lang))] if letter else []) + ([('plan', t('advice_plan', lang))] if plan else [])
    for (kind, _), tab in zip(names, st.tabs([label for _, label in names])):
        with tab:
            if kind == 'letter':
                if advice['placeholders']:
                    st.info(t('advice_placeholders', lang, items=' '.join(advice['placeholders'])))
                if advice['unsupported']:
                    st.error(t('advice_unsupported', lang, items=', '.join(advice['unsupported'])))
                text = st.text_area(t('advice_letter', lang), letter, height=420, key='advice_letter_text', label_visibility='collapsed')
                st.download_button(t('advice_download_letter', lang), lambda: letter_docx(text), file_name='MG-motivation-letter-draft.docx',
                                   icon=':material/download:', on_click='ignore', key='advice_letter_download')
            else:
                rows = st.data_editor([{key: day[key] for key in ('date', 'city', 'plan', 'transport', 'overnight')} for day in plan],
                                      hide_index=True, width='stretch', key='advice_plan_table', disabled=['date'],
                                      column_config={key: st.column_config.TextColumn(t('advice_plan_' + key, lang), width='large' if key == 'plan' else None)
                                                     for key in ('date', 'city', 'plan', 'transport', 'overnight')})
                st.download_button(t('advice_download_plan', lang), lambda: plan_docx(rows, 'Travel plan'), file_name='MG-travel-plan-draft.docx',
                                   icon=':material/download:', on_click='ignore', key='advice_plan_download')


def render_advice(result, lang='en'):
    advice = result.get('file_advice')
    if not advice:
        return
    st.subheader(t('advice_heading', lang))
    show = {'consistent': st.success, 'inconsistent': st.error, 'unclear': st.warning}[advice['verdict']]
    show(t('advice_verdict_' + advice['verdict'], lang))
    if advice.get('unread'):
        st.error(t('advice_unread', lang, files=', '.join(advice['unread'])), icon=':material/visibility_off:')
    if agreed := [_label('advice_topic_', check['topic'], lang) for check in advice['checks'] if check['status'] == 'match']:
        with st.container(horizontal=True, key='advice_agreed'):
            for topic in dict.fromkeys(agreed):
                st.badge(topic, icon=ICON['match'], color=COLOR['match'])
    _checks(advice, lang)
    if advice['recommendations']:
        st.subheader(t('advice_recommendations', lang))
        _recommendations(advice, lang)
    _drafts(advice, lang)

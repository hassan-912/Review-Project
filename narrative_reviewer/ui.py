"""Gemini findings are advisory, source checked and isolated to the current session."""
import streamlit as st
from i18n import t
from settings import setting
from .packet import build_packet


def _files_may_go_to_gemini():
    """The office allows Gemini to see documents (paid tier, or the explicit free-tier opt-in)."""
    from gemini_usage import require_paid_tier
    try:
        require_paid_tier()
        return True
    except ValueError:
        return False


SLOW_UPLOAD_S=15


def _upload_seconds(result,packet):
    """Estimate from this review's own Gemini requests; 0 when nothing was measured."""
    timings=[row for row in (result.get('gemini_extraction') or {}).get('timings') or [] if row.get('first_chunk_s') and row.get('sent_bytes')]
    if not timings:return 0
    speed=sum(row['sent_bytes'] for row in timings)*min(3,len(timings))/sum(row['first_chunk_s'] for row in timings)
    return sum(len(item['data']) for item in packet['attachments'])/speed


def _without_scans(packet):
    """On a slow connection the letter is checked against the extracted facts; the scans are named as unread."""
    from .contracts import Packet,packet_digest
    attached={item['document_id'] for item in packet['attachments']}
    packet={**packet,'attachments':[],'limitations':list(packet['limitations'])}
    documents=[]
    for document in packet['documents']:
        if document['id'] in attached:
            pages=[{**page,'method':'unreadable','provisional':True} if page['method']=='pdf_visual' else page for page in document['pages']]
            document={**document,'pages':pages,'context_mode':'full_text'}
            packet['limitations'].append(f"{document['filename']}: not compared with the letter because the internet connection is slow.")
        documents.append(document)
    packet.update(documents=documents,limitations=packet['limitations'][:100]);packet.pop('request_id',None)
    packet['request_id']=packet_digest(packet)
    return Packet.model_validate(packet).model_dump()


def prepare(result,lang):
    if 'narrative_packet' not in result or result['narrative_packet']['language']!=lang:
        result['narrative_packet']=build_packet(result['source_files'],result['extraction'],
            result.get('review_country','unknown'),lang,original_uploads=result.get('narrative_original_roles'),rates=result.get('exchange_snapshot'),converted_sources=result.get('converted_sources'),
            visual_scans=_files_may_go_to_gemini())
        if result['narrative_packet']['attachments'] and _upload_seconds(result,result['narrative_packet'])>SLOW_UPLOAD_S:
            result['narrative_packet']=_without_scans(result['narrative_packet'])
        result.pop('narrative_review',None)
    return result['narrative_packet']


UNREACHABLE=('auth_unavailable','service_unavailable','quota_unavailable')


def _access_confirmed(authorize,lang):
    """A dropped connection hides only this section; the finished report stays on screen."""
    if not authorize:return True
    from accounts import AccountError
    try:authorize()
    except AccountError as exc:
        if str(exc) not in UNREACHABLE:raise
        st.warning(t('auth_unavailable',lang))
        return False
    return True


def render_narrative_review(result,lang='en',authorize=None,run_remote=None,advice_area=None):
    import narrative_reviewer.advisor_strings  # noqa: F401  (registers strings)
    from .advisor_ui import render_advice
    advice_area=advice_area if advice_area is not None else st.container()
    letter_wanted=bool(result.get('narrative_requested'))
    if not letter_wanted and not result.get('advice_requested'):return
    if letter_wanted:st.subheader(t('reasoning_title',lang))
    if not setting('GEMINI_API_KEY'):
        st.warning(t('gemini_config_missing',lang))
        return
    if not _access_confirmed(authorize,lang):return
    packet=result.get('narrative_packet')
    review=result.get('narrative_review')
    stale=packet and packet['language']!=lang
    if not review or review.get('status')=='unavailable' or stale or result.get('advice_requested') and not result.get('file_advice'):
        autorun=bool(result.pop('narrative_autorun',False)) and not stale and run_remote is not None
        if autorun or st.button(t('reasoning_run',lang),key='reasoning_run',disabled=run_remote is None):
            if not _access_confirmed(authorize,lang):
                if autorun:result['narrative_autorun']=True
                return
            status_area=st.empty()
            def _on_status(phase,**kwargs):
                if phase=='gate_wait':
                    status_area.info(t('reasoning_gate_wait',lang,seconds=kwargs.get('seconds',0)))
                elif phase=='sending':
                    status_area.info(t('reasoning_sending',lang))
                elif phase=='processing':
                    status_area.info(t('reasoning_processing',lang))
            try:
                status_area.info(t('reasoning_sending',lang))
                working=advice_area.empty()
                if result.get('advice_requested'):working.info(t('advice_working',lang),icon=':material/compare_arrows:')
                packet=prepare(result,lang) if letter_wanted else None
                extra={}
                if result.get('advice_requested'):
                    from .advisor import build_brief
                    brief=build_brief(result,lang,packet)
                    if brief:extra['brief']=brief
                if packet or extra:
                    result['narrative_review']=run_remote(packet,on_status=_on_status,**extra)
                    advice=result['narrative_review'].pop('advice',None)
                    if advice:result['file_advice']=advice
                status_area.empty();working.empty()
            except Exception as exc:
                status_area.empty();working.empty()
                from accounts import AccountError,ReviewLimitError
                if isinstance(exc,ReviewLimitError):
                    st.error(t('rate_limited_details',lang,period=t(exc.period,lang),**exc.details))
                elif isinstance(exc,AccountError) and str(exc) not in UNREACHABLE:raise
                else:
                    result['narrative_review']=dict(status='unavailable',findings=[],limitations=[])
    with advice_area:
        if result.get('file_advice'):render_advice(result,lang)
        elif result.get('advice_requested') and result.get('narrative_review'):st.warning(t('advice_failed',lang))
    if not letter_wanted:return
    if stale and (not packet or packet['language']!=lang):return
    packet=result.get('narrative_packet')
    review = result.get('narrative_review')
    if not review:
        return
    if review['status'] == 'unavailable':
        st.warning(t('reasoning_unavailable', lang))
        return
    if review.get('fallback_used'):st.caption(t('reasoning_fallback_used',lang,first=(review.get('models_attempted') or ['Gemini'])[0],used=review.get('model') or 'Gemini'))
    if review['status'] != 'complete':
        st.warning(t('reasoning_partial', lang))
    if not review['findings'] and not review.get('bank_flags'):
        st.info(t('reasoning_no_findings', lang))
    docs = {doc['id']:doc for doc in packet['documents']}
    current_section=None
    for finding in review['findings']:
        if finding['section']!=current_section:
            current_section=finding['section'];st.subheader(t('doc_'+current_section,lang))
        with st.container(border=True):
            st.text(finding['title'])
            for citation in finding['citations']:
                doc = docs[citation['document_id']]
                label='text_section' if any(p['method']=='native_text' for p in doc['pages']) else 'page'
                st.text(f'{doc["filename"]} · {t(label, lang)} {citation["page"]}')
                if citation.get('visual'):st.caption(t('review_visual_quote',lang))
                st.text(citation['quote'])
            st.text(t('review_action_'+finding.get('action','verify'),lang)+': '+finding['suggestion'])
    from .financial_ui import render_financial
    render_financial(review,packet,lang)
    if review['limitations']:
        with st.expander(t('reasoning_limitations', lang)):
            for note in review['limitations']:
                st.text(note)

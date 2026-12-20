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


def _send_scans_again():
    """GEMINI_REVIEW_SCANS: yes, no, or auto (the default: no on the free tier). The scans were already read once;
    sending them again costs about 560 input tokens a page, so the free tier checks them through the facts read."""
    value=(setting('GEMINI_REVIEW_SCANS') or 'auto').strip().casefold()
    if value in ('yes','no'):return value=='yes'
    return (setting('GEMINI_BILLING_TIER') or '').strip().casefold()=='paid'


def _without_scans(packet,reason='slow'):
    """On a slow connection the letter is checked against the extracted facts; the scans are named as unread."""
    from .contracts import Packet,packet_digest
    attached={item['document_id'] for item in packet['attachments']}
    packet={**packet,'attachments':[],'limitations':list(packet['limitations'])}
    documents=[]
    for document in packet['documents']:
        if document['id'] in attached:
            pages=[{**page,'method':'unreadable','provisional':True} if page['method']=='pdf_visual' else page for page in document['pages']]
            document={**document,'pages':pages,'context_mode':'full_text'}
            packet['limitations'].append(f"{document['filename']}: not compared with the letter because the internet connection is slow." if reason=='slow'
                                         else f"{document['filename']}: checked through the facts already read, not sent to Gemini again.")
        documents.append(document)
    packet.update(documents=documents,limitations=packet['limitations'][:100]);packet.pop('request_id',None)
    packet['request_id']=packet_digest(packet)
    return Packet.model_validate(packet).model_dump()


def prepare(result,lang):
    if 'narrative_packet' not in result or result['narrative_packet']['language']!=lang:
        result['narrative_packet']=build_packet(result['source_files'],result['extraction'],
            result.get('review_country','unknown'),lang,original_uploads=result.get('narrative_original_roles'),rates=result.get('exchange_snapshot'),converted_sources=result.get('converted_sources'),
            visual_scans=_files_may_go_to_gemini())
        if result['narrative_packet']['attachments'] and not _send_scans_again():
            result['narrative_packet']=_without_scans(result['narrative_packet'],'saving')
        elif result['narrative_packet']['attachments'] and _upload_seconds(result,result['narrative_packet'])>SLOW_UPLOAD_S:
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
    _render_team_cards(review,docs,result,lang)
    from .financial_ui import render_financial
    render_financial(review,packet,lang)
    if review['limitations']:
        with st.expander(t('reasoning_limitations', lang)):
            for note in review['limitations']:
                st.text(note)


LEVEL_ORDER={'must':0,'should':1,'verify':2}


def _shot(citation,docs,result,kind):
    """A marked crop of the quoted words, or None when they cannot be placed on the page."""
    from evidence import render_error_region
    doc=docs.get(citation['document_id'])
    if not doc or not result.get('source_files'):return None
    location=dict(source_file=doc['filename'],page=citation['page'],field_name='ai_review',
                  value=citation['quote'],text=citation['quote'])
    cache=result.setdefault('ai_review_shots_v1',{})
    key=repr(sorted(location.items()))+kind
    if key not in cache:
        try:cache[key]=render_error_region(location,result['source_files'],kind=kind)
        except Exception:cache[key]=None
    return cache[key]


def _render_team_cards(review,docs,result,lang):
    """The same output as MG's Claude reviewer: numbered cards, screenshots, then a short Arabic team note."""
    from html import escape
    findings=sorted(review['findings'],key=lambda f:LEVEL_ORDER.get(f.get('level','verify'),2))
    for number,finding in enumerate(findings,1):
        level=finding.get('level','verify')
        files=list(dict.fromkeys(docs[c['document_id']]['filename'] for c in finding['citations'] if c['document_id'] in docs))
        with st.container(border=True,key=f'ai_card_{number}'):
            st.html(f'<div class="ai-head"><span class="problem-no">{number}</span><bdi dir="auto">{escape(" · ".join(files))}</bdi>'
                    f'<span class="pill level-{level}">{escape(t("ai_level_"+level,lang))}</span></div>')
            columns=st.columns(2)
            for index,citation in enumerate(finding['citations'][:2]):
                kind='incorrect' if index==0 else 'correct'
                with columns[index]:
                    st.html(f'<div class="shot-label {kind}">{escape(t("ai_found" if index==0 else "ai_compare",lang))}</div>')
                    shot=_shot(citation,docs,result,kind)
                    if shot:st.image(shot[0],width='content')
                    else:st.html('<blockquote class="ai-quote"><bdi dir="auto">'+escape(citation['quote'])+'</bdi></blockquote>')
                    doc=docs.get(citation['document_id'])
                    if doc:st.caption(f"{doc['filename']} · {t('page',lang)} {citation['page']}"+(' · '+t('review_visual_quote',lang) if citation.get('visual') else ''))
            note=finding.get('ar') or f"{finding['title']}. {finding['suggestion']}"
            st.html('<p class="team-note" dir="'+('rtl' if finding.get('ar') else 'auto')+'" lang="'+('ar' if finding.get('ar') else lang)+'">'+escape(note)+'</p>')
            from feedback import render_feedback
            render_feedback(f"ai.{finding.get('code','other')}:{finding['section']}",'ai',result.get('attempt_id') or '',f'ai_{number}',lang)
    if review.get('story'):
        st.subheader(t('ai_story',lang),anchor=False)
        st.html('<ul class="ai-story" dir="rtl" lang="ar">'+''.join('<li>'+escape(line)+'</li>' for line in review['story'])+'</ul>')

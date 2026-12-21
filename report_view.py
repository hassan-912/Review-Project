"""Corrections-only website output and verifiable review provenance."""
from html import escape
from collections import Counter

import streamlit as st

from i18n import STRINGS,t,issue_text,document_label
from pdf_report import build_pdf_report
from review_checklist import build_checklist
from evidence import render_error_region
from monitoring import capture_error
from validator import is_issued_insurance_identity


def _marked(value,other):
    """Escaped text with only the differing words (or digits of a number) underlined and bold."""
    import re
    from difflib import SequenceMatcher
    from evidence import wrong_words
    plain=escape(value)
    if not other or value==other or re.search(r'\d{4}-\d{2}',value+other):return plain
    mark=lambda text:'<mark style="background:rgba(255,193,7,.45);color:inherit;border-radius:4px;padding:0 .15em">'+escape(text)+'</mark>'
    if re.fullmatch(r'[A-Z0-9]{5,20}',value) and re.fullmatch(r'[A-Z0-9]{5,20}',other) and re.search(r'\d',value):
        return ''.join(mark(value[a:b]) if kind!='equal' else escape(value[a:b])
                       for kind,a,b,_,_ in SequenceMatcher(None,value,other,autojunk=False).get_opcodes() if b>a)
    if re.search(r'\d',value+other) or len(value.split())<2 or not set(re.findall(r'\w+',value.casefold()))&set(re.findall(r'\w+',other.casefold())):return plain
    wrong,_=wrong_words(value,other)
    out,number=[],-1
    for part in re.split(r'(\w+)',value):
        if re.fullmatch(r'\w+',part):
            number+=1;out.append(mark(part) if number in wrong else escape(part))
        else:out.append(escape(part))
    return ''.join(out)


def _value_html(value,kind,lang,label=None,other=None):
    missing=value is None or value==''
    value=t('missing_value',lang) if missing else str(value)
    label=label or t('incorrect_value' if kind=='incorrect' else 'correct_value',lang)
    return '<div class="comparison-value '+kind+'"><div class="comparison-label">'+escape(label)+'</div><bdi dir="auto">'+(escape(value) if missing else _marked(value,other))+'</bdi></div>'


def _source_text(locations,lang):
    return ' · '.join(dict.fromkeys(f"{location['source_file']} ({t('text_section' if location.get('native_section') else 'page',lang)} {location.get('native_section') or location.get('page',1)})"
        for location in locations if location.get('source_file')))


def _document_heading(issue,lang):
    st.subheader(document_label(issue.document_name.split(' (')[0],lang),anchor=False)
    names=list(dict.fromkeys(location['source_file'] for location in issue.evidence if location.get('source_file')))
    if names:
        st.html('<div class="correction-files">'+''.join('<div><bdi dir="auto">'+escape(name)+'</bdi></div>' for name in names)+'</div>')


def correction_images(issue,result):
    """The same highlighted pictures for the PDF. Runs on the download worker, so no page output here."""
    if issue.field_name=='hotel_coverage_gap' or not result.get('source_files'):return []
    cache,found=result.setdefault('correction_images_v4',{}),[]
    for location in issue.evidence[:2]:
        if location.get('native_section'):continue
        location=dict(location,expected=issue.expected_value);key=repr(sorted(location.items()))
        if key not in cache:
            try:cache[key]=render_error_region(location,result['source_files'])
            except Exception as exc:
                capture_error(exc,'field_screenshot');cache[key]=None
        if cache[key]:found.append(cache[key][0])
    # The printed reference value (green), as on the screen.
    shots=result.setdefault('reference_images_v1',{})
    for location in [l for l in issue.reference_evidence if not l.get('preview') and not l.get('native_section')
                     and l.get('value')==issue.expected_value][:2]:
        key=repr(sorted(location.items()))
        if key not in shots:
            try:shots[key]=render_error_region(location,result['source_files'],kind='correct')
            except Exception as exc:
                capture_error(exc,'reference_screenshot');shots[key]=None
        if shots[key]:found.append((shots[key][0],'correct'))
    return found


def _error_screenshots(issue,result,lang):
    # A missing night has no incorrect printed value to mark in a screenshot.
    if issue.field_name=='hotel_coverage_gap':return []
    if not result or not result.get('source_files') or not issue.evidence:return []
    cache=result.setdefault('correction_images_v4',{})
    shown=[]
    for location in issue.evidence[:2]:
        if location.get('native_section'):continue
        location=dict(location,expected=issue.expected_value)
        key=repr(sorted(location.items()))
        if key not in cache:
            if len(cache)>=24:cache.pop(next(iter(cache)))
            try:
                with st.spinner(t('screenshot_working',lang)):cache[key]=render_error_region(location,result['source_files'])
            except Exception as exc:
                capture_error(exc,'field_screenshot')
                cache[key]=None
        if image:=cache[key]:
            png,page,_=image
            st.image(png,width='content')
            shown.append(dict(location,page=page))
    if not shown:st.caption(t('error_region_unavailable',lang))
    return shown


def _reference_screenshots(issue,result,lang):
    """Show only the actual printed reference value, never a calculated threshold."""
    if not result or not result.get('source_files'):return []
    locations=[location for location in issue.reference_evidence
               if not location.get('preview') and not location.get('native_section') and location.get('value')==issue.expected_value]
    cache=result.setdefault('reference_images_v1',{})
    shown=[]
    for location in locations[:2]:
        key=repr(sorted(location.items()))
        if key not in cache:
            if len(cache)>=24:cache.pop(next(iter(cache)))
            try:cache[key]=render_error_region(location,result['source_files'],kind='correct')
            except Exception as exc:
                capture_error(exc,'reference_screenshot');cache[key]=None
        if image:=cache[key]:
            png,page,_=image
            st.text(t('reference_source',lang)+': '+_source_text([dict(location,page=page)],lang))
            st.image(png,width='content')
            shown.append(dict(location,page=page))
    return shown


def filter_findings(findings,lang,key):
    """Filter only the rendered list; retain every source and export entry."""
    documents=list(dict.fromkeys(issue.document_name for issue in findings))
    visible=findings
    if len(documents)>1:
        counts=Counter(issue.document_name for issue in findings)
        all_documents='__all_documents__'
        options=[all_documents,*documents]
        widget_key=f'{key}_{lang}'
        previous=st.session_state.get(key,all_documents)
        if widget_key not in st.session_state and previous in options:
            st.session_state[widget_key]=previous
        selected=st.selectbox(t('report_filter_label',lang),options,key=widget_key,
            format_func=lambda name:t('report_all_documents',lang) if name==all_documents else
                f"{document_label(name.split(' (')[0],lang)} ({counts[name]})")
        st.session_state[key]=selected
        if selected!=all_documents:visible=[issue for issue in findings if issue.document_name==selected]
    if len(documents)>1:
        st.caption(t('report_visible_findings',lang,shown=len(visible),total=len(findings)))
    return visible


LEVELS=('must','should','verify')
_RULE_LEVEL={'CRITICAL':'must','HIGH':'must','MEDIUM':'should','LOW':'verify'}


def rule_level(issue):
    return _RULE_LEVEL.get(getattr(issue.severity,'value',str(issue.severity)),'should')


def problem_list(issues,result):
    """Rule corrections and AI findings in one list, most serious first: ('rule'|'ai', item, level)."""
    from narrative_reviewer.ui import ai_findings
    items=[('rule',issue,rule_level(issue)) for issue in issues if issue.affects_score]
    items+=[('ai',finding,finding.get('level') or 'verify') for finding in ai_findings(result or {})]
    return sorted(items,key=lambda item:LEVELS.index(item[2]) if item[2] in LEVELS else 2)


def _line(source,item):
    from team_notes import summary_line
    return summary_line(item) if source=='rule' else item.get('ar') or item['title']


def render_summary(items,lang):
    """Every problem in one numbered line, so the first screen says everything."""
    rows=''.join(f'<li><a href="#problem-{number}"><span class="pill level-{level}">{escape(t("ai_level_"+level,lang))}</span> '
                 f'<span>{escape(_line(source,item))}</span></a></li>' for number,(source,item,level) in enumerate(items,1))
    st.html(f'<h2 class="level-head"><span>{escape(t("summary_heading",lang))}</span></h2>'
            f'<div class="report-card problem-summary"><ol dir="rtl" lang="ar">{rows}</ol></div>')


def _rule_card(issue,number,level,result,lang):
    from team_notes import team_note
    with st.container(border=True,key=f'card_correction_{number}'):
        files=list(dict.fromkeys(location['source_file'] for location in issue.evidence if location.get('source_file')))
        name=document_label(issue.document_name.split(' (')[0],lang)
        st.html(f'<div class="ai-head" id="problem-{number}"><span class="problem-no">{number}</span>'
                f'<bdi dir="auto">{escape(" · ".join([name,*files]))}</bdi><span class="pill level-{level}">{escape(t("ai_level_"+level,lang))}</span></div>')
        if issue.field_name=='passport_upload':
            st.error(t('passport_upload_missing',lang))
            return
        with st.container(key=f'evidence_correction_{number}'):
            checked,reference=st.columns(2)
            with checked:
                st.html('<div class="shot-label incorrect">'+escape(t('ai_found',lang))+'</div>')
                shown=_error_screenshots(issue,result,lang)
                if not shown:st.html(_value_html(issue.found_value,'incorrect',lang,other=issue.expected_value))
                if source:=_source_text(shown or issue.evidence,lang):st.caption(source)
            with reference:
                st.html('<div class="shot-label correct">'+escape(t('should_match',lang))+'</div>')
                if not _reference_screenshots(issue,result,lang):
                    label=t('gap_required_coverage',lang) if issue.field_name=='hotel_coverage_gap' else None
                    if is_issued_insurance_identity(issue):label=t('passport_value',lang)
                    st.html(_value_html(issue.expected_value,'correct',lang,label,other=issue.found_value))
                    if source:=_source_text(issue.reference_evidence,lang):st.caption(source)
        st.html('<p class="team-note" dir="rtl" lang="ar">'+escape(team_note(issue,result))+'</p>')
        from accounts import issue_code_list
        from feedback import render_feedback
        code=next(iter(issue_code_list([issue])),'')
        render_feedback(code,'rule',(result or {}).get('attempt_id') or '',f'rule_{number}',lang)


def render_findings(issues,result=None,lang='en'):
    """The problems the way MG's Claude reviewer shows them: at a glance, then one section per level."""
    from narrative_reviewer.ui import ai_card
    items=problem_list(issues,result or {})
    if not items:
        from gemini_extraction.service import incomplete
        if not incomplete((result or {}).get('gemini_extraction')):st.info(t('no_confirmed_mismatches',lang))
        return
    render_summary(items,lang)
    for level in LEVELS:
        group=[(number,source,item) for number,(source,item,lvl) in enumerate(items,1) if lvl==level]
        if not group:continue
        st.html(f'<h2 class="level-head"><span>{escape(t("ai_level_"+level,lang))}</span><span class="pill level-{level}">{len(group)}</span></h2>')
        for number,source,item in group:
            if source=='rule':_rule_card(item,number,level,result,lang)
            else:ai_card(item,number,result or {},lang)


def verdict_data(result,items,lang):
    from gemini_extraction.service import incomplete
    counts={level:sum(1 for *_,lvl in items if lvl==level) for level in LEVELS}
    word='fix' if counts['must'] or counts['should'] else 'unsure' if counts['verify'] or incomplete(result.get('gemini_extraction')) else 'ready'
    data=result['extraction']
    country=result.get('review_country')
    where=t('country_'+country,lang) if country and 'country_'+country in STRINGS else (getattr(data,'main_schengen_destination','') or '')
    trip=t('trip_'+result['trip_type'],lang) if result.get('trip_type') else ''
    files=sum(len(group) for group in (result.get('source_files') or {}).values())
    return dict(word=word,counts=counts,score=round(result['score'].score),
                extra=[' · '.join(x for x in (where,trip) if x),t('docs_read',lang,count=files)],where=where)


def render_verdict(result,items,lang,download):
    """Score ring, result in one word, counts, and the PDF."""
    v=verdict_data(result,items,lang)
    pills=''.join(f'<span class="pill level-{level}">{escape(t("ai_level_"+level,lang))} · {v["counts"][level]}</span>' for level in LEVELS)
    pills+=''.join(f'<span class="pill">{escape(part)}</span>' for part in v['extra'] if part)
    score,word=v['score'],v['word']
    with st.container(key='report_verdict'):
        st.html(f'<div class="report-card verdict v-{word}"><div class="score" role="img" aria-label="{escape(t("score_label",lang))}: {score}%" style="--p:{score}">'
                f'<b>{score}%</b><span>{escape(t("score_label",lang))}</span></div><div><div class="word">{escape(t("res_"+word,lang))}</div>'
                f'<p>{escape(t("res_"+word+"_p",lang))}</p><div class="counts">{pills}</div><p class="fine">{escape(t("score_how",lang))}</p></div></div>')
        st.download_button(t('download_corrections',lang),download,file_name='MG-file-review.pdf',
            mime='application/pdf',icon=':material/download:',on_click='ignore')


def _documents(result,lang):
    """(missing document names, (file, type, state) rows) from the review checklist."""
    try:checklist=build_checklist(result)
    except Exception as exc:
        capture_error(exc,'review_checklist');return [],[]
    missing=[t('doc_'+key,lang) for key in checklist.get('missing') or []]
    rows=[(name,t('doc_'+group['category'],lang),state) for group in checklist.get('documents') or [] for name,state in group['files']]
    return missing,rows


def render_missing(missing,lang):
    if missing:
        st.html(f'<h2 class="level-head"><span>{escape(t("missing_heading",lang))}</span><span class="pill level-must">{len(missing)}</span></h2>'
                '<div class="report-card"><ul class="missing-list">'+''.join(f'<li><span class="pill level-must">{escape(t("pdf_missing",lang))}</span><span>{escape(name)}</span></li>' for name in missing)+'</ul></div>')


def render_document_table(rows,lang):
    if rows:
        with st.expander(f"{t('pdf_documents',lang)} · {len(rows)}"):
            st.html('<table class="docs-table"><tbody>'+''.join(
                f'<tr><td><bdi dir="auto">{escape(name)}</bdi></td><td>{escape(kind)}</td><td><span class="pill {"level-ok" if state in ("reviewed","ok") else "level-verify"}">'
                f'{escape(t("pdf_reviewed",lang) if state in ("reviewed","ok") else t("pdf_"+state,lang) if "pdf_"+state in STRINGS else state)}</span></td></tr>'
                for name,kind,state in rows)+'</tbody></table>')


def report_data(result,issues,lang):
    """Everything the PDF prints, in the reviewer's order. Runs on the download worker: no page output."""
    from team_notes import team_note
    from corrections_pdf import _pictures
    from narrative_reviewer.ui import _shot
    from gemini_extraction.service import incomplete
    items=[]
    for number,(source,item,level) in enumerate(problem_list(issues,result),1):
        if source=='rule':
            document=document_label(item.document_name.split(' (')[0],lang)
            files=[document,*dict.fromkeys(place['source_file'] for place in item.evidence if place.get('source_file'))]
            pictures=[] if item.field_name=='passport_upload' else _pictures(correction_images(item,result))
            items.append(dict(number=number,level=level,files=files,pictures=pictures,
                              values=(item.found_value,item.expected_value),note=team_note(item,result),summary=_line(source,item)))
        else:
            docs=item.get('_docs') or {}
            files=list(dict.fromkeys(docs[c['document_id']]['filename'] for c in item['citations'] if c['document_id'] in docs))
            pictures=[]
            for index,citation in enumerate(item['citations'][:2]):
                shot=_shot(citation,docs,result,'incorrect' if index==0 else 'correct')
                if shot:pictures.append((shot[0],'wrong' if index==0 else 'compare'))
            quotes=[c['quote'] for c in item['citations'][:2]]+['']
            items.append(dict(number=number,level=level,files=files,pictures=pictures,values=(quotes[0],quotes[1]) if not pictures else None,
                              note=item.get('ar') or f"{item['title']}. {item['suggestion']}",summary=_line(source,item)))
    missing,rows=_documents(result,lang)
    story=(result.get('narrative_review') or {}).get('story') or []
    return dict(verdict=verdict_data(result,problem_list(issues,result),lang),items=items,missing=missing,documents=rows,story=story,
                incomplete=incomplete(result.get('gemini_extraction')))


def check_receipt(result):
    data=result['extraction']
    provenance=result.get('provenance') or data.review_provenance
    return dict(provenance,corrections=[dict(document=issue.document_name,field=issue.field_name,
        rule=issue.message_key,check_origin=issue.check_origin,found=issue.found_value,expected=issue.expected_value,
        sources=issue.evidence,references=issue.reference_evidence,explanation=issue.recommended_fix)
        for issue in result['issues'] if issue.affects_score],
        unverified_checks=sum(not issue.affects_score and issue.message_key!='identity.id_reference_note' for issue in result['issues']))


def render_report_view(result,lang='en',authorize_narrative=None,run_narrative=None):
    issues=result['issues']
    pdfs=result.setdefault('report_pdfs_v1',{})
    def download():
        # Streamlit calls this only when downloading, on its download worker.
        try:
            if lang not in pdfs:
                from corrections_pdf import build_report_pdf
                report=report_data(result,issues,lang)
                pdfs[lang]=build_report_pdf(report,lang,result.get('client_name',''),report['verdict']['where'])
            return pdfs[lang]
        except Exception as exc:
            capture_error(exc,'pdf_download')
            raise RuntimeError('Correction PDF could not be generated.') from None
    from narrative_reviewer.ui import run_ai_review,render_story,render_ai_extras
    # Nothing of the report shows until the whole review, AI read included, is finished.
    if not run_ai_review(result,lang,authorize_narrative,run_narrative):return
    render_verdict(result,problem_list(issues,result),lang,download)
    from extraction_view import render_incomplete,render_reading_problems
    render_incomplete(result,lang)
    render_findings(issues,result,lang)
    missing,rows=_documents(result,lang)
    render_missing(missing,lang)
    render_story(result,lang)
    render_document_table(rows,lang)
    render_ai_extras(result,lang,authorize_narrative,run_narrative)
    render_reading_problems(result,lang)
    from feedback import render_missed
    render_missed(result.get('attempt_id') or '',lang)

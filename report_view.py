"""Corrections-only website output and verifiable review provenance."""
from html import escape
from collections import Counter

import streamlit as st

from i18n import t,issue_text,document_label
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


def render_findings(issues,result=None,lang='en'):
    findings=[issue for issue in issues if issue.affects_score]
    st.subheader(t('corrections_title',lang,count=len(findings)))
    if not findings:
        from gemini_extraction.service import incomplete
        if not incomplete((result or {}).get('gemini_extraction')):st.info(t('no_confirmed_mismatches',lang))
        return
    for index,issue in enumerate(filter_findings(findings,lang,'correction_document_filter')):
        title,_=issue_text(issue,lang)
        with st.container(border=True,key=f'card_correction_{index}'):
            _document_heading(issue,lang)
            if issue.field_name=='passport_upload':
                st.error(t('passport_upload_missing',lang))
                continue
            st.html('<h4>'+escape(title)+'</h4>')
            with st.container(key=f'evidence_correction_{index}'):
                checked,reference=st.columns(2)
                with checked:
                    st.html(_value_html(issue.found_value,'incorrect',lang,other=issue.expected_value))
                    shown=_error_screenshots(issue,result,lang)
                    if source:=_source_text(shown or issue.evidence,lang):st.text(t('source',lang)+': '+source)
                with reference:
                    label=t('gap_required_coverage',lang) if issue.field_name=='hotel_coverage_gap' else None
                    if is_issued_insurance_identity(issue):label=t('passport_value',lang)
                    st.html(_value_html(issue.expected_value,'correct',lang,label,other=issue.found_value))
                    if source:=_source_text(issue.reference_evidence,lang):st.text(t('reference_source',lang)+': '+source)
                    _reference_screenshots(issue,result,lang)


def check_receipt(result):
    data=result['extraction']
    provenance=result.get('provenance') or data.review_provenance
    return dict(provenance,corrections=[dict(document=issue.document_name,field=issue.field_name,
        rule=issue.message_key,check_origin=issue.check_origin,found=issue.found_value,expected=issue.expected_value,
        sources=issue.evidence,references=issue.reference_evidence,explanation=issue.recommended_fix)
        for issue in result['issues'] if issue.affects_score],
        unverified_checks=sum(not issue.affects_score and issue.message_key!='identity.id_reference_note' for issue in result['issues']))


def render_report_view(result,lang='en',authorize_narrative=None,run_narrative=None):
    data,issues=result['extraction'],result['issues']
    writing=result.get('writing') or {}
    pdfs=result.setdefault('correction_pdfs_v5',{})
    def download():
        # Streamlit calls this only when downloading, on its download worker.
        try:
            if lang not in pdfs:
                pdfs[lang]=build_pdf_report(data,issues,result['score'],result.get('biz_result'),lang,
                    result.get('client_name',''),writing,corrections_only=True,checklist=build_checklist(result),
                    images=lambda issue:correction_images(issue,result))
            return pdfs[lang]
        except Exception as exc:
            capture_error(exc,'pdf_download')
            raise RuntimeError('Correction PDF could not be generated.') from None
    st.subheader(t('report_heading',lang))
    st.download_button(t('download_corrections',lang),download,file_name='MG-corrections.pdf',
        mime='application/pdf',icon=':material/download:',on_click='ignore')
    from extraction_view import render_incomplete
    render_incomplete(result,lang)
    advice_area=st.container()
    render_findings(issues,result,lang)
    from extraction_view import render_reading_problems
    render_reading_problems(result,lang)
    from narrative_reviewer.ui import render_narrative_review
    render_narrative_review(result,lang,authorize_narrative,run_narrative,advice_area)

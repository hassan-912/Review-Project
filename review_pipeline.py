"""UI-independent orchestration; extraction caching stays in the browser session."""
from extractor import extract_documents, _extract_pdf_text
from writing_review import writing_recommendations
from validator import run_validation
from business_checker import check_business_alignment
from scorer import calculate_score, _cover_letter_is_complete, _leave_is_confirmed
from supporting_review import check_supporting, extraction_quality
from evidence import attach_evidence
from document_sources import unique_uploads
from source_checks import printed_form_checks, translation_date_checks, reservation_and_title_checks
from finance_review import grounded_financial_data, assess_budget, exchange_rates,extract_booking_costs


CORE=('passport','visa_form','flight','hotel','insurance')
ONE_BOX='unsorted'


from uploads import ReviewNotRead  # noqa: E402  (light module, so app.py can catch it without the pipeline)


def sort_by_gemini(uploaded,status):
    """The one box, regrouped by what Gemini found each file to be (its first document);
    a file Gemini found nothing in stays as a supporting paper."""
    from gemini_extraction.bridge import CATEGORY
    kinds={}
    for doc in sorted((status or {}).get('documents') or [],key=lambda doc:min(doc.get('pages') or [0])):
        kinds.setdefault(doc['filename'],CATEGORY.get(doc['doc_type'],'supporting'))
    grouped={}
    for name,raw in uploaded.get(ONE_BOX,[]):
        grouped.setdefault(kinds.get(name,'supporting'),[]).append((name,raw))
    for category,group in uploaded.items():
        if category!=ONE_BOX:grouped.setdefault(category,[]).extend(group)
    return grouped


def _read_with_gemini_only(uploaded_files,gemini,log):
    """Everything in one box: Gemini says what each file is and reads it; code only checks its readings."""
    from extractor import VisaDocumentExtraction
    import gemini_extraction
    if gemini is None:raise ReviewNotRead({'status':'not_configured'})
    pending=gemini_extraction.start_extraction(uploaded_files,**gemini)
    if isinstance(pending,dict):
        log('log_gemini_off',reason=pending.get('status','?'))
        raise ReviewNotRead(pending)
    log('log_gemini_sent',count=len(getattr(pending,'files',None) or ()))
    extraction=VisaDocumentExtraction(extraction_mode='local')
    extraction.review_provenance={'factual_engine':'gemini_extraction','external_ai_requests':0,'sources':[]}
    log('log_gemini_wait')
    status=gemini_extraction.finish_extraction(pending,extraction,None)
    if (status or {}).get('status')!='completed':
        log('log_gemini_failed',reason=(status or {}).get('status','?'))
        raise ReviewNotRead(status)
    log('log_gemini_done')
    return extraction,status,sort_by_gemini(uploaded_files,status)


def _cap_unread(score,uploaded,extraction):
    """A file nobody could read must not look perfect: the score never exceeds the share of core documents read."""
    from dataclasses import replace
    if extraction.extraction_mode!='local':return score
    supplied=[key for key in CORE if uploaded.get(key)]
    read={record.get('category') for record in extraction.local_results
          if any((field or {}).get('status') in ('extracted','confirmed') for field in (record.get('fields') or {}).values())}
    if not supplied or set(supplied)<=read:return score
    return replace(score,score=min(score.score,round(100*len(read&set(supplied))/len(supplied),1)))


def review_documents(uploaded_files, lang="en", progress=None,extraction_cache=None,review_country=None,gemini=None,trip_type=None,note=None):
    """gemini: optional dict(client, session, attempt_id, on_wait) to read every document with Gemini."""
    import logging,time
    started=time.monotonic();timings={}
    def mark(name):
        # Durations only (no names, files or values) so slow reviews can be diagnosed from the server log.
        timings[name]=round(time.monotonic()-started-sum(timings.values()),1)
    from document_ingestion import normalize_uploads
    uploaded_files,conversions=normalize_uploads(uploaded_files)
    mark('convert')
    submitted_files=uploaded_files
    uploaded_files = unique_uploads(uploaded_files)
    def step(number):
        if progress:
            progress(number)
    def log(key,**values):
        # The live log on the reviewer's desk: what is happening now, never client values.
        if note:
            try:note(key,**values)
            except Exception:pass
    step(1)
    log('log_files',count=sum(len(group) for group in uploaded_files.values()))
    pending=None
    one_box=ONE_BOX in uploaded_files
    if one_box:
        extraction,gemini_status,uploaded_files=_read_with_gemini_only(uploaded_files,gemini,log)
        submitted_files=uploaded_files
        mark('gemini_wait')
    elif gemini is not None:
        # Send the files to Gemini first so its reading runs while the local reading works.
        import gemini_extraction
        pending=gemini_extraction.start_extraction(uploaded_files,**gemini)
        mark('gemini_send')
        if isinstance(pending,dict):log('log_gemini_off',reason=pending.get('status','?'))
        else:log('log_gemini_sent',count=len(getattr(pending,'files',None) or ()))
    if not one_box:
        extraction_options={}
        if extraction_cache is not None:extraction_options['cache']=extraction_cache
        if review_country is not None:extraction_options['review_country']=review_country
        # A dict means nothing was sent to Gemini, so the full local reading is needed right away.
        gemini_reading=pending is not None and not isinstance(pending,dict)
        if gemini_reading:extraction_options['read_hr_scans']=False
        log('log_local')
        try:extraction = extract_documents(uploaded_files,**extraction_options)
        except Exception:
            if gemini_reading:gemini_extraction.abandon(pending)
            raise
        mark('local_reading')
        gemini_status=None
        if pending is not None:
            # Validated Gemini values replace the local reading before any check. Any problem
            # (including the time budget) leaves the local reading in place and is reported.
            def reread(filenames):
                return extract_documents(uploaded_files,**{**extraction_options,'read_hr_scans':frozenset(filenames)})
            if gemini_reading:log('log_gemini_wait')
            gemini_status=gemini_extraction.finish_extraction(pending,extraction,reread)
            mark('gemini_wait')
            if gemini_reading:
                if (gemini_status or {}).get('status')=='completed':log('log_gemini_done')
                else:log('log_gemini_failed',reason=(gemini_status or {}).get('status','?'))
            if gemini_reading and (gemini_status or {}).get('status')=='timeout':
                # The time is spent: minutes of local OCR would only add values that no rule accepts.
                extraction.review_limitations.append('Scanned employment pages were not read because Gemini did not answer in time.')
            elif gemini_reading and (gemini_status or {}).get('status')!='completed':
                # Gemini gave nothing usable: read the scanned employment pages locally after all.
                extraction_options.pop('read_hr_scans')
                extraction = extract_documents(uploaded_files,**extraction_options)
                mark('local_fallback')
    from appointment_review import ground_appointments
    ground_appointments(extraction, uploaded_files)
    if not one_box:extract_booking_costs(extraction,uploaded_files)  # one box: prices come only from Gemini
    grounded_financial_data(extraction,uploaded_files)
    source_issues = (([] if extraction.extraction_mode=='local' else printed_form_checks(extraction, uploaded_files)) + translation_date_checks(uploaded_files)
                     + reservation_and_title_checks(extraction, uploaded_files))
    mark('grounding')
    step(2)
    log('log_rules')
    issues = run_validation(extraction) + source_issues
    if trip_type=='business':
        import business_review
        issues += business_review.business_issues(extraction)
    import team_checks
    issues += team_checks.team_issues(extraction, trip_type)
    step(3)
    log('log_cross')
    business = check_business_alignment(extraction)
    issues += business.issues
    issues += check_supporting(extraction,uploaded_files)
    attach_evidence(issues,extraction,uploaded_files)
    for unverified in extraction.unverified_findings:
        sources={source['source_file'] for source in unverified['sources']}
        confirmed=any(issue.affects_score and issue.field_name==unverified['field_name'] and
                      any(loc['source_file'] in sources for loc in issue.evidence) for issue in issues)
        if not confirmed:
            extraction.review_limitations.append('A proposed finding lacked a traceable quote and needs verification: '+unverified['title'])
    quality,quality_issues=extraction_quality(extraction,uploaded_files)
    issues += quality_issues
    if extraction.extraction_mode=='local':
        from local_extraction import guard_local_issues,hr_validation_issues,local_identity_issues
        # HR coverage uses the tested containment rule rather than the legacy one-day allowance.
        issues=[issue for issue in issues if issue.message_key!='hr.window']
        issues+=hr_validation_issues(extraction)
        issues+=local_identity_issues(extraction)
        issues=guard_local_issues(issues,extraction,submitted_files)
    attach_evidence(issues,extraction,uploaded_files)
    if extraction.extraction_mode=='local':
        for issue in issues:
            direct_reference=issue.found_value is not None and any(
                loc.get('value')==issue.expected_value and not loc.get('preview') for loc in issue.reference_evidence)
            issue.check_origin='local_key_value' if direct_reference else 'local_rule'
    log('log_consistency')
    from file_consistency import file_consistency_issues
    issues += file_consistency_issues(extraction,gemini_status,uploaded_files,issues)
    step(4)
    log('log_rules_done',count=sum(1 for issue in issues if issue.affects_score))
    score = calculate_score(issues, _cover_letter_is_complete(extraction), _leave_is_confirmed(extraction))
    score = _cap_unread(score,uploaded_files,extraction)
    order = {"CRITICAL":0,"HIGH":1,"MEDIUM":2,"LOW":3}
    issues.sort(key=lambda x: (not x.affects_score, order[x.severity.value]))
    texts = {name:text for category,group in uploaded_files.items() if category!='bank_statement' for name,raw in group
             if (text := _extract_pdf_text(name,raw)) is not None}
    writing = writing_recommendations(extraction,lang,texts)
    rates=exchange_rates() if 'bank_statement' in uploaded_files else None
    budget=assess_budget(extraction,rates=rates) if 'bank_statement' in uploaded_files else None
    mark('checks_and_report')
    logging.getLogger('review_timing').warning('review timings (s): %s files=%s total=%.0f',
        timings,sum(len(group) for group in uploaded_files.values()),time.monotonic()-started)
    step(5)
    return {"timings":timings,"extraction":extraction, "issues":issues, "biz_result":business, "score":score,
            "lang":lang, "engine":"local_python_ocr", "writing":writing,
            "extraction_engine":'gemini' if gemini_status and gemini_status.get('status')=='completed' else 'local',
            "gemini_extraction":gemini_status,
            "quality":quality,"source_files":uploaded_files,"budget":budget,"exchange_snapshot":rates,
            "provenance":extraction.review_provenance,
            "converted_sources":conversions,
            "narrative_requested":any(submitted_files.get(key) for key in ('cover_letter','travel_plan','bank_statement','supporting')),
            "narrative_original_roles":submitted_files}

"""MG's bilingual visa document-review workspace."""
from __future__ import annotations

from html import escape
import logging
import os
import time
import traceback
import uuid
from datetime import datetime, date, time as datetime_time, timedelta
from zoneinfo import ZoneInfo

import streamlit as st
from i18n import t, field_label, document_label, issue_text, isolated_value, STRINGS

st.set_page_config(page_title=t("brand", "en"), page_icon=":material/fact_check:", layout="wide")

import accounts
import admin_dashboard
from admin_dashboard import country_name
import session_resume
from accounts import AccountError
from settings import setting
from uploads import CATEGORIES, allowed_upload_categories, trip_type_open, files_hash, validate_uploads, category_order, upload_slot_order, upload_slot_category,UPLOAD_EXTENSIONS,ReviewNotRead
from theme import hide_leftovers, inject_theme
from recovery import recovery_tokens
from monitoring import capture_error, initialize_monitoring

logger = logging.getLogger(__name__)

VISA_PROGRAMS = ('schengen', 'canada', 'usa', 'uk')
SCHENGEN_COUNTRIES = ('spain', 'france', 'germany', 'italy', 'netherlands', 'sweden', 'belgium', 'greece')
TRIP_TYPES = ('tourism','business')
LOCAL_ENGINE_VERSION = 'local-v21-gemini-extraction'
# Display snapshots are refreshed every 15 seconds by the background watchdog, so
# pages draw from them instead of waiting ~1 s on the account server. A tab that
# was in the background still redraws at once while the watchdog catches up.
# Submitted work still bypasses them and checks live access/service controls.
DISPLAY_SNAPSHOT_SECONDS = 300


def review_scope_available():
    return (st.session_state.get('visa_program')=='usa' or
            st.session_state.get('visa_program', 'schengen') == 'schengen'
            and st.session_state.get('schengen_country', 'spain') in SCHENGEN_COUNTRIES
            and trip_type_open(st.session_state.get('trip_type','tourism'),getattr(st.session_state.get('actor'),'role',None)))


def current_review_scope():
    program=st.session_state.get('visa_program','schengen')
    return (program,st.session_state.get('schengen_country','spain') if program=='schengen' else None,
            st.session_state.get('trip_type','tourism') if program=='schengen' else None)


def render_review_scope():
    lang = st.session_state.lang
    program = st.segmented_control(t('visa_program'), VISA_PROGRAMS, default='schengen', required=True,
        format_func=lambda key: t('program_'+key, lang) + ('' if key in ('schengen','usa') else ' · '+t('under_processing', lang)),
        key='visa_program')
    country = None
    trip_type=None
    if program == 'schengen':
        country = st.selectbox(t('schengen_country'), SCHENGEN_COUNTRIES,
            format_func=lambda key: t('country_'+key, lang),
            key='schengen_country')
        trip_type=st.segmented_control(t('trip_type'),TRIP_TYPES,default='tourism',required=True,
            format_func=lambda key:t('trip_'+key,lang)+(' · '+t('under_processing',lang) if key=='business' else ''),
            key='trip_type')
    scope = (program, country, trip_type)
    previous = st.session_state.get('active_review_scope')
    if previous is not None and previous != scope:
        # Files and reports belong to their selected destination, never to a new workspace.
        st.session_state.upload_generation += 1
        st.session_state.review_result = None; st.session_state.held_review_result = None
        st.session_state.review_requested = False
        st.session_state.pop('upload_thumbnails', None)
        st.session_state.pop('document_cache',None)
    st.session_state.active_review_scope = scope
    if not review_scope_available():
        name = t('trip_business') if trip_type=='business' else t('country_'+country) if country else t('program_'+program)
        st.info(t('destination_processing', destination=name))
        return False
    return True


def _init_session_state():
    pending=st.session_state.get('review_requested')
    if isinstance(pending,dict) and pending.get('generation')==st.session_state.get('upload_generation',0):
        # An early rerun can discard widgets that have not been drawn yet. Keep
        # the already submitted inputs independent of their widget lifecycle.
        st.session_state.client_name=pending['client_name']
        st.session_state.setdefault('lang',pending['lang'])
        for key,value in zip(('visa_program','schengen_country','trip_type'),pending['scope']):
            if value is not None:st.session_state.setdefault(key,value)
    defaults = {"lang":"en", "auth_client":None, "supabase_session":None, "actor":None,
                "review_result":None, "held_review_result":None, "review_cache":{}, "review_requested":False, "notice":None, "upload_generation":0,
                "recovery_client":None, "recovery_session":None}
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)
    if st.session_state.lang not in ("en", "ar"):
        st.session_state.lang = "en"


def get_auth_client():
    if st.session_state.auth_client is None:
        st.session_state.auth_client = accounts.auth_client()
    return st.session_state.auth_client


def _clear_local_session(notice=None):
    session_resume.forget()
    lang = st.session_state.get("lang", "en")
    for key in list(st.session_state):
        del st.session_state[key]
    st.session_state.lang = lang
    st.session_state.notice = notice
    st.session_state.resume_clear_pending=True
    for key in ("_t", "_r", "_ma", "token_hash", "type"):
        if key in st.query_params:
            del st.query_params[key]


def _supabase_sign_out():
    try:
        get_auth_client().auth.sign_out({"scope":"local"})
    except Exception:
        pass
    _clear_local_session()


def _restore_session_from_params():
    access = st.query_params.get("_t")
    refresh = st.query_params.get("_r")
    for key in ("_t", "_r", "_ma"):
        if key in st.query_params:
            del st.query_params[key]
    if not access and not refresh:
        return
    try:
        st.session_state.supabase_session = accounts.restore_session(get_auth_client(), access, refresh)
    except Exception:
        st.session_state.notice = "session_expired"


def _error_place(exc):
    """Type and code location only: the message itself can contain client details or tokens."""
    frames=traceback.extract_tb(exc.__traceback__)
    code=f' code={exc}' if isinstance(exc,AccountError) else ''
    return type(exc).__name__+code+' at '+' < '.join(f'{os.path.basename(f.filename)}:{f.lineno}' for f in reversed(frames[-4:]))


def _refresh_actor(force=False):
    client = get_auth_client()
    session = session_resume.refresh(get_auth_client, st.session_state.supabase_session)
    st.session_state.supabase_session = session
    cached=st.session_state.get('actor_snapshot')
    if not force and cached and cached[1]==session.access_token and time.monotonic()-cached[0]<DISPLAY_SNAPSHOT_SECONDS:
        return cached[2]
    actor = accounts.verified_actor(client, session, require_approved=False)
    st.session_state.actor_snapshot=(time.monotonic(),session.access_token,actor)
    st.session_state.actor = actor
    return actor


UNREACHABLE=('auth_unavailable','service_unavailable','quota_unavailable')


def _drop_private_results():
    for key in ('review_result','held_review_result'):st.session_state[key]=None
    st.session_state.review_cache={}


def confirm_access_with_retry(waits=(2,4,8)):
    """Approval and service status, retried across short network drops; revoked access is never retried."""
    for wait in (*waits,None):
        try:
            actor=_refresh_actor(force=True)
            if not actor.approved:raise AccountError('access_revoked')
            accounts.ensure_service_available()
            return actor
        except AccountError as exc:
            if str(exc) not in UNREACHABLE or wait is None:raise
            time.sleep(wait)


def render_held_review():
    """A finished review whose access check could not reach the server yet."""
    if not st.session_state.get('held_review_result'):return
    st.warning(t('review_held'))
    if st.button(t('show_held_review'),key='show_held_review',type='primary'):
        try:
            confirm_access_with_retry(waits=(2,))
        except AccountError as exc:
            if str(exc) in UNREACHABLE:
                st.error(t('auth_unavailable'))
                return
            st.session_state.held_review_result=None
            st.error(t(str(exc)))
            return
        st.session_state.review_result=st.session_state.pop('held_review_result')
        st.rerun()


def _service_controls(force=False):
    cached=st.session_state.get('service_snapshot')
    if not force and cached and time.monotonic()-cached[0]<DISPLAY_SNAPSHOT_SECONDS:
        return cached[1]
    controls=accounts.service_controls()
    st.session_state.service_snapshot=(time.monotonic(),controls)
    # The public settings arrive in the same query as the service status. Avoid
    # another Auth + profile + settings round trip just to order upload cards.
    if isinstance(controls.get('upload_category_order'),list):
        st.session_state.category_order_cache=(time.monotonic(),controls['upload_category_order'])
    return controls


@st.fragment(run_every="1s")
def session_watchdog():
    if not st.session_state.get("supabase_session"):
        return
    try:
        # Keep this browser's encrypted login copy current, so reloads and restarts keep people signed in.
        session_resume.save_in_browser()
    except Exception as exc:
        capture_error(exc,'session_resume_save')
    if st.session_state.pop('watchdog_full_run',False):
        st.session_state.setdefault('watchdog_next_check',time.monotonic()+15)
        return
    try:
        # Only a completed, token-matching read may update this browser's state.
        # Polling the future is cheap; slow network requests run off the UI thread.
        session=st.session_state.supabase_session
        pending=st.session_state.get('watchdog_pending')
        if pending is None:
            if time.monotonic()<st.session_state.get('watchdog_next_check',0):
                return
            from session_poll import start
            session=session_resume.refresh(get_auth_client,session)
            st.session_state.supabase_session=session
            st.session_state.watchdog_pending=(session.access_token,time.monotonic(),start(get_auth_client(),session.access_token))
            st.session_state.watchdog_next_check=time.monotonic()+15
            return
        token,started,future=pending
        if not future.done():
            return
        del st.session_state.watchdog_pending
        latest=max(st.session_state.get('actor_snapshot',(0,))[0],st.session_state.get('service_snapshot',(0,))[0])
        if token!=session.access_token or latest>started:
            # An intervening action/full render may already have fresher access
            # information. An older in-flight read must not overwrite it.
            st.session_state.watchdog_next_check=0
            return
        controls,actor=future.result()
        previous = st.session_state.actor
        st.session_state.service_snapshot=(time.monotonic(),controls)
        st.session_state.actor_snapshot=(time.monotonic(),token,actor)
        st.session_state.actor=actor
        if isinstance(controls.get('upload_category_order'),list):
            st.session_state.category_order_cache=(time.monotonic(),controls['upload_category_order'])
        if controls['maintenance_enabled'] != st.session_state.get('maintenance_active',False):
            st.rerun()
        if previous and (previous.approved != actor.approved or previous.role != actor.role):
            st.session_state.review_result = None; st.session_state.held_review_result = None
            st.session_state.review_cache = {}
            st.session_state.pop('document_cache',None)
            st.rerun()
    except AccountError as exc:
        if str(exc) == "auth_unavailable":
            # A slow or unreachable account server is not a sign-out: keep everything and retry.
            st.session_state.pop('watchdog_pending',None)
            st.session_state.watchdog_next_check=time.monotonic()+15
            return
        if str(exc) == "session_expired":
            _clear_local_session("session_expired")
        else:
            st.session_state.actor = None
            st.session_state.pop('actor_snapshot',None)
        st.rerun()


def pill(key, css=None, lang=None):
    return f'<span class="pill {escape(css or key)}">{escape(t(key, lang))}</span>'


@st.cache_resource
def brand_logo_uri():
    import base64
    from pathlib import Path
    svg=(Path(__file__).resolve().parent/'assets'/'mg-logo-white.svg').read_bytes()
    return 'data:image/svg+xml;base64,'+base64.b64encode(svg).decode()


def render_header():
    brand, language = st.columns([5,1.25], vertical_alignment="center")
    with brand:
        st.html(f'<div style="display:flex;align-items:center;gap:12px"><span class="brand-logo"><img src="{brand_logo_uri()}" alt="MG"></span><strong>{escape(t("brand"))}</strong></div>')
    with language:
        st.segmented_control(t("language"), ["en","ar"], key="lang", required=True,
                             format_func=lambda x: "EN" if x == "en" else "عربي",
                             label_visibility="collapsed", width="stretch")
    inject_theme(st.session_state.lang)


def render_pending_screen(standalone=False):
    """Accounts are created already active; an inactive one was switched off by an administrator."""
    st.warning(t("account_disabled"))
    if not standalone and st.button(t("sign_out"), key="pending_signout"):
        _supabase_sign_out()
        st.rerun()


@st.fragment
def render_auth_screen(management_only=False):
    """Sign-in only: administrators create every account (no self sign-up)."""
    st.title(t("access_title"))
    _, middle, _ = st.columns([1,2,1]) if not management_only else (None, st.container(), None)
    with middle, st.container(border=True,key="card_access"):
        with st.form("auth_form",border=False):
            identifier = st.text_input(t("username_or_email"), key="email", max_chars=254, autocomplete="username").strip()
            password = st.text_input(t("password"), type="password", key="password", autocomplete="current-password")
            submitted = st.form_submit_button(t("sign_in"), type="primary", width="stretch")
        if submitted:
            if not identifier or not password:
                st.error(t("login_failed")); return
            try:
                with st.spinner(t("sign_in")):
                    st.session_state.supabase_session = accounts.sign_in(get_auth_client(), identifier, password)
                    _refresh_actor()
                st.rerun()
            except AccountError as exc:
                st.error(t(str(exc)))
            except Exception:
                st.error(t("auth_unavailable"))


def handle_recovery():
    tokens = recovery_tokens()
    token_hash = st.query_params.get("token_hash")
    recovery_type = st.query_params.get("type")
    if token_hash:
        for key in ("token_hash","type"):
            if key in st.query_params:
                del st.query_params[key]
    if tokens or token_hash and recovery_type == "recovery":
        try:
            client = accounts.auth_client()
            if tokens:
                result = client.auth.set_session(tokens["access_token"],tokens["refresh_token"])
            else:
                result = client.auth.verify_otp({"token_hash":token_hash,"type":"recovery"})
            if not result.session:
                raise AccountError("session_expired")
            st.session_state.recovery_client = client
            st.session_state.recovery_session = result.session
        except Exception:
            st.error(t("session_expired"))
    if st.session_state.recovery_client is None:
        return False
    st.title(t("reset_title"))
    with st.form("new_password_form"):
        password = st.text_input(t("new_password"),type="password")
        confirm = st.text_input(t("confirm_password"),type="password")
        submit = st.form_submit_button(t("save_password"),type="primary")
    if submit:
        if len(password) < accounts.MIN_PASSWORD_LENGTH:
            st.error(t("password_short"))
        elif password != confirm:
            st.error(t("password_mismatch"))
        else:
            try:
                client = st.session_state.recovery_client
                client.auth.update_user({"password":password})
                client.auth.sign_out({"scope":"global"})
                _clear_local_session("password_changed")
                st.rerun()
            except Exception:
                st.error(t("session_expired"))
    return True


def _compute_upload_hash(uploaded_files, lang=None):
    scope = '/'.join(str(value) for value in current_review_scope())
    return files_hash(uploaded_files, f'{LOCAL_ENGINE_VERSION}|{scope}', lang or st.session_state.lang)


def _compute_files_hash(uploaded_files, lang=None):
    return _compute_upload_hash(uploaded_files, lang)


def render_pipeline_stepper(active_step=1):
    cells=[]
    for index,key in enumerate(("step_read","step_rules","step_business","step_score"),1):
        state="done" if index < active_step else "in_progress" if index == active_step else "waiting"
        active=' active' if state == "in_progress" else ''
        cells.append(f'<div class="step{active}"><span class="muted ltr">0{index}</span><h4>{escape(t(key))}</h4>{pill(state)}</div>')
    st.html('<div class="stepper">'+''.join(cells)+'</div>')


def render_upload_ui():
    st.title(t("review_title"))
    if not render_review_scope():
        st.session_state.review_requested=False
        return None
    if st.session_state.get('visa_program')!='usa':
        from extraction_view import render_requests_left
        render_requests_left(st.session_state.lang)
    with st.form('review_input',clear_on_submit=False,enter_to_submit=False,border=False):
        values=_render_upload_fields()
        run,clear=st.columns([3,1])
        with run:
            # Form uploads are committed on submit. A disabled check based on
            # the previous run's files would prevent the first submission.
            st.form_submit_button(t('run_review'),key='run_review_submit',type='primary',
                icon=':material/fact_check:',on_click=_request_review,width='stretch')
        with clear:
            st.form_submit_button(t('clear_files'),key='clear_review_submit',on_click=_clear_review_files,width='stretch')
    return values


def _request_review():
    # The callback sees all committed form values together. Save bytes and the
    # client name now, before another rerun can clear unrendered widgets.
    generation=st.session_state.upload_generation
    files={}
    slots=upload_slot_order(program=st.session_state.get('visa_program','schengen'),
                            country=st.session_state.get('schengen_country','spain'),trip_type=st.session_state.get('trip_type','tourism'))
    for slot in ('unsorted',*slots):
        uploads=st.session_state.get(f'upload_{generation}_{slot}') or []
        if uploads:
            files.setdefault(upload_slot_category(slot),[]).extend((file.name,file.getvalue()) for file in uploads)
    st.session_state.review_requested=dict(uploaded_files=files,
        client_name=st.session_state.get('client_name',''),generation=generation,lang=st.session_state.lang,
        scope=current_review_scope())


def _clear_review_files():
    st.session_state.upload_generation+=1
    st.session_state.review_result=None; st.session_state.held_review_result=None
    st.session_state.review_cache={}
    st.session_state.review_requested=False
    st.session_state.pop('document_cache',None)


def _render_upload_fields():
    usa=st.session_state.get('visa_program')=='usa'
    client_name = st.text_input(t("client_name"), placeholder=t("client_placeholder"),max_chars=150,key="client_name")
    st.subheader(t("upload_title"))
    uploaded={}
    if not usa:
        # One box: Gemini works out what every file is, so staff never sort the papers.
        with st.container(border=True, key='slot_unsorted'):
            st.markdown(f':material/folder_open: **{t("one_box_title")}**')
            st.caption(t('one_box_hint'))
            files=st.file_uploader(t('one_box_title'),type=UPLOAD_EXTENSIONS,accept_multiple_files=True,
                                   key=f"upload_{st.session_state.upload_generation}_unsorted",max_upload_size=20,
                                   label_visibility="collapsed")
        if files:
            uploaded['unsorted']=[(f.name,f.getvalue()) for f in files]
        st.session_state.pop('upload_thumbnails',None)
        return uploaded,client_name
    icons=dict(zip(CATEGORIES,("badge","description","article","hotel","flight","health_and_safety","work","map","account_balance","event","folder")))
    icons.update(national_id_translation='translate',bank_declaration='account_balance',ds160='description',client_form='assignment_ind',
                 business_invitation='handshake',company_statement='domain')
    order=upload_slot_order(None if usa else current_category_order(),program=st.session_state.get('visa_program','schengen'),
                            country=st.session_state.get('schengen_country','spain'),trip_type=st.session_state.get('trip_type','tourism'))
    for offset in range(0, len(order),3):
        columns=st.columns(3)
        for index, category in enumerate(order[offset:offset+3],offset):
            widget_key=f"upload_{st.session_state.upload_generation}_{category}"
            with columns[index % 3], st.container(border=True, key='slot_'+category):
                st.markdown(f':material/{icons[category]}: **{t("doc_"+category)}**')
                files=st.file_uploader(t("doc_"+category),type=UPLOAD_EXTENSIONS,
                                       accept_multiple_files=True,key=widget_key,max_upload_size=20,label_visibility="collapsed")
                if files:
                    uploaded.setdefault(upload_slot_category(category),[]).extend((f.name,f.getvalue()) for f in files)
    st.session_state.pop('upload_thumbnails',None)
    return uploaded,client_name


def current_category_order():
    cached=st.session_state.get('category_order_cache')
    if cached and time.monotonic()-cached[0]<60:
        return category_order(cached[1])
    try:
        order=accounts.upload_category_order(get_auth_client(),st.session_state.supabase_session)
    except Exception:
        order=category_order()
    st.session_state.category_order_cache=(time.monotonic(),order)
    return order


def review_documents(*args,**kwargs):
    # Keep document/OCR/report imports off the sign-in and navigation paths.
    if st.session_state.get('visa_program')=='usa':
        from usa_review import review_documents as run
        kwargs.pop('review_country',None)
        kwargs.pop('gemini',None)
        kwargs.pop('trip_type',None)
        kwargs.pop('note',None)  # the USA review is fully local and quick: no live log
    else:
        from review_pipeline import review_documents as run
    return run(*args,**kwargs)


def run_review(uploaded_files,client_name,force_refresh=False):
    st.session_state.review_result=None; st.session_state.held_review_result=None
    if not review_scope_available():
        st.info(t('review_scope_unavailable')); return
    client_name=client_name.strip()
    if not client_name or len(client_name)>150:
        st.error(t("client_required")); return
    try:
        validate_uploads(uploaded_files,allowed_categories=allowed_upload_categories(st.session_state.get('visa_program','schengen'),st.session_state.get('trip_type','tourism')))
    except ValueError as exc:
        st.error(t(str(exc) if str(exc) in STRINGS else "upload_invalid")); return
    key=_compute_upload_hash(uploaded_files)
    now=time.monotonic()
    cache={k:v for k,v in st.session_state.review_cache.items() if now-v[0]<1800}
    st.session_state.review_cache=cache
    progress=st.empty(); detail=st.empty(); skeleton=st.empty()
    attempt_id=None
    attempt_finished=False
    attempt_score=None; result=None
    try:
        actor=_refresh_actor(force=True)
        if not actor.approved:raise AccountError('access_revoked')
        client=get_auth_client(); session=st.session_state.supabase_session
        accounts.ensure_service_available()
        if key in cache and not force_refresh:
            result=cache[key][1].copy()
            st.info(t("cached"))
        else:
            from document_cache import DocumentCache
            attempt_id=str(uuid.uuid4())
            accounts.reserve_review(client,session,request_id=attempt_id,client_name=client_name)
            import desk
            pictures=desk.thumbnails(uploaded_files)
            activity=desk.Activity(st.session_state.lang)
            shown_step=[1]
            def draw():
                skeleton.html(desk.desk_html(pictures,shown_step[0],st.session_state.lang,activity.lines))
            draw()
            def update(step):
                # The desk stays the only thing on screen until the whole review, AI read included, is done.
                shown_step[0]=min(step+1,3);draw()
            def note(key,**values):
                activity.add(key,**values);draw()
            document_cache=st.session_state.get('document_cache')
            if force_refresh or not isinstance(document_cache,DocumentCache) or document_cache.version!=LOCAL_ENGINE_VERSION:
                st.session_state.document_cache=DocumentCache(version=LOCAL_ENGINE_VERSION)
            gemini=None
            if st.session_state.get('visa_program')!='usa':
                import gemini_strings  # noqa: F401  (registers the Gemini extraction strings)
                def gemini_wait(seconds):
                    progress.info(t('gemini_wait',seconds=seconds))
                # Gemini reads every document for this attempt; the local reading stays as the fallback.
                gemini=dict(client=client,session=session,attempt_id=attempt_id,on_wait=gemini_wait)
            import offline_ocr
            started=time.monotonic()
            def pages_read(count):
                detail.caption(t('ocr_pages_read',count=count,seconds=int(time.monotonic()-started)))
            with offline_ocr.reporting(pages_read):
                result=review_documents(uploaded_files,lang=st.session_state.lang,progress=update,
                                        extraction_cache=st.session_state.document_cache,
                                        review_country=st.session_state.get('schengen_country','spain'),gemini=gemini,
                                        trip_type=st.session_state.get('trip_type','tourism'),note=note)
            result['activity']=dict(lines=activity.lines,started=activity.started)
            detail.empty()
            if len(cache)>=3:
                cache.pop(next(iter(cache)))
            from gemini_extraction.service import incomplete
            # Pressing Review again must read the file again, not bring back a reading that failed.
            if incomplete(result.get('gemini_extraction')):cache.pop(key,None)
            else:cache[key]=(now,result.copy())
        program=st.session_state.get('visa_program','schengen')
        if attempt_id:result['attempt_id']=attempt_id  # feedback on this review's findings belongs to this attempt
        result.update({"client_name":client_name,"hash":key,"visa_program":program,
                       "review_country":'usa' if program=='usa' else st.session_state.get('schengen_country','spain'),
                       "trip_type":None if program=='usa' else st.session_state.get('trip_type','tourism')})
        # One AI request per review: the officer read covers the whole file, so the separate advice request is not made.
        ai_ready=program=='schengen' and bool(setting('GEMINI_API_KEY')) and (result.get('gemini_extraction') or {}).get('status')=='completed'
        result['narrative_requested']=bool(result.get('narrative_requested')) or ai_ready
        result['advice_requested']=False
        if program=='schengen' and attempt_id and (result.get('narrative_requested') or result['advice_requested']) and not result.get('narrative_review'):
            # The letter/itinerary check runs below the finished report, so the score never waits for it.
            result['narrative_autorun']=True
            # It belongs to this review attempt: it must not use another review from the person's quota.
            result['narrative_attempt_id']=attempt_id
        attempt_score=result["score"].score
        # Recheck approval after extraction before showing private evidence. A dropped
        # connection must not throw away minutes of finished work: retry, then hold the result.
        try:
            confirm_access_with_retry()
        except AccountError as exc:
            if str(exc) not in UNREACHABLE:raise
            st.session_state.held_review_result=result
            attempt_finished=bool(result.get('narrative_autorun'))  # its letter check still has to run
            st.warning(t('review_held'))
            return
        st.session_state.review_result=result
        if attempt_id:
            try:
                # The automatic letter check needs a running attempt; render_report finishes it afterwards.
                attempt_finished=True
                if result.get('narrative_autorun'):
                    accounts.save_attempt_score(client,st.session_state.supabase_session,attempt_id,result["score"].score)
                else:
                    accounts.finish_attempt(client,st.session_state.supabase_session,attempt_id,result["score"].score,
                                            issue_codes=accounts.issue_code_list(result.get('issues') or []))
            except AccountError as exc:
                if str(exc)=='access_revoked':
                    _drop_private_results()
                    raise
                capture_error(exc,'review_attempt_log')
                st.warning(t("log_failed"))
            except Exception as exc:
                capture_error(exc,'review_attempt_log')
                st.warning(t("log_failed"))
        try:
            accounts.log_review(client,st.session_state.supabase_session,client_name,
                                'USA' if program=='usa' else result["extraction"].main_schengen_destination,result["score"].score)
        except Exception as exc:
            if isinstance(exc,AccountError) and str(exc)=='access_revoked':
                _drop_private_results()
                raise
            capture_error(exc,'review_history')
            st.warning(t("log_failed"))
    except AccountError as exc:
        if str(exc) in ('auth_unavailable','quota_unavailable','service_unavailable'):
            capture_error(exc,'review_access')
        if isinstance(exc,accounts.ReviewLimitError):
            st.error(t('rate_limited_details',period=t(exc.period),**exc.details))
        else:
            st.error(t(str(exc)))
    except ReviewNotRead as exc:
        # One box: with no Gemini reading there is nothing to review, so no half report is shown.
        from extraction_view import status_message
        st.error(t('not_read_title'),icon=':material/error:')
        if message:=status_message(exc.status,st.session_state.lang):st.caption(message)
    except Exception as exc:
        reference=capture_error(exc,'review')
        # Exception messages and tracebacks can contain extracted client evidence or tokens.
        logger.error("Review failed; reference=%s",reference)
        st.error(t("review_failed",reference=reference))
    finally:
        if attempt_id and not attempt_finished:
            try:
                accounts.finish_attempt(get_auth_client(),st.session_state.supabase_session,attempt_id,attempt_score,
                                        issue_codes=accounts.issue_code_list((result or {}).get('issues') or []) if attempt_score is not None else None)
            except Exception as exc:
                # Otherwise the attempt stays 'running' with no trace of why (monitoring scrubs details).
                capture_error(exc,'review_attempt_close')
                logger.warning("Attempt status update unavailable")
        progress.empty()
        skeleton.empty()  # the AI read puts its own desk up straight away


def timeline_rows(extraction,issues,lang):
    from validator import employment_applies, _parse_date, accommodation_window, landing_date
    leaves=_parse_date(extraction.flight.departure_date)
    lands=landing_date(extraction) or leaves
    flight_end=_parse_date(extraction.flight.return_date)
    rows=[]
    records=[("flight",extraction.flight.departure_date,extraction.flight.return_date),
             ("visa_form",extraction.visa_form.intended_arrival,extraction.visa_form.intended_departure)]
    hotel_start,hotel_end=accommodation_window(extraction)
    records.append(("hotel",str(hotel_start) if hotel_start else None,str(hotel_end) if hotel_end else None))
    records.extend([
        ("cover_letter",None,None),
        ("employment",extraction.employment.approved_leave_start,extraction.employment.approved_leave_end),
        ("insurance",extraction.insurance.valid_from,extraction.insurance.valid_until),
    ])
    for category,start,end in records:
        if category=='employment' and not employment_applies(extraction):
            continue
        a,b=_parse_date(start),_parse_date(end)
        status="check"
        # Leave and the flight count from departure; the stay itself counts from landing.
        flight_start=leaves if category in ("flight","employment") else lands
        if flight_start and flight_end and flight_start<flight_end and a and b and a<b:
            if category in ("insurance","employment","hotel"):
                status="aligned" if a<=flight_start and b>=flight_end else "gap"
            else:
                status="aligned" if a==flight_start and b==flight_end else "check"
        dates=[i for i in issues if category=="hotel" and i.field_name in ("check_in_date","check_out_date")]
        if dates:
            status="check" if all(i.message_key=="dates.landing_unknown" for i in dates) else "gap"
        rows.append((t("doc_"+category,lang),start,end,status))
    return rows


def render_travel_date_timeline(extraction,issues):
    lang=st.session_state.lang
    st.subheader(t("timeline"))
    headers=''.join('<th>'+escape(t(key))+'</th>' for key in ("document","start_date","end_date","status"))
    body=[]
    for name,start,end,status in timeline_rows(extraction,issues,lang):
        body.append('<tr><td>'+escape(name)+'</td><td><span class="ltr">'+escape(start or t("unknown"))+'</span></td><td><span class="ltr">'+escape(end or t("unknown"))+'</span></td><td>'+pill(status)+'</td></tr>')
    st.html('<table class="timeline"><thead><tr>'+headers+'</tr></thead><tbody>'+''.join(body)+'</tbody></table>')
    for hotel in extraction.hotel:
        st.caption(" · ".join(str(x) for x in (hotel.hotel_name,hotel.city,hotel.check_in_date,hotel.check_out_date) if x))


def render_evidence_images(locations,result,prefix):
    from evidence import render_source
    if not locations or not result.get("source_files"):
        st.caption(t("evidence_unavailable")); return
    cache=result.setdefault("evidence_images",{})
    for index,location in enumerate(locations[:2]):
        key=repr(sorted(location.items()))
        if key not in cache:
            if len(cache)>=16: cache.pop(next(iter(cache)))
            try:
                cache[key]=render_source(location,result["source_files"])
            except Exception:
                cache[key]=None
        source=cache[key]
        if source:
            png,page,method=source
            st.image(png,caption=f'{location["source_file"]} · {t("page")} {page}',width="stretch")
            st.caption(t(method))
        else:
            st.caption(t("evidence_unavailable"))


def render_fix_checklist(issues,result=None):
    from report_view import render_findings
    render_findings(issues,result,st.session_state.lang)


def render_report(result):
    if result.get('visa_program')=='usa':
        from usa_ui import render_usa_report
        render_usa_report(result,st.session_state.lang)
        return
    from report_view import render_report_view
    def authorize():
        confirm_access_with_retry()
    def reason(packet,on_status=None,**extra):
        from narrative_reviewer.service import run_review as run_gemini
        authorize()
        initial=result.pop('narrative_attempt_id',None)
        if initial:
            # The first, automatic run shares the factual review's attempt and quota.
            try:
                response=run_gemini(packet,get_auth_client(),st.session_state.supabase_session,initial,on_status=on_status,**extra)
                authorize()
                return response
            finally:
                try:
                    accounts.finish_attempt(get_auth_client(),st.session_state.supabase_session,initial,result['score'].score,
                                            issue_codes=accounts.issue_code_list(result.get('issues') or []))
                except Exception as exc:
                    capture_error(exc,'review_attempt_log')
        attempt=str(uuid.uuid4())
        client=get_auth_client();session=st.session_state.supabase_session
        accounts.reserve_review(client,session,request_id=attempt,client_name=result.get('client_name',''))
        completed=False
        try:
            response=run_gemini(packet,client,session,attempt,on_status=on_status,**extra)
            authorize()
            completed=True
            return response
        finally:
            try:
                accounts.finish_attempt(client,session,attempt,result['score'].score if completed else None)
            except Exception as exc:
                capture_error(exc,'narrative_attempt_log')
    render_report_view(result,st.session_state.lang,authorize,reason)


HISTORY_CACHE_SECONDS=60


def history_rows(logs):
    """One row per client and country: attempt count, first/last attempt and the last score."""
    grouped={}
    for row in logs:
        name,_,country=(row.get("client_name") or "").partition(":::")
        name=" ".join(name.split()); country=country.strip()
        stamp=row.get("timestamp") or row.get("requested_at") or ""
        try:
            when=datetime.fromisoformat(stamp.replace("Z","+00:00")).astimezone(ZoneInfo("Africa/Cairo"))
        except ValueError:
            continue
        key=(name.casefold(),country.casefold())
        entry=grouped.setdefault(key,dict(client=name or t("unknown"),country=country,attempts=0,first=when,last=when,score=None))
        entry["attempts"]+=1
        entry["first"]=min(entry["first"],when)
        if when>=entry["last"] or entry["score"] is None and entry["attempts"]==1:
            entry["last"]=when
            entry["score"]=float(row["score"]) if row.get("score") is not None else None
    return sorted(grouped.values(),key=lambda entry:entry["last"],reverse=True)


def _history_logs(force=False):
    cached=st.session_state.get("history_logs")
    if not force and cached and time.monotonic()-cached[0]<HISTORY_CACHE_SECONDS:
        return cached[1]
    logs=accounts.review_logs(get_auth_client(),st.session_state.supabase_session)
    st.session_state.history_logs=(time.monotonic(),logs)
    return logs


@st.fragment
def render_my_history():
    st.title(t("history"))
    try:
        rows=history_rows(_history_logs())
    except Exception:
        st.error(t("history_failed")); return
    if not rows:
        st.info(t("history_empty")); return
    filters=st.container(key="history_filters")
    search_column,country_column=filters.columns([2,1])
    search=search_column.text_input(t("search"),key="history_search",placeholder=t("client_name"),
        label_visibility="collapsed",icon=":material/search:").strip().casefold()
    countries=sorted({row["country"] for row in rows},key=country_name)
    chosen=country_column.multiselect(t("history_filter_country"),countries,key="history_countries",
        format_func=country_name,placeholder=t("history_filter_country"),label_visibility="collapsed")
    with filters.expander(t("filter"),icon=":material/tune:"):
        oldest=min(row["first"] for row in rows).date(); newest=max(row["last"] for row in rows).date()
        span=st.date_input(t("history_filter_dates"),value=(oldest,newest),min_value=oldest,max_value=newest,
            key="history_dates",format="DD/MM/YYYY")
        low,high=st.slider(t("history_filter_score"),0,100,(0,100),step=5,key="history_scores")
        repeat=st.toggle(t("history_filter_repeat"),key="history_repeat")
    start,end=(span[0],span[-1]) if isinstance(span,(list,tuple)) and span else (oldest,newest)
    shown=[row for row in rows
        if (not search or search in row["client"].casefold())
        and (not chosen or row["country"] in chosen)
        and start<=row["last"].date()<=end
        and (row["score"] is None and (low,high)==(0,100) or row["score"] is not None and low<=row["score"]<=high)
        and (not repeat or row["attempts"]>1)]
    st.caption(t("history_count",shown=len(shown),total=len(rows)))
    if not shown:
        st.info(t("no_results")); return
    labels=dict(client=t("client_name"),last=t("history_last_attempt"),country=t("history_filter_country"),
        attempts=t("history_attempts"),score=t("history_last_score"))
    order=["client","last","country","attempts","score"]
    if st.session_state.lang=="ar": order.reverse()
    table=[{labels[key]:(country_name(row[key]) if key=="country" else row[key].replace(tzinfo=None) if key=="last" else row[key])
            for key in order} for row in shown]
    st.dataframe(table,hide_index=True,width="stretch",column_order=[labels[key] for key in order],column_config={
        labels["last"]:st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm"),
        labels["attempts"]:st.column_config.NumberColumn(format="%d"),
        labels["score"]:st.column_config.ProgressColumn(min_value=0,max_value=100,format="%.0f%%"),
    })


def render_admin_dashboard():
    admin_dashboard.render(get_auth_client(),st.session_state.supabase_session,st.session_state.actor,_service_controls,current_category_order)


def render_bank_budget(result):
    from finance_review import assess_budget
    with st.container(border=True):
        st.subheader(t('bank_budget'))
        controls,_=st.columns([1,2],vertical_alignment='center')
        allowance=controls.number_input(t('daily_allowance'),min_value=0.0,max_value=2000.0,
            value=75.0,step=5.0,key='daily_budget_'+result.get('hash','report'),help=t('allowance_hint'))
        original=result['budget']
        # Reuse the exchange snapshot used for this review.
        budget=assess_budget(result['extraction'],allowance,rates=result.get('exchange_snapshot'))
        if budget!=original:result.pop('pdfs',None)
        result['budget']=budget
        balances,trip=st.columns(2,gap='large')
        if not budget['balances']:balances.warning(t('balance_unreadable'))
        for bank in budget['balances']:
            value=f"{bank['balance']:,.2f} {bank['currency'] or ''}"
            balances.metric(t('balance_'+bank['balance_type']),value)
            if bank['eur'] is not None:balances.caption(f"≈ EUR {bank['eur']:,.2f}")
            if bank['statement_date']:balances.caption(t('statement_date')+': '+bank['statement_date'])
            if bank['holder_name']:balances.caption(bank['holder_name'])
            balances.write(t('budget_'+bank['status']))
        trip.metric(t('budget_total'),f"EUR {budget['known_budget_eur']:,.2f}")
        for cost in budget['costs']:
            trip.text(t('doc_'+cost['category'])+f": {cost['amount']:,.2f} {cost['currency']}"+(' · '+t('paid_excluded') if cost['paid'] else ''))
        trip.caption(t('allowance_total',days=budget['days'] or '?',amount=f"{budget['allowance_eur'] or 0:,.2f}"))
        if budget['missing']:
            trip.warning(t('budget_missing')+': '+', '.join(t('budget_missing_'+key) for key in budget['missing']))
        if budget.get('rate_date'):
            st.caption(t('budget_rate_date',date=budget['rate_date']))
            st.markdown('[Rates By Exchange Rate API](https://www.exchangerate-api.com)')




@st.fragment(run_every='15s')
def maintenance_refresh():
    try:
        if not _service_controls(force=True)['maintenance_enabled']:
            st.rerun()
    except AccountError:
        pass


def render_maintenance_page():
    st.title(t('maintenance_title'))
    st.info(t('maintenance_message'))
    maintenance_refresh()
    if st.button(t('check_service'),key='check_service'):
        st.session_state.pop('service_snapshot',None)
        st.rerun()




def main():
    _init_session_state()
    initialize_monitoring()
    render_header()
    if not all(setting(key) for key in ("SUPABASE_URL","SUPABASE_ANON_KEY","SUPABASE_SERVICE_ROLE_KEY")):
        st.error(t("config_missing")); return
    try:
        controls=_service_controls()
    except AccountError:
        st.error(t('service_unavailable')); return
    maintenance=controls['maintenance_enabled']
    st.session_state.maintenance_active=maintenance
    if not maintenance and handle_recovery(): return
    _restore_session_from_params()
    if not session_resume.hydrate(get_auth_client):
        st.caption(t('restoring_session'))
        return
    notice=st.session_state.pop("notice",None)
    if notice: st.info(t(notice))
    if not st.session_state.supabase_session:
        if maintenance:
            render_maintenance_page()
            with st.expander(t('management_sign_in')):
                render_auth_screen(management_only=True)
        else:
            render_auth_screen()
        return
    try:
        actor=_refresh_actor()
    except AccountError as exc:
        if str(exc)=="session_expired":
            _clear_local_session("session_expired"); st.rerun()
        if str(exc)=="auth_unavailable" and st.session_state.get('actor'):
            # Keep working from the last verified check; submitting a review still checks live.
            actor=st.session_state.actor
        else:
            st.error(t(str(exc))); return
    st.session_state.watchdog_full_run=True
    session_watchdog()
    if maintenance:
        st.session_state.review_requested=False
        st.session_state.review_result=None; st.session_state.held_review_result=None
        st.session_state.review_cache={}
        st.session_state.pop('document_cache',None)
        if not (actor.approved and actor.role=='super_admin'):
            render_maintenance_page()
            if st.button(t('sign_out')):
                _supabase_sign_out(); st.rerun()
            return
        st.warning(t('maintenance_message'))
        render_admin_dashboard()
        return
    if not actor.approved:
        st.session_state.review_requested=False
        st.session_state.review_result=None; st.session_state.held_review_result=None
        st.session_state.review_cache={}
        st.session_state.pop('document_cache',None)
        render_pending_screen(); return
    render_workspace()


@st.fragment
def render_workspace():
    """Keep navigation and document controls independent of session polling."""
    actor=st.session_state.get('actor')
    if not actor or not actor.approved or st.session_state.get('maintenance_active'):
        st.rerun()
    try:
        _render_workspace(actor)
    except Exception as exc:
        reference=capture_error(exc,'page')
        logger.error('Page failed; reference=%s %s',reference,_error_place(exc))
        st.error(t('review_failed',reference=reference))


def render_account_menu(actor):
    team_only=actor.email.endswith("@"+accounts.TEAM_EMAIL_DOMAIN)
    st.markdown("**"+escape(actor.username or actor.email)+"**")
    if actor.username and not team_only: st.caption(actor.email)
    with st.form("change_password_form",clear_on_submit=True):
        st.markdown("**"+t("change_password")+"**")
        current=st.text_input(t("current_password"),type="password",autocomplete="current-password")
        new=st.text_input(t("new_password"),type="password",autocomplete="new-password",help=t("password_short"))
        confirm=st.text_input(t("confirm_password"),type="password",autocomplete="new-password")
        save=st.form_submit_button(t("save_password"),type="primary",width="stretch")
    if save:
        if len(new)<accounts.MIN_PASSWORD_LENGTH: st.error(t("password_short"))
        elif new!=confirm: st.error(t("password_mismatch"))
        else:
            try:
                accounts.change_password(get_auth_client(),st.session_state.supabase_session,current,new)
                st.success(t("password_updated"))
            except AccountError as exc:
                st.error(t(str(exc)))
    if st.button(t("sign_out"),width="stretch",key="account_sign_out"):
        _supabase_sign_out(); st.rerun()


def _render_workspace(actor):
    nav,out=st.columns([5,1])
    pages=["review","history"]+(["admin"] if actor.role in ("admin","super_admin") else [])
    if st.session_state.get("current_page") not in pages:
        st.session_state.current_page="review"
    with nav:
        page=st.segmented_control(t("navigation"),pages,format_func=t,key="current_page",required=True,label_visibility="collapsed")
    with out:
        with st.popover(t("my_account"),width="stretch"):
            render_account_menu(actor)
    if page!='review':st.session_state.review_requested=False
    if page=="history": render_my_history(); return
    if page=="admin": render_admin_dashboard(); return
    upload_form=render_upload_ui()
    if upload_form is None:
        return
    uploaded,client=upload_form
    request=st.session_state.pop('review_requested',None)
    scope=current_review_scope()
    if (isinstance(request,dict) and request['scope']==scope and request['lang']==st.session_state.lang
            and request['generation']==st.session_state.upload_generation):
        uploaded,client=request['uploaded_files'],request['client_name']
        leftovers=st.empty()
        hide_leftovers(leftovers)
        with st.spinner(t('review_starting'),show_time=True):
            run_review(uploaded,client)
        leftovers.empty()
    render_held_review()
    result=st.session_state.review_result
    if result:
        if result["hash"]!=_compute_upload_hash(uploaded) or result["client_name"]!=client.strip():
            st.info(t("stale_result"))
        else:
            render_report(result)


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        reference=capture_error(exc,'page')
        logger.error('Page failed; reference=%s %s',reference,_error_place(exc))
        st.error(t('review_failed',reference=reference))

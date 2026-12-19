"""Administrator workspace: overview, team accounts, reviews, AI cost and service settings."""
from __future__ import annotations

import csv
from datetime import datetime, timedelta
from html import escape
from io import StringIO
import time
from zoneinfo import ZoneInfo

import altair as alt
import pandas as pd
import streamlit as st

import accounts
from accounts import AccountError, MAX_DAILY_REVIEWS
from i18n import STRINGS, t
from uploads import category_order

CAIRO = ZoneInfo('Africa/Cairo')
SNAPSHOT_SECONDS = 30
# One cutoff with the clean-up in accounts.close_stale_attempts, so both agree on what is stalled.
from time_budget import attempt_max_age
STALLED_AFTER = attempt_max_age()
CHART_DAYS = 14
ROLES = ('user', 'admin', 'super_admin')


def country_name(code):
    key = 'country_' + code.casefold() if code else ''
    return t(key) if key in STRINGS else (code if code.isupper() else code.title()) if code else '—'


def _pill(text, css):
    return f'<span class="pill {css}">{escape(text)}</span>'


def _when(value):
    try:
        return datetime.fromisoformat((value or '').replace('Z', '+00:00')).astimezone(CAIRO)
    except ValueError:
        return None


# ---------------------------------------------------------------- data

def review_rows(attempts, logs, now=None):
    """One row per submitted review. The country is only kept in the completed-review log."""
    now = now or datetime.now(CAIRO)
    countries = {}
    for log in logs:
        name, _, country = (log.get('client_name') or '').partition(':::')
        stamp = _when(log.get('timestamp'))
        if stamp:
            countries.setdefault((name.strip().casefold(), log.get('submitted_by')), []).append((stamp, country.strip()))
    rows = []
    for attempt in attempts:
        stamp = _when(attempt.get('requested_at'))
        if not stamp:
            continue
        client = (attempt.get('client_name') or '').partition(':::')[0].strip()
        status = attempt.get('status') or 'legacy'
        if status == 'running' and now - stamp > STALLED_AFTER:
            status = 'stopped'
        # The log is written when the review ends, so take the first one after it started.
        later = [entry for entry in countries.get((client.casefold(), attempt.get('submitted_by')), []) if entry[0] >= stamp]
        rows.append(dict(client=client, when=stamp, status=status,
            country=min(later)[1] if later and status == 'completed' else '',
            person=attempt.get('submitted_username') or attempt.get('submitted_by') or '',
            score=float(attempt['score']) if attempt.get('score') is not None else None))
    return sorted(rows, key=lambda row: row['when'], reverse=True)


def overview_numbers(rows, now=None):
    now = now or datetime.now(CAIRO)
    today = now.date()
    week = [row for row in rows if (today - row['when'].date()).days < 7]
    before = [row for row in rows if 7 <= (today - row['when'].date()).days < 14]
    scores = [row['score'] for row in week if row['score'] is not None]
    days = [today - timedelta(days=offset) for offset in reversed(range(CHART_DAYS))]
    return dict(today=sum(row['when'].date() == today for row in rows), week=len(week), before=len(before),
        unfinished=sum(row['status'] in ('failed', 'stopped') for row in week),
        average=sum(scores) / len(scores) if scores else None,
        daily=[(day, sum(row['when'].date() == day for row in rows)) for day in days])


def _snapshot(client, session):
    """Short display copy so moving between sections does not wait on the database each time."""
    held = st.session_state.get('admin_snapshot')
    if held and time.monotonic() - held[0] < SNAPSHOT_SECONDS:
        return held[1]
    profiles = accounts.team_profiles(client, session)
    rows = review_rows(accounts.team_attempts(client, session), accounts.review_logs(client, session, team=True))
    st.session_state.admin_snapshot = (time.monotonic(), (profiles, rows))
    return profiles, rows


def _done(notice):
    st.session_state.pop('admin_snapshot', None)
    st.session_state.notice = notice
    st.rerun()


# ---------------------------------------------------------------- page

def render(client, session, actor, controls, upload_order):
    """``controls`` and ``upload_order`` are the app's own cached readers."""
    st.title(t('admin'))
    is_super = actor.role == 'super_admin'
    try:
        state = controls()
    except AccountError:
        st.error(t('service_unavailable')); return
    sections = ['admin_overview', 'admin_team', 'admin_reviews', 'admin_costs'] + (['admin_settings'] if is_super else [])
    if st.session_state.get('admin_section') not in sections:
        st.session_state.admin_section = sections[0]
    with st.container(horizontal=True, horizontal_alignment='distribute', vertical_alignment='center', key='admin_bar'):
        section = st.segmented_control(t('admin_section'), sections, key='admin_section', required=True,
            format_func=lambda key, lang=st.session_state.lang: t(key, lang), label_visibility='collapsed')
        st.html(_pill(t('maintenance_short'), 'critical') if state['maintenance_enabled'] else
                _pill(t('reviews_open_short'), 'success') if state['reviews_enabled'] else _pill(t('reviews_closed_short'), 'high'), width='content')
    if is_super and state['maintenance_enabled'] and section != 'admin_settings':
        render_maintenance_controls(client, session, state)
    if section == 'admin_costs':
        from cost_dashboard import render_cost_dashboard
        render_cost_dashboard(client, session, st.session_state.lang); return
    if section == 'admin_settings':
        render_settings(client, session, state, upload_order); return
    try:
        profiles, rows = _snapshot(client, session)
    except Exception:
        st.error(t('history_failed')); return
    if section == 'admin_overview':
        render_overview(profiles, rows)
    elif section == 'admin_team':
        render_team(client, session, actor, profiles, rows)
    else:
        render_reviews(rows)


# ---------------------------------------------------------------- overview

def _daily_chart(daily):
    frame = pd.DataFrame([dict(day=day.strftime('%d/%m'), reviews=count) for day, count in daily])
    base = alt.Chart(frame).encode(
        x=alt.X('day:O', sort=None, title=None, scale=alt.Scale(paddingInner=.45, paddingOuter=.2), axis=alt.Axis(labelAngle=0, ticks=False, domainColor='#DCE2E8', labelPadding=8)),
        y=alt.Y('reviews:Q', title=None, scale=alt.Scale(nice=True, domainMin=0, domainMax=max(4, max(count for _, count in daily) + 1)), axis=alt.Axis(tickMinStep=1, tickCount=4, ticks=False, domain=False, gridColor='#E7ECF1')),
        tooltip=[alt.Tooltip('day:O', title=t('chart_day')), alt.Tooltip('reviews:Q', title=t('admin_reviews'))])
    return base.mark_bar(color='#0C2B59', cornerRadiusEnd=4).properties(height=240, background='transparent').configure_axis(
        labelColor='#5B6773', labelFontSize=12).configure_view(stroke=None, fill='transparent')


def usage_html(profiles, used):
    """Today's use against each reviewer's own limit."""
    people = sorted((p for p in profiles if p.get('role') == 'user' and p.get('is_approved')),
        key=lambda p: (-used.get(p.get('username'), 0), p.get('username') or ''))
    lines = []
    for person in people:
        limit = min(MAX_DAILY_REVIEWS, person.get('daily_limit') or MAX_DAILY_REVIEWS)
        count = used.get(person.get('username'), 0)
        lines.append(f'<li><span class="usage-name">{escape(person.get("username") or person.get("email") or "")}</span>'
            f'<span class="usage-track{" full" if count >= limit else ""}" aria-hidden="true">'
            f'<span style="inline-size:{min(100, round(100 * count / limit))}%"></span></span>'
            f'<span class="usage-count ltr">{count} / {limit}</span></li>')
    return '<ul class="usage">' + ''.join(lines) + '</ul>' if lines else ''


def _used_today(rows):
    today = datetime.now(CAIRO).date()
    used = {}
    for row in rows:
        if row['when'].date() == today:
            used[row['person']] = used.get(row['person'], 0) + 1
    return used


def render_overview(profiles, rows):
    numbers = overview_numbers(rows)
    with st.container(horizontal=True, key='admin_numbers'):
        st.metric(t('metric_today'), numbers['today'], border=True)
        st.metric(t('metric_week'), numbers['week'], border=True, help=t('metric_previous', count=numbers['before']))
        st.metric(t('metric_unfinished'), numbers['unfinished'], border=True)
        st.metric(t('metric_average'), '—' if numbers['average'] is None else f"{numbers['average']:.0f}%", border=True)
    chart, people = st.columns([3, 2])
    with chart.container(border=True, key='card_admin_chart'):
        st.subheader(t('chart_title', days=CHART_DAYS))
        st.altair_chart(_daily_chart(numbers['daily']), width='stretch')
    with people.container(border=True, key='card_admin_usage'):
        st.subheader(t('usage_title'))
        usage = usage_html(profiles, _used_today(rows))
        st.html(usage) if usage else st.info(t('team_empty'))
    st.subheader(t('recent_reviews'))
    _review_table(rows[:8])


# ---------------------------------------------------------------- team

def render_team(client, session, actor, profiles, rows):
    heading, action = st.columns([3, 1], vertical_alignment='center')
    heading.subheader(t('team_count', count=len(profiles)))
    if action.button(t('create_team_account'), type='primary', icon=':material/person_add:', width='stretch', key='open_create_account'):
        _create_dialog(client, session, actor)
    used = _used_today(rows)
    latest = {}
    for row in rows:
        latest.setdefault(row['person'], row['when'])
    order = {'super_admin': 0, 'admin': 1, 'user': 2}
    with st.container(border=True, key='card_admin_team'):
        for index, profile in enumerate(sorted(profiles, key=lambda p: (order.get(p.get('role'), 3), p.get('username') or ''))):
            if index:
                st.divider()
            _team_row(client, session, actor, profile, used, latest)


def _team_row(client, session, actor, profile, used, latest):
    name = profile.get('username') or profile.get('email') or profile['id']
    active = bool(profile.get('is_approved'))
    who, status, today, last, manage = st.container(key='member_' + profile['id']).columns([3, 2, 2, 2, 2], vertical_alignment='center')
    who.html(f'<strong class="member-name">{escape(name)}</strong><span class="member-note">{escape(t(profile.get("role", "user")))}</span>')
    status.html(_pill(t('account_active' if active else 'account_off'), 'success' if active else 'waiting'))
    limit = t('unlimited') if profile.get('role') != 'user' else min(MAX_DAILY_REVIEWS, profile.get('daily_limit') or MAX_DAILY_REVIEWS)
    today.html(f'<span class="member-note">{escape(t("today"))}</span><span class="ltr">{used.get(name, 0)} / {escape(str(limit))}</span>')
    seen = latest.get(name)
    last.html(f'<span class="member-note">{escape(t("last_review"))}</span><span class="ltr">{seen.strftime("%d/%m/%Y") if seen else "—"}</span>')
    allowed = profile['id'] != actor.user_id and (actor.role == 'super_admin' or profile.get('role') == 'user')
    if manage.button(t('manage'), key='manage_' + profile['id'], disabled=not allowed, width='stretch',
            help=None if allowed else t('manage_own_hint' if profile['id'] == actor.user_id else 'super_admin_section')):
        st.dialog(name)(render_member)(client, session, actor, profile)


def _create_dialog(client, session, actor):
    st.dialog(t('create_team_account'))(render_create_account)(client, session, actor)


def render_create_account(client, session, actor):
    with st.form('create_team_account_form', border=False):
        username = st.text_input(t('username'), max_chars=32, help=t('username_hint'))
        password = st.text_input(t('password'), type='password', autocomplete='new-password', help=t('password_short'))
        role = st.selectbox(t('role'), ROLES, key='new_account_role',
            format_func=lambda key, lang=st.session_state.lang: t(key, lang)) if actor.role == 'super_admin' else 'user'
        create = st.form_submit_button(t('create_team_account'), type='primary', width='stretch')
    if create:
        try:
            accounts.create_team_account(client, session, username, password, role)
        except AccountError as exc:
            st.error(t(str(exc))); return
        _done('account_ready')


def render_member(client, session, actor, profile):
    """Everything an administrator can change about one account."""
    target = profile['id']
    active = bool(profile.get('is_approved'))
    if actor.role == 'super_admin':
        with st.form('permissions_' + target, border=False):
            role = st.selectbox(t('role'), ROLES, index=ROLES.index(profile.get('role', 'user')),
                format_func=lambda key, lang=st.session_state.lang: t(key, lang), key='role_' + target)
            unlimited = profile.get('role') in ('admin', 'super_admin')
            if unlimited:
                st.caption(t('admin_reviews_unlimited'))
            day_column, hour_column = st.columns(2)
            day = day_column.number_input(t('daily_limit', limit=MAX_DAILY_REVIEWS), 1, MAX_DAILY_REVIEWS, key='day_' + target, disabled=unlimited,
                value=min(MAX_DAILY_REVIEWS, profile.get('daily_limit') or MAX_DAILY_REVIEWS))
            hour = hour_column.number_input(t('hourly_limit'), 1, 100, value=profile.get('hourly_limit') or 5, key='hour_' + target, disabled=unlimited)
            if st.form_submit_button(t('save_changes'), type='primary', width='stretch'):
                try:
                    accounts.super_update(client, session, target, role, active, hour, day)
                except AccountError as exc:
                    st.error(t(str(exc)))
                else:
                    _done('permissions_updated')
        st.divider()
    with st.form('reset_password_' + target, border=False, clear_on_submit=True):
        password = st.text_input(t('new_password'), type='password', autocomplete='new-password', help=t('password_short'))
        if st.form_submit_button(t('save_password'), width='stretch'):
            try:
                accounts.reset_team_password(client, session, target, password)
                st.success(t('reset_member_done'))
            except AccountError as exc:
                st.error(t(str(exc)))
    if profile.get('role') == 'user':
        st.divider()
        st.caption(t('switch_off_hint' if active else 'switch_on_hint'))
        if st.button(t('switch_off' if active else 'switch_on'), key='approval_' + target, width='stretch'):
            try:
                accounts.set_approval(client, session, target, not active)
            except AccountError as exc:
                st.error(t(str(exc)))
            else:
                _done('access_updated')


# ---------------------------------------------------------------- reviews

def _review_table(rows):
    if not rows:
        st.info(t('no_results')); return
    labels = dict(client=t('client_name'), country=t('country'), person=t('reviewer'), status=t('status'), score=t('score_column'), when=t('date'))
    order = list(labels)
    if st.session_state.lang == 'ar':
        order.reverse()
    show = dict(country=country_name, status=t, when=lambda value: value.replace(tzinfo=None))
    st.dataframe([{labels[key]: show.get(key, lambda value: value)(row[key]) for key in order} for row in rows],
        hide_index=True, width='stretch', column_config={
            labels['when']: st.column_config.DatetimeColumn(format='DD/MM/YYYY HH:mm'),
            labels['score']: st.column_config.ProgressColumn(min_value=0, max_value=100, format='%.0f%%', color='#0C2B59')})


def reviews_csv(rows):
    buffer = StringIO(); writer = csv.writer(buffer)
    writer.writerow([t(key) for key in ('client_name', 'country', 'reviewer', 'status', 'score_column', 'date')])
    for row in rows:
        values = [row['client'], country_name(row['country']), row['person'], t(row['status']),
                  '' if row['score'] is None else row['score'], row['when'].strftime('%Y-%m-%d %H:%M')]
        # Spreadsheet formula injection can originate from client names or usernames.
        writer.writerow(["'" + v if isinstance(v, str) and v.lstrip().startswith(('=', '+', '-', '@')) else v for v in values])
    return buffer.getvalue().encode('utf-8-sig')


@st.fragment
def render_reviews(rows):
    search_column, person_column, status_column, date_column = st.columns([3, 2, 2, 2])
    search = search_column.text_input(t('search'), key='reviews_search', placeholder=t('reviews_search'), icon=':material/search:',
        label_visibility='collapsed').strip().casefold()
    people = person_column.multiselect(t('reviewer'), sorted({row['person'] for row in rows}), key='reviews_people',
        placeholder=t('reviewer'), label_visibility='collapsed')
    statuses = status_column.multiselect(t('status'), sorted({row['status'] for row in rows}), key='reviews_status',
        format_func=lambda key, lang=st.session_state.lang: t(key, lang), placeholder=t('status'), label_visibility='collapsed')
    periods = {'period_all': None, 'period_today': 1, 'period_week': 7, 'period_month': 30}
    period = periods[date_column.selectbox(t('cost_period'), list(periods), key='reviews_period',
        format_func=lambda key, lang=st.session_state.lang: t(key, lang), label_visibility='collapsed')]
    today = datetime.now(CAIRO).date()
    shown = [row for row in rows
        if (not search or search in f"{row['client']} {country_name(row['country'])} {row['person']}".casefold())
        and (not people or row['person'] in people) and (not statuses or row['status'] in statuses)
        and (period is None or (today - row['when'].date()).days < period)]
    count, export = st.columns([3, 1], vertical_alignment='center')
    count.caption(t('reviews_count', shown=len(shown), total=len(rows)))
    _review_table(shown)
    if shown:
        export.download_button(t('export_csv'), reviews_csv(shown), file_name='MG-reviews.csv', mime='text/csv',
            icon=':material/download:', width='stretch', key='reviews_csv', on_click='ignore')


# ---------------------------------------------------------------- settings

def render_settings(client, session, state, upload_order):
    reviews, website = st.columns(2)
    with reviews.container(border=True, key='card_admin_reviews_switch'):
        st.subheader(t('new_reviews'))
        st.caption(t('reviews_open' if state['reviews_enabled'] else 'reviews_closed'))
        if st.button(t('pause_reviews' if state['reviews_enabled'] else 'resume_reviews'), key='reviews_switch', width='stretch'):
            _switch(accounts.set_reviews_enabled, client, session, not state['reviews_enabled'])
    with website.container(border=True, key='card_admin_website_switch'):
        render_maintenance_controls(client, session, state)
    with st.container(border=True, key='card_admin_uploads'):
        render_category_order_editor(client, session, upload_order)


def _switch(action, client, session, enabled):
    try:
        action(client, session, enabled)
    except Exception:
        st.error(t('access_update_failed')); return
    st.session_state.pop('service_snapshot', None)
    st.rerun()


def render_maintenance_controls(client, session, state):
    paused = state['maintenance_enabled']
    st.subheader(t('admin_maintenance'))
    st.caption(t('maintenance_short' if paused else 'website_live'))
    if st.button(t('resume_website' if paused else 'pause_website'), type='primary' if paused else 'secondary',
            key='maintenance_switch', width='stretch'):
        _switch(accounts.set_maintenance, client, session, not paused)


def render_category_order_editor(client, session, upload_order):
    st.subheader(t('category_order'))
    order = category_order(st.session_state.setdefault('category_order_draft', list(upload_order())))
    selected = st.selectbox(t('category_to_move'), order, format_func=lambda c: t('doc_' + c), key='category_to_move')
    index = order.index(selected)
    up, down, save = st.columns(3)
    for column, delta, label in ((up, -1, 'move_up'), (down, 1, 'move_down')):
        if column.button(t(label), disabled=not 0 <= index + delta < len(order), width='stretch'):
            order[index], order[index + delta] = order[index + delta], order[index]
            st.session_state.category_order_draft = order
            st.rerun()
    if save.button(t('save_order'), type='primary', width='stretch'):
        try:
            accounts.save_upload_category_order(client, session, order)
            st.session_state.category_order_cache = (time.monotonic(), order)
            st.success(t('order_saved'))
        except Exception:
            st.error(t('access_update_failed'))
    st.html('<ol class="upload-order">' + ''.join(f'<li>{escape(t("doc_" + category))}</li>' for category in order) + '</ol>')

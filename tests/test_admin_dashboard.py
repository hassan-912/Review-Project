"""Numbers, history rows and export in the administrator workspace (invented data only)."""
from datetime import datetime,timedelta

import admin_dashboard as admin

NOW=datetime(2030,1,15,12,0,tzinfo=admin.CAIRO)


def attempt(name,minutes,status='completed',score=90,person='reviewer.one'):
    return dict(client_name=name,submitted_username=person,submitted_by=person+'@example.com',score=score,status=status,
        requested_at=(NOW-timedelta(minutes=minutes)).isoformat())


def log(name,minutes,country,person='reviewer.one'):
    return dict(client_name=name+':::'+country,submitted_by=person+'@example.com',timestamp=(NOW-timedelta(minutes=minutes)).isoformat())


def test_each_review_gets_the_country_of_its_own_run():
    rows=admin.review_rows([attempt('FICTIONAL',100),attempt('FICTIONAL',10)],[log('FICTIONAL',97,'France'),log('FICTIONAL',8,'USA')],NOW)
    assert [row['country'] for row in rows]==['USA','France']


def test_another_reviewers_log_is_not_borrowed():
    rows=admin.review_rows([attempt('FICTIONAL',10)],[log('FICTIONAL',8,'USA','reviewer.two')],NOW)
    assert rows[0]['country']==''


def test_abandoned_review_is_not_shown_as_still_running():
    rows=admin.review_rows([attempt('A',5,'running',None),attempt('B',45,'running',None)],[],NOW)
    assert [row['status'] for row in rows]==['running','stopped']


def test_overview_numbers():
    day=24*60
    rows=admin.review_rows([attempt('A',10,score=80),attempt('B',2*day,score=100),attempt('C',3*day,'failed',None),attempt('D',8*day)],[],NOW)
    numbers=admin.overview_numbers(rows,NOW)
    assert (numbers['today'],numbers['week'],numbers['before'],numbers['unfinished'],numbers['average'])==(1,3,1,1,90)
    assert len(numbers['daily'])==admin.CHART_DAYS and sum(count for _,count in numbers['daily'])==4


def test_usage_list_escapes_names_and_marks_a_full_allowance():
    people=[dict(username='<b>x</b>',role='user',is_approved=True,daily_limit=7),dict(username='off',role='user',is_approved=False,daily_limit=7)]
    html=admin.usage_html(people,{'<b>x</b>':7})
    assert '<b>' not in html and '7 / 7' in html and 'full' in html and 'off' not in html


def test_export_neutralises_spreadsheet_formulas(monkeypatch):
    monkeypatch.setattr(admin,'t',lambda key,*a,**kw:key)
    text=admin.reviews_csv(admin.review_rows([attempt('=1+1',5)],[],NOW)).decode('utf-8-sig')
    assert "'=1+1" in text

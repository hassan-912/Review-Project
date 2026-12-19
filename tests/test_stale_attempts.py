"""A review whose server process died (restart, redeploy, crash, out of memory) never runs its
own clean-up, so its attempt would stay 'running' for ever. Starting any later review closes it."""
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
from unittest.mock import Mock

import accounts
import time_budget

NOW=datetime(2026,12,18,12,0,tzinfo=timezone.utc)


class Query:
    def __init__(self,table):self.table,self.filters,self.values=table,[],None
    def update(self,values):self.values=values;return self
    def eq(self,column,value):self.filters.append(lambda row:row.get(column)==value);return self
    def lt(self,column,value):self.filters.append(lambda row:row[column]<value);return self
    def is_(self,column,value):self.filters.append(lambda row:row.get(column) is None);return self
    def not_(self):return self
    def execute(self):
        rows=[row for row in self.table.rows if all(check(row) for check in self.filters)]
        for row in rows:row.update(self.values)
        return SimpleNamespace(data=rows)


class NotQuery(Query):
    """Supabase's .not_.is_('score','null') keeps rows that have a score."""
    def is_(self,column,value):self.filters.append(lambda row:row.get(column) is not None);return self
    @property
    def not_(self):return self


class Attempts:
    def __init__(self,rows):self.rows=rows
    def update(self,values):
        query=Query(self);query.values=values
        query.not_=NotQuery(self);query.not_.filters=query.filters;query.not_.values=values
        return query


def attempt(minutes_ago,status='running',score=None,request_id=None):
    return dict(request_id=request_id or f'r{minutes_ago}',user_id='test',status=status,score=score,
                requested_at=(NOW-timedelta(minutes=minutes_ago)).isoformat())


def database_with(rows):
    table=Attempts(rows);database=Mock();database.table.return_value=table
    return database,table


def test_running_attempts_older_than_the_longest_review_are_closed(monkeypatch):
    rows=[attempt(90),attempt(45,score=72.5),attempt(31),attempt(5),attempt(120,status='completed',score=80.0)]
    database,_=database_with(rows)
    monkeypatch.setattr(accounts,'admin_client',lambda:database)
    closed=accounts.close_stale_attempts(now=NOW)
    status={row['request_id']:(row['status'],row['score']) for row in rows}
    # No score: the review never produced a result. A saved score: the review did finish.
    assert status['r90']==('failed',None)
    assert status['r45']==('completed',72.5)
    assert status['r31']==('failed',None)
    # A review still inside its time limit keeps running; finished rows are never touched.
    assert status['r5']==('running',None)
    assert status['r120']==('completed',80.0)
    assert closed==3


def test_cutoff_outlasts_the_slowest_review_seen():
    # The slowest saved review took about 16 minutes plus up to 4 minutes for the letter check.
    assert time_budget.attempt_max_age()>=timedelta(minutes=30)


def test_starting_a_review_closes_stale_attempts_first(monkeypatch):
    calls=[]
    monkeypatch.setattr(accounts,'close_stale_attempts',lambda **kw:calls.append('sweep') or 0)
    client=Mock();client.auth.get_user.return_value.user=SimpleNamespace(id='test',email='test@example.com')
    database=Mock()
    database.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data=[
        dict(is_approved=True,role='user',username='synthetic',hourly_limit=5,daily_limit=7)]
    database.rpc.return_value.execute.return_value.data=True
    monkeypatch.setattr(accounts,'admin_client',lambda:database)
    monkeypatch.setattr(accounts,'ensure_service_available',lambda:None)
    accounts.reserve_review(client,SimpleNamespace(access_token='synthetic'),request_id='new',client_name='Synthetic')
    assert calls==['sweep']
    database.rpc.assert_called_once()


def test_a_failed_sweep_never_blocks_a_review(monkeypatch):
    def broken(**kw):raise RuntimeError('database unreachable')
    monkeypatch.setattr(accounts,'close_stale_attempts',broken)
    client=Mock();client.auth.get_user.return_value.user=SimpleNamespace(id='test',email='test@example.com')
    database=Mock()
    database.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data=[
        dict(is_approved=True,role='user',username='synthetic',hourly_limit=5,daily_limit=7)]
    database.rpc.return_value.execute.return_value.data=True
    monkeypatch.setattr(accounts,'admin_client',lambda:database)
    monkeypatch.setattr(accounts,'ensure_service_available',lambda:None)
    actor=accounts.reserve_review(client,SimpleNamespace(access_token='synthetic'),request_id='new')
    assert actor.user_id=='test'


def test_a_normal_review_still_finishes_and_is_not_swept(monkeypatch):
    rows=[attempt(0,request_id='live')]
    database,_=database_with(rows)
    monkeypatch.setattr(accounts,'admin_client',lambda:database)
    monkeypatch.setattr(accounts,'verified_actor',lambda *a,**kw:SimpleNamespace(user_id='test'))
    assert accounts.close_stale_attempts(now=NOW)==0
    accounts.finish_attempt(Mock(),object(),'live',88.0)
    assert rows[0]['status']=='completed' and rows[0]['score']==88.0

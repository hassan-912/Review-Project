import re
from pathlib import Path

SQL = (Path(__file__).resolve().parents[1] / 'supabase' / 'migrations' / '202611170001_gemini_extraction.sql').read_text('utf-8')


def test_one_usage_row_per_review_and_purpose():
    assert "purpose in ('extraction','review')" in SQL
    assert 'drop constraint gemini_review_usage_review_id_key' in SQL
    assert 'unique index gemini_usage_review_purpose on public.gemini_review_usage(review_id,purpose)' in SQL
    assert 'where review_id=p_review_id and purpose=v_purpose' in SQL


def test_shared_limits_reset_at_pacific_midnight_and_cannot_race():
    assert "America/Los_Angeles" in SQL
    assert "pg_advisory_xact_lock(hashtextextended('gemini_request_log',0))" in SQL
    assert "interval '60 seconds'" in SQL


def test_request_log_is_private_metadata_only():
    table = re.search(r'create table public\.gemini_request_log \((.*?)\);', SQL, re.S).group(1)
    columns = {line.split()[0] for line in table.strip().splitlines()}
    assert columns == {'id', 'at', 'model', 'purpose'}
    assert 'alter table public.gemini_request_log enable row level security' in SQL
    assert 'revoke all on public.gemini_request_log from public,anon,authenticated' in SQL


def test_functions_are_service_role_only_and_transaction_wrapped():
    for name in ('take_gemini_request', 'gemini_requests_left', 'reserve_gemini_usage'):
        assert re.search(rf'revoke all on function public\.{name}\(.*?\) from public,anon,authenticated', SQL)
    assert SQL.lstrip().splitlines()[3] == 'begin;' and SQL.rstrip().endswith('commit;')

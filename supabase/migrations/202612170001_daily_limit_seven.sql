-- Raise the daily review limit for reviewers from 5 to 7.
begin;
alter table public.profiles drop constraint if exists profiles_daily_limit_max_five;
alter table public.profiles drop constraint if exists profiles_daily_limit_max_seven;
alter table public.profiles alter column daily_limit set default 7;
update public.profiles set daily_limit=7;
alter table public.profiles add constraint profiles_daily_limit_max_seven check(daily_limit between 1 and 7);

create or replace function public.reserve_review_attempt(
 p_user_id uuid,p_request_id uuid,p_hourly_limit integer,p_daily_limit integer
) returns boolean language plpgsql security invoker set search_path='' as $$
declare limits public.profiles; hourly_count integer; daily_count integer;
 day_start timestamptz:=date_trunc('day',now() at time zone 'Africa/Cairo') at time zone 'Africa/Cairo';
begin
 perform pg_advisory_xact_lock(hashtextextended(p_user_id::text,0));
 select * into limits from public.profiles where id=p_user_id and is_approved;
 if limits.id is null or not coalesce((select reviews_enabled and not maintenance_enabled from public.app_controls where id),false) then return false; end if;
 if exists(select 1 from public.review_attempts where request_id=p_request_id) then return false; end if;
 select count(*) filter(where requested_at>now()-interval '1 hour'),
        count(*) filter(where requested_at>=day_start) into hourly_count,daily_count
 from public.review_attempts where user_id=p_user_id and requested_at>=least(day_start,now()-interval '1 hour');
 if hourly_count>=limits.hourly_limit or daily_count>=least(limits.daily_limit,7) then return false; end if;
 insert into public.review_attempts(request_id,user_id) values(p_request_id,p_user_id);
 return true;
end $$;
revoke all on function public.reserve_review_attempt(uuid,uuid,integer,integer) from public,anon,authenticated;
grant execute on function public.reserve_review_attempt(uuid,uuid,integer,integer) to service_role;
commit;

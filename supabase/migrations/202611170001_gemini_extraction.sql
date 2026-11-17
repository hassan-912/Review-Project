-- Stage 1: one Gemini usage row per review and purpose (extraction, review), plus a shared
-- request counter so per-minute and per-day limits hold across all staff and server workers.
-- Metadata only: never prompts, document text or model output. Apply once to the existing project.
begin;

alter table public.gemini_review_usage
  add column purpose text not null default 'review' check(purpose in ('extraction','review'));
alter table public.gemini_review_usage drop constraint gemini_review_usage_review_id_key;
create unique index gemini_usage_review_purpose on public.gemini_review_usage(review_id,purpose);

create or replace function public.reserve_gemini_usage(p_user_id uuid,p_review_id uuid,p_event jsonb)
returns boolean language plpgsql security invoker set search_path='' as $$
declare reviewer public.profiles; v_purpose text:=coalesce(p_event->>'purpose','review');
begin
 perform pg_advisory_xact_lock(hashtextextended(p_user_id::text,0));
 if v_purpose not in ('extraction','review') then return false; end if;
 select * into reviewer from public.profiles where id=p_user_id and is_approved;
 if reviewer.id is null or not coalesce((select reviews_enabled and not maintenance_enabled from public.app_controls where id),false) then return false; end if;
 if not exists(select 1 from public.review_attempts where request_id=p_review_id and user_id=p_user_id and status='running') then return false; end if;
 if exists(select 1 from public.gemini_review_usage where review_id=p_review_id and purpose=v_purpose) then return false; end if;
 insert into public.gemini_review_usage(id,review_id,user_id,username,model,purpose,input_rate,cached_rate,output_rate,
 price_source,usd_egp,fx_date,fx_source,files)
 values((p_event->>'id')::uuid,p_review_id,p_user_id,coalesce(reviewer.username,''),p_event->>'model',v_purpose,
 (p_event->>'input_rate')::numeric,(p_event->>'cached_rate')::numeric,(p_event->>'output_rate')::numeric,
 p_event->>'price_source',(p_event->>'usd_egp')::numeric,(p_event->>'fx_date')::date,p_event->>'fx_source',p_event->'files');
 return true;
end $$;
revoke all on function public.reserve_gemini_usage(uuid,uuid,jsonb) from public,anon,authenticated;
grant execute on function public.reserve_gemini_usage(uuid,uuid,jsonb) to service_role;

-- One row per HTTP request sent to Gemini (retries included).
create table public.gemini_request_log (
 id bigint generated always as identity primary key,
 at timestamptz not null default now(),
 model text not null,
 purpose text not null check(purpose in ('extraction','review'))
);
create index gemini_request_log_model_at on public.gemini_request_log(model,at);
alter table public.gemini_request_log enable row level security;
revoke all on public.gemini_request_log from public,anon,authenticated;
grant select,insert on public.gemini_request_log to service_role;

-- Google's daily quotas reset at midnight Pacific time.
create function public.gemini_quota_window(p_model text,p_rpm int,p_rpd int)
returns jsonb language plpgsql stable security invoker set search_path='' as $$
declare
 v_day_start timestamptz:=date_trunc('day',now() at time zone 'America/Los_Angeles') at time zone 'America/Los_Angeles';
 v_minute int; v_day int; v_oldest timestamptz;
begin
 select count(*) into v_minute from public.gemini_request_log where model=p_model and at>now()-interval '60 seconds';
 select count(*) into v_day from public.gemini_request_log where model=p_model and at>=v_day_start;
 select min(at) into v_oldest from public.gemini_request_log where model=p_model and at>now()-interval '60 seconds';
 return jsonb_build_object(
  'minute_used',v_minute,'day_used',v_day,'left_today',greatest(p_rpd-v_day,0),'limit',p_rpd,
  'resets_at',v_day_start+interval '1 day',
  'wait_seconds',case when v_minute>=p_rpm then greatest(ceil(extract(epoch from (v_oldest+interval '60 seconds'-now())))::int,1) else 0 end);
end $$;
revoke all on function public.gemini_quota_window(text,int,int) from public,anon,authenticated;
grant execute on function public.gemini_quota_window(text,int,int) to service_role;

create function public.take_gemini_request(p_model text,p_purpose text,p_rpm int,p_rpd int)
returns jsonb language plpgsql security invoker set search_path='' as $$
declare v_window jsonb;
begin
 if p_rpm<1 or p_rpd<1 or p_purpose not in ('extraction','review') then raise exception 'invalid Gemini limit'; end if;
 -- One global lock: counting and inserting must not race between workers.
 perform pg_advisory_xact_lock(hashtextextended('gemini_request_log',0));
 v_window:=public.gemini_quota_window(p_model,p_rpm,p_rpd);
 if (v_window->>'left_today')::int<=0 or (v_window->>'wait_seconds')::int>0 then
  return v_window||jsonb_build_object('allowed',false);
 end if;
 insert into public.gemini_request_log(model,purpose) values(p_model,p_purpose);
 return v_window||jsonb_build_object('allowed',true,'left_today',(v_window->>'left_today')::int-1);
end $$;
revoke all on function public.take_gemini_request(text,text,int,int) from public,anon,authenticated;
grant execute on function public.take_gemini_request(text,text,int,int) to service_role;

create function public.gemini_requests_left(p_model text,p_rpd int)
returns jsonb language sql stable security invoker set search_path='' as $$
 select public.gemini_quota_window(p_model,2147483647,p_rpd);
$$;
revoke all on function public.gemini_requests_left(text,int) from public,anon,authenticated;
grant execute on function public.gemini_requests_left(text,int) to service_role;

notify pgrst,'reload schema';
commit;

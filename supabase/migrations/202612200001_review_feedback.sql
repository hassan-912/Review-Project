-- The review team's verdict on each check the review raised (Correct / False alarm), and the mistakes it missed.
-- Staff write their own rows; only admins read them, write a short example with client details removed and approve it.
-- Only approved example_text ever reaches the Gemini prompt; the staff note never does.
-- The app writes through the service role (server side, see accounts.save_feedback); the policies below also hold
-- for any direct use of the authenticated role.
begin;

create table if not exists public.review_feedback (
  id uuid primary key default gen_random_uuid(),
  -- No foreign key: review_attempts rows are removed after 32 days, the team's feedback is kept.
  request_id uuid not null,
  -- 'message_key:field' for a check, 'missed:<document type>' for a mistake the review did not find.
  rule_code text not null check (char_length(rule_code) between 1 and 80),
  source text not null check (source in ('rule','ai')),
  verdict text not null check (verdict in ('correct','false_alarm','missed')),
  note text not null default '' check (char_length(note) <= 500),
  created_by uuid not null default auth.uid() references public.profiles(id) on delete cascade,
  created_at timestamptz not null default now(),
  example_text text check (example_text is null or char_length(example_text) <= 600),
  example_approved boolean not null default false,
  check (not example_approved or char_length(coalesce(example_text,'')) > 0)
);
create index if not exists review_feedback_created on public.review_feedback(created_at desc);
create index if not exists review_feedback_examples on public.review_feedback(created_at desc) where example_approved;

alter table public.review_feedback enable row level security;
revoke all on public.review_feedback from public,anon,authenticated;
grant insert on public.review_feedback to authenticated;
grant select,update(example_text,example_approved) on public.review_feedback to authenticated;
grant all on public.review_feedback to service_role;

drop policy if exists "Staff add their own feedback" on public.review_feedback;
create policy "Staff add their own feedback" on public.review_feedback for insert to authenticated
with check (created_by=(select auth.uid()) and not example_approved and example_text is null
  and exists(select 1 from public.profiles where id=(select auth.uid()) and is_approved));

drop policy if exists "Admins read feedback" on public.review_feedback;
create policy "Admins read feedback" on public.review_feedback for select to authenticated
using (exists(select 1 from public.profiles where id=(select auth.uid()) and is_approved and role in ('admin','super_admin')));

drop policy if exists "Admins approve examples" on public.review_feedback;
create policy "Admins approve examples" on public.review_feedback for update to authenticated
using (exists(select 1 from public.profiles where id=(select auth.uid()) and is_approved and role in ('admin','super_admin')))
with check (exists(select 1 from public.profiles where id=(select auth.uid()) and is_approved and role in ('admin','super_admin')));

notify pgrst, 'reload schema';
commit;

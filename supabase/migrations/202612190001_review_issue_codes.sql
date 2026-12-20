-- Which kinds of problem each finished review found, for the admin "most common mistakes" list.
-- Codes only (for example 'identity.mismatch:full_name'): never client names, values or document text.
-- NULL means the review finished before this column existed, or failed.
begin;
alter table public.review_attempts add column if not exists issue_codes text[];
notify pgrst, 'reload schema';
commit;

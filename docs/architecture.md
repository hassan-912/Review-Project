# Schengen Business review: architecture

Approved by Hassan on 19 December 2026. Update this file when a decision changes.

**Goal:** review a Schengen business-trip file as one whole: the invitation, the employer's
statement and the company papers must agree with the passport, form, flight and hotel.

**Decision:** keep the existing stack (Streamlit, Python, Supabase, Gemini reading). Add two
document types, two upload cards shown only for Business, and a code-only checks module.
No new services or tables.

| Part | Choice | Why | Rejected option | Why not |
|---|---|---|---|---|
| Upload | Two cards shown only for Business: inviting-company invitation, sending-company statement. Registry/tax card stays in the Employment card. | Staff see what is missing; same pattern as Spain's extra cards, so the saved admin card order is untouched. | Everything in "Supporting documents", Gemini sorts it | A misfiled letter silently skips checks; a missing invitation cannot be detected. |
| Reading | Gemini reads `business_invitation` and `company_statement`, with page and exact quote per value. | Invitations are free-form; the existing pipeline already verifies quotes. | Local template reader | Every company letter has its own layout. |
| Checks | `business_review.py`, exact comparisons in code. | Exact answers belong in code; AI never changes the score. | AI judges the letters | No proof, results vary per run. |
| Judgement | The existing AI reviewer also sees the invitation; advice only. | Plausibility (visit length vs purpose) needs judgement. | No AI | Loses a useful second opinion. |

## Checks (source: EU list for Egypt, C(2023) 2743 annex, section 2)

| # | Check | Level |
|---|---|---|
| B1 | Invitation visit dates within the form arrival/departure and the flight dates. Not the hotel: the host may house the applicant (decided while building, 19 Dec 2026) | Must fix |
| B2 | Applicant name in invitation and statement vs passport | Must fix |
| B3 | Position vs HR letter; employer vs HR letter (form only when there is no HR letter). Partly matching names are Verify, not Must fix | Must fix |
| B4 | Who pays: invitation vs statement | Must fix when they contradict |
| B5 | Inviting company country (or its city's country) vs the form's main destination | Should fix |
| B6 | Required content missing (address, contact, signer name/position, purpose, duration, who pays) | Should fix |
| B7 | Stamp and signature on both letters | Verify (image judgement) |
| B8 | Registry/tax card company vs statement; registry not expired before the trip | Must fix |
| B9 | Salary and years employed in statement vs HR letter | Must fix |

Every check has a test that catches the error and a test where a correct file stays clean.
Tests use invented people only.

## Build order
1. Answer sheets from 2-3 real business files (kept on this machine only); an invented test person built from them.
2. Document types, fields and Gemini reading tests.
3. Upload cards and checklist, visible to the super admin only.
4. `business_review.py` with B1-B9 and tests.
5. Real files on the live site with paid Gemini; measure misses and false alarms separately; then unlock Business for staff.

## Risks
1. Business needs paid Gemini: the local reader cannot read free-form letters, so without billing every business review shows "NOT complete".
2. Rules written before real samples may raise false alarms: answer sheets come first.
3. UAE applicants: the UAE list is not confirmed; Business starts with the Egypt list and says so.

## Not building now
Local reading of business letters; country-specific national forms; the UAE business list;
conferences as a separate type; Canada and UK.

## Sources (checked 19 December 2026)
- https://home-affairs.ec.europa.eu/system/files/2023-05/C-2023-2743-annex_en.PDF
- https://aistudio.google.com/docs/terms
- https://aistudio.google.com/docs/pricing

# Reviewer's desk and team format (approved by Hassan, 19 December 2026)

Brings the claude.ai artifact reviewer into this app, so teammates without a Claude account can use it.
Same stack; no new services. One new column, `review_attempts.issue_codes text[]`
(supabase/migrations/202612190001_review_issue_codes.sql), holding check codes only, never names, values or text.

| Part | Where | Note |
|---|---|---|
| Reviewer's desk during a review | `desk.py`, app.py `run_review` | The person's own first pages turn under a CSS scan line; notes follow the pipeline steps. Adds no waiting. |
| Numbered summary and cards: screenshot (red found, green reference) then 2-3 Arabic sentences | `report_view.py`, `team_notes.py` | The review team's format. |
| Team checks in code | `team_checks.py` | Form purpose vs the review's trip type; Single on the form while the family record names a spouse. Unsure checkboxes give no finding. |
| Team checks for the AI reviewer | `narrative_reviewer/prompt.py` | Every name mention and title in the letter, companions' exact relationship, travel history, employer name. Advice only. |
| Reading rules | `gemini_extraction/prompt.py`, `truth_schema.py` | Form checkboxes (marital_status, travel_purpose), passport values from the data page only, Arabic-Indic digits one by one. |
| Sharper scans | `GEMINI_SCAN_RESOLUTION` setting, off by default | Gemini 3 per-part `mediaResolution`. Google says PDFs rarely gain above medium; measure on a real scan before turning it on. |
| Corrections PDF in the same layout | `corrections_pdf.py`, `pdf_report.py` | Built by the second session. |
| Most common mistakes | `admin_dashboard.py` | Counts codes over 30 days; shows those seen in 2+ reviews. |

Not building now: UK and Canada (need their own official checklists; their sites blocked automated reading).
Sources (checked 19 December 2026): https://aistudio.google.com/docs/media-resolution ,
https://aistudio.google.com/api-reference/generate-content

# Claude's officer read in Gemini, and learning from the team (approved by Hassan, 20 December 2026)

| Part | Where | Note |
|---|---|---|
| Officer read with the artifact's instructions | `narrative_reviewer/prompt.py` | Trip story, job/money/family, form answers, insurance terms, MG team checks, the "do not flag" list. One Gemini call, as before. |
| Same output as the Claude artifact | `contracts.py`, `model_output.py`, `grounding.py` | Each finding has level (must/should/verify), code, and `ar`: a 2-3 sentence Egyptian Arabic team note; plus up to 5 Arabic story lines. Gemini must send them; locally a finding without them still counts as verify/other. |
| Team cards for AI findings | `narrative_reviewer/ui.py` `_render_team_cards` | Numbered, red/green screenshots from the citations, Arabic note, story. Advice only: never changes the score. |
| Feedback | `feedback.py`, `accounts.py`, table `review_feedback` (supabase/migrations/202612200001_review_feedback.sql) | Correct / False alarm on every rule and AI card; "add a mistake it missed" box per report. Built by the second session. |
| Learning | `accounts.approved_examples` -> `narrative_reviewer/client.py` | An admin writes a short lesson from a feedback note and approves it; up to 20 approved lessons, newest first, go into Gemini's instructions. |
| Fewer tokens on the free tier | `GEMINI_REVIEW_SCANS` (auto/yes/no) | auto = scans are not sent to Gemini a second time unless GEMINI_BILLING_TIER=paid; the officer read uses the facts already read. Shorter English fields in AI findings. |

## One upload box, read only by Gemini (approved by Hassan, 21 December 2026)

- Schengen reviews have one upload box (`unsorted`). USA keeps its boxes: its reading is local and cannot sort scans.
- Gemini says what each file is and reads it. Nothing is read locally: no local extraction, OCR or price reading.
- Code still compares Gemini's readings (names, dates, validity) and checks quotes against the printed text:
  exact, the same every time, and it uses no Gemini requests.
- Files are regrouped by Gemini's type (a file holding several documents goes under its first one;
  a file with nothing read is a supporting paper), so the checklist, missing documents and the officer read
  work as before.
- If Gemini does not read the file (daily limit, timeout, not configured), there is no review and no half report:
  staff see why and try again.

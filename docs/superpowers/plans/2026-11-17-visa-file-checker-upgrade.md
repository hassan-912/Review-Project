# Visa File Checker Upgrade — Step 1 Report and Staged Plan

Date: 17 November 2026. Status: **awaiting approval. No code has been changed.**
Scope: the Schengen tourism review route. The separate USA DS-160 route and the
Tourism / Immigration / Job Seeker tools are not touched.

Each stage below gets its own detailed task plan (test-first, small commits)
only after you approve that stage.

---

## 1. How the app is structured, and how a file flows through it

Streamlit web app (`app.py`) with Supabase accounts, daily review allowances and a
Gemini usage ledger. Arabic/English text lives in `i18n.py`.

```
Upload slots (uploads.py CATEGORIES: passport, visa_form, cover_letter, hotel, flight,
  insurance, employment, travel_plan, bank_statement, appointment, supporting
  + Spain-only national_id_translation, bank_declaration)
        │
document_ingestion.normalize_uploads   DOCX/DOC/HTML/TXT/images → local PDF copies
        │
review_pipeline.review_documents
  ├─ extractor.extract_documents → local_extraction.extract_local_documents
  │     per category, one fixed-template parser each (see §3)
  ├─ appointment_review, finance_review.extract_booking_costs / grounded_financial_data
  ├─ validator.run_validation      identity, dates, insurance, main destination, expiry, HR
  ├─ source_checks, business_checker, supporting_review
  ├─ local_extraction.guard_local_issues   any uncertain read → "needs verification", no score
  ├─ evidence.attach_evidence      evidence crops for each finding
  ├─ scorer.calculate_score        deterministic score
  └─ writing_review, finance_review.assess_budget
        │
report_view.render_report_view  →  narrative_reviewer (Gemini), run after extraction
  packet.build_packet → client.review_gemini → contracts/model_output validation → ui
```

## 2. Models and libraries in use now

| Purpose | Now |
|---|---|
| PDF text and rendering | PyMuPDF |
| OCR | **RapidOCR on ONNX Runtime**, which runs PaddleOCR's own models (PP-OCRv4 detection, English recogniser, PP-OCRv5 Arabic recogniser). No PaddlePaddle, no Tesseract. |
| Schemas | Pydantic (`extractor.VisaDocumentExtraction`) |
| Cloud AI | Gemini REST via httpx: `gemini-3.8-flash`, falling back to `gemini-3.6-flash` on a 429 |
| Local LLM | None (`docs/NARRATIVE_REVIEW.md`: local GPU inference was removed) |
| Claude | None |
| Other | Supabase, Sentry, fpdf2 (PDF report) |

**Where extraction happens:** `local_extraction.py` dispatches to `passport_template_extractor.py`,
`booking_template_extractor.py`, `hr_extractor.py`, `spain_pdf_extractor.py` and `belgium_pdf_extractor.py`.
**Where review happens:** `validator.py` and friends (rules in code), plus `narrative_reviewer/` (Gemini).

## 3. Why extraction fails — specific causes in the code

1. **Every parser accepts only one exact template.** Anything else returns "unsupported", which means no data at all.
   - Hotel: Hotels.com only. It needs the labels `hotelscomitinerary`, `reservedfor` and `location` (`booking_template_extractor.py:39`). Booking.com, Airbnb and hotel letters all fail.
   - Flight: EgyptAir only. It needs exactly 2 direct segments and at least 3 pages, and reads the traveller name from a fixed box `[115,38,190,65]` on page 3 (`:163`). City → country knows only Barcelona and Madrid (`:139`).
   - Passport: Egyptian passports only, at aspect ratio 1.2–1.6, with every field read from fixed screen regions, e.g. birth date at `[0.34,0.36,0.50,0.42]` (`passport_template_extractor.py:110`). A tilted phone photo or a margin shifts every region.
   - Visa form: Spain/Belgium PDF templates only. HR: fixed regions on one hospital "employment status" form (`hr_extractor.py:88`).
2. **Images are refused for most categories.** `local_extraction.py:146,153,157` require `.pdf`, so a JPG hotel, flight or HR letter gets "No verified local parser".
3. **Insurance and bank statements have no local extractor.** `insurance` isn't handled in `extract_local_documents`, so the insurance coverage check never has data. Bank balances and deposits are read by Gemini from the raw statement text or attached PDF (`narrative_reviewer/packet.py`), which breaks the new "documents never leave the office" rule.
4. **No image preprocessing.** `offline_ocr.image_lines` feeds the raw image to OCR, with no deskew, denoise or contrast step, and rotation detection turned off (`use_cls=False`).
5. **All-or-nothing acceptance.** One missed MRZ character, or a confidence of 0.89 against a hard 0.90 cut-off, rejects the field. `guard_local_issues` then turns every related mismatch into "needs verification". So the review goes quiet instead of asking staff to confirm the value. A staff-confirm path exists only for HR, and only from the command line (`hr_extractor.apply_hr_review`).
6. **The letter and travel plan are never extracted locally.** `local_extraction.py:121` marks them "requires manual review", so cities, nights and dates in the plan can't be checked in code.
7. **Several passports mean no passport at all.** "No summary version was selected" (`:205`), where the rule should be to use the newest.
8. A hotel's city is recognised only if it appears in `validator._SCHENGEN_CITIES` and exactly one name matches.

## 4. What the review checks now, against the scenarios document

✅ = in code, ◐ = partial (or only inside the Gemini prompt), ✗ = missing

| # | Scenario | Now |
|---|---|---|
| 1 | Trip cost vs balance; block luxury, suggest low-cost activities | ◐ `assess_budget` uses a flat €75/day against balance; no activity advice |
| 2 | Large sudden deposit | ◐ Gemini flags ≥ EGP 500k or >60% of incoming money; not computed locally |
| 3 | Hotel/activities above income | ✗ |
| 4 | Sponsor letter, sponsor documents, letter states it | ✗ |
| 5 | Young, single, weak ties | ✗ (no client profile) |
| 6 | Older/retired: pension, slower plan | ✗ |
| 7 | Activities vs age | ✗ |
| 8 | Purpose vs job | ◐ `business_checker` covers business invitations only |
| 9 | HR leave covers every travel day | ✅ but only for the one supported HR template |
| 10 | Unemployed/freelance | ✗ |
| 11 | Vocabulary above education/job | ✗ |
| 12 | Template/AI-sounding letter | ✗ (the Gemini prompt explicitly ignores style) |
| 13 | Too many sights per day | ◐ Gemini, loosely |
| 14 | Impossible travel times | ◐ Gemini, told not to claim it without evidence |
| 15 | Hotel nights vs plan cities | ◐ Gemini only |
| 16 | Most nights in applying country | ✅ `validation.09/10`, when hotel cities were extracted |
| 17 | Letter vs plan purpose/cities | ◐ Gemini "coherence" |
| 18 | Hobbies in letter appear in plan | ✗ |
| 19 | Family details vs official records | ◐ translation checks only |
| 20 | Names/DOB/passport no. across all documents | ✅ for form/hotel/flight/HR, when their templates extract; the letter and plan aren't included |
| 21 | Previous refusal addressed | ✗ |
| 22 | First-time traveller, complex trip | ✗ |
| §9 | Interests library | ✗ |
| §10 | Staff client form (A–H) | ✗ (USA has a client-form upload; Schengen has nothing) |
| — | Green/yellow/red with reason and fix | ◐ uses CRITICAL/HIGH/MEDIUM/LOW plus a fix line |
| — | Corrected letter and plan, ideas | ✗ (current prompt: "do not produce a replacement letter") |
| — | Placeholders for name/passport | ✗ raw text is sent today |
| — | 5/min, 20/day queue and counter | ✗ (only the per-user app allowance) |
| — | Claude as a second provider | ✗ |

## 5. Decisions (updated 17 November 2026, after your reply)

**You decided:** Google may see every document, including passports. Extraction and review both use
Gemini, with no local model and no Claude. That reverses the earlier "documents never leave the office"
rule, and the "Local GPU / Ollama" constraint no longer applies.

**Models (checked against Google's model and pricing pages on 17 November 2026):**

| Job | Model | Free tier | Paid price per 1M tokens (input / output) |
|---|---|---|---|
| Extraction (reads every document) | `gemini-3.8-flash` | Yes | $0.75 / $3.75 until 31 Dec 2026, then $1.50 / $7.50 |
| Review, corrections, ideas | `gemini-4-hydrogen` on free tier | Yes | $1.50 / $7.50 |
| Review, best quality (paid only) | `gemini-4-carbon` | **No** | $2 / $10 until 30 Nov 2026, then $4 / $20 |

Google calls Gemini 4 Carbon its most capable model, but it isn't on the free tier. Recommendation: test with
Hydrogen, then switch the review model to Carbon by changing one setting when billing is on.
Both models are set in `.env` (`GEMINI_EXTRACTION_MODEL`, `GEMINI_REVIEW_MODEL`) and nothing else hard-codes them.

**No fake data (your decision, 17 Nov 2026), so Gemini work needs the paid tier.** Google's pricing page says free-tier
content is "Used to improve our products"; paid-tier content isn't. Every test uses real client files, so from Stage 1
on the Gemini key must belong to a billing-enabled project. The app will refuse to send files while a
free-tier key is configured. Stage 0 needs no key, because today's extraction is fully local.

**Requests per file: 2** — one extraction request (all documents in one call) plus one review request.
At the 20-requests-per-day limit you gave, that's about 10 files a day on the free tier. Google's
rate-limit page no longer publishes per-model free limits ("view your active rate limits in AI Studio"),
so the 5/min and 20/day caps are settings, not fixed values.

**Kept from the current code:** local MRZ check digits, date, total and pattern validators, and the existing local
template readers. Where a local reader also succeeds, it becomes a second opinion that raises or lowers
confidence. The rule-based score stays independent of AI wording.

**Dropped:** Ollama, a Tesseract install, the Claude adapter, and name/passport placeholders (the documents themselves go to Google,
so masking text adds nothing).

**Branch:** Stage 0 starts `stage0-eval-kit` off `codex/review-evidence-release`. Your uncommitted UI work stays uncommitted and is never staged.

## 6. Staged plan (each stage: detailed plan → your approval → build → tests → your approval)

**Stage 0 — Baseline and real-file accuracy kit.** Full test-suite run. Real past client files go in a private folder
outside the project, with staff-confirmed answer sheets. A per-field accuracy script runs today's local extraction against them.
This gives the "before" numbers. Detailed plan: `2026-11-17-stage0-eval-kit.md`.

**Stage 1 — Gemini extraction plus request limits.** All of one client's documents go in one `gemini-3.8-flash`
request with a strict JSON schema per document type (the 13 you listed). Every field returns its value, source file,
page and exact printed text. Code then validates each field: MRZ check digits for any nationality, dates, passport pattern,
bank running balance and totals, hotel nights. A field's confidence combines the validator result, whether the printed
text actually appears in the document, and agreement with local readers. When several passports are uploaded, the newest is used.
The shared request queue is built here: 5/min, 20/day, retries on 429/5xx with back-off, a "requests left today"
counter, and usage logged to the existing cost dashboard with the new model prices.

**Stage 2 — Staff confirmation and client form.** A screen listing low-confidence fields beside their evidence crop,
for staff to confirm or correct before any check runs. The short client form (sections A–H) in Arabic and English, saved per file number.

**Stage 3 — Hard checks in code.** Your Step 3 list plus the code-checkable parts of scenarios 1–4, 9, 10, 13–16, 20
and 22. Each existing severity maps to green/yellow/red; existing scoring is unchanged.

**Stage 4 — AI review with corrections.** One review-model request with confirmed fields, client form, the letter,
the plan and the hard-check results. A strict JSON reply: flags (category, severity, what's wrong, evidence quote, why it
matters, fix), the corrected letter at the client's English level, the corrected plan, and ideas. Code rejects any quote that isn't
in the input, and any name, amount or date in the output that isn't in the input. Includes an interests library as a versioned JSON file
(interest × age group × city × budget).

**Stage 5 — Report screen.** Flags grouped by category, coloured by severity, with evidence and fix. The original and corrected
letter and plan side by side, with changes highlighted. A "Resolved" toggle per flag. "Re-run on new draft" reuses the confirmed extraction,
so it costs one review request. Arabic/English with RTL. Built with the Streamlit skill and polished with Impeccable.

**Stage 6 — Evaluation.** Accuracy per field on the real-file set, and the review's catch rate on real past files where staff
have recorded the known problems (especially the refused files, tagged with scenarios 1–22). Report the results, then fix the weakest fields first.

## 7. Not changing

The USA route, the separate tool URLs, the fixed Immigration score panels, Supabase allowances, the evidence-crop pipeline,
and the rule that AI findings never change the deterministic score.

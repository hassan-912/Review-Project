# MG file review (claude.ai artifact): architecture

Approved by Hassan on 2026-12-19. Source code: `artifact/` in this repository.

**Goal:** Upload a client's file, choose destination and purpose, get a bilingual (English/Arabic) list of problems, each tied to a document and a quote.

**Users:** Hassan and a few friends. Each person's reviews use their own Claude plan limit.

**Scope now:** Schengen (Spain, France, Germany, Netherlands, Greece, Italy), USA (B1/B2), UK (Standard Visitor), Canada (visitor visa). Tourism and business. Family visit comes later.

| Part | Choice | Why | Not chosen |
|---|---|---|---|
| Host | Private claude.ai artifact | No extra cost; uses the viewer's Claude plan | Adding UK/Canada to the Review app (better long term, costs Gemini money) |
| AI | `sample` capability (Claude) | Built in, reads images | Gemini/OpenAI: an artifact can only call Claude |
| PDFs | pdf.js 3.11.174 in the browser | Digital PDF text is exact, so quotes can be confirmed by code | Sending every page as an image (downsized to ~1.2 MP) |
| Exact checks | `rules.js`, plain JavaScript, tested with Node | Dates, names, validity, nights never need AI | Asking Claude to compare dates |
| Requirements | `checklists.js`, each item with source link, date checked and confirmed/not confirmed | Rules from official pages, not memory | Live web search during review |
| Storage | Files never stored. The shared dashboard stores only destination, purpose, date and mistake codes | Client data never leaves the tab except to Claude | Saving reviews |

## Flow
1. Choose destination, purpose, applicant type, first Schengen visa yes/no.
2. Drop files. pdf.js extracts text; pages with little text become JPEG images.
3. Read step (`sample.json`, default tier): facts per document with quote and page. Quotes from digital text are checked by code; facts read from images are marked "read from image".
4. Rule step (`rules.js`): exact cross-document checks.
5. Judgment step (`sample.json`, complex tier): checklist gaps, story, cover letter, translations. Findings use a fixed list of mistake codes.
6. Report in English and Arabic; Copy as Markdown. Mistake codes saved to the shared dashboard.

## Risks
1. Missed errors or false alarms: test on 10–20 anonymised past files with known answers before relying on it.
2. Privacy: images and text go to Anthropic on the viewer's account. Check the plan's data setting first.
3. Rules change: each checklist item shows its source and date; France, Netherlands, Greece, Italy extras, USA and Canada were **not confirmed** on 2026-12-19 because the official sites blocked automated reading.

## Not building now
Case history, saved files, score out of 100, team accounts, family visit purpose.

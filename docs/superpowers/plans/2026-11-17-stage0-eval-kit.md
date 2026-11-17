# Stage 0 — Baseline and Real-File Accuracy Kit Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (native, chosen 17 Nov 2026). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Measure today's extraction field by field on **real past client files**, with correct values confirmed by staff. The same kit then measures the Gemini extraction in Stage 1.

**Architecture:** Staff place each past client file in its own case folder **outside the project**. `prepare` runs today's local extraction (no network) and writes an answer sheet (CSV, opens in Excel, Arabic-safe) for each case, with the tool's reading in one column and an empty "correct value" column for staff to fill. `score` compares any extractor's output with the confirmed sheets and writes reports to the same private folder.

**Tech Stack:** Python 3.12, PyMuPDF, existing `local_extraction`, csv (UTF-8 with BOM for Excel), pytest.

**Spec:** `docs/superpowers/plans/2026-11-17-visa-file-checker-upgrade.md`, Stage 0 and Step 7.

## Global Constraints

- **No fake data in the evaluation set.** Only real past files, with staff-confirmed values. Unit tests still pass tiny hand-written values (e.g. `'A12345678'`) to functions. That's code testing, not a dataset, and no document is generated.
- Real files, answer sheets and reports live under the private folder `MG_EVAL_ROOT` (default `C:\Users\Menna\Documents\MG-eval-cases`). It's outside the git repository, and nothing under it is ever copied into the project.
- The scoring run makes no network calls. Today's extraction is fully local, so nothing leaves this computer in Stage 0.
- Committed files contain code and aggregate numbers only. No names, ID numbers, amounts or filenames from client files.
- Case IDs are the office file number, never the client's name.
- Existing behaviour is unchanged. Uncommitted UI work (`app.py`, `i18n.py`, `report_view.py`, `theme.py`, `usa_ui.py`, `.impeccable/`, `AGENTS.md`, `tests/test_report_navigation.py`) is never staged.

## Case folder layout (filled by staff)

```
MG-eval-cases/
  2024-0153/                 ← office file number
    outcome.txt              ← "approved" or "refused" (optional, one word)
    passport/   visa_form/   hotel/   flight/   insurance/   employment/
    bank_statement/   cover_letter/   travel_plan/   appointment/   supporting/
  _reports/                  ← written by the tool
```

Folder names are the app's existing upload slots (`uploads.CATEGORIES`). Empty folders can be left out.

## Review Focus

1. **Excel and Arabic.** A sheet saved by Excel (UTF-8 with BOM, possibly `;` as separator, Arabic text) must read back with the same values. Covered in Task 3.
2. **Ambiguous dates typed by staff** (`03/04/2024`). These are read as day/month only, never month/day. Covered in Task 2.
3. **A field that's genuinely absent from the document** (e.g. no national ID printed on an old passport). Staff type `ABSENT`. That field is then scored as correct when the tool returns nothing, and wrong when it returns something. Covered in Tasks 2 and 3.
4. **Unfilled rows.** A blank "correct value" means not checked yet. It's excluded from scoring and counted as "unchecked", never treated as absent. Covered in Task 3.
5. **Two files in one slot** (old and new passport). Each file is scored separately under its own filename. Covered in Task 4.

---

### Task 0: Branch and baseline test run

**Files:** Create `docs/evaluation/2026-11-17-baseline.md`

- [ ] **Step 1:** `git switch -c stage0-eval-kit` → `Switched to a new branch 'stage0-eval-kit'`
- [ ] **Step 2:** `.venv/Scripts/python.exe -m pytest tests -q -p no:cacheprovider` (no `-x`). Re-run each failure alone to tell slowness from breakage.
- [ ] **Step 3:** Record the date, commit, counts and failing tests in the baseline doc, with an empty "Extraction accuracy (before)" section.
- [ ] **Step 4:** Commit: `git add docs/evaluation/2026-11-17-baseline.md docs/superpowers/plans` → `docs: record Stage 0 test baseline and plans`

### Task 1: Field schema per document type

**Files:** Create `truth_schema.py`; Test `tests/test_truth_schema.py`

**Interfaces — Produces:**
- `DOC_TYPES: tuple[str, ...]` = `('passport','national_id','application_form','hotel_booking','flight_booking','insurance','bank_statement','hr_letter','commercial_register','sponsor_letter','family_record','old_visa','refusal_letter','motivation_letter','travel_plan')`
- `FIELDS: dict[str, dict[str, str]]` maps doc type → {field name → kind}, where kind ∈ `date, name, id, money, int, text`:
  - passport: surname name, given_names name, passport_number id, nationality text, sex text, date_of_birth date, place_of_birth text, issue_date date, expiry_date date, national_id_number id
  - national_id: full_name_ar name, national_id_number id, date_of_birth date, expiry_date date
  - application_form: surname, given_names, date_of_birth, place_of_birth, passport_number, passport_issue date, passport_expiry date, destination_country text, intended_arrival date, intended_departure date, occupation text, employer text
  - hotel_booking: guest_name, hotel_name text, city text, check_in date, check_out date, nights int, total_price money, currency text, booking_reference id
  - flight_booking: passenger_name, booking_reference id, outbound_date date, outbound_from text, outbound_to text, outbound_departure_time text, outbound_arrival_time text, return_date date, return_from text, return_to text, return_departure_time text
  - insurance: insured_name, passport_number, policy_number id, valid_from date, valid_until date, coverage_amount money, currency text
  - bank_statement: holder_name, account_number id, currency text, period_start date, period_end date, opening_balance money, closing_balance money, total_credits money, total_debits money, largest_credit_date date, largest_credit_amount money
  - hr_letter: employee_name, employer_name text, job_title text, hire_date date, monthly_salary money, salary_currency text, leave_start date, leave_end date
  - commercial_register: company_name text, owner_name name, registration_number id, activity text, issue_date date, expiry_date date
  - sponsor_letter: sponsor_name name, relationship text, applicant_name name, sponsor_id_number id
  - family_record: holder_name name, spouse_name name, children_count int, marriage_date date
  - old_visa: holder_name, passport_number, country text, visa_number id, valid_from date, valid_until date
  - refusal_letter: applicant_name, country text, refusal_date date, reasons text
  - motivation_letter: applicant_name, destination_country text, arrival date, departure date, purpose text
  - travel_plan: arrival date, departure date, cities text (staff type them `;`-separated, in order)
- `SLOT_DOC_TYPES: dict[str, tuple[str, ...]]` maps upload slot → likely doc types (first = default guess). E.g. `'passport': ('passport','old_visa')`, `'supporting': ('national_id','commercial_register','sponsor_letter','family_record','old_visa','refusal_letter','bank_statement')`.

- [ ] **Step 1: Failing tests**

```python
from truth_schema import DOC_TYPES, FIELDS, SLOT_DOC_TYPES
from uploads import CATEGORIES

def test_every_doc_type_has_fields_of_known_kinds():
    assert set(FIELDS) == set(DOC_TYPES)
    kinds = {k for fields in FIELDS.values() for k in fields.values()}
    assert kinds <= {'date', 'name', 'id', 'money', 'int', 'text'}

def test_every_upload_slot_maps_to_known_doc_types():
    assert set(SLOT_DOC_TYPES) == set(CATEGORIES)
    assert all(t in DOC_TYPES for ts in SLOT_DOC_TYPES.values() for t in ts)
```

- [ ] **Step 2:** run → FAIL (module missing). **Step 3:** implement. **Step 4:** run → `2 passed`.
- [ ] **Step 5:** Commit: `git add truth_schema.py tests/test_truth_schema.py` → `test: add canonical extraction fields per document type`

### Task 2: Field-accuracy scorer

**Files:** Create `extraction_eval.py`; Test `tests/test_extraction_eval.py`

**Interfaces:**
- Consumes: `FIELDS`.
- Produces:
  - Truth format: `{"case_id": str, "outcome": str | None, "documents": [{"file": str, "category": str, "doc_type": str, "fields": {name: str}}]}`, where a value of `"ABSENT"` means not printed on the document.
  - Prediction format: `{file: {"doc_type": str | None, "fields": {name: value}}}`. Fields not returned are left out.
  - `normalize(kind: str, value) -> str | None`
  - `@dataclass FieldResult(case_id, file, doc_type, field, outcome: Literal['correct','wrong','missing'], expected: str, found: str | None)`
  - `score_case(truth: dict, predicted: dict) -> list[FieldResult]`
  - `summarize(results) -> dict`. Returns `{"overall": {correct, wrong, missing, accuracy}, "by_doc_type": {...}, "by_field": {"passport.passport_number": {...}}}`
  - `write_report(summary, results, out_dir: Path, *, include_values: bool) -> None`. Writes `summary.json` and `report.md` (weakest 15 fields first). `results.csv` (expected/found values) is written only when `include_values=True`, which is used for the private folder.

- [ ] **Step 1: Failing tests**

```python
from extraction_eval import normalize, score_case, summarize

def test_dates_accept_common_formats_day_first_only():
    assert normalize('date','21/11/2026') == normalize('date','2026-11-21') == normalize('date','21 Nov 2026') == '2026-11-21'
    assert normalize('date','٢١/١١/٢٠٢٦') == '2026-11-21'
    assert normalize('date','03/04/2024') == '2024-04-03'
    assert normalize('date','11/21/2026') is None

def test_money_ids_names():
    assert normalize('money','١٢٬٥٠٠٫٠٠') == normalize('money','12,500.00') == normalize('money',12500) == '12500.00'
    assert normalize('id',' a 123 456 78 ') == 'A12345678'
    assert normalize('name','Ahmed  MOHAMED-Ali') == normalize('name','ahmed mohamed ali')

def case(fields, doc_type='passport', file='p.pdf'):
    return {'case_id':'c1','documents':[{'file':file,'category':'passport','doc_type':doc_type,'fields':fields}]}

def test_correct_wrong_missing():
    t = case({'passport_number':'A12345678','date_of_birth':'1990-11-21','surname':'HASSAN'})
    p = {'p.pdf':{'fields':{'passport_number':'a12345678','date_of_birth':'1990-11-12'}}}
    assert {r.field:r.outcome for r in score_case(t,p)} == {'passport_number':'correct','date_of_birth':'wrong','surname':'missing'}

def test_absent_marker():
    t = case({'national_id_number':'ABSENT'})
    assert score_case(t,{'p.pdf':{'fields':{}}})[0].outcome == 'correct'
    assert score_case(t,{'p.pdf':{'fields':{'national_id_number':'2900'}}})[0].outcome == 'wrong'

def test_unknown_files_and_extra_fields_ignored_and_summary():
    t = case({'surname':'HASSAN','given_names':'ALI'})
    p = {'p.pdf':{'fields':{'surname':'Hassan','invented':'x'}},'other.pdf':{'fields':{'a':1}}}
    s = summarize(score_case(t,p))
    assert s['by_field']['passport.surname']['accuracy'] == 1.0
    assert s['overall']['accuracy'] == 0.5
```

- [ ] **Step 2:** run → FAIL. **Step 3:** implement (Arabic-Indic and Persian digits → ASCII; `٬`/`,` thousands, `٫`/`.` decimals; month names in English). **Step 4:** run → `5 passed`.
- [ ] **Step 5:** Commit: `git add extraction_eval.py tests/test_extraction_eval.py` → `test: add per-field extraction accuracy scorer`

### Task 3: Case folders and answer sheets

**Files:** Create `eval_cases.py`; Test `tests/test_eval_cases.py`

**Interfaces:**
- Consumes: `FIELDS`, `SLOT_DOC_TYPES`, `uploads.CATEGORIES`, the truth format.
- Produces:
  - `eval_root() -> Path`. Reads `MG_EVAL_ROOT`, otherwise `Path.home()/'Documents'/'MG-eval-cases'`. Raises `ValueError` if the path is inside the project folder.
  - `@dataclass CaseFile(path: Path, category: str)`; `@dataclass Case(case_id: str, outcome: str | None, files: list[CaseFile])`
  - `list_cases(root: Path) -> list[Case]`. Skips `_reports` and names starting with `.`; ignores unknown slot folders (with a warning list).
  - `SHEET = 'answers.csv'`; columns `file, category, doc_type, field, tool_read, correct_value, notes`
  - `write_sheet(case: Case, predicted: dict, path: Path) -> None`. Writes one row per field of the guessed doc type per file. Never overwrites an existing sheet with filled `correct_value`s; raises `FileExistsError`.
  - `read_sheet(case: Case, path: Path) -> tuple[dict, int]`. Returns (truth dict, number of unchecked rows). Accepts `,` or `;` separators and a BOM. If staff change `doc_type` on a file's rows, that type's fields are used. An unknown doc type or field name raises `ValueError` naming the row.

- [ ] **Step 1: Failing tests** (all on `tmp_path`, with empty placeholder bytes as files; no document content is needed)

```python
from eval_cases import list_cases, write_sheet, read_sheet, eval_root

def make_case(root):
    (root/'2024-0001'/'passport').mkdir(parents=True)
    (root/'2024-0001'/'passport'/'p.jpg').write_bytes(b'x')
    (root/'2024-0001'/'outcome.txt').write_text('refused\n')
    (root/'_reports').mkdir()
    return list_cases(root)

def test_list_cases(tmp_path):
    [c] = make_case(tmp_path)
    assert (c.case_id, c.outcome, [f.category for f in c.files]) == ('2024-0001','refused',['passport'])

def test_sheet_round_trip_with_excel_semicolons_and_arabic(tmp_path):
    [c] = make_case(tmp_path); path = tmp_path/'answers.csv'
    write_sheet(c, {'p.jpg':{'fields':{'surname':'HASSAN'}}}, path)
    text = path.read_text('utf-8-sig').replace(',', ';')
    text = text.replace('surname;HASSAN;', 'surname;HASSAN;HASSAN').replace('given_names;;', 'given_names;;علي')
    path.write_text(text, 'utf-8-sig')
    truth, unchecked = read_sheet(c, path)
    assert truth['documents'][0]['fields'] == {'surname':'HASSAN','given_names':'علي'}
    assert unchecked == len(FIELDS['passport']) - 2

def test_filled_sheet_is_never_overwritten(tmp_path):
    ...  # write, fill one correct_value, write again → FileExistsError

def test_eval_root_refuses_a_folder_inside_the_project(monkeypatch):
    monkeypatch.setenv('MG_EVAL_ROOT', str(Path(__file__).parent))
    with pytest.raises(ValueError): eval_root()
```

  (The third test is written out in full during implementation: write → set one `correct_value` → `pytest.raises(FileExistsError)` on the second write.)
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** run → `4 passed`.
- [ ] **Step 5:** Commit: `git add eval_cases.py tests/test_eval_cases.py` → `test: add private case folders and staff answer sheets`

### Task 4: Adapter for today's extraction

**Files:** Create `eval_adapters/__init__.py`, `eval_adapters/current_pipeline.py`; Test `tests/test_eval_current_adapter.py`

**Interfaces:**
- Consumes: `Case`, `document_ingestion.normalize_uploads`, `local_extraction.extract_local_documents`, and its `data.local_results` (`source_file`, `category`, `template_id`, `fields`/`values`, `status`), `data.hotel`, `data.local_hr`.
- Produces:
  - `predict(case: Case) -> dict` in the prediction format. Only values with status `extracted`/`confirmed` are kept, because "needs verification" is silent in today's review. Converted Word/HTML files map back to their original filename.
  - `KEY_MAP: dict[str, dict[str, str]]` maps template id → {template key → canonical field}, for `egypt_passport.v1`, `hotels_com.v1`, `egyptair.v1`, `local_hr`, the Spain/Belgium form templates and `national_id_translation`. The hotel `city` comes from the resolved `HotelInfo.city`.

- [ ] **Step 1: Failing tests** (with `extract_local_documents` monkeypatched to return a hand-built `VisaDocumentExtraction`, so no document is needed)

```python
def test_maps_extracted_values_and_drops_unverified(monkeypatch, tmp_path):
    # local_results: hotels_com.v1 record for 'h.pdf' with check_in_date extracted and
    # reserved_for needs_verification → predict()['h.pdf']['fields'] == {'check_in': '2026-11-21', ...}
    # and 'guest_name' not in fields
    ...

def test_two_passports_are_scored_separately(monkeypatch, tmp_path):
    # two egypt_passport.v1 records → two keys in predict() with their own passport_number
    ...

def test_no_network(monkeypatch, tmp_path):
    # httpx.Client.send patched to raise → predict() still returns a dict
    ...
```

  (Each body is written in full during implementation from the comment above it. Record shapes are taken from `local_extraction.py:220-226`.)
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** run → `3 passed`.
- [ ] **Step 5:** Commit: `git add eval_adapters tests/test_eval_current_adapter.py` → `test: map today's local extraction to canonical fields`

### Task 5: `prepare` / `score` command

**Files:** Create `scripts/run_extraction_eval.py`; Test `tests/test_run_extraction_eval.py`

**Interfaces:**
- Consumes: `eval_root`, `list_cases`, `write_sheet`, `read_sheet`, `predict`, `score_case`, `summarize`, `write_report`.
- Produces:
  - `main(argv) -> int`
  - `prepare [--root PATH]`: writes `<case>/answers.csv` for every case without a filled sheet, and prints how many were written.
  - `score [--root PATH] --adapter current --label 2026-11-17-current`: writes `<root>/_reports/<label>/` with values included, and prints the overall accuracy, unchecked count and the 5 weakest fields. `--summary-out docs/evaluation/<label>.json` writes the aggregate-only summary (no values or filenames) for committing.

- [ ] **Step 1: Failing test:** `score` on `tmp_path` with one case, a filled sheet and `predict` monkeypatched writes `_reports/label/summary.json`. The aggregate-only JSON contains no `file` key and no field values.
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** run → `1 passed`.
- [ ] **Step 5:** Run the full suite; expect Task 0's result plus the new tests passing.
- [ ] **Step 6:** Commit: `git add scripts/run_extraction_eval.py tests/test_run_extraction_eval.py` → `feat: add prepare/score commands for real-file extraction accuracy`

### After the code (needs staff)

1. Staff copy past files into `MG-eval-cases/<file number>/<slot>/`. A good mix is 15–20 files: approved and refused, scans and clean PDFs, Arabic and English HR letters.
2. `python scripts/run_extraction_eval.py prepare`, then staff fill `correct_value` in each `answers.csv` (Excel is fine).
3. `python scripts/run_extraction_eval.py score --adapter current --label 2026-11-17-current --summary-out docs/evaluation/2026-11-17-current.json`
4. Add the aggregate numbers to `docs/evaluation/2026-11-17-baseline.md` and commit. That completes Stage 0.

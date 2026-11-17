# Adding real past files for the accuracy test

Everything below stays on this computer, in `C:\Users\Menna\Documents\MG-eval-cases`, which is outside the project.
Nothing is uploaded, and no client data is committed.

## 1. Copy files in

Make one folder per client file, named by **office file number** (never the client's name). Inside it, make
one folder per upload slot and copy that slot's documents in:

```
MG-eval-cases\
  2024-0153\
    outcome.txt          approved  or  refused   (optional)
    country.txt          e.g. Spain  (optional; needed for Belgium portal forms)
    passport\  visa_form\  hotel\  flight\  insurance\  employment\
    bank_statement\  cover_letter\  travel_plan\  appointment\  supporting\
```

Aim for 15–20 files: approved and refused, phone scans and clean PDFs, Arabic and English HR letters.
If two files in one client folder have the same name, rename one.

## 2. Make the answer sheets

```
.venv\Scripts\python.exe scripts\run_extraction_eval.py prepare
```

Each client folder now has `answers.csv`. Open it in Excel. Each row is one field of one document:

| Column | What to do |
|---|---|
| `tool_read` | What the tool read today. **Don't copy it blindly**; check it against the original document. |
| `correct_value` | Type the value exactly as printed. Dates in any normal format (21/11/2026). If the field isn't printed on the document, type `ABSENT`. |
| `doc_type` | If the guessed type is wrong (e.g. an old visa in the passport folder), change it on one row, save, and run `prepare` again. The rows are rebuilt for the right type. |
| `notes` | Optional. |

Rows you leave blank count as "not checked yet" and aren't scored.

## 3. Score

```
.venv\Scripts\python.exe scripts\run_extraction_eval.py score --label 2026-11-17-current --summary-out docs\evaluation\2026-11-17-current.json
```

The full report, with values, is saved in `MG-eval-cases\_reports\`. The file in `docs\evaluation\` has totals only, so it's safe to commit.

---

## إضافة ملفات حقيقية سابقة لاختبار الدقة

كل شيء يبقى على هذا الجهاز في المجلد `C:\Users\Menna\Documents\MG-eval-cases` خارج المشروع. لا يُرفع أي ملف، ولا تُحفظ بيانات العملاء في المشروع.

1. أنشئ مجلدًا لكل ملف عميل باسم **رقم الملف في المكتب** (وليس اسم العميل). داخله مجلد لكل خانة رفع (passport، hotel، bank_statement …)، وانسخ المستندات إليه. يمكن إضافة `outcome.txt` يحتوي على approved أو refused.
2. شغّل أمر `prepare`، ثم افتح `answers.csv` في Excel. اكتب في عمود `correct_value` القيمة كما هي مطبوعة في المستند الأصلي. لا تنسخ قراءة الأداة دون مراجعتها. إذا لم يكن الحقل مطبوعًا في المستند فاكتب `ABSENT`.
3. شغّل أمر `score`. التقرير الكامل يُحفظ في `MG-eval-cases\_reports\`.

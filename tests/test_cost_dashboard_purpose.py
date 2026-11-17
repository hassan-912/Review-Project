import cost_dashboard
from gemini_usage import MODELS


def test_files_are_grouped_per_ledger_row_with_purpose():
    rows = [dict(id='e1', review_id='r1', purpose='extraction', username='u', user_id='u', model='gemini-3.8-flash',
                 created_at='2026-11-17T10:00:00Z', files=[dict(filename='p.pdf', output_tokens=1, thinking_tokens=0)]),
            dict(id='e2', review_id='r1', purpose='review', username='u', user_id='u', model='gemini-4-hydrogen',
                 created_at='2026-11-17T10:01:00Z', files=[dict(filename='letter.pdf', output_tokens=1, thinking_tokens=0)])]
    files = cost_dashboard.file_rows(rows)
    assert [(item['event_id'], item['purpose'], item['filename']) for item in files] == [
        ('e1', 'extraction', 'p.pdf'), ('e2', 'review', 'letter.pdf')]


def test_old_rows_without_purpose_count_as_review():
    [item] = cost_dashboard.file_rows([dict(review_id='r', username='', user_id='u', model='gemini-3.8-flash',
                                            created_at='2026-11-17T10:00:00Z', files=[dict(filename='a')])])
    assert item['purpose'] == 'review'


def test_calculator_offers_the_new_models():
    assert {'gemini-3.8-flash', 'gemini-4-hydrogen', 'gemini-4-carbon'} <= set(MODELS)

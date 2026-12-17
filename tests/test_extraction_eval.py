import json

from extraction_eval import normalize, score_case, summarize, write_report


def test_dates_accept_common_formats_day_first_only():
    assert normalize('date', '21/11/2026') == normalize('date', '2026-11-21') == normalize('date', '21 Nov 2026') == '2026-11-21'
    assert normalize('date', '٢١/١١/٢٠٢٦') == '2026-11-21'
    assert normalize('date', '03/04/2024') == '2024-04-03'
    assert normalize('date', '21.11.2026') == '2026-11-21'
    assert normalize('date', '11/21/2026') is None


def test_money_ids_names():
    assert normalize('money', '١٢٬٥٠٠٫٠٠') == normalize('money', '12,500.00') == normalize('money', 12500) == '12500.00'
    assert normalize('money', 'EGP 1,250') == '1250.00'
    assert normalize('id', ' a 123 456 78 ') == 'A12345678'
    assert normalize('name', 'Ahmed  MOHAMED-Ali') == normalize('name', 'ahmed mohamed ali')
    assert normalize('int', '٧') == '7'
    assert normalize('name', 'أحمد عبدالله فاطمة') == normalize('name', 'احمد عبداللّه فاطمه')


def case(fields, doc_type='passport', file='p.pdf'):
    return {'case_id': 'c1', 'documents': [{'file': file, 'category': 'passport', 'doc_type': doc_type, 'fields': fields}]}


def test_correct_wrong_missing():
    truth = case({'passport_number': 'A12345678', 'date_of_birth': '1990-11-21', 'surname': 'HASSAN'})
    predicted = {'p.pdf': {'fields': {'passport_number': 'a12345678', 'date_of_birth': '1990-11-12'}}}
    outcomes = {result.field: result.outcome for result in score_case(truth, predicted)}
    assert outcomes == {'passport_number': 'correct', 'date_of_birth': 'wrong', 'surname': 'missing'}


def test_absent_marker():
    truth = case({'national_id_number': 'ABSENT'})
    assert score_case(truth, {'p.pdf': {'fields': {}}})[0].outcome == 'correct'
    assert score_case(truth, {'p.pdf': {'fields': {'national_id_number': '2900'}}})[0].outcome == 'wrong'


def test_unknown_files_and_extra_fields_ignored_and_summary():
    truth = case({'surname': 'HASSAN', 'given_names': 'ALI'})
    predicted = {'p.pdf': {'fields': {'surname': 'Hassan', 'invented': 'x'}}, 'other.pdf': {'fields': {'a': 1}}}
    summary = summarize(score_case(truth, predicted))
    assert summary['by_field']['passport.surname']['accuracy'] == 1.0
    assert summary['overall']['accuracy'] == 0.5
    assert summary['by_doc_type']['passport']['missing'] == 1


def test_report_without_values_has_no_client_data(tmp_path):
    truth = case({'surname': 'HASSAN'}, file='client-scan.jpg')
    results = score_case(truth, {})
    write_report(summarize(results), results, tmp_path, include_values=False)
    written = ''.join(path.read_text('utf-8') for path in tmp_path.iterdir())
    assert 'HASSAN' not in written and 'client-scan' not in written
    assert not (tmp_path / 'results.csv').exists()
    assert json.loads((tmp_path / 'summary.json').read_text('utf-8'))['overall']['missing'] == 1
    write_report(summarize(results), results, tmp_path / 'private', include_values=True)
    assert 'HASSAN' in (tmp_path / 'private' / 'results.csv').read_text('utf-8-sig')


def test_month_name_first_dates_are_unambiguous():
    from extraction_eval import normalize
    assert normalize('date', 'January 20, 2027') == normalize('date', 'Jan 20 2027') == '2027-01-20'
    assert normalize('date', 'Foo 20, 2027') is None and normalize('date', 'January 32, 2027') is None


def test_a_date_with_its_weekday_is_read_only_when_the_weekday_is_right():
    from extraction_eval import normalize
    for text in ('Wednesday 20 January 2027', 'Wednesday, January 20, 2027', 'Wed, 20 Jan 2027'):
        assert normalize('date', text) == '2027-01-20'
    assert normalize('date', 'Monday 20 January 2027') is None

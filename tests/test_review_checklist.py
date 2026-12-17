"""The downloaded PDF lists what was reviewed, what is missing and what each comparison showed."""

import pymupdf
import pytest

from extractor import VisaDocumentExtraction
from i18n import t
from pdf_report import build_pdf_report
from review_checklist import build_checklist
from scorer import calculate_score
from validator import Severity, ValidationIssue


def field(value, status='extracted'):
    return dict(value=value, status=status, sources=[])


def record(category, kind, name, **fields):
    return dict(category=category, doc_type=kind, source_file=name, fields={key: field(value) for key, value in fields.items()})


def issue(name, **kwargs):
    return ValidationIssue(document_name='Visa Application Form', field_name=name, found_value='A', expected_value='B',
                           severity=Severity.HIGH, recommended_fix='Fix it.', **kwargs)


def result(issues=(), **extra):
    data = VisaDocumentExtraction(extraction_mode='local')
    data.local_results = [
        record('passport', 'passport', 'scan.jpeg', full_name='TEST PERSON', passport_number='A1'),
        record('visa_form', 'application_form', 'form.pdf', full_name='TEST PERSON', passport_number='A1', intended_arrival='2027-01-20'),
        record('flight', 'flight_booking', 'flight.pdf', outbound_date='2027-01-20')]
    files = dict(visa_form=[('form.pdf', b'')], flight=[('flight.pdf', b'')], cover_letter=[('Letter.docx.pdf', b'')],
                 supporting=[('scan.jpeg', b''), ('contract.pdf', b'')])
    letter = dict(doc_type='motivation_letter', filename='Letter.docx.pdf', fields={'arrival': dict(value='2027-01-20', confidence='high')})
    return dict(extraction=data, issues=list(issues), source_files=files, score=calculate_score(list(issues)),
                gemini_extraction=dict(status='completed', documents=[letter], missed=[], essential_files=[]), **extra)


def states(checklist):
    return {row['check']: row['state'] for row in checklist['checks'] if 'check' in row}


def test_documents_are_named_by_what_they_are_and_missing_ones_are_listed():
    checklist = build_checklist(result())
    files = {group['category']: group['files'] for group in checklist['documents']}
    assert files['passport'] == [('scan.jpeg', 'reviewed')]  # uploaded in the supporting box
    assert files['cover_letter'] == [('Letter.docx', 'reviewed')]
    assert files['supporting'] == [('contract.pdf', 'not_read')]
    assert {'hotel', 'insurance', 'bank_statement', 'appointment'} <= set(checklist['missing'])
    assert not {'passport', 'supporting', 'flight'} & set(checklist['missing'])


def test_a_check_is_passed_only_when_two_documents_were_really_compared():
    found = states(build_checklist(result()))
    assert found['names'] == found['passport_number'] == found['trip_dates'] == 'ok'
    assert found['hotel'] == found['insurance'] == found['leave'] == 'not_checked'


@pytest.mark.parametrize('name,check', [('intended_arrival', 'trip_dates'), ('hotel_name', 'hotel'), ('approved_leave_dates', 'leave'),
                                        ('employer_name in cover letter', 'employment'), ('national_id_number', 'national_id'),
                                        ('applicant_name', 'names'), ('passport_expiry', 'passport_dates'),
                                        ('hotel_coverage_gap', 'trip_dates'), ('valid_until vs return_date', 'insurance')])
def test_a_correction_marks_its_own_check(name, check):
    found = states(build_checklist(result([issue(name)])))
    assert found[check] == 'fix' and list(found.values()).count('fix') == 1


def test_a_correction_outside_the_list_still_gets_a_row_and_doubt_is_not_a_pass():
    checklist = build_checklist(result([issue('something_new'), issue('passport_number', affects_score=False)]))
    assert checklist['checks'][-1]['issue'].field_name == 'something_new'
    assert states(checklist)['passport_number'] == 'verify'


def test_usa_checks_use_the_worst_result_and_an_invited_guest_needs_no_hotel():
    documents = [dict(category=key, source_file=key + '.pdf', fields={'full_name': field('X')}) for key in ('ds160', 'passport', 'invitation')]
    checks = [dict(field='surname', status='match'), dict(field='surname', status='mismatch'), dict(field='gender', status='needs_verification')]
    checklist = build_checklist(dict(visa_program='usa', usa_documents=documents, usa_checks=checks))
    assert checklist['missing'] == ['client_form']
    assert [(row['field'], row['state']) for row in checklist['checks']] == [('surname', 'fix'), ('gender', 'verify')]


@pytest.mark.parametrize('lang', ['en', 'ar'])
def test_pdf_prints_the_checklist_and_never_a_clean_result_for_an_incomplete_review(lang):
    value = result()
    def text(checklist):
        raw = build_pdf_report(value['extraction'], [], value['score'], lang=lang, client_name='Synthetic', corrections_only=True, checklist=checklist)
        with pymupdf.open(stream=raw, filetype='pdf') as pdf:
            return ' '.join(''.join(page.get_text() for page in pdf).split()), len(pdf)
    checklist = build_checklist(value)
    whole, _ = text(checklist)
    assert 'contract.pdf' in whole and 'Letter.docx' in whole
    if lang == 'en':
        assert t('pdf_missing', lang) in whole and t('no_confirmed_mismatches', lang)[:20] in whole
        broken, _ = text({**checklist, 'incomplete': True})
        assert 'NOT complete' in broken and t('no_confirmed_mismatches', lang)[:20] not in broken


def test_long_lists_continue_on_new_pages_without_losing_rows():
    value = result([issue('intended_arrival') for _ in range(12)])
    value['source_files']['supporting'] = [(f'paper-{number}-{"x" * 60}.pdf', b'') for number in range(40)]
    raw = build_pdf_report(value['extraction'], value['issues'], value['score'], corrections_only=True, checklist=build_checklist(value))
    with pymupdf.open(stream=raw, filetype='pdf') as pdf:
        whole = ''.join(page.get_text() for page in pdf)
        assert all(f'paper-{number}-' in whole for number in range(40)) and whole.count('Found in the document') == 12
        assert all(word[3] <= page.rect.height for page in pdf for word in page.get_text('words'))

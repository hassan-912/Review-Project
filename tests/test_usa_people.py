"""Mistakes a person found by hand in a USA file. All people here are invented."""
import pymupdf
import pytest

from usa_passport_visual import _printed_name
from usa_people import _egyptian_mobile, invitation_fields, people_checks, upright
from usa_review import _aggregate, compare
from usa_templates import arabic_client_fields, ds_fields


def entry(value): return dict(value=value, status='extracted', sources=[dict(source_file='x', page=1, value=value, text=value)], alternatives=[value])


def document(category, **fields):
    return dict(category=category, source_file=category, sha256=category, limitations=[], fields={k: entry(v) for k, v in fields.items()})


GOOD = dict(full_name='TESTER, SARA SAMIR ADEL', payer_name='TESTER, SAMIR ADEL', payer_relationship='PARENT',
            father_full_name='SAMIR ADEL TESTER', mother_full_name='MONA ALI SAMPLE', relative_name_1='TESTER, OMAR SAMIR ADEL',
            relative_relationship_1='SIBLING', previous_employer_phone_1='+201281234567')
CLIENT = dict(previous_employer_phone='+20 128 123 4567', relative_sibling='عمر سمير عادل')


def wrong(ds=None, client=CLIENT):
    checks = people_checks([document('ds160', **{**GOOD, **(ds or {})}), document('client_form', **client)], _aggregate)
    return {c['field']: c['expected'] for c in checks if c['status'] == 'mismatch'}


def test_a_correct_file_stays_clean():
    assert wrong() == {}


@pytest.mark.parametrize('change,expected', [
    (dict(payer_name='TESTER, SAMER ADEL'), {'payer_name': 'TESTER, SAMIR ADEL'}),
    (dict(relative_name_1='TESTER, SAMIR ADEL'), {'relative_name': 'عمر سمير عادل'}),
    (dict(previous_employer_phone_1='+20128123456'), {'previous_employer_phone': '+20 128 123 4567'}),
    (dict(previous_employer_phone_1='+201281234568'), {'previous_employer_phone': '+20 128 123 4567'})])
def test_each_mistake_is_found_once(change, expected):
    assert wrong(change) == expected


@pytest.mark.parametrize('change', [
    dict(payer_name='TESTER, SAMIR'), dict(payer_name='OTHER, PERSON NAME'), dict(payer_name='TESTER, SAMER ADEL', payer_relationship='FRIEND'),
    dict(relative_name_1='TESTER, SAMIRA ADEL'), dict(previous_employer_phone_1='9515550100'), dict(previous_employer_phone_1='+20223456789')])
def test_unproven_differences_are_not_errors(change):
    assert wrong(change, dict(relative_sibling='عمر سمير عادل')) == {}


def test_short_number_is_wrong_even_without_a_client_form():
    assert 'previous_employer_phone' in wrong(dict(previous_employer_phone_1='+20128123456'), {})
    assert _egyptian_mobile('2012881315') is None  # could be a New Jersey number


def rows(*lines): return [dict(text=text, page=1, box=[0, 0, 1, 1], method='pdf_text') for text in lines]


@pytest.mark.parametrize('lines,status', [
    (['Graduation on 06/23/2027', 'Date of Birth:', '02/04/1992, Passport Number: A12345678'], 'mismatch'),  # reads as 4 February
    (['Graduation on 23/06/2027', 'Date of Birth: 02/04/1992'], 'match'), (['Date of Birth: 02/04/1992'], 'match'),
    (['Date of Birth: 03/04/1992'], 'mismatch')])
def test_invitation_birth_date_is_read_the_way_the_letter_writes_dates(lines, status):
    letter = dict(category='invitation', source_file='letter', sha256='letter', limitations=[], fields=invitation_fields(rows(*lines), 'letter'))
    checks = people_checks([letter, document('passport', date_of_birth='1992-04-02', passport_number='A12345678')], _aggregate)
    assert next(c['status'] for c in checks if c['field'] == 'date_of_birth') == status


def test_unfinished_letter_is_found_and_no_hotel_is_expected_from_an_invited_guest():
    letter = dict(category='invitation', source_file='letter', sha256='letter', limitations=[],
                  fields=invitation_fields(rows('This is to confirm that [Student Name] invites her on [Date].'), 'letter'))
    checks = compare([letter, document('ds160', **GOOD, arrival_date='16 MAY 2027', length_of_stay='15 DAY(S)', us_contact_person='TESTER, SAMIR ADEL', us_contact_relationship='RELATIVE'),
                      document('passport', full_name='SARA SAMIR ADEL TESTER'), document('client_form', **CLIENT)])
    assert [c['found'] for c in checks if c['status'] == 'mismatch'] == ['[Student Name], [Date]']
    assert not any(c['field'] in ('hotel_name', 'hotel_coverage_gap', 'us_contact_hotel') for c in checks)


def test_ds160_answers_belong_to_the_last_person_named():
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 40), 'Online Nonimmigrant Visa Application (DS-160)', fontsize=9)
        for index, (label, value) in enumerate([
                ('Person/Entity Paying for Your Trip:', 'OTHER PERSON'), ('Name of Person Paying for Your Trip:', 'TESTER, SAMER ADEL'),
                ('Telephone Number:', '9515550100'), ('Relationship to You:', 'PARENT'), ('Employer Name (1):', 'EXAMPLE CO'),
                ('Telephone Number:', '+20128123456'), ('Employment Date From:', 'APRIL 2024'), ('Is your mother in the U.S.?', 'NO'),
                ('Do you have any immediate relatives, not including parents in the U.S.?', 'YES'), ('Relative Name (1):', 'TESTER, OMAR'), ('Relationship to you:', 'SIBLING')]):
            page.insert_text((40, 80 + 20 * index), label, fontsize=7)
            page.insert_text((340, 80 + 20 * index - (16 if value == 'YES' else 0)), value, fontsize=7)
        raw = pdf.tobytes()
    values = {key: field['value'] for key, field in ds_fields(raw, 'ds.pdf').items()}
    assert values['payer_name'] == 'TESTER, SAMER ADEL' and values['payer_phone'] == '9515550100' and values['trip_sponsor'] == 'PARENT'
    assert values['previous_employer_phone_1'] == '+20128123456' and values['previous_start_date_1'] == 'APRIL 2024'
    assert values['relative_relationship_1'] == 'SIBLING' and values['mother_us'] == 'NO'


def test_arabic_form_gives_the_previous_job_and_the_sibling():
    text = '\n'.join(['سارة سمير | الاسم', '1/3/1994 | تاريخ الميلاد', 'مصر | دولة الميلاد', 'اعزب | الحالة الاجتماعية', 'مصرية | الجنسية الحالية',
        'ابي | المتكفل بمصاريف الرحلة', 'منسقة  فندق 10,000  11/5/2026  13/5/2026 | الوظيفة:', 'مدير شركة  4/2024 3/2025  مدير/ +20 128 123 4567 | الوظيفة:',
        'نعم يوجد أبي / سمير عادل  اخي / عمر سمير عادل | هل يوجد لديك اقارب فى امريكا'])
    values = {key: field['value'] for key, field in arabic_client_fields(text, 'form').items()}
    assert values['previous_employer_phone'] == '+20 128 123 4567' and (values['previous_start_date'], values['previous_end_date']) == ('4/2024', '3/2025')
    assert values['relative_sibling'] == 'عمر سمير عادل' and values['relatives_us'] == 'yes'


def test_a_name_printed_without_spaces_confirms_only_the_exact_name():
    def read(text): return _printed_name(['TESTER', 'SARA', 'SAMIR'], False, [dict(text=text, confidence=.99)], 1)
    assert read('SARASAMIRTESTER')[2] is True
    assert read('SARASAMERTESTER') is None


def test_a_sideways_passport_is_turned_until_its_code_lines_read(monkeypatch):
    import offline_ocr
    with pymupdf.open() as pdf:
        pdf.new_page(); raw = pdf.tobytes()
    def lines(raw, pages=None):
        with pymupdf.open(stream=raw, filetype='pdf') as pdf: return [dict(text='P<EGYTESTER<<SARA' if pdf[0].rotation == 270 else 'noise')]
    monkeypatch.setattr(offline_ocr, 'pdf_lines', lines)
    with pymupdf.open(stream=upright('p.pdf', raw), filetype='pdf') as pdf: assert pdf[0].rotation == 270
    monkeypatch.setattr(offline_ocr, 'pdf_lines', lambda raw, pages=None: [])
    assert upright('p.pdf', raw) is None

"""Local reading of small scanned passports, the Arabic client form and Hilton bookings (synthetic data)."""
import pymupdf
import pytest

import usa_passport_visual as visual
import usa_review as usa
from passport_template_extractor import check_digit
from usa_templates import arabic_client_fields, booking_fields


def mrz(name='TESTER<<SAMPLE<MIDDLE<LONGNAME<ANOTHERN', number='A12345678', birth='900115', expiry='300313'):
    first = ('P<EGY' + name).ljust(44, '<')[:44]
    body = number + check_digit_text(number) + 'EGY' + birth + check_digit_text(birth) + 'M' + expiry + check_digit_text(expiry) + '<' * 14 + '0'
    return first, body + check_digit_text(body[:10] + body[13:20] + body[21:43])


def check_digit_text(value):
    return str(check_digit(value))


def row(text, y, confidence=.97, x=.35):
    return dict(text=text, page=1, confidence=confidence, method='local_ocr', box=[x, y, .8, y + .02])


def spread(first, name='SAMPLE MIDDLE LONGNAME ANOTHERNAME', issue='14/03/2023'):
    return [row(name, .60), row('TESTER', .62), row('15/01/1990', .65), row(issue, .70), row('13/03/2030', .70, x=.6), row(first, .85)]


def read(monkeypatch, rows, first, second):
    monkeypatch.setattr(visual, '_enlarged_mrz', lambda *a: [row(first, .85), row(second, .88)])
    return visual.mrz_zone_fields(rows, 'p.pdf', b'', {})


def test_small_scan_is_read_from_its_checked_code_lines(monkeypatch):
    first, second = mrz()
    fields = read(monkeypatch, spread(first), first, second)
    assert {key: entry['value'] for key, entry in fields.items()} == {
        'passport_number': 'A12345678', 'nationality': 'EGY', 'gender': 'M', 'date_of_birth': '1990-01-15',
        'passport_expiry': '2030-03-13', 'passport_issue': '2023-03-14', 'surname': 'TESTER',
        'given_names': 'SAMPLE MIDDLE LONGNAME ANOTHERNAME', 'full_name': 'SAMPLE MIDDLE LONGNAME ANOTHERNAME TESTER'}
    assert {key for key, entry in fields.items() if entry['status'] == 'needs_verification'} == {'gender', 'nationality'}
    assert all(entry['sources'] for entry in fields.values())


def test_a_failed_check_digit_accepts_nothing(monkeypatch):
    first, second = mrz()
    assert read(monkeypatch, spread(first), first, 'A12345679' + second[9:]) == {}


def test_name_and_issue_date_need_their_own_confirmation(monkeypatch):
    first, second = mrz()
    other_name = read(monkeypatch, spread(first, name='SOMEONE COMPLETELY DIFFERENT'), first, second)
    assert 'full_name' not in other_name and other_name['passport_number']['value'] == 'A12345678'
    misread = read(monkeypatch, spread(first.replace('E<M', 'EKM')), first, second)
    assert 'full_name' not in misread
    assert 'passport_issue' not in read(monkeypatch, spread(first, issue='14/03/2022'), first, second)


FORM = '''| سامي تجريبي | الاسم
| 14/11/ 1997 | تاريخ الميلاد
| 29711140000000 | الرقم القومى
| مصر | دولة الميلاد
| اعزب | الحالة الاجتماعية
لو متزوج / متزوجه |  | اسم الزوجه / الزوج
| مصري | الجنسية الحالية
| لا | هل سافرت امريكا من قبل او تقدمت للحصول على فيزا
| سر-123 | كلمة السر
| A12345678 14/3/2023الاصدار 13/3/2012النتهاء جوازات | 
| والد تجريبي 1/7/1970 | اسم الاب وتاريخ ميلاده
'''


def test_arabic_form_is_read_with_the_answer_before_the_question():
    fields = arabic_client_fields(FORM, 'form.docx')
    value = {key: entry['value'] for key, entry in fields.items()}
    assert value['full_name'] == 'سامي تجريبي' and value['marital_status'] == 'single'
    assert value['passport_number'] == 'A12345678'
    assert (value['passport_issue'], value['passport_expiry']) == ('2023-03-14', '2012-03-13')
    assert value['father_date_of_birth'] == '1970-07-01'
    assert value['prior_us_visit'] == 'no' and 'prior_refusal' not in value
    assert 'spouse_full_name' not in value
    assert 'سر-123' not in str(fields)
    lines = FORM.splitlines()
    assert all(lines[s['native_section'] - 1].strip() == s['text'] for e in fields.values() for s in e['sources'])


def test_arabic_form_does_not_guess_day_or_month_order():
    form = FORM.replace('14/11/ 1997', '4/11/1997').replace('14/3/2023', '4/3/2023').replace('13/3/2012', '3/3/2012')
    fields = arabic_client_fields(form, 'form.docx')
    assert fields['date_of_birth']['status'] == fields['passport_expiry']['status'] == 'needs_verification'


def hilton(first='15 MON', last='— 21 SUN', cancel='Free cancellation before 11:59 PM local hotel time on 10 Mar 2027.'):
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=612, height=792)
        def put(x, y, text, size=10.5, bold=False):
            page.insert_text((x, y), text, fontsize=size, fontname='hebo' if bold else 'helv')
        put(52, 155, 'Hotel Information', 12, True); put(94, 179, 'Synthetic Hilton Downtown', 12, True)
        put(94, 198, '1 Test Street'); put(94, 226, '+1 212-555-0100')
        put(52, 268, 'Stay Information', 12, True)
        put(52, 313, first, 20); put(160, 313, last, 20); put(112, 290, 'MAR', 12, True); put(240, 290, 'MAR', 12, True)
        put(52, 349, 'Check-in:'); put(52, 367, 'Check-out: 11 am')
        put(52, 500, cancel); put(24, 775, 'https://www.hilton.com/en/book/', 8)
        return pdf.tobytes()


def test_hilton_year_comes_from_the_same_booking_and_both_weekdays():
    fields = booking_fields(hilton(), 'hotel.pdf', include_contact=True)
    assert fields['hotel_name']['value'] == 'Synthetic Hilton Downtown' and fields['hotel_phone']['value'] == '+1 212-555-0100'
    assert (fields['check_in_date']['value'], fields['check_out_date']['value']) == ('2027-03-15', '2027-03-21')


@pytest.mark.parametrize('change', [dict(first='15 TUE'), dict(last='— 21 SAT'), dict(cancel='No date here')])
def test_hilton_dates_stay_unread_when_the_year_cannot_be_proved(change):
    fields = booking_fields(hilton(**change), 'hotel.pdf')
    assert 'check_in_date' not in fields and 'check_out_date' not in fields


def test_ds160_cut_off_hotel_name_is_not_a_different_hotel():
    full = 'DoubleTree by Hilton New York Downtown'
    assert usa._same('hotel_name', full.upper()[:33], full) is True
    assert usa._same('hotel_name', 'DOUBLETREE BY HILTON NEW YORK MID', full) is False


def test_score_cannot_exceed_the_share_of_completed_checks():
    check = lambda status: dict(status=status)
    assert usa._score([], [check('needs_verification')] * 14).score == 0
    assert usa._score([], [check('match')] * 3 + [check('needs_verification')]).score == 75
    assert usa._score([], [check('match')]).score == 100

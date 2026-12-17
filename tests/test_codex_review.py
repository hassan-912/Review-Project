"""Synthetic regressions for the local USA review and extraction checks."""
import pymupdf
import pytest

import usa_passport_visual as visual
import usa_review as usa
from extraction_eval import normalize
from gemini_extraction.bridge import _one_policy
from gemini_extraction.validate import _printed
from tests.test_gemini_bridge import POLICY, doc
from tests.test_usa_local_forms import FORM, hilton, mrz, read, row, spread
from tests.test_usa_passport_spreads import spread_rows
from usa_templates import arabic_client_fields, booking_fields


def test_name_needs_distinct_exact_words(monkeypatch):
    first, second = mrz('TESTER<<SAMPLE')
    exact = read(monkeypatch, spread(first, 'SAMPLE'), first, second)
    assert exact['full_name']['status'] == 'extracted'
    fuzzy = read(monkeypatch, spread(first, 'SAMBLE'), first, second)
    assert fuzzy['full_name']['value'] == 'SAMPLE TESTER'
    assert fuzzy['full_name']['status'] == fuzzy['given_names']['status'] == 'needs_verification'
    first, second = mrz('TESTER<<TESTER')
    single = read(monkeypatch, spread(first, 'OTHER'), first, second)
    assert 'full_name' not in single
    assert read(monkeypatch, spread(first, 'TESTER'), first, second)['full_name']['status'] == 'extracted'


@pytest.mark.parametrize('previous', [False, True])
def test_number_conflict_survives_reread(monkeypatch, previous):
    first, second = mrz()
    rows, fields = spread(first), {}
    if previous:
        fields['passport_number'] = dict(value='B12345678', status='extracted', sources=[])
    else:
        rows.append(row('B12345678', .52))
    monkeypatch.setattr(visual, '_enlarged_mrz', lambda *a: [row(first, .85), row(second, .88)])
    for _ in range(2):
        fields = visual.mrz_zone_fields(rows, 'p.pdf', b'', fields)
        assert fields['passport_number']['status'] == 'needs_verification'
        assert set(fields['passport_number']['alternatives']) == {'A12345678', 'B12345678'}


def test_unchecked_fields_require_print(monkeypatch):
    first, second = mrz()
    rows = spread(first)
    fields = read(monkeypatch, rows, first, second)
    again = visual.mrz_zone_fields(rows, 'p.pdf', b'', fields)
    assert again['gender']['status'] == again['nationality']['status'] == 'needs_verification'
    printed = rows + [row('Sex: M', .45), row('Nationality: EGYPTIAN', .50)]
    confirmed = visual.mrz_zone_fields(printed, 'p.pdf', b'', fields)
    assert confirmed['gender']['status'] == confirmed['nationality']['status'] == 'extracted'
    rows = spread_rows()
    first, second = rows[-2:]
    monkeypatch.setattr(visual, '_enlarged_mrz', lambda *a: [first, second])
    for reader in (lambda r: visual.verified_fields(r, 'p.png'),
                   lambda r: visual.mrz_zone_fields(r, 'p.png', b'', {})):
        for key in ('gender', 'nationality'):
            assert reader(rows)[key]['status'] == 'extracted'
            assert reader(rows[:8] + rows[12:])[key]['status'] == 'needs_verification'
            changed = [dict(r, text={'EGYPTIAN': 'BRITISH', 'F': 'M'}.get(r['text'], r['text'])) for r in rows]
            conflict = reader(changed)[key]
            assert conflict['status'] == 'needs_verification' and len(conflict['alternatives']) == 2


def test_template_cannot_override_uncertain_identity(monkeypatch):
    import passport_template_extractor
    def template(*args):
        return {'fields': {key: dict(status='extracted', value=value, sources=[dict(text=value)])
                           for key, value in [('passport_number', 'A12345678'), ('full_name', 'SAMPLE TESTER')]}}
    monkeypatch.setattr(passport_template_extractor, 'extract_egypt_passport', template)
    fields = {'passport_number': dict(value='B12345678', status='needs_verification', sources=[]),
              'full_name': dict(value='SAMBLE TESTER', status='needs_verification', sources=[])}
    usa._passport_template('p.png', b'', fields, [])
    assert all(field['status'] == 'needs_verification' for field in fields.values())
    assert fields['passport_number']['alternatives'] == ['B12345678', 'A12345678']


def test_whole_questions_and_conflicts():
    form = FORM.replace('تاريخ الميلاد', 'تاريخ الميلاد [يوم/شهر/سنة]:')
    relatives = ('| 2/1/1980 | تاريخ الميلاد للزوجة\n| 4/1/1970 | تاريخ الميلاد (للزوجة)\n'
                 '| بيروت | محل الميلاد (الاب)\nلو متزوج | 14/12/1998 | تاريخ الميلاد\n')
    fields = arabic_client_fields(form + relatives, 'f.docx')
    assert fields['date_of_birth']['value'] == '1997-11-14' and 'birth_city' not in fields
    fields = arabic_client_fields(form + '| لبنان | دولة الميلاد:\n| مصر | دولة الميلاد\n', 'f.docx')
    country = fields['birth_country']
    assert country['status'] == 'needs_verification' and country['value'] is None
    assert country['alternatives'] == ['مصر', 'لبنان']
    assert len({s['native_section'] for s in country['sources']}) == 3


def test_history_subjects():
    visit = 'هل سافرت امريكا من قبل او تقدمت للحصول على فيزا'
    both = visit + ' او اترفضت فى مقابلة من قبل (اذكر ان وجدت):'
    fields = arabic_client_fields(FORM.replace(visit, both), 'f.docx')
    assert fields['prior_us_visit']['value'] == fields['prior_refusal']['value'] == 'no'
    fields = arabic_client_fields(FORM.replace(visit, 'هل اترفضت فى مقابلة من قبل'), 'f.docx')
    assert fields['prior_refusal']['value'] == 'no' and 'prior_us_visit' not in fields


def test_unique_passport_cell():
    bare = FORM.replace(next(line for line in FORM.splitlines() if 'A12345678' in line), '| A12345678 |')
    for form in (bare, bare + '| جواز |\n', FORM + '| B12345678 جواز |\n', FORM.replace('جوازات', 'جوازات B12345678')):
        fields = arabic_client_fields(form, 'f.docx')
        assert 'passport_number' not in fields and 'passport_issue' not in fields


def test_calendar_order_proof():
    form = FORM.replace('14/11/ 1997', '4/11/1997').replace('14/3/2023', '31/2/2024').replace('13/3/2012', '29/2/2013')
    assert arabic_client_fields(form, 'f.docx')['date_of_birth']['status'] == 'needs_verification'
    assert arabic_client_fields(form.replace('2013', '2012'), 'f.docx')['date_of_birth']['value'] == '1997-11-04'


@pytest.mark.parametrize('deadline', ['11 Mar 2027', '31 Feb 2027', '10 Mar 20270', '10 Mar 2027'])
def test_hilton_deadlines(deadline):
    with pymupdf.open(stream=hilton(), filetype='pdf') as pdf:
        pdf.new_page().insert_text((50, 100), 'Free cancellation before ' + deadline)
        fields = booking_fields(pdf.tobytes(), 'hotel.pdf')
    assert 'hotel_name' in fields
    for key in ('check_in_date', 'check_out_date'):
        assert (key in fields) == (deadline == '10 Mar 2027')


def test_only_ds160_can_be_cut():
    full = 'Synthetic Riverside Hotel Downtown Annex'
    assert usa._same('hotel_name', full[:33], full) is True
    assert usa._same('hotel_name', full, full[:33]) is not True


@pytest.mark.parametrize('back', [[], ['.'], ['X', '1'], ['Additional printed information', 'Synthetic text']])
def test_page_specific_ocr_warning(monkeypatch, back):
    import offline_ocr
    def ocr(raw, pages):
        rows = spread_rows() if pages == [1] else [row(text, .4) for text in back]
        return [dict(r, region_normalized=r['box']) for r in rows]
    monkeypatch.setattr(offline_ocr, 'pdf_lines', ocr)
    with pymupdf.open() as pdf:
        pdf.new_page()
        pdf.new_page()
        result = usa.extract_fields('passport', 'p.pdf', pdf.tobytes())
    expected = ['Page 2: OCR readings require verification against the original.'] if 'Synthetic text' in back else []
    assert result['limitations'] == expected


def test_blank_back_after_native_front(monkeypatch):
    import offline_ocr
    from tests.test_usa_review import PASSPORT
    monkeypatch.setattr(offline_ocr, 'pdf_lines', lambda raw, pages: [])
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 100), PASSPORT)
        pdf.new_page()
        result = usa.extract_fields('passport', 'p.pdf', pdf.tobytes())
    assert not result['limitations']


def test_social_identifiers():
    for platform, url in [('facebook', 'https://m.facebook.com/Test.User/?ref=123'),
                          ('instagram', 'instagram.com/Test.User/'), ('linkedin', 'www.linkedin.com/in/test.user'),
                          ('twitter', 'https://x.com/test.user')]:
        assert usa._same('social_' + platform, '@test.user', url) is True
    assert usa._same('social_facebook', '1234', 'https://facebook.com/profile.php?id=1234&ref=x') is True
    assert usa._same('social_instagram', 'test.user', 'test_user') is False
    for url in ('facebook.com/share/abc/', 'https://unknown.test/abc', 'https://x.com/abc'):
        assert usa._same('social_facebook', 'abc', url) is None


def test_policy_copies():
    full = doc('insurance', POLICY, file_id='F1')
    partial = dict(insured_name='Hassan', policy_number='P100', currency='eur', coverage_amount='30000.00')
    copy = doc('insurance', partial, file_id='F2', category='insurance')
    assert _one_policy([copy, full]) == [full]
    for change in ({'currency': 'USD'}, {'insured_name': 'Other Hassan'}, {'coverage_amount': '31000'}):
        other = doc('insurance', {**partial, **change}, file_id='F3')
        assert _one_policy([copy, full, other]) == [copy, full, other]


def test_date_token_boundaries_and_ordinals():
    for text in ('20/01/2027', '2027-01-20', '20 Jan 2027', 'January 20TH, 2027'):
        day = normalize('date', text)
        assert day == '2027-01-20' and _printed('date', text, day, text)
        assert not _printed('date', text, day, text + '0')
        if text[0].isdigit():
            assert not _printed('date', text, day, '9' + text)

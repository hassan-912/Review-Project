from gemini_extraction.bridge import apply
from gemini_extraction.validate import CheckedDocument, CheckedField
from extractor import VisaDocumentExtraction
from local_extraction import guard_local_issues
from validator import run_validation


def doc(doc_type, values, *, file_id='F1', filename='file.pdf', category='passport', pages=(1,), low=(), key=None, **extras):
    from extraction_eval import normalize
    from truth_schema import FIELDS
    fields = {name: CheckedField(key or f'{file_id}:{doc_type}', name, value, normalize(FIELDS[doc_type][name], value),
                                 'low' if name in low else 'high', ['test reason'] if name in low else [], pages[0],
                                 f'label {value}', None) for name, value in values.items()}
    return CheckedDocument(key or f'{file_id}:{doc_type}', file_id, filename, category, doc_type, list(pages), 'en', fields,
                           {'mrz_lines': [], 'segments': [], 'transactions': [], 'stays': [], **extras})


PASSPORT = {'surname': 'HASSAN', 'given_names': 'ALI', 'passport_number': 'A22222222', 'date_of_birth': '21/03/1990',
            'issue_date': '01/02/2024', 'expiry_date': '31/01/2031'}


def local_data():
    return VisaDocumentExtraction(extraction_mode='local')


def test_newest_passport_is_the_reference():
    old = doc('passport', {**PASSPORT, 'passport_number': 'A11111111', 'issue_date': '01/02/2017', 'expiry_date': '31/01/2024'},
              file_id='F1', filename='old.jpg')
    new = doc('passport', PASSPORT, file_id='F2', filename='new.jpg')
    data = apply(local_data(), [old, new])
    assert data.passport.passport_number == 'A22222222' and data.passport.full_name == 'ALI HASSAN'
    assert data.passport.passport_issue == '2024-02-01'
    # The two passports are never compared with each other.
    assert {row.source_file for row in data.identity_evidence} == {'new.jpg'}
    assert {row.source_file for row in data.evidence_locations} == {'new.jpg'}
    assert not [issue for issue in run_validation(data) if 'old.jpg' in issue.document_name]
    assert not any('Multiple passport' in note for note in data.review_limitations)


def test_low_confidence_field_is_needs_verification_and_not_in_summary():
    data = apply(local_data(), [doc('passport', PASSPORT, low=('passport_number',))])
    assert data.passport.passport_number is None
    [record] = data.local_results
    assert record['template_id'] == 'gemini.v1' and record['status'] == 'needs_verification'
    assert record['fields']['passport_number']['status'] == 'needs_verification'
    assert record['target_states']['passport_number'] == 'needs_verification'
    assert record['target_states']['date_of_birth'] == 'extracted'


TRIP = [doc('passport', PASSPORT, filename='p.pdf'),
        doc('application_form', {'surname': 'HASSAN', 'given_names': 'ALI', 'passport_number': 'A22222222',
                                 'intended_arrival': '10/01/2027', 'intended_departure': '20/01/2027'},
            file_id='F2', filename='form.pdf', category='visa_form'),
        doc('flight_booking', {'passenger_name': 'ALI HASSAN', 'outbound_date': '10/01/2027', 'return_date': '20/01/2027',
                               'outbound_to': 'Madrid'}, file_id='F3', filename='flight.pdf', category='flight'),
        doc('hotel_booking', {'guest_name': 'ALI HASSAN', 'hotel_name': 'Hotel Uno', 'city': 'Madrid',
                              'check_in': '10/01/2027', 'check_out': '20/01/2027'}, file_id='F4', filename='hotel.pdf', category='hotel')]


def test_insurance_is_now_filled_and_coverage_check_can_run():
    insurance = doc('insurance', {'insured_name': 'ALI HASSAN', 'passport_number': 'A22222222', 'valid_from': '10/01/2027',
                                  'valid_until': '15/01/2027', 'coverage_amount': '30,000', 'currency': 'EUR'},
                    file_id='F5', filename='ins.pdf', category='insurance')
    data = apply(local_data(), TRIP + [insurance])
    assert data.insurance.coverage_amount_eur == 30000 and data.insurance.valid_until == '2027-01-15'
    assert data.main_schengen_destination == 'Spain' and data.total_nights_per_country == {'Spain': 10}
    issues = run_validation(data)
    assert any(issue.document_name == 'Travel Insurance' and 'valid_until' in issue.field_name for issue in issues)


def test_non_euro_coverage_is_not_treated_as_euros():
    insurance = doc('insurance', {'coverage_amount': '1,500,000', 'currency': 'EGP'}, file_id='F5', filename='ins.pdf', category='insurance')
    data = apply(local_data(), [insurance])
    assert data.insurance.coverage_amount_eur is None
    assert any('EGP' in note for note in data.review_limitations)


def test_guard_keeps_low_confidence_mismatch_unscored():
    hotel = doc('hotel_booking', {'guest_name': 'ALI HASAN', 'check_in': '10/01/2027', 'check_out': '20/01/2027', 'city': 'Madrid'},
                file_id='F4', filename='hotel.pdf', category='hotel', low=('guest_name',))
    data = apply(local_data(), TRIP[:3] + [hotel])
    uploaded = {'passport': [('p.pdf', b'')], 'visa_form': [('form.pdf', b'')], 'flight': [('flight.pdf', b'')], 'hotel': [('hotel.pdf', b'')]}
    issues = guard_local_issues(run_validation(data), data, uploaded)
    assert not any(issue.affects_score and 'Hotel' in issue.document_name and 'name' in issue.field_name for issue in issues)


def test_combined_pdf_documents_stay_separate():
    passport = doc('passport', PASSPORT, filename='combined.pdf', pages=(1, 2), key='F1:1')
    insurance = doc('insurance', {'insured_name': 'ALI HASSAN', 'valid_from': '10/01/2027'}, filename='combined.pdf',
                    category='passport', pages=(3,), key='F1:2')
    data = apply(local_data(), [passport, insurance])
    assert [(record['category'], record['pages']) for record in data.local_results] == [('passport', [1, 2]), ('insurance', [3])]
    [audit] = [audit for audit in data.document_audits if audit.source_file == 'combined.pdf']
    assert audit.pages_read == [1, 2, 3] and set(audit.document_types) == {'passport', 'insurance'}


def test_file_without_gemini_reading_keeps_local_result():
    data = local_data()
    data.local_results = [{'category': 'hotel', 'source_file': 'other.pdf', 'template_id': 'hotels_com.v1', 'status': 'extracted',
                           'fields': {'check_in_date': {'value': '2027-01-10', 'status': 'extracted'},
                                      'check_out_date': {'value': '2027-01-12', 'status': 'extracted'}}}]
    data = apply(data, [doc('passport', PASSPORT)])
    assert [record['template_id'] for record in data.local_results] == ['hotels_com.v1', 'gemini.v1']
    assert [hotel.check_in_date for hotel in data.hotel] == ['2027-01-10']


def test_evidence_locations_use_summary_field_names():
    data = apply(local_data(), TRIP)
    names = {(row.document, row.field_name) for row in data.evidence_locations}
    assert ('hotel', 'check_in_date') in names and ('flight', 'departure_date') in names and ('visa_form', 'intended_arrival') in names


def test_bank_closing_balance_and_hotel_cost():
    bank = doc('bank_statement', {'holder_name': 'ALI HASSAN', 'closing_balance': '250,000.00', 'currency': 'EGP', 'period_end': '31/10/2026'},
               file_id='F6', filename='bank.pdf', category='bank_statement', pages=(1, 2, 3))
    bank.fields['closing_balance'].page = 3
    hotel = doc('hotel_booking', {'guest_name': 'ALI HASSAN', 'total_price': '1,200.00', 'currency': 'EUR',
                                  'check_in': '10/01/2027', 'check_out': '20/01/2027'}, file_id='F4', filename='hotel.pdf', category='hotel')
    data = apply(local_data(), [bank, hotel])
    [statement] = data.bank_statements
    assert (statement.balance, statement.currency, statement.page, statement.balance_type) == (250000.0, 'EGP', 3, 'closing')
    [cost] = data.trip_costs
    assert (cost.category, cost.amount, cost.currency) == ('hotel', 1200.0, 'EUR')


def test_gemini_hotel_is_not_duplicated_as_a_local_hotel():
    data = apply(local_data(), TRIP)
    assert [(hotel.hotel_name, hotel.check_in_date) for hotel in data.hotel] == [('Hotel Uno', '2027-01-10')]


def test_older_passport_does_not_silence_passport_checks():
    from validator import Severity, ValidationIssue
    old = doc('passport', {**PASSPORT, 'passport_number': 'A11111111', 'issue_date': '01/02/2017', 'expiry_date': '31/01/2024'},
              file_id='F1', filename='old.jpg', key='F1:1')
    new = doc('passport', PASSPORT, file_id='F2', filename='new.jpg', key='F2:2')
    data = apply(local_data(), [old, new])
    assert [record.get('superseded', False) for record in data.local_results] == [True, False]
    issue = ValidationIssue(document_name='Passport', field_name='passport_expiry', found_value='2031-01-31',
                            expected_value='Valid 3 months after return', severity=Severity.CRITICAL,
                            recommended_fix='Renew the passport.', message_key='validation.11')
    [kept] = guard_local_issues([issue], data, {'passport': [('old.jpg', b''), ('new.jpg', b'')]})
    assert kept.affects_score


def test_unknown_city_is_kept_for_the_city_check():
    hotel = doc('hotel_booking', {'city': 'Springfield', 'check_in': '10/01/2027', 'check_out': '12/01/2027'},
                file_id='F4', filename='hotel.pdf', category='hotel')
    assert apply(local_data(), [hotel]).hotel[0].city == 'Springfield'


def test_unreadable_pages_make_the_audit_partial():
    bank = doc('bank_statement', {'holder_name': 'ALI HASSAN'}, file_id='F6', filename='bank.pdf',
               category='bank_statement', pages=(1, 2, 3, 4))
    [audit] = apply(local_data(), [bank], {'bank.pdf': {4}}).document_audits
    assert audit.readability == 'partial' and audit.pages_read == [1, 2, 3]
    assert 'page(s) [4]' in audit.uncertainties[-1]


POLICY = {'insured_name': 'ALI HASSAN', 'passport_number': 'A22222222', 'policy_number': 'P-100', 'valid_from': '01/01/2027',
          'valid_until': '31/01/2027', 'coverage_amount': '30,000', 'currency': 'EUR'}


def test_the_same_policy_found_in_two_uploads_is_one_policy():
    partial = {key: POLICY[key] for key in ('insured_name', 'policy_number', 'coverage_amount', 'currency')}
    data = apply(local_data(), [doc('insurance', partial, file_id='F1', filename='passport.pdf'),
                                doc('insurance', POLICY, file_id='F2', filename='ins.pdf', category='insurance')])
    assert data.insurance.valid_until == '2027-01-31' and data.insurance.coverage_amount_eur == 30000
    assert not any('Multiple insurance' in note for note in data.review_limitations)


def test_a_card_scanned_with_the_passport_never_hides_the_uploaded_policy():
    card = doc('insurance', {**POLICY, 'policy_number': 'OLD-1', 'insured_name': 'ALI'}, file_id='F1', filename='old passport.pdf')
    data = apply(local_data(), [card, doc('insurance', POLICY, file_id='F2', filename='ins.pdf', category='insurance')])
    assert data.insurance.coverage_amount_eur == 30000 and data.insurance.policy_number == 'P100'
    assert {row.source_file for row in data.identity_evidence} == {'ins.pdf'}
    assert not any('Multiple insurance' in note for note in data.review_limitations)


def test_a_contract_or_school_certificate_is_not_taken_for_a_hotel_or_hr_letter():
    from gemini_extraction.validate import misfiled
    paper = lambda kind, values, category='supporting': misfiled(doc(kind, values, category=category))
    assert paper('hotel_booking', {'guest_name': 'ALI HASAN', 'check_out': '30/05/2020', 'total_price': '3,000,000'})
    assert paper('hr_letter', {'employee_name': 'SARA ALI', 'employer_name': 'Example School'})
    assert not paper('hotel_booking', {'check_in': '10/01/2027', 'check_out': '20/01/2027'})
    assert not paper('hr_letter', {'employee_name': 'ALI', 'job_title': 'Engineer'})
    assert not paper('hotel_booking', {'guest_name': 'ALI', 'check_out': '20/01/2027'}, 'hotel')


def test_missing_cover_is_reported_only_when_the_policy_has_none():
    def cover(values, low=()):
        data = apply(local_data(), [*TRIP, doc('insurance', values, file_id='F9', filename='ins.pdf', category='insurance', low=low)])
        issues = guard_local_issues(run_validation(data), data, {'insurance': [('ins.pdf', b'')], 'passport': [('p.pdf', b'')]})
        return [issue.affects_score for issue in issues if issue.field_name == 'coverage_amount_eur']
    assert cover(POLICY) == [] and cover(POLICY, low=('coverage_amount',)) == [False]
    assert cover({key: value for key, value in POLICY.items() if key not in ('coverage_amount', 'currency')}) == [True]


def test_the_issued_policy_accepts_a_short_name_but_shows_another_person():
    def names(values):
        data = apply(local_data(), [*TRIP, doc('insurance', {**POLICY, **values}, file_id='F9', filename='ins.pdf', category='insurance')])
        return [issue for issue in run_validation(data) if issue.document_name.startswith('Travel Insurance')
                and issue.field_name in ('full_name', 'applicant_name', 'passport_number')]
    assert names({'insured_name': 'HASSAN'}) == []
    other = names({'insured_name': 'OMAR SAMIR', 'passport_number': 'B99999999'})
    assert other and all('cannot be edited' in issue.recommended_fix for issue in other)


def test_different_or_conflicting_policies_still_need_a_person():
    for change in ({'policy_number': 'P-200'}, {'valid_until': '28/02/2027'}):
        data = apply(local_data(), [doc('insurance', POLICY, file_id='F1', filename='a.pdf', category='insurance'),
                                    doc('insurance', {**POLICY, **change}, file_id='F2', filename='b.pdf', category='insurance')])
        assert data.insurance.valid_until is None
        assert any('Multiple insurance' in note for note in data.review_limitations)


def _trip_to(destination):
    flight = doc('flight_booking', {'passenger_name': 'ALI HASSAN', 'outbound_date': '10/01/2027', 'return_date': '20/01/2027',
                                    'outbound_to': destination}, file_id='F3', filename='flight.pdf', category='flight')
    return apply(local_data(), [TRIP[0], TRIP[1], flight, TRIP[3]])


def test_flight_destination_printed_as_airport_is_read_as_its_city():
    """Booking sites print 'CDG' or 'Charles De Gaulle Intl Airport, Paris': that is Paris, not an unknown city."""
    for printed, city in (('Charles De Gaulle Intl Airport, Paris', 'Paris'), ('CDG', 'Paris'), ('MAD', 'Madrid'),
                          ('Adolfo Suárez Madrid-Barajas', 'Madrid')):
        data = _trip_to(printed)
        assert city in data.travel_cities, printed
        assert not [issue for issue in run_validation(data) if issue.message_key.startswith('city.')], printed


def test_flight_destination_outside_schengen_is_still_reported():
    """The airport mapping must not hide a real problem: an unknown or non-Schengen destination stays visible."""
    data = _trip_to('LHR')
    assert [issue for issue in run_validation(data) if issue.message_key.startswith('city.')]

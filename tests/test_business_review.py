"""Business checks B1-B9 (docs/architecture.md). One invented, fully consistent business file; each test breaks
one fact and expects exactly that finding. Must fix = scored HIGH (CRITICAL for names), Should fix = scored
MEDIUM, Verify = LOW and not scored."""
import pytest

from business_review import business_issues
from extractor import VisaDocumentExtraction
from gemini_extraction.bridge import apply
from test_gemini_bridge import PASSPORT, doc
from validator import Severity

FORM = {'surname': 'HASSAN', 'given_names': 'ALI', 'passport_number': 'A22222222', 'destination_country': 'Germany',
        'intended_arrival': '14/01/2027', 'intended_departure': '19/01/2027', 'employer': 'Synthetic Trading Co',
        'occupation': 'Sales Manager'}
FLIGHT = {'passenger_name': 'ALI HASSAN', 'outbound_date': '14/01/2027', 'outbound_from': 'Cairo', 'outbound_to': 'FRA',
          'return_date': '19/01/2027', 'return_from': 'Frankfurt', 'return_to': 'Cairo'}
HOTEL = {'guest_name': 'ALI HASSAN', 'hotel_name': 'Synthetic Hotel', 'city': 'Frankfurt', 'check_in': '14/01/2027',
         'check_out': '19/01/2027'}
HR = {'employee_name': 'ALI HASSAN', 'employer_name': 'Synthetic Trading Co', 'job_title': 'Sales Manager',
      'hire_date': '01/03/2020', 'monthly_salary': '30,000', 'salary_currency': 'EGP'}
REGISTER = {'company_name': 'Synthetic Trading Company', 'expiry_date': '31/12/2028'}
INVITATION = {'inviting_company': 'Synthetic Fair GmbH', 'company_address': 'Messeplatz 1, 60327 Frankfurt',
              'company_city': 'Frankfurt', 'company_country': 'Germany', 'contact_person': 'Anna Muster',
              'signer_name': 'Jonas Beispiel', 'signer_position': 'Sales Director', 'applicant_name': 'ALI HASSAN',
              'nature_of_business': 'Trade fairs', 'purpose': 'Meetings at the trade fair',
              'visit_start': '15/01/2027', 'visit_end': '18/01/2027',
              'cost_bearer': "All travel and living costs are covered by the applicant's employer"}
STATEMENT = {'company_name': 'Synthetic Trading Co.', 'company_address': '10 Synthetic Street, Cairo',
             'contact_person': 'Mona Example', 'signer_name': 'Omar Example', 'signer_position': 'HR Manager',
             'employee_name': 'ALI HASSAN', 'job_title': 'Sales Manager', 'monthly_salary': '30,000',
             'salary_currency': 'EGP', 'hire_date': '01/03/2020', 'years_employed': '6', 'contract_type': 'Permanent',
             'purpose': 'Business meetings at the trade fair in Frankfurt',
             'cost_bearer': 'Our company covers all travel and living costs', 'letter_date': '01/12/2026'}
MARKS = dict(stamp_visible=True, signature_visible=True)


def build(invitation=None, statement=None, register=None, hr=None, form=None, marks=None, low=(), drop=()):
    def fields(base, change):
        values = {**base, **(change or {})}
        return {name: value for name, value in values.items() if name not in drop and value is not None}
    docs = [doc('passport', PASSPORT, file_id='F1', filename='passport.pdf'),
            doc('application_form', fields(FORM, form), file_id='F2', filename='form.pdf', category='visa_form'),
            doc('flight_booking', FLIGHT, file_id='F3', filename='flight.pdf', category='flight'),
            doc('hotel_booking', HOTEL, file_id='F4', filename='hotel.pdf', category='hotel'),
            doc('hr_letter', fields(HR, hr), file_id='F5', filename='hr.pdf', category='employment'),
            doc('commercial_register', fields(REGISTER, register), file_id='F6', filename='register.pdf', category='employment'),
            doc('business_invitation', fields(INVITATION, invitation), file_id='F7', filename='invitation.pdf',
                category='business_invitation', low=low, **{**MARKS, **(marks or {})}),
            doc('company_statement', fields(STATEMENT, statement), file_id='F8', filename='statement.pdf',
                category='company_statement', low=low, **MARKS)]
    return apply(VisaDocumentExtraction(extraction_mode='local'), docs)


def found(data):
    return {issue.message_key: issue for issue in business_issues(data)}


def test_a_consistent_business_file_stays_clean():
    assert business_issues(build()) == []


def test_b1_visit_outside_the_trip_dates_is_must_fix():
    issue = found(build(invitation={'visit_end': '20/01/2027'}))['business.visit_dates']
    assert issue.severity == Severity.HIGH and issue.affects_score
    assert issue.found_value == '2027-01-15 – 2027-01-20' and '2027-01-19' in issue.expected_value
    assert issue.evidence[0]['source_file'] == 'invitation.pdf'


def test_b1_arriving_a_day_early_for_a_meeting_is_fine():
    assert 'business.visit_dates' not in found(build(invitation={'visit_start': '14/01/2027', 'visit_end': '19/01/2027'}))


def test_b2_a_misspelt_applicant_name_in_a_letter_is_must_fix():
    issues = found(build(statement={'employee_name': 'ALY HASSAN'}))
    assert issues['business.applicant_name'].severity == Severity.CRITICAL
    assert issues['business.applicant_name'].document_name.startswith('Employer statement')


def test_b3_a_different_job_or_employer_is_must_fix():
    issues = found(build(statement={'job_title': 'Accountant', 'company_name': 'Other Holding'}))
    assert issues['business.job_title'].severity == issues['business.employer'].severity == Severity.HIGH


def test_b3_the_same_company_written_with_a_legal_suffix_is_fine():
    assert 'business.employer' not in found(build(statement={'company_name': 'SYNTHETIC TRADING COMPANY S.A.E.'}))


def test_b4_letters_that_disagree_on_who_pays_are_must_fix():
    issue = found(build(invitation={'cost_bearer': 'The inviting company covers accommodation and travel'}))['business.cost_bearer']
    assert issue.severity == Severity.HIGH and issue.affects_score


def test_b4_unclear_wording_raises_nothing():
    assert 'business.cost_bearer' not in found(build(invitation={'cost_bearer': 'As agreed between the parties'}))


def test_b5_a_host_in_another_country_than_the_main_destination_is_should_fix():
    issue = found(build(invitation={'company_city': 'Paris', 'company_country': 'France'}))['business.host_country']
    assert issue.severity == Severity.MEDIUM and issue.affects_score


def test_b6_missing_required_contents_are_should_fix():
    issue = found(build(drop=('contact_person', 'cost_bearer')))
    assert issue['business.invitation_contents'].severity == Severity.MEDIUM
    assert 'contact_person' in issue['business.invitation_contents'].found_value
    assert 'business.statement_contents' in issue


def test_b7_a_missing_stamp_is_only_verify():
    issue = found(build(marks={'stamp_visible': False}))['business.stamp_signature']
    assert issue.severity == Severity.LOW and not issue.affects_score


def test_b8_a_registry_for_another_company_or_expiring_before_the_trip_is_must_fix():
    assert found(build(register={'company_name': 'Different Holding'}))['business.register_company'].severity == Severity.HIGH
    assert found(build(register={'expiry_date': '01/01/2027'}))['business.register_expiry'].severity == Severity.HIGH


def test_b9_salary_or_years_that_differ_from_the_hr_letter_are_must_fix():
    assert found(build(statement={'monthly_salary': '35,000'}))['business.salary'].severity == Severity.HIGH
    assert found(build(statement={'years_employed': '9'}))['business.years_employed'].severity == Severity.HIGH


def test_b9_a_salary_in_another_currency_is_not_compared():
    assert 'business.salary' not in found(build(statement={'monthly_salary': '600', 'salary_currency': 'USD'}))


@pytest.mark.parametrize('field,change', [('applicant_name', {'applicant_name': 'ALY HASSAN'}),
                                          ('visit_end', {'visit_end': '25/01/2027'})])
def test_a_value_gemini_was_unsure_about_is_never_scored(field, change):
    issues = business_issues(build(invitation=change, low=(field,)))
    assert issues and not any(issue.affects_score for issue in issues)


def test_arabic_titles_are_set():
    for issue in business_issues(build(invitation={'visit_end': '20/01/2027'}, statement={'job_title': 'Accountant'})):
        assert issue.title_ar and issue.fix_ar


@pytest.mark.parametrize('trip_type,runs', [('business', True), ('tourism', False), (None, False)])
def test_the_review_runs_business_checks_only_for_a_business_trip(monkeypatch, trip_type, runs):
    import business_review
    import review_pipeline
    from test_gemini_pipeline import pdf, pipeline  # noqa: F401
    calls = []
    monkeypatch.setattr(review_pipeline, 'extract_documents', lambda uploaded, **kwargs: VisaDocumentExtraction(extraction_mode='local'))
    monkeypatch.setattr(review_pipeline, 'exchange_rates', lambda: None)
    monkeypatch.setattr(business_review, 'business_issues', lambda data: calls.append(data) or [])
    review_pipeline.review_documents({'passport': [('p.pdf', pdf())]}, trip_type=trip_type)
    assert bool(calls) is runs

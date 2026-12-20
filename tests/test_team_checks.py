"""MG review team checks (team_checks.py). Invented people only."""
from extractor import VisaDocumentExtraction
from gemini_extraction.bridge import apply
from team_checks import team_issues
from test_business_review import FORM
from test_gemini_bridge import PASSPORT, doc
from validator import Severity


def build(form=None, family=None, low=()):
    docs = [doc('passport', PASSPORT, file_id='F1', filename='passport.pdf'),
            doc('application_form', {**FORM, 'marital_status': 'Married', 'travel_purpose': 'Tourism', **(form or {})},
                file_id='F2', filename='form.pdf', category='visa_form', low=low)]
    if family is not None:
        docs.append(doc('family_record', family, file_id='F3', filename='family.pdf', category='supporting'))
    return apply(VisaDocumentExtraction(extraction_mode='local'), docs)


def codes(data, trip='tourism'):
    return {issue.message_key: issue for issue in team_issues(data, trip)}


def test_a_consistent_form_stays_clean():
    assert team_issues(build(family={'holder_name': 'ALI HASSAN', 'spouse_name': 'SARA HASSAN'}), 'tourism') == []


def test_business_ticked_on_a_tourism_review_is_should_fix():
    issue = codes(build(form={'travel_purpose': 'Business'}))['team.form_purpose']
    assert issue.severity == Severity.MEDIUM and issue.affects_score
    assert issue.evidence[0]['source_file'] == 'form.pdf'


def test_the_matching_purpose_is_fine_for_business_too():
    assert codes(build(form={'travel_purpose': 'Business'}), 'business') == {}


def test_an_unsure_checkbox_gives_no_finding():
    # The team saw boxes reported "unclear" that were in fact ticked.
    assert codes(build(form={'travel_purpose': 'Business'}, low=('travel_purpose',))) == {}


def test_single_on_the_form_with_a_spouse_in_the_family_record_is_should_fix():
    issue = codes(build(form={'marital_status': 'Single'}, family={'holder_name': 'ALI HASSAN', 'spouse_name': 'SARA HASSAN'}))
    assert issue['team.form_marital'].severity == Severity.MEDIUM


def test_single_without_a_family_record_is_not_flagged():
    assert codes(build(form={'marital_status': 'Single'})) == {}

"""Business trips: Gemini reads the inviting company's invitation and the sending company's statement.
Fields follow the EU list for applicants in Egypt, C(2023) 2743 annex, section 2. Invented people only."""
from gemini_extraction.prompt import SYSTEM
from gemini_extraction.schema import ExtractedDocument, gemini_schema
from test_gemini_validate import document, run, source
from truth_schema import DOC_TYPES, FIELDS, SLOT_DOC_TYPES
from uploads import BUSINESS_UPLOAD_SLOTS


def test_both_letters_are_document_types_with_the_eu_list_contents():
    assert {'business_invitation', 'company_statement'} <= set(DOC_TYPES)
    invitation, statement = FIELDS['business_invitation'], FIELDS['company_statement']
    for name in ('inviting_company', 'company_address', 'company_city', 'contact_person', 'signer_name',
                 'signer_position', 'applicant_name', 'purpose', 'visit_start', 'visit_end', 'cost_bearer'):
        assert name in invitation
    for name in ('company_name', 'company_address', 'contact_person', 'signer_name', 'signer_position',
                 'employee_name', 'job_title', 'monthly_salary', 'salary_currency', 'hire_date',
                 'years_employed', 'purpose', 'contract_type', 'cost_bearer'):
        assert name in statement
    assert invitation['visit_start'] == invitation['visit_end'] == statement['hire_date'] == 'date'
    assert invitation['applicant_name'] == statement['employee_name'] == 'name'
    assert statement['monthly_salary'] == 'money' and statement['years_employed'] == 'int'


def test_business_cards_and_supporting_documents_can_hold_the_letters():
    assert BUSINESS_UPLOAD_SLOTS == ('business_invitation', 'company_statement')
    assert SLOT_DOC_TYPES['business_invitation'] == ('business_invitation',)
    assert SLOT_DOC_TYPES['company_statement'] == ('company_statement',)
    assert {'business_invitation', 'company_statement'} <= set(SLOT_DOC_TYPES['supporting'])


def test_gemini_is_told_how_to_tell_the_letters_apart_and_which_dates_to_use():
    assert 'business_invitation' in SYSTEM and 'company_statement' in SYSTEM
    assert 'visit_start and visit_end' in SYSTEM and "letter's issue" in SYSTEM
    assert 'cost_bearer' in SYSTEM


def test_stamp_and_signature_are_yes_no_marks_not_printed_text():
    properties = gemini_schema()['$defs']['ExtractedDocument']['properties']
    assert {'stamp_visible', 'signature_visible'} <= set(properties)
    doc = ExtractedDocument(file_id='F1', pages=[1], doc_type='business_invitation', stamp_visible=True, signature_visible=False)
    assert (doc.stamp_visible, doc.signature_visible) == (True, False)
    assert ExtractedDocument(file_id='F1', pages=[1], doc_type='passport').stamp_visible is None


def test_marks_reach_the_checked_document():
    doc = document('business_invitation', {'inviting_company': 'Synthetic Fair GmbH'},
                   stamp_visible=True, signature_visible=False)
    checked = run(doc, source(category='business_invitation', text='Synthetic Fair GmbH'))
    assert checked.extras['stamp_visible'] is True and checked.extras['signature_visible'] is False
    assert checked.fields['inviting_company'].confidence == 'high'


def test_a_visit_that_ends_before_it_starts_is_low():
    item = source(category='business_invitation', text='from 20/01/2027 until 15/01/2027')
    checked = run(document('business_invitation', {'visit_start': '20/01/2027', 'visit_end': '15/01/2027'}), item)
    assert checked.fields['visit_start'].confidence == checked.fields['visit_end'].confidence == 'low'
    item = source(category='business_invitation', text='from 15/01/2027 until 20/01/2027')
    checked = run(document('business_invitation', {'visit_start': '15/01/2027', 'visit_end': '20/01/2027'}), item)
    assert checked.fields['visit_start'].confidence == 'high'


def test_a_one_day_visit_is_allowed():
    item = source(category='business_invitation', text='on 15/01/2027')
    checked = run(document('business_invitation', {'visit_start': '15/01/2027', 'visit_end': '15/01/2027'}), item)
    assert checked.fields['visit_start'].confidence == 'high'


def test_a_business_letter_in_a_tourism_file_does_not_break_the_review():
    """Gemini may now label any uploaded letter as a business letter, whatever the trip type."""
    from gemini_extraction.bridge import apply
    from extractor import VisaDocumentExtraction
    from test_gemini_bridge import PASSPORT, doc
    from validator import run_validation
    invitation = doc('business_invitation', {'inviting_company': 'Synthetic Fair GmbH', 'applicant_name': 'ALI HASSAN',
                                             'visit_start': '15/01/2027', 'visit_end': '18/01/2027'},
                     file_id='F2', filename='invitation.pdf', category='supporting', stamp_visible=True, signature_visible=True)
    statement = doc('company_statement', {'company_name': 'Synthetic Trading Co', 'employee_name': 'ALI HASSAN'},
                    file_id='F3', filename='statement.pdf', category='supporting')
    data = apply(VisaDocumentExtraction(extraction_mode='local'), [doc('passport', PASSPORT), invitation, statement])
    run_validation(data)
    assert {'invitation.pdf', 'statement.pdf'} <= {row['source_file'] for row in data.local_results}

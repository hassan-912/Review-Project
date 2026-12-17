"""Mistakes the review team found by hand: ID number, job start, leave dates and hotel name (synthetic data)."""
import pymupdf
import pytest

from extractor import HotelInfo, VisaDocumentExtraction
from file_consistency import file_consistency_issues
from identity_checks import strict_identity_checks
from validator import _check_date_alignment, _check_employment_consistency


def pdf(*lines):
    with pymupdf.open() as document:
        page=document.new_page()
        for index,line in enumerate(lines):page.insert_text((40,60+index*40),line,fontsize=9)
        return document.tobytes()


def doc(kind,name,category,**values):
    return dict(doc_type=kind,filename=name,category=category,pages=[1],fields={key:dict(value=value[0],normalized=value[1],
        confidence='high',page=1,quote=value[0]) for key,value in values.items()})


def file(form_id='30105170122123',start='3 February 2024',leave=('10-Jan-2027','2027-01-10','15-Jan-2027','2027-01-15'),hotel='Sample Inn Lyon Centre'):
    data=VisaDocumentExtraction(extraction_mode='local')
    data.passport.national_id_number='30105170100123';data.passport.date_of_birth='2001-05-17'
    data.visa_form.intended_arrival,data.visa_form.intended_departure='2027-01-15','2027-01-20'
    data.hotel=[HotelInfo(hotel_name='Example Hotel Lyon Garden',check_in_date='2027-01-20',check_out_date='2027-01-25')]
    uploads={'visa_form':[('form.pdf',pdf(f'11. National identity number, where applicable : {form_id}'))],
        'cover_letter':[('letter.pdf',pdf(f'I am employed by Example Builders LLC as an editor since {start}. I also work with Other Studio since 9 July 2022.'))],
        'travel_plan':[('plan.pdf',pdf(f'I will travel to {hotel} to check in.','Day 2 | Museum.',f'I will check out from {hotel} and go home.'))],
        'employment':[('hr.pdf',pdf(f'employed since 12-Jun-2024. Travelling from {leave[0]} to {leave[2]}.'))]}
    docs=[doc('passport','p.jpg','passport',national_id_number=('٣٠١٠٥١٧٠١٠٠١٢٣','30105170100123')),
        doc('motivation_letter','letter.pdf','cover_letter'),doc('travel_plan','plan.pdf','travel_plan',hotel_name=(hotel,hotel.casefold())),
        doc('hotel_booking','hotel.pdf','hotel',hotel_name=('Example Hotel Lyon Garden','example hotel lyon garden'),city=('Lyon','lyon')),
        doc('hr_letter','hr.pdf','employment',employer_name=('Example Builders LLC','example builders llc'),hire_date=('12-Jun-2024','2024-06-12'),
            leave_start=leave[:2],leave_end=leave[2:])]
    return data,{'documents':docs},uploads


def test_the_four_mistakes_are_found_with_their_source():
    found={issue.field_name:issue for issue in file_consistency_issues(*file())}
    assert {name:(issue.found_value,issue.expected_value) for name,issue in found.items()}=={
        'national_id_number':('30105170122123','30105170100123'),'employment_start_date':('2024-02-03','2024-06-12'),
        'approved_leave_dates':('2027-01-10 – 2027-01-15','2027-01-20 – 2027-01-25'),
        'hotel_name':('Sample Inn Lyon Centre','Example Hotel Lyon Garden')}
    assert len(found['hotel_name'].evidence)==2  # both places to correct
    from evidence import render_error_region
    uploads=file()[2]
    assert all(render_error_region(place,uploads) for issue in found.values() for place in issue.evidence)
    assert all(issue.title_ar and issue.fix_ar and issue.affects_score for issue in found.values())


def test_a_correct_file_has_no_findings():
    right=file('30105170100123','12 June 2024',('19-Jan-2027','2027-01-19','26-Jan-2027','2027-01-26'),'Example Lyon Garden Hotel')
    assert file_consistency_issues(*right)==[]


@pytest.mark.parametrize('start',['2025','last year'])
def test_an_unclear_start_is_not_guessed(start):
    assert 'employment_start_date' not in {issue.field_name for issue in file_consistency_issues(*file(start=start))}


def test_insurance_follows_the_booking_when_the_form_dates_are_wrong():
    data=file()[0];data.insurance.valid_from,data.insurance.valid_until='2027-01-20','2027-01-25'
    assert {issue.document_name for issue in _check_date_alignment(data)}=={'Visa Application Form'}
    data.insurance.valid_from='2027-01-21'
    assert 'Travel Insurance' in {issue.document_name for issue in _check_date_alignment(data)}


def test_a_name_cut_at_the_edge_of_an_issued_card_is_not_a_spelling_mistake():
    from extractor import IdentityEvidence
    data=VisaDocumentExtraction();data.passport.full_name='SAMIR ADEL TAREK EXAMPLE TESD'
    def names(found):
        data.identity_evidence=[IdentityEvidence(document='national_id',source_file='card.jpg',page=1,full_name=found)]
        return [issue for issue in strict_identity_checks(data) if issue.field_name=='full_name' and issue.found_value==found]
    assert not names('SAMIR ADEL TAREK EXAMPLE TES') and names('SAMIR ADEL TAREK EXAMPLE TESB')


def test_a_register_is_not_compared_with_an_employer_the_form_confirms():
    data=VisaDocumentExtraction();data.employment.employer_name='Example Builders LLC';data.employment.job_title='Editor'
    data.business.company_name='Unrelated Motors'
    assert [issue.message_key for issue in _check_employment_consistency(data)]==['validation.18']
    data.visa_form.employer_name='EXAMPLE BUILDERS L.L.C'
    assert _check_employment_consistency(data)==[]


def test_the_corrections_pdf_contains_the_screenshots():
    from evidence import render_error_region
    from pdf_report import build_pdf_report
    from scorer import calculate_score
    data,status,uploads=file();issues=file_consistency_issues(data,status,uploads)
    raw=build_pdf_report(data,issues,calculate_score(issues),corrections_only=True,
        images=lambda issue:[render_error_region(place,uploads)[0] for place in issue.evidence])
    with pymupdf.open(stream=raw,filetype='pdf') as report:assert sum(len(page.get_images()) for page in report)==5


@pytest.mark.parametrize('gemini,local,expected',[(None,'الرقم القومي ٣٠١٠٥١٧٠١٠٠١٢٣','30105170100123'),(None,'٣٠١٠٥١٧٠١٠٠١',None),
    (None,'٢٩٩٠١٠١٠١٠٠١٢٣',None),('30105170100123','٣٠١٠٥١٧٠١٢٢١٢٣',None)])
def test_the_passport_id_is_read_locally_when_gemini_skips_or_misreads_it(monkeypatch,gemini,local,expected):
    import offline_ocr
    monkeypatch.setattr(offline_ocr,'arabic_image_lines',lambda raw:[dict(text=local,confidence=.91)])
    data,status,uploads=file();data.passport.national_id_number=gemini;uploads['passport']=[('p.jpg',b'image')]
    found=[issue.expected_value for issue in file_consistency_issues(data,status,uploads) if issue.field_name=='national_id_number']
    assert found==([expected] if expected else [])


def test_a_title_is_not_part_of_the_name():
    from extractor import PassportInfo
    from validator import name_issue
    passport=PassportInfo(full_name='SAMIR ADEL TAREK TESD',given_names='SAMIR ADEL TAREK',surname='TESD')
    assert name_issue(passport,'Mr SAMIR TESD','Flight') is None and name_issue(passport,'TESD/SAMIR MR','Flight') is None
    assert name_issue(passport,'Mr SAMIR TESB','Flight').message_key=='identity.mismatch'

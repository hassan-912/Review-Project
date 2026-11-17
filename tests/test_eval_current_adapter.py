import httpx

from eval_adapters import current_pipeline
from eval_cases import list_cases
from extractor import AppointmentInfo, VisaDocumentExtraction


def one_case(tmp_path, files):
    for category, name in files:
        (tmp_path / 'c1' / category).mkdir(parents=True, exist_ok=True)
        (tmp_path / 'c1' / category / name).write_bytes(b'placeholder')
    return list_cases(tmp_path)[0]


def fake_extraction(monkeypatch, records, seen=None, **extra):
    def extract(uploaded, cache=None, review_country=None):
        if seen is not None:
            seen.update(uploaded=uploaded, review_country=review_country)
        return VisaDocumentExtraction(extraction_mode='local', local_results=records, **extra)
    monkeypatch.setattr(current_pipeline, 'extract_local_documents', extract)
    monkeypatch.setattr(current_pipeline, 'normalize_uploads', lambda uploaded: (uploaded, {}))


def field(value, status='extracted'):
    return {'value': value, 'status': status}


def test_maps_extracted_values_and_drops_unverified(monkeypatch, tmp_path):
    case = one_case(tmp_path, [('hotel', 'h.pdf')])
    fake_extraction(monkeypatch, [{
        'category': 'hotel', 'source_file': 'h.pdf', 'template_id': 'hotels_com.v1', 'status': 'needs_verification',
        'fields': {'check_in_date': field('2026-11-21'), 'check_out_date': field('2026-11-24'),
                   'reserved_for': field('A TESTER', 'unverified'), 'location': field('12 Street, Madrid, Spain'),
                   'hotel_name': field(None)}}])
    predicted = current_pipeline.predict(case)
    assert predicted == {'h.pdf': {'doc_type': 'hotel_booking', 'fields': {
        'check_in': '2026-11-21', 'check_out': '2026-11-24', 'nights': 3, 'city': 'Madrid'}}}


def test_two_passports_are_scored_separately(monkeypatch, tmp_path):
    case = one_case(tmp_path, [('passport', 'old.jpg'), ('passport', 'new.jpg')])
    records = [{'category': 'passport', 'source_file': name, 'template_id': 'egypt_passport.v1', 'status': 'extracted',
                'fields': {'passport_number': field(number), 'expiry_date': field(expiry)}}
               for name, number, expiry in (('old.jpg', 'A1', '2020-01-02'), ('new.jpg', 'A2', '2030-01-02'))]
    fake_extraction(monkeypatch, records)
    predicted = current_pipeline.predict(case)
    assert predicted['old.jpg']['fields'] == {'passport_number': 'A1', 'expiry_date': '2020-01-02'}
    assert predicted['new.jpg']['fields']['passport_number'] == 'A2'


def test_converted_word_file_maps_back_and_country_file_is_used(monkeypatch, tmp_path):
    case = one_case(tmp_path, [('employment', 'hr.docx'), ('appointment', 'appt.pdf')])
    (tmp_path / 'c1' / 'country.txt').write_text('Belgium\n')
    seen = {}
    fake_extraction(monkeypatch, [
        {'category': 'employment', 'source_file': 'hr.docx.pdf', 'template_id': 'local_hr', 'status': 'extracted',
         'fields': {'company_name': {'value': 'X Co', 'normalized_value': 'X Co', 'status': 'extracted'},
                    'net_salary': {'value': '12,000', 'normalized_value': '12000', 'status': 'extracted'},
                    'gross_salary': {'value': '15000', 'normalized_value': '15000', 'status': 'extracted'}}},
        {'category': 'appointment', 'source_file': 'appt.pdf', 'status': 'extracted', 'fields': {}}],
        seen, appointments=[AppointmentInfo(source_file='appt.pdf', appointment_date='2026-12-15')])
    predicted = current_pipeline.predict(case)
    assert seen['review_country'] == 'belgium'
    assert predicted['hr.docx'] == {'doc_type': 'hr_letter', 'fields': {'employer_name': 'X Co', 'monthly_salary': '12000'}}
    assert predicted['appt.pdf']['fields'] == {'appointment_date': '2026-12-15'}


def test_no_network(monkeypatch, tmp_path):
    def blocked(*args, **kwargs):
        raise AssertionError('network call attempted')
    monkeypatch.setattr(httpx.Client, 'send', blocked)
    case = one_case(tmp_path, [('insurance', 'i.pdf')])
    fake_extraction(monkeypatch, [])
    assert current_pipeline.predict(case) == {}


def test_real_hotel_parser_output_maps_through(tmp_path):
    """Uses the existing parser on the existing test layout, so key names can't drift silently."""
    from tests.test_hotel_date_evidence import hotel_pdf
    (tmp_path / 'c1' / 'hotel').mkdir(parents=True)
    (tmp_path / 'c1' / 'hotel' / 'h.pdf').write_bytes(hotel_pdf())
    predicted = current_pipeline.predict(list_cases(tmp_path)[0])
    assert predicted['h.pdf']['fields'] == {'hotel_name': 'Example Hotel', 'check_in': '2026-11-21',
        'check_out': '2026-11-23', 'guest_name': 'Anna Tester', 'city': 'Madrid', 'nights': 2}

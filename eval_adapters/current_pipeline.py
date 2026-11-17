"""Today's local extraction (no network) mapped to canonical fields.

Only values the parsers accepted (status extracted/confirmed) are returned: a value left as
"needs verification" is silent in today's review, so it is scored as missing.
"""
from __future__ import annotations

import re
from datetime import date

from document_ingestion import normalize_uploads
from eval_cases import Case
from local_extraction import _text, _value, extract_local_documents

# local_results record category -> (canonical doc type, {parser key: canonical field})
KEY_MAP: dict[str, tuple[str, dict[str, str]]] = {
    'passport': ('passport', {key: key for key in (
        'surname', 'given_names', 'passport_number', 'date_of_birth', 'place_of_birth',
        'issue_date', 'expiry_date', 'national_id_number')}),
    'visa_form': ('application_form', {
        'applicant.surname': 'surname', 'applicant.given_names': 'given_names',
        'applicant.date_of_birth': 'date_of_birth', 'applicant.place_of_birth': 'place_of_birth',
        'travel_document.number': 'passport_number', 'travel_document.issue_date': 'passport_issue',
        'travel_document.expiry_date': 'passport_expiry', 'occupation.current': 'occupation',
        'employment_or_education.name': 'employer', 'journey.destination_member_states': 'destination_country',
        'journey.intended_arrival': 'intended_arrival', 'journey.intended_departure': 'intended_departure'}),
    'flight': ('flight_booking', {
        'traveller_name': 'passenger_name', 'origin_city': 'outbound_from', 'destination_city': 'outbound_to',
        'outbound_departure_date': 'outbound_date', 'outbound_departure_time': 'outbound_departure_time',
        'outbound_arrival_time': 'outbound_arrival_time', 'return_departure_date': 'return_date',
        'return_departure_time': 'return_departure_time'}),
    'hotel': ('hotel_booking', {
        'hotel_name': 'hotel_name', 'check_in_date': 'check_in', 'check_out_date': 'check_out',
        'reserved_for': 'guest_name'}),
    'national_id': ('national_id', {
        'holder.full_name': 'full_name', 'holder.full_id_number': 'national_id_number',
        'holder.date_of_birth': 'date_of_birth', 'holder.expiry_date': 'expiry_date'}),
    'employment': ('hr_letter', {
        'employee_name': 'employee_name', 'company_name': 'employer_name', 'job_title': 'job_title',
        'leave_start': 'leave_start', 'leave_end': 'leave_end', 'salary_currency': 'salary_currency'}),
}


def _hotel_city(location: str | None) -> str | None:
    """Same rule as local_extraction: exactly one known city named in the location line."""
    from validator import _SCHENGEN_CITIES
    cities = [city for city in _SCHENGEN_CITIES if re.search(r'\b' + re.escape(city) + r'\b', location or '', re.I)]
    return cities[0].title() if len(cities) == 1 else None


def _country(case: Case) -> str | None:
    if not case.files:
        return None
    path = case.files[0].path.parent.parent / 'country.txt'
    words = path.read_text('utf-8-sig').split() if path.exists() else []
    return words[0].casefold() if words else None


def predict(case: Case) -> dict:
    if not case.files:
        return {}
    uploaded: dict[str, list[tuple[str, bytes]]] = {}
    for item in case.files:
        uploaded.setdefault(item.category, []).append((item.path.name, item.path.read_bytes()))
    uploaded, _ = normalize_uploads(uploaded)
    data = extract_local_documents(uploaded, review_country=_country(case))
    originals = {item.path.name for item in case.files}

    def original(name: str) -> str | None:
        if name in originals:
            return name
        # Word/HTML/TIFF uploads are read from a local PDF copy named <original>.pdf.
        return name[:-4] if name.endswith('.pdf') and name[:-4] in originals else None

    predicted: dict[str, dict] = {}
    for record in data.local_results:
        name = original(record.get('source_file', ''))
        if name is None or record.get('category') not in KEY_MAP:
            continue
        doc_type, mapping = KEY_MAP[record['category']]
        fields = {}
        for key, target in mapping.items():
            value = _text(_value(record, key))
            if value not in (None, ''):
                fields[target] = value
        if record['category'] == 'employment':
            salary = _text(_value(record, 'net_salary')) or _text(_value(record, 'gross_salary'))
            if salary:
                fields['monthly_salary'] = salary
        if record['category'] == 'hotel':
            city = _hotel_city(_text(_value(record, 'location')))
            if city:
                fields['city'] = city
            if 'check_in' in fields and 'check_out' in fields:
                nights = (date.fromisoformat(fields['check_out']) - date.fromisoformat(fields['check_in'])).days
                if nights > 0:
                    fields['nights'] = nights
        if fields:
            predicted[name] = {'doc_type': doc_type, 'fields': fields}
    for appointment in data.appointments:
        name = original(appointment.source_file)
        if name and appointment.appointment_date:
            predicted[name] = {'doc_type': 'appointment_letter', 'fields': {'appointment_date': appointment.appointment_date}}
    return predicted

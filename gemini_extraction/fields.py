"""Canonical field names for every extractor, and how today's local parser records map onto them."""
from __future__ import annotations

import re
from datetime import date

from local_extraction import _text, _value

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
        'outbound_arrival_date': 'outbound_arrival_date', 'outbound_arrival_time': 'outbound_arrival_time', 'return_departure_date': 'return_date',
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


# Flight bookings often print only the airport. A code alone, or an airport name without its city, maps here.
_AIRPORTS = {'CDG': 'paris', 'ORY': 'paris', 'BVA': 'paris', 'charles de gaulle': 'paris', 'orly': 'paris',
             'FRA': 'frankfurt', 'MUC': 'munich', 'BER': 'berlin', 'HAM': 'hamburg', 'DUS': 'dusseldorf',
             'AMS': 'amsterdam', 'schiphol': 'amsterdam', 'MAD': 'madrid', 'barajas': 'madrid', 'BCN': 'barcelona',
             'FCO': 'rome', 'fiumicino': 'rome', 'CIA': 'rome', 'MXP': 'milan', 'malpensa': 'milan', 'LIN': 'milan',
             'VCE': 'venice', 'NAP': 'naples', 'VIE': 'vienna', 'BRU': 'brussels', 'zaventem': 'brussels',
             'ATH': 'athens', 'LIS': 'lisbon', 'OPO': 'porto', 'ZRH': 'zurich', 'GVA': 'geneva', 'CPH': 'copenhagen',
             'ARN': 'stockholm', 'OSL': 'oslo', 'HEL': 'helsinki', 'PRG': 'prague', 'WAW': 'warsaw', 'BUD': 'budapest',
             'NCE': 'nice', 'MRS': 'marseille', 'LYS': 'lyon', 'AGP': 'malaga', 'PMI': 'palma', 'MLA': 'valletta',
             'KEF': 'reykjavik'}


def resolve_city(location: str | None, keep_unknown: bool = False) -> str | None:
    """Exactly one known Schengen city named in the text, title-cased (same rule as local_extraction).

    keep_unknown returns the printed text when no single known city matches, so the existing
    unknown/non-Schengen city check can still see it.
    """
    from validator import _SCHENGEN_CITIES
    text = (location or '').strip()
    airport = _AIRPORTS.get(text.upper()) if re.fullmatch(r'[A-Za-z]{3}', text) else next(
        (city for name, city in _AIRPORTS.items() if not name.isupper() and re.search(r'\b' + name + r'\b', text, re.I)), None)
    if airport and airport in _SCHENGEN_CITIES and not re.search(r'\b' + airport + r'\b', text, re.I):
        text = f'{text} {airport}'
    cities = [city for city in _SCHENGEN_CITIES if re.search(r'\b' + re.escape(city) + r'\b', text, re.I)]
    if len(cities) == 1:
        return cities[0].title()
    return (location or None) if keep_unknown else None



def local_values(record: dict) -> tuple[str, dict[str, object]] | None:
    """(doc_type, {canonical field: value}) for one local_results record; only accepted values."""
    if record.get('category') not in KEY_MAP:
        return None
    doc_type, mapping = KEY_MAP[record['category']]
    fields: dict[str, object] = {}
    for key, target in mapping.items():
        value = _text(_value(record, key))
        if value not in (None, ''):
            fields[target] = value
    if record['category'] == 'employment':
        salary = _text(_value(record, 'net_salary')) or _text(_value(record, 'gross_salary'))
        if salary:
            fields['monthly_salary'] = salary
    if record['category'] == 'hotel':
        city = resolve_city(_text(_value(record, 'location')))
        if city:
            fields['city'] = city
        if 'check_in' in fields and 'check_out' in fields:
            try:
                nights = (date.fromisoformat(fields['check_out']) - date.fromisoformat(fields['check_in'])).days
            except ValueError:
                nights = 0
            if nights > 0:
                fields['nights'] = nights
    return doc_type, fields

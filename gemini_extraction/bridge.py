"""Validated Gemini readings fed into the existing review data, so every existing check runs on them.

High/medium values become 'extracted' and fill the summary models; low values become
'needs_verification' and stay out of the summary, exactly like an uncertain local reading.
"""
from __future__ import annotations

import re
from datetime import date

from extractor import (AppointmentInfo, BusinessInfo, DocumentAudit, EmploymentInfo, FlightInfo, HotelInfo,
                       IdentityEvidence, InsuranceInfo, NationalIDInfo, PassportInfo, SourceField, SupportingClaim,
                       SupportingDocument, VisaApplicationInfo, VisaDocumentExtraction)
from finance_review import BankStatement, TripCost

from .fields import local_values
from .validate import CheckedDocument

TEMPLATE_ID = 'gemini.v1'
# canonical doc type -> category used by the existing checks, evidence and guard
CATEGORY = {'passport': 'passport', 'application_form': 'visa_form', 'hotel_booking': 'hotel', 'flight_booking': 'flight',
            'insurance': 'insurance', 'hr_letter': 'employment', 'national_id': 'national_id',
            'bank_statement': 'bank_statement', 'appointment_letter': 'appointment', 'commercial_register': 'supporting',
            'sponsor_letter': 'supporting', 'family_record': 'supporting', 'old_visa': 'supporting',
            'refusal_letter': 'supporting', 'motivation_letter': 'cover_letter', 'travel_plan': 'travel_plan'}
# canonical field -> summary attribute name (what validator/guard/evidence look up)
SUMMARY = {
    'passport': {'surname': 'surname', 'given_names': 'given_names', 'passport_number': 'passport_number',
                 'nationality': 'nationality', 'sex': 'gender', 'date_of_birth': 'date_of_birth',
                 'place_of_birth': 'place_of_birth', 'issue_date': 'passport_issue', 'expiry_date': 'passport_expiry',
                 'national_id_number': 'national_id_number'},
    'application_form': {'surname': 'surname', 'given_names': 'given_names', 'date_of_birth': 'date_of_birth',
                         'place_of_birth': 'place_of_birth', 'passport_number': 'passport_number',
                         'passport_issue': 'passport_issue', 'passport_expiry': 'passport_expiry',
                         'destination_country': 'destination_country', 'intended_arrival': 'intended_arrival',
                         'intended_departure': 'intended_departure', 'occupation': 'occupation', 'employer': 'employer_name'},
    'flight_booking': {'passenger_name': 'passenger_name', 'booking_reference': 'booking_reference',
                       'outbound_date': 'departure_date', 'return_date': 'return_date', 'outbound_from': 'departure_city',
                       'outbound_to': 'destination_city', 'outbound_arrival_time': 'arrival_time',
                       'return_departure_time': 'return_departure_time'},
    'hotel_booking': {'guest_name': 'guest_name', 'hotel_name': 'hotel_name', 'city': 'city', 'check_in': 'check_in_date',
                      'check_out': 'check_out_date', 'booking_reference': 'booking_reference'},
    'insurance': {'insured_name': 'insured_name', 'passport_number': 'insured_passport_number',
                  'policy_number': 'policy_number', 'valid_from': 'valid_from', 'valid_until': 'valid_until'},
    'hr_letter': {'employer_name': 'employer_name', 'job_title': 'job_title', 'leave_start': 'approved_leave_start',
                  'leave_end': 'approved_leave_end'},
    'national_id': {'full_name': 'full_name', 'national_id_number': 'id_number', 'expiry_date': 'expiry_date'},
}
NAME_FIELD = {'passport': 'full_name', 'application_form': 'applicant_name', 'flight_booking': 'passenger_name',
              'hotel_booking': 'guest_name', 'insurance': 'insured_name', 'national_id': 'full_name'}
IDENTITY_DOC = {'passport', 'visa_form', 'hotel', 'flight', 'insurance', 'national_id', 'employment', 'supporting'}
# Supporting claims: (canonical field -> (claim field name, subject role)). Old visas carry an OLD passport number.
CLAIMS = {
    'sponsor_letter': {'sponsor_name': ('full_name', 'other'), 'applicant_name': ('full_name', 'applicant'),
                       'relationship': ('relationship', 'other'), 'sponsor_id_number': ('sponsor_id_number', 'other')},
    'family_record': {'holder_name': ('full_name', 'applicant'), 'spouse_name': ('spouse_name', 'relative'),
                      'children_count': ('children_count', 'applicant'), 'marriage_date': ('marriage_date', 'applicant')},
    'old_visa': {'holder_name': ('full_name', 'applicant'), 'passport_number': ('old_passport_number', 'applicant'),
                 'country': ('visa_country', 'applicant'), 'valid_from': ('visa_valid_from', 'applicant'),
                 'valid_until': ('visa_valid_until', 'applicant')},
    'refusal_letter': {'applicant_name': ('full_name', 'applicant'), 'country': ('refusal_country', 'applicant'),
                       'refusal_date': ('refusal_date', 'applicant'), 'reasons': ('refusal_reasons', 'applicant')},
    'commercial_register': {'company_name': ('company_name', 'applicant'), 'owner_name': ('full_name', 'applicant'),
                            'registration_number': ('registration_number', 'applicant'), 'activity': ('activity', 'applicant')},
}
NARRATIVE = {'motivation_letter', 'travel_plan'}


def _status(field) -> str:
    return 'needs_verification' if field.confidence == 'low' else 'extracted'


def _good(doc: CheckedDocument, name: str):
    """Comparable value for the summary: ISO dates, normalized IDs; None when missing or low."""
    field = doc.fields.get(name)
    if field is None or field.confidence == 'low' or field.value is None:
        return None
    from truth_schema import FIELDS
    kind = FIELDS[doc.doc_type][name]
    return field.normalized if kind in ('date', 'id', 'int') else str(field.value).strip()


def _full_name(doc: CheckedDocument):
    given, surname = _good(doc, 'given_names'), _good(doc, 'surname')
    return ' '.join(part for part in (given, surname) if part) or None if given and surname else None


def _summary_values(doc: CheckedDocument) -> dict:
    values = {target: _good(doc, name) for name, target in SUMMARY.get(doc.doc_type, {}).items()}
    if doc.doc_type in ('passport', 'application_form'):
        values[NAME_FIELD[doc.doc_type]] = _full_name(doc)
    return values


def _target_states(doc: CheckedDocument) -> dict:
    states = {target: _status(doc.fields[name]) if name in doc.fields else 'unverified'
              for name, target in SUMMARY.get(doc.doc_type, {}).items()}
    if doc.doc_type in ('passport', 'application_form'):
        parts = [states.get('given_names'), states.get('surname')]
        states[NAME_FIELD[doc.doc_type]] = 'extracted' if all(state == 'extracted' for state in parts) else 'unverified'
        if doc.doc_type == 'passport':
            states['applicant_name'] = states['full_name']
    return states


def _record(doc: CheckedDocument) -> dict:
    fields = {name: dict(value=field.value, normalized_value=field.normalized, status=_status(field),
                         confidence=field.confidence, reasons=field.reasons,
                         sources=[dict(source_file=doc.filename, page=field.page, text=field.quote or field.value or '',
                                       region_normalized=field.box)])
              for name, field in doc.fields.items()}
    status = 'extracted' if fields and all(field['status'] == 'extracted' for field in fields.values()) else 'needs_verification'
    return dict(category=CATEGORY[doc.doc_type], doc_type=doc.doc_type, doc_key=doc.doc_key, source_file=doc.filename,
                template_id=TEMPLATE_ID, status=status, pages=list(doc.pages), fields=fields,
                target_states=_target_states(doc), limitations=[])


def _newest(passports: list[CheckedDocument]) -> CheckedDocument:
    return max(passports, key=lambda doc: (_good(doc, 'issue_date') or '', _good(doc, 'expiry_date') or ''))


def _hotel_city(value: str | None) -> str | None:
    from validator import _SCHENGEN_CITIES
    if not value:
        return None
    cities = [city for city in _SCHENGEN_CITIES if re.search(r'\b' + re.escape(city) + r'\b', value, re.I)]
    return cities[0].title() if len(cities) == 1 else value


def _money(value) -> float | None:
    from extraction_eval import normalize
    normalized = normalize('money', value)
    return float(normalized) if normalized is not None else None


def _hotels(doc: CheckedDocument) -> list[HotelInfo]:
    values = _summary_values(doc)
    values['city'] = _hotel_city(values.get('city'))
    stays = doc.extras.get('stays') or []
    if len(stays) <= 1:
        return [HotelInfo(**values)]
    from extraction_eval import normalize
    # Several bookings in one file: dates per stay; still subject to local parsing of each date.
    return [HotelInfo(guest_name=values.get('guest_name'), hotel_name=stay.get('hotel_name'),
                      city=_hotel_city(stay.get('city')), check_in_date=normalize('date', stay.get('check_in')),
                      check_out_date=normalize('date', stay.get('check_out'))) for stay in stays]


def _summarize_stays(data: VisaDocumentExtraction):
    """Same rules as local_extraction: nights per known Schengen city, a unique winner only."""
    from validator import _SCHENGEN_CITIES, _parse_date
    nights: dict[str, int] = {}
    for hotel in data.hotel:
        country = _SCHENGEN_CITIES.get((hotel.city or '').casefold())
        start, end = _parse_date(hotel.check_in_date), _parse_date(hotel.check_out_date)
        if country and start and end and end > start:
            nights[country] = nights.get(country, 0) + (end - start).days
    data.total_nights_per_country = nights or None
    winners = [country for country, count in nights.items() if count == max(nights.values())] if nights else []
    data.main_schengen_destination = winners[0] if len(winners) == 1 else None
    data.travel_cities = list(dict.fromkeys([city for city in [data.flight.destination_city] + [h.city for h in data.hotel] if city]))


def _identity(doc: CheckedDocument, category: str) -> IdentityEvidence | None:
    if category not in IDENTITY_DOC or doc.doc_type in CLAIMS:
        return None
    values = _summary_values(doc)
    name = values.get(NAME_FIELD.get(doc.doc_type, ''), None) or _good(doc, 'employee_name')
    return IdentityEvidence(document=category, source_file=doc.filename, page=doc.pages[0], full_name=name,
                            given_names=values.get('given_names'), surname=values.get('surname'),
                            passport_number=values.get('passport_number') or values.get('insured_passport_number'),
                            date_of_birth=values.get('date_of_birth'), passport_issue=values.get('passport_issue'),
                            passport_expiry=values.get('passport_expiry'),
                            national_id_number=values.get('national_id_number') or values.get('id_number'),
                            national_id_expiry=values.get('expiry_date') if doc.doc_type == 'national_id' else None)


def _evidence(doc: CheckedDocument, category: str) -> list[SourceField]:
    rows = []
    names = SUMMARY.get(doc.doc_type, {})
    for name, field in doc.fields.items():
        if field.confidence == 'low' or field.value is None or not field.page:
            continue
        rows.append(SourceField(document=category, source_file=doc.filename, page=field.page,
                                field_name=names.get(name, name), value=_good(doc, name) or str(field.value),
                                text=field.quote or str(field.value), box=field.box, local_source=True))
    return rows


def _replace_local(data: VisaDocumentExtraction, files: set[str]):
    data.local_results = [record for record in data.local_results if record.get('source_file') not in files]
    data.document_audits = [audit for audit in data.document_audits if audit.source_file not in files]
    data.identity_evidence = [row for row in data.identity_evidence if row.source_file not in files]
    data.evidence_locations = [row for row in data.evidence_locations if row.source_file not in files]
    data.supporting_documents = [row for row in data.supporting_documents if row.source_file not in files]
    data.appointments = [row for row in data.appointments if row.source_file not in files]
    data.review_limitations = [note for note in data.review_limitations if not any(note.startswith(name + ':') for name in files)]


def _remaining_local_hotels(data: VisaDocumentExtraction) -> list[HotelInfo]:
    hotels = []
    for record in data.local_results:
        mapped = local_values(record)
        if mapped and mapped[0] == 'hotel_booking':
            values = mapped[1]
            hotels.append(HotelInfo(guest_name=values.get('guest_name'), hotel_name=values.get('hotel_name'),
                                    city=values.get('city'), check_in_date=values.get('check_in'),
                                    check_out_date=values.get('check_out')))
    return hotels


def apply(data: VisaDocumentExtraction, docs: list[CheckedDocument]) -> VisaDocumentExtraction:
    if not docs:
        return data
    files = {doc.filename for doc in docs}
    _replace_local(data, files)
    by_type: dict[str, list[CheckedDocument]] = {}
    for doc in docs:
        by_type.setdefault(doc.doc_type, []).append(doc)
        category = CATEGORY[doc.doc_type]
        if doc.doc_type not in NARRATIVE:
            data.local_results.append(_record(doc))
            data.evidence_locations += _evidence(doc, category)
            if (identity := _identity(doc, category)) is not None:
                data.identity_evidence.append(identity)
        if category not in data.detected_documents:
            data.detected_documents.append(category)
    _summaries(data, by_type)
    _audits(data, docs)
    return data


def _summaries(data: VisaDocumentExtraction, by_type: dict[str, list[CheckedDocument]]):
    if by_type.get('passport'):
        newest = _newest(by_type['passport'])
        data.passport = PassportInfo(**_summary_values(newest))
        data.review_limitations = [note for note in data.review_limitations if not note.startswith('Multiple passport')]
    for doc_type, attribute, model in (('application_form', 'visa_form', VisaApplicationInfo),
                                       ('flight_booking', 'flight', FlightInfo), ('insurance', 'insurance', InsuranceInfo),
                                       ('national_id', 'national_id', NationalIDInfo)):
        entries = by_type.get(doc_type, [])
        if len(entries) > 1:
            data.review_limitations.append(f'Multiple {attribute} documents were supplied; confirm the current authoritative version. No summary version was selected.')
            setattr(data, attribute, model())
        elif entries:
            values = _summary_values(entries[0])
            if doc_type == 'national_id':
                values['present'] = True
            if doc_type == 'insurance':
                values['coverage_amount_eur'] = _coverage_eur(data, entries[0])
            setattr(data, attribute, model(**values))
    # Rebuilt every time: a file Gemini re-read must not leave a stale local hotel behind.
    data.hotel = _remaining_local_hotels(data) + [hotel for doc in by_type.get('hotel_booking', []) for hotel in _hotels(doc)]
    if by_type.get('hotel_booking'):
        for doc in by_type['hotel_booking']:
            price, currency = _money(_good(doc, 'total_price')), _good(doc, 'currency')
            field = doc.fields.get('total_price')
            if price is not None and currency and field:
                data.trip_costs.append(TripCost(category='hotel', source_file=doc.filename, page=field.page or doc.pages[0],
                                                amount=price, currency=currency.upper()[:3], quote=field.quote or str(field.value)))
    if by_type.get('hr_letter'):
        doc = by_type['hr_letter'][0]
        values = _summary_values(doc)
        salary, currency = _good(doc, 'monthly_salary'), _good(doc, 'salary_currency')
        data.employment = EmploymentInfo(**values, monthly_salary=' '.join(v for v in (salary, currency) if v) or None,
                                         leave_approval_confirmed=True if _good(doc, 'leave_approved') else None,
                                         evidence_type='employment')
    for doc in by_type.get('bank_statement', []):
        field = doc.fields.get('closing_balance')
        balance = _money(_good(doc, 'closing_balance'))
        if field and balance is not None:
            data.bank_statements.append(BankStatement(source_file=doc.filename, page=field.page or doc.pages[-1],
                holder_name=_good(doc, 'holder_name'), owner_role='applicant' if _good(doc, 'holder_name') else 'unknown',
                balance=balance, currency=(_good(doc, 'currency') or '').upper()[:3] or None, balance_type='closing',
                statement_date=_good(doc, 'period_end'), quote=field.quote or str(field.value)))
    for doc in by_type.get('appointment_letter', []):
        data.appointments.append(AppointmentInfo(source_file=doc.filename, page=doc.pages[0],
            appointment_date=_good(doc, 'appointment_date'), appointment_time=_good(doc, 'appointment_time'),
            applicant_name=_good(doc, 'applicant_name'),
            text=(doc.fields['appointment_date'].quote if 'appointment_date' in doc.fields else None)))
    if by_type.get('commercial_register'):
        doc = by_type['commercial_register'][0]
        data.business = BusinessInfo(company_name=_good(doc, 'company_name'), field_of_work=_good(doc, 'activity'))
    for doc_type, mapping in CLAIMS.items():
        for doc in by_type.get(doc_type, []):
            claims = [SupportingClaim(field_name=claim, value=_good(doc, name) if doc.fields[name].confidence != 'low' else None,
                                      page=doc.fields[name].page, quote=doc.fields[name].quote, subject_role=role,
                                      assessment='unverified')
                      for name, (claim, role) in mapping.items() if name in doc.fields]
            data.supporting_documents.append(SupportingDocument(source_file=doc.filename,
                document_type=doc_type.replace('_', ' '), summary='Read by Gemini; values checked locally.', claims=claims))
    _summarize_stays(data)


def _coverage_eur(data: VisaDocumentExtraction, doc: CheckedDocument) -> float | None:
    amount, currency = _money(_good(doc, 'coverage_amount')), (_good(doc, 'currency') or '').upper()
    raw = str(doc.fields['coverage_amount'].value) if 'coverage_amount' in doc.fields else ''
    if amount is None:
        return None
    if currency in ('EUR', 'EURO', 'EUROS') or '€' in raw:
        return amount
    data.review_limitations.append(f'{doc.filename}: insurance coverage is printed in {currency or "an unstated currency"}, '
                                   'not euros; check it against the EUR 30,000 minimum manually.')
    return None


def _audits(data: VisaDocumentExtraction, docs: list[CheckedDocument]):
    by_file: dict[str, list[CheckedDocument]] = {}
    for doc in docs:
        by_file.setdefault(doc.filename, []).append(doc)
    for filename, entries in by_file.items():
        pages = sorted({page for doc in entries for page in doc.pages})
        low = [f'{doc.doc_type}.{name}: {"; ".join(field.reasons)}' for doc in entries
               for name, field in doc.fields.items() if field.confidence == 'low']
        data.document_audits.append(DocumentAudit(source_file=filename,
            document_types=list(dict.fromkeys(CATEGORY[doc.doc_type] for doc in entries)), pages_read=pages,
            readability='readable', uncertainties=low,
            summary=f'Read by Gemini ({", ".join(doc.doc_type for doc in entries)}); every value checked locally.'))

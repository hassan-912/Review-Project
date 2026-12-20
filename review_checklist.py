"""What the review covered: each uploaded document, what is not in the file, and each comparison.

Facts only. "Missing" means the client file has no such document; it does not claim the embassy requires it.
"""
from __future__ import annotations

import re

from truth_schema import SLOT_DOC_TYPES
from uploads import BUSINESS_UPLOAD_SLOTS, CATEGORIES, USA_CATEGORIES

READ = ('extracted', 'confirmed')
_NAMES = {'surname', 'given_names', 'full_name', 'applicant_name', 'passenger_name', 'guest_name', 'insured_name',
          'holder_name', 'employee_name', 'traveller_name', 'reserved_for'}
# check -> (fields compared, pattern of the findings that belong to it)
_CHECKS = {
    'names': (_NAMES, r'name$|^name|names$'),
    'passport_number': ({'passport_number', 'insured_passport_number'}, r'passport_number'),
    'birth_date': ({'date_of_birth', 'birth_date'}, r'birth'),
    'national_id': ({'national_id_number'}, r'national_id'),
    'passport_dates': ({'passport_issue', 'passport_expiry', 'expiry_date', 'issue_date'}, r'^passport_(issue|expiry)'),
    'insurance': ({'valid_from', 'valid_until'}, r'^valid_|coverage_amount'),
    'leave': ({'leave_start', 'leave_end', 'approved_leave_start', 'approved_leave_end'}, r'leave'),
    'trip_dates': ({'intended_arrival', 'intended_departure', 'outbound_date', 'return_date', 'departure_date', 'check_in',
                    'check_out', 'check_in_date', 'check_out_date', 'arrival', 'departure'},
                   r'intended_|departure|return_date|check_(in|out)|travel_date|coverage_gap|travel_plan_coverage|^(arrival|start_date|end_date)'),
    'hotel': ({'hotel_name'}, r'hotel'),
    'destination': ({'destination_country', 'city', 'cities', 'outbound_to', 'destination_city'}, r'destination|cit(y|ies)'),
    'employment': ({'employer', 'employer_name', 'occupation', 'job_title'}, r'employ|job|occupation|^hr\.'),
}
# One document plus the trip dates is enough for these; the others need the same fact in two documents.
_KINDS = {'passport_dates': ('passport', 'application_form', 'visa_form')}
_AGAINST_TRIP = {'insurance', 'leave'}
# Names of companies and hotels are not the client's name.
_ORDER = ('hotel', 'employment')


def _check_of(field: str) -> str | None:
    for name in (*_ORDER, *(key for key in _CHECKS if key not in _ORDER)):
        if name == 'employment' and 'leave' in field or name == 'hotel' and 'coverage_gap' in field:
            continue
        if re.search(_CHECKS[name][1], field):
            return name
    return None


def _records(extraction):
    for record in extraction.local_results:
        if not record.get('superseded'):
            fields = {name: field for name, field in (record.get('fields') or {}).items()
                      if isinstance(field, dict) and field.get('value') not in (None, '')}
            yield record, record.get('doc_type') or record.get('category'), fields


def _letters(result):
    """The letter and the travel plan are kept with the Gemini reading, not with the local records."""
    for doc in (result.get('gemini_extraction') or {}).get('documents') or []:
        if doc.get('doc_type') in ('motivation_letter', 'travel_plan'):
            yield doc


def _original_name(name: str) -> str:
    """A Word file is converted to PDF for reading; staff know it by its own name."""
    return re.sub(r'(\.(?:docx?|txt|html?|rtf|odt))\.pdf$', r'\1', name, flags=re.I)


def _documents(result):
    from validator import employment_applies
    cards = CATEGORIES + (BUSINESS_UPLOAD_SLOTS if result.get('trip_type') == 'business' else ())
    found, kinds = {}, set()
    for record, kind, fields in _records(result['extraction']):
        if fields:
            found.setdefault(record.get('source_file'), record.get('category'))
            kinds |= {kind, record.get('category')}
    found.update({doc['filename']: None for doc in _letters(result)})
    groups = {}
    for slot, files in (result.get('source_files') or {}).items():
        for name, _ in files:
            # Grouped by what the paper is, even when it was uploaded in another box.
            category = found.get(name) if found.get(name) in cards else slot
            groups.setdefault(category, []).append((_original_name(name), 'reviewed' if name in found else 'not_read'))
    missing = [category for category in cards if category not in groups and category != 'supporting'
               and not {category, *SLOT_DOC_TYPES[category][:1]} & kinds
               and (category != 'employment' or employment_applies(result['extraction']))]
    return [dict(category=category, files=groups[category]) for category in cards if category in groups], missing


def _schengen_checks(result):
    values = {}
    for record, kind, fields in _records(result['extraction']):
        for name, field in fields.items():
            for check, (wanted, _) in _CHECKS.items():
                allowed = _KINDS.get(check)
                if name in wanted and kind != 'old_visa' and (allowed is None or kind in allowed):
                    values.setdefault(check, {}).setdefault(kind, []).append(field.get('status') in READ)
    for doc in _letters(result):
        for check, (wanted, _) in _CHECKS.items():
            if check not in _KINDS:
                sure = [field.get('confidence') != 'low' for name, field in doc['fields'].items() if name in wanted and field.get('value')]
                if sure:
                    values.setdefault(check, {}).setdefault(doc['doc_type'], []).extend(sure)
    scored, unsure, other = set(), set(), []
    for issue in result['issues']:
        check = _check_of(issue.field_name)
        if issue.affects_score:
            scored.add(check)
            if check is None:
                other.append(issue)
        else:
            unsure.add(check)
    trip = bool(values.get('trip_dates'))
    rows = []
    for check in _CHECKS:
        kinds = values.get(check, {})
        enough = len(kinds) > 1 or bool(kinds) and check in _AGAINST_TRIP and trip
        if check in scored:
            state = 'fix'
        elif not enough:
            state = 'not_checked'
        elif check in unsure or sum(any(sure) for sure in kinds.values()) < min(2, len(kinds)):
            state = 'verify'
        else:
            state = 'ok'
        rows.append(dict(check=check, state=state))
    return rows + [dict(issue=issue, state='fix') for issue in other]


def _usa_checks(result):
    states = {}
    for check in result['usa_checks']:
        state = {'match': 'ok', 'mismatch': 'fix'}.get(check['status'], 'verify')
        if check['field'] == 'document_coverage':
            continue
        states.setdefault(check['field'], []).append(state)
    return [dict(field=field, state=next(state for state in ('fix', 'verify', 'ok') if state in found))
            for field, found in states.items()]


def build_checklist(result: dict) -> dict:
    if result.get('visa_program') == 'usa':
        groups = {}
        for doc in result['usa_documents']:
            read = any(isinstance(field, dict) and field.get('value') not in (None, '') for field in (doc.get('fields') or {}).values())
            groups.setdefault(doc['category'], []).append((_original_name(doc['source_file']), 'reviewed' if read else 'not_read'))
        # An invited guest stays with the host, so no hotel booking is expected.
        missing = [key for key in USA_CATEGORIES if key not in groups and not (key == 'hotel' and 'invitation' in groups)]
        return dict(documents=[dict(category=key, files=files) for key, files in groups.items()], missing=missing,
                    checks=_usa_checks(result))
    from gemini_extraction.service import incomplete
    documents, missing = _documents(result)
    return dict(documents=documents, missing=missing, checks=_schengen_checks(result), incomplete=incomplete(result.get('gemini_extraction')))

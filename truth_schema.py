"""Canonical fields per document type, shared by staff answer sheets and every extractor.

Kinds decide how values are normalized before comparison (see extraction_eval.normalize).
"""
from __future__ import annotations

DOC_TYPES = (
    'passport', 'national_id', 'application_form', 'hotel_booking', 'flight_booking',
    'insurance', 'bank_statement', 'hr_letter', 'commercial_register', 'sponsor_letter',
    'family_record', 'old_visa', 'refusal_letter', 'motivation_letter', 'travel_plan', 'appointment_letter',
    'business_invitation', 'company_statement',
)

_PERSON = {'surname': 'name', 'given_names': 'name'}

FIELDS: dict[str, dict[str, str]] = {
    'passport': {**_PERSON, 'passport_number': 'id', 'nationality': 'text', 'sex': 'text',
                 'date_of_birth': 'date', 'place_of_birth': 'text', 'issue_date': 'date',
                 'expiry_date': 'date', 'national_id_number': 'id'},
    'national_id': {'full_name': 'name', 'national_id_number': 'id', 'date_of_birth': 'date',
                    'expiry_date': 'date'},
    'application_form': {**_PERSON, 'date_of_birth': 'date', 'place_of_birth': 'text',
                         'passport_number': 'id', 'passport_issue': 'date', 'passport_expiry': 'date',
                         'destination_country': 'text', 'intended_arrival': 'date',
                         'intended_departure': 'date', 'occupation': 'text', 'employer': 'text',
                         'marital_status': 'text', 'travel_purpose': 'text'},
    'hotel_booking': {'guest_name': 'name', 'hotel_name': 'text', 'city': 'text', 'check_in': 'date',
                      'check_out': 'date', 'nights': 'int', 'total_price': 'money', 'currency': 'text',
                      'booking_reference': 'id'},
    'flight_booking': {'passenger_name': 'name', 'booking_reference': 'id', 'outbound_date': 'date',
                       'outbound_from': 'text', 'outbound_to': 'text', 'outbound_departure_time': 'text',
                       'outbound_arrival_date': 'date', 'outbound_arrival_time': 'text', 'return_date': 'date', 'return_from': 'text',
                       'return_to': 'text', 'return_departure_time': 'text'},
    'insurance': {'insured_name': 'name', 'passport_number': 'id', 'policy_number': 'id',
                  'valid_from': 'date', 'valid_until': 'date', 'coverage_amount': 'money', 'currency': 'text'},
    'bank_statement': {'holder_name': 'name', 'account_number': 'id', 'currency': 'text',
                       'period_start': 'date', 'period_end': 'date', 'opening_balance': 'money',
                       'closing_balance': 'money', 'total_credits': 'money', 'total_debits': 'money',
                       'largest_credit_date': 'date', 'largest_credit_amount': 'money'},
    'hr_letter': {'employee_name': 'name', 'employer_name': 'text', 'job_title': 'text', 'hire_date': 'date',
                  'monthly_salary': 'money', 'salary_currency': 'text', 'leave_start': 'date', 'leave_end': 'date',
                  'leave_approved': 'text'},
    'commercial_register': {'company_name': 'text', 'owner_name': 'name', 'registration_number': 'id',
                            'activity': 'text', 'issue_date': 'date', 'expiry_date': 'date'},
    'sponsor_letter': {'sponsor_name': 'name', 'relationship': 'text', 'applicant_name': 'name',
                       'sponsor_id_number': 'id'},
    'family_record': {'holder_name': 'name', 'spouse_name': 'name', 'children_count': 'int',
                      'marriage_date': 'date'},
    'old_visa': {'holder_name': 'name', 'passport_number': 'id', 'country': 'text', 'visa_number': 'id',
                 'valid_from': 'date', 'valid_until': 'date'},
    'refusal_letter': {'applicant_name': 'name', 'country': 'text', 'refusal_date': 'date', 'reasons': 'text'},
    'motivation_letter': {'applicant_name': 'name', 'destination_country': 'text', 'arrival': 'date',
                          'departure': 'date', 'purpose': 'text', 'hotel_name': 'text'},
    'travel_plan': {'arrival': 'date', 'departure': 'date', 'cities': 'text', 'hotel_name': 'text'},
    'appointment_letter': {'applicant_name': 'name', 'appointment_date': 'date', 'appointment_time': 'text'},
    # Business trips (EU list for Egypt, section 2): the inviting company abroad, then the sending company at home.
    'business_invitation': {'inviting_company': 'text', 'company_address': 'text', 'company_city': 'text',
                            'company_country': 'text', 'contact_person': 'name', 'signer_name': 'name',
                            'signer_position': 'text', 'applicant_name': 'name', 'applicant_position': 'text',
                            'nature_of_business': 'text', 'purpose': 'text', 'visit_start': 'date',
                            'visit_end': 'date', 'cost_bearer': 'text', 'letter_date': 'date'},
    'company_statement': {'company_name': 'text', 'company_address': 'text', 'contact_person': 'name',
                          'signer_name': 'name', 'signer_position': 'text', 'employee_name': 'name',
                          'job_title': 'text', 'monthly_salary': 'money', 'salary_currency': 'text',
                          'hire_date': 'date', 'years_employed': 'int', 'contract_type': 'text',
                          'purpose': 'text', 'cost_bearer': 'text', 'letter_date': 'date'},
}

# Upload slot -> likely document types; the first entry is the default guess on answer sheets.
SLOT_DOC_TYPES: dict[str, tuple[str, ...]] = {
    'passport': ('passport', 'old_visa'),
    'visa_form': ('application_form',),
    'cover_letter': ('motivation_letter', 'sponsor_letter'),
    'hotel': ('hotel_booking',),
    'flight': ('flight_booking',),
    'insurance': ('insurance',),
    'employment': ('hr_letter', 'commercial_register'),
    'travel_plan': ('travel_plan',),
    'bank_statement': ('bank_statement',),
    'appointment': ('appointment_letter',),
    'supporting': ('national_id', 'commercial_register', 'sponsor_letter', 'family_record',
                   'old_visa', 'refusal_letter', 'bank_statement', 'business_invitation', 'company_statement'),
    'business_invitation': ('business_invitation',),
    'company_statement': ('company_statement',),
}

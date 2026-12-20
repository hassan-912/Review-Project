"""Schengen Business checks B1-B9 (docs/architecture.md). Exact comparisons in code; nothing here asks the AI.

Source of the required contents: EU list of supporting documents for applicants in Egypt,
C(2023) 2743 annex, section 2 (checked 19 December 2026).
Must fix = scored HIGH (CRITICAL for names). Should fix = scored MEDIUM. Verify = LOW, not scored.
A value Gemini was unsure about can only ever give a Verify finding.
"""
from __future__ import annotations

import re

from validator import Severity, ValidationIssue, _names_match, _parse_date, _SCHENGEN_CITIES, country_key

INVITATION, STATEMENT = 'business_invitation', 'company_statement'
_LETTER = {INVITATION: ('Business invitation', 'دعوة العمل'), STATEMENT: ('Employer statement', 'خطاب جهة العمل')}
INVITATION_REQUIRED = ('company_address', 'contact_person', 'signer_name', 'signer_position', 'nature_of_business',
                       'purpose', 'visit_start', 'visit_end', 'cost_bearer')
STATEMENT_REQUIRED = ('company_address', 'contact_person', 'signer_name', 'signer_position', 'employee_name', 'job_title',
                      'monthly_salary', 'purpose', 'contract_type', 'cost_bearer')
# Legal forms and filler words: "Synthetic Trading Co." and "SYNTHETIC TRADING COMPANY S.A.E." are one company.
_LEGAL = {'co', 'company', 'companies', 'corp', 'corporation', 'inc', 'llc', 'ltd', 'limited', 'sae', 's', 'a', 'e',
          'gmbh', 'ag', 'sa', 'sarl', 'srl', 'spa', 'bv', 'nv', 'for', 'and', 'the', 'of', 'group', 'شركة', 'ش', 'م', 'لل'}
# Who pays, judged separately for each letter: "we" means the host in the invitation, the employer in the statement.
_APPLICANT = r"own expense|himself|herself|personal(ly)? fund|applicant (will )?(bear|pay|cover)|نفقته الخاصة|على حسابه"
_PAYER = {
    INVITATION: {'sender': r"employer|sending company|his company|her company|جهة عمله|صاحب العمل|الشركة المرسلة",
                 'host': r"\b(we|our|us)\b|inviting company|\bhost|على نفقتنا|الشركة (الداعية|المضيفة)",
                 'applicant': _APPLICANT},
    STATEMENT: {'host': r"inviting|\bhost|الداعية|المضيفة",
                'sender': r"\b(we|our|us)\b|employer|شركتنا|على نفقة الشركة",
                'applicant': _APPLICANT},
}

_TEXT = {
    'business.visit_dates': ('Visit dates fall outside the trip', 'تواريخ الزيارة خارج فترة الرحلة',
        'The visit must fall within the trip on the form and the flight. Confirm the real dates, then have the inviting company reissue the invitation or correct the bookings and form.',
        'يجب أن تقع الزيارة داخل فترة الرحلة في الاستمارة والطيران. تأكد من التواريخ الصحيحة ثم اطلب من الشركة الداعية إعادة إصدار الدعوة أو صحّح الحجوزات والاستمارة.'),
    'business.applicant_name': ("Applicant's name differs from the passport", 'اسم مقدم الطلب يختلف عن الجواز',
        'The letter must spell the name exactly as in the passport. Ask the company that issued it to reissue it.',
        'يجب كتابة الاسم في الخطاب كما في الجواز تمامًا. اطلب من الجهة المصدرة إعادة إصداره.'),
    'business.job_title': ('Job title differs from the HR letter', 'المسمى الوظيفي يختلف عن خطاب الموارد البشرية',
        'Confirm the real position with the employer, then have the wrong letter reissued.',
        'تأكد من المسمى الصحيح مع جهة العمل ثم أعد إصدار الخطاب الخاطئ.'),
    'business.employer': ('Company differs from the HR letter', 'اسم الشركة يختلف عن خطاب الموارد البشرية',
        'The statement must come from the employer named in the HR letter. Confirm which company employs the applicant.',
        'يجب أن يصدر الخطاب من جهة العمل المذكورة في خطاب الموارد البشرية. تأكد من الشركة التي يعمل بها مقدم الطلب.'),
    'business.cost_bearer': ('The letters disagree on who pays', 'الخطابان مختلفان في من يتحمل التكاليف',
        'Both letters must name the same payer for travel and stay. Confirm who pays, then have the wrong letter reissued.',
        'يجب أن يذكر الخطابان نفس الجهة التي تتحمل تكاليف السفر والإقامة. تأكد من الجهة ثم أعد إصدار الخطاب الخاطئ.'),
    'business.host_country': ('Host company is not in the main destination', 'الشركة الداعية ليست في الوجهة الرئيسية',
        'The application goes to the country of the main destination. Confirm where the meetings take place and correct the form if needed.',
        'يُقدَّم الطلب لدولة الوجهة الرئيسية. تأكد من مكان الاجتماعات وصحّح الاستمارة إذا لزم الأمر.'),
    'business.invitation_contents': ('Invitation is missing required details', 'الدعوة تنقصها بيانات مطلوبة',
        'The EU list asks the invitation for these details. Ask the inviting company to reissue it with them.',
        'تطلب القائمة الأوروبية هذه البيانات في الدعوة. اطلب من الشركة الداعية إعادة إصدارها متضمنة إياها.'),
    'business.statement_contents': ('Employer statement is missing required details', 'خطاب جهة العمل تنقصه بيانات مطلوبة',
        'The EU list asks the statement for these details. Ask the employer to reissue it with them.',
        'تطلب القائمة الأوروبية هذه البيانات في الخطاب. اطلب من جهة العمل إعادة إصداره متضمنًا إياها.'),
    'business.stamp_signature': ('Stamp or signature not seen', 'لم يظهر الختم أو التوقيع',
        'Check the original: both letters must be stamped and signed.',
        'راجع الأصل: يجب أن يكون الخطابان مختومين وموقعين.'),
    'business.register_company': ('Registry is for another company', 'السجل التجاري لشركة أخرى',
        'Provide the commercial registry of the company that sends the applicant.',
        'قدّم السجل التجاري للشركة التي ترسل مقدم الطلب.'),
    'business.register_expiry': ('Registry expires before the trip ends', 'السجل التجاري ينتهي قبل نهاية الرحلة',
        'Provide a renewed commercial registry.', 'قدّم سجلًا تجاريًا مجددًا.'),
    'business.salary': ('Salary differs from the HR letter', 'الراتب يختلف عن خطاب الموارد البشرية',
        'Confirm the real salary with the employer, then have the wrong letter reissued.',
        'تأكد من الراتب الصحيح مع جهة العمل ثم أعد إصدار الخطاب الخاطئ.'),
    'business.years_employed': ('Years employed do not match the hire date', 'سنوات الخدمة لا تطابق تاريخ التعيين',
        'Confirm the hire date with the employer, then have the wrong letter reissued.',
        'تأكد من تاريخ التعيين مع جهة العمل ثم أعد إصدار الخطاب الخاطئ.'),
}


def _records(data, doc_type):
    return [record for record in data.local_results if record.get('doc_type') == doc_type and not record.get('superseded')]


def _field(record, name):
    field = (record.get('fields') or {}).get(name)
    return field if field and field.get('value') not in (None, '') else None


def _value(record, name):
    field = _field(record, name)
    return field and (field.get('normalized_value') or field.get('value'))


def _sure(*fields):
    return all(field is None or field.get('confidence') != 'low' for field in fields)


def _evidence(record, *names):
    rows = []
    for name in names:
        for source in (_field(record, name) or {}).get('sources') or []:
            rows.append(dict(source_file=source['source_file'], page=source.get('page') or 1, field_name=name,
                             value=_field(record, name)['value'], text=source.get('text') or '', box=source.get('region_normalized')))
    return rows


def _issue(key, record, found, expected, severity, *names, sure=True):
    title, title_ar, fix, fix_ar = _TEXT[key]
    english, arabic = _LETTER.get(record.get('doc_type'), ('Commercial registry', 'السجل التجاري'))
    return ValidationIssue(document_name=f"{english} ({record.get('source_file')})", field_name=key, found_value=found,
                           expected_value=expected, severity=severity if sure else Severity.LOW, recommended_fix=fix,
                           message_key=key, title_en=title, title_ar=title_ar, fix_ar=fix_ar,
                           evidence=_evidence(record, *names), affects_score=sure, check_origin='business_rule')


def _words(text, drop=()):
    return {word for word in re.findall(r'\w+', str(text or '').casefold()) if word not in drop}


def _same(a, b, drop=()):
    """True: same. False: no word in common. None: partly the same, so a person must look."""
    first, second = _words(a, drop), _words(b, drop)
    if not first or not second:
        return True
    if first <= second or second <= first:
        return True
    return None if first & second else False


def _compare(issues, key, record, name, reference, severity, expected_label):
    """One letter field against a reference value read with confidence elsewhere in the file."""
    field = _field(record, name)
    if not field or not reference:
        return
    same = _same(field['value'], reference, _LEGAL)
    if same is True:
        return
    sure = _sure(field) and same is False
    issues.append(_issue(key, record, field['value'], f'{expected_label}: {reference}', severity, name, sure=sure))


def _trip(data):
    """(label, start, end) for every trip reference that has both dates."""
    pairs = (('Form', data.visa_form.intended_arrival, data.visa_form.intended_departure),
             ('Flight', data.flight.departure_date, data.flight.return_date))
    return [(label, _parse_date(start), _parse_date(end)) for label, start, end in pairs if _parse_date(start) and _parse_date(end)]


def _visit_dates(data, record, issues):
    start, end = _field(record, 'visit_start'), _field(record, 'visit_end')
    first, last = _parse_date(_value(record, 'visit_start')), _parse_date(_value(record, 'visit_end'))
    if not first or not last:
        return
    outside = [(label, a, b) for label, a, b in _trip(data) if first < a or last > b]
    if outside:
        expected = '; '.join(f'{label} {a.isoformat()} – {b.isoformat()}' for label, a, b in outside)
        issues.append(_issue('business.visit_dates', record, f'{first.isoformat()} – {last.isoformat()}', expected,
                             Severity.HIGH, 'visit_start', 'visit_end', sure=_sure(start, end)))


def _names(data, record, name, issues):
    field = _field(record, name)
    passport = data.passport
    if not field or not passport.full_name:
        return
    # A name in another script than the passport is not a spelling mismatch.
    if bool(re.search(r'[؀-ۿ]', field['value'])) != bool(re.search(r'[؀-ۿ]', passport.full_name)):
        return
    if not _names_match(passport.full_name, field['value'], passport.given_names, passport.surname):
        issues.append(_issue('business.applicant_name', record, field['value'], f'Passport: {passport.full_name}',
                             Severity.CRITICAL, name, sure=_sure(field)))


def _payer(record):
    field = _field(record, 'cost_bearer')
    if not field:
        return None
    text = str(field['value']).casefold()
    found = {payer for payer, pattern in _PAYER[record['doc_type']].items() if re.search(pattern, text)}
    return found.pop() if len(found) == 1 else None


def _missing(record, required, key, issues):
    absent = [name for name in required if not _field(record, name)]
    if key == 'business.statement_contents' and not (_field(record, 'years_employed') or _field(record, 'hire_date')):
        absent.append('years_employed')
    if absent:
        issues.append(_issue(key, record, ', '.join(absent), 'All details the EU list requires', Severity.MEDIUM))


def _years(record, hire_reference, issues):
    field = _field(record, 'years_employed')
    hired = _parse_date(_value(record, 'hire_date') or hire_reference)
    written = _parse_date(_value(record, 'letter_date'))
    if not field or not hired or not written or not str(_value(record, 'years_employed')).isdigit():
        return
    full = written.year - hired.year - ((written.month, written.day) < (hired.month, hired.day))
    stated = int(_value(record, 'years_employed'))
    # "6 years" after 6 years and 9 months, or rounded up to 7, are both honest.
    if stated not in (full, full + 1):
        issues.append(_issue('business.years_employed', record, str(stated), f'{full} full years since {hired.isoformat()}',
                             Severity.HIGH, 'years_employed', sure=_sure(field, _field(record, 'hire_date'))))


def business_issues(data) -> list[ValidationIssue]:
    """Run only for a Business trip. Missing letters are listed by the checklist, not here."""
    issues: list[ValidationIssue] = []
    invitations, statements = _records(data, INVITATION), _records(data, STATEMENT)
    hr = next(iter(_records(data, 'hr_letter')), None)

    def good(record, name):
        """A reference value only when it was read with confidence."""
        return _value(record, name) if record and _sure(_field(record, name)) else None

    employer = good(hr, 'employer_name') or data.visa_form.employer_name

    for record in invitations:
        _visit_dates(data, record, issues)
        _names(data, record, 'applicant_name', issues)
        _missing(record, INVITATION_REQUIRED, 'business.invitation_contents', issues)
        host = country_key(_value(record, 'company_country')) if _field(record, 'company_country') else None
        city = str((_field(record, 'company_city') or {}).get('value') or '').casefold()
        host = host or (country_key(_SCHENGEN_CITIES[city]) if city in _SCHENGEN_CITIES else None)
        destination = country_key(data.visa_form.destination_country) if data.visa_form.destination_country else None
        if host and destination and host != destination:
            issues.append(_issue('business.host_country', record, host.title(), f'Form main destination: {destination.title()}',
                                 Severity.MEDIUM, 'company_country', 'company_city',
                                 sure=_sure(_field(record, 'company_country'), _field(record, 'company_city'))))

    for record in statements:
        _names(data, record, 'employee_name', issues)
        _missing(record, STATEMENT_REQUIRED, 'business.statement_contents', issues)
        _compare(issues, 'business.job_title', record, 'job_title', good(hr, 'job_title'), Severity.HIGH, 'HR letter')
        _compare(issues, 'business.employer', record, 'company_name', employer, Severity.HIGH, 'HR letter')
        salary, currency = _field(record, 'monthly_salary'), _value(record, 'salary_currency')
        reference, reference_currency = good(hr, 'monthly_salary'), good(hr, 'salary_currency')
        if salary and reference and str(currency or '').casefold() == str(reference_currency or '').casefold() \
                and _value(record, 'monthly_salary') != reference:
            issues.append(_issue('business.salary', record, salary['value'], f'HR letter: {reference} {reference_currency or ""}'.strip(),
                                 Severity.HIGH, 'monthly_salary', sure=_sure(salary)))
        _years(record, good(hr, 'hire_date'), issues)

    for invitation in invitations:
        for statement in statements:
            first, second = _payer(invitation), _payer(statement)
            if first and second and first != second:
                issues.append(_issue('business.cost_bearer', invitation, _field(invitation, 'cost_bearer')['value'],
                                     f"Employer statement: {_field(statement, 'cost_bearer')['value']}", Severity.HIGH,
                                     'cost_bearer', sure=_sure(_field(invitation, 'cost_bearer'), _field(statement, 'cost_bearer'))))

    for record in [*invitations, *statements]:
        marks = record.get('marks') or {}
        if marks.get('stamp_visible') is False or marks.get('signature_visible') is False:
            unseen = [name for name in ('stamp', 'signature') if marks.get(f'{name}_visible') is False]
            issues.append(_issue('business.stamp_signature', record, ' and '.join(unseen) + ' not seen',
                                 'Stamped and signed', Severity.LOW, sure=False))

    trip_end = max((b for _, _, b in _trip(data)), default=None)
    for register in _records(data, 'commercial_register'):
        company = _field(register, 'company_name')
        for statement in statements:
            other = _field(statement, 'company_name')
            if company and other and _same(company['value'], other['value'], _LEGAL) is False:
                issues.append(_issue('business.register_company', register, company['value'],
                                     f"Employer statement: {other['value']}", Severity.HIGH, 'company_name',
                                     sure=_sure(company, other)))
        expiry = _parse_date(_value(register, 'expiry_date'))
        if expiry and trip_end and expiry < trip_end:
            issues.append(_issue('business.register_expiry', register, expiry.isoformat(), f'Valid until at least {trip_end.isoformat()}',
                                 Severity.HIGH, 'expiry_date', sure=_sure(_field(register, 'expiry_date'))))
    return issues

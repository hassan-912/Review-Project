"""Checks from the MG review team's notes (19 December 2026). Exact comparisons in code; nothing here asks the AI.

A form checkbox that Gemini could not read with confidence gives no finding: the team reported that
"unclear" boxes were in fact marked, so an unsure reading must not reach staff as a problem.
"""
from __future__ import annotations

import re

from business_review import _evidence, _field, _records, _sure
from validator import Severity, ValidationIssue

_TEXT = {
    'team.form_purpose': ('Purpose on the form differs from this review', 'الغرض في الاستمارة مختلف عن نوع المراجعة',
        'Tick the purpose that matches the trip (box 23 on the Schengen form) or review the file under the right purpose.',
        'علّم الغرض الصح في الاستمارة (خانة 23 في استمارة شنغن)، أو راجع الملف على نوع الرحلة الصح.'),
    'team.form_marital': ('Marital status on the form differs from the family record', 'الحالة الاجتماعية في الاستمارة مختلفة عن قيد العائلة',
        'Tick the marital status shown in the family record (box 9 on the Schengen form).',
        'علّم الحالة الاجتماعية زي قيد العائلة (خانة 9 في استمارة شنغن).'),
}
_PURPOSE = {'tourism': r'touris|سياح', 'business': r'business|أعمال|اعمال'}
_SINGLE = r'single|unmarried|أعزب|اعزب|عزباء'


def _issue(key, record, found, expected, severity, *names, sure=True):
    title, title_ar, fix, fix_ar = _TEXT[key]
    return ValidationIssue(document_name=f"Visa Application Form ({record.get('source_file')})", field_name=key,
                           found_value=found, expected_value=expected, severity=severity if sure else Severity.LOW,
                           recommended_fix=fix, message_key=key, title_en=title, title_ar=title_ar, fix_ar=fix_ar,
                           evidence=_evidence(record, *names), affects_score=sure, check_origin='team_rule')


def team_issues(data, trip_type=None) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    forms = _records(data, 'application_form')
    spouses = [field for record in _records(data, 'family_record') if (field := _field(record, 'spouse_name')) and _sure(field)]
    for form in forms:
        purpose = _field(form, 'travel_purpose')
        if purpose and _sure(purpose) and trip_type in _PURPOSE:
            ticked = {kind for kind, pattern in _PURPOSE.items() if re.search(pattern, str(purpose['value']), re.I)}
            if ticked and trip_type not in ticked:
                issues.append(_issue('team.form_purpose', form, purpose['value'], trip_type.title(), Severity.MEDIUM, 'travel_purpose'))
        marital = _field(form, 'marital_status')
        if marital and _sure(marital) and spouses and re.search(_SINGLE, str(marital['value']), re.I):
            issues.append(_issue('team.form_marital', form, marital['value'], 'Married (family record names a spouse)',
                                 Severity.MEDIUM, 'marital_status'))
    return issues

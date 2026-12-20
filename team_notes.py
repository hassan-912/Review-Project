"""The review team's note for one problem: 2-3 short Arabic sentences saying where it is,
what is written and what it should be (format agreed with the MG review team, 19 December 2026)."""
from __future__ import annotations

import re

from i18n import document_label

LRI, PDI = '⁦', '⁩'  # keep Latin names, dates and numbers in order inside Arabic text


def _ltr(value) -> str:
    return f'{LRI}{value}{PDI}' if value not in (None, '') else ''


def _first_sentence(text: str) -> str:
    text = (text or '').strip()
    match = re.match(r'(.+?[.!؟])(\s|$)', text)
    return (match.group(1) if match else text).strip()


def where(issue) -> str:
    """Document, file and page in Arabic, from the first piece of evidence."""
    doc = document_label(issue.document_name.split(' (')[0], 'ar')
    first = next((e for e in issue.evidence if e.get('source_file')), None)
    if not first:
        return doc
    page = first.get('page')
    return f"{doc} ({_ltr(first['source_file'])}{'، صفحة ' + _ltr(page) if page else ''})"


def team_note(issue, result=None) -> str:
    title = (issue.title_ar or '').rstrip('.')
    found, expected = issue.found_value, issue.expected_value
    head = f'في {where(issue)}' + (f'، {title}' if title else '')
    if found not in (None, ''):
        lines = [f'{head} مكتوب "{_ltr(found)}".']
        if expected:
            lines.append(f'والصح: {_ltr(expected)}.')
    else:
        lines = [f'{head} مش مكتوب.' if expected else f'{head}.']
        if expected:
            lines.append(f'المطلوب: {_ltr(expected)}.')
    if fix := _first_sentence(issue.fix_ar):
        lines.append(fix)
    return ' '.join(lines[:3])


def summary_line(issue) -> str:
    """One line for the numbered list at the top of the report."""
    title = (issue.title_ar or '').rstrip('.')
    return f'{title}: {where(issue)}' if title else where(issue)

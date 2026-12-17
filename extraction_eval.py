"""Per-field extraction accuracy against staff-confirmed answers.

Truth:      {"case_id", "outcome", "documents": [{"file", "category", "doc_type", "fields": {name: str}}]}
Prediction: {file: {"doc_type": str | None, "fields": {name: value}}}; fields not returned are absent.
A truth value of ABSENT means the field is not printed on the document.
"""
from __future__ import annotations

import csv
import json
import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal

from truth_schema import FIELDS

ABSENT = 'ABSENT'
_MONTHS = {name: number for number, names in enumerate((
    ('jan', 'january'), ('feb', 'february'), ('mar', 'march'), ('apr', 'april'), ('may',), ('jun', 'june'),
    ('jul', 'july'), ('aug', 'august'), ('sep', 'sept', 'september'), ('oct', 'october'),
    ('nov', 'november'), ('dec', 'december')), 1) for name in names}


def _ascii_digits(text: str) -> str:
    return ''.join(str(unicodedata.decimal(char)) if char.isdecimal() else char for char in text)


def _date(text: str) -> str | None:
    text = _ascii_digits(text).strip()
    # "Wednesday 20 January 2027": a weekday is dropped only if it is the right one for the date.
    if match := re.fullmatch(r'(mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?[.,]?\s+(.+)', text, re.I):
        found = _date(match.group(2))
        return found if found and date.fromisoformat(found).strftime('%a').casefold() == match.group(1)[:3].casefold() else None
    if match := re.fullmatch(r'(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})', text):
        year, month, day = map(int, match.groups())
    elif match := re.fullmatch(r'(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})', text):
        # Egyptian and Schengen documents print day first; never guess month-first.
        day, month, year = map(int, match.groups())
    elif match := re.fullmatch(r'(\d{1,2})[\s-]+([A-Za-z]+)\.?[\s-]+(\d{4})', text):
        day, year = int(match.group(1)), int(match.group(3))
        month = _MONTHS.get(match.group(2).casefold())
        if month is None:
            return None
    elif match := re.fullmatch(r'([A-Za-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})', text, re.I):
        # "January 20, 2027": the month is a word, so there is nothing to guess.
        day, year = int(match.group(2)), int(match.group(3))
        month = _MONTHS.get(match.group(1).casefold())
        if month is None:
            return None
    else:
        return None
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _money(value) -> str | None:
    text = _ascii_digits(str(value)).replace('٬', ',').replace('٫', '.')
    text = re.sub(r'[^\d,.\-]', '', text)
    if re.fullmatch(r'-?\d{1,3}(\.\d{3})+,\d{1,2}', text):  # 1.250,00 European style
        text = text.replace('.', '').replace(',', '.')
    else:
        text = text.replace(',', '')
    try:
        return str(Decimal(text).quantize(Decimal('0.01')))
    except InvalidOperation:
        return None


def normalize(kind: str, value) -> str | None:
    """Comparable form of a value, or None when it cannot be read as that kind."""
    if value is None:
        return None
    if kind == 'money':
        return _money(value)
    text = unicodedata.normalize('NFKC', str(value)).strip()
    if not text:
        return None
    if kind == 'date':
        return _date(text)
    if kind == 'int':
        digits = _ascii_digits(text)
        return str(int(digits)) if digits.isdigit() else None
    if kind == 'id':
        return ''.join(char for char in _ascii_digits(text).upper() if char.isalnum()) or None
    # name / text: case, spacing, punctuation and Arabic letter-form variants are not extraction errors.
    text = re.sub('[\u064b-\u065f\u0670\u0640]', '', _ascii_digits(text).casefold())  # harakat, tatweel
    text = text.translate(str.maketrans({'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ى': 'ي', 'ة': 'ه'}))
    words = re.findall(r'\w+', text)
    return ' '.join(words) or None


@dataclass
class FieldResult:
    case_id: str
    file: str
    doc_type: str
    field: str
    outcome: Literal['correct', 'wrong', 'missing']
    expected: str
    found: str | None


def score_case(truth: dict, predicted: dict) -> list[FieldResult]:
    results = []
    for document in truth['documents']:
        kinds = FIELDS[document['doc_type']]
        found_fields = (predicted.get(document['file']) or {}).get('fields') or {}
        for field, expected in document['fields'].items():
            raw = found_fields.get(field)
            found = None if raw is None else str(raw)
            if expected == ABSENT:
                outcome = 'correct' if normalize(kinds[field], raw) is None else 'wrong'
            elif normalize(kinds[field], raw) is None:
                outcome = 'missing'
            else:
                outcome = 'correct' if normalize(kinds[field], raw) == normalize(kinds[field], expected) else 'wrong'
            results.append(FieldResult(truth['case_id'], document['file'], document['doc_type'], field,
                                       outcome, expected, found))
    return results


def _counts(results) -> dict:
    counts = {outcome: sum(result.outcome == outcome for result in results) for outcome in ('correct', 'wrong', 'missing')}
    total = sum(counts.values())
    return {**counts, 'total': total, 'accuracy': round(counts['correct'] / total, 4) if total else None}


def summarize(results: list[FieldResult]) -> dict:
    def grouped(key):
        groups: dict[str, list] = {}
        for result in results:
            groups.setdefault(key(result), []).append(result)
        return {name: _counts(items) for name, items in sorted(groups.items())}
    return {'overall': _counts(results),
            'cases': len({result.case_id for result in results}),
            'by_doc_type': grouped(lambda result: result.doc_type),
            'by_field': grouped(lambda result: f'{result.doc_type}.{result.field}')}


def write_report(summary: dict, results: list[FieldResult], out_dir: Path, *, include_values: bool) -> None:
    """Aggregate files never contain filenames or values; results.csv only when include_values."""
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    overall = summary['overall']
    lines = ['# Extraction accuracy', '',
             f"Cases: {summary['cases']}. Fields checked: {overall['total']}. "
             f"Correct {overall['correct']}, wrong {overall['wrong']}, missing {overall['missing']}. "
             f"Accuracy: {overall['accuracy']}", '', '## By document type', '',
             '| Document type | Accuracy | Correct | Wrong | Missing |', '|---|---|---|---|---|']
    lines += [f"| {name} | {row['accuracy']} | {row['correct']} | {row['wrong']} | {row['missing']} |"
              for name, row in summary['by_doc_type'].items()]
    weakest = sorted(summary['by_field'].items(), key=lambda item: (item[1]['accuracy'], -item[1]['total']))[:15]
    lines += ['', '## Weakest 15 fields', '', '| Field | Accuracy | Wrong | Missing | Checked |', '|---|---|---|---|---|']
    lines += [f"| {name} | {row['accuracy']} | {row['wrong']} | {row['missing']} | {row['total']} |" for name, row in weakest]
    (out_dir / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    if include_values:
        with (out_dir / 'results.csv').open('w', newline='', encoding='utf-8-sig') as handle:
            writer = csv.DictWriter(handle, fieldnames=list(FieldResult.__dataclass_fields__))
            writer.writeheader()
            writer.writerows(asdict(result) for result in results)

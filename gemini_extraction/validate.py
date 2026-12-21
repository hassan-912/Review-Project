"""Code checks on every Gemini reading, and the confidence level each value earns.

low    the value is missing/unclear, fails its format, breaks a cross-check (MRZ, date order,
       bank arithmetic, hotel nights) or disagrees with a verified local parser reading
high   passes every check AND is independently confirmed: found in the page's own text/OCR,
       matched by a verified local parser, or confirmed by valid MRZ check digits
medium passes every check but nothing independent confirms it (e.g. handwriting OCR can't read)
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

from extraction_eval import normalize
from passport_template_extractor import parse_td3
from truth_schema import FIELDS

from .fields import local_values
from .payload import SourceFile
from .schema import ExtractedDocument, ExtractionReply

Confidence = Literal['high', 'medium', 'low']
DATE_PAIRS = {
    'passport': [('issue_date', 'expiry_date')],
    'application_form': [('passport_issue', 'passport_expiry'), ('intended_arrival', 'intended_departure')],
    'hotel_booking': [('check_in', 'check_out')],
    'insurance': [('valid_from', 'valid_until')],
    'hr_letter': [('leave_start', 'leave_end')],
    'bank_statement': [('period_start', 'period_end')],
    'old_visa': [('valid_from', 'valid_until')],
    'commercial_register': [('issue_date', 'expiry_date')],
    'motivation_letter': [('arrival', 'departure')],
    'travel_plan': [('arrival', 'departure')],
    'business_invitation': [('visit_start', 'visit_end')],
}
SAME_DAY_ALLOWED = {'leave_start', 'visit_start'}  # a one-day leave or meeting starts and ends on one date
TOLERANCE = Decimal('1.00')


@dataclass
class CheckedField:
    doc_key: str
    field: str
    value: str | None
    normalized: str | None
    confidence: Confidence
    reasons: list[str]
    page: int | None
    quote: str | None
    box: list[float] | None


@dataclass
class CheckedDocument:
    doc_key: str
    file_id: str
    filename: str
    category: str
    doc_type: str
    pages: list[int]
    language: str
    fields: dict[str, CheckedField]
    extras: dict = field(default_factory=dict)


def misfiled(doc: CheckedDocument) -> bool:
    """A supporting paper forced into the wrong type: a property contract is not a hotel booking and a school
    certificate is not an HR letter. Their names and dates must not be compared as if they were."""
    if doc.category not in ('supporting', 'unsorted'):
        return False
    if doc.doc_type == 'hotel_booking':
        return not {'check_in', 'check_out'} <= set(doc.fields)
    if doc.doc_type == 'hr_letter':
        return not {'job_title', 'monthly_salary', 'hire_date', 'leave_start', 'leave_end', 'leave_approved'} & set(doc.fields)
    if doc.doc_type == 'commercial_register':  # e.g. a vehicle licence
        return 'activity' not in doc.fields
    return False


def to_box(box) -> list[float] | None:
    """Gemini [ymin, xmin, ymax, xmax] on 0-1000 -> evidence [x0, y0, x1, y1] on 0-1."""
    if not box or len(box) != 4 or not all(isinstance(value, (int, float)) for value in box):
        return None
    ymin, xmin, ymax, xmax = (value / 1000 for value in box)
    if not (0 <= xmin < xmax <= 1 and 0 <= ymin < ymax <= 1):
        return None
    return [xmin, ymin, xmax, ymax]


def _compact(text: str) -> str:
    text = unicodedata.normalize('NFKC', str(text or ''))
    text = ''.join(str(unicodedata.decimal(char)) if char.isdecimal() else char for char in text).casefold()
    text = text.translate(str.maketrans({'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ى': 'ي', 'ة': 'ه'}))
    return ''.join(char for char in text if char.isalnum())


_DATE_TEXT = re.compile(r'(?<!\d)(?:\d{1,2}\s*[/.\-]\s*\d{1,2}\s*[/.\-]\s*\d{4}|\d{4}[-/]\d{1,2}[-/]\d{1,2}'
                        r'|\d{1,2}[\s\-]+[A-Za-z]+\.?[\s\-]+\d{4}|[A-Za-z]{3,9}\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})(?!\d)', re.I)
_NUMBER_TEXT = re.compile(r'\d+(?:[,.\u066b\u066c]\d+)*')


def _ascii(text: str) -> str:
    text = unicodedata.normalize('NFKC', str(text or ''))
    return ''.join(str(unicodedata.decimal(char)) if char.isdecimal() else char for char in text)


def _tokens(text: str) -> list[str]:
    return [_compact(word) for word in re.findall(r'\w+', _ascii(text))]


def _printed(kind: str, value: str, normalized: str | None, page_text: str) -> bool:
    """The value is printed on the page as a whole date, amount or word sequence, never as part of another."""
    if not normalized:
        return False
    text = _ascii(page_text)
    if kind == 'date':
        return normalized in {normalize('date', match) for match in _DATE_TEXT.findall(text)}
    if kind == 'money':
        return normalized in {normalize('money', match) for match in _NUMBER_TEXT.findall(text)}
    target = _compact(value)
    if len(target) < 3:
        return False  # too short to tell a real match from a coincidence
    tokens = _tokens(text)
    for start in range(len(tokens)):
        joined = ''
        for token in tokens[start:]:
            joined += token
            if joined == target:
                return True
            if len(joined) >= len(target) or not target.startswith(joined):
                break
    return False


def _same_text(kind: str, local_value, gemini_normalized: str) -> bool:
    if kind in ('name', 'text'):
        # "Madrid" vs "Madrid, Spain" or "Anna Tester" vs "Anna Tester, 1 adult" describe the same thing.
        local, gemini = set(_tokens(str(local_value))), set(_tokens(gemini_normalized))
        return bool(local and gemini) and (local <= gemini or gemini <= local)
    return normalize(kind, local_value) == gemini_normalized


def _format_problem(doc_type: str, name: str, kind: str, value: str, normalized: str | None) -> str | None:
    if kind == 'date' and normalized is None:
        return f'"{value}" could not be read as a day/month/year date'
    if kind in ('money', 'int') and normalized is None:
        return f'"{value}" is not a number'
    if name == 'passport_number' and not re.fullmatch(r'[A-Z0-9]{6,9}', normalized or ''):
        return 'a passport number has 6-9 letters or digits'
    if name == 'national_id_number' and not re.fullmatch(r'\d{14}', normalized or ''):
        return 'an Egyptian national ID number has exactly 14 digits'
    return None


def _money(value) -> Decimal | None:
    normalized = normalize('money', value)
    return Decimal(normalized) if normalized is not None else None


class _Builder:
    """Collects low reasons and confirmations per field, then settles the confidence."""

    def __init__(self, doc: ExtractedDocument, item: SourceFile, doc_key: str):
        self.doc, self.item, self.doc_key = doc, item, doc_key
        self.kinds = FIELDS[doc.doc_type]
        self.readings = {}
        for reading in doc.fields:
            self.readings.setdefault(reading.name, reading)
        self.low: dict[str, list[str]] = {name: [] for name in self.readings}
        self.confirmed: dict[str, list[str]] = {name: [] for name in self.readings}
        self.normalized = {name: normalize(self.kinds[name], reading.value) for name, reading in self.readings.items()}

    def flag(self, name: str, reason: str):
        if name in self.low:
            self.low[name].append(reason)

    def confirm(self, name: str, reason: str):
        if name in self.confirmed:
            self.confirmed[name].append(reason)

    def value_date(self, name: str) -> date | None:
        value = self.normalized.get(name)
        return date.fromisoformat(value) if value and self.kinds.get(name) == 'date' else None

    def build(self) -> dict[str, CheckedField]:
        result = {}
        for name, reading in self.readings.items():
            low = self.low[name]
            confidence: Confidence = 'low' if low else 'high' if self.confirmed[name] else 'medium'
            result[name] = CheckedField(self.doc_key, name, reading.value, self.normalized[name], confidence,
                                        low + self.confirmed[name], reading.page or self.doc.pages[0],
                                        reading.quote, to_box(reading.box))
        return result


def _basic_checks(b: _Builder):
    for name, reading in b.readings.items():
        if reading.value is None or not str(reading.value).strip() or not reading.legible:
            b.flag(name, 'Gemini could not read this value clearly')
            continue
        problem = _format_problem(b.doc.doc_type, name, b.kinds[name], reading.value, b.normalized[name])
        if problem:
            b.flag(name, problem)
        page = reading.page or b.doc.pages[0]
        if _printed(b.kinds[name], reading.value, b.normalized[name], b.item.page_text(page)):
            b.confirm(name, f'printed text found on page {page}')


def _date_order(b: _Builder):
    for start, end in DATE_PAIRS.get(b.doc.doc_type, []):
        first, last = b.value_date(start), b.value_date(end)
        same_day_allowed = start in SAME_DAY_ALLOWED
        if first and last and (first > last or (first == last and not same_day_allowed)):
            for name in (start, end):
                b.flag(name, f'{start} must come before {end}')
    if b.doc.doc_type == 'hotel_booking' and 'nights' in b.normalized:
        first, last = b.value_date('check_in'), b.value_date('check_out')
        if first and last and b.normalized['nights'] is not None and int(b.normalized['nights']) != (last - first).days:
            b.flag('nights', f'printed nights differ from the dates ({(last - first).days} nights)')


def _mrz(b: _Builder):
    if b.doc.doc_type != 'passport' or len(b.doc.mrz_lines) < 2:
        return
    first, second = (line.replace(' ', '').upper() for line in b.doc.mrz_lines[-2:])
    if first.startswith('P<') and len(first) != 44:
        # Line 1 ends in < fillers that transcription often miscounts; they carry no data or check digit.
        first = (first.rstrip('<') + '<' * 44)[:44]
    parsed = parse_td3(first, second)
    b.doc_extras['mrz_status'] = parsed['status']
    targets = ('passport_number', 'date_of_birth', 'expiry_date')
    if parsed['status'] == 'mrz_check_failed':
        for name in targets:
            b.flag(name, 'the passport MRZ check digits failed, so the reading is uncertain')
        return
    if parsed['status'] != 'check_digits_valid':
        return  # MRZ not transcribed in the standard layout: no evidence either way
    values = parsed['values']
    expected = {'passport_number': normalize('id', values['passport_number']),
                'date_of_birth': values['date_of_birth_yymmdd'], 'expiry_date': values['expiry_date_yymmdd']}
    for name in targets:
        found = b.normalized.get(name)
        if found is None:
            continue
        actual = date.fromisoformat(found).strftime('%y%m%d') if name != 'passport_number' else found
        if actual == expected[name]:
            b.confirm(name, 'confirmed by the MRZ check digits')
        else:
            b.flag(name, 'the visual page and the MRZ disagree')
    for name, key in (('surname', 'surname'), ('given_names', 'given_names')):
        if not b.normalized.get(name):
            continue
        if normalize('name', values[key]) == b.normalized[name]:
            b.confirm(name, 'matches the MRZ')
            continue
        reading = b.readings[name]
        words = lambda text: Counter(_tokens(_ascii(text or '')))
        if not words(values[key]) - words(reading.quote) and not words(reading.value) - words(values['full_name']):
            # Egyptian passports print one "Full Name" line. The code line and the printed name were both copied
            # in full; only the value was cut short or kept the whole name.
            reading.value = values[key]
            b.normalized[name] = normalize('name', values[key])
            b.confirm(name, 'completed from the MRZ and the printed name')
        elif first.endswith('<'):  # a full code line may have been cut, so it proves nothing
            b.flag(name, 'the name and the MRZ disagree')


def _bank(b: _Builder):
    if b.doc.doc_type != 'bank_statement':
        return
    opening, closing = _money(b.readings['opening_balance'].value) if 'opening_balance' in b.readings else None, \
        _money(b.readings['closing_balance'].value) if 'closing_balance' in b.readings else None
    credits_total = _money(b.readings['total_credits'].value) if 'total_credits' in b.readings else None
    debits_total = _money(b.readings['total_debits'].value) if 'total_debits' in b.readings else None
    if None not in (opening, closing, credits_total, debits_total) and abs(opening + credits_total - debits_total - closing) > TOLERANCE:
        for name in ('closing_balance', 'total_credits', 'total_debits'):
            b.flag(name, 'opening + credits - debits does not add up to the closing balance')
    previous, breaks, credits, debits = opening, 0, Decimal(0), Decimal(0)
    for row in b.doc.transactions:
        credit, debit, balance = _money(row.credit or 0), _money(row.debit or 0), _money(row.balance) if row.balance else None
        credits += credit or 0
        debits += debit or 0
        if previous is not None and balance is not None and abs(previous + (credit or 0) - (debit or 0) - balance) > TOLERANCE:
            breaks += 1
        previous = balance if balance is not None else previous
    b.doc_extras.update(running_balance_breaks=breaks, transaction_count=len(b.doc.transactions),
                        transaction_credits=str(credits), transaction_debits=str(debits))
    if breaks:
        b.flag('closing_balance', f'the running balance breaks in {breaks} transaction row(s)')


def _local(b: _Builder, local_results: list[dict]):
    for record in local_results:
        if record.get('source_file') != b.item.filename:
            continue
        mapped = local_values(record)
        if not mapped or mapped[0] != b.doc.doc_type:
            continue
        for name, value in mapped[1].items():
            if name not in b.readings or b.normalized.get(name) is None:
                continue
            if _same_text(b.kinds[name], value, b.normalized[name]):
                b.confirm(name, 'the local reader read the same value')
            else:
                b.flag(name, f'the local reader read "{value}"')


def check(reply: ExtractionReply, files: list[SourceFile], local_results: list[dict]) -> list[CheckedDocument]:
    by_id = {item.file_id: item for item in files}
    documents = []
    for index, doc in enumerate(reply.documents, start=1):
        item = by_id[doc.file_id]
        b = _Builder(doc, item, f'{doc.file_id}:{index}')
        b.doc_extras = {'mrz_lines': list(doc.mrz_lines), 'segments': [s.model_dump() for s in doc.segments],
                        'transactions': [t.model_dump() for t in doc.transactions], 'stays': [s.model_dump() for s in doc.stays],
                        'stamp_visible': doc.stamp_visible, 'signature_visible': doc.signature_visible}
        _basic_checks(b)
        _date_order(b)
        _mrz(b)
        _bank(b)
        _local(b, local_results)
        documents.append(CheckedDocument(b.doc_key, doc.file_id, item.filename, item.category, doc.doc_type,
                                         doc.pages, doc.language, b.build(), b.doc_extras))
    return documents

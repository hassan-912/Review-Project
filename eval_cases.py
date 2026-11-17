"""Private real-file evaluation cases and the staff answer sheets that hold their confirmed values.

Layout (outside the project):  <root>/<file number>/<upload slot>/<files>, optional outcome.txt,
and answers.csv written by `prepare` and completed by staff.
"""
from __future__ import annotations

import csv
import io
import os
from dataclasses import dataclass, field
from pathlib import Path

from truth_schema import FIELDS, SLOT_DOC_TYPES

SHEET = 'answers.csv'
COLUMNS = ('file', 'category', 'doc_type', 'field', 'tool_read', 'correct_value', 'notes')
PROJECT = Path(__file__).resolve().parent
_CASE_FILES = {SHEET, 'outcome.txt'}


@dataclass
class CaseFile:
    path: Path
    category: str


@dataclass
class Case:
    case_id: str
    outcome: str | None
    files: list[CaseFile]
    warnings: list[str] = field(default_factory=list)


def eval_root(root: Path | None = None) -> Path:
    """The private case folder; refuses any folder inside the project so client files can't be committed."""
    root = Path(root or os.environ.get('MG_EVAL_ROOT') or Path.home() / 'Documents' / 'MG-eval-cases')
    resolved = root.resolve()
    if resolved == PROJECT or PROJECT in resolved.parents:
        raise ValueError(f'MG_EVAL_ROOT must be outside the project folder: {root}')
    return root


def list_cases(root: Path) -> list[Case]:
    cases = []
    for case_dir in sorted(path for path in root.iterdir() if path.is_dir()):
        if case_dir.name.startswith(('.', '_')):
            continue
        warnings, files = [], []
        outcome = None
        outcome_file = case_dir / 'outcome.txt'
        if outcome_file.exists():
            words = outcome_file.read_text('utf-8-sig').split()
            outcome = words[0].casefold() if words and words[0].casefold() in ('approved', 'refused') else None
            if outcome is None:
                warnings.append('outcome.txt should contain approved or refused')
        for entry in sorted(case_dir.iterdir()):
            if entry.is_dir() and entry.name in SLOT_DOC_TYPES:
                files += [CaseFile(path, entry.name) for path in sorted(entry.iterdir())
                          if path.is_file() and not path.name.startswith(('.', '~$'))]
            elif entry.is_dir():
                warnings.append(f'unknown folder ignored: {entry.name}')
            elif entry.name not in _CASE_FILES:
                warnings.append(f'file outside a slot folder ignored: {entry.name}')
        names = [item.path.name for item in files]
        if len(names) != len(set(names)):
            raise ValueError(f'{case_dir.name}: two files share a name; rename one so answers stay unambiguous')
        cases.append(Case(case_dir.name, outcome, files, warnings))
    return cases


def _rows(path: Path) -> list[dict]:
    text = path.read_text('utf-8-sig')
    header = text.split('\n', 1)[0]
    delimiter = ';' if header.count(';') > header.count(',') else ','
    return list(csv.DictReader(io.StringIO(text), delimiter=delimiter))


def write_sheet(case: Case, predicted: dict, path: Path) -> None:
    """One row per expected field; refuses to replace a sheet staff have started filling."""
    chosen = {}
    if path.exists():
        rows = _rows(path)
        if any((row.get('correct_value') or '').strip() for row in rows):
            raise FileExistsError(f'{path} already has confirmed values; delete it to start again')
        # Staff may correct the document type on any row of an empty sheet; regenerating keeps that choice.
        for row in rows:
            item = next((item for item in case.files if item.path.name == row.get('file')), None)
            doc_type = (row.get('doc_type') or '').strip()
            if item and doc_type in FIELDS and doc_type != SLOT_DOC_TYPES[item.category][0]:
                chosen[item.path.name] = doc_type
    with path.open('w', newline='', encoding='utf-8-sig') as handle:
        writer = csv.writer(handle)
        writer.writerow(COLUMNS)
        for item in case.files:
            guess = (predicted.get(item.path.name) or {})
            doc_type = chosen.get(item.path.name) or guess.get('doc_type') or SLOT_DOC_TYPES[item.category][0]
            read = guess.get('fields') or {}
            for name in FIELDS[doc_type]:
                value = read.get(name)
                writer.writerow([item.path.name, item.category, doc_type, name,
                                 '' if value is None else value, '', ''])


def read_sheet(case: Case, path: Path) -> tuple[dict, int]:
    """Truth dict and the number of rows not yet checked. Blank correct_value = unchecked."""
    categories = {item.path.name: item.category for item in case.files}
    by_file: dict[str, list[tuple[int, dict]]] = {}
    for number, row in enumerate(_rows(path), start=2):
        name = (row.get('file') or '').strip()
        if name not in categories:
            raise ValueError(f'{path.name} row {number}: file {name!r} is not in this case')
        doc_type = (row.get('doc_type') or '').strip()
        if doc_type not in FIELDS:
            raise ValueError(f'{path.name} row {number}: unknown doc_type {doc_type!r}')
        if (row.get('field') or '').strip() not in FIELDS[doc_type]:
            raise ValueError(f'{path.name} row {number}: {row.get("field")!r} is not a {doc_type} field')
        by_file.setdefault(name, []).append((number, row))
    documents, unchecked = [], 0
    for name, rows in by_file.items():
        default = SLOT_DOC_TYPES[categories[name]][0]
        changed = {row['doc_type'].strip() for _, row in rows} - {default}
        if len(changed) > 1:
            raise ValueError(f'{path.name}: {name} has rows for several document types: {sorted(changed)}')
        doc_type = changed.pop() if changed else default
        fields = {}
        for number, row in rows:
            value = (row.get('correct_value') or '').strip()
            if row['doc_type'].strip() != doc_type:
                if value:
                    raise ValueError(f'{path.name} row {number}: value given for {row["doc_type"]} but file is {doc_type}')
                continue
            if value:
                fields[row['field'].strip()] = value
            else:
                unchecked += 1
        documents.append(dict(file=name, category=categories[name], doc_type=doc_type, fields=fields))
    return {'case_id': case.case_id, 'outcome': case.outcome, 'documents': documents}, unchecked

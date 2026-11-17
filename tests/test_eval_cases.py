from pathlib import Path

import pytest

from eval_cases import SHEET, eval_root, list_cases, read_sheet, write_sheet
from truth_schema import FIELDS


def make_case(root):
    (root / '2024-0001' / 'passport').mkdir(parents=True)
    (root / '2024-0001' / 'passport' / 'p.jpg').write_bytes(b'x')
    (root / '2024-0001' / 'outcome.txt').write_text('Refused\n')
    (root / '2024-0001' / 'unknown_slot').mkdir()
    (root / '_reports').mkdir()
    return list_cases(root)


def test_list_cases(tmp_path):
    [case] = make_case(tmp_path)
    assert (case.case_id, case.outcome, [f.category for f in case.files]) == ('2024-0001', 'refused', ['passport'])
    assert case.warnings == ['unknown folder ignored: unknown_slot']


def test_sheet_round_trip_with_excel_semicolons_and_arabic(tmp_path):
    [case] = make_case(tmp_path)
    path = tmp_path / SHEET
    write_sheet(case, {'p.jpg': {'fields': {'surname': 'HASSAN'}}}, path)
    text = path.read_text('utf-8-sig').replace(',', ';')
    text = text.replace('surname;HASSAN;', 'surname;HASSAN;HASSAN').replace('given_names;;', 'given_names;;علي')
    path.write_text(text, 'utf-8-sig')
    truth, unchecked = read_sheet(case, path)
    assert truth['case_id'] == '2024-0001' and truth['outcome'] == 'refused'
    assert truth['documents'] == [{'file': 'p.jpg', 'category': 'passport', 'doc_type': 'passport',
                                   'fields': {'surname': 'HASSAN', 'given_names': 'علي'}}]
    assert unchecked == len(FIELDS['passport']) - 2


def test_staff_can_change_the_doc_type(tmp_path):
    [case] = make_case(tmp_path)
    path = tmp_path / SHEET
    write_sheet(case, {}, path)
    text = path.read_text('utf-8-sig').replace('passport,passport,surname,,', 'passport,old_visa,holder_name,,ALI')
    path.write_text(text, 'utf-8-sig')
    truth, _ = read_sheet(case, path)
    assert truth['documents'][0]['doc_type'] == 'old_visa'
    assert truth['documents'][0]['fields'] == {'holder_name': 'ALI'}


def test_unknown_field_is_reported_with_its_row(tmp_path):
    [case] = make_case(tmp_path)
    path = tmp_path / SHEET
    write_sheet(case, {}, path)
    path.write_text(path.read_text('utf-8-sig').replace('surname,,', 'surnam,,X', 1), 'utf-8-sig')
    with pytest.raises(ValueError, match='row 2'):
        read_sheet(case, path)


def test_filled_sheet_is_never_overwritten(tmp_path):
    [case] = make_case(tmp_path)
    path = tmp_path / SHEET
    write_sheet(case, {}, path)
    write_sheet(case, {}, path)  # still empty: regenerating is allowed
    path.write_text(path.read_text('utf-8-sig').replace('surname,,', 'surname,,HASSAN', 1), 'utf-8-sig')
    with pytest.raises(FileExistsError):
        write_sheet(case, {}, path)


def test_eval_root_refuses_a_folder_inside_the_project(monkeypatch, tmp_path):
    monkeypatch.setenv('MG_EVAL_ROOT', str(Path(__file__).parent))
    with pytest.raises(ValueError):
        eval_root()
    monkeypatch.setenv('MG_EVAL_ROOT', str(tmp_path))
    assert eval_root() == tmp_path


def test_regenerating_an_empty_sheet_keeps_a_corrected_doc_type(tmp_path):
    [case] = make_case(tmp_path)
    path = tmp_path / SHEET
    write_sheet(case, {}, path)
    path.write_text(path.read_text('utf-8-sig').replace('passport,passport,surname', 'passport,old_visa,surname'), 'utf-8-sig')
    write_sheet(case, {}, path)
    fields = [line.split(',')[3] for line in path.read_text('utf-8-sig').splitlines()[1:]]
    assert fields == list(FIELDS['old_visa'])

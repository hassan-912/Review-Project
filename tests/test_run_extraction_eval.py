import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'run_extraction_eval.py'


@pytest.fixture
def cli():
    spec = importlib.util.spec_from_file_location('run_extraction_eval', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def root(tmp_path):
    (tmp_path / '2024-0001' / 'passport').mkdir(parents=True)
    (tmp_path / '2024-0001' / 'passport' / 'client-scan.jpg').write_bytes(b'x')
    return tmp_path


def test_prepare_then_score(cli, root, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, 'ADAPTERS', {'current': lambda case: {'client-scan.jpg': {'fields': {'surname': 'HASSAN'}}}})
    assert cli.main(['prepare', '--root', str(root)]) == 0
    sheet = root / '2024-0001' / 'answers.csv'
    text = sheet.read_text('utf-8-sig').replace('surname,HASSAN,,', 'surname,HASSAN,HASSAN,')
    sheet.write_text(text.replace('given_names,,,', 'given_names,,ALI,'), 'utf-8-sig')

    public = tmp_path / 'public' / 'summary.json'
    assert cli.main(['score', '--root', str(root), '--adapter', 'current', '--label', 'run1',
                     '--summary-out', str(public)]) == 0
    private = json.loads((root / '_reports' / 'run1' / 'summary.json').read_text('utf-8'))
    assert private['overall'] == {'correct': 1, 'wrong': 0, 'missing': 1, 'total': 2, 'accuracy': 0.5}
    assert (root / '_reports' / 'run1' / 'results.csv').exists()
    shared = public.read_text('utf-8')
    assert 'HASSAN' not in shared and 'client-scan' not in shared and '2024-0001' not in shared
    from truth_schema import FIELDS
    assert json.loads(shared)['unchecked'] == len(FIELDS['passport']) - 2
    assert '1 correct' in capsys.readouterr().out


def test_prepare_skips_a_started_sheet(cli, root, monkeypatch, capsys):
    monkeypatch.setattr(cli, 'ADAPTERS', {'current': lambda case: {}})
    cli.main(['prepare', '--root', str(root)])
    sheet = root / '2024-0001' / 'answers.csv'
    sheet.write_text(sheet.read_text('utf-8-sig').replace('surname,,,', 'surname,,X,'), 'utf-8-sig')
    assert cli.main(['prepare', '--root', str(root)]) == 0
    assert 'surname,,X,' in sheet.read_text('utf-8-sig')
    assert 'kept' in capsys.readouterr().out


def test_root_inside_the_project_is_refused(cli, capsys):
    assert cli.main(['prepare', '--root', str(SCRIPT.parent)]) == 1
    assert 'outside the project' in capsys.readouterr().out

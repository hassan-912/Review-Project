"""Measure extraction accuracy on real past client files with staff-confirmed answers.

  prepare  write <case>/answers.csv (tool readings + empty correct_value column) for each case
  score    compare an extractor with the confirmed answers; full report stays in <root>/_reports/

Client files, answer sheets and the full report never leave MG_EVAL_ROOT (outside the project).
--summary-out writes aggregate numbers only (no names, values, filenames or case IDs).
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eval_adapters.current_pipeline import predict as current_predict
from eval_cases import SHEET, eval_root, list_cases, read_sheet, write_sheet
from extraction_eval import score_case, summarize, write_report

ADAPTERS = {'current': current_predict}


def _cases(root: Path):
    cases = list_cases(root)
    for case in cases:
        for warning in case.warnings:
            print(f'{case.case_id}: {warning}')
    return cases


def prepare(root: Path, adapter: str) -> int:
    written = kept = 0
    for case in _cases(root):
        sheet = root / case.case_id / SHEET
        try:
            write_sheet(case, ADAPTERS[adapter](case), sheet)
            written += 1
        except FileExistsError:
            kept += 1
    print(f'Answer sheets written: {written}; kept because staff already started them: {kept}.')
    return 0


def score(root: Path, adapter: str, label: str, summary_out: Path | None) -> int:
    results, unchecked = [], 0
    for case in _cases(root):
        sheet = root / case.case_id / SHEET
        if not sheet.exists():
            print(f'{case.case_id}: no {SHEET}; run prepare first')
            continue
        truth, missing_rows = read_sheet(case, sheet)
        unchecked += missing_rows
        results += score_case(truth, ADAPTERS[adapter](case))
    if not results:
        print('No confirmed values yet; fill correct_value in the answer sheets.')
        return 1
    summary = summarize(results)
    write_report(summary, results, root / '_reports' / label, include_values=True)
    overall = summary['overall']
    print(f"Fields checked: {overall['total']} — {overall['correct']} correct, {overall['wrong']} wrong, "
          f"{overall['missing']} missing (accuracy {overall['accuracy']}). Unchecked rows: {unchecked}.")
    for name, row in sorted(summary['by_field'].items(), key=lambda item: item[1]['accuracy'])[:5]:
        print(f"  weakest: {name} {row['accuracy']} ({row['wrong']} wrong, {row['missing']} missing)")
    if summary_out:
        summary_out.parent.mkdir(parents=True, exist_ok=True)
        public = {'label': label, 'date': date.today().isoformat(), 'adapter': adapter, 'unchecked': unchecked, **summary}
        summary_out.write_text(json.dumps(public, indent=2) + '\n', encoding='utf-8')
    print(f"Full report: {root / '_reports' / label}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('prepare', 'score'))
    parser.add_argument('--root', type=Path, help='case folder (default: MG_EVAL_ROOT)')
    parser.add_argument('--adapter', default='current', choices=sorted(ADAPTERS))
    parser.add_argument('--label', default=f'{date.today().isoformat()}-current')
    parser.add_argument('--summary-out', type=Path, help='aggregate-only JSON safe to commit')
    args = parser.parse_args(argv)
    try:
        root = eval_root(args.root)
    except ValueError as error:
        print(error)
        return 1
    if not root.is_dir():
        print(f'Case folder not found: {root}')
        return 1
    if args.command == 'prepare':
        return prepare(root, args.adapter)
    return score(root, args.adapter, args.label, args.summary_out)


if __name__ == '__main__':
    raise SystemExit(main())

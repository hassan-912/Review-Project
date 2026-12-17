"""A passport name whose small print was blurred still matches an identical DS-160 name, never a different one."""
import pytest

from usa_review import compare


def doc(category, value, status='extracted', basis=None):
    entry = dict(value=value, status=status, sources=[dict(document=category, source_file=category, page=1)], basis=basis)
    return dict(category=category, source_file=category, sha256=category, fields={'full_name': entry}, limitations=[])


@pytest.mark.parametrize('typed,status', [('SAMPLE TESTER', 'match'), ('SAMBLE TESTER', 'needs_verification')])
def test_code_line_name(typed, status):
    basis = 'Printed name only approximately matches the MRZ. Verify the spelling.'
    checks = compare([doc('ds160', typed), doc('passport', 'SAMPLE TESTER', 'needs_verification', basis)])
    [check] = [c for c in checks if c['field'] == 'full_name' and c['reference_category'] == 'passport']
    assert check['status'] == status

"""Document filters affect the view while the complete correction receipt remains intact."""
import pytest
from streamlit.testing.v1 import AppTest

from i18n import t
from validator import run_validation
from scorer import calculate_score


@pytest.mark.parametrize('lang', ['en', 'ar'])
def test_every_problem_is_numbered_once_and_the_receipt_stays_complete(complete_extraction, lang):
    data = complete_extraction
    data.visa_form.passport_number = 'EXAMPLE987'
    data.insurance.valid_until = '2027-01-08'
    issues = run_validation(data)
    result = dict(extraction=data, issues=issues, score=calculate_score(issues))
    ui = AppTest.from_string('''
import streamlit as st
from report_view import render_findings, check_receipt
render_findings(st.session_state.result['issues'], st.session_state.result, st.session_state.lang)
st.session_state.receipt = check_receipt(st.session_state.result)
''', default_timeout=30)
    ui.session_state.result = result
    ui.session_state.lang = lang
    ui.run()
    assert not ui.exception
    findings = [issue for issue in issues if issue.affects_score]
    bodies = [item.proto.body for item in ui.get('html')]
    assert sum('class="problem-no"' in body for body in bodies) == len(findings)
    assert sum(body.count('href="#problem-') for body in bodies) == len(findings)  # the at-a-glance list
    assert len(ui.session_state.receipt['corrections']) == len(findings)
    assert t('summary_heading', lang) in ''.join(bodies)

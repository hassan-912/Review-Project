"""Document filters affect the view while the complete correction receipt remains intact."""
import pytest
from streamlit.testing.v1 import AppTest

from i18n import t
from validator import run_validation
from scorer import calculate_score


@pytest.mark.parametrize('lang', ['en', 'ar'])
def test_document_filter_preserves_complete_correction_receipt(complete_extraction, lang):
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
    complete_receipt = ui.session_state.receipt
    findings = [issue for issue in issues if issue.affects_score]
    document = findings[0].document_name
    ui.selectbox(key=f'correction_document_filter_{lang}').set_value(document).run()
    assert not ui.exception
    expected = sum(issue.document_name == document for issue in findings)
    assert len(ui.get('html')) >= expected
    assert any(c.value == t('report_visible_findings', lang, shown=expected, total=len(findings)) for c in ui.caption)
    assert ui.session_state.receipt == complete_receipt
    ui.selectbox(key=f'correction_document_filter_{lang}').set_value('__all_documents__').run()
    assert not ui.exception
    assert any(c.value == t('report_visible_findings', lang, shown=len(findings), total=len(findings)) for c in ui.caption)

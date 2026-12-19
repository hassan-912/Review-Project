"""Totals per client file and per month: what the office actually pays for."""
import pytest
import cost_dashboard as dashboard


def row(id,review,stamp,inp,out,usd,egp=None,known=True,purpose='review'):
    return dict(id=id,review_id=review,purpose=purpose,user_id='u',username='Synthetic user',model='gemini-3.6-flash',
                created_at=stamp,status='completed',input_tokens=inp,billable_output_tokens=out,
                cost_usd=usd,cost_egp=egp if egp is not None else (usd*50 if usd is not None else None),usage_known=known,files=[])


def test_one_client_file_with_reading_and_review_rows_counts_once():
    rows=[row('e1','r1','2026-12-01T10:00:00Z',1000,100,.01,purpose='extraction'),
          row('e2','r1','2026-12-01T10:01:00Z',3000,300,.03),
          row('e3','r2','2026-12-02T10:00:00Z',2000,200,.02)]
    files=dashboard.review_totals(rows)
    assert len(files)==2
    first=next(f for f in files if f['review_id']=='r1')
    assert first['requests']==2 and first['input_tokens']==4000 and first['billable_output_tokens']==400
    assert first['cost_usd']==pytest.approx(.04)
    # The old per-row average would say 0.02; per client file it is 0.03.
    assert dashboard.average(files,'cost_usd')==pytest.approx(.03)


def test_unknown_cost_marks_the_file_instead_of_counting_as_zero():
    rows=[row('e1','r1','2026-12-01T10:00:00Z',1000,100,.01),
          row('e2','r1','2026-12-01T10:01:00Z',None,None,None,known=False)]
    [only]=dashboard.review_totals(rows)
    assert only['unknown']==1 and only['cost_usd']==pytest.approx(.01)


def test_months_use_cairo_time_and_average_per_client_file():
    rows=[row('e1','r1','2026-11-30T22:30:00Z',1000,100,.01),  # 00:30 on 1 Dec in Cairo
          row('e2','r2','2026-11-15T10:00:00Z',2000,200,.02),
          row('e3','r2','2026-11-15T10:01:00Z',2000,200,.02,purpose='extraction')]
    months={m['month']:m for m in dashboard.monthly_totals(rows)}
    assert set(months)=={'2026-11','2026-12'}
    assert months['2026-12']['files']==1 and months['2026-12']['cost_usd']==pytest.approx(.01)
    assert months['2026-11']['files']==1 and months['2026-11']['requests']==2
    assert months['2026-11']['cost_usd']==pytest.approx(.04)
    assert months['2026-11']['avg_cost_usd_per_file']==pytest.approx(.04)
    assert [m['month'] for m in dashboard.monthly_totals(rows)]==['2026-12','2026-11']


def test_calculator_starts_from_real_file_averages_and_gives_a_monthly_total():
    from streamlit.testing.v1 import AppTest
    ui=AppTest.from_string("""
from cost_dashboard import render_estimator
render_estimator('en',{'usd_egp':50,'fx_date':'2026-12-18'},defaults=dict(incoming=60000,outgoing=6000))
""")
    ui.run()
    assert not ui.exception
    assert ui.number_input(key='cost_estimate_input').value==60000
    assert ui.number_input(key='cost_estimate_output').value==6000
    ui.selectbox(key='cost_estimate_model').set_value('gemini-3.5-flash-lite').run()
    ui.number_input(key='cost_estimate_files').set_value(100).run()
    # Flash-Lite: 60,000 x 0.30 + 6,000 x 2.5 = 0.033 USD a file, 3.30 a month for 100 files.
    values={m.label:m.value for m in ui.metric}
    assert values['Estimated cost (USD)']=='0.033000'
    assert values['Estimated cost per month (USD)']=='3.30'

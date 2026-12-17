"""The whole-file section renders in both languages, above the findings, with both drafts downloadable."""
import pytest
from streamlit.testing.v1 import AppTest

ADVICE = dict(verdict='inconsistent', model='gemini-3.8-flash', language='en',
              checks=[dict(topic='trip_dates', status='mismatch', note=None, explanation='Hotel <b>ends</b> early.',
                           facts=[dict(document='hotel_booking', file='h.pdf', page=1, field='check_out', value='2027-01-25', certain=True)])],
              recommendations=[dict(priority='must_fix', document='Hotel booking', action='Extend it by $2 nights')],
              travel_plan=[dict(date='2027-01-20', city='Paris', plan='Arrive', transport='', overnight='Hotel')],
              motivation_letter='Dear Consul,\n[employer]', placeholders=['[employer]'], unsupported=[])


def page(advice, lang):
    from narrative_reviewer.advisor_ui import render_advice
    render_advice(dict(file_advice=advice), lang)


@pytest.mark.parametrize('lang,heading', [('en', 'Does the whole file match?'), ('ar', 'هل الملف متطابق بالكامل؟')])
def test_section_renders(lang, heading):
    app = AppTest.from_function(page, args=(ADVICE, lang), default_timeout=20).run()
    assert not app.exception
    assert app.subheader[0].value == heading and app.error and app.text_area[0].value.startswith('Dear Consul')
    assert not any('early' in item.value for item in app.text) and not app.caption  # values only, no descriptions
    assert len(app.dataframe) == 2  # the differing values, and the travel plan


def test_nothing_is_shown_without_advice():
    app = AppTest.from_function(page, args=(None, 'en'), default_timeout=20).run()
    assert not app.exception and not app.subheader

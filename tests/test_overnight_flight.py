"""A flight that leaves late and lands after midnight starts the trip on the day it lands."""
import re
import runpy
from pathlib import Path

import pytest

from gemini_extraction.bridge import apply
from tests.test_gemini_bridge import TRIP, doc, local_data
from writing_review import writing_recommendations
from validator import _check_date_alignment, _check_employment_leave_dates, trip_window


@pytest.fixture
def overnight(complete_extraction):
    """Leaves 31 Dec, lands 1 Jan: every other document in the fixture starts on 1 Jan."""
    complete_extraction.flight.departure_date = '2026-12-31'
    complete_extraction.flight.arrival_date = '2027-01-01'
    return complete_extraction


def starts(issues):
    return [(i.document_name, i.field_name, i.found_value, i.expected_value) for i in issues]


def test_correct_overnight_file_is_clean(overnight):
    assert _check_date_alignment(overnight) == []
    assert str(trip_window(overnight)[0]) == '2027-01-01'


def test_hotel_after_the_landing_day_is_still_an_error(overnight):
    overnight.hotel[0].check_in_date = '2027-01-02'
    [issue] = _check_date_alignment(overnight)
    assert (issue.field_name, issue.found_value, issue.expected_value) == ('check_in_date', '2027-01-02', '2027-01-01')
    assert issue.affects_score


def test_hotel_on_the_departure_day_of_an_overnight_flight_is_an_error(overnight):
    overnight.hotel[0].check_in_date = '2026-12-31'
    assert ('Hotel Reservation', 'check_in_date', '2026-12-31', '2027-01-01') in starts(_check_date_alignment(overnight))


def test_form_arrival_must_be_the_landing_day(overnight):
    overnight.visa_form.intended_arrival = '2026-12-31'
    assert ('Visa Application Form', 'intended_arrival', '2026-12-31', '2027-01-01') in starts(_check_date_alignment(overnight))


def test_letter_and_plan_may_start_on_the_day_of_departure(overnight):
    overnight.cover_letter_text.start_date = '2026-12-31'
    overnight.travel_plan.start_date = '2026-12-31'
    first = overnight.travel_plan.days[0].model_copy(update={'date': '2026-12-31'})
    overnight.travel_plan.days.insert(0, first)
    assert _check_date_alignment(overnight) == []


def test_letter_before_the_flight_is_still_an_error(overnight):
    overnight.cover_letter_text.start_date = '2026-12-30'
    assert any(i.document_name == 'Cover Letter' for i in _check_date_alignment(overnight))


def test_leave_still_counts_from_the_day_the_client_leaves(overnight):
    # Leave starting on the departure day is too late, although the landing is a day later.
    overnight.employment.approved_leave_start = '2026-12-31'
    assert any(i.document_name == 'Flight Reservation' for i in _check_employment_leave_dates(overnight))


def test_unknown_landing_day_asks_for_a_check_instead_of_claiming_an_error(overnight):
    overnight.flight.arrival_date = None
    [issue] = _check_date_alignment(overnight)
    assert issue.field_name == 'check_in_date' and not issue.affects_score
    assert 'landing' in issue.recommended_fix and issue.title_ar and issue.fix_ar


def test_unknown_landing_day_is_an_error_when_the_form_agrees_with_the_departure(complete_extraction):
    complete_extraction.hotel[0].check_in_date = '2027-01-02'
    [issue] = _check_date_alignment(complete_extraction)
    assert issue.affects_score


@pytest.mark.parametrize('landing', ['2026-12-30', '2027-01-09', 'unreadable'])
def test_impossible_landing_day_is_not_trusted(overnight, landing):
    overnight.flight.arrival_date = landing
    [issue] = _check_date_alignment(overnight)
    assert issue.field_name == 'check_in_date' and not issue.affects_score


def test_landing_date_reaches_the_review_from_gemini():
    flight = doc('flight_booking', {'passenger_name': 'ALI HASSAN', 'outbound_date': '09/01/2027',
                                    'outbound_arrival_date': '10/01/2027', 'return_date': '20/01/2027', 'outbound_to': 'Madrid'},
                 file_id='F3', filename='flight.pdf', category='flight')
    data = apply(local_data(), [TRIP[0], TRIP[1], flight, TRIP[3]])
    assert data.flight.arrival_date == '2027-01-10'
    assert _check_date_alignment(data) == []


def test_date_table_shows_the_overnight_file_as_aligned(overnight):
    rows = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'app.py'))['timeline_rows'](overnight, _check_date_alignment(overnight), 'en')
    status = {name: state for name, _, _, state in rows}
    assert [state for name, state in status.items() if 'etter' not in name] == ['aligned'] * (len(status) - 1), status


def test_date_table_says_check_when_the_landing_day_is_unknown(overnight):
    from i18n import t
    overnight.flight.arrival_date = None
    rows = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'app.py'))['timeline_rows'](overnight, _check_date_alignment(overnight), 'en')
    assert [state for name, _, _, state in rows if name == t('doc_hotel', 'en')] == ['check']


@pytest.mark.parametrize('landing,asks', [('2027-01-01', False), (None, True)])
def test_writing_advice_accepts_a_plan_that_starts_on_the_departure_evening(overnight, landing, asks):
    from i18n import t
    overnight.flight.arrival_date = landing
    overnight.travel_plan.start_date = '2026-12-31'
    overnight.travel_plan.days.insert(0, overnight.travel_plan.days[0].model_copy(update={'date': '2026-12-31'}))
    reasons = [edit.reason for edit in writing_recommendations(overnight)['travel_plan']]
    assert (t('write_plan_dates', 'en') in reasons) is asks


@pytest.mark.parametrize('leaves,lands,same_day', [('09:30', '13:55', True), ('23:50', '04:10', False)])
def test_ticket_reader_leaves_an_after_midnight_landing_date_unknown(leaves, lands, same_day):
    from booking_template_extractor import parse_flight_v1_lines
    from tests.test_offline_spain_extraction import flight_lines, line
    rows = flight_lines()
    times = [row for row in rows if re.match(r'\d{1,2}:\d{2} ', row['text'])][:2]
    for row, clock in zip(times, (leaves, lands)):
        row['text'] = clock + ' ' + row['text'].split(' ', 1)[1]
    result = parse_flight_v1_lines(rows, [line('Anna Tester', page=3)])
    values = result['values']
    assert result['status'] == 'extracted', result['limitations']
    assert values['outbound_arrival_date'] == (values['outbound_departure_date'] if same_day else None)


def test_unclear_landing_date_is_not_used():
    flight = doc('flight_booking', {'passenger_name': 'ALI HASSAN', 'outbound_date': '10/01/2027',
                                    'outbound_arrival_date': '11/01/2027', 'return_date': '20/01/2027', 'outbound_to': 'Madrid'},
                 file_id='F3', filename='flight.pdf', category='flight', low=('outbound_arrival_date',))
    data = apply(local_data(), [TRIP[0], TRIP[1], flight, TRIP[3]])
    assert data.flight.arrival_date is None
    assert _check_date_alignment(data) == []

"""Whole-file advice: the model only points at facts; code decides verdicts and flags invented details."""
import json
import threading
from types import SimpleNamespace

import httpx
import pytest

import gemini_gate
from narrative_reviewer import advisor
from narrative_reviewer.advisor import Advice, build_brief, finalize


def field(value, status='extracted'):
    return dict(value=value, normalized_value=value, status=status, sources=[{'page': 1}])


def result():
    records = [
        dict(category='passport', doc_type='passport', source_file='p.pdf', fields=dict(passport_number=field('A1'), full_name=field('Test Person'))),
        dict(category='visa_form', doc_type='application_form', source_file='a.pdf', fields=dict(
            passport_number=field('A2'), intended_arrival=field('2027-01-20'), intended_departure=field('2027-01-22'))),
        dict(category='hotel', doc_type='hotel_booking', source_file='h.pdf', fields=dict(city=field('Paris', 'needs_review'), empty=field(None))),
    ]
    return dict(extraction=SimpleNamespace(local_results=records), issues=[], review_country='France')


def ids(brief, name):
    return [fact['id'] for fact in brief['facts'] if fact['field'] == name]


def advice(**values):
    return Advice(**{**dict(checks=[], recommendations=[]), **values})


def test_brief_has_values_only_and_finds_the_trip():
    brief = build_brief(result(), 'en')
    assert brief['trip'] == dict(start='2027-01-20', end='2027-01-22', country='France')
    assert len(brief['facts']) == 6 and all(fact['value'] for fact in brief['facts'])


def test_one_document_is_not_compared():
    single = result(); single['extraction'].local_results = single['extraction'].local_results[:1]
    assert build_brief(single, 'en') is None


def test_code_overrides_a_false_match_on_passport_numbers():
    brief = build_brief(result(), 'en')
    final = finalize(advice(checks=[dict(topic='passport', status='match', explanation='same', fact_ids=ids(brief, 'passport_number'))]), brief)
    assert final['verdict'] == 'inconsistent' and final['checks'][0]['note'] == 'advice_code_override'


def test_unknown_facts_are_dropped_and_uncertain_ones_prove_nothing():
    brief = build_brief(result(), 'en')
    final = finalize(advice(checks=[
        dict(topic='identity', status='mismatch', explanation='x', fact_ids=['f99']),
        dict(topic='destination', status='mismatch', explanation='x', fact_ids=ids(brief, 'city'))]), brief)
    assert [(item['topic'], item['status']) for item in final['checks']] == [('destination', 'unclear')]
    assert final['verdict'] == 'unclear'


def test_plan_covers_every_day_and_invented_details_are_flagged():
    brief = build_brief(result(), 'en')
    final = finalize(advice(
        travel_plan=[dict(date='2027-01-20', city='Paris', plan='Arrive'), dict(date='2029-01-01', city='Rome', plan='No')],
        motivation_letter='I travel on 20 January 2027 until 25 January 2027 and earn 45,000 EGP. [employer]'), brief)
    assert [day['date'] for day in final['travel_plan']] == ['2027-01-20', '2027-01-21', '2027-01-22']
    assert final['placeholders'] == ['[employer]'] and final['unsupported'] == ['25 January 2027', '45,000']


def test_request_sends_no_documents_and_uses_the_review_model(monkeypatch):
    monkeypatch.setattr(advisor, 'setting', lambda name: 'k')
    monkeypatch.setattr(advisor, 'configured_models', lambda: ('gemini-3.8-flash', 'gemini-3.6-flash'))
    monkeypatch.setattr(gemini_gate, 'take_slot', lambda *a, **k: None)
    seen = []
    def handler(request):
        seen.append(request)
        chunk = {'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': advice().model_dump_json()}]}}],
                 'usageMetadata': {'promptTokenCount': 5, 'candidatesTokenCount': 5, 'totalTokenCount': 10}}
        return httpx.Response(200, text='data: ' + json.dumps(chunk) + '\n\n')
    usage = []
    reply = advisor.advise(build_brief(result(), 'en'), usage.append, transport=httpx.MockTransport(handler))
    assert 'gemini-3.8-flash' in str(seen[0].url) and b'inlineData' not in seen[0].content
    assert reply['model'] == 'gemini-3.8-flash' and len(usage) == 1


def test_a_reply_dropped_half_way_is_asked_for_again(monkeypatch):
    monkeypatch.setattr(advisor, 'setting', lambda name: 'k')
    monkeypatch.setattr(advisor, 'configured_models', lambda: ('gemini-3.5-flash-lite',))
    monkeypatch.setattr(gemini_gate, 'take_slot', lambda *a, **k: None)
    calls, usage = [], []
    def handler(request):
        calls.append(request)
        whole = len(calls) > 1
        text = advice().model_dump_json()
        candidate = {'content': {'parts': [{'text': text if whole else text[:20]}]}, **({'finishReason': 'STOP'} if whole else {})}
        chunk = {'candidates': [candidate], 'usageMetadata': {'promptTokenCount': 5, 'candidatesTokenCount': 5, 'totalTokenCount': 10}}
        return httpx.Response(200, text='data: ' + json.dumps(chunk) + '\n\n')
    advisor.advise(build_brief(result(), 'en'), usage.append, transport=httpx.MockTransport(handler))
    assert len(calls) == 2 and len(usage) == 2


def named(surname, given, other, other_field='insured_name'):
    data = result()
    data['extraction'].local_results = [
        dict(doc_type='passport', source_file='p.pdf', fields=dict(surname=field(surname), given_names=field(given),
             issue_date=field('2025-04-07'), expiry_date=field('2032-04-06'))),
        dict(doc_type='insurance', source_file='i.pdf', fields={other_field: field(other),
             'valid_from': field('2025-04-07'), 'valid_until': field('2032-04-06')})]
    return build_brief(data, 'en')


@pytest.mark.parametrize('other,status', [('Ali Omar Tester', 'unclear'), ('Ali Zaki Tester', 'mismatch')])
def test_a_shortened_name_is_not_a_conflict_but_another_name_is(other, status):
    brief = named('Tester', 'Ali Omar Samy', other)
    used = ids(brief, 'surname') + ids(brief, 'given_names') + ids(brief, 'insured_name')
    final = finalize(advice(checks=[dict(topic='identity', status='mismatch', explanation='x', fact_ids=used)]), brief)
    assert final['checks'][0]['status'] == status


def test_a_policy_running_for_the_whole_passport_validity_is_normal():
    brief = named('Tester', 'Ali', 'Ali Tester')
    final = finalize(advice(checks=[dict(topic='insurance', status='match', explanation='x',
                                         fact_ids=ids(brief, 'valid_from') + ids(brief, 'valid_until'))]), brief)
    assert final['checks'][0]['status'] == 'match' and not final['recommendations']


def test_a_file_with_unread_documents_is_never_called_consistent():
    data = result()
    data['gemini_extraction'] = dict(missed=['flight.pdf', 'contract.pdf'], core_files=['flight.pdf', 'p.pdf'])
    brief = build_brief(data, 'en')
    facts = [fact['id'] for fact in brief['facts'][1:2]] * 1 + ids(brief, 'intended_arrival')
    final = finalize(advice(checks=[dict(topic='other', status='match', explanation='x', fact_ids=facts)]), brief)
    assert final['checks'][0]['status'] == 'match' and final['verdict'] == 'unclear' and final['unread'] == ['flight.pdf']


@pytest.mark.parametrize('lands,start', [('2027-01-20', '2027-01-20'), (None, '2027-01-19'), ('2027-01-29', '2027-01-19')])
def test_an_overnight_flight_starts_the_trip_on_its_printed_landing_day(lands, start):
    data = result()
    data['extraction'].local_results.append(dict(category='flight', doc_type='flight_booking', source_file='f.pdf', fields=dict(
        outbound_date=field('2027-01-19'), outbound_arrival_date=field(lands), return_date=field('2027-01-22'))))
    assert build_brief(data, 'en')['trip']['start'] == start


@pytest.mark.parametrize('city,status', [('PARIS', 'match'), ('Paris Charles de Gaulle', 'match'), ('Rome', 'mismatch'), ('Atlantis', 'mismatch')])
def test_a_city_inside_the_destination_country_is_never_a_conflict(city, status):
    data = result()
    data['extraction'].local_results[1]['fields']['destination_country'] = field('France')
    data['extraction'].local_results[2]['fields']['city'] = field(city)
    brief = build_brief(data, 'en')
    used = ids(brief, 'destination_country') + ids(brief, 'city')
    final = finalize(advice(checks=[dict(topic='destination', status='mismatch', explanation='x', fact_ids=used)]), brief)
    assert final['checks'][0]['status'] == status

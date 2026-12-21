"""Business trips get two extra cards (invitation, employer statement). While the checks are being built,
only the super admin can open Business. Invented people only."""
import pytest

from i18n import t
from review_checklist import build_checklist
from test_review_checklist import record, result
from uploads import (BUSINESS_UPLOAD_SLOTS, CATEGORIES, USA_CATEGORIES, allowed_upload_categories, trip_type_open,
                     upload_slot_category, upload_slot_order)


def test_business_adds_both_cards_right_after_the_employment_card():
    slots = upload_slot_order(program='schengen', country='france', trip_type='business')
    at = slots.index('employment')
    assert slots[at + 1:at + 3] == list(BUSINESS_UPLOAD_SLOTS)
    assert not set(BUSINESS_UPLOAD_SLOTS) & set(upload_slot_order(program='schengen', country='france'))
    spain = upload_slot_order(program='schengen', country='spain', trip_type='business')
    assert {'national_id_translation', 'bank_declaration', *BUSINESS_UPLOAD_SLOTS} <= set(spain)
    assert upload_slot_order(program='usa', trip_type='business') == list(USA_CATEGORIES)


def test_business_cards_keep_their_own_category_and_spain_cards_stay_supporting():
    assert [upload_slot_category(slot) for slot in BUSINESS_UPLOAD_SLOTS] == list(BUSINESS_UPLOAD_SLOTS)
    assert upload_slot_category('bank_declaration') == 'supporting'


def test_only_a_business_review_accepts_business_files():
    assert set(allowed_upload_categories('schengen', 'business')) == {'unsorted'} | set(CATEGORIES) | set(BUSINESS_UPLOAD_SLOTS)
    assert set(allowed_upload_categories('schengen', 'tourism')) == {'unsorted'} | set(CATEGORIES)
    assert allowed_upload_categories('usa', None) == USA_CATEGORIES


@pytest.mark.parametrize('role,opened', [('super_admin', True), ('admin', False), ('staff', False), (None, False)])
def test_business_opens_for_the_super_admin_only_while_it_is_built(role, opened):
    assert trip_type_open('business', role) is opened
    assert trip_type_open('tourism', role) is True


@pytest.mark.parametrize('lang', ['en', 'ar'])
def test_both_cards_have_labels(lang):
    for slot in BUSINESS_UPLOAD_SLOTS:
        assert t('doc_' + slot, lang) != 'doc_' + slot


def test_a_business_file_without_the_letters_lists_them_as_missing():
    business = build_checklist(result(trip_type='business'))
    assert set(BUSINESS_UPLOAD_SLOTS) <= set(business['missing'])
    tourism = build_checklist(result(trip_type='tourism'))
    assert not set(BUSINESS_UPLOAD_SLOTS) & set(tourism['missing'])


def test_letters_that_were_read_are_listed_under_their_own_card():
    data = result(trip_type='business')
    data['extraction'].local_results += [
        record('business_invitation', 'business_invitation', 'invite.pdf', inviting_company='Synthetic Fair GmbH'),
        record('company_statement', 'company_statement', 'statement.pdf', company_name='Synthetic Trading Co')]
    data['source_files'].update(business_invitation=[('invite.pdf', b'')], supporting=[('statement.pdf', b'')])
    checklist = build_checklist(data)
    files = {group['category']: group['files'] for group in checklist['documents']}
    assert files['business_invitation'] == [('invite.pdf', 'reviewed')]
    assert files['company_statement'] == [('statement.pdf', 'reviewed')]  # uploaded in the supporting box
    assert not set(BUSINESS_UPLOAD_SLOTS) & set(checklist['missing'])


def test_gemini_readings_of_the_letters_keep_their_own_category():
    from gemini_extraction.bridge import CATEGORY
    assert [CATEGORY[slot] for slot in BUSINESS_UPLOAD_SLOTS] == list(BUSINESS_UPLOAD_SLOTS)


@pytest.mark.parametrize('role,shown', [('super_admin', True), ('admin', False)])
def test_the_business_upload_opens_for_the_super_admin_only(role, shown):
    import accounts
    from streamlit.testing.v1 import AppTest
    ui = AppTest.from_string('''
import app
app._init_session_state()
app.render_upload_ui()
''', default_timeout=30)
    ui.session_state.actor = accounts.Actor('00000000-0000-0000-0000-000000000001', 'test@example.com', True, role, 'owner')
    ui.session_state.schengen_country = 'france'
    ui.session_state.trip_type = 'business'
    ui.run()
    labels = [uploader.proto.label for uploader in ui.get('file_uploader')]
    assert not ui.exception
    # One box for every trip type: Gemini finds the invitation and the company letter itself.
    assert labels == ([t('one_box_title')] if shown else [])  # Business stays with the super admin for now

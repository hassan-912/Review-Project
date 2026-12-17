from gemini_extraction.payload import SourceFile
from gemini_extraction.schema import ExtractedDocument, ExtractionReply
from gemini_extraction.validate import check, to_box
from passport_template_extractor import check_digit


def source(file_id='F1', name='doc.pdf', category='passport', text='', pages=1):
    item = SourceFile(file_id, name, category, 'application/pdf', b'%PDF', pages)
    for page in range(1, pages + 1):
        item._text[page] = text
    return item


def document(doc_type, fields, file_id='F1', **extra):
    readings = [dict(name=name, page=1, **(value if isinstance(value, dict) else {'value': value}))
                for name, value in fields.items()]
    return ExtractedDocument(file_id=file_id, pages=[1], doc_type=doc_type, fields=readings, **extra)


def run(doc, item, local=()):
    [checked] = check(ExtractionReply(documents=[doc]), [item], list(local))
    return checked


def test_quote_found_in_text_layer_gives_high():
    checked = run(document('hotel_booking', {'check_in': '21 Nov 2026'}), source(category='hotel', text='Check in: 21 Nov 2026'))
    field = checked.fields['check_in']
    assert (field.confidence, field.normalized) == ('high', '2026-11-21')


def test_value_not_printed_anywhere_cannot_be_high():
    item = source(category='hotel', text='Check in: 22 Nov 2026')
    assert run(document('hotel_booking', {'check_in': '21 Nov 2026'}), item).fields['check_in'].confidence == 'medium'
    missing = document('hotel_booking', {'check_in': {'value': None, 'legible': False}})
    field = run(missing, item).fields['check_in']
    assert field.confidence == 'low' and field.reasons


def test_unparseable_date_is_low():
    field = run(document('hotel_booking', {'check_in': 'next Tuesday'}), source(category='hotel', text='next Tuesday')).fields['check_in']
    assert field.confidence == 'low' and 'date' in field.reasons[0]


def mrz(number='A12345678', birth='900321', expiry='310101', flip=False):
    line1 = 'P<EGYHASSAN<<ALI<MOHAMED' + '<' * 20
    body = number.ljust(9, '<') + check_digit(number.ljust(9, '<')) + 'EGY' + birth + check_digit(birth) + 'M' + expiry + check_digit(expiry)
    optional = '<' * 14
    line2 = body + optional + '<'
    line2 += check_digit(line2[:10] + line2[13:20] + line2[21:43])
    if flip:
        line2 = line2[:9] + str((int(line2[9]) + 1) % 10) + line2[10:]
    return [line1[:44], line2]


PASSPORT = {'passport_number': 'A12345678', 'date_of_birth': '21/03/1990', 'expiry_date': '01/01/2031'}


def test_mrz_confirms_passport_fields():
    checked = run(document('passport', PASSPORT, mrz_lines=mrz()), source(text='scan without text'))
    assert {name: field.confidence for name, field in checked.fields.items()} == {
        'passport_number': 'high', 'date_of_birth': 'high', 'expiry_date': 'high'}


def test_mrz_check_digit_failure_makes_passport_number_low():
    checked = run(document('passport', PASSPORT, mrz_lines=mrz(flip=True)), source(text='A12345678'))
    assert checked.fields['passport_number'].confidence == 'low'
    assert 'check digit' in ' '.join(checked.fields['passport_number'].reasons)


def test_mrz_and_visual_disagree_is_low():
    checked = run(document('passport', {**PASSPORT, 'passport_number': 'A12345679'}, mrz_lines=mrz()), source(text='A12345679'))
    assert checked.fields['passport_number'].confidence == 'low'


def test_bank_totals_that_do_not_add_up_are_low():
    values = {'opening_balance': '1,000.00', 'total_credits': '500.00', 'total_debits': '200.00', 'closing_balance': '1,400.00'}
    checked = run(document('bank_statement', values), source(category='bank_statement', text=' '.join(values.values())))
    assert checked.fields['closing_balance'].confidence == 'low'
    assert 'add up' in ' '.join(checked.fields['closing_balance'].reasons)
    good = {**values, 'closing_balance': '1,300.00'}
    assert run(document('bank_statement', good), source(category='bank_statement', text=' '.join(good.values()))).fields['closing_balance'].confidence == 'high'


def test_broken_running_balance_is_low():
    rows = [{'date': '01/10/2026', 'credit': '100.00', 'balance': '1100.00'},
            {'date': '02/10/2026', 'debit': '50.00', 'balance': '1000.00'}]
    values = {'opening_balance': '1000.00', 'closing_balance': '1000.00'}
    checked = run(document('bank_statement', values, transactions=rows), source(category='bank_statement', text='1000.00'))
    assert checked.fields['closing_balance'].confidence == 'low'
    assert checked.extras['running_balance_breaks'] == 1


def test_date_order_and_hotel_nights():
    item = source(category='hotel', text='24 Nov 2026 21 Nov 2026 2')
    checked = run(document('hotel_booking', {'check_in': '24 Nov 2026', 'check_out': '21 Nov 2026'}), item)
    assert checked.fields['check_in'].confidence == checked.fields['check_out'].confidence == 'low'
    item = source(category='hotel', text='21 Nov 2026 24 Nov 2026 2')
    checked = run(document('hotel_booking', {'check_in': '21 Nov 2026', 'check_out': '24 Nov 2026', 'nights': '2'}), item)
    assert checked.fields['nights'].confidence == 'low' and checked.fields['check_in'].confidence == 'high'


def test_local_parser_disagreement_is_low_and_agreement_is_high():
    local = [{'category': 'hotel', 'source_file': 'doc.pdf', 'status': 'extracted',
              'fields': {'check_in_date': {'value': '2026-11-21', 'status': 'extracted'}}}]
    agree = run(document('hotel_booking', {'check_in': '21/11/2026'}), source(category='hotel', text='scan'), local)
    assert agree.fields['check_in'].confidence == 'high'
    differ = run(document('hotel_booking', {'check_in': '22/11/2026'}), source(category='hotel', text='22/11/2026'), local)
    assert differ.fields['check_in'].confidence == 'low' and 'local reader' in differ.fields['check_in'].reasons[0]


def test_arabic_digits_and_letters_are_grounded():
    checked = run(document('national_id', {'national_id_number': '٢٩٠٠٣٢١٠١٢٣٤٥٦'}), source(category='supporting', text='الرقم القومي ٢٩٠٠٣٢١٠١٢٣٤٥٦'))
    assert checked.fields['national_id_number'].confidence == 'high'
    assert run(document('national_id', {'national_id_number': '2900321'}), source(category='supporting', text='2900321')).fields['national_id_number'].confidence == 'low'


def test_box_converted_from_gemini_scale():
    assert to_box([100, 200, 300, 400]) == [0.2, 0.1, 0.4, 0.3]
    assert to_box([300, 200, 100, 400]) is None and to_box([0, 0, 1200, 10]) is None and to_box(None) is None


def test_miscounted_mrz_fillers_do_not_mark_passport_fields_low():
    lines = mrz()
    short = [lines[0].rstrip('<') + '<<<', lines[1]]          # line 1 fillers miscounted
    checked = run(document('passport', PASSPORT, mrz_lines=short), source(text='scan'))
    assert checked.fields['passport_number'].confidence == 'high'
    garbled = [lines[0], lines[1][:40]]                          # line 2 too short: no evidence either way
    checked = run(document('passport', PASSPORT, mrz_lines=garbled), source(text='scan'))
    assert checked.fields['passport_number'].confidence == 'medium' and checked.extras['mrz_status'] == 'unreadable_mrz'


def test_value_inside_another_number_is_not_printed():
    item = source(category='bank_statement', text='Account 1220000 balance 1,200.00')
    checked = run(document('bank_statement', {'total_debits': '200.00', 'account_number': '22000'}), item)
    assert checked.fields['total_debits'].confidence == 'medium'
    assert checked.fields['account_number'].confidence == 'medium'
    spaced = run(document('passport', {'passport_number': 'A12345678'}), source(text='No. A 123 456 78'))
    assert spaced.fields['passport_number'].confidence == 'high'


def test_local_text_that_is_contained_counts_as_agreement():
    local = [{'category': 'hotel', 'source_file': 'doc.pdf', 'status': 'extracted',
              'fields': {'location': {'value': '12 Street, Madrid, Spain', 'status': 'extracted'},
                         'reserved_for': {'value': 'Anna Tester', 'status': 'extracted'}}}]
    checked = run(document('hotel_booking', {'city': 'Madrid, Spain', 'guest_name': 'Anna Tester, 1 adult'}),
                  source(category='hotel', text='scan'), local)
    assert checked.fields['city'].confidence == 'high' and checked.fields['guest_name'].confidence == 'high'
    differ = run(document('hotel_booking', {'guest_name': 'Omar Saleh'}), source(category='hotel', text='scan'), local)
    assert differ.fields['guest_name'].confidence == 'low'


def test_a_name_word_dropped_by_the_model_is_restored_from_code_line_and_print():
    reading = lambda value, quote: {'given_names': {'value': value, 'quote': quote}}
    dropped = run(document('passport', reading('ALI', 'ALI MOHAMED HASSAN'), mrz_lines=mrz()), source(text='')).fields['given_names']
    assert dropped.value == 'ALI MOHAMED' and dropped.confidence == 'high'
    conflict = run(document('passport', reading('ALI SAMY', 'ALI SAMY HASSAN'), mrz_lines=mrz()), source(text='')).fields['given_names']
    assert conflict.value == 'ALI SAMY' and conflict.confidence == 'low'
    whole = run(document('passport', reading('ALI MOHAMED HASSAN', 'ALI MOHAMED HASSAN'), mrz_lines=mrz()), source(text='')).fields['given_names']
    assert whole.value == 'ALI MOHAMED' and whole.confidence == 'high'

"""Corrections PDF in the reviewer's print layout (invented data only)."""
from io import BytesIO

import pymupdf
import pytest
from PIL import Image

from corrections_pdf import build_corrections_pdf
from i18n import t
from validator import Severity, ValidationIssue


def png(width, height):
    buffer = BytesIO(); Image.new('RGB', (width, height), 'white').save(buffer, 'PNG'); return buffer.getvalue()


def issue(number, severity='HIGH', field='full_name'):
    return ValidationIssue(document_name='Hotel Reservation', field_name=field, found_value=f'WRONG{number:03d}',
        expected_value=f'RIGHT{number:03d}', severity=Severity[severity], recommended_fix='Synthetic fix.',
        message_key='validation.04', evidence=[dict(source_file=f'synthetic-{number}.pdf', page=1)])


def pages(raw):
    with pymupdf.open(stream=raw, filetype='pdf') as pdf:
        return [page.get_text() for page in pdf], sum(len(page.get_images()) for page in pdf)


def test_no_card_is_split_across_two_pages_even_with_a_very_tall_picture():
    issues = [issue(number) for number in range(1, 10)]
    tall = {3: [png(700, 4000)], 6: [png(900, 200), (png(900, 200), 'correct'), png(600, 900)]}
    raw = build_corrections_pdf(issues, images=lambda item: tall.get(int(item.found_value[-3:]), [png(900, 160)]),
                                note=lambda item: 'NOTE' + item.found_value[-3:])
    texts, _ = pages(raw)
    assert len(texts) > 2
    for number in range(1, 10):
        holding = [page for page, text in enumerate(texts) if f'WRONG{number:03d}' in text or f'NOTE{number:03d}' in text]
        assert len(set(holding)) == 1, number  # value boxes and note on the same page


def test_summary_and_header_come_first():
    raw = build_corrections_pdf([issue(1, 'LOW'), issue(2, 'CRITICAL')], client_name='SAMPLE CLIENT', destination='France')
    first = pages(raw)[0][0]
    assert 'SAMPLE CLIENT' in first and 'France' in first
    assert first.index(t('pdf_summary', 'en')) < first.index('WRONG002') < first.index('WRONG001')  # most severe first


def test_arabic_destination_name():
    first = pages(build_corrections_pdf([issue(1)], 'ar', destination='France'))[0][0]
    assert t('country_france', 'ar') in first


def test_note_falls_back_to_the_arabic_message():
    plain = issue(1)
    def broken(item):
        raise RuntimeError('synthetic')
    for note in (None, broken, lambda item: ''):
        text = ' '.join(pages(build_corrections_pdf([plain], note=note))[0])
        assert t('pdf_team_note', 'en') in text and plain.fix_ar.split()[0] in text


def test_red_and_green_pictures_are_both_printed_and_labelled():
    raw = build_corrections_pdf([issue(1)], images=lambda item: [png(900, 160), (png(800, 150), 'correct')])
    texts, images = pages(raw)
    assert images == 2 and t('pdf_shot_wrong', 'en') in texts[0] and t('pdf_shot_match', 'en') in texts[0]


@pytest.mark.parametrize('lang', ['en', 'ar'])
def test_missing_passport_card_has_no_pictures(lang):
    raw = build_corrections_pdf([issue(1, 'CRITICAL', 'passport_upload')], lang, images=lambda item: [png(900, 160)])
    texts, images = pages(raw)
    assert images == 0 and t('passport_upload_missing', lang).split()[0] in ' '.join(texts)


@pytest.mark.parametrize('lang', ['en', 'ar'])
def test_latin_parts_of_the_arabic_note_are_printed(lang):
    note = lambda item: 'المكتوب ⁦NOTEVALUE123⁩ في الملف'
    text = ' '.join(pages(build_corrections_pdf([issue(1)], lang, note=note))[0])
    assert 'NOTEVALUE123' in text

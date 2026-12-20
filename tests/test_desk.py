"""Reviewer's desk during a review. Invented pages only."""
from io import BytesIO

import pymupdf
from PIL import Image

import desk


def pdf_page():
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((72, 72), 'Invented page')
        return pdf.tobytes()


def png():
    out = BytesIO()
    Image.new('RGB', (300, 400), 'white').save(out, 'PNG')
    return out.getvalue()


def test_each_file_gives_one_small_picture_and_broken_files_are_skipped():
    pictures = desk.thumbnails({'passport': [('a.pdf', pdf_page())], 'hotel': [('b.png', png()), ('c.pdf', b'not a pdf')]})
    assert len(pictures) == 2 and all(p.startswith('data:image/jpeg;base64,') for p in pictures)


def test_the_notes_follow_the_step_and_pages_take_turns():
    html = desk.desk_html(['data:image/jpeg;base64,AA', 'data:image/jpeg;base64,BB'], 3, 'en')
    assert html.count('class="done"') == 2 and html.count('class="now"') == 1
    assert 'animation-delay:2.4s' in html and 'role="status"' in html


def test_arabic_labels():
    assert 'ملاحظات المراجع' in desk.desk_html([], 1, 'ar')

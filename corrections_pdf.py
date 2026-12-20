"""The downloadable corrections, in the claude.ai reviewer's print layout. MG theme colours.

MG header (client, destination, date), a numbered one-line summary of every problem, one numbered card per
problem (document, values, evidence pictures, the Arabic note for the team), then what was checked.
Every card is measured first so none is split across two pages."""
from __future__ import annotations

import re
from datetime import datetime
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

from fpdf import FPDF
from fpdf.enums import MethodReturnValue, XPos, YPos

import gemini_strings  # noqa: F401  (registers strings)
from i18n import STRINGS, _add, document_label, field_label, issue_text, t
from pdf_report import FONT_ROOT, _plain
from validator import is_issued_insurance_identity

LOGO = Path(__file__).parent / 'assets' / 'mg-logo-white.svg'
# Same values as assets/mg-review.css.
SLATE, INK, MUTED, LINE, PAPER = (45, 56, 69), (23, 32, 42), (91, 103, 115), (220, 226, 232), (246, 247, 249)
OK, OK_SOFT, WARN, BAD, BAD_SOFT = (30, 122, 79), (227, 243, 234), (154, 91, 0), (180, 35, 24), (253, 231, 229)
ARABIC = re.compile(r'[؀-ۿ]')
SEVERITY_ORDER = {'CRITICAL': 0, 'HIGH': 1, 'MEDIUM': 2, 'LOW': 3}
SEVERITY_COLORS = {'CRITICAL': (BAD, BAD_SOFT), 'HIGH': (BAD, BAD_SOFT), 'MEDIUM': (WARN, (253, 243, 222)), 'LOW': (MUTED, PAPER)}
SHOT_MAX_HEIGHT = 55  # mm, as in the reviewer's print layout

_add('pdf_summary', 'All problems at a glance', 'كل المشكلات باختصار')
_add('pdf_shot_wrong', 'Wrong here', 'الخطأ هنا')
_add('pdf_shot_match', 'Should match this', 'يجب أن يطابق هذا')
_add('pdf_team_note', 'Note for the team', 'ملاحظة للفريق')
STATES = {'reviewed': (OK, 'tick'), 'ok': (OK, 'tick'), 'not_read': (WARN, 'bang'), 'verify': (WARN, 'bang'),
          'not_checked': (MUTED, 'dash'), 'missing': (BAD, 'cross'), 'fix': (BAD, 'cross')}


class _Page(FPDF):
    def __init__(self, lang, client_name, destination=''):
        super().__init__()
        self.lang, self.rtl, self.client_name, self.destination = lang, lang == 'ar', client_name, destination
        self.main, self.other = ('NotoNaskhArabic', 'NotoSans') if self.rtl else ('NotoSans', 'NotoNaskhArabic')
        for family in (self.main, self.other):
            for weight, style in (('Regular', ''), ('Bold', 'B')):
                self.add_font(family, style=style, fname=str(FONT_ROOT / f'{family}-{weight}.ttf'))
        self.set_fallback_fonts([self.other])
        self.set_margins(16, 16)
        self.c_margin = 0  # text lines up with the rules and boxes
        self.set_auto_page_break(False)  # blocks are measured first, so none is cut in half

    def text_block(self, text, x, y, width, size=10, bold=False, color=INK, align=None, measure=False):
        """Draw wrapped text in a box and return its height."""
        text = _plain(text)
        arabic = bool(ARABIC.search(text))
        if self.rtl and arabic:  # keep ISO dates in their printed order inside Arabic sentences
            text = re.sub(r'\b\d{4}-\d{2}-\d{2}\b', lambda match: '‎' + match.group() + '‎', text)
        # Shaping left on for a Latin line after an Arabic one can drop the value, so it is reset each time.
        self.set_text_shaping(arabic, direction='rtl') if arabic else self.set_text_shaping(False)
        style = 'B' if bold else ''
        main, other = (self.other, self.main) if arabic and not self.rtl else (self.main, self.other)
        self.set_fallback_fonts([other])  # Latin parts of an Arabic note need the Latin font as fallback
        self.set_font(other, style, size)  # forces a real font switch after a fallback run
        self.set_font(main, style, size)
        self.set_text_color(*color)
        before = self.get_x(), self.get_y()
        self.set_xy(x, y)
        options = dict(align=align or ('R' if self.rtl else 'L'), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        line = size * .55
        if measure:
            height = self.multi_cell(width, line, text, dry_run=True, output=MethodReturnValue.HEIGHT, **options)
            self.set_xy(*before)
            return height
        self.multi_cell(width, line, text, **options)
        return self.get_y() - y

    def side(self, offset, width):
        """x of a box that starts `offset` after the reading edge: left in English, right in Arabic."""
        return self.w - self.r_margin - offset - width if self.rtl else self.l_margin + offset

    def space(self, height):
        if self.get_y() + height > self.h - 20:
            self.add_page()

    def header(self):
        first = self.page_no() == 1
        height = 30 if first else 13
        self.set_fill_color(*SLATE)
        self.rect(0, 0, self.w, height, style='F')
        size = 26 if first else 12
        self.image(str(LOGO), x=self.side(-4 if first else -2, size), y=(height - size) / 2, w=size, h=size)
        white = (255, 255, 255)
        if first:
            self.text_block(t('pdf_review_title', self.lang), self.side(26, 110), 7, 110, 16, True, white)
            line = ' · '.join(part for part in (self.client_name, _country(self.destination, self.lang)) if part)
            if line:
                self.text_block(line, self.side(26, 110), 17.5, 110, 11, color=white)
            today = datetime.now(ZoneInfo('Africa/Cairo')).date().isoformat()
            self.text_block(today, self.side(self.epw - 36, 36), 12.5, 36, 10, color=white, align='L' if self.rtl else 'R')
        elif self.client_name:
            self.text_block(self.client_name, self.side(14, 120), 4, 120, 9, color=white)
        self.set_y(height + 8)

    def footer(self):
        self.text_block(str(self.page_no()), self.side(self.epw - 20, 20), self.h - 12, 20, 9, color=MUTED, align='L' if self.rtl else 'R')

    def heading(self, text, keep=24):
        self.space(keep)
        y = self.get_y()
        self.set_y(y + self.text_block(text, self.l_margin, y, self.epw, 14, True, SLATE) + 2.5)

    def icon(self, state, x, y):
        """A drawn mark, so the meaning never depends on colour or on a font."""
        color, shape = STATES[state]
        self.set_fill_color(*color)
        self.circle(x=x + 2, y=y + 2, radius=2, style='F')
        self.set_draw_color(255, 255, 255)
        self.set_line_width(.45)
        for x1, y1, x2, y2 in {'tick': ((1.1, 2.1, 1.75, 2.75), (1.75, 2.75, 2.95, 1.35)),
                               'cross': ((1.25, 1.25, 2.75, 2.75), (2.75, 1.25, 1.25, 2.75)),
                               'bang': ((2, 1, 2, 2.3), (2, 2.85, 2, 3)), 'dash': ((1.2, 2, 2.8, 2),)}[shape]:
            self.line(x + x1, y + y1, x + x2, y + y2)

    def rows(self, rows):
        """(label, detail, state, state text) lines separated by hairlines."""
        label_w, state_w = 52, 40
        detail_w = self.epw - label_w - state_w - 4
        for label, detail, state, text in rows:
            wide = label_w if detail else label_w + detail_w
            height = max(self.text_block(label, 0, 0, wide, 10, True, measure=True) if label else 0,
                         self.text_block(detail, 0, 0, detail_w, 9, measure=True) if detail else 0, 5.5) + 3
            self.space(height)
            y = self.get_y()
            if label:
                self.set_draw_color(*LINE)
                self.set_line_width(.2)
                self.line(self.l_margin, y, self.w - self.r_margin, y)
                self.text_block(label, self.side(0, wide), y + 1.5, wide, 10, True)
            if detail:
                self.text_block(detail, self.side(label_w, detail_w), y + 1.6, detail_w, 9, color=MUTED)
            start = self.epw - state_w
            self.icon(state, self.side(start, 4), y + 2)
            self.text_block(text, self.side(start + 6, state_w - 6), y + 1.6, state_w - 6, 9, True, STATES[state][0])
            self.set_y(y + height)
        self.ln(6)


def _country(name, lang):
    key = 'country_' + (name or '').strip().casefold().replace(' ', '_')
    return t(key, lang) if key in STRINGS else (name or '').strip()


def _pictures(found):
    """(png, kind) pairs. A bare PNG is a wrong-value picture; ('correct', png) or (png, 'correct') is a reference."""
    pairs = []
    for item in found or []:
        if isinstance(item, (bytes, bytearray)):
            pairs.append((bytes(item), 'wrong'))
        elif isinstance(item, dict) and item.get('png'):
            pairs.append((item['png'], 'correct' if item.get('kind') in ('correct', 'reference', 'green') else 'wrong'))
        elif isinstance(item, (tuple, list)) and item:
            png = next((part for part in item if isinstance(part, (bytes, bytearray))), None)
            if png:
                kind = 'correct' if any(part in ('correct', 'reference', 'green') for part in item if isinstance(part, str)) else 'wrong'
                pairs.append((bytes(png), kind))
    return sorted(pairs, key=lambda pair: pair[1] != 'wrong')  # wrong first, then what it should match


def _checklist(pdf, checklist, lang):
    pdf.heading(t('pdf_documents', lang))
    rows = [(t('doc_' + key, lang), '', 'missing', t('pdf_missing', lang)) for key in checklist['missing']]
    for group in checklist['documents']:
        for index, (name, state) in enumerate(group['files']):
            rows.append(('' if index else t('doc_' + group['category'], lang), name, state, t('pdf_' + state, lang)))
    pdf.rows(rows)
    pdf.heading(t('pdf_checks', lang))
    rows = []
    for item in checklist['checks']:
        label = (t('pdf_check_' + item['check'], lang) if 'check' in item else
                 issue_text(item['issue'], lang)[0] if 'issue' in item else field_label(item['field'], lang))
        rows.append((label, '', item['state'], t('pdf_' + item['state'], lang)))
    pdf.rows(rows)


def _values(pdf, issue, lang, measure=False, width=None, offset=0):
    """Wrong and expected side by side, as on the site."""
    found = issue.found_value if issue.found_value not in (None, '') else t('missing_value', lang)
    label = ('gap_required_coverage' if issue.field_name == 'hotel_coverage_gap' else
             'passport_value' if is_issued_insurance_identity(issue) else 'correct_value')
    box, pad = ((width or pdf.epw) - 4) / 2, 3
    width = box
    boxes = ((t('incorrect_value', lang), found, BAD, BAD_SOFT), (t(label, lang), issue.expected_value, OK, OK_SOFT))
    height = max(pdf.text_block(value, 0, 0, width - 2 * pad, 10.5, True, measure=True) for _, value, _, _ in boxes) + 10.5
    if measure:
        return height
    y = pdf.get_y()
    for index, (name, value, color, soft) in enumerate(boxes):
        start = offset + index * (width + 4)
        pdf.set_fill_color(*soft)
        pdf.rect(pdf.side(start, width), y, width, height, style='F', round_corners=True, corner_radius=2)
        x = pdf.side(start + pad, width - 2 * pad)
        pdf.text_block(name, x, y + 2, width - 2 * pad, 8.5, color=color)
        pdf.text_block(value, x, y + 7, width - 2 * pad, 10.5, True, color)
    pdf.set_y(y + height)
    return height


def _document_line(issue, lang):
    from review_checklist import _original_name
    document = document_label(issue.document_name.split(' (')[0], lang)
    names = list(dict.fromkeys(_original_name(place['source_file']) for place in issue.evidence if place.get('source_file')))
    return document, names


def _title(issue, lang):
    return t('passport_upload_missing', lang) if issue.field_name == 'passport_upload' else issue_text(issue, lang)[0]


def _summary_line(issue, lang):
    if lang == 'ar':
        try:
            from team_notes import summary_line
            if line := summary_line(issue):
                return line
        except Exception:
            pass
    return f'{_document_line(issue, lang)[0]} — {_title(issue, lang)}'


def _summary(pdf, findings, lang):
    pdf.heading(t('pdf_summary', lang))
    width = pdf.epw - 9
    for number, issue in enumerate(findings, 1):
        line = _summary_line(issue, lang)
        height = pdf.text_block(line, 0, 0, width, 10, measure=True) + 2.5
        pdf.space(height)
        y = pdf.get_y()
        pdf.text_block(f'{number}.', pdf.side(0, 7), y, 7, 10, True, SLATE, align='L' if pdf.rtl else 'R')
        pdf.text_block(line, pdf.side(9, width), y, width, 10)
        pdf.set_y(y + height)
    pdf.ln(6)


def _shot_layout(pdf, pictures, inner, scale=1.0):
    """(png, kind, x offset, y offset, width, height, column width) inside the card, and the total height.
    Red pictures in the first column and green in the second, as on the site; one kind alone fills both columns."""
    from PIL import Image
    both = len({kind for _, kind in pictures}) == 2
    columns = 1 if len(pictures) == 1 else 2
    column = (inner - 4 * (columns - 1)) / columns
    placed, tops = [], [0.0] * columns
    for index, (png, kind) in enumerate(pictures):
        with Image.open(BytesIO(png)) as image:
            wide, high = image.size
        width = min(column, wide * .17)
        height = width * high / wide
        if height > SHOT_MAX_HEIGHT * scale:
            width, height = width * SHOT_MAX_HEIGHT * scale / height, SHOT_MAX_HEIGHT * scale
        slot = (kind != 'wrong') if both else index % columns
        placed.append((png, kind, slot * (column + 4), tops[slot] + 5, width, height, column))
        tops[slot] += 5 + height + 3
    return placed, max(tops) if placed else 0


def _note(issue, note):
    """The Arabic note for the team: ``note(issue)``, else team_notes.team_note, else the issue's Arabic message."""
    text = ''
    if note is None:
        from team_notes import team_note
        note = team_note
    try:
        text = note(issue) or ''
    except Exception:
        text = ''
    return text or issue.fix_ar or issue_text(issue, 'ar')[1]


def _card(pdf, number, issue, pictures, note_text, lang, draw=True, scale=1.0):
    """One problem. Returns its height; draws it only when ``draw``."""
    pad, inner = 4, pdf.epw - 8
    upload = issue.field_name == 'passport_upload'
    document, names = _document_line(issue, lang)
    severity = issue.severity.value
    pill_text = t(severity.lower(), lang)
    pdf.set_font(pdf.main, 'B', 8)
    pill_w = pdf.get_string_width(pill_text) + 7
    head_w = inner - 10 - pill_w - 3
    files = ' · '.join(names)
    head = pdf.text_block(document, 0, 0, head_w, 11, True, measure=True)
    head += pdf.text_block(files, 0, 0, head_w, 8.5, measure=True) if files else 0
    head = max(head, 8) + 3
    title = pdf.text_block(_title(issue, lang), 0, 0, inner, 11, True, measure=True) + 2
    values = 0 if upload else _values(pdf, issue, lang, measure=True, width=inner) + 3
    placed, shots = _shot_layout(pdf, pictures, inner, scale)
    shots = shots + 1 if placed else 0
    note_h = pdf.text_block(note_text, 0, 0, inner - 6, 10.5, measure=True) + 10 if note_text else 0
    height = pad + head + title + values + shots + note_h + pad
    if not draw:
        return height
    x0, y0 = pdf.l_margin, pdf.get_y()
    pdf.set_draw_color(*LINE)
    pdf.set_line_width(.3)
    pdf.rect(x0, y0, pdf.epw, height, style='D', round_corners=True, corner_radius=2.5)
    y = y0 + pad
    # Number badge, document and files, severity.
    pdf.set_fill_color(*SLATE)
    badge_x = pdf.side(pad, 7)
    pdf.circle(x=badge_x + 3.5, y=y + 3.5, radius=3.5, style='F')
    pdf.text_block(str(number), badge_x, y + 1.3, 7, 9, True, (255, 255, 255), align='C')
    pdf.text_block(document, pdf.side(pad + 10, head_w), y + .4, head_w, 11, True, SLATE)
    if files:
        pdf.text_block(files, pdf.side(pad + 10, head_w), pdf.get_y(), head_w, 8.5, color=MUTED)
    color, soft = SEVERITY_COLORS.get(severity, (MUTED, PAPER))
    pill_x = pdf.side(pdf.epw - pad - pill_w, pill_w)
    pdf.set_fill_color(*soft)
    pdf.rect(pill_x, y + .6, pill_w, 6, style='F', round_corners=True, corner_radius=3)
    pdf.text_block(pill_text, pill_x, y + 1.6, pill_w, 8, True, color, align='C')
    y += head
    pdf.text_block(_title(issue, lang), pdf.side(pad, inner), y, inner, 11, True, BAD if upload else INK)
    y += title
    if not upload:
        pdf.set_y(y)
        _values(pdf, issue, lang, width=inner, offset=pad)
        y += values
    for png, kind, dx, dy, width, high, column in placed:
        tone = BAD if kind == 'wrong' else OK
        x = pdf.side(pad + dx, width)
        pdf.text_block(t('pdf_shot_wrong' if kind == 'wrong' else 'pdf_shot_match', lang), pdf.side(pad + dx, column), y + dy - 4.6,
                       column, 8, True, tone)
        pdf.image(BytesIO(png), x=x, y=y + dy, w=width, h=high)
        pdf.set_draw_color(*tone)
        pdf.set_line_width(.6)
        pdf.rect(x, y + dy, width, high, style='D')
    y += shots
    if note_text:
        pdf.set_fill_color(*PAPER)
        pdf.rect(pdf.side(pad, inner), y, inner, note_h - 2, style='F', round_corners=True, corner_radius=2)
        pdf.text_block(t('pdf_team_note', lang), pdf.side(pad + 3, inner - 6), y + 1.8, inner - 6, 8, True, MUTED)
        pdf.text_block(note_text, pdf.side(pad + 3, inner - 6), y + 6.3, inner - 6, 10.5, color=INK, align='R')
    pdf.set_y(y0 + height)
    return height


def _corrections(pdf, findings, images, lang, note=None):
    pdf.heading(t('corrections_title', lang, count=len(findings)), keep=40)
    room = pdf.h - 20 - 21  # the tallest a card can be on a page after the first
    for number, issue in enumerate(findings, 1):
        pictures = [] if issue.field_name == 'passport_upload' else _pictures(images(issue) if images else [])
        note_text = _note(issue, note)
        scale = 1.0
        height = _card(pdf, number, issue, pictures, note_text, lang, draw=False)
        while height > room and pictures and scale > .3:  # too tall for any page: smaller pictures, never a split card
            scale -= .1
            height = _card(pdf, number, issue, pictures, note_text, lang, draw=False, scale=scale)
        pdf.space(height)
        _card(pdf, number, issue, pictures, note_text, lang, scale=scale)
        pdf.ln(5)


def build_corrections_pdf(issues, lang='en', client_name='', images=None, checklist=None, destination='', note=None) -> bytes:
    """``images(issue)`` gives PNGs (bare = wrong value) or (png, 'correct') pairs; ``note(issue)`` the Arabic team note."""
    pdf = _Page(lang, client_name, destination)
    pdf.add_page()
    findings = sorted((issue for issue in issues if issue.affects_score), key=lambda issue: SEVERITY_ORDER.get(issue.severity.value, 4))
    if checklist and checklist.get('incomplete'):  # an empty list means nothing when the main documents were not read
        y = pdf.get_y()
        pdf.set_y(y + pdf.text_block(t('review_incomplete', lang), pdf.l_margin, y, pdf.epw, 11, True, BAD) + 4)
    if findings:
        _summary(pdf, findings, lang)
        _corrections(pdf, findings, images, lang, note)
    else:
        pdf.heading(t('corrections_title', lang, count=0))
        if not (checklist and checklist.get('incomplete')):
            y = pdf.get_y()
            pdf.set_y(y + pdf.text_block(t('no_confirmed_mismatches', lang), pdf.l_margin, y, pdf.epw, 11) + 6)
    if checklist:
        _checklist(pdf, checklist, lang)
    return bytes(pdf.output())

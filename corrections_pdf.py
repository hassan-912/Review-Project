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


# ---------------- The report in the claude.ai reviewer's print layout ----------------
GOLD, GOLD_DEEP, GOLD_SOFT = (201, 168, 106), (110, 83, 32), (244, 236, 221)
WARN_SOFT, MIST_SOFT = (253, 241, 220), (231, 236, 241)
TONES = {'must': (BAD, BAD_SOFT), 'should': (WARN, WARN_SOFT), 'verify': (GOLD_DEEP, GOLD_SOFT),
         'ok': (OK, OK_SOFT), 'plain': (SLATE, MIST_SOFT)}
VERDICT_TONE = {'fix': BAD, 'unsure': GOLD, 'ready': OK}


def _pill_width(pdf, text):
    pdf.set_font(pdf.main, 'B', 8)
    return pdf.get_string_width(_plain(text)) + 8


def _pill(pdf, text, offset, y, tone):
    """A rounded label with a dot, starting `offset` after the reading edge. Returns its width."""
    color, soft = TONES[tone]
    width = _pill_width(pdf, text)
    x = pdf.side(offset, width)
    pdf.set_fill_color(*soft)
    pdf.rect(x, y, width, 5.6, style='F', round_corners=True, corner_radius=2.8)
    pdf.set_fill_color(*color)
    pdf.circle(x=(x + width - 3 if pdf.rtl else x + 3), y=y + 2.8, radius=.8, style='F')
    pdf.text_block(text, x + (1.5 if pdf.rtl else 5), y + 1.1, width - 6.5, 8, True, color, align='C')
    return width


def _pills(pdf, pills, offset, y, width):
    """A wrapped row of (text, tone) pills. Returns the height used."""
    x, line = 0.0, 0
    for text, tone in pills:
        w = _pill_width(pdf, text)
        if x and x + w > width:
            x, line = 0.0, line + 1
        _pill(pdf, text, offset + x, y + line * 7.5, tone)
        x += w + 2.5
    return (line + 1) * 7.5


def _verdict(pdf, verdict, lang):
    """Score ring, result in one word, what it means, counts, and how the score is made."""
    pad, ring = 6, 30
    text_w = pdf.epw - 2 * pad - ring - 8
    counts = [(f"{t('ai_level_' + level, lang)} · {verdict['counts'][level]}", level) for level in ('must', 'should', 'verify')]
    counts += [(part, 'plain') for part in verdict['extra'] if part]
    word = t('res_' + verdict['word'], lang)
    para = t('res_' + verdict['word'] + '_p', lang)
    fine = t('score_how', lang)
    body = (pdf.text_block(word, 0, 0, text_w, 20, True, measure=True) + 1 + pdf.text_block(para, 0, 0, text_w, 10, measure=True) + 3
            + 7.5 * 2 + pdf.text_block(fine, 0, 0, text_w, 8.5, measure=True))
    height = max(ring, body) + 2 * pad
    pdf.space(height)
    x0, y0 = pdf.l_margin, pdf.get_y()
    pdf.set_draw_color(*LINE)
    pdf.set_line_width(.3)
    pdf.rect(x0, y0, pdf.epw, height, style='D', round_corners=True, corner_radius=3)
    pdf.set_fill_color(*VERDICT_TONE[verdict['word']])
    pdf.rect(x0 + pdf.epw - 2 if pdf.rtl else x0, y0 + 2, 2, height - 4, style='F')
    # The ring: grey track, gold share clockwise from the top.
    rx, ry = pdf.side(pad, ring), y0 + (height - ring) / 2
    pdf.set_line_width(3.2)
    pdf.set_draw_color(*LINE)
    pdf.circle(x=rx + ring / 2, y=ry + ring / 2, radius=ring / 2 - 1.6, style='D')
    score = max(0, min(100, verdict['score']))
    if score:
        pdf.set_draw_color(*GOLD)
        inset = 1.6
        pdf.arc(rx + inset, ry + inset, ring - 2 * inset, 90 - 360 * score / 100, 90, style='D') if score < 100 else \
            pdf.circle(x=rx + ring / 2, y=ry + ring / 2, radius=ring / 2 - 1.6, style='D')
    pdf.text_block(f'{score}%', rx, ry + ring / 2 - 6, ring, 16, True, SLATE, align='C')
    pdf.text_block(t('score_label', lang), rx, ry + ring / 2 + 2.5, ring, 7.5, color=MUTED, align='C')
    tx, y = pdf.side(pad + ring + 8, text_w), y0 + pad
    y += pdf.text_block(word, tx, y, text_w, 20, True, VERDICT_TONE[verdict['word']] if verdict['word'] != 'unsure' else SLATE) + 1
    y += pdf.text_block(para, tx, y, text_w, 10, color=MUTED) + 3
    y += _pills(pdf, counts, pad + ring + 8, y, text_w)
    pdf.text_block(fine, tx, y, text_w, 8.5, color=MUTED)
    pdf.set_y(y0 + height + 7)


def _section(pdf, title, count=None, tone=None, keep=40):
    pdf.space(keep)
    y = pdf.get_y()
    height = pdf.text_block(title, pdf.l_margin, y, pdf.epw - 20, 13, True, SLATE, measure=True)
    pdf.text_block(title, pdf.side(0, pdf.epw - 20), y, pdf.epw - 20, 13, True, SLATE)
    if count is not None:
        pdf.set_font(pdf.main, 'B', 13)
        _pill(pdf, str(count), pdf.get_string_width(_plain(title)) + 3, y + .6, tone or 'plain')
    pdf.set_y(y + height + 3)


def _glance(pdf, items, lang):
    _section(pdf, t('summary_heading', lang), keep=30)
    for item in items:
        pill = t('ai_level_' + item['level'], lang)
        offset = 8 + _pill_width(pdf, pill) + 2.5
        width = pdf.epw - offset
        height = pdf.text_block(item['summary'], 0, 0, width, 9.5, measure=True) + 2.5
        pdf.space(height)
        y = pdf.get_y()
        pdf.text_block(f"{item['number']}.", pdf.side(0, 6.5), y, 6.5, 9.5, True, SLATE, align='L' if pdf.rtl else 'R')
        _pill(pdf, pill, 8, y - .2, item['level'])
        pdf.text_block(item['summary'], pdf.side(offset, width), y, width, 9.5)
        pdf.set_y(y + height)
    pdf.ln(5)


def _report_card(pdf, item, lang, draw=True, scale=1.0):
    """Number, documents and level; then the screenshots (or the two values); then the Arabic note."""
    pad, inner = 4, pdf.epw - 8
    pill = t('ai_level_' + item['level'], lang)
    pill_w = _pill_width(pdf, pill)
    head_w = inner - 10 - pill_w - 3
    files = ' · '.join(item['files'])
    head = max(pdf.text_block(files, 0, 0, head_w, 10, True, measure=True), 7) + 4
    pictures = item['pictures']
    placed, shots = _shot_layout(pdf, pictures, inner, scale)
    shots = shots + 2 if placed else 0
    values = 0
    if not placed and item.get('values'):
        values = _plain_values(pdf, item['values'], lang, inner, measure=True) + 3
    note_h = pdf.text_block(item['note'], 0, 0, inner, 10.5, measure=True) + 3 if item['note'] else 0
    height = pad + head + shots + values + note_h + pad
    if not draw:
        return height
    x0, y0 = pdf.l_margin, pdf.get_y()
    pdf.set_draw_color(*LINE)
    pdf.set_line_width(.3)
    pdf.rect(x0, y0, pdf.epw, height, style='D', round_corners=True, corner_radius=2.5)
    y = y0 + pad
    pdf.set_fill_color(*SLATE)
    badge_x = pdf.side(pad, 7)
    pdf.circle(x=badge_x + 3.5, y=y + 3.5, radius=3.5, style='F')
    pdf.text_block(str(item['number']), badge_x, y + 1.3, 7, 9, True, (255, 255, 255), align='C')
    pdf.text_block(files, pdf.side(pad + 10, head_w), y + .8, head_w, 10, True, SLATE)
    _pill(pdf, pill, pdf.epw - pad - pill_w, y + .7, item['level'])
    y += head
    labels = {'wrong': ('ai_found', BAD), 'correct': ('should_match', OK), 'compare': ('ai_compare', SLATE)}
    for png, kind, dx, dy, width, high, column in placed:
        key, tone = labels.get(kind, labels['wrong'])
        x = pdf.side(pad + dx, width)
        pdf.text_block(t(key, lang), pdf.side(pad + dx, column), y + dy - 4.6, column, 8, True, tone)
        pdf.image(BytesIO(png), x=x, y=y + dy, w=width, h=high)
        pdf.set_draw_color(*LINE)
        pdf.set_line_width(.3)
        pdf.rect(x, y + dy, width, high, style='D')
    y += shots
    if values:
        pdf.set_y(y)
        _plain_values(pdf, item['values'], lang, inner, offset=pad)
        y += values
    if item['note']:
        pdf.text_block(item['note'], pdf.side(pad, inner), y, inner, 10.5, color=INK, align='R')
    pdf.set_y(y0 + height)
    return height


def _plain_values(pdf, values, lang, width, measure=False, offset=0):
    """Found / should match boxes for a problem with no screenshot."""
    found, expected = values
    box, pad = (width - 4) / 2, 3
    boxes = ((t('ai_found', lang), found or t('missing_value', lang), BAD, BAD_SOFT), (t('should_match', lang), expected, OK, OK_SOFT))
    height = max(pdf.text_block(str(value or ''), 0, 0, box - 2 * pad, 10.5, True, measure=True) for _, value, _, _ in boxes) + 10.5
    if measure:
        return height
    y = pdf.get_y()
    for index, (name, value, color, soft) in enumerate(boxes):
        start = offset + index * (box + 4)
        pdf.set_fill_color(*soft)
        pdf.rect(pdf.side(start, box), y, box, height, style='F', round_corners=True, corner_radius=2)
        x = pdf.side(start + pad, box - 2 * pad)
        pdf.text_block(name, x, y + 2, box - 2 * pad, 8.5, color=color)
        pdf.text_block(str(value or ''), x, y + 7, box - 2 * pad, 10.5, True, color)
    pdf.set_y(y + height)
    return height


def _cards(pdf, items, lang):
    room = pdf.h - 20 - 21
    for level in ('must', 'should', 'verify'):
        group = [item for item in items if item['level'] == level]
        if not group:
            continue
        _section(pdf, t('ai_level_' + level, lang), len(group), level, keep=60)
        for item in group:
            scale = 1.0
            height = _report_card(pdf, item, lang, draw=False)
            while height > room and item['pictures'] and scale > .3:
                scale -= .1
                height = _report_card(pdf, item, lang, draw=False, scale=scale)
            pdf.space(height)
            _report_card(pdf, item, lang, scale=scale)
            pdf.ln(4)


def _missing(pdf, missing, lang):
    if not missing:
        return
    _section(pdf, t('missing_heading', lang), len(missing), 'must', keep=24)
    for name in missing:
        y = pdf.get_y()
        pdf.space(8)
        y = pdf.get_y()
        w = _pill(pdf, t('pdf_missing', lang), 0, y, 'must')
        pdf.text_block(name, pdf.side(w + 3, pdf.epw - w - 3), y + .5, pdf.epw - w - 3, 10)
        pdf.set_y(y + 8)
    pdf.ln(4)


def _story(pdf, lines, lang):
    if not lines:
        return
    _section(pdf, t('ai_story', lang), keep=30)
    for line in lines:
        height = pdf.text_block(line, 0, 0, pdf.epw - 6, 10.5, measure=True) + 2
        pdf.space(height)
        y = pdf.get_y()
        pdf.set_fill_color(*SLATE)
        pdf.circle(x=pdf.side(1, 2) + 1, y=y + 2.6, radius=.8, style='F')
        pdf.text_block(line, pdf.side(6, pdf.epw - 6), y, pdf.epw - 6, 10.5, align='R')
        pdf.set_y(y + height)
    pdf.ln(5)


def _documents_table(pdf, rows, lang):
    """file | type | status, as at the end of the reviewer's report."""
    if not rows:
        return
    _section(pdf, t('pdf_documents', lang), len(rows), keep=30)
    file_w, type_w = pdf.epw * .5, pdf.epw * .27
    status_w = pdf.epw - file_w - type_w
    for name, kind, state in rows:
        status, tone = (t('pdf_reviewed', lang), 'ok') if state in ('reviewed', 'ok') else (t('pdf_' + state, lang) if 'pdf_' + state in STRINGS else state, 'verify')
        height = max(pdf.text_block(name, 0, 0, file_w - 3, 9, measure=True), pdf.text_block(kind, 0, 0, type_w - 3, 9, measure=True), 5.6) + 3.5
        pdf.space(height)
        y = pdf.get_y()
        pdf.set_draw_color(*LINE)
        pdf.set_line_width(.2)
        pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
        pdf.text_block(name, pdf.side(0, file_w - 3), y + 1.8, file_w - 3, 9)
        pdf.text_block(kind, pdf.side(file_w, type_w - 3), y + 1.8, type_w - 3, 9, color=MUTED)
        _pill(pdf, status, file_w + type_w, y + 1.4, tone)
        pdf.set_y(y + height)
    pdf.ln(4)




def build_report_pdf(report: dict, lang='en', client_name='', destination='') -> bytes:
    """report: verdict, items (number, level, files, pictures, values, note, summary), missing, story, documents,
    incomplete. The same order as the reviewer's printout."""
    pdf = _Page(lang, client_name, destination)
    pdf.add_page()
    _verdict(pdf, report['verdict'], lang)
    if report.get('incomplete'):
        y = pdf.get_y()
        pdf.set_y(y + pdf.text_block(t('review_incomplete', lang), pdf.l_margin, y, pdf.epw, 11, True, BAD) + 5)
    if report['items']:
        _glance(pdf, report['items'], lang)
        _cards(pdf, report['items'], lang)
    elif not report.get('incomplete'):
        y = pdf.get_y()
        pdf.set_y(y + pdf.text_block(t('no_confirmed_mismatches', lang), pdf.l_margin, y, pdf.epw, 11) + 6)
    _missing(pdf, report.get('missing') or [], lang)
    _story(pdf, report.get('story') or [], lang)
    _documents_table(pdf, report.get('documents') or [], lang)
    return bytes(pdf.output())

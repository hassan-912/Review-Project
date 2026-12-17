"""The downloadable review: what was checked, what is missing, then every correction. MG theme colours."""
from __future__ import annotations

import re
from datetime import datetime
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

from fpdf import FPDF
from fpdf.enums import MethodReturnValue, XPos, YPos

import gemini_strings  # noqa: F401  (registers strings)
from i18n import document_label, field_label, issue_text, t
from pdf_report import FONT_ROOT, _plain
from validator import is_issued_insurance_identity

LOGO = Path(__file__).parent / 'assets' / 'mg-logo-white.svg'
# Same values as assets/mg-review.css.
SLATE, INK, MUTED, LINE, PAPER = (45, 56, 69), (23, 32, 42), (91, 103, 115), (220, 226, 232), (246, 247, 249)
OK, OK_SOFT, WARN, BAD, BAD_SOFT = (30, 122, 79), (227, 243, 234), (154, 91, 0), (180, 35, 24), (253, 231, 229)
ARABIC = re.compile(r'[؀-ۿ]')
STATES = {'reviewed': (OK, 'tick'), 'ok': (OK, 'tick'), 'not_read': (WARN, 'bang'), 'verify': (WARN, 'bang'),
          'not_checked': (MUTED, 'dash'), 'missing': (BAD, 'cross'), 'fix': (BAD, 'cross')}


class _Page(FPDF):
    def __init__(self, lang, client_name):
        super().__init__()
        self.lang, self.rtl, self.client_name = lang, lang == 'ar', client_name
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
        self.set_font(self.other, style, size)  # forces a real font switch after a fallback run
        self.set_font(self.main, style, size)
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
            if self.client_name:
                self.text_block(self.client_name, self.side(26, 110), 17.5, 110, 11, color=white)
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


def _picture_size(pdf, png):
    from PIL import Image
    with Image.open(BytesIO(png)) as image:
        wide, high = image.size
    width = min(pdf.epw, wide * .17)
    height = width * high / wide
    return (width, height) if height <= 80 else (width * 80 / height, 80)


def _values(pdf, issue, lang, measure=False):
    """Wrong and expected side by side, as on the site."""
    found = issue.found_value if issue.found_value not in (None, '') else t('missing_value', lang)
    label = ('gap_required_coverage' if issue.field_name == 'hotel_coverage_gap' else
             'passport_value' if is_issued_insurance_identity(issue) else 'correct_value')
    width, pad = (pdf.epw - 4) / 2, 3
    boxes = ((t('incorrect_value', lang), found, BAD, BAD_SOFT), (t(label, lang), issue.expected_value, OK, OK_SOFT))
    height = max(pdf.text_block(value, 0, 0, width - 2 * pad, 10.5, True, measure=True) for _, value, _, _ in boxes) + 10.5
    if measure:
        return height
    y = pdf.get_y()
    for index, (name, value, color, soft) in enumerate(boxes):
        offset = index * (width + 4)
        pdf.set_fill_color(*soft)
        pdf.rect(pdf.side(offset, width), y, width, height, style='F', round_corners=True, corner_radius=2)
        x = pdf.side(offset + pad, width - 2 * pad)
        pdf.text_block(name, x, y + 2, width - 2 * pad, 8.5, color=color)
        pdf.text_block(value, x, y + 7, width - 2 * pad, 10.5, True, color)
    pdf.set_y(y + height)
    return height


def _corrections(pdf, findings, images, lang, incomplete=False):
    pdf.heading(t('corrections_title', lang, count=len(findings)), keep=70 if findings else 24)
    if incomplete:  # an empty list means nothing when the main documents were not read
        y = pdf.get_y()
        pdf.set_y(y + pdf.text_block(t('review_incomplete', lang), pdf.l_margin, y, pdf.epw, 11, True, BAD) + 4)
    if not findings:
        if not incomplete:
            pdf.text_block(t('no_confirmed_mismatches', lang), pdf.l_margin, pdf.get_y(), pdf.epw, 11)
        return
    shown = None
    for issue in findings:
        pictures = images(issue) if images else []
        document = document_label(issue.document_name.split(' (')[0], lang)
        names = list(dict.fromkeys(location['source_file'] for location in issue.evidence if location.get('source_file')))
        upload = issue.field_name == 'passport_upload'
        title = t('passport_upload_missing', lang) if upload else issue_text(issue, lang)[0]
        new = (document, names) != shown
        sizes = [_picture_size(pdf, png) for png in pictures]
        pdf.space((16 if new else 0) + 9 + (0 if upload else _values(pdf, issue, lang, measure=True)) + (sizes[0][1] + 5 if sizes else 0))
        if new or pdf.get_y() < 25:
            from review_checklist import _original_name
            y = pdf.get_y()
            pdf.set_fill_color(*PAPER)
            heights = [pdf.text_block(document, 0, 0, 60, 11, True, measure=True)] + [
                pdf.text_block(_original_name(name), 0, 0, 66, 9, measure=True) for name in names]
            height = max(heights[0], sum(heights[1:])) + 4
            pdf.rect(pdf.l_margin, y, pdf.epw, height, style='F', round_corners=True, corner_radius=2)
            pdf.text_block(document, pdf.side(3, 60), y + 2, 60, 11, True, SLATE)
            line = y + 2.4
            for name in names:
                line += pdf.text_block(_original_name(name), pdf.side(pdf.epw - 69, 66), line, 66, 9, color=MUTED, align='L' if pdf.rtl else 'R')
            pdf.set_y(y + height + 3)
            shown = (document, names)
        y = pdf.get_y()
        pdf.set_y(y + pdf.text_block(title, pdf.l_margin, y, pdf.epw, 11, True, BAD if upload else INK) + 2)
        if not upload:
            _values(pdf, issue, lang)
        for png, (width, height) in zip(pictures, sizes):
            pdf.ln(3)
            pdf.space(height + 2)
            pdf.image(BytesIO(png), x=pdf.side(0, width), y=pdf.get_y(), w=width, h=height)
            pdf.set_y(pdf.get_y() + height)
        pdf.ln(8)


def build_corrections_pdf(issues, lang='en', client_name='', images=None, checklist=None) -> bytes:
    pdf = _Page(lang, client_name)
    pdf.add_page()
    if checklist:
        _checklist(pdf, checklist, lang)
    _corrections(pdf, [issue for issue in issues if issue.affects_score], images, lang,
                 bool(checklist and checklist.get('incomplete')))
    return bytes(pdf.output())

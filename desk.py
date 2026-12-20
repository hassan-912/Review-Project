"""The reviewer's desk shown while a review runs: the client's own pages turning under a scan line, with the
reviewer's notes beside them. Pure presentation: it adds no waiting, and the CSS keeps moving in the browser
while Python waits for Gemini. Nothing here leaves the page; the pictures are the files the person uploaded."""
from __future__ import annotations

import base64
from html import escape
from io import BytesIO

from i18n import t

SECONDS = 2.4  # per page


def thumbnails(uploaded_files: dict, limit: int = 8) -> list[str]:
    """The first page of each file as a small JPEG data URI."""
    import pymupdf
    from PIL import Image
    pictures = []
    for _, group in (uploaded_files or {}).items():
        for name, raw in group:
            if len(pictures) >= limit:
                return pictures
            try:
                if name.lower().endswith('.pdf'):
                    with pymupdf.open(stream=raw, filetype='pdf') as pdf:
                        if not len(pdf):
                            continue
                        page = pdf[0]
                        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(480 / page.rect.width, 480 / page.rect.width), alpha=False)
                        image = Image.frombytes('RGB', (pixmap.width, pixmap.height), pixmap.samples)
                else:
                    image = Image.open(BytesIO(raw)).convert('RGB')
                    image.thumbnail((480, 680))
                out = BytesIO()
                image.save(out, 'JPEG', quality=70)
                pictures.append('data:image/jpeg;base64,' + base64.b64encode(out.getvalue()).decode())
            except Exception:
                continue  # an unreadable file is reported by the review itself
    return pictures


def desk_html(pictures: list[str], step: int, lang: str = 'en', log: list[str] | None = None) -> str:
    """log: what is happening right now, newest last; the last 8 lines are shown."""
    count = max(len(pictures), 1)
    total = SECONDS * count
    sheets = ''.join(
        f'<img src="{src}" alt="" style="animation-delay:{i * SECONDS:.1f}s;animation-duration:{total:.1f}s">'
        for i, src in enumerate(pictures))
    notes = []
    for number, key in enumerate(('desk_open', 'desk_read', 'desk_cross', 'desk_officer', 'desk_report'), 1):
        state = 'done' if number < step else 'now' if number == step else 'next'
        mark = '✓' if state == 'done' else '•'
        notes.append(f'<li class="{state}"><span aria-hidden="true">{mark}</span>{escape(t(key, lang, count=len(pictures)))}</li>')
    single = ' single' if count == 1 else ''
    return (f'<div class="desk" role="status" aria-live="polite"><div class="desk-sheet{single}">{sheets}<i class="desk-scan"></i></div>'
            f'<div class="desk-notes"><h4>{escape(t("desk_title", lang))}</h4><ol>{"".join(notes)}</ol>{_log(log or [], lang)}</div></div>')


def _log(lines: list[str], lang: str) -> str:
    if not lines:
        return ''
    def row(line: str) -> str:
        time, _, text = line.partition('  ')
        return f'<li><span class="desk-time" dir="ltr">{escape(time)}</span><bdi dir="auto">{escape(text)}</bdi></li>'
    rows = ''.join(row(line) for line in lines[-8:])
    return f'<div class="desk-log"><h5>{escape(t("desk_log", lang))}</h5><ol>{rows}</ol></div>'


class Activity:
    """The live log of one review, shown on the desk and kept with the result for the AI step."""
    def __init__(self, lang: str, lines: list[str] | None = None, started: float | None = None):
        import time
        self.lang, self.lines = lang, list(lines or [])
        self.started = started if started is not None else time.monotonic()

    def add(self, key: str, **values) -> None:
        import time
        seconds = int(time.monotonic() - self.started)
        self.lines.append(f'{seconds // 60}:{seconds % 60:02d}  ' + t(key, self.lang, **values))

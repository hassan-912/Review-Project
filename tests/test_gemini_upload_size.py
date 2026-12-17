"""Large requests are compressed and heavy scans are sent lighter; passports never are."""
import gzip
import json
from io import BytesIO

import httpx
import pymupdf
from PIL import Image

import gemini_gate
from gemini_extraction import payload


def scan():
    buffer = BytesIO(); Image.effect_noise((1700, 2200), 90).convert('RGB').save(buffer, 'PNG')
    with pymupdf.open() as document:
        page = document.new_page(); page.insert_image(page.rect, stream=buffer.getvalue())
        return document.tobytes()


def test_heavy_scans_are_lighter_except_passports():
    raw = scan()
    contract, passport = payload.prepare_files({'supporting': [('c.pdf', raw)], 'passport': [('p.pdf', raw)]})
    assert len(contract.data) < len(raw) * .8 and contract.pages == 1
    assert passport.data == raw


def test_large_requests_are_gzipped_and_small_ones_are_not(monkeypatch):
    monkeypatch.setattr(gemini_gate, 'take_slot', lambda *a, **k: None)
    seen = []
    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={'candidates': [{}]})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        for size in (10, 200_000):
            body = {'x': 'é' * size}
            gemini_gate.send(client, 'gemini-3.8-flash', 'review', body, 'k')
            data = seen[-1].read()
            if size > 10:
                assert seen[-1].headers['content-encoding'] == 'gzip' and int(seen[-1].headers['content-length']) == len(data)
                data = gzip.decompress(data)
            assert json.loads(data) == body
    assert 'content-encoding' not in seen[0].headers

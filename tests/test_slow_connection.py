"""A slow connection drops the scans from the letter check, names them, and keeps a valid packet."""
import pytest

from narrative_reviewer import ui
from test_fast_scans import scan


@pytest.mark.parametrize('seconds,attached', [(2, 1), (400, 0)])
def test_scans_are_attached_only_when_the_upload_is_quick(monkeypatch, seconds, attached):
    monkeypatch.setattr(ui, '_files_may_go_to_gemini', lambda: True)
    monkeypatch.setattr(ui, '_send_scans_again', lambda: True)
    raw = scan(2, (1700, 2200), noise=True)
    result = dict(source_files={'supporting': [('contract.pdf', raw)]}, extraction=None,
                  gemini_extraction=dict(timings=[dict(sent_bytes=1_000_000, first_chunk_s=seconds)]))
    packet = ui.prepare(result, 'en')
    assert len(packet['attachments']) == attached
    assert any('connection is slow' in note for note in packet['limitations']) == (not attached)


def test_the_free_tier_checks_scans_through_the_facts_already_read(monkeypatch):
    monkeypatch.setattr(ui, '_files_may_go_to_gemini', lambda: True)
    monkeypatch.setattr(ui, 'setting', lambda name, default='': {'GEMINI_BILLING_TIER': 'free'}.get(name, default))
    raw = scan(2, (1700, 2200), noise=True)
    result = dict(source_files={'supporting': [('contract.pdf', raw)]}, extraction=None,
                  gemini_extraction=dict(timings=[dict(sent_bytes=1_000_000, first_chunk_s=2)]))
    packet = ui.prepare(result, 'en')
    assert packet['attachments'] == []
    assert any('not sent to Gemini again' in note for note in packet['limitations'])

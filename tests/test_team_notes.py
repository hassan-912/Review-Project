"""The team's short Arabic note: where, what is written, what it should be. Invented values only."""
from team_notes import team_note, summary_line
from validator import Severity, ValidationIssue


def issue(**change):
    values = dict(document_name='Hotel Reservation (hotel.pdf)', field_name='full_name', found_value='AHMAD HASSAN',
                  expected_value='AHMED SAMIR HASSAN', severity=Severity.CRITICAL, recommended_fix='Fix it.',
                  message_key='identity.mismatch', evidence=[dict(source_file='hotel.pdf', page=2)])
    return ValidationIssue(**{**values, **change})


def test_the_note_says_where_what_is_written_and_what_it_should_be():
    note = team_note(issue())
    assert note.startswith('في ') and 'hotel.pdf' in note and 'صفحة' in note
    assert 'مكتوب "⁦AHMAD HASSAN⁩"' in note and 'والصح: ⁦AHMED SAMIR HASSAN⁩' in note
    assert note.count('.') <= 4  # two or three short sentences


def test_a_missing_value_says_what_is_needed():
    note = team_note(issue(found_value=None))
    assert 'مش مكتوب' in note and 'المطلوب' in note


def test_the_summary_line_names_the_document():
    assert 'hotel.pdf' in summary_line(issue())

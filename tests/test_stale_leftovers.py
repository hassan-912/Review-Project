"""A click while the page is still redrawing leaves the old layout faded on screen during a review
(a second Review button, another country's card). The review hides it only while it runs."""
import re

from theme import LEFTOVER_CSS


def test_the_rule_targets_only_stale_elements_and_cards_without_live_content():
    assert '[data-stale="true"]' in LEFTOVER_CSS and '[data-stale="false"]' in LEFTOVER_CSS


def test_the_rule_stays_in_its_slot_so_emptying_it_restores_the_usual_fade():
    # Streamlit moves style-only HTML out of its slot, where slot.empty() cannot remove it.
    assert re.sub(r'<style>.*?</style>', '', LEFTOVER_CSS, flags=re.S).strip()

"""MG visual system. Native controls retain keyboard and screen-reader support."""
from __future__ import annotations

from base64 import b64encode
from functools import lru_cache
import json
from pathlib import Path

import streamlit as st

from i18n import t

# Same families as the consultation site; loaded by the browser, nothing is bundled.
FONTS = ("@import url('https://fonts.googleapis.com/css2?family=Changa:wght@500;600;700"
         "&family=IBM+Plex+Sans+Arabic:wght@400;500;600&family=Mulish:wght@400;600;700&display=swap');")
ASSETS = Path(__file__).resolve().parent / "assets"
CSS = (ASSETS / "mg-review.css").read_text(encoding="utf-8")


def _image(data: bytes, kind="webp"):
    return f'url("data:image/{kind};base64,{b64encode(data).decode("ascii")}")'


@lru_cache(maxsize=2)
def _backdrops(lang):
    # The same artwork is used on every screen. Keep the atlas oriented west to east in RTL.
    names = ("الولايات المتحدة", "كندا", "المملكة المتحدة", "دول الشنغن", "مدينة نصر", "الشيخ زايد", "دبي") if lang == "ar" else (
        "USA", "Canada", "United Kingdom", "Schengen", "Nasr City", "Sheikh Zayed", "Dubai")
    routes = (ASSETS / "mg-routes.svg").read_text(encoding="utf-8")
    unlabeled = "\n".join(line for line in routes.splitlines() if not line.startswith("<text "))
    for index, name in enumerate(names):
        routes = routes.replace(f"{{{index}}}", name)
    images = {key: _image((ASSETS / f"mg-{key}.webp").read_bytes())
              for key in ("world", "international", "destinations")}
    images["routes"] = _image(routes.encode(), "svg+xml")
    images["flight-lines"] = _image(unlabeled.encode(), "svg+xml")
    return ":root{" + "".join(f"--mg-{key}:{value};" for key, value in images.items()) + "}"


def direction_css(lang):
    if lang == "ar":
        return """
        :root {--step-entry:mg-step-in-rtl; --report-entry:mg-slide-in-rtl; --start:right;
               --font-body:var(--font-arabic); --end:left;}
        .stMain, [data-testid="stPopoverBody"], [data-testid="stSelectboxVirtualDropdown"],
        [data-testid="stMultiSelectDropdown"], [data-testid="stDialog"] [role="dialog"] {
            direction:rtl; text-align:right; font-family:var(--font-arabic);
        }
        .stApp,.stApp p,.stApp input,.stApp textarea,.stApp button,.stApp h1,.stApp h2,.stApp h3,.stApp [data-testid="stMarkdownContainer"] {letter-spacing:0 !important;}
        [data-testid="stHorizontalBlock"] {direction:rtl; flex-direction:row;}
        [class*="st-key-evidence_"] [data-testid="stHorizontalBlock"] {direction:ltr;}
        [class*="st-key-evidence_"] [data-testid="stColumn"] {direction:rtl;}
        [class*="st-key-usa_comparison_"] [data-testid="stHorizontalBlock"] {direction:ltr;}
        [class*="st-key-usa_comparison_"] [data-testid="stColumn"] {direction:rtl;}
        [data-testid="stButtonGroup"] [role="radiogroup"] {direction:rtl;}
        .st-key-history_search [data-testid="stTextInputRootElement"] {padding-inline:.5rem 0;}
        .stepper {direction:rtl;}
        [data-testid="stExpander"] details:not([open]) summary [data-testid="stIconMaterial"]:first-child {scale:-1 1;}
        .timeline th, [data-testid="stTable"] th {letter-spacing:0;}
        .stMain h1,.stMain h2,.stMain h3,.stMain h4,.stMain h5,.stMain h6 {text-align:right; letter-spacing:0 !important;}
        [data-testid="stDataFrame"] {direction:rtl;}
        [data-testid="stDialog"] button[aria-label="Close"] {right:auto; left:24px;}
        """
    return ".stMain {direction:ltr; text-align:left;}"


# Streamlit removes the previous screen's elements only when a run finishes. A click while the
# page is still redrawing (after a country change, for example) cuts that run short, so the old
# layout stays faded on screen: a second Review button, another country's upload card.
LEFTOVER_CSS = ('<style>[data-stale="true"]{display:none !important}'
                '[class*="st-key-slot_"]:not(:has([data-stale="false"])){display:none !important}</style>'
                # Style-only HTML is moved out of its slot and would outlive the review.
                '<div hidden></div>')


def hide_leftovers(slot):
    """Call right before a long review, after everything above it has been redrawn: whatever is
    still stale then belongs to an older screen. Empty the slot afterwards, so ordinary reruns
    keep their usual fade."""
    slot.html(LEFTOVER_CSS)


def inject_theme(lang="en"):
    caption = json.dumps(t("choose_files", lang), ensure_ascii=False)
    st.html(f"<style>{FONTS}{_backdrops(lang)}{CSS}{direction_css(lang)}:root{{--upload-caption:{caption}}}</style>")

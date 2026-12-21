# MG consultation theme inventory

Sources are resources/css/{app,client-report,mg-document}.css, resources/views and the shared Ui::btn and Ui::control classes referenced by Blade. Screen styles live in theme.py and .streamlit/config.toml.

## Screen tokens

| Token | Value |
| --- | --- |
| --color-slate | #0E1830 |
| --color-slate-deep | #060A14 |
| --color-ink | #0A1122 |
| --color-mist | #A3A7B0 |
| --color-mist-soft | #E9EDF6 |
| --color-paper | #F3F5FA |
| --color-line | #DDE1EA |
| --color-navy | #1B4ED1 |
| --color-blue | #2E6BFF |
| --color-gold | #FFD15A |
| --color-gold-deep | #8A5300 |
| --color-gold-soft | #FFF6DF |
| --color-ok / --color-ok-soft | #1E7A4F / #E3F3EA |
| --color-warn / --color-warn-soft | #9A5B00 / #FDF1DC |
| --color-bad / --color-bad-soft | #B42318 / #FDE7E5 |
| --color-muted | #6B7793 |
| --font-display | Alexandria, IBM Plex Sans Arabic, system-ui, sans-serif |
| --font-body / --font-arabic | IBM Plex Sans Arabic, Alexandria, system-ui, sans-serif |
| --radius-card | 1.25rem |
| --shadow-card | 0 1px 2px rgb(10 17 34 / .06), 0 8px 24px -12px rgb(10 17 34 / .18) |
| --shadow-lift | 0 2px 4px rgb(10 17 34 / .06), 0 22px 40px -18px rgb(10 17 34 / .35) |
| :focus-visible | 3px solid gold, 2px offset, 6px radius |

The combined Google Fonts request carries Alexandria 300–800 and IBM Plex Sans Arabic 400–700. Headings use −.01em tracking in English and normal tracking in Arabic. Numeric data uses tabular figures.

## Blade components and Streamlit equivalents

- Buttons use semibold 14/15/16px labels, 40/44/52px heights (44px minimum here), 12/12/16px corners and 45% disabled opacity. Primary is white on slate with a small shadow, deep on hover and ink when pressed. Ghost uses white, slate and line with mist hover. Quiet uses navy with mist hover. Other source variants are gold (#FFDB7A hover, #FFA41F active, 0 6px 18px -8px rgb(255 164 31 / .55)), danger (bad on white) and light (white on translucent white). Submit and download follow their Streamlit button type.
- Inputs and selects use 14px semibold labels, 48px white controls, 16px ink, 14px inline padding, 12px corners, line borders, mist placeholders and a mirrored chevron. Focus uses slate with a 4px 10% ring or bad with a 15% ring for errors. The app uses the global gold focus outline. Checkboxes use slate, active switches use ok. Upload, slider, date, listbox, tags and popovers reuse these field and surface styles.
- Staff tabs and segmented controls use a white 16px tray, line border, 4px inset and 12px slate selection. Inactive options hover paper. Language switches and chips are pill shaped.
- Cards use white, line and card shadow, lifting on hover. Sheets and floating panels use lift shadow. Expanders use semibold summaries. Header uses the white MG logo on slate. Staff tables use paper headers, muted small labels, line separators and aligned numbers. Dataframe canvas colors come from Streamlit configuration.
- Notices use 12px corners and 14px type, slate on mist for info (navy in review), ok/warn/bad on matching soft tones. Status chips have a current-color dot, 12px semibold text and full rounding. Review comparisons, files, metrics and timeline reuse those tones.
- Wizard progress uses 6px rounded rails in slate, gold and line for complete, active and waiting. Loading uses pulse, ping and spin utilities. There is no dedicated Blade skeleton. Review bars use a subdued pulse.

## Motion

| Source | Timing and behavior |
| --- | --- |
| mg-rise | .6s cubic-bezier(.2,.8,.2,1), rise 14px |
| mg-step-in / mg-step-in-rtl | .22s ease-out, slide from +16px / −16px |
| mg-slide-in / mg-slide-in-rtl | .45s cubic-bezier(.2,.8,.2,1), slide from +24px / −24px |
| mg-tick | .35s cubic-bezier(.2,.8,.2,1), drop from −35% |
| mg-fade-in / mg-sheet-up | .2s ease-out fade / .35s cubic-bezier(.22,1,.36,1) from 100% below |
| mg-alert-pop | .45s ease-out, 24px at .96 scale through −4px at 1.02 |
| mg-trace | 1s ease-out, normalized stroke offset 1 to 0 |
| mg-pop | 1.4s ease-out, arrival tick scales from .4 after 70% |
| mg-breathe | 1.8s ease-out infinite, dot expands to 2.6 and fades |
| mg-glow | 1.4s ease-out twice, 14px field halo, omitted |
| mg-fly | 3.2s ease-in-out with --d, follows a route then fades, map only |

Blade transitions cover colors and shadows (150ms), hover lift (−2px, 300ms), status opacity (300ms) and microphone height (75ms). World routes stagger with --d. Hops trace in .9s ease-in-out, paths and opacity in 1.6s cubic-bezier(.3,.7,.2,1), destinations and labels in .3s, pulse radius in .5s, dots in .3s for radius and fill. The instant reset disables transitions. Review uses the route easing for lift and negative stagger offsets to keep content visible. Map, flight, payment and call-specific effects have no corresponding review content. Decorative grain and perforation are omitted.

Reduced motion restores automatic scrolling, shortens durations to .01ms and disables named effects and planes in the source. Review disables animations, transitions and smooth scrolling including portal menus and pseudo-elements.

## Print-only styles

mg-document hides letterhead until print and uses A4 with a confidential footer. client-report uses A4, Montserrat/Segoe UI 7pt footers and page numbers, letterhead, title, score band, scale, overview, meters, facts, details, factor tables, totals, notes, sign-off, attention and support panels. Its private tokens are --cr-ink #141c21, --cr-brand #0E1830, --cr-brand-soft #3a505c, --cr-body #334155, --cr-muted #5b6b7e, --cr-rule #dfe5e9, --cr-tint #f3f5f7 and --cr-track #e3e8ec. These rules target separate print documents and do not hide or replace Streamlit content.

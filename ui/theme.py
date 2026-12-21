"""The review screen's design system ("Case file"): the tokens, the app chrome and every shared
control.

One spacing scale, one type scale, one radius scale, three shadows and nineteen colors
(TOKENS_CSS). Every rule in this file and in ui/css/ draws from them, and
tests/test_design_system.py fails on anything else: an off-scale margin, a font size outside the
scale, a color literal, a gradient, a shadow or a radius that is not a token. The app's pages
carry only this stylesheet; the exported report keeps its own (core/report/html.py).

The page is a warm canvas (--paper) that holds white surfaces (--surface): the top bar, fields,
and every block that is one unit (a claim's row list, an evidence item, a table, a part of a
claim) is a card with a hairline border, a rounded corner and the smallest shadow. Two quieter
fills (--well, --sunk) carry notices, table heads, received messages and hover. Hierarchy comes
from size, weight and space; the larger shadows are kept for what floats over the page (the
menu, the toast).

Color carries meaning, never decoration. The neutrals hold the page. Three hues, each with a pale
wash: indigo for what the expert can act on and where they are, green for the claim as stated,
red against it. Green is earned: only support an expert, counsel or the code checks stand behind
takes it, never a model's label or the AI reviewer's acceptance, and the same test fails if a
rule gives it to either. Status words sit in pills; the color is in the pill's mark and tint,
and the words stay ink. A highlighter marks quoted words.

IBM Plex Sans for text, IBM Plex Mono only for ids and hashes, Instrument Serif for the wordmark
and page titles. Instrument Serif's digit 1 reads as a lowercase L, so the serif stack starts with
"Serif Figures", IBM Plex Sans cut down to the ten digits: a date or a count in a serif title is
set in Plex Sans. The fonts (SIL Open Font License) are vendored in ui/static/fonts and served by
this screen at /static/fonts/; the font stacks fall back to system fonts. The Mabillon mark and
the icons (ui/icons.py) are inline SVG, so no image request is ever made.

The chrome is one sticky top bar (Page.wrap in ui/pages.py): the wordmark, the open case, the
three pages used most, every page under a "More" menu, then where the model runs, the reviewer
and Help. The menu is a <details> element, not the popover attribute: the Mac window is the
system WebKit, and a popover it does not understand would show its content open. It works with
no script and from the keyboard.
"""

from __future__ import annotations

from pathlib import Path

FONT_DIR = Path(__file__).resolve().parent / "static" / "fonts"
FONT_FILES = frozenset(p.name for p in FONT_DIR.glob("*.woff2"))

_LATIN = (
    "U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,"
    "U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD"
)
_CYRILLIC = "U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116"


_DIGITS = "U+0030-0039"


def _face(family: str, file: str, weight: str, rng: str, extra: str = "") -> str:
    return (
        f"@font-face {{ font-family: '{family}'; font-style: normal; font-weight: {weight}; "
        f"font-display: swap; src: url('/static/fonts/{file}') format('woff2'); "
        f"unicode-range: {rng}; {extra}}}\n"
    )


FONT_CSS = (
    _face("IBM Plex Sans", "ibm-plex-sans-latin-wght-normal.woff2", "100 700", _LATIN)
    + _face("IBM Plex Sans", "ibm-plex-sans-cyrillic-wght-normal.woff2", "100 700", _CYRILLIC)
    + _face("Instrument Serif", "instrument-serif-latin-400-normal.woff2", "400", _LATIN)
    + _face("IBM Plex Mono", "ibm-plex-mono-latin-400-normal.woff2", "400", _LATIN)
    + _face("IBM Plex Mono", "ibm-plex-mono-cyrillic-400-normal.woff2", "400", _CYRILLIC)
    # the digits of serif text: Plex Sans, scaled to sit at the serif's x-height (see --serif)
    + _face(
        "Serif Figures",
        "ibm-plex-sans-latin-wght-normal.woff2",
        "100 700",
        _DIGITS,
        "size-adjust: 86%; ",
    )
)

# A ledger page split into "for" and "against". It takes the text color and the page color.
MARK = (
    "<svg class='mark' viewBox='0 0 24 24' width='24' height='24' aria-hidden='true' fill='none'>"
    "<rect class='mark-page' x='2.75' y='2.75' width='18.5' height='18.5' rx='4'/>"
    "<path class='mark-rule' d='M12 6.5v11M6.75 9h2.5M6.75 12h2.5M6.75 15h2.5M14.75 9h2.5"
    "M14.75 12h1.25' stroke-width='1.5' stroke-linecap='round'/></svg>"
)

# The whole system. Nothing outside this block names a color, a shadow, a radius, a size in px
# for type, or a spacing length.
TOKENS_CSS = """
:root {
  /* color: the neutrals, then three hues that each mean one thing, each with a pale wash for a
     fill behind its own text, and a highlighter */
  --ink: #1B1916;     /* text, and the phone's own side of a conversation */
  --muted: #55514A;   /* secondary text, the edge of a checkbox, marks that mean "neither way" */
  --paper: #FAF9F7;   /* the canvas every page sits on */
  --surface: #FFFFFF; /* cards, fields and the top bar */
  --well: #F3F1ED;    /* a quiet fill: notices, table heads, received messages, hover */
  --sunk: #EEEBE6;    /* one step quieter: the open tab, a neutral pill, the row asked about */
  --neutral: #B4AEA3; /* the fill of a mark that means "neither way": an Unproven claim's
                         segment in a verdict bar. Only ever a mark's fill: never text, never
                         behind text, never an edge of anything else */
  --line: #E8E4DD;    /* hairlines and card edges; never a fill */
  --line-strong: #D6D1C8;  /* the edge of a field, a button or a pill */
  --accent: #3336A6;  /* yours to act on, and where you are: the main action, links, focus,
                         the record under review, what waits on you */
  --accent-press: #282B8C;  /* the main action under the pointer */
  --accent-wash: #EEEFFB;   /* its pale fill: the record under review, the arrival highlight */
  --accent-line: #BFC3EE;   /* the edge of an accent-wash fill, and a link's underline */
  --support: #1C7249; /* for the claim as stated, once an expert, counsel or the code checks
                         stand behind it; never a model's label or the AI reviewer's */
  --support-wash: #E4F2E9;
  --signal: #B43C28;  /* against the claim as stated, and errors; nothing else */
  --signal-wash: #FBE9E4;
  --signal-line: #F0C4BA;   /* the edge of a signal-wash fill */
  --quote: #f3e3a6;   /* the highlighter: words quoted from a record */
  /* shadows: a card, a raised card, and what floats over the page (the menu, the toast) */
  --shadow-1: 0 1px 2px rgba(27, 25, 22, .05);
  --shadow-2: 0 1px 2px rgba(27, 25, 22, .04), 0 10px 28px -10px rgba(27, 25, 22, .14);
  --shadow-3: 0 1px 1px rgba(27, 25, 22, .04), 0 2px 6px rgba(27, 25, 22, .04),
    0 24px 48px -16px rgba(27, 25, 22, .18);
  /* space: margin, padding and gap take only these */
  --s1: 4px; --s2: 8px; --s3: 12px; --s4: 16px; --s5: 24px; --s6: 32px; --s7: 48px; --s8: 64px;
  /* type: size and its line height, in pairs. 1 is the smallest text, 2 the body; 6 and 7 are
     serif headlines */
  --t1: 13px; --l1: 18px;
  --t2: 15px; --l2: 22px;
  --t3: 17px; --l3: 24px;
  --t4: 22px; --l4: 28px;
  --t5: 32px; --l5: 38px;
  --t6: 40px; --l6: 44px;
  --t7: 60px; --l7: 64px;
  --sans: "IBM Plex Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial,
    sans-serif;
  --mono: "IBM Plex Mono", ui-monospace, Menlo, Consolas, monospace;
  /* "Serif Figures" holds only the digits, in Plex Sans, so a 1 never reads as an l */
  --serif: "Serif Figures", "Instrument Serif", Georgia, serif;
  /* shape: a mark or a code chip, a control, a card, a message bubble, a pill */
  --radius-s: 4px; --radius: 8px; --radius-l: 12px; --radius-xl: 18px; --radius-pill: 999px;
  /* layout: a control's height, a status mark, the top bar's height, the reading measure */
  --control: 36px; --dot: 8px; --top: 52px; --measure: 68ch;
  --ease: cubic-bezier(.22, 1, .36, 1);
  color-scheme: light;
}
"""

THEME_CSS = (
    TOKENS_CSS
    + """
/* ---- base */
*, *::before, *::after { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; scrollbar-color: var(--line-strong) var(--paper); }
body { margin: 0; padding: 0; font: 400 var(--t2)/var(--l2) var(--sans);
  color: var(--ink); background: var(--paper); accent-color: var(--accent);
  -webkit-font-smoothing: antialiased; text-rendering: optimizeLegibility; }
::selection { background: var(--accent); color: var(--surface); }
main { max-width: 1120px; margin: 0 auto; padding: var(--s6) var(--s6) var(--s8); }
main.wide { max-width: 1360px; }
p { margin: 0 0 var(--s3); }
main p, main li, main dd, main blockquote { max-width: var(--measure); text-wrap: pretty; }
ul, ol { margin: 0 0 var(--s3); padding-left: var(--s5); }
li { margin: 0 0 var(--s1); }

/* type: seven sizes, three weights. A page's title is the serif; everything else is Plex. */
h1 { font: 400 var(--t6)/var(--l6) var(--serif); margin: 0 0 var(--s4); text-wrap: balance; }
h2 { font: 600 var(--t3)/var(--l3) var(--sans); margin: var(--s7) 0 var(--s3); }
h3, h4 { font: 600 var(--t2)/var(--l2) var(--sans); margin: var(--s5) 0 var(--s2); }
strong, b { font-weight: 600; }
h1 + p, .lede { color: var(--muted); }
.muted { color: var(--muted); }
small, .meta, .where { font-size: var(--t1); line-height: var(--l1); color: var(--muted); }
.mono, code { font: 400 var(--t1)/var(--l1) var(--mono); color: var(--muted);
  overflow-wrap: anywhere; }
.q { white-space: pre-wrap; }
/* visually hidden: kept for a screen reader and for tools that read the page */
.vh { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%);
  white-space: nowrap; }
a { color: var(--accent); text-decoration: underline 1px var(--accent-line);
  text-underline-offset: 0.2em; }
a:hover { text-decoration-color: var(--accent); }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
blockquote { margin: var(--s2) 0; padding: 0 0 0 var(--s3);
  border-left: 2px solid var(--line-strong); }
/* a quoted span: the highlighter and an ink underline, so it shows on every message bubble
   and without color; its words are ink on every fill, the ink bubble included */
mark { background: var(--quote); color: var(--ink); border-bottom: 1px solid var(--ink); }
hr { border: 0; border-top: 1px solid var(--line); margin: var(--s5) 0; }
/* an icon (ui/icons.py): a stroke drawing in the color of the words beside it */
svg.i { flex: none; width: 16px; height: 16px; fill: none; stroke: currentColor;
  stroke-width: 1.75; stroke-linecap: round; stroke-linejoin: round; }

/* ---- the top bar: the wordmark, the open case, the three pages used most and every page
   under More; then where the model runs, the reviewer, Account and Help. It stays at the top
   of the window as the page scrolls. */
header.top { position: sticky; top: 0; z-index: 20; background: var(--surface);
  border-bottom: 1px solid var(--line); }
.bar { display: flex; align-items: center; gap: var(--s2); min-height: var(--top);
  padding: 0 var(--s5); }
.brand { flex: none; display: flex; align-items: center; gap: var(--s2); color: var(--ink);
  text-decoration: none; }
.brand .mark { width: 22px; height: 22px; }
.brand span { font: 400 var(--t4)/var(--l4) var(--serif); }
.brand:has(+ .casename)::after { content: ""; height: 18px; margin-left: var(--s3);
  border-left: 1px solid var(--line-strong); }
.mark-page { fill: var(--ink); }
.mark-rule { stroke: var(--surface); }
.casename { flex: 0 1 auto; min-width: 0; padding: var(--s2) var(--s3);
  border-radius: var(--radius); font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted);
  text-decoration: none; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.casename .q { white-space: nowrap; }
a.casename:hover { background: var(--well); color: var(--ink); }
a.casename.on { background: var(--sunk); color: var(--ink); }
nav.tabs { flex: none; display: flex; align-items: center; gap: var(--s1); margin-left: auto;
  font: 500 var(--t1)/var(--l1) var(--sans); }
nav.tabs > a, .navmore > summary { display: inline-flex; align-items: center; gap: var(--s1);
  height: 32px; margin: 0; padding: 0 var(--s3); border-radius: var(--radius);
  color: var(--muted); text-decoration: none; white-space: nowrap; }
nav.tabs > a:hover, .navmore > summary:hover { background: var(--well); color: var(--ink); }
nav.tabs > a.on, .navmore > summary.on, .navmore[open] > summary { background: var(--sunk);
  color: var(--ink); }
/* More: every page of the case. Its button names the open page when that page is in the menu
   and not on the bar (class on), and on a narrow window, where the menu holds every page
   (class here). */
details.navmore { position: relative; margin: 0; }
.navmore > summary::before { content: none; }
.navmore[open] > summary { margin: 0; }
.navmore > summary .cur, .navmore > summary.on .lbl { display: none; }
.navmore > summary.on .cur { display: inline; }
.navmore > summary svg.i { width: 14px; height: 14px;
  transition: transform 0.15s var(--ease); }
.navmore[open] > summary svg.i { transform: rotate(180deg); }
/* no script closes the menu, so the open button spreads an unseen layer over the window: a
   click anywhere outside the menu lands on the button and closes it */
.navmore[open] > summary::after { content: ""; position: fixed; inset: 0; z-index: 1;
  cursor: default; }
.navmore > .navmenu { position: absolute; top: 100%; right: 0; z-index: 2; display: grid;
  min-width: 220px; max-height: calc(100vh - var(--top) - var(--s5)); overflow-y: auto;
  margin-top: var(--s2); padding: var(--s2); background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius-l); box-shadow: var(--shadow-3);
  scrollbar-width: thin; }
.navmenu a { padding: var(--s2) var(--s3); border-radius: var(--radius); color: var(--ink);
  text-decoration: none; white-space: nowrap; }
.navmenu a:hover { background: var(--well); }
.navmenu a.on { background: var(--sunk); font-weight: 600; }
.navmenu a.pri { display: none; }
.navmenu .sep { margin: var(--s2) var(--s1); border-top: 1px solid var(--line); }
.bar .right { flex: none; display: flex; align-items: center; gap: var(--s1);
  margin-left: var(--s2); font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
/* where the model runs: a ring for this computer, a solid dot (and a link to the choice) for
   the cloud model */
.pill { display: inline-flex; align-items: center; gap: var(--s2); height: 28px;
  margin-right: var(--s1); padding: 0 var(--s3) 0 var(--s2);
  border: 1px solid var(--line-strong); border-radius: var(--radius-pill);
  background: var(--surface); color: var(--muted); text-decoration: none; white-space: nowrap; }
.pill::before { content: ""; flex: none; width: var(--dot); height: var(--dot);
  border-radius: 50%; border: 2px solid var(--muted); }
a.pill::before { background: var(--muted); }
a.pill:hover { background: var(--well); color: var(--ink); }
.who { display: inline-flex; align-items: center; gap: var(--s2); min-width: 0; height: 32px;
  padding: 0 var(--s2); border-radius: var(--radius); color: var(--ink);
  text-decoration: none; white-space: nowrap; }
.who svg.i { width: 22px; height: 22px; padding: var(--s1); border-radius: 50%;
  border: 1px solid var(--line-strong); color: var(--muted); }
a.who svg.i { border-style: dashed; }
a.who:hover { background: var(--well); }
.bar .right a.help { display: inline-flex; align-items: center; height: 32px;
  padding: 0 var(--s2); border-radius: var(--radius); color: var(--muted);
  text-decoration: none; }
.bar .right a.help:hover { background: var(--well); color: var(--ink); }
.bar .right a.help.on { background: var(--sunk); color: var(--ink); }

/* ---- notices. The page-top notices (demo case, untested format, verdicts out of date) are one
   small quiet strip each; they stay on every page. A warning inside the page is a framed box
   with a stronger edge, so that frame always means "read this". */
.banner { margin: 0 0 var(--s4); padding: var(--s2) var(--s3); background: var(--well);
  border: 1px solid var(--line); border-radius: var(--radius); font-size: var(--t1);
  line-height: var(--l1); }
/* stacked notices read as one block: a small step between them, the full one after the last */
.banner:has(+ .banner) { margin-bottom: var(--s1); }
.banner p { margin: var(--s1) 0 0; color: var(--muted); }
.banner strong { font-weight: 600; }
.banner > details { margin: 0; }
.banner details > summary { font-size: var(--t1); line-height: var(--l1); }
.banner details > summary strong { font-weight: 500; }
.banner form { margin: var(--s2) 0 0; }
.banner .banner { margin: var(--s2) 0 0; padding: 0; background: transparent; border: 0; }
p.warn:not(.format-notice), .caution, .flash { max-width: var(--measure); margin: 0 0 var(--s4);
  padding: var(--s3) var(--s4); background: var(--well); border: 1px solid var(--line-strong);
  border-radius: var(--radius-l); }
.flash.err { border-color: var(--signal-line); background: var(--signal-wash);
  color: var(--signal); }
.flash.toast { position: fixed; right: var(--s5); bottom: var(--s5); z-index: 30; margin: 0;
  max-width: min(420px, calc(100vw - var(--s7))); background: var(--ink);
  color: var(--surface); border-color: var(--ink); box-shadow: var(--shadow-3);
  animation: toast-out 0.3s ease 7s forwards; }
.flash.toast.err { animation: none; background: var(--signal); border-color: var(--signal);
  color: var(--surface); }
@keyframes toast-out { to { opacity: 0; visibility: hidden; } }
p.format-notice { margin: var(--s1) 0; font-size: var(--t1); line-height: var(--l1); }
p.format-notice strong { font-weight: 600; }
.flash.recovery h2 { margin: 0 0 var(--s2); }
.recovery-key { font-size: var(--t3); line-height: var(--l3); color: var(--ink); }

/* coming back to the item a form acted on: mark it. The bar stays over the page, so an
   anchor stops a step below it. */
[id] { scroll-margin-top: calc(var(--top) + var(--s4)); }
:target { outline: 2px solid var(--accent); outline-offset: var(--s1); }
main:target, section:target, h2:target, h3:target, tr:target, details:target { outline: 0; }
tr:target td, tr.target td { background: var(--sunk); }
tr.target td { font-weight: 600; }

/* ---- motion that explains a change, and nothing else. It never delays reading: a status is
   on screen at once, and the motion only draws the eye to it.
   - Arriving: the item a form acted on, the record a link jumped to and a claim whose verdict
     the re-run just changed (.changed, written for one page only) light up in the accent wash,
     which fades to their resting look. The record under review in a conversation rests on
     that wash, so it arrives lit and stays lit. Not the side ledger's row: it marks where you
     are, not what changed. Sections and headings stay still: a whole block flashing says
     nothing.
   - Folds: the content slides in as a fold opens, so the eye keeps its place; closing is
     instant. The More menu opens the same way.
   Under reduced motion nothing moves: the arrival keeps a still wash, the folds just open. */
:target:not(main, section, h1, h2, h3, details, tr, .ledger li),
tr:target td, tr.target td, .msg.target, li.changed {
  animation: arrive 1.6s var(--ease); }
@keyframes arrive { from { background-color: var(--accent-wash); } }
details > summary::before { transition: transform 0.15s var(--ease); }
details::details-content { opacity: 0; translate: 0 calc(-1 * var(--s2));
  transition: opacity 0.2s var(--ease), translate 0.2s var(--ease); }
details[open]::details-content { opacity: 1; translate: none; }
@media (prefers-reduced-motion: reduce) {
  :target:not(main, section, h1, h2, h3, details, tr, .ledger li),
  tr:target td, tr.target td, .msg.target, li.changed { animation: none; }
  li.changed { background: var(--accent-wash); }
  details > summary::before { transition: none; }
  details::details-content { transition: none; }
  .navmore > summary svg.i { transition: none; }
}

/* ---- tables: a white card. The header is a quiet band, rows sit on hairlines, and every
   cell is inset by the same step so the text never touches the card's edge. */
table { border-collapse: separate; border-spacing: 0; width: 100%; margin: var(--s2) 0 var(--s5);
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius-l);
  box-shadow: var(--shadow-1); font-variant-numeric: tabular-nums; }
th, td { padding: var(--s3) var(--s4); text-align: left; vertical-align: top;
  border-bottom: 1px solid var(--line); overflow-wrap: anywhere; }
tbody tr:last-child > td { border-bottom: 0; }
th { font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); white-space: nowrap;
  background: var(--well); vertical-align: bottom; }
/* the card's corners: the cells at its corners take the same curve, so no fill pokes out */
thead tr:first-child > :first-child { border-top-left-radius: var(--radius-l); }
thead tr:first-child > :last-child { border-top-right-radius: var(--radius-l); }
tbody tr:last-child > td:first-child { border-bottom-left-radius: var(--radius-l); }
tbody tr:last-child > td:last-child { border-bottom-right-radius: var(--radius-l); }
td.when { white-space: nowrap; color: var(--muted); }
td .mono { display: inline-block; }
td p { margin: 0; }
td:has(> form.inline):not(:has(input[type=text])) { white-space: nowrap; }
td:has(> form.inline) details { white-space: normal; margin-top: var(--s1); }

/* ---- records as rows (ui/records.py): the date once per run of rows, the phone's local time,
   the sender, the message, then its row in the file, small and muted at the right edge. The
   row asked about is filled. The values as exported fold under the table. */
table.recs { margin: var(--s2) 0; }
table.recs td { overflow-wrap: break-word; word-break: normal; }
table.recs td.d { white-space: nowrap; color: var(--muted); }
table.recs td.t { white-space: nowrap; }
table.recs td.what { min-width: 26ch; }
table.recs td.src, table.recs td.tier { color: var(--muted); font-size: var(--t1);
  line-height: var(--l1); }
table.recs th:last-child, table.recs td.src { text-align: right; }
table.recs td.src { white-space: nowrap; }
table.recs td.src .mono { white-space: normal; }
table.recs tr.target td { font-weight: 400; }
table.recs tr.target td.what { font-weight: 600; }
table.recs strong.warn { display: inline-block; margin-top: var(--s1); font-size: var(--t1);
  line-height: var(--l1); }
details.exported { margin: 0 0 var(--s5); }
details.exported > summary { color: var(--muted); font-size: var(--t1); line-height: var(--l1); }
details.exported > summary:hover { color: var(--ink); }
details.exported ol, details.exported > p { font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }
p.conv-head { margin: 0 0 var(--s1); }
p.conv-note, p.cited-note { margin: 0 0 var(--s1); max-width: none; font-size: var(--t1);
  line-height: var(--l1); }
p.cited-more { margin: 0 0 var(--s2); font-size: var(--t1); line-height: var(--l1); }

/* ---- forms: the label above its field; fields are white with a quiet edge, and one focus
   ring */
form { margin: 0; }
form.inline { display: inline; }
form.box, form.plain { margin: var(--s3) 0 var(--s5); }
form.box > :last-child, form.plain > :last-child { margin-bottom: 0; }
fieldset { border: 0; margin: 0 0 var(--s3); padding: 0; min-width: 0; }
legend { padding: 0; margin: 0 0 var(--s1); font: 600 var(--t1)/var(--l1) var(--sans); }
label:has(> input[type=text], > input[type=password], > input[type=number], > .select,
  > textarea, > .unit-input) { display: inline-grid; grid-template-columns: minmax(0, 1fr);
  gap: var(--s1); vertical-align: top; max-width: 100%; margin: 0 var(--s3) var(--s2) 0;
  font: 600 var(--t1)/var(--l1) var(--sans); }
/* a field with its button beside it: both sit on the field's bottom edge */
label:has(> input[type=text], > .select):has(+ button) { vertical-align: bottom;
  margin-bottom: 0; }
label + button { vertical-align: bottom; margin-top: var(--s2); }
label:has(> textarea[name]), label:has(> input[type=text].wide) { display: grid;
  margin-right: 0; }
label:has(> input[type=checkbox], > input[type=radio]) { display: inline-flex;
  align-items: flex-start; gap: var(--s2); margin: 0 var(--s4) var(--s1) 0; cursor: pointer; }
input[type=text], input[type=password], input[type=number], input[type=search], select {
  height: var(--control); }
input[type=text], input[type=password], input[type=number], input[type=search],
input[type=file], textarea, select { font: 400 var(--t2)/var(--l2) var(--sans);
  color: var(--ink); background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: var(--radius); padding: 0 var(--s3); margin: 0; max-width: 100%;
  caret-color: var(--accent); }
input[type=text], input[type=password] { min-width: min(280px, 100%); }
input[type=text].wide, textarea { width: 100%; }
textarea { display: block; padding: var(--s2) var(--s3); min-height: 96px; resize: vertical; }
input[type=file] { padding: var(--s2); border-style: dashed; }
input[type=file]::file-selector-button { font: 600 var(--t1)/var(--l1) var(--sans);
  color: var(--ink); background: var(--well); border: 1px solid var(--line-strong);
  border-radius: var(--radius); padding: var(--s1) var(--s3); margin-right: var(--s3);
  cursor: pointer; }
/* A dropdown is drawn like a field: the system's arrows give way to the disclosure chevron,
   which the wrapper carries (ui/pages.py _select; a <select> takes no ::after). The open list
   stays the system's own: the page runs no script. */
.select { position: relative; display: inline-grid; max-width: 100%; vertical-align: middle; }
.select > select { appearance: none; -webkit-appearance: none; width: 100%;
  padding-right: var(--s6); cursor: pointer; }
.select::after { content: ""; position: absolute; top: 50%; right: var(--s3); width: 7px;
  height: 7px; border: solid var(--muted); border-width: 0 1.5px 1.5px 0;
  transform: translateY(-75%) rotate(45deg); pointer-events: none; }
.select:hover::after { border-color: var(--ink); }
.select:has(> select:disabled)::after { border-color: var(--line-strong); }
/* A short pick is not a dropdown but one segmented bar of radios, every choice in view (ui/pages.py
   _choice_bar): the choices sit in one quiet track and the picked one is the white tab, bold,
   as in the Audit log's filters. The bar is a field's height. No choice takes a verdict's
   color: picking Supported is not yet support. */
fieldset.choice { margin: 0 0 var(--s3); }
.choice-bar { display: inline-flex; flex-wrap: wrap; gap: var(--s1); max-width: 100%;
  padding: var(--s1); background: var(--sunk); border-radius: var(--radius); }
.choice .choice-bar > label { position: relative; display: inline-flex; align-items: center;
  gap: var(--s2); min-height: 28px; margin: 0; padding: 0 var(--s3);
  border-radius: var(--radius-s); font: 500 var(--t2)/var(--l2) var(--sans);
  color: var(--muted); cursor: pointer;
  transition: background-color 0.15s var(--ease), color 0.15s var(--ease); }
.choice .choice-bar input[type=radio] { position: absolute; inset: 0; width: 100%;
  height: 100%; margin: 0; opacity: 0; translate: none; cursor: pointer; }
.choice .choice-bar > label:hover { color: var(--ink); background: var(--well); }
.choice .choice-bar > label:has(> input:checked) { color: var(--ink); font-weight: 600;
  background: var(--surface); box-shadow: var(--shadow-1); }
.choice .choice-bar > label:has(> input:focus-visible) { outline: 2px solid var(--accent);
  outline-offset: 0; }
input::placeholder, textarea::placeholder { color: var(--muted); opacity: 1; }
input:focus-visible, textarea:focus-visible, select:focus-visible {
  outline: 2px solid var(--accent); outline-offset: 0; border-color: var(--accent); }
input:disabled, select:disabled, textarea:disabled { color: var(--muted);
  background: var(--well); border-color: var(--line); cursor: not-allowed; }
/* Checkboxes and radios drawn in CSS (the page allows no images): an 18px box, accent when
   checked. Forced-colors mode gets the system control back. */
input[type=checkbox], input[type=radio] { appearance: none; -webkit-appearance: none;
  flex: none; display: inline-grid; place-content: center; width: 18px; height: 18px;
  margin: 0; translate: 0 2px; background: var(--surface);
  border: 1px solid var(--muted); border-radius: var(--radius-s); cursor: pointer; }
input[type=radio] { border-radius: 50%; }
input[type=checkbox]::before { content: ""; width: 9px; height: 5px;
  border: solid var(--surface); border-width: 0 0 2px 2px;
  transform: translateY(-1px) rotate(-45deg) scale(0); }
input[type=radio]::before { content: ""; width: 8px; height: 8px; border-radius: 50%;
  background: var(--surface); transform: scale(0); }
input[type=checkbox]:checked, input[type=radio]:checked { background: var(--accent);
  border-color: var(--accent); }
input[type=checkbox]:checked::before { transform: translateY(-1px) rotate(-45deg) scale(1); }
input[type=radio]:checked::before { transform: scale(1); }
@media (forced-colors: active) {
  input[type=checkbox], input[type=radio] { appearance: auto; -webkit-appearance: auto; }
  input[type=checkbox]::before, input[type=radio]::before { content: none; }
  .select > select { appearance: auto; -webkit-appearance: auto; padding-right: var(--s1); }
  .select::after { content: none; }
  .choice .choice-bar input[type=radio] { position: static; width: auto; height: auto;
    opacity: 1; }
}
/* a number with its unit inside the field */
.unit-input { display: flex; align-items: center; height: var(--control); max-width: 200px;
  background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: var(--radius); font-weight: 400; }
.unit-input:focus-within { outline: 2px solid var(--accent); outline-offset: 0;
  border-color: var(--accent); }
.unit-input input[type=number] { flex: 1; min-width: 0; height: auto; border: 0; outline: 0;
  background: transparent; -moz-appearance: textfield; appearance: textfield; }
.unit-input input::-webkit-outer-spin-button,
.unit-input input::-webkit-inner-spin-button { -webkit-appearance: none; margin: 0; }
.unit-input .unit { padding: 0 var(--s3) 0 var(--s1); font-size: var(--t2);
  line-height: var(--l2); color: var(--muted); }
form.settings { display: grid; gap: var(--s4); }
form.settings .settings-head h3 { margin: 0; }
form.settings .settings-head p { margin: 0; color: var(--muted); }
form.settings .fields { display: grid; gap: var(--s4) var(--s5); max-width: 640px;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); }
form.settings label.field { display: grid; align-content: start; gap: var(--s1); margin: 0; }
form.settings small { font-weight: 400; }
form.settings .actions { display: flex; }

/* ---- buttons: three ranks. Solid accent is the page's main action, and Accept on each open
   evidence item (the one decision that item waits for); every other button is white with a
   quiet edge; a link does the rest. Accept is never green: it accepts what the item shows, for
   the claim or against it. A button gives a little under the pointer's press. */
button, a.button, a.dl { display: inline-flex; align-items: center; justify-content: center;
  gap: var(--s2); min-height: var(--control); padding: 0 var(--s4); margin: 0;
  font: 600 var(--t2)/var(--l2) var(--sans); color: var(--ink); background: var(--surface);
  border: 1px solid var(--line-strong); border-radius: var(--radius);
  box-shadow: var(--shadow-1); text-decoration: none; cursor: pointer; vertical-align: middle;
  white-space: nowrap;
  transition: border-color 0.15s var(--ease), background-color 0.15s var(--ease); }
button:hover, a.button:hover, a.dl:hover { background: var(--well); }
button:active, a.button:active, a.dl:active { translate: 0 1px; box-shadow: none; }
button.primary, button[value=accepted], a.button.primary { background: var(--accent);
  border-color: var(--accent); color: var(--surface); font-weight: 500; }
button.primary:hover, button[value=accepted]:hover, a.button.primary:hover {
  background: var(--accent-press); border-color: var(--accent-press); }
button:disabled, button.primary:disabled { color: var(--muted); background: var(--well);
  border-color: var(--line); box-shadow: none; translate: none; cursor: not-allowed; }
/* the choice already made: it keeps this look under the pointer too, whatever its rank */
button[aria-pressed=true], button[aria-pressed=true]:hover,
button.primary[aria-pressed=true]:hover { background: var(--accent-wash);
  border-color: var(--accent); color: var(--accent); }
button + button, form.inline + form.inline button, button + a.button { margin-left: var(--s2); }
@media (prefers-reduced-motion: reduce) {
  button, a.button, a.dl, .flash.toast, .choice .choice-bar > label { transition: none;
    animation: none; }
}

/* ---- disclosures: a small drawn chevron that points down and turns up when open. The title
   is as wide as its words and takes a quiet fill under the pointer. */
details { margin: var(--s2) 0; }
details > summary { list-style: none; cursor: pointer; width: fit-content;
  margin: 0 calc(-1 * var(--s2)); padding: var(--s1) var(--s2); border-radius: var(--radius); }
details > summary::-webkit-details-marker { display: none; }
details > summary:hover { background: var(--sunk); }
details > summary::before { content: ""; display: inline-block; width: 7px; height: 7px;
  margin: 0 var(--s2) 0 0; vertical-align: 0.25em; border: solid var(--muted);
  border-width: 0 1.5px 1.5px 0; transform: rotate(45deg); }
details[open] > summary::before { transform: rotate(-135deg); vertical-align: 0.05em; }
details > summary:hover::before { border-color: var(--ink); }
details[open] > summary { margin-bottom: var(--s2); }
/* read more: one short line shows; the full wording opens under it, on the same page */
p.short { margin: 0 0 var(--s1); color: var(--muted); }
details.readmore { margin: 0 0 var(--s3); }
details.readmore > summary { font-size: var(--t1); line-height: var(--l1); color: var(--muted); }
details.readmore > summary:hover, details.readmore[open] > summary { color: var(--ink); }
details.readmore > p, details.readmore li { color: var(--muted); }
details.readmore > :last-child { margin-bottom: 0; }

/* ---- status words. A verdict is its signed words in a pill, behind a mark. The words are
   always ink; the mark and the pill's tint say which way: support green for the claim, signal
   against it, accent for support that waits on the expert's answer, neutral for neither. The
   fill says how far it has gone: a solid mark on a tinted pill for support the expert confirmed
   and for contradicted; a ring on a white pill with the finding's edge for support by code
   checks or counsel, for a contradiction that waits on the expert's confirm and for support
   that waits on the expert; a ring on a neutral pill for unproven; a dashed ring for not
   tested. So support the expert has not confirmed never wears the expert-confirmed mark, and
   support that rests on the AI reviewer (v-supai) takes no green at all: it keeps the plain ink
   ring on a white pill. The green is opt-in: a Supported verdict takes it only with v-earned,
   which _vcls in ui/pages.py writes when an expert, counsel or the code checks stand behind
   the verdict and nothing it rests on changed after the run. Without it the mark is ink (solid
   for v-sup, a ring otherwise) on a white pill, so a pill built anywhere else, or a verdict
   that is not current, never shows green. The words always show, so no verdict rests on the
   mark or its color. */
.verdict { display: inline-flex; align-items: center; gap: var(--s2); min-height: 24px;
  padding: 0 var(--s3) 0 var(--s2); background: var(--surface);
  border: 1px solid var(--line-strong); border-radius: var(--radius-pill);
  font-size: var(--t1); line-height: var(--l1); font-weight: 600; white-space: nowrap;
  text-decoration: none; color: var(--ink); }
.verdict::before { content: ""; flex: none; width: var(--dot); height: var(--dot);
  border-radius: 50%; border: 2px solid var(--ink); }
.v-sup::before { background: var(--ink); }
.v-earned { border-color: var(--support); }
.v-earned::before { border-color: var(--support); }
.v-sup.v-earned { background: var(--support-wash); border-color: var(--support-wash); }
.v-sup.v-earned::before { background: var(--support); }
.v-con { background: var(--signal-wash); border-color: var(--signal-line); }
.v-con::before { background: var(--signal); border-color: var(--signal); }
.v-confirm { border-color: var(--signal); }
.v-confirm::before { border-color: var(--signal); }
.v-await { background: var(--accent-wash); border-color: var(--accent-line); }
.v-await::before { border-color: var(--accent); }
.v-unp { background: var(--sunk); border-color: var(--sunk); }
.v-unp::before { border-color: var(--muted); }
.verdict.v-nt::before { border-style: dashed; border-width: 1px; }
/* A verdict pill that carries an icon (ui/icons.py) in place of the dot: the Claims list, the
   case page and the audit's progress. The icon takes the verdict's color; the words (.w) stay
   ink. Green only with v-earned, as above. An Unproven ring is dashed. */
.verdict:has(> svg.i) { gap: var(--s1); font-weight: 500; color: var(--muted); }
.verdict:has(> svg.i)::before { content: none; }
.verdict .w { color: var(--ink); }
.verdict:has(> svg.i).v-con, .verdict:has(> svg.i).v-confirm { color: var(--signal); }
.verdict:has(> svg.i).v-await { color: var(--accent); }
.verdict:has(> svg.i).v-earned { color: var(--support); }
.verdict.v-unp svg.i { stroke-dasharray: 3.2 3.4; }
/* every other tag is a small chip: white with a quiet edge. Against the claim takes the signal
   tint; what an expert confirmed is ink and bold; a count of none recedes. */
.badge, .stpill, .chip, .tag, .sel-n { display: inline-flex; align-items: center;
  gap: var(--s1); min-height: 24px; padding: 0 var(--s2); background: var(--surface);
  border: 1px solid var(--line-strong); border-radius: var(--radius);
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); white-space: nowrap; }
.badge + .badge, .stpill + .stpill, .badge + .stpill { margin-left: var(--s1); }
.b-against, .st-rejected.stpill, .chip.flag, .tag.left, .sel-n { color: var(--signal);
  background: var(--signal-wash); border-color: var(--signal-line); font-weight: 600; }
.sel-n.none { color: var(--muted); background: var(--sunk); border-color: var(--sunk);
  font-weight: 500; }
.b-conf, .st-confirmed.stpill, .chip.ok, .tag.pick { color: var(--ink); font-weight: 600; }
/* the Timeline's "Matches": the records agree with the time the document states, by code */
.tl .chip.ok { color: var(--support); border-color: var(--support); font-weight: 600; }
.stpill b { color: var(--ink); margin-left: var(--s1); }
/* a count of none is not a status: no weight and no signal */
.stpill.zero, .stpill.zero b { color: var(--muted); font-weight: 400; }
.stpill.zero { background: var(--sunk); border-color: var(--sunk); }
.counts { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s1); }
.counts .stpill + .stpill { margin-left: 0; }
/* a chip's icon; a chip that waits on you (the accent wash, behind a ring unless it has an
   icon); a chip that only notes something (the quiet fill) */
.chip svg.i { width: 14px; height: 14px; }
.chip.todo { background: var(--accent-wash); border-color: var(--accent-line); }
.chip.todo::before { content: ""; flex: none; width: var(--dot); height: var(--dot);
  margin-right: var(--s1); border-radius: 50%; border: 2px solid var(--accent); }
.chip.todo:has(svg)::before { content: none; }
.chip.plain { background: var(--sunk); border-color: var(--sunk); }
/* the one filled tag: this waits on you */
.gap.you { display: inline-flex; align-items: center; min-height: 24px; padding: 0 var(--s3);
  border-radius: var(--radius-pill); background: var(--accent); color: var(--surface);
  font-weight: 500; }

/* ---- a list of claims: one card, a row each */
.ledger { list-style: none; margin: 0; padding: 0; background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius-l); box-shadow: var(--shadow-1); }
/* no overflow clip on the card, so a row's focus ring shows whole; the end rows take the
   card's corners instead, so a row's hover fill stays inside them */
.ledger li { position: relative; margin: 0; max-width: none;
  border-bottom: 1px solid var(--line); }
.ledger li:first-child { border-radius: var(--radius-l) var(--radius-l) 0 0; }
.ledger li:last-child { border-bottom: 0; border-radius: 0 0 var(--radius-l) var(--radius-l); }
.ledger li:only-child { border-radius: var(--radius-l); }
.ledger li:hover { background: var(--paper); }
.ledger .row { padding: var(--s3) var(--s4); }
.ledger .head { display: flex; flex-wrap: wrap; align-items: center;
  justify-content: space-between; gap: var(--s1) var(--s3); }
.ledger .meta { font-size: var(--t1); line-height: var(--l1); color: var(--muted);
  font-variant-numeric: tabular-nums; }
.ledger .meta a { color: var(--ink); font-weight: 600; text-decoration: none; }
.ledger .meta a::after { content: ""; position: absolute; inset: 0; }
.ledger .needs, .ledger .gap { font-size: var(--t1); line-height: var(--l1); color: var(--muted); }
section.group { margin: var(--s7) 0 0; }
.ghead { display: flex; flex-wrap: wrap; align-items: baseline; gap: var(--s1) var(--s3);
  margin: 0 0 var(--s3); }
.ghead h2 { margin: 0; }
.ghead .muted { font-size: var(--t1); line-height: var(--l1); }

/* ---- a conversation around a record, as a messaging app shows it: the sender above each
   bubble, its time under it. Received messages take the quiet fill and sit left; the phone's
   own are ink and sit right; the record under review sits on an accent band with an accent
   ring around its bubble. */
.thread { display: flex; flex-direction: column; gap: var(--s2); margin: var(--s2) 0; }
.msg { display: grid; justify-items: start; gap: var(--s1); padding: var(--s1) var(--s3);
  border-left: 3px solid transparent; border-radius: var(--radius); }
.msg.out { justify-items: end; }
.msg.target { padding: var(--s3); background: var(--accent-wash);
  border-left-color: var(--accent); }
.msg .who2 { font-size: var(--t1); line-height: var(--l1); font-weight: 500; }
.msg .t { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s1) var(--s2);
  font-size: var(--t1); line-height: var(--l1); color: var(--muted);
  font-variant-numeric: tabular-nums; }
.msg .body { max-width: min(78%, 520px); padding: var(--s2) var(--s4);
  border-radius: var(--radius-xl); border-bottom-left-radius: var(--radius-s);
  background: var(--well); overflow-wrap: anywhere; }
.msg.out .body { background: var(--ink); color: var(--surface); font-weight: 500;
  border-bottom-left-radius: var(--radius-xl); border-bottom-right-radius: var(--radius-s); }
.msg.target .body { outline: 2px solid var(--accent); outline-offset: 2px; }
.msg.target:not(.out) .body { background: var(--surface); }
.msg .cited { display: inline-flex; align-items: center; min-height: 24px;
  padding: 0 var(--s2); background: var(--surface); border: 1px solid var(--accent-line);
  border-radius: var(--radius-pill); font-weight: 600; color: var(--accent); }

/* ---- an evidence item and other blocks that are one unit: a white card */
.item { margin: var(--s3) 0; padding: var(--s4) var(--s5); background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius-l); box-shadow: var(--shadow-1); }
.card { margin: var(--s5) 0; }
section.agent { margin: var(--s5) 0; padding: var(--s4) var(--s5); background: var(--surface);
  border: 1px solid var(--accent-line); border-radius: var(--radius-l);
  box-shadow: var(--shadow-1); }
section.agent ul.proposed { margin: var(--s2) 0 var(--s3); }
details.flag { margin-top: var(--s1); }
ul.flags form.inline button { margin-left: var(--s2); }
ul.setuplist { list-style: none; padding: 0; margin: 0 0 var(--s3); background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius-l); box-shadow: var(--shadow-1); }
ul.setuplist li { margin: 0; max-width: none; padding: var(--s3) var(--s4);
  border-bottom: 1px solid var(--line); }
ul.setuplist li:last-child { border-bottom: 0; }
dl.record { display: grid; grid-template-columns: max-content minmax(0, 1fr);
  gap: var(--s1) var(--s5); margin: 0 0 var(--s3); }
dl.record dt { color: var(--muted); }
dl.record dd { margin: 0; }
details.case-settings { margin: var(--s3) 0 var(--s5); }
.inline-actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s2) var(--s3);
  margin: 0 0 var(--s2); }
.inline-actions .muted { flex: 1 1 260px; font-size: var(--t1); line-height: var(--l1); }
.inline-actions button + button, .inline-actions button + a.button { margin-left: 0; }

/* ---- a page's head and its blocks. Under the page-top notices the serif title starts a step
   lower, so the notices stand clear of the page. A sheet is the white card for a block
   that is one unit and is not a list or a table: a form, a status, a set of facts. A count
   beside a section's heading is a small quiet pill. */
:where(main:has(> .banner, > .ov-notices)) h1 { margin-top: var(--s6); }
.sheet, form.box.sheet { margin: 0 0 var(--s5); padding: var(--s5); background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius-l); box-shadow: var(--shadow-1); }
.sheet > :first-child { margin-top: 0; }
.sheet > :last-child { margin-bottom: 0; }
h2 .count { display: inline-grid; place-items: center; min-width: 22px; height: 22px;
  margin-left: var(--s1); padding: 0 var(--s2); border-radius: var(--radius-pill);
  background: var(--sunk); font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted);
  font-variant-numeric: tabular-nums; vertical-align: 2px; }
/* the link up to the page above this one: quiet, behind an arrow, over the title */
p.back { margin: 0 0 var(--s3); font: 500 var(--t1)/var(--l1) var(--sans); }
p.back a { display: inline-flex; align-items: center; gap: var(--s1); color: var(--muted);
  text-decoration: none; }
p.back a:hover { color: var(--ink); }
p.back + h1 { margin-top: 0; }

/* ---- narrower windows. Under 1100px the bar keeps only More, which then holds every page
   and names the open one. Under 820px the bar is two rows: the wordmark, the case and More,
   then a slim strip with where the model runs, the reviewer and Help. Under 600px tables
   scroll sideways and titles step down a size. */
@media (max-width: 1100px) {
  nav.tabs:has(> details.navmore) > a { display: none; }
  .navmenu a.pri { display: block; }
  .navmore > summary.here .lbl { display: none; }
  .navmore > summary.here .cur { display: inline; }
  .navmore > summary.here { background: var(--sunk); color: var(--ink); }
}
@media (max-width: 960px) {
  main { padding: var(--s5) var(--s5) var(--s8); }
}
@media (max-width: 820px) {
  :root { --top: 80px; }
  .bar { flex-wrap: wrap; gap: 0 var(--s2); padding: 0 var(--s4); }
  .brand, nav.tabs { height: 48px; }
  .casename { flex: 1 1 0; padding: var(--s1) var(--s2); }
  .bar .right { order: 9; flex: 1 1 100%; min-width: 0; min-height: 30px;
    margin: 0 calc(-1 * var(--s4)); padding: 0 var(--s4); gap: var(--s2);
    background: var(--well); border-top: 1px solid var(--line); }
  .pill { flex: none; height: auto; margin: 0; padding: 0; background: transparent; border: 0; }
  a.pill:hover { background: transparent; }
  .who { flex: 0 1 auto; display: block; height: auto; padding: 0; overflow: hidden;
    text-overflow: ellipsis; }
  .who svg.i { display: none; }
  .bar .right a.help { flex: none; height: auto; padding: 0; }
  .bar .right .who + a.help { margin-left: auto; }
}
@media (max-width: 600px) {
  main { padding: var(--s5) var(--s4) var(--s7); }
  h1 { font-size: var(--t5); line-height: var(--l5); }
  table { display: block; overflow-x: auto; }
  th, td { overflow-wrap: normal; }
  .msg { padding: var(--s1) var(--s2); }
  .msg.target { padding: var(--s3) var(--s2); }
  .msg .body { max-width: 88%; }
  input[type=text], input[type=password] { min-width: 0; width: 100%; }
  dl.record { grid-template-columns: minmax(0, 1fr); gap: 0; }
  dl.record dd { margin: 0 0 var(--s2); }
  .sheet, form.box.sheet { padding: var(--s4); }
}
"""
)

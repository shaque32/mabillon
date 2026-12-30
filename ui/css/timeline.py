"""Timeline (/timeline).

This page's own CSS, scoped to its markup (see ui/css/__init__.py). The page draws the screen's
own rows (ui/timeline_rows.py) in the report's class names; the report keeps its look, and only
the screen is styled here, under .pg-timeline. App pages do not load the report's stylesheet, so
every rule these rows need on screen is in this module or in ui/theme.py.

The stated times read as one ledger, a single card whose rows are split by hairlines, each row the
document's words, the phone records on a quiet rail, and one status. A few rules name .pg-gaps and
.strips too: Gaps in the records shared them until it had a style module of its own
(ui/css/gaps.py), and nothing on that page meets them now.
"""

CSS = """
/* Timeline and Gaps. The page head is the lede, then the explanation and the settings folded
   side by side. */
.pg-timeline > .tl-summary { margin: 0 0 var(--s1); color: var(--muted); }
.pg-timeline > .cited-note, .pg-gaps > .cited-note { max-width: 96ch; }
.pg-timeline > details.readmore { margin: 0 0 var(--s1); }
.tl-folds { display: flex; flex-wrap: wrap; align-items: baseline; gap: var(--s1) var(--s5);
  margin: var(--s2) 0 0; }
.tl-folds > details, .tl-folds > details.case-settings { margin: 0; }
.tl-folds > details { min-width: 0; max-width: 100%; }
.tl-folds > details[open] { flex-basis: 100%; }
.tl-folds form.settings .fields {
  grid-template-columns: repeat(auto-fit, minmax(min(220px, 100%), 1fr)); }
.tl-folds form.settings { margin: var(--s2) 0 var(--s4); padding: var(--s4);
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); }
.tl-folds > details > summary { color: var(--muted); }
.tl-folds > details > summary:hover, .tl-folds > details[open] > summary { color: var(--ink); }
.tl-folds > details.more > p { margin: 0 0 var(--s1); color: var(--muted); }
.tl-folds form.settings { max-width: 720px; }
.pg-timeline h2 .n, .pg-gaps h2 .n { margin-left: var(--s1);
  font: 500 var(--t2)/var(--l2) var(--sans); color: var(--muted);
  font-variant-numeric: tabular-nums; }
.pg-timeline > .tl-summary { font-size: var(--t3); line-height: var(--l3); }

/* Timeline: one card, a row per stated time: what the document says, what the phones hold,
   and the result at the right */
.tl { list-style: none; margin: 0; padding: 0; background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius);
  overflow: hidden; }
.tl > li, .tl-head { display: grid; gap: var(--s2) var(--s6); margin: 0; max-width: none;
  grid-template-columns: minmax(0, 5fr) minmax(0, 7fr) 120px; }
.tl > li { padding: var(--s4) var(--s5); border-bottom: 1px solid var(--line); }
.tl > li:last-child { border-bottom: 0; }
/* the three columns, named once above each list instead of on every row; inset like the rows */
.tl-head { padding: 0 var(--s5) var(--s2); font: 500 var(--t1)/var(--l1) var(--sans);
  color: var(--muted); }
.tl-head > span:last-child { text-align: right; }
.tl > li:target { outline: 0; background: var(--well); }
.tl .meta { font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.tl .said { margin: var(--s1) 0; font: 600 var(--t3)/var(--l3) var(--sans); }
.tl details { margin: 0 0 var(--s1); }
.tl details > summary { font-size: var(--t1); line-height: var(--l1); color: var(--muted); }
.tl details > summary:hover, .tl details[open] > summary { color: var(--ink); }
.tl li > div > details > .q { display: block; max-width: 72ch; padding: 0 0 0 var(--s3);
  border-left: 2px solid var(--line-strong); }
.tl .recs { display: grid; gap: var(--s1); align-content: start; }
.tl .recs ul { list-style: none; margin: var(--s1) 0 0; padding: 0; }
.tl .recs li { margin: 0 0 var(--s2); padding: 0 0 0 var(--s3); max-width: none;
  font-size: var(--t1); line-height: var(--l1); border-left: 2px solid var(--line); }
.tl .recs li:last-child { margin-bottom: 0; }
.tl .recs details.exported { margin: 0; }
.tl .recs details.exported li, .pg-gaps .gap details.exported li { border-left: 0;
  padding-left: 0; overflow-wrap: anywhere; }
.tl .st { display: flex; flex-direction: column; align-items: flex-end; gap: var(--s1); }
/* the status: its drawing before its words, ink (At the stated time takes the support green,
   ui/theme.py). A difference is this page's finding, so it alone is a pill, in the signal. */
.tl .st .chip { gap: var(--s1); }
.tl .st .chip:not(.ok) { color: var(--ink); }
.tl .st .chip svg.i { order: -1; width: 16px; height: 16px; }
.tl .st .chip.flag { min-height: 26px; padding: 0 var(--s3) 0 var(--s2); color: var(--signal);
  background: var(--signal-wash); border: 1px solid var(--signal-line);
  border-radius: var(--radius-pill); }
.tl .st .chip:not(.flag, .ok) svg.i { color: var(--muted); stroke-dasharray: 3.2 3.4; }
.tl .notes { grid-column: 1 / -1; list-style: none; margin: 0; padding: 0;
  font-size: var(--t1); line-height: var(--l1); color: var(--muted); }
.tl .notes li { max-width: none; }
/* d-ok: the code compared the record's time and found it inside the stated time, or within
   the examiner's own tolerance of it (core/report/timeline.py); the words say how far off.
   It is green only in a row whose status is Matches (chip.ok), where every such record is one
   the sentence names. In any other row it stays ink: under "No record tied" the same words sit
   on records around the stated time that nothing ties to the sentence. */
.d-ok { color: var(--ink); }
.tl > li:has(.chip.ok) .d-ok { color: var(--support); }
.d-flag { color: var(--signal); font-weight: 600; }

@media (max-width: 760px) {
  .tl > li { grid-template-columns: minmax(0, 1fr); }
  .tl-head { position: absolute; width: 1px; height: 1px; overflow: hidden;
    clip-path: inset(50%); white-space: nowrap; }
  .tl .recs::before { content: "Phone records"; display: block; color: var(--muted);
    font-size: var(--t1); line-height: var(--l1); }
  .tl .st { order: -1; flex-direction: row; align-items: baseline; gap: var(--s2); }
}
@media (max-width: 600px) {
  .tl > li, .strips, .pg-gaps .gap { padding: var(--s4); }
}
"""

"""Timeline (/timeline) and Gaps (/gaps).

This page's own CSS, scoped to its markup (see ui/css/__init__.py). Both pages draw the screen's
own rows (ui/timeline_rows.py) in the report's class names, and the day strip is the report's
fragment (core/report/timeline.py); the report keeps its look, and only the screen is styled
here, under .pg-timeline and .pg-gaps. App pages do not load the report's stylesheet, so every
rule these rows need on screen is in this module or in ui/theme.py.

Timeline: the stated times read as one ledger, a single card whose rows are split by hairlines,
each row the document's words, the phone records on a quiet rail, and one status.
Gaps: per phone, the day strip in a card, then each quiet stretch as a card of its own.
"""

CSS = """
/* Timeline and Gaps. The page head is the lede, then the explanation and the settings folded
   side by side. */
.pg-gaps > .caveat { margin: 0 0 var(--s1); font-weight: 600; }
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
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius-l);
  box-shadow: var(--shadow-1); }
.tl-folds > details > summary { color: var(--muted); }
.tl-folds > details > summary:hover, .tl-folds > details[open] > summary { color: var(--ink); }
.tl-folds > details.more > p { margin: 0 0 var(--s1); color: var(--muted); }
.tl-folds form.settings { max-width: 720px; }
.pg-timeline h2 .n, .pg-gaps h2 .n { display: inline-grid; place-items: center; min-width: 22px;
  height: 22px; margin-left: var(--s1); padding: 0 var(--s2); border-radius: var(--radius-pill);
  background: var(--sunk); font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted);
  font-variant-numeric: tabular-nums; vertical-align: 2px; }
.pg-timeline > .tl-summary { font-size: var(--t3); line-height: var(--l3); }

/* Timeline: one card, a row per stated time: what the document says, what the phones hold,
   and the result at the right */
.tl { list-style: none; margin: 0; padding: 0; background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius-l); box-shadow: var(--shadow-1);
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
/* the status: a pill, its drawing before its words. A row that differs wears the signal; the
   rest are ink on white (Matches takes the support green, ui/theme.py) */
.tl .st .chip { min-height: 26px; padding: 0 var(--s3) 0 var(--s2); gap: var(--s1);
  border-radius: var(--radius-pill); color: var(--ink); }
.tl .st .chip svg.i { order: -1; width: 16px; height: 16px; }
.tl .st .chip.flag { color: var(--signal); }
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

/* Gaps: per phone, the day strip in a card, then its quiet stretches, a card each */
.strips { margin: 0 0 var(--s4); padding: var(--s4) var(--s5); overflow-x: auto;
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius-l);
  box-shadow: var(--shadow-1); }
.strips > div:first-child { margin: 0 0 var(--s2); font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }
/* The phone's name is the heading just above; screen readers still hear it here. */
.pg-gaps .strips > div:first-child > strong { position: absolute; width: 1px; height: 1px;
  overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.strip { display: grid; grid-template-columns: 112px minmax(0, 1fr) 72px; gap: var(--s3);
  align-items: end; margin: var(--s1) 0; min-width: 520px; font-size: var(--t1);
  line-height: var(--l1); }
.bars { display: flex; align-items: flex-end; gap: 0; height: 40px; }
.bars span { flex: 1; min-height: 0; background: var(--muted);
  border-left: 1px solid var(--surface); }
.bars span.z { background: transparent; }
.bars span.g { background: var(--sunk); }
.axis { display: flex; justify-content: space-between; font-size: var(--t1);
  line-height: var(--l1); color: var(--muted); }
.pg-gaps .gap { margin: 0 0 var(--s3); padding: var(--s4) var(--s5); background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius-l); box-shadow: var(--shadow-1); }
.pg-gaps .gap .stmt { margin: 0; font: 600 var(--t3)/var(--l3) var(--sans); max-width: 84ch; }
.pg-gaps .gap .span { margin: 0 0 var(--s3); color: var(--muted);
  font-variant-numeric: tabular-nums; }
/* the limits a card keeps in view (what was searched and its coverage, records with no usable
   time): a quiet band across the card */
.pg-gaps .gap dl.searched { padding: var(--s3) var(--s4); background: var(--well);
  border-radius: var(--radius); }
.pg-gaps .gap dl.searched dt { font-weight: 500; }
.pg-gaps h2 { margin-top: var(--s7); }
.pg-gaps > .caveat { font-size: var(--t3); line-height: var(--l3); }
.pg-gaps .gap details.exported { margin: var(--s2) 0 0; }
.pg-gaps .gap details.exported ul { list-style: none; margin: 0; padding: 0;
  font-size: var(--t1); line-height: var(--l1); }
/* a card's Read more: the rest of the card, and the exported values under a plain head, in
   the small type they have in their own fold on a card in the threads fold */
.pg-gaps .gap details.readmore { margin: var(--s2) 0 0; }
.pg-gaps .gap details.readmore > dl { margin: 0 0 var(--s2); }
.pg-gaps .gap details.readmore > p { font-size: var(--t1); line-height: var(--l1); }
.pg-gaps .gap ul.exported { list-style: none; margin: 0; padding: 0; font-size: var(--t1);
  line-height: var(--l1); overflow-wrap: anywhere; }
.pg-gaps .gap dl { display: grid; grid-template-columns: 104px minmax(0, 1fr);
  gap: var(--s1) var(--s5); margin: 0; }
.pg-gaps .gap dt { color: var(--muted); }
.pg-gaps .gap dd { margin: 0; max-width: 84ch; overflow-wrap: anywhere; }
.pg-gaps .gap dd ul { margin: var(--s1) 0 0; padding-left: var(--s4); font-size: var(--t1);
  line-height: var(--l1); color: var(--muted); }
.pg-gaps .gap dd li { margin: 0; }
.pg-gaps > details { margin: var(--s2) 0; }
.pg-gaps > details > summary { color: var(--muted); }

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
  .strip { grid-template-columns: 72px minmax(0, 1fr) 60px; gap: var(--s2); min-width: 0; }
  .pg-gaps .gap dl { grid-template-columns: minmax(0, 1fr); gap: 0; }
  .pg-gaps .gap dl.searched { padding: var(--s3); }
  .pg-gaps .gap dd { margin-bottom: var(--s2); }
}
"""

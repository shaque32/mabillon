"""Exhibits (/exhibits): the list and the form that adds one, under .pg-exhibits with the prefix
exb-. Then the rules of one exhibit (/exhibit), one of its messages (/exhibit/match) and the
request letter.

Every value comes from the tokens in ui/theme.py; the shared parts are in ui/css/parts.py. The
exhibit and match pages show fragments of the report (core/report/restore.py); the app styles them
here, and the exported report keeps its own look.
"""

CSS = """
/* fragments of the report shown in the app: a highlighted span, a quoted piece, a pasted text */
.piece { font: 400 var(--t1)/var(--l1) var(--mono); background: var(--sunk);
  padding: 0 var(--s1); border-radius: var(--radius-s); white-space: pre-wrap; }
.nf { font-weight: 600; }
pre.letter, pre.exhibit-text { white-space: pre-wrap; overflow-wrap: anywhere;
  font: 400 var(--t1)/var(--l1) var(--mono); margin: var(--s3) 0 0; padding: var(--s4);
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); }

/* the group's shared bits: the quiet link back (ui/theme.py) again under a long conversation,
   so its end is not a dead end */
.pg-match p.back.end, .pg-context p.back.end { margin: var(--s5) 0 0; }

/* ---- Exhibits: the list at the left, the form that adds one at the right */
/* an exhibit in the list: its name, what was found, why to open it, where it is cited. Its one
   link spans the row */
.pg-exhibits .exb-row { position: relative; margin: 0; max-width: none;
  padding: var(--s4) var(--s5); border-top: 1px solid var(--line); }
.pg-exhibits .exb-row:first-child { padding-top: var(--s5); border-top: 0;
  border-radius: var(--radius) var(--radius) 0 0; }
.pg-exhibits .exb-row:last-child { padding-bottom: var(--s5);
  border-radius: 0 0 var(--radius) var(--radius); }
.pg-exhibits .exb-row:only-child { border-radius: var(--radius); }
.pg-exhibits .exb-row:hover { background: var(--paper); }
.pg-exhibits .exb-row h2 { margin: 0 0 var(--s1); overflow-wrap: anywhere; }
.pg-exhibits .exb-row p { margin: 0 0 var(--s1); max-width: none; overflow-wrap: anywhere; }
.pg-exhibits .exb-row p:last-child { margin: 0; }
.pg-exhibits .exb-by { font-size: var(--t1); line-height: var(--l1); color: var(--muted); }
.pg-exhibits .exb-row .k-go::after { content: ""; position: absolute; inset: 0;
  border-radius: var(--radius); }
.pg-exhibits .exb-row .k-go:focus-visible { outline: 0; }
.pg-exhibits .exb-row .k-go:focus-visible::after { outline: 2px solid var(--accent);
  outline-offset: -2px; }
/* what the words mean */
.pg-exhibits .exb-key { display: grid; grid-template-columns: max-content minmax(0, 1fr);
  gap: var(--s2) var(--s4); margin: var(--s4) 0 0; font-size: var(--t1); line-height: var(--l1); }
.pg-exhibits .exb-key dt { font-weight: 600; }
.pg-exhibits .exb-key dd { margin: 0; max-width: none; }
/* with no exhibit yet: how to type one, and what comes back */
.pg-exhibits .exb-left > h2 { margin: var(--s6) 0 var(--s2);
  font: 600 var(--t2)/var(--l2) var(--sans); }
.pg-exhibits .exb-left > h2:first-child { margin-top: 0; }
.pg-exhibits .exb-small { margin: var(--s3) 0 0; max-width: none; font-size: var(--t1);
  line-height: var(--l1); color: var(--muted); }
/* the example: what an exhibit shows, and what of it goes in the box */
.pg-exhibits .exb-eg { display: grid; grid-template-columns: minmax(0, 1fr) 16px minmax(0, 1fr);
  gap: var(--s1) var(--s3); align-items: center; }
.pg-exhibits .exb-eg > small:last-of-type { grid-column: 3; }
.pg-exhibits .exb-eg > div { align-self: stretch; padding: var(--s3) var(--s4);
  border-radius: var(--radius); }
.pg-exhibits .exb-eg p { margin: 0; max-width: none; }
.pg-exhibits .exb-eg p + .exb-by { margin-top: var(--s2); }
.pg-exhibits .exb-shows { background: var(--sunk); }
.pg-exhibits .exb-types { background: var(--surface); border: 1px solid var(--line-strong); }
.pg-exhibits .exb-eg > svg.i { color: var(--muted); }
/* the form. Beside a long list it stays in view: its box stops growing where the buttons under it
   would leave the window, and in a low window the form scrolls by itself */
.pg-exhibits .exb-form { margin: 0; }
.pg-exhibits .exb-form > h2 { margin: 0 0 var(--s4); }
.pg-exhibits .exb-who > .nameform { margin: 0; }
.pg-exhibits .exb-all { max-width: none; }
.pg-exhibits .exb-form textarea { min-height: 96px; max-height: 60vh; field-sizing: content; }
.pg-exhibits .exb-form .select { display: grid; }
.pg-exhibits .exb-rule { color: var(--ink); }
.pg-exhibits .exb-ex { margin: 0 0 var(--s1); }
.pg-exhibits .exb-ex > summary { font-size: var(--t1); line-height: var(--l1); }
.pg-exhibits .exb-ex[open] { margin-bottom: var(--s3); }
.pg-exhibits .exb-ex .exb-small { margin-top: var(--s2); }
.pg-exhibits .exb-split { display: flex; flex-wrap: wrap; gap: var(--s1) var(--s5);
  margin: calc(-1 * var(--s2)) 0 var(--s4); }
.pg-exhibits .exb-press { margin-top: var(--s5); }
.pg-exhibits .exb-note { margin: var(--s1) 0 calc(-1 * var(--s2)); }
.pg-exhibits .exb-note .exb-press { margin-top: var(--s3); }
@media (min-width: 1101px) {
  .pg-exhibits .exb-jump { display: none; }
  /* a form that comes first, in the page and on a phone, stands at the right here too */
  .pg-exhibits .exb-new > .exb-form { grid-column: 2; grid-row: 1; }
  .pg-exhibits .exb-new > .exb-left { grid-column: 1; grid-row: 1; }
  .pg-exhibits .exb-form.stay { max-height: calc(100vh - var(--top) - var(--s6));
    overflow-y: auto; }
  .pg-exhibits .exb-form.stay textarea { max-height: calc(100vh - 568px); }
  .pg-exhibits .exb-form.stay:has(.exb-ex[open]) textarea { max-height: calc(100vh - 762px); }
}
@media (max-width: 600px) {
  .pg-exhibits .exb-press button:not(.vh) { flex: 1 0 100%; min-height: 44px; }
  .pg-exhibits .exb-row, .pg-exhibits .exb-row:first-child,
  .pg-exhibits .exb-row:last-child { padding: var(--s4); }
}

/* One exhibit: the name is the page heading; each quoted message is a ruled section, and each
   place it was found a card */
.pg-exhibit h1 { margin-bottom: var(--s1); }
.pg-exhibit .exhibit > h3 { display: none; }
.pg-exhibit .exhibit > p.muted { max-width: none; font-size: var(--t1);
  line-height: var(--l1); }
.pg-exhibit .exhibit > p:nth-of-type(2) { font-weight: 600; margin: var(--s3) 0 0; }
.pg-exhibit .exhibit > h4 { margin: var(--s6) 0 var(--s2); padding-top: var(--s5);
  border-top: 1px solid var(--line); font-size: var(--t3); line-height: var(--l3); }
.pg-exhibit .exhibit > blockquote { margin: 0 0 var(--s3); }
.pg-exhibit .item { padding: var(--s3) var(--s4); margin: var(--s2) 0; }
.pg-exhibit .item > p:first-child { max-width: none; margin: 0 0 var(--s2);
  font-size: var(--t1); line-height: var(--l1); color: var(--muted); }
.pg-exhibit .item > p:first-child .mono { overflow-wrap: anywhere; }
.pg-exhibit .item blockquote { margin: 0 0 var(--s2); }
.pg-exhibit .item ul { margin: 0; color: var(--muted); }
.pg-exhibit details.pasted { margin: var(--s6) 0 0; padding-top: var(--s5);
  border-top: 1px solid var(--line); }
.pg-exhibit .actions { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s3) var(--s6); margin: var(--s5) 0 0; }
.pg-exhibit form.act { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s1) var(--s3); font-size: var(--t1); line-height: var(--l1); color: var(--muted); }
.pg-exhibit .actions { padding-top: var(--s5); border-top: 1px solid var(--line); }
.pg-exhibit, main:has(> .pg-exhibit) > .banner { max-width: 880px; }
.pg-exhibit pre.exhibit-text { margin: var(--s2) 0 0; }

/* A match in context: what the exhibit prints, how it matched, then the conversation */
.pg-match p.prints { margin: var(--s4) 0 var(--s1); }
.pg-match > blockquote { margin: 0 0 var(--s3); }
.pg-match ul.notes { margin: 0 0 var(--s3); color: var(--muted); }
.pg-match p.tiers, .pg-context p.tiers { margin: 0 0 var(--s5); font-size: var(--t1);
  line-height: var(--l1); }
.pg-match > p:not([class]) { color: var(--muted); }

/* The request letter: one sheet at a letter's measure, the download beside the heading */
.pg-letter .letter-head { display: flex; flex-wrap: wrap; align-items: flex-end;
  justify-content: space-between; gap: var(--s3) var(--s6); max-width: 840px; }
.pg-letter .letter-head > div { flex: 1 1 420px; }
.pg-letter .letter-head p { margin: 0; }
.pg-letter a.button { flex: none; }
main:has(> .pg-letter) > .banner { max-width: 840px; }
.pg-letter pre.letter { max-width: 840px; margin: var(--s5) 0 0; padding: var(--s6);
  color: var(--ink); }
@media (max-width: 600px) {
  .pg-letter pre.letter { padding: var(--s4); }
}

/* The conversation table (core/report/restore.py context_table), wherever a page shows it:
   the exhibit match, a message in context and the Selection folds. Columns: UTC, phone's local
   time, as printed, sender, direction, message, tier, source. A time never breaks between its
   date and its hour; words break only at spaces; the columns the expert reads second (as
   printed, direction, tier, source) are small and muted. The row asked about is filled. */
table.ctx td { overflow-wrap: break-word; word-break: normal; }
table.ctx td.t { white-space: nowrap; font-variant-numeric: tabular-nums; }
table.ctx td:nth-child(3), table.ctx td:nth-child(5), table.ctx td:nth-child(7),
table.ctx td.mono { color: var(--muted); font-size: var(--t1); line-height: var(--l1); }
table.ctx td:nth-child(5), table.ctx td:nth-child(7) { white-space: nowrap; }
table.ctx td:nth-child(6) { min-width: 26ch; }
table.ctx td.mono { word-break: normal; overflow-wrap: break-word; }
table.ctx tr.target td { font-weight: 400; }
table.ctx tr.target td:nth-child(6) { font-weight: 600; }
/* a forwarded copy's label, under the message it belongs to */
table.ctx strong.warn { display: inline-block; margin-top: var(--s1); font-size: var(--t1);
  line-height: var(--l1); }
details.related { margin: var(--s5) 0 var(--s2); }

/* A conversation on a phone (the match page and a message in its conversation): a five-column
   table scrolled sideways hid the message itself, so each row stacks instead: the date when it
   changes, then the time, the sender and the row in the file on one line, the message under
   them across the width. The header row stays for screen readers. */
@media (max-width: 600px) {
  .pg-match table.recs, .pg-context table.recs,
  .pg-match table.recs tbody, .pg-context table.recs tbody { display: block; overflow: visible; }
  .pg-match table.recs thead, .pg-context table.recs thead { position: absolute; width: 1px;
    height: 1px; overflow: hidden; clip-path: inset(50%); }
  .pg-match table.recs tr, .pg-context table.recs tr { display: grid; gap: 0 var(--s3);
    grid-template-columns: auto minmax(0, 1fr) auto;
    grid-template-areas: "d d d" "t from src" "what what what" "tier tier tier";
    padding: var(--s3) var(--s4); border-bottom: 1px solid var(--line); }
  .pg-match table.recs tr:last-child, .pg-context table.recs tr:last-child { border-bottom: 0; }
  .pg-match table.recs td, .pg-context table.recs td { display: block; padding: 0; border: 0;
    border-radius: 0; min-width: 0; }
  .pg-match table.recs tr.target td, .pg-context table.recs tr.target td {
    background: transparent; }
  .pg-match table.recs td.d, .pg-context table.recs td.d { grid-area: d; }
  .pg-match table.recs td.d:empty, .pg-context table.recs td.d:empty { display: none; }
  .pg-match table.recs td.t, .pg-context table.recs td.t { grid-area: t; }
  .pg-match table.recs td.from, .pg-context table.recs td.from { grid-area: from; }
  .pg-match table.recs td.src, .pg-context table.recs td.src { grid-area: src; }
  .pg-match table.recs td.what, .pg-context table.recs td.what { grid-area: what; }
  .pg-match table.recs td.tier, .pg-context table.recs td.tier { grid-area: tier; }
  .pg-match table.recs tr.target, .pg-context table.recs tr.target { background: var(--sunk); }
  .pg-match table.recs tr.target td, .pg-context table.recs tr.target td { animation: none; }
}
"""

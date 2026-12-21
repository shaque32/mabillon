"""Exhibits (/exhibits, /exhibit, /exhibit/match, /request-letter).

This page's own CSS, scoped to its markup (see ui/css/__init__.py). Every value comes from the
tokens in ui/theme.py. The exhibit and match pages show fragments of the report
(core/report/restore.py); the app styles them here, and the exported report keeps its own look.
"""

CSS = """
/* fragments of the report shown in the app: a highlighted span, a quoted piece, a pasted text */
.piece { font: 400 var(--t1)/var(--l1) var(--mono); background: var(--sunk);
  padding: 0 var(--s1); border-radius: var(--radius-s); white-space: pre-wrap; }
.nf { font-weight: 600; }
pre.letter, pre.exhibit-text { white-space: pre-wrap; overflow-wrap: anywhere;
  font: 400 var(--t1)/var(--l1) var(--mono); margin: var(--s3) 0 0; padding: var(--s4);
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius-l);
  box-shadow: var(--shadow-1); }

/* the group's shared bits: the quiet link back (ui/theme.py) again under a long conversation,
   so its end is not a dead end */
.pg-match p.back.end, .pg-context p.back.end { margin: var(--s5) 0 0; }

/* Exhibits: the list, then one form with one main action */
.pg-exhibits table.exhibits td.n { white-space: nowrap; }
.pg-exhibits table.exhibits td.meta { color: var(--muted); font-size: var(--t1);
  line-height: var(--l1); }
.pg-exhibits table.exhibits td:first-child { font-weight: 600; }
.pg-exhibits table.exhibits, .pg-exhibits p.warn { max-width: 760px; }
.pg-exhibits form.box { max-width: 760px; }
.pg-exhibits form.box > p { max-width: none; }
.pg-exhibits form.box .fields { display: grid; gap: 0 var(--s4);
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.5fr); }
.pg-exhibits form.box .fields label { display: grid; margin: 0 0 var(--s3); }
.pg-exhibits form.box .fields input, .pg-exhibits form.box .fields .select { width: 100%;
  min-width: 0; }
.pg-exhibits form.box .hint { font-weight: 400; color: var(--muted); }
.pg-exhibits fieldset.msgsplit label { display: flex; margin: 0 0 var(--s1); }
.pg-exhibits form.box fieldset.msgsplit .muted { font-size: var(--t1); line-height: var(--l1); }
@media (max-width: 640px) {
  .pg-exhibits form.box .fields { grid-template-columns: minmax(0, 1fr); }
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
  .pg-exhibits table.exhibits, .pg-exhibits table.exhibits tbody { display: block;
    overflow: visible; }
  .pg-exhibits table.exhibits thead { position: absolute; width: 1px; height: 1px;
    overflow: hidden; clip-path: inset(50%); }
  .pg-exhibits table.exhibits tbody tr { display: grid; gap: var(--s1) var(--s4);
    grid-template-columns: minmax(0, 1fr) auto; padding: var(--s3) var(--s4);
    border-bottom: 1px solid var(--line); }
  .pg-exhibits table.exhibits tbody tr:last-child { border-bottom: 0; }
  .pg-exhibits table.exhibits tbody td { display: block; padding: 0; border: 0; }
  .pg-exhibits table.exhibits tbody td.meta { grid-column: 1 / -1; }
  .pg-exhibits form.box .fields { grid-template-columns: minmax(0, 1fr); }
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

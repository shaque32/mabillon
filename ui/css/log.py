"""Audit log (/log).

This page's own CSS, scoped to its markup (see ui/css/__init__.py). A long technical table made
scannable: the chain status as one line with a dot, the filters as a row of segmented links,
then the entries with the sequence number, time and action on one line each and the payload
folded to a short monospace preview, and last the flags tool as one quiet panel. On a phone
each entry stacks into a few short lines instead of squeezing five columns.
"""

CSS = """
/* The audit log: the chain's state as one card (a pill for the state, then the counts and the
   last hash), the entries as a ruled table, then the flags tool. */
.pg-log .chaincard { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s2) var(--s4); max-width: 880px; margin: var(--s4) 0 0; padding: var(--s3) var(--s4);
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius-l);
  box-shadow: var(--shadow-1); }
.pg-log p.chain.ok { flex: none; display: inline-flex; align-items: center; gap: var(--s1);
  min-height: 26px; margin: 0; padding: 0 var(--s3) 0 var(--s2);
  border: 1px solid var(--line-strong); border-radius: var(--radius-pill);
  font: 600 var(--t1)/var(--l1) var(--sans); }
.pg-log .chaincard .flash.chain { flex-basis: 100%; margin: 0; }
.pg-log p.chainmeta { flex: 1 1 320px; min-width: 0; margin: 0; max-width: none;
  font-size: var(--t1); line-height: var(--l1); color: var(--muted); }
/* The flags tool, under the entries: count and how to flag, then the download on one line
   with its note */
.pg-log .logflags { max-width: 880px; margin-top: var(--s7); }
.pg-log .logflags h2 { margin-top: 0; }
.pg-log form.flagform { margin: 0; padding: var(--s4); background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius-l); box-shadow: var(--shadow-1); }
.pg-log .logflags > p { margin: 0 0 var(--s3); color: var(--muted); }
.pg-log .logflags > p strong { color: var(--ink); }
.pg-log .logflags > p.short { margin-bottom: var(--s1); }
.pg-log form.flagform { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s2); }
.pg-log form.flagform input[type=text] { width: 260px; min-width: 0; }
.pg-log form.flagform p.muted { flex-basis: 100%; margin: 0; font-size: var(--t1);
  line-height: var(--l1); }

/* Filters: each a segmented control. The choices sit in one quiet track; the current one is
   the white tab, bold and not a link. */
.pg-log .logbar { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s2) var(--s5); margin: 0 0 var(--s3); }
.pg-log .seg { display: inline-flex; align-items: center; gap: var(--s1); padding: var(--s1);
  background: var(--sunk); border-radius: var(--radius);
  font: 500 var(--t1)/var(--l1) var(--sans); }
.pg-log .seg .seglabel { padding: 0 var(--s2); color: var(--muted); }
.pg-log .seg .on, .pg-log .seg a { display: inline-flex; align-items: center; min-height: 28px;
  padding: 0 var(--s3); border-radius: var(--radius-s); }
.pg-log .seg a { color: var(--muted); text-decoration: none; }
.pg-log .seg a:hover { color: var(--ink); background: var(--well); }
.pg-log .seg .on { background: var(--surface); box-shadow: var(--shadow-1); font-weight: 600; }
.pg-log .logbar > .muted { font-size: var(--t1); line-height: var(--l1); }
/* Entries: number and time never wrap; what happened reads as a sentence; the stored entry
   (action id, full time, payload) is the only monospace, and it is folded */
.pg-log .logtable th:first-child, .pg-log .logtable td:first-child { width: 1%;
  text-align: right; white-space: nowrap; color: var(--muted); }
.pg-log .logtable td.when { width: 1%; white-space: nowrap; }
.pg-log .logtable td:nth-child(3) { width: 22%; }
.pg-log .logtable .kind { color: var(--muted); }
.pg-log .logtable .mono.short { overflow-wrap: anywhere; color: var(--muted); }
.pg-log .logtable td.payload { width: 20%; }
.pg-log .logtable td.payload details { margin: 0; }
.pg-log .logtable td.payload details[open] { min-width: 28ch; }
.pg-log .logtable td.payload summary { font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }
.pg-log .logtable td.payload details .mono { display: block; margin: var(--s1) 0;
  padding: 0 0 0 var(--s3); border-left: 2px solid var(--line-strong); }

@media (max-width: 600px) {
  .pg-log p.chainmeta { flex-basis: 100%; overflow-wrap: anywhere; }
  .pg-log form.flagform input[type=text] { width: 100%; }
  .pg-log table.logtable { display: block; overflow: visible; }
  .pg-log .logtable thead { position: absolute; width: 1px; height: 1px; overflow: hidden;
    clip-path: inset(50%); white-space: nowrap; }
  .pg-log .logtable tbody { display: block; }
  .pg-log .logtable tr { display: grid; grid-template-columns: auto minmax(0, 1fr);
    column-gap: var(--s3); padding: var(--s3) var(--s4);
    border-bottom: 1px solid var(--line); }
  .pg-log .logtable tr:last-child { border-bottom: 0; }
  .pg-log .logtable td, .pg-log .logtable td:nth-child(n) { display: block; width: auto;
    padding: 0; border: 0; text-align: left; }
  .pg-log .logtable td:nth-child(1) { grid-area: 1 / 1; }
  .pg-log .logtable td.when { grid-area: 1 / 2; }
  .pg-log .logtable td:nth-child(4) { grid-area: 2 / 1 / 3 / 3; }
  .pg-log .logtable td:nth-child(3) { grid-area: 3 / 1 / 4 / 3; color: var(--muted); }
  .pg-log .logtable td.payload { grid-area: 4 / 1 / 5 / 3; margin-top: var(--s1); }
}
"""

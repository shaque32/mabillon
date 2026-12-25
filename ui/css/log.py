"""Audit log (/log).

This page's own CSS, scoped to its markup (see ui/css/__init__.py). One card: a band for each
day that stays under the top bar, a row for each step (when, who, what, the numbers of its
entries), and inside a row a line for each entry. An entry as it is stored is a list of names
and values that takes the row's whole width. On a phone each row is one column.
"""

CSS = """
/* How the log stands, in words behind its mark (ink: this green is for what is supported), what
   was found, and in one fold what the check covers. A log that fails is the red notice */
.pg-log .lg-ok { display: flex; align-items: center; gap: var(--s2); }
.pg-log .lg-proof { max-width: none; margin: var(--s1) 0 0; color: var(--muted); }
.pg-log .lg-broken { max-width: none; margin: var(--s4) 0 0; }
.pg-log .lg-broken p { max-width: none; margin: 0 0 var(--s2); }
.pg-log .lg-broken p:last-child { margin: 0; }
.pg-log .lg-more { margin: var(--s2) 0 0; }
.pg-log .lg-more > summary { font: 500 var(--t1)/var(--l1) var(--sans); }
.pg-log .lg-help { max-width: 760px; margin: var(--s2) 0 0; padding: var(--s4) var(--s5);
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); }
.pg-log .lg-help p, .pg-log .lg-help li { max-width: none; }
.pg-log .lg-help > :last-child { margin-bottom: 0; }
.pg-log .lg-help .k-ticks { margin: 0 0 var(--s3); }

.pg-log .lg-lead { max-width: none; margin: 0 0 var(--s3); color: var(--muted); }
.pg-log .lg-found { margin: calc(-1 * var(--s2)) 0 0; }
.pg-log .lg-found h2 span, .pg-log .lg-none h2 { min-width: 0; overflow-wrap: anywhere; }

/* The list. The band stays under the top bar while its day is read: it sticks a step lower and
   is drawn that step higher, since an edge takes a step of the scale (ui/theme.py) */
.pg-log .lg-card { background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--radius); }
.pg-log .lg-band { position: sticky; top: calc(var(--top) + var(--s1)); z-index: 2;
  display: flex; flex-wrap: wrap; justify-content: space-between; gap: 0 var(--s4);
  margin: var(--s1) 0 calc(-1 * var(--s1)); padding: var(--s2) var(--s4);
  background: var(--well); border-bottom: 1px solid var(--line);
  translate: 0 calc(-1 * var(--s1)); }
.pg-log .lg-band:first-child { border-radius: var(--radius) var(--radius) 0 0; }
.pg-log .lg-band:not(:first-child) { border-top: 1px solid var(--line); }
.pg-log .lg-day { margin: 0; font: 600 var(--t1)/var(--l1) var(--sans); }
.pg-log .lg-zone { max-width: none; margin: 0; font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }
.pg-log .lg-list, .pg-log .lg-in { margin: 0; padding: 0; list-style: none; }
.pg-log .lg-row, .pg-log .lg-sub { position: relative; display: grid;
  grid-template-columns: 168px 200px minmax(0, 1fr) 136px; gap: 0 var(--s4);
  align-items: baseline; max-width: none; margin: 0; }
.pg-log .lg-row { padding: var(--s3) var(--s4); border-top: 1px solid var(--line); }
.pg-log .lg-row:first-child { border-top: 0; }
.pg-log .lg-list:last-child > .lg-row:last-child {
  border-radius: 0 0 var(--radius) var(--radius); }
.pg-log .lg-row p { max-width: none; margin: 0; }
.pg-log .lg-row:has(> details[open]) { background: var(--paper); }
.pg-log .lg-t, .pg-log .lg-w { font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.pg-log .lg-t small, .pg-log .lg-w small { display: block; }
.pg-log .lg-w { font-weight: 500; }
.pg-log .lg-w.tool { font-weight: 400; color: var(--muted); }
.pg-log .lg-w small { font-weight: 400; }
.pg-log .lg-x { min-width: 0; overflow-wrap: anywhere; }
.pg-log .lg-row > .lg-x { grid-column: 3 / 5; }
.pg-log .lg-x > .lg-why { font-size: var(--t1); line-height: var(--l1); color: var(--muted); }
.pg-log .lg-row .lg-x > .k-limit { margin: 0; }
/* what a step left out, a line each */
.pg-log .lg-notes { margin: var(--s1) 0 0; padding: 0; list-style: none; font-size: var(--t1);
  line-height: var(--l1); }
.pg-log .lg-notes li { max-width: none; margin: 0 0 var(--s1); }
.pg-log .lg-notes li:last-child { margin: 0; }
/* the control stands at the end of the first line; what it opens takes the row's whole width */
.pg-log .lg-row details { grid-column: 1 / -1; margin: 0; }
.pg-log .lg-row summary { position: absolute; top: 0; right: var(--s2); display: flex;
  align-items: center; gap: var(--s2); margin: 0; padding: var(--s3) var(--s2);
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); white-space: nowrap;
  translate: 0 2px; }
.pg-log .lg-row summary::before { order: 2; margin: 0; translate: 0 -2px; }
.pg-log .lg-row details[open] > summary::before { translate: 0 2px; }
.pg-log .lg-row summary:hover { color: var(--ink); }

/* inside a step: a line for each entry. Under its claim's name, the next line of the same claim
   takes no rule */
.pg-log .lg-in { margin: var(--s3) 0 0; }
.pg-log .lg-sub { padding: var(--s2) 0; border-top: 1px solid var(--line); font-size: var(--t1);
  line-height: var(--l1); }
.pg-log .lg-sub .lg-w { font-weight: 400; }
.pg-log .lg-sub.same { border-top-color: transparent; }
.pg-log .lg-cols { color: var(--muted); }
.pg-log .lg-sub summary { right: calc(-1 * var(--s2));
  padding: var(--s2) var(--s2) var(--s4); font: 400 var(--t1)/var(--l1) var(--sans);
  translate: none; }
.pg-log .lg-two .lg-sub { grid-template-columns: 168px minmax(0, 1fr) 136px; }

/* an entry as it is stored: names at the left, values in the typeface for data */
.pg-log .lg-raw { display: grid; grid-template-columns: 168px minmax(0, 1fr);
  gap: var(--s1) var(--s4); margin: var(--s3) 0 var(--s1); padding: var(--s3) 0 0;
  border-top: 1px solid var(--line); font-size: var(--t1); line-height: var(--l1); }
.pg-log .lg-sub .lg-raw { margin-top: var(--s2); }
.pg-log .lg-raw dt { color: var(--muted); }
.pg-log .lg-raw dt small { display: block; padding-right: var(--s2); }
.pg-log .lg-raw dd { max-width: none; margin: 0; color: var(--ink); overflow-wrap: anywhere; }
.pg-log .lg-long { max-height: 288px; margin: 0 0 var(--s2); padding: var(--s2) var(--s3);
  overflow: auto; background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--radius); color: var(--ink); }

/* under the list: the older steps, how many are here, and what to do from here */
.pg-log .lg-older { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s2) var(--s4); margin: var(--s4) 0 0; }
.pg-log .lg-older p { max-width: none; margin: 0; color: var(--muted); }
.pg-log .lg-older a.button { margin: 0; }
.pg-log .lg-foot { margin: var(--s4) 0 0; }

/* what stands on the row's first line makes room for the control at its end: as much as the
   entry numbers it names need (mid, far: ui/log_rows.py) */
@media (min-width: 721px) {
  .pg-log .lg-row > .lg-x > p:first-child { max-width: calc(100% - 152px); }
  .pg-log .lg-row.mid > .lg-x > p:first-child { max-width: calc(100% - 184px); }
  .pg-log .lg-row.far > .lg-x > p:first-child { max-width: calc(100% - 224px); }
}
@media (max-width: 960px) {
  .pg-log .lg-row, .pg-log .lg-sub {
    grid-template-columns: 148px 140px minmax(0, 1fr) 132px; }
  .pg-log .lg-two .lg-sub { grid-template-columns: 148px minmax(0, 1fr) 132px; }
  .pg-log .lg-raw { grid-template-columns: 148px minmax(0, 1fr); }
}
@media (max-width: 720px) {
  .pg-log .lg-row, .pg-log .lg-sub, .pg-log .lg-two .lg-sub, .pg-log .lg-raw {
    grid-template-columns: minmax(0, 1fr); }
  .pg-log .lg-t > span { display: block; max-width: calc(100% - 148px); }
  .pg-log .lg-row.mid > .lg-t > span { max-width: calc(100% - 184px); }
  .pg-log .lg-row.far > .lg-t > span { max-width: calc(100% - 224px); }
  /* only the day stays under the bar; its zone scrolls away with the rows */
  .pg-log .lg-band { display: contents; }
  .pg-log .lg-day { position: sticky; top: calc(var(--top) + var(--s1)); z-index: 2;
    margin: var(--s1) 0 calc(-1 * var(--s1)); padding: var(--s2) var(--s4) var(--s1);
    background: var(--well); translate: 0 calc(-1 * var(--s1)); }
  .pg-log .lg-band:first-child .lg-day { border-radius: var(--radius) var(--radius) 0 0; }
  .pg-log .lg-band:not(:first-child) .lg-day { border-top: 1px solid var(--line); }
  .pg-log .lg-zone { padding: 0 var(--s4) var(--s2); background: var(--well);
    border-bottom: 1px solid var(--line); }
  .pg-log .lg-row > .lg-x { grid-column: 1; }
  .pg-log .lg-cols { display: none; }
  .pg-log .lg-row .lg-w { margin-top: var(--s1); }
  .pg-log .lg-row .lg-w small { display: inline; }
  .pg-log .lg-raw dd { margin: 0 0 var(--s2); }
  .pg-log .lg-long { margin: 0; }
}
@media (max-width: 600px) {
  .pg-log .lg-find { flex: 1 0 100%; display: flex; }
}
"""

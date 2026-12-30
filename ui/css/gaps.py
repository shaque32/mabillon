"""Gaps in the records (/gaps), a plain page (the pl- parts, ui/css/parts.py). Its own rules are
the rows that open to a gap, the chart and the one-line form, scoped to .pg-gaps.
"""

CSS = """
/* a file, a phone or an account can be one long word */
.pg-gaps, .pg-gaps :is(th, td) { overflow-wrap: anywhere; }

/* Gaps in the records: a card of plain rows. A row is one gap: what has no records, the days and
   how long. Its underlined name says that it opens */
.pg-gaps .gap-list { margin: var(--s5) 0 0; padding: 0 var(--s5); background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius); }
.pg-gaps .gap-list h2 { margin: 0; padding: var(--s4) 0 var(--s3);
  font: 400 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
.pg-gaps .gap-list .gap-row + h2 { padding-top: var(--s5); }
.pg-gaps .gap-row { margin: 0; border-top: 1px solid var(--line); }
.pg-gaps .gap-row:first-child { border-top: 0; }
.pg-gaps .gap-row > summary { display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(208px, max-content) 96px;
  gap: 0 var(--s4); width: auto; margin: 0; padding: var(--s3) 0; border-radius: 0; }
.pg-gaps .gap-years .gap-row > summary { grid-template-columns: minmax(0, 1fr) 304px 112px; }
.pg-gaps .gap-talks .gap-row > summary {
  grid-template-columns: minmax(0, 1fr) 224px 176px 96px; }
.pg-gaps .gap-talks.gap-years .gap-row > summary {
  grid-template-columns: minmax(0, 1fr) 224px 208px 112px; }
.pg-gaps .gap-row > summary::before { content: none; }
.pg-gaps .gap-row > summary:hover { background: none; }
.pg-gaps .gap-a { text-decoration: underline 1px var(--accent-line);
  text-underline-offset: 0.2em; }
.pg-gaps .gap-row > summary:hover .gap-a { color: var(--accent);
  text-decoration-color: var(--accent); }
.pg-gaps .gap-w, .pg-gaps .gap-l { color: var(--muted); }
.pg-gaps .gap-w { text-wrap: balance; }
.pg-gaps .gap-l { text-align: right; white-space: nowrap; }
/* an opened gap. A link to it opens the row and stops with the row's own line in view */
.pg-gaps .gap-row > .in { padding: 0 0 var(--s4);
  scroll-margin-top: calc(var(--top) + var(--s8)); }
.pg-gaps .gap-row > .in:target { outline: 0; }
.pg-gaps .gap-row .in > * + * { margin-top: var(--s3); }
.pg-gaps .gap-row .in > details { margin-bottom: 0; }
.pg-gaps .pl-talk .x { width: 104px; white-space: nowrap; }
.pg-gaps .pl-talk .t { width: 176px; }
/* the quiet folds: in a gap the words to ask with and the exact values, and under a long list the
   rest of its rows */
.pg-gaps :is(.gap-ask, .gap-src, .gap-more) > summary { margin: 0; padding: 0; border-radius: 0;
  color: var(--accent); text-decoration: underline 1px var(--accent-line);
  text-underline-offset: 0.2em; }
.pg-gaps .gap-src > summary { color: var(--muted); text-decoration-color: var(--line-strong); }
.pg-gaps :is(.gap-ask, .gap-src, .gap-more) > summary::before { content: none; }
.pg-gaps :is(.gap-ask, .gap-src, .gap-more) > summary:hover { background: none;
  text-decoration-color: currentColor; }
.pg-gaps :is(.gap-ask, .gap-src)[open] > summary { margin: 0 0 var(--s3); }
.pg-gaps .gap-words { padding: var(--s3) var(--s4); background: var(--well);
  border-radius: var(--radius); -webkit-user-select: all; user-select: all; }
.pg-gaps .gap-more { margin: 0; }
.pg-gaps .gap-more, .pg-gaps .gap-more .gap-row:first-child {
  border-top: 1px solid var(--line); }
.pg-gaps .gap-more > summary { padding: var(--s3) 0; }
/* the two records side by side, on the same left edge as the facts under them */
.pg-gaps .gap-recs { width: 100%; table-layout: fixed; }
.pg-gaps .gap-recs tr > :is(th, td) { padding: var(--s1) var(--s4) var(--s1) 0;
  vertical-align: top; }
.pg-gaps .gap-recs tr > :first-child { width: 144px; color: var(--muted); }
.pg-gaps .gap-recs th { color: var(--muted); white-space: normal; }
.pg-gaps .gap-src ul { margin: var(--s1) 0 0; padding: 0; list-style: none; }

/* the chart: a row for each app of each phone */
.pg-gaps .gap-ph { padding: var(--s4) 0 var(--s2); font-weight: 600; }
.pg-gaps .gap-r { display: grid; grid-template-columns: 104px minmax(0, 1fr); align-items: end;
  margin: 0 0 var(--s2); color: var(--muted); }
.pg-gaps .gap-r svg { display: block; width: 100%; }
.pg-gaps .gap-days { height: 36px; border-bottom: 1px solid var(--line-strong); }
.pg-gaps .gap-days path { fill: var(--muted); }
.pg-gaps .gap-days rect { fill: transparent; }
.pg-gaps .gap-days .gap-shade { fill: var(--accent-wash); }
.pg-gaps .gap-axis { height: 22px; overflow: visible; }
.pg-gaps .gap-axis text { font: 400 var(--t2)/var(--l2) var(--sans); fill: var(--muted); }

/* no phone file yet: the one thing to do */
.pg-gaps .gap-go { margin: var(--s5) 0 0; }

/* the one number, as a sentence with its field */
.pg-gaps .gap-set { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s2); }
.pg-gaps .gap-set label { margin: 0; font: 400 var(--t2)/var(--l2) var(--sans); }
.pg-gaps .gap-set input { width: 72px; min-width: 0; }

@media (max-width: 600px) {
  .pg-gaps .gap-list { padding: 0 var(--s4); }
  .pg-gaps .gap-row > summary, .pg-gaps .gap-years .gap-row > summary,
  .pg-gaps .gap-talks .gap-row > summary, .pg-gaps .gap-talks.gap-years .gap-row > summary {
    grid-template-columns: minmax(0, 1fr) auto; }
  .pg-gaps .gap-a, .pg-gaps .gap-talks .gap-a + .gap-w { grid-column: 1 / -1; }
  .pg-gaps .gap-row > .in {
    scroll-margin-top: calc(var(--top) + 4 * var(--l2) + var(--s5)); }
  .pg-gaps .pl-talk tr { grid-template-columns: auto minmax(0, 1fr); }
  .pg-gaps .pl-talk tr > .t { width: auto; }
  .pg-gaps .pl-talk tr > .x { grid-column: 1 / -1; width: auto; }
  .pg-gaps .gap-recs tr > :first-child { width: 88px; }
  .pg-gaps .gap-recs tr > :not(:last-child) { padding-right: var(--s3); }
  .pg-gaps .gap-r { grid-template-columns: minmax(0, 1fr); align-items: start; }
  .pg-gaps .gap-set input, .pg-gaps .gap-set button:not(.vh), .pg-gaps .gap-go a.button {
    min-height: 44px; }
  .pg-gaps .gap-go a.button { width: 100%; }
}
"""

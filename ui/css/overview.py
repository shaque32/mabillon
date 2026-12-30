"""Case overview (/): what to do next beside what the audit says so far, the nine steps, the other
checks and the record. The cards, steps, rows and folds are the shared parts (ui/css/parts.py);
this module holds only what no other page draws, scoped to .pg-overview.
"""

CSS = """
/* what to do next, beside what the audit says so far */
.pg-overview .ov-top { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--s5); margin: var(--s5) 0 0; }
.pg-overview .ov-top > .k-card { margin: 0; }
.pg-overview .ov-claim { margin: 0 0 var(--s4); }
.pg-overview .ov-then { margin: var(--s4) 0 0; font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }
.pg-overview .nameform { margin: 0; }
.pg-overview .ov-rh { display: flex; flex-wrap: wrap; align-items: baseline;
  justify-content: space-between; gap: 0 var(--s4); margin: 0 0 var(--s3); }
.pg-overview .ov-rh h2 { margin: 0; }
.pg-overview .ov-rh a { font: 500 var(--t1)/var(--l1) var(--sans); }

/* one verdict: its mark, its name, what it means, how many. The whole row opens that group */
.pg-overview .ov-tally { margin: 0; padding: 0; list-style: none; }
.pg-overview .ov-tally > li { position: relative; display: grid;
  grid-template-columns: 18px minmax(0, 1fr) auto; gap: 0 var(--s2); margin: 0; max-width: none;
  padding: var(--s3) 0; border-top: 1px solid var(--line); }
.pg-overview .ov-tally .m { color: var(--muted); }
.pg-overview .ov-tally .m svg.i { display: block; width: 18px; height: 18px; translate: 0 2px; }
.pg-overview .ov-tally .t-con .m { color: var(--signal); }
.pg-overview .ov-tally .t-sup .m { color: var(--ink); }
/* the Supported mark is green only for a row _support_mark says has earned it (ui/pages.py) */
.pg-overview .ov-tally .sup-earned.t-sup .m, .pg-overview .ov-tally .sup-confirmed.t-sup .m {
  color: var(--support); }
.pg-overview .ov-tally .m.open svg.i { stroke-dasharray: 3.2 3.4; }
.pg-overview .ov-tally b a { color: var(--ink); text-decoration: none; }
.pg-overview .ov-tally b a::after { content: ""; position: absolute; inset: 0;
  border-radius: var(--radius); }
.pg-overview .ov-tally > li:hover b a { text-decoration: underline 1px var(--muted);
  text-underline-offset: 0.2em; }
.pg-overview .ov-tally .n { font: 600 var(--t3)/var(--l3) var(--sans);
  font-variant-numeric: tabular-nums; }
.pg-overview .ov-tally small { display: block; }
/* the parts of a count the reader must not take for a result, each with its own mark */
.pg-overview .ov-tally .of { grid-column: 2 / -1; display: grid; gap: var(--s1);
  margin: var(--s2) 0 0; }
.pg-overview .ov-tally .of .c { display: flex; align-items: center;
  justify-content: space-between; gap: var(--s3); font: 500 var(--t1)/var(--l1) var(--sans);
  font-variant-numeric: tabular-nums; }
.pg-overview #withheld { margin: var(--s5) 0 0; }
.pg-overview #withheld ul { margin: var(--s1) 0 0; }

/* the other checks: rows on the same two edges as the steps above them */
.pg-overview .ov-more { grid-template-columns: calc(24px + 200px + var(--s3)) minmax(0, 1fr) 16px;
  gap: var(--s1) var(--s3); }
.pg-overview .ov-more b { font-weight: 600; }
.pg-overview .ov-more .f { color: var(--muted); }
/* a time in UTC stays on one line */
.pg-overview .ov-nb { white-space: nowrap; }
/* one file under the other, so a hash stays on one line and can be compared */
.pg-overview .ov-files { display: grid; gap: var(--s5); }
.pg-overview .ov-files h3 { margin: 0 0 var(--s2); }

@media (max-width: 960px) {
  .pg-overview .ov-top { grid-template-columns: minmax(0, 1fr); gap: var(--s4); }
}
@media (max-width: 600px) {
  .pg-overview .ov-more { grid-template-columns: minmax(0, 1fr); }
}
"""

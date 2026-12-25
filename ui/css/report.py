"""Report (/report): the page in front of the report. The report itself has its own style
(core/report/). The head, cards, marks, rows, folds and notices are the shared parts
(ui/css/parts.py); this module holds only what no other page draws, scoped to .pg-report.
"""

CSS = """
/* the out-of-date notice stands over the page, outside .pg-report */
main:has(> .pg-report) > .banner form { margin: var(--s1) 0 0; }

/* the last steps before the report, each with how it stands and the claims it is about */
.pg-report .rep-steps { margin: 0; padding: 0; list-style: none; background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius); }
.pg-report .rep-steps > li { display: grid; grid-template-columns: 24px minmax(0, 1fr);
  gap: 0 var(--s3); margin: 0; max-width: none; padding: var(--s4) var(--s5);
  border-top: 1px solid var(--line); }
.pg-report .rep-steps > li:first-child { border-top: 0; }
/* a step's title is level with its 24 px mark */
.pg-report .rep-steps h3 { display: grid; align-content: center; min-height: 24px; margin: 0;
  font: 600 var(--t2)/var(--l2) var(--sans); }
.pg-report .rep-steps p { margin: 0; color: var(--muted); }
.pg-report .rep-ink { font-weight: 600; color: var(--ink); }
.pg-report .rep-open { grid-column: 2; margin: var(--s2) 0 calc(-1 * var(--s2));
  border-top: 1px solid var(--line); }
.pg-report .rep-open small { display: block; margin-top: var(--s1); }
.pg-report .rep-open > p { max-width: none; padding: var(--s2) 0;
  border-top: 1px solid var(--line); }

/* saving, with its warning beside its button */
.pg-report .rep-save { margin: 0; }
.pg-report .rep-save h2 { display: flex; align-items: center; gap: var(--s3); }
.pg-report .rep-warn, .pg-report .rep-last { display: grid;
  grid-template-columns: 16px minmax(0, 1fr); gap: 0 var(--s2); margin: 0 0 var(--s4); }
.pg-report :is(.rep-warn, .rep-last) svg.i { translate: 0 3px; }
.pg-report :is(.rep-save, .rep-end .k-next) > a.button { margin: 0 0 var(--s4); }
.pg-report .rep-save > a.button { width: 100%; }
.pg-report .rep-fine { margin: 0 0 var(--s3); font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }
.pg-report .rep-end .rep-fine { margin-bottom: var(--s4); }
.pg-report .rep-fine:last-child { margin-bottom: 0; }
.pg-report .rep-fine :is(b, .mono) { color: var(--ink); }
/* nothing waits: saving is the step, and once saved the card is no longer the thing to do */
.pg-report .rep-end { margin-bottom: var(--s6); }
.pg-report .rep-kept { border-color: var(--line); }

/* what the report says, beside the limits it says it under */
.pg-report .rep-two { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 0 var(--s7); }
.pg-report :is(.rep-tally, .rep-limits) { margin: 0; padding: 0; list-style: none;
  border-top: 1px solid var(--line); }
.pg-report :is(.rep-tally, .rep-limits) li { margin: 0; max-width: none; padding: var(--s3) 0;
  border-bottom: 1px solid var(--line); }
.pg-report .rep-tally li { display: grid; grid-template-columns: 20px minmax(0, 1fr);
  gap: 0 var(--s3); align-items: center; }
.pg-report .rep-tally b { text-align: right; font-variant-numeric: tabular-nums; }
.pg-report .rep-tally .verdict { font: 500 var(--t2)/var(--l2) var(--sans); }
.pg-report .rep-tally small { grid-column: 2; }

/* before an audit: what can be read already, one row each, and the note on saving it */
.pg-report .rep-early { grid-template-columns: 184px minmax(0, 1fr) 16px; }
.pg-report .rep-early b { font-weight: 600; }
.pg-report .rep-now { grid-template-columns: 16px minmax(0, 1fr) auto; align-items: center;
  margin: var(--s5) 0 0; }
.pg-report .rep-now p:last-child { max-width: var(--measure); }
.pg-report .rep-now a.button { margin: 0; }
.pg-report .rep-name { margin: 0 0 var(--s5); }
.pg-report .nameform { margin: 0; }

@media (max-width: 960px) { .pg-report .rep-two { grid-template-columns: minmax(0, 1fr); } }
@media (max-width: 600px) {
  main:has(> .pg-report) > .banner button:not(.vh),
  .pg-report :is(.rep-save, .rep-now, .rep-steps, .nameform) :is(button:not(.vh), a.button) {
    min-height: 44px; }
  .pg-report .nameform .row { flex-wrap: wrap; }
  .pg-report .nameform .row input { flex: 1 0 100%; height: 44px; }
  .pg-report .rep-steps > li { padding: var(--s4); }
  .pg-report .rep-open { grid-column: 1 / -1; }
  .pg-report .rep-early { grid-template-columns: minmax(0, 1fr); }
  .pg-report .rep-now { grid-template-columns: 16px minmax(0, 1fr); }
  .pg-report .rep-now a.button { grid-column: 2; margin: var(--s2) 0 0; }
}
"""

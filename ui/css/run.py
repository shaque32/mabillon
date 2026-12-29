"""Audit progress (/run): the claims as one bar, what the audit does now, the two ways on from a
pause, where the claims stand, and the steps that follow. The head, cards, rows, notices and folds
are the shared parts (ui/css/parts.py); this module holds only what no other page draws, scoped to
.pg-run.
"""

CSS = """
/* a claim's name is up to the examiner, and an error's words to the program that wrote them: a
   long one breaks instead of widening the page */
.pg-run { overflow-wrap: anywhere; }
/* a notice spans the page; its sentences keep the reading width */
.pg-run .k-note p { max-width: var(--measure); }

/* how far the audit is: the count, the time left, then the claims as one bar */
.pg-run .rn-top { display: flex; flex-wrap: wrap; align-items: baseline;
  justify-content: space-between; gap: 0 var(--s5); }
.pg-run .rn-top p { margin: 0; }
.pg-run .rn-count { font: 600 var(--t4)/var(--l4) var(--sans);
  font-variant-numeric: tabular-nums; }
.pg-run .rn-left { font-weight: 500; font-variant-numeric: tabular-nums; }
.pg-run .rn-left span { white-space: nowrap; }
.pg-run .rn-left small { display: inline-block; margin-left: var(--s1); }
/* a piece for each claim, named under it: filled when it is done, an outline that fills with the
   questions asked on the one being read. As many beside each other as the names allow */
.pg-run .rn-strip { display: grid; grid-template-columns: repeat(auto-fit, minmax(38px, 1fr));
  gap: var(--s2) var(--s1); margin: var(--s3) 0 0; padding: 0; list-style: none; }
.pg-run .rn-strip.long { grid-template-columns: repeat(auto-fit, minmax(64px, 1fr)); }
.pg-run .rn-strip li { position: relative; min-width: 0; max-width: none; margin: 0;
  font: 400 var(--t1)/var(--l1) var(--sans); font-variant-numeric: tabular-nums;
  color: var(--muted); }
.pg-run .rn-strip li::before, .pg-run .rn-strip progress { content: ""; display: block;
  width: 100%; height: var(--s2); margin: 0 0 var(--s1); background: var(--sunk); border: 0;
  border-radius: var(--radius-s); }
.pg-run .rn-strip li.done::before { background: var(--accent); }
.pg-run .rn-strip li.now::before { content: none; }
.pg-run .rn-strip progress { -webkit-appearance: none; appearance: none; overflow: hidden;
  outline: 1px solid var(--accent); background: var(--surface); color: var(--accent); }
.pg-run .rn-strip progress::-webkit-progress-bar { background: var(--surface); }
.pg-run .rn-strip progress::-webkit-progress-value { background: var(--accent); }
.pg-run .rn-strip progress::-moz-progress-bar { background: var(--accent); }
.pg-run .rn-strip li > :is(a, span) { display: block; overflow: hidden; white-space: nowrap;
  text-overflow: ellipsis; }
/* the words for a screen reader stand at the piece's edge, not after a name that is cut off */
.pg-run .rn-strip .vh { left: 0; }
.pg-run .rn-strip li.now { color: var(--accent); font-weight: 600; }
.pg-run .rn-strip a { color: var(--ink); text-decoration: none; }
.pg-run .rn-strip a:hover { text-decoration: underline; }
/* the whole piece opens the claim, not only its name */
.pg-run .rn-strip a::after { content: ""; position: absolute; inset: 0; }
/* the bar of a long audit: a mark for each claim, its name under the pointer */
.pg-run .rn-marks { display: flex; flex-wrap: wrap; gap: var(--s1); margin: var(--s3) 0 0; }
.pg-run .rn-marks span { width: 12px; height: var(--s2); background: var(--sunk);
  border-radius: var(--radius-s); }
.pg-run .rn-marks .done { background: var(--accent); }
.pg-run .rn-marks .now { background: var(--surface); outline: 1px solid var(--accent); }

/* what it does at this moment, and what can be done about it */
.pg-run .rn-now { margin: var(--s4) 0 0; }
.pg-run .rn-now p { max-width: none; margin: 0 0 var(--s1); }
.pg-run .rn-now b { color: var(--accent); }
.pg-run .rn-now .rn-how { max-width: 118ch; margin: var(--s2) 0 0; }
.pg-run .rn-how, .pg-run .rn-foot > p { font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }
.pg-run .rn-foot { display: flex; flex-wrap: wrap; align-items: center;
  justify-content: space-between; gap: var(--s2) var(--s5); margin: var(--s4) 0 0;
  padding: var(--s4) 0 0; border-top: 1px solid var(--line); }
.pg-run .rn-foot > p { max-width: none; margin: 0; }
.pg-run .rn-act { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s2) var(--s3); }
.pg-run .rn-act :is(button, a.button) { margin: 0; }

/* the page's two columns: what happened at the left, what to know or to do at the right */
.pg-run .rn-side { grid-column: 2; grid-row: 1; }
.pg-run .rn-main { grid-column: 1; grid-row: 1; min-width: 0; }
.pg-run :is(.rn-side, .rn-main) > h2 { margin: var(--s4) 0 var(--s3); }
.pg-run .rn-main > :is(.k-gh, .k-empty) { margin-top: var(--s4); }
.pg-run .rn-do { margin: 0; padding: 0; list-style: none; }
.pg-run .rn-do li { max-width: none; margin: 0; padding: var(--s2) 0;
  border-top: 1px solid var(--line); }
.pg-run .rn-do li:first-child { padding-top: 0; border-top: 0; }
/* a finished claim: its status on the line of its words, as high as that line, and under it what
   it asks, on the edge of the status' own words */
.pg-run .rn-done.long li { grid-template-columns: 112px minmax(0, 1fr) auto; }
.pg-run .rn-st { display: grid; justify-items: start; width: 220px; font-size: var(--t1);
  line-height: var(--l1); }
.pg-run .rn-st .verdict { font-size: inherit; line-height: var(--l2); }
.pg-run .rn-st small { padding-left: var(--s4); translate: 4px 0; }

/* where the claims stand: how many, the status, what it means, which claims */
.pg-run .rn-stand > li { display: grid; grid-template-columns: 32px minmax(0, 1fr);
  gap: 0 var(--s4); max-width: none; margin: 0; padding: var(--s4);
  border-top: 1px solid var(--line); }
.pg-run .rn-stand > li:first-child { border-top: 0; }
.pg-run .rn-stand .n { justify-self: end; font: 600 var(--t4)/var(--l4) var(--sans);
  font-variant-numeric: tabular-nums; translate: 0 -2px; }
.pg-run .rn-stand .verdict { font-size: inherit; line-height: var(--l3); }
.pg-run .rn-stand p { max-width: none; margin: 0; }
.pg-run .rn-stand .cl { margin: var(--s1) 0 0; text-wrap: balance; }
.pg-run .rn-stand .cl a { display: inline-block; margin-right: var(--s2); font-size: inherit;
  line-height: var(--l3); font-weight: 600; }
.pg-run .rn-stand .none :is(.n, p, svg.i) { color: var(--muted); }
/* the steps from here on, with a line each */
.pg-run .rn-next { margin: 0; padding: 0; list-style: none; }
.pg-run .rn-next li { display: grid; grid-template-columns: 24px minmax(0, 1fr);
  gap: 0 var(--s3); max-width: none; margin: 0; padding: var(--s3) 0;
  border-top: 1px solid var(--line); }
.pg-run .rn-next li:first-child { padding-top: 0; border-top: 0; }
.pg-run .rn-next p { margin: 0; color: var(--muted); }

/* two ways on from a pause: the same facts in the same order, on the same lines */
.pg-run .rn-ways { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 var(--s4); margin: 0 0 var(--s4); }
.pg-run .rn-ways > .k-card { display: grid; grid-row: span 7; grid-template-rows: subgrid;
  margin: 0; }
.pg-run .rn-ways dl { display: grid; grid-row: 2 / span 5; grid-template-rows: subgrid;
  grid-template-columns: 72px minmax(0, 1fr); gap: 0 var(--s4); margin: 0; }
.pg-run .rn-ways :is(dt, dd) { padding: var(--s1) 0; }
.pg-run .rn-ways .rn-act { align-content: flex-start; margin: var(--s4) 0 0; }

/* the two lists at the end */
.pg-run .rn-more { margin: var(--s6) 0 0; }
/* while the audit runs the page loads itself again, which would shut an open fold: so a fold is a
   link then, drawn like the folds of ui/css/parts.py, that opens it at an address of its own */
.pg-run .rn-fold { border-top: 1px solid var(--line); }
.pg-run .rn-fold:first-child { border-top: 0; }
.pg-run .rn-fold > a { display: flex; align-items: baseline; gap: var(--s3);
  padding: var(--s3) var(--s4); border-radius: var(--radius); color: var(--ink);
  text-decoration: none; }
.pg-run .rn-fold > a:hover { background: var(--sunk); }
.pg-run .rn-fold > a::after { content: ""; flex: none; align-self: center; width: 7px;
  height: 7px; margin: 0 0 0 auto; border: solid var(--muted); border-width: 0 1.5px 1.5px 0;
  transform: rotate(45deg); translate: 0 -2px; }
.pg-run .rn-fold > a:hover::after { border-color: var(--ink); }
.pg-run .rn-fold > a[aria-expanded=true]::after { transform: rotate(-135deg); translate: 0 2px; }
.pg-run .rn-fold > .in { padding: var(--s2) var(--s4) var(--s4); }
.pg-run .rn-fold > .in > :last-child { margin-bottom: 0; }
.pg-run .rn-table { margin: var(--s2) 0 0; overflow-wrap: break-word; }
.pg-run .rn-table tbody th { font: 600 var(--t2)/var(--l2) var(--sans); color: var(--ink);
  background: none; vertical-align: top; }
.pg-run .rn-table tbody tr:last-child > th { border-bottom: 0; }
/* a long name leaves the room to the claim's words */
.pg-run .rn-table.long tbody th { width: 168px; overflow-wrap: anywhere; white-space: normal; }
.pg-run .rn-table td:first-child { color: var(--muted); white-space: nowrap; }
.pg-run .rn-table td small { display: block; }
.pg-run .rn-table td:last-child { width: 232px; }

@media (max-width: 960px) {
  .pg-run .rn-strip { grid-template-columns: repeat(auto-fit, minmax(60px, 1fr)); }
  .pg-run :is(.rn-side, .rn-main) { grid-column: 1; grid-row: auto; }
  /* the list of claims stacks: the number, the claim and its words, the counts, each named by
     its data-label, then where it stands, on a line of its own so it is never past the edge. An
     empty cell (a claim still to come) shows no label */
  .pg-run .rn-table, .pg-run .rn-table tbody { display: block; }
  .pg-run .rn-table thead { position: absolute; width: 1px; height: 1px; overflow: hidden;
    clip-path: inset(50%); }
  .pg-run .rn-table tr { display: grid; grid-template-columns: 24px minmax(0, 1fr) auto;
    gap: 0 var(--s3); padding: var(--s3) var(--s4); border-bottom: 1px solid var(--line); }
  .pg-run .rn-table tr:last-child { border-bottom: 0; }
  .pg-run .rn-table tbody :is(td, th) { display: block; width: auto; min-width: 0; padding: 0;
    border: 0; overflow-wrap: anywhere; white-space: normal; }
  .pg-run .rn-table.long tbody th { width: auto; }
  .pg-run .rn-table :is(td:nth-child(3), td:nth-child(6)) { grid-column: 2 / -1; }
  .pg-run .rn-table td:nth-child(4) { grid-column: 2; }
  .pg-run .rn-table td[data-label] { font-size: var(--t1); line-height: var(--l1);
    color: var(--muted); }
  .pg-run .rn-table td[data-label]:not(:empty)::before { content: attr(data-label) " "; }
}
@media (max-width: 600px) {
  .pg-run .rn-strip { grid-template-columns: repeat(auto-fit, minmax(56px, 1fr)); }
  .pg-run .rn-left small { margin-left: 0; }
  .pg-run .rn-act, .pg-run .rn-act :is(form, a.button, button:not(.vh)) { width: 100%; }
  .pg-run .rn-act :is(a.button, button:not(.vh)),
  .pg-run .rn-go button:not(.vh) { min-height: 44px; }
  .pg-run .rn-go button:not(.vh) { width: 100%; }
  .pg-run .rn-ways { grid-template-columns: minmax(0, 1fr); gap: var(--s4) 0; }
  .pg-run .rn-ways > .k-card, .pg-run .rn-ways dl { grid-row: auto; grid-template-rows: none; }
  .pg-run .rn-ways dl { grid-template-columns: 56px minmax(0, 1fr); }
  .pg-run .rn-ways dd { margin: 0; }
  .pg-run .rn-done.long li { grid-template-columns: 88px minmax(0, 1fr); }
  .pg-run .rn-st { grid-column: 2; width: auto; }
  .pg-run .rn-stand > li { grid-template-columns: 28px minmax(0, 1fr); gap: 0 var(--s3); }
}
"""

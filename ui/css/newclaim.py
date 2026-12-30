"""Add a claim (/claim/new): the document with its claims in the margin (step 1), then one
paragraph with its form beside it (step 2). The head, the filter, the fields and the refusals are
the shared parts (ui/css/parts.py); this module holds only what no other page draws, scoped to
.pg-newclaim.
"""

CSS = """
/* the document's text flows to the column: its stored line ends are the PDF's */
.pg-newclaim .q { white-space: normal; overflow-wrap: anywhere; }

/* a claim that was typed and has no form to stand in */
.pg-newclaim > .k-note { margin-bottom: var(--s5); }

/* step 1: the document in its own order, its claims in the margin; two facts beside it */
.pg-newclaim .nc-pick { display: grid; grid-template-columns: minmax(0, 1fr) 272px;
  grid-template-rows: auto 1fr; gap: var(--s5) var(--s6); align-items: start; }
.pg-newclaim .nc-doc { grid-column: 1; grid-row: 1 / span 2; }
.pg-newclaim .nc-when { grid-column: 2; grid-row: 1; }
.pg-newclaim .nc-prop { grid-column: 2; grid-row: 2; }
.pg-newclaim :is(.nc-when, .nc-prop) h2 { margin: 0 0 var(--s1);
  font: 600 var(--t2)/var(--l2) var(--sans); }
.pg-newclaim :is(.nc-when, .nc-prop) p { margin: 0 0 var(--s2); color: var(--muted); }
/* what narrows the list at the left, Find at the right; what was found, under them */
.pg-newclaim .nc-filter { justify-content: space-between; }
.pg-newclaim .nc-filter h2 { margin: 0; }
.pg-newclaim .nc-found { max-width: none; }
.pg-newclaim .nc-paper { background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--radius); }
.pg-newclaim .nc-paper + .nc-paper { margin: var(--s5) 0 0; }
.pg-newclaim .nc-paper h2 { margin: 0; padding: var(--s4) var(--s5) var(--s1); }
.pg-newclaim .nc-scan { padding: 0 var(--s5); }
.pg-newclaim .nc-page { margin: 0; padding: var(--s3) var(--s5) var(--s2);
  font: 600 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
.pg-newclaim .nc-paras + .nc-page { border-top: 1px solid var(--line-strong); }
.pg-newclaim .nc-paras { margin: 0; padding: 0; list-style: none; }
/* a paragraph: its words, the claims taken from it, and the plus sign whose link is the row */
.pg-newclaim .nc-p { position: relative; display: grid;
  grid-template-columns: minmax(0, 1fr) 108px 28px; gap: 0 var(--s3); align-items: start;
  max-width: none; min-height: 50px; margin: 0;
  padding: var(--s3) var(--s4) var(--s3) var(--s5); border-top: 1px solid var(--line); }
.pg-newclaim .nc-paras:last-child > .nc-p:last-child {
  border-radius: 0 0 var(--radius) var(--radius); }
.pg-newclaim .nc-p:has(.add):hover { background: var(--paper); }
.pg-newclaim .nc-p:target { background: var(--accent-wash); outline-offset: -2px; }
.pg-newclaim .nc-p p { max-width: none; margin: 0; }
.pg-newclaim .nc-p small { display: block; }
.pg-newclaim .nc-p .num { padding-left: var(--s6); }
.pg-newclaim .nc-p .num + small { padding-left: var(--s6); }
.pg-newclaim .nc-p .no { display: inline-block; width: var(--s6);
  margin-left: calc(-1 * var(--s6)); font-variant-numeric: tabular-nums; }
/* a document numbered past 99 */
.pg-newclaim .nc-far :is(.num, .num + small) { padding-left: var(--s7); }
.pg-newclaim .nc-far .no { width: var(--s7); margin-left: calc(-1 * var(--s7)); }
.pg-newclaim .nc-p .n { font-size: var(--t1); line-height: inherit; }
.pg-newclaim .nc-p.has .n { color: var(--muted); }
.pg-newclaim .nc-p .add { display: block; color: var(--accent); }
.pg-newclaim .nc-p .add span { display: grid; place-items: center; width: 28px; height: 28px;
  margin-top: calc(-1 * var(--s1)); translate: 0 1px; background: var(--surface);
  border: 1px solid var(--line-strong); border-radius: var(--radius); }
.pg-newclaim .nc-p .add::after { content: ""; position: absolute; inset: 0;
  border-radius: var(--radius); }
.pg-newclaim .nc-p:hover .add span { border-color: var(--accent); }
.pg-newclaim .nc-p .add:focus-visible { outline: 0; }
.pg-newclaim .nc-p .add:focus-visible::after { outline: 2px solid var(--accent);
  outline-offset: -2px; }
/* a case with no claim yet: no margin of claims, and the better first step is on Set up */
.pg-newclaim .nc-new .nc-p { grid-template-columns: minmax(0, 1fr) 28px; }
.pg-newclaim .nc-first { max-width: var(--measure); margin: var(--s2) 0 0; }

/* step 2: the paragraph, and beside it the claim being written */
.pg-newclaim .nc-write { display: grid;
  grid-template-columns: minmax(0, 43fr) minmax(0, 57fr); grid-template-rows: auto 1fr;
  gap: var(--s6); align-items: start; }
.pg-newclaim .nc-src { grid-column: 1; grid-row: 1; }
.pg-newclaim .nc-form { grid-column: 2; grid-row: 1 / span 2; }
.pg-newclaim .nc-more { display: grid; grid-column: 1; grid-row: 2; gap: var(--s6); }
/* no form while the audit or a proposal runs: the claims stand in its place */
.pg-newclaim .nc-write:not(:has(> .nc-form)) > .nc-more { grid-column: 2;
  grid-row: 1 / span 2; }
.pg-newclaim :is(.nc-src, .nc-more) h2 { margin: 0 0 var(--s3); }
.pg-newclaim .nc-more .ct { font-weight: 500; color: var(--muted); }
.pg-newclaim .nc-more ul { margin: 0; }
.pg-newclaim .nc-more li { margin: 0 0 var(--s2); }
.pg-newclaim .nc-more section > p { margin: var(--s3) 0 0; }
.pg-newclaim .nc-taken { padding: 0; list-style: none; }
.pg-newclaim .nc-taken li { margin: 0; padding: var(--s3) 0; border-top: 1px solid var(--line); }
.pg-newclaim .nc-taken li:last-child { border-bottom: 1px solid var(--line); }
.pg-newclaim .nc-taken .top { display: flex; flex-wrap: wrap; align-items: center;
  gap: 0 var(--s3); margin: 0 0 var(--s1); }
.pg-newclaim .nc-taken a { font-weight: 600; }
.pg-newclaim .nc-taken p { margin: 0; }

/* the form: the words, the kind with what each kind covers, the number and the button */
.pg-newclaim .nc-form { padding: var(--s4) var(--s5) var(--s5); background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius); }
.pg-newclaim .nc-claim { max-width: none; margin-bottom: var(--s3); }
.pg-newclaim .nc-claim textarea { min-height: 84px; field-sizing: content; }
.pg-newclaim .nc-fix { max-width: none; margin: var(--s2) 0 0; }
.pg-newclaim .nc-kinds { display: grid; margin: 0 0 var(--s3); }
.pg-newclaim .nc-kinds legend { margin: 0; font: 600 var(--t2)/var(--l2) var(--sans); }
.pg-newclaim .nc-kinds legend small { margin-left: var(--s1); font-weight: 400; }
.pg-newclaim .nc-kinds .gh { max-width: none; margin: var(--s1) 0 0;
  font: 600 var(--t1)/var(--l1) var(--sans); }
.pg-newclaim .nc-kinds .gh span { margin-left: var(--s1); font-weight: 400; }
.pg-newclaim .nc-kinds label + .gh { margin-top: var(--s2); }
.pg-newclaim .nc-kinds label:has(> input[type=radio]) { display: grid;
  grid-template-columns: 18px minmax(0, 1fr); align-content: center; align-items: start;
  gap: 0 var(--s3); min-height: 26px; margin: 0 calc(-1 * var(--s2)); padding: 0 var(--s2);
  border-radius: var(--radius); }
.pg-newclaim .nc-kinds label:hover { background: var(--paper); }
.pg-newclaim .nc-kinds label:has(> input:checked) { background: var(--accent-wash); }
.pg-newclaim .nc-kinds .d { display: grid; grid-template-columns: 120px minmax(0, 1fr);
  gap: 0 var(--s3); }
.pg-newclaim .nc-kinds .d b { font-weight: 500; }
.pg-newclaim .nc-kinds .d span { color: var(--muted); }
.pg-newclaim .nc-kinds label:has(> input:checked) .d span { color: var(--ink); }
.pg-newclaim .nc-add { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s2) var(--s3); }
.pg-newclaim .nc-add p { max-width: none; margin: 0; }
.pg-newclaim .nc-add button { margin: 0; }
.pg-newclaim .nc-add input[type=text] { width: auto; min-width: 72px; max-width: 200px;
  margin: 0 var(--s1); field-sizing: content; }
.pg-newclaim .nc-add > :is(small, .k-err, .k-field) { flex: 1 0 100%; margin: 0; }
.pg-newclaim .nc-add > .k-field input[type=text] { width: 100%; max-width: 320px; margin: 0; }
/* a claim that came back keeps its kind on one line. The line names the kind that is chosen
   now, so one changed behind "Change" is never shown under its old name */
.pg-newclaim .nc-chosen { margin: var(--s1) calc(-1 * var(--s2)) 0; }
.pg-newclaim .nc-chosen > summary { display: flex; align-items: baseline; gap: var(--s3);
  width: auto; margin: 0; padding: var(--s2) var(--s3); background: var(--accent-wash);
  border-radius: var(--radius); }
.pg-newclaim .nc-chosen[open] > summary { background: none; }
.pg-newclaim .nc-chosen > summary::before { order: 9; flex: none; align-self: center;
  margin: 0; translate: 0 -2px; }
.pg-newclaim .nc-chosen > summary b { font-weight: 500; }
.pg-newclaim .nc-chosen > summary i { margin-left: auto;
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--accent); }
.pg-newclaim .nc-chosen .is { display: none; }
.pg-newclaim .nc-chosen:has([value=communication]:checked) .is-communication,
.pg-newclaim .nc-chosen:has([value=timing]:checked) .is-timing,
.pg-newclaim .nc-chosen:has([value=count]:checked) .is-count,
.pg-newclaim .nc-chosen:has([value=identity]:checked) .is-identity,
.pg-newclaim .nc-chosen:has([value=content_meaning]:checked) .is-content_meaning,
.pg-newclaim .nc-chosen:has([value=role]:checked) .is-role,
.pg-newclaim .nc-chosen:has([value=event]:checked) .is-event,
.pg-newclaim .nc-chosen:has([value=absence]:checked) .is-absence { display: contents; }
.pg-newclaim .nc-chosen > label:has(> input[type=radio]) { margin: 0; }
.pg-newclaim .nc-chosen > .gh { padding: 0 var(--s2); }
/* the exception, last: add the claim although it names no message or call */
.pg-newclaim .nc-last { display: flex; align-items: center; gap: var(--s4);
  margin: var(--s4) 0 0; padding: var(--s4) 0 0; border-top: 1px solid var(--line); }
.pg-newclaim .nc-last p { flex: 1; margin: 0; color: var(--muted); }
.pg-newclaim .nc-last button { flex: none; margin: 0; }

@media (max-width: 960px) {
  .pg-newclaim :is(.nc-pick, .nc-write) { grid-template-columns: minmax(0, 1fr);
    grid-template-rows: none; gap: var(--s5); }
  .pg-newclaim :is(.nc-pick, .nc-write) > *,
  .pg-newclaim .nc-write:not(:has(> .nc-form)) > .nc-more { grid-column: 1; grid-row: auto; }
}
@media (max-width: 600px) {
  .pg-newclaim :is(.nc-paper h2, .nc-page, .nc-scan) { padding-left: var(--s4);
    padding-right: var(--s4); }
  .pg-newclaim .nc-p, .pg-newclaim .nc-new .nc-p {
    grid-template-columns: minmax(0, 1fr) 40px; padding: var(--s3) var(--s4); }
  .pg-newclaim .nc-p:not(:has(.add)) { grid-template-columns: minmax(0, 1fr); }
  .pg-newclaim .nc-p .n { grid-column: 1; grid-row: 2; }
  .pg-newclaim .nc-p:has(.no) .n { padding-left: var(--s6); }
  .pg-newclaim .nc-far .nc-p:has(.no) .n { padding-left: var(--s7); }
  .pg-newclaim .nc-p .add { grid-column: 2; grid-row: 1; }
  .pg-newclaim .nc-p .add span { width: 40px; height: 40px; margin: 0; translate: none; }
  .pg-newclaim .nc-kinds label:has(> input[type=radio]) { padding: var(--s2); }
  .pg-newclaim .nc-kinds .d { display: block; }
  main:has(> .pg-newclaim) > .banner .button { min-height: 44px; }
  .pg-newclaim :is(.nc-add, .nc-last) button:not(.vh) { flex: 1 0 100%; min-height: 44px; }
  .pg-newclaim .nc-last { flex-wrap: wrap; }
  .pg-newclaim .nc-chosen > summary { flex-wrap: wrap; row-gap: 0; }
  .pg-newclaim .nc-chosen > summary::before { order: 2; }
  .pg-newclaim .nc-chosen > summary i { order: 1; }
  .pg-newclaim .nc-chosen > summary .is span { order: 3; flex: 1 0 100%; }
}
"""

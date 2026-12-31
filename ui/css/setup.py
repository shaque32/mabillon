"""Set up and run (/setup).

This page's own CSS, scoped to its markup (see ui/css/__init__.py). The cards, folds, notes and
fields are the shared parts (ui/css/parts.py).
"""

CSS = """
/* ---- a case being set up: the five steps and what the examiner stated about AI at the left, the
   open step at the right, and under it the case's own file */
.pg-setup .su-cols { display: grid; grid-template-columns: 296px minmax(0, 1fr);
  grid-template-rows: auto 1fr; gap: 0 var(--s6); align-items: start; }
.pg-setup .su-side { grid-column: 1; grid-row: 1 / span 2; position: sticky;
  top: calc(var(--top) + var(--s4)); display: grid; gap: var(--s5); }
.pg-setup .su-do { grid-column: 2; min-width: 0; }
.pg-setup .su-file { grid-column: 2; margin: var(--s5) 0 0; }
.pg-setup .su-file > h2 { margin: 0 0 var(--s3); font: 600 var(--t2)/var(--l2) var(--sans); }

/* the five steps, one under the other, a line from mark to mark. The whole row opens its step */
.pg-setup .su-steps { margin: 0; padding: 0; list-style: none; }
.pg-setup .su-steps li { position: relative; display: grid;
  grid-template-columns: 24px minmax(0, 1fr); gap: 0 var(--s3); max-width: none; margin: 0;
  padding: var(--s2) var(--s3); border-radius: var(--radius); }
.pg-setup .su-steps li:not(:last-child)::before { content: ""; position: absolute;
  top: var(--s6); bottom: calc(-1 * var(--s1)); left: var(--s3); width: 12px;
  margin-top: var(--s1); border-right: 1px solid var(--line-strong); }
.pg-setup .su-steps li:hover { background: var(--well); }
.pg-setup .su-steps li[aria-current] { background: var(--accent-wash); }
.pg-setup .su-steps a { display: block; min-height: 24px; font: 600 var(--t2)/var(--l2) var(--sans);
  color: var(--ink); text-decoration: none; translate: none; }
.pg-setup .su-steps a::after { content: ""; position: absolute; inset: 0;
  border-radius: var(--radius); }
.pg-setup .su-steps small { display: block; }
.pg-setup .su-steps li[aria-current] small { color: var(--ink); }
/* what a file cannot show, and what still waits on the examiner: small, always in view */
.pg-setup .su-lim, .pg-setup .su-you { display: flex; gap: var(--s1); max-width: none;
  margin: var(--s1) 0 0; font-size: var(--t1); line-height: var(--l1); color: var(--ink); }
.pg-setup .su-lim svg.i, .pg-setup .su-you svg.i { width: 14px; height: 14px;
  color: var(--muted); translate: 0 2px; }
.pg-setup .su-you svg.i { color: var(--accent); }

/* what the examiner stated about AI, dated */
.pg-setup .su-say { padding: var(--s4) 0 0 var(--s3); border-top: 1px solid var(--line);
  font-size: var(--t1); line-height: var(--l1); }
.pg-setup .su-say h2 { margin: 0 0 var(--s2); font: 600 var(--t2)/var(--l2) var(--sans); }
.pg-setup .su-say h3 { display: flex; align-items: center; gap: var(--s1); margin: 0;
  font: 600 var(--t1)/var(--l1) var(--sans); }
.pg-setup .su-say h3 svg.i { width: 14px; height: 14px; }
.pg-setup .su-say p { max-width: none; margin: 0 0 var(--s3); }
.pg-setup .su-say p:last-child { margin: 0; }

/* the app's own list of names it cannot print in a sentence, when it stands under the page */
.pg-setup + .names-here { margin-top: var(--s5); }

/* on a phone: the five marks over the open step */
.pg-setup .su-dots { display: none; }

/* ---- the open step */
.pg-setup .su-step > p:first-child { margin: 0 0 var(--s5); }
.pg-setup .su-step > p:only-child { margin: 0; }
.pg-setup .su-step h2 { margin: 0 0 var(--s1); font: 600 var(--t2)/var(--l2) var(--sans); }
.pg-setup .su-step > .k-note { margin: 0 0 var(--s4); }
/* the document's words flow: a line of its page is no line here */
.pg-setup .su-flow .q { white-space: normal; }
.pg-setup .su-go { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s2) var(--s4); margin: var(--s5) 0 0; }
.pg-setup .su-go :is(button, a.button) { margin: 0; }
.pg-setup .su-foot { max-width: none; margin: var(--s4) 0 0; font-size: var(--t1);
  line-height: var(--l1); color: var(--muted); }
.pg-setup .su-foot + .su-para { margin-top: var(--s3); }
/* what a job at work keeps shut, and until when */
.pg-setup .su-wait { max-width: none; margin: var(--s2) 0 0; font-size: var(--t1);
  line-height: var(--l1); color: var(--muted); }
.pg-setup .su-go > .su-wait { margin: 0; }
.pg-setup .su-count { display: inline-block; margin-left: var(--s2); }
.pg-setup :is(.su-step, .su-know) ~ .k-folds { margin-top: var(--s4); }
.pg-setup .su-more { margin: var(--s3) 0 0; }
.pg-setup .su-more > summary { font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }
.pg-setup .su-more > p { margin: 0; }

/* what comes before every step: the examiner's name, a new case's recovery key */
.pg-setup .su-key:not(:last-child) { margin: 0 0 var(--s4); }
.pg-setup .su-key .nameform { margin: 0; }
.pg-setup .su-key .k-acts { margin: 0; }
.pg-setup .su-key .su-code { max-width: none; margin: 0 0 var(--s4); padding: var(--s4);
  background: var(--well); border-radius: var(--radius); font-size: var(--t4);
  line-height: var(--l4); color: var(--ink); overflow-wrap: normal; user-select: all; }

/* step 1: the files. A row that takes one, then one row for each that is in */
.pg-setup .su-in { display: grid; grid-template-columns: 24px minmax(0, 1fr); gap: 0 var(--s3);
  padding: var(--s4) 0; border-top: 1px solid var(--line); }
.pg-setup .su-in > svg.i, .pg-setup .su-got > svg.i { width: 20px; height: 20px;
  color: var(--muted); translate: 0 1px; }
.pg-setup .su-in h2 label { margin: 0; font: inherit; }
.pg-setup .su-in p { max-width: none; margin: 0 0 var(--s3); }
.pg-setup .su-files + .su-in { border-top: 0; }
.pg-setup .su-another .su-in { padding-bottom: 0; border-top: 0; }
.pg-setup .su-more .su-in { padding-bottom: 0; border-top: 0; }
.pg-setup .su-pick { display: grid; grid-template-columns: minmax(0, 1fr) 192px;
  gap: var(--s2) var(--s3); align-items: center; }
.pg-setup .su-pick input { width: 100%; min-width: 0; margin: 0; }
.pg-setup .su-pick button { min-width: 0; margin: 0; }
/* a file that was not added: its field in red, then what was wrong and what to do */
.pg-setup .su-bad input[type=file] { border-color: var(--signal); }
.pg-setup .su-why { grid-column: 1 / -1; min-width: 0; }
.pg-setup .su-why p { margin: 0 0 var(--s1); }
.pg-setup .su-dates { margin: var(--s3) 0 0; }
.pg-setup .su-dates > summary { font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }
.pg-setup .su-dates .k-field { margin: var(--s2) 0 0; }
.pg-setup .su-files { margin: 0; padding: 0; list-style: none; }
.pg-setup .su-got { display: grid; grid-template-columns: 24px minmax(0, 1fr);
  gap: 0 var(--s3); max-width: none; margin: 0; padding: var(--s4) 0;
  border-bottom: 1px solid var(--line); }
.pg-setup .su-got:first-child { padding-top: 0; }
.pg-setup .su-got p { max-width: none; margin: 0 0 var(--s1); overflow-wrap: anywhere; }
.pg-setup .su-got .k-limit { margin: 0 0 var(--s1); }
.pg-setup .su-got details { margin: var(--s2) 0 0; }
.pg-setup .su-got details > summary { font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }
.pg-setup .su-got dl { grid-template-columns: 96px minmax(0, 1fr); gap: var(--s2) var(--s4);
  margin: var(--s3) 0; font-size: var(--t1); line-height: var(--l1); }
.pg-setup .su-got h3 { margin: 0; }
.pg-setup .su-got .k-note { margin: var(--s2) 0; }
.pg-setup .su-got .k-note ul { margin: 0 0 var(--s2); }
.pg-setup .su-top { display: flex; align-items: baseline; justify-content: space-between;
  gap: var(--s3); }
.pg-setup .su-top h2 { min-width: 0; margin: 0; overflow-wrap: anywhere; }
.pg-setup .su-top .n { flex: none; font-variant-numeric: tabular-nums; }
.pg-setup .su-gone { padding: var(--s3) 0 0; }
/* a file's name in its button: a long one wraps */
.pg-setup .su-gone .su-pick button { white-space: normal; overflow-wrap: anywhere; }

/* step 2: where the AI runs. The place picked opens what it needs, with no script */
.pg-setup .su-ai h2 { margin: var(--s5) 0 var(--s2); }
.pg-setup .su-tick { display: grid; grid-template-columns: 18px minmax(0, 1fr);
  gap: 0 var(--s3); max-width: none; margin: 0; padding: var(--s3) var(--s4);
  background: var(--well); border-radius: var(--radius);
  font: 400 var(--t2)/var(--l2) var(--sans); }
.pg-setup .su-tick:has(input:checked) { background: var(--accent-wash); }
.pg-setup .su-two { grid-template-columns: repeat(2, minmax(0, 1fr));
  grid-template-rows: auto repeat(4, auto); gap: 0 var(--s4); margin: var(--s5) 0 0; }
.pg-setup .su-two label.su-way:has(> input) { grid-row: span 4; grid-template-rows: subgrid;
  gap: var(--s2) var(--s3); cursor: pointer; }
.pg-setup .su-way > :not(input) { grid-column: 2; }
.pg-setup .su-way b small { font-weight: 400; }
.pg-setup .su-est { max-width: none; margin: var(--s2) 0 0; font-size: var(--t1);
  line-height: var(--l1); color: var(--muted); }
.pg-setup .su-how { margin: var(--s1) 0 0; }
.pg-setup .su-cloudy, .pg-setup .su-local, .pg-setup .su-stays { display: none; }
.pg-setup .su-ai:has(input[value=fast]:checked) .su-cloudy,
.pg-setup .su-ai:has(input[value=local]:checked) .su-local { display: block; }
/* a case that concerns a minor stays on this computer: the cloud is not offered */
.pg-setup .su-ai:has(#minor:checked) .su-stays { display: flex; gap: var(--s2);
  max-width: none; margin: var(--s3) 0 0; }
.pg-setup .su-ai:has(#minor:checked) .su-cloudy { display: none; }
.pg-setup .su-ai:has(#minor:checked) .su-sign .su-tick { pointer-events: none;
  color: var(--muted); }
.pg-setup .su-ai:has(#minor:checked) .su-two .su-way.cloud { pointer-events: none;
  background: var(--well); border-style: dashed; color: var(--muted); }
.pg-setup .su-stays svg.i { translate: 0 3px; }
.pg-setup .su-only { display: grid; grid-template-columns: 18px minmax(0, 1fr);
  gap: 0 var(--s3); margin: var(--s1) 0 0; font: 400 var(--t2)/var(--l2) var(--sans); }
.pg-setup .su-only small, .pg-setup .su-tick small { display: block; }
.pg-setup .su-has { display: grid; grid-template-columns: 20px minmax(0, 1fr) auto;
  gap: 0 var(--s3); align-items: center; padding: var(--s3) var(--s4);
  border: 1px solid var(--line); border-radius: var(--radius); }
.pg-setup .su-has p { max-width: none; margin: 0; }
.pg-setup .su-has small { display: block; }
.pg-setup .su-has b { font-weight: 500; }
.pg-setup .su-has button { margin: 0; }
.pg-setup .su-has svg.i { color: var(--muted); }
.pg-setup .su-check { margin: var(--s3) 0 0; }

/* step 3: one paragraph at a time, then its claims */
.pg-setup .su-strip { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s1);
  margin: 0 0 var(--s4); font: 500 var(--t1)/var(--l1) var(--sans);
  font-variant-numeric: tabular-nums; }
.pg-setup .su-strip > span { margin-right: var(--s1); color: var(--muted); }
.pg-setup .su-strip a { display: inline-flex; align-items: center; justify-content: center;
  gap: var(--s1); min-width: 36px; height: 32px; padding: 0 var(--s2); color: var(--ink);
  background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: var(--radius); text-decoration: none; }
.pg-setup .su-strip a:hover { background: var(--well); }
.pg-setup .su-strip a.ok { background: var(--sunk); border-color: var(--sunk); }
.pg-setup .su-strip a[aria-current] { background: var(--accent); border-color: var(--accent);
  color: var(--surface); font-weight: 600; }
.pg-setup .su-strip svg.i { width: 12px; height: 12px; }
.pg-setup .su-every-para { margin: 0 0 var(--s4); }
.pg-setup .su-every-para .su-strip { margin: var(--s2) 0 0; }
.pg-setup .su-para { margin: 0 0 var(--s5); padding: var(--s4); background: var(--paper);
  border-radius: var(--radius); }
.pg-setup .su-para h2 { margin: 0 0 var(--s2); }
.pg-setup .su-claims .su-top { align-items: center; }
.pg-setup .su-cl { margin: var(--s2) 0 0; padding: 0; list-style: none; }
.pg-setup .su-cl > li { display: grid; grid-template-columns: 48px minmax(0, 1fr) auto;
  gap: var(--s1) var(--s3); align-items: start; max-width: none; margin: 0;
  padding: var(--s3) 0; border-top: 1px solid var(--line); }
.pg-setup .su-cl p { margin: 0; }
.pg-setup .su-cl .id { font-variant-numeric: tabular-nums; }
/* an id the examiner made up can be long */
.pg-setup .su-cl .id, .pg-setup .su-all li > b { min-width: 0; overflow-wrap: anywhere; }
.pg-setup .su-cl .id a { color: var(--ink); text-decoration: none; }
.pg-setup .su-cl .id a:hover { text-decoration: underline 1px var(--muted); }
.pg-setup .su-cl .tx { overflow-wrap: anywhere; }
.pg-setup .su-cl .su-st { font-weight: 600; color: var(--ink); }
.pg-setup .su-cl .su-out .tx { color: var(--muted); }
.pg-setup .su-cl .su-you { margin: var(--s2) 0 0; }
.pg-setup .su-alone { margin: var(--s2) 0 0; }
/* what to check in a claim, and where the document says what it leaves open */
.pg-setup .su-you ul { margin: var(--s1) 0 0; padding: 0 0 0 var(--s4); list-style: disc; }
.pg-setup .su-you ul li { max-width: none; margin: 0 0 var(--s1); }
.pg-setup .su-cl blockquote { max-width: none; margin: var(--s1) 0 0; overflow-wrap: anywhere; }
.pg-setup .su-cl .su-fine { max-width: none; margin: var(--s2) 0 0; font-size: var(--t1);
  line-height: var(--l1); }
.pg-setup .su-cl .su-more { margin: var(--s2) 0 0; font-size: var(--t1); line-height: var(--l1); }
.pg-setup :is(.su-cl, .su-user) .do { display: flex; align-items: center; gap: var(--s3);
  font-size: var(--t1); line-height: var(--l1); }
.pg-setup :is(.su-cl, .su-user) .do details { margin: 0; }
.pg-setup :is(.su-cl, .su-user) .do summary { margin: 0; }
.pg-setup :is(.su-cl, .su-user) .do .rm { min-height: 28px; margin: 0; padding: 0 var(--s2);
  background: transparent; border-color: transparent;
  font: 400 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
.pg-setup :is(.su-cl, .su-user) .do .rm:hover { background: var(--well); color: var(--ink); }
.pg-setup .su-cl > li:has(> .do details[open]) .do { grid-column: 2 / -1; }
.pg-setup :is(.su-cl > li, .su-user):has(.do details[open]) .do { align-items: flex-start;
  justify-content: space-between; }
.pg-setup :is(.su-cl > li, .su-user):has(.do details[open]) .do details { flex: 1; }
.pg-setup :is(.su-cl, .su-user) .do .k-field { max-width: none; margin: var(--s2) 0; }
.pg-setup .su-add { flex: none; font-size: var(--t1); line-height: var(--l1); }
.pg-setup .su-add, .pg-setup .su-none a { display: inline-flex; align-items: center;
  gap: var(--s1); }
/* a paragraph no claim came from, whole */
.pg-setup .su-none { margin: var(--s4) 0 0; padding: 0; list-style: none; }
.pg-setup .su-none li { max-width: none; margin: 0; padding: var(--s3) 0;
  border-top: 1px solid var(--line); }
.pg-setup .su-none p { margin: 0 0 var(--s1); }
.pg-setup .su-again-form { margin: var(--s3) 0 0; }
/* a second look the page does not ask for: a button as quiet as Remove */
.pg-setup .su-quiet { min-height: 28px; margin: 0 calc(-1 * var(--s2)); padding: 0 var(--s2);
  background: transparent; border-color: transparent;
  font: 400 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
.pg-setup .su-quiet:hover { background: var(--well); color: var(--ink); }
/* what the proposal left out */
.pg-setup .su-left { margin: var(--s2) 0 var(--s4); }
.pg-setup .su-left li { max-width: none; margin: 0 0 var(--s2); }
.pg-setup .su-left blockquote { margin: var(--s1) 0 0; }
.pg-setup .su-left p.unsaid { margin: var(--s1) 0 0; }
/* every claim on a line, in the audit's order; the events the same way */
.pg-setup .su-all { margin: var(--s3) 0 var(--s4); padding: 0; list-style: none; }
.pg-setup .su-all li { display: grid; grid-template-columns: 48px minmax(0, 1fr) auto auto;
  gap: 0 var(--s3); align-items: start; max-width: none; margin: 0; padding: var(--s2) 0;
  border-top: 1px solid var(--line); }
.pg-setup .su-all .su-out > .su-flow { color: var(--muted); }
.pg-setup .su-all .mv { display: inline-flex; }
.pg-setup .su-all .mv button { min-height: 28px; margin: 0; padding: 0 var(--s2);
  background: transparent; border-color: transparent; color: var(--muted); }
.pg-setup .su-all .mv button:hover { background: var(--well); color: var(--ink); }
.pg-setup .su-events li { grid-template-columns: minmax(0, 1fr) minmax(0, 2fr) auto; }
.pg-setup .su-events b, .pg-setup .su-events .su-flow { overflow-wrap: anywhere; }
.pg-setup .su-events small { display: block; }
.pg-setup .su-ev { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 var(--s4); }
/* a field beside one that says what is wrong keeps its own height */
.pg-setup .su-ev .k-field { align-content: start; }
.pg-setup .su-ev .wide { grid-column: 1 / -1; max-width: none; }
.pg-setup .su-ev input[type=date] { width: 100%; height: var(--control); margin: 0;
  padding: 0 var(--s3); font: 400 var(--t2)/var(--l2) var(--sans); color: var(--ink);
  background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: var(--radius); }
/* how far a job is. The page draws itself again; nothing moves in between */
.pg-setup .su-bar { -webkit-appearance: none; appearance: none; display: block; width: 100%;
  height: var(--s2); margin: 0 0 var(--s2); overflow: hidden; background: var(--sunk);
  color: var(--accent); border: 0; border-radius: var(--radius-s); }
.pg-setup .su-bar::-webkit-progress-bar { background: var(--sunk); }
.pg-setup .su-bar::-webkit-progress-value { background: var(--accent); }
.pg-setup .su-bar::-moz-progress-bar { background: var(--accent); }
.pg-setup .su-at { display: flex; flex-wrap: wrap; gap: 0 var(--s4); margin: 0;
  font-variant-numeric: tabular-nums; }

/* step 4: who used each phone */
.pg-setup .su-phone { display: grid; grid-template-columns: 272px minmax(0, 1fr);
  gap: var(--s3) var(--s5); padding: var(--s4) 0; border-top: 1px solid var(--line); }
.pg-setup .su-phone > div:first-child { display: grid;
  grid-template-columns: 24px minmax(0, 1fr); gap: 0 var(--s3); align-content: start; }
.pg-setup .su-phone > div:first-child > svg.i { width: 20px; height: 20px;
  color: var(--muted); translate: 0 1px; }
.pg-setup .su-phone h2, .pg-setup .su-phone small { overflow-wrap: anywhere; }
/* a name, or a maker's code, stays on one line where it fits */
.pg-setup .su-nb, .pg-setup .su-names b { display: inline-block; max-width: 100%; }
.pg-setup .su-phone .k-field { margin: 0; }
.pg-setup .su-was { margin: var(--s2) 0 0; font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }
.pg-setup .su-zone { margin: var(--s4) 0 0; }
.pg-setup .su-zone button { margin: var(--s2) 0 0; }
.pg-setup .su-more .su-zone { margin: var(--s2) 0 0; }
.pg-setup .su-user p { margin: 0; }
.pg-setup .su-user small { display: block; }
.pg-setup .su-user b { font-weight: 500; }
.pg-setup .su-user .do { margin: var(--s1) 0 0; }
/* who a name is, under its field */
.pg-setup .su-whom { margin: var(--s4) 0 0; }
.pg-setup .su-user .su-whom { margin: var(--s4) 0; }
.pg-setup .su-names { max-width: none; margin: 0 0 var(--s4); }
.pg-setup .su-names b { font-weight: 500; }
.pg-setup .su-after { padding: var(--s4) 0 0; border-top: 1px solid var(--line); }
.pg-setup .su-after > p { max-width: none; margin: 0; }
.pg-setup :is(.su-after, .su-without) .su-you { gap: var(--s2); margin: var(--s2) 0 0;
  font-size: var(--t2); line-height: var(--l2); }
.pg-setup :is(.su-after, .su-without) .su-you svg.i { width: 16px; height: 16px; translate: 0 3px; }

/* step 5: run the audit */
.pg-setup .su-run small { display: block; }
.pg-setup .su-run + .k-note { margin: var(--s4) 0 0; }
/* starting without a phone's user: what that means, and the examiner's word for it */
.pg-setup .su-without { margin: var(--s5) 0 0; }
.pg-setup .su-without .su-you { margin: 0; }
.pg-setup .su-without .su-only { margin: var(--s2) 0 0; }
.pg-setup .su-todo a { color: var(--ink); }
.pg-setup .su-todo svg.i { color: var(--accent); }
.pg-setup .su-know { margin: var(--s5) 0 0; }
.pg-setup .su-know h2 { margin: 0 0 var(--s2); font: 600 var(--t2)/var(--l2) var(--sans); }
.pg-setup .su-know li { max-width: none; }
.pg-setup .su-know svg.i { color: var(--muted); }
.pg-setup .su-know .you svg.i { color: var(--accent); }
.pg-setup .su-opts { display: grid; gap: var(--s2); }
.pg-setup .su-opts label { display: grid; grid-template-columns: 18px minmax(0, 1fr);
  gap: 0 var(--s3); margin: 0; font: 400 var(--t2)/var(--l2) var(--sans); }

/* ---- the case file: encryption, keys and the backup, under every step */
.pg-setup .su-lock { display: flex; align-items: center; gap: var(--s3);
  padding: var(--s3) var(--s4); }
.pg-setup .su-lock > span { flex: 1; }
.pg-setup .su-lock button { flex: none; margin: 0; }
.pg-setup .su-lock .su-wait { flex: 0 1 240px; margin: 0; color: var(--ink); }
.pg-setup .su-lock + :is(details, .su-lock), .pg-setup details + .su-lock,
.pg-setup .su-part + :is(details, .su-lock) { border-top: 1px solid var(--line); }
/* why a form of passphrases was refused, over its button */
.pg-setup :is(.su-forms, .su-part) form > .k-err { margin: 0 0 var(--s3); }
.pg-setup .su-file .k-folds > details > summary { align-items: center; }
.pg-setup .su-file summary b, .pg-setup .su-lock b { display: block; font-weight: 500; }
.pg-setup .su-file summary small, .pg-setup .su-lock small { display: block; }
.pg-setup .su-file summary > svg.i, .pg-setup .su-lock > svg.i { color: var(--muted); }
.pg-setup .su-forms { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: var(--s4) var(--s6); }
.pg-setup .su-forms h3 { margin: 0; }
/* an encryption that did not finish: part of the case can still be read, so it never folds */
.pg-setup .su-part { display: flex; gap: var(--s3); padding: var(--s4);
  background: var(--signal-wash); border-radius: var(--radius) var(--radius) 0 0; }
.pg-setup .su-part > svg.i { color: var(--signal); translate: 0 3px; }
.pg-setup .su-part > div { flex: 1; min-width: 0; }

/* ---- a case that is audited: the steps as rows, then what to run after a change */
.pg-setup .su-rows .f p { color: var(--muted); }
.pg-setup .su-rows .f .d { color: var(--ink); }
.pg-setup .su-rows .f :is(.su-lim, .su-you) { margin-top: var(--s1); color: var(--ink); }
.pg-setup .su-rows .go { align-items: center; gap: var(--s1);
  font: 500 var(--t1)/var(--l1) var(--sans); }
.pg-setup .su-rows .su-tally { display: flex; flex-wrap: wrap; gap: 0 var(--s4); }
.pg-setup .su-tally > span { display: inline-flex; align-items: center; gap: var(--s1);
  color: var(--ink); }
.pg-setup .su-tally .m { display: inline-flex; color: var(--muted); }
.pg-setup .su-tally .t-con .m { color: var(--signal); }
.pg-setup .su-tally .t-unp svg.i { stroke-dasharray: 3.2 3.4; }
.pg-setup .su-tally .t-sup .m { color: var(--ink); }
/* the Supported mark is green only for a count _support_mark says has earned it (ui/pages.py) */
.pg-setup .su-tally .sup-earned.t-sup .m, .pg-setup .su-tally .sup-confirmed.t-sup .m {
  color: var(--support); }
.pg-setup .su-again { margin: var(--s6) 0 0; }
.pg-setup .su-again h2 { margin: 0 0 var(--s3); }
.pg-setup .su-ch { display: grid;
  grid-template-columns: minmax(0, 5fr) minmax(0, 8fr) 220px; gap: var(--s1) var(--s5);
  align-items: center; padding: var(--s3) var(--s4); border-top: 1px solid var(--line); }
.pg-setup .su-ch:first-child { border-top: 0; }
.pg-setup .su-ch p { max-width: none; margin: 0; }
.pg-setup .su-ch p b { font-weight: 500; }
.pg-setup .su-ch small { display: block; }
.pg-setup .su-ch .r { justify-self: end; text-align: right; }
.pg-setup .su-ch :is(button, a.button) { margin: 0; }
.pg-setup.su-all-done .su-file { margin: var(--s6) 0 0; }
.pg-setup.su-all-done .su-file > h2 { font: 600 var(--t3)/var(--l3) var(--sans); }

/* a low window: the steps scroll with the page, so none of them hides under the edge */
@media (max-height: 840px) {
  .pg-setup .su-side { position: static; }
}
@media (max-width: 960px) {
  .pg-setup .su-cols { grid-template-columns: minmax(0, 1fr); gap: var(--s5); }
  .pg-setup :is(.su-side, .su-do, .su-file) { grid-column: 1; grid-row: auto; margin: 0; }
  .pg-setup .su-side { position: static; order: 2; }
  .pg-setup .su-file { order: 3; }
  .pg-setup .su-dots { display: flex; align-items: center; margin: 0 0 var(--s3); }
  .pg-setup .su-dots a { display: grid; place-items: center; min-width: 40px; height: 44px;
    text-decoration: none; }
  .pg-setup .su-dots a.all { display: inline-flex; align-items: center; gap: var(--s1);
    margin-left: auto; font: 500 var(--t1)/var(--l1) var(--sans); }
  .pg-setup .su-dots a.all svg.i { width: 14px; height: 14px; }
  .pg-setup .su-ch { grid-template-columns: minmax(0, 1fr); }
  .pg-setup .su-ch .r { justify-self: start; text-align: left; }
}
@media (max-width: 600px) {
  .pg-setup :is(button:not(.vh), a.button) { min-height: 44px; }
  .pg-setup .su-two { display: block; }
  .pg-setup .su-two label.su-way:has(> input) { grid-template-rows: none;
    margin: 0 0 var(--s2); }
  .pg-setup .su-go > :is(form, a.button), .pg-setup form.su-go > button:not(.vh) {
    flex: 1 1 100%; }
  .pg-setup :is(.su-go, .su-every, .su-again-form, .su-alone, .k-note)
    :is(button:not(.vh), a.button) { min-width: 0; max-width: 100%; height: auto;
    white-space: normal; text-align: center; }
  .pg-setup .su-go > form > button:not(.vh) { width: 100%; }
  .pg-setup .su-pick { grid-template-columns: minmax(0, 1fr); }
  /* what is wrong stands right under its field, over the button */
  .pg-setup .su-bad > button:not(.vh) { order: 9; }
  .pg-setup .su-got dl { grid-template-columns: minmax(0, 1fr); gap: 0; }
  .pg-setup .su-strip a { min-width: 44px; height: 40px; }
  .pg-setup .su-strip > span { flex: 1 0 100%; margin: 0; }
  .pg-setup .su-cl > li { grid-template-columns: minmax(0, 1fr); }
  .pg-setup .su-cl > li:has(> .do details[open]) .do { grid-column: 1; }
  .pg-setup .su-para { margin-right: calc(-1 * var(--s4)); margin-left: calc(-1 * var(--s4));
    border-radius: 0; }
  .pg-setup :is(.su-phone, .su-ev) { grid-template-columns: minmax(0, 1fr); }
  .pg-setup .su-has { grid-template-columns: 20px minmax(0, 1fr); gap: var(--s3); }
  .pg-setup .su-has form { grid-column: 1 / -1; }
  .pg-setup .su-has form button:not(.vh) { width: 100%; }
  .pg-setup .su-all li { grid-template-columns: minmax(0, 1fr) auto; }
  .pg-setup .su-all li > .su-flow { grid-column: 1 / -1; }
  .pg-setup .su-lock { flex-wrap: wrap; }
  .pg-setup .su-lock > :is(form, .su-wait) { flex: 1 0 100%; }
  .pg-setup .su-lock > form button:not(.vh) { width: 100%; }
  .pg-setup .su-key .su-code { font-size: var(--t3); line-height: var(--l3); }
}
"""

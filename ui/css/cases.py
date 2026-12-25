"""Cases (/cases): the list, the form that makes a case and the first page after installing. Also
the enter-your-name form of the pages that ask for it, and the error page.

This page's own CSS, scoped to its markup (see ui/css/__init__.py). Every value comes from the
tokens in ui/theme.py.

The list is one card of rows (k-list, ui/css/parts.py): at the left a case's name, what it needs
first and small facts, at the right the one thing to press. One button on a page is solid
(ui/cases_page.py). What stands under "Encrypt this case", and the last words of its button, follow
the tick with :has() and no script. A browser without :has() shows both parts, the second led by
"Without the tick:"; the server goes by the tick alone.
"""

CSS = """
/* Cases: one case is a row. Its name, what it needs first, then how it is kept and when it was
   used; at the right what opens it */
.pg-cases .cs-row { display: grid; grid-template-columns: minmax(0, 1fr) auto;
  gap: var(--s3) var(--s6); align-items: start; max-width: none; margin: 0; padding: var(--s5);
  border-top: 1px solid var(--line); }
.pg-cases .cs-row:first-child { border-top: 0; }
.pg-cases .cs-nm { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 var(--s3); }
.pg-cases .cs-nm h2 { margin: 0; overflow-wrap: anywhere; }
.pg-cases .cs-nm > span { font: 500 var(--t1)/var(--l1) var(--sans); color: var(--accent); }
.pg-cases :is(.cs-st, .cs-facts) { max-width: none; margin: var(--s1) 0 0;
  overflow-wrap: anywhere; }
.pg-cases .cs-stop { color: var(--signal); }
.pg-cases .cs-facts { display: flex; flex-wrap: wrap; gap: 0 var(--s4); font-size: var(--t1);
  line-height: var(--l1); color: var(--muted); }
.pg-cases .cs-facts > span { display: inline-flex; align-items: center; gap: var(--s1); }
.pg-cases .cs-facts svg.i { width: 14px; height: 14px; }
.pg-cases .cs-demo { margin: var(--s3) 0 0; font-size: var(--t1); line-height: var(--l1); }
.pg-cases .cs-demo > summary { font-weight: 500; }
.pg-cases .cs-demo p { max-width: 96ch; margin: 0; color: var(--muted); }
/* a passphrase is typed in the case's own row, and what is wrong with it is said right under */
.pg-cases .cs-unlock { display: grid; grid-template-columns: minmax(0, 1fr) auto;
  gap: var(--s1) var(--s2); width: 416px; }
.pg-cases .cs-unlock > :is(label, div, p) { grid-column: 1 / -1; }
.pg-cases .cs-unlock > label { margin: 0; font: 500 var(--t1)/var(--l1) var(--sans); }
.pg-cases :is(.cs-unlock, .cs-who) input { width: 100%; min-width: 0; }
.pg-cases .cs-help { max-width: none; margin: 0; font-size: var(--t1); line-height: var(--l1); }
.pg-cases input[aria-invalid=true] { border-color: var(--signal); }
/* the examiner's name, asked for above a list */
.pg-cases .cs-who { display: grid; grid-template-columns: minmax(0, 1fr) auto;
  gap: var(--s2) var(--s6); align-items: center; margin: 0 0 var(--s4);
  padding: var(--s4) var(--s5); background: var(--accent-wash); border-radius: var(--radius); }
.pg-cases .cs-who label { display: block; margin: 0; font: 600 var(--t2)/var(--l2) var(--sans); }
.pg-cases .cs-who small { display: block; }
.pg-cases .cs-put { display: grid; grid-template-columns: minmax(0, 1fr) 150px; gap: var(--s2);
  width: 416px; }
.pg-cases .cs-foot { margin: var(--s4) 0 0; overflow-wrap: anywhere; }
.pg-cases .cs-cmd { white-space: nowrap; }

/* Making a case: the form at the left, what to have ready and what follows at the right */
.pg-cases .cs-start { display: grid; grid-template-columns: minmax(0, 560px) minmax(0, 1fr);
  gap: var(--s6) var(--s7); align-items: start; }
.pg-cases .cs-form { margin: 0; }
.pg-cases .cs-tick { margin: 0; font: 600 var(--t2)/var(--l2) var(--sans); }
.pg-cases .cs-tick span { font-weight: 400; color: var(--muted); }
/* under the tick, in line with its words */
.pg-cases .cs-sub { display: grid; grid-template-columns: 18px minmax(0, 1fr);
  gap: 0 var(--s2); margin: var(--s1) 0 var(--s5); }
.pg-cases .cs-sub > * { grid-column: 2; }
.pg-cases .cs-sub > small { display: block; margin: 0 0 var(--s3); }
.pg-cases .cs-two { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 0 var(--s3); }
.pg-cases .cs-two input { min-width: 0; }
.pg-cases .cs-two + .cs-wrong { margin: calc(-1 * var(--s1)) 0 var(--s4); }
.pg-cases .cs-keep { display: grid; grid-template-columns: 16px minmax(0, 1fr);
  gap: 0 var(--s2); }
.pg-cases .cs-keep svg.i { translate: 0 3px; }
.pg-cases .cs-keep p { margin: 0; }
.pg-cases button .cs-off { display: none; }
@supports selector(:has(*)) {
  .pg-cases .cs-if { display: none; }
  .pg-cases .cs-form:has(input[name=encrypt]:checked) .cs-off,
  .pg-cases .cs-form:has(input[name=encrypt]:not(:checked)) .cs-on { display: none; }
  .pg-cases .cs-form:has(input[name=encrypt]:not(:checked)) button .cs-off { display: inline; }
  .pg-cases .cs-form:has(input[name=encrypt]:not(:checked)) button.primary {
    background: var(--surface); border-color: var(--line-strong); color: var(--ink);
    font-weight: 600; }
  .pg-cases .cs-form:has(input[name=encrypt]:not(:checked)) button.primary:hover {
    background: var(--well); }
}
.pg-cases .cs-side { padding: var(--s5) 0 0; }
.pg-cases .cs-side h2 { margin: 0 0 var(--s3); }
.pg-cases .cs-side h2:not(:first-child) { margin-top: var(--s6); }
.pg-cases .cs-side :is(ul, ol) { margin: 0; padding: 0; list-style: none; }
.pg-cases .cs-ready li { margin: 0 0 var(--s3); }
.pg-cases .cs-ready li:last-child { margin: 0; }
.pg-cases .cs-ready small { display: block; }
.pg-cases .cs-steps li { display: grid; grid-template-columns: 24px 152px minmax(0, 1fr);
  gap: 0 var(--s3); align-items: baseline; max-width: none; margin: 0 0 var(--s1); }
.pg-cases .cs-steps b { font-weight: 500; }
/* the audit stands between the set-up and the review */
.pg-cases .cs-steps li:nth-child(5) { margin-bottom: var(--s4); }

/* The enter-your-name form of Case overview, Add a claim and the set-up page: one card, the words
   then the field and its button on one line */
form.nameform { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s2) var(--s4);
  margin: 0 0 var(--s5); }
.pg-overview > form.nameform, .pg-newclaim > form.nameform {
  padding: var(--s3) var(--s4); background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius); }
form.nameform p { margin: 0; color: var(--muted); }
form.nameform p strong { color: var(--ink); }
form.nameform .row { display: flex; flex: 1 1 320px; align-items: center; gap: var(--s2); }
form.nameform .row input { flex: 0 1 280px; min-width: 0; }
form.nameform .row button { margin: 0; }

/* The error page: what went wrong, and one way back */
.pg-error { max-width: 560px; margin-top: var(--s7); padding: var(--s6);
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); }
.pg-error form.box { margin: 0 0 var(--s4); }
.pg-error form.box .muted { display: block; margin-top: var(--s2); white-space: normal;
  font-size: var(--t1); line-height: var(--l1); }
.pg-error h1 { font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted);
  margin: 0 0 var(--s2); font-variant-numeric: tabular-nums; }
.pg-error p.lede { font: 600 var(--t4)/var(--l4) var(--sans); color: var(--ink);
  margin: 0 0 var(--s5); }
.pg-error p.lede::first-letter { text-transform: uppercase; }
.pg-error .actions { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s2) var(--s5); margin: 0; }

@media (max-width: 1080px) {
  .pg-cases .cs-steps li { grid-template-columns: 24px minmax(0, 1fr); margin: 0 0 var(--s2); }
  .pg-cases .cs-steps small { grid-column: 2; }
}
@media (max-width: 960px) {
  .pg-cases .cs-start { grid-template-columns: minmax(0, 1fr); gap: var(--s5); }
  .pg-cases .cs-side { padding: 0; }
  .pg-cases .cs-form { max-width: 560px; }
}
@media (max-width: 820px) {
  .pg-cases .cs-row { grid-template-columns: minmax(0, 1fr); padding: var(--s4); }
  .pg-cases .cs-row > :is(a.button, .cs-open) { justify-self: start; }
  .pg-cases .cs-unlock { width: 100%; max-width: 416px; }
  .pg-cases .cs-who { grid-template-columns: minmax(0, 1fr); padding: var(--s4); }
  .pg-cases .cs-put { width: 100%; }
}
@media (max-width: 600px) {
  .pg-cases :is(.cs-row, .cs-put, .cs-form) :is(a.button, button:not(.vh)) { min-height: 44px; }
  .pg-cases :is(.cs-open, .cs-form) button:not(.vh) { width: 100%; }
  .pg-cases .cs-row > :is(a.button, .cs-open) { justify-self: stretch; }
  .pg-cases .cs-unlock { grid-template-columns: minmax(0, 1fr); max-width: none; }
  .pg-cases :is(.cs-unlock, .cs-who) input { height: 44px; }
  .pg-cases .cs-unlock button:not(.vh) { order: 1; margin-top: var(--s1); }
  .pg-cases .cs-help { order: 2; margin-top: var(--s1); }
  .pg-cases .cs-sub { display: block; margin-bottom: var(--s4); }
  .pg-cases .cs-two { grid-template-columns: minmax(0, 1fr); }
  .pg-error { margin-top: var(--s4); padding: var(--s5) var(--s4); }
  .pg-overview > form.nameform, .pg-newclaim > form.nameform { padding: var(--s4); }
  main > div > form.nameform .row { flex: 1 1 100%; flex-wrap: wrap; }
  main > div > form.nameform .row input { flex: 1 1 160px; width: auto; }
  main > div > form.nameform .row button { flex: 1 1 auto; }
}
"""

"""Help (/help), and the cards of the Account page, which stand on the same class.

This page's own CSS, scoped to its markup (see ui/css/__init__.py). Its head, folds, cards and
notices are the shared parts (ui/css/parts.py). What is its own: Find beside the title, the
questions with the nine steps in a column that stays in view, the words with their meanings, and
the three steps of reporting a problem.
"""

CSS = """
/* Account while sign-in is on (ui/account_page.py): each section a white card at a reading
   width */
.pg-help:has(> section.hs), main:has(> .pg-help > section.hs) > .banner { max-width: 760px; }
.pg-help section.hs { margin: 0 0 var(--s4); padding: var(--s5); background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius); }
.pg-help section.hs > :last-child { margin-bottom: 0; }
.pg-help section.hs p.actions { display: flex; flex-wrap: wrap; gap: var(--s2); }
.pg-help section.hs p.actions button { margin: 0; }
.pg-help section.hs .flash { max-width: none; }
.pg-help section.hs h2 { margin: 0 0 var(--s2); }

/* Help's top: Find at the right of the title, with the way to the page's other parts under it */
.pg-help .hlp-seek { display: grid; justify-items: end; gap: var(--s2); }
.pg-help .hlp-on { display: flex; flex-wrap: wrap; gap: var(--s1) var(--s4);
  font: 500 var(--t1)/var(--l1) var(--sans); }

/* the questions, and beside them the nine steps, which stay in view while the answers are read */
.pg-help .hlp-top { display: grid; grid-template-columns: minmax(0, 1fr) 400px; gap: var(--s6);
  align-items: start; }
.pg-help .hlp-top h2 { margin: var(--s6) 0 var(--s3); }
.pg-help .hlp-top > div > h2:first-child { margin-top: 0; }
.pg-help .hlp-stay { position: sticky; top: calc(var(--top) + var(--s4)); }
/* an answer's links, and an answer that is a list of names */
.pg-help .hlp-go { display: flex; flex-wrap: wrap; gap: var(--s1) var(--s4); font-weight: 500; }
.pg-help .hlp-pairs { display: grid; grid-template-columns: max-content minmax(0, 1fr);
  gap: var(--s2) var(--s4); margin: 0 0 var(--s3); }
.pg-help .hlp-pairs dt { font-weight: 600; }
.pg-help .hlp-pairs dt a { font-weight: 500; }
.pg-help .hlp-pairs dd { margin: 0; }
/* the steps: the whole row is the link, and the case's own step is lit */
.pg-help .hlp-steps { margin: 0; padding: 0; list-style: none; background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius); }
.pg-help .hlp-steps li { position: relative; display: grid;
  grid-template-columns: 24px minmax(0, 1fr); gap: 0 var(--s3); max-width: none; margin: 0;
  padding: var(--s2) var(--s4); border-top: 1px solid var(--line); }
.pg-help .hlp-steps li:first-child { border-top: 0;
  border-radius: var(--radius) var(--radius) 0 0; }
.pg-help .hlp-steps li:last-child { border-radius: 0 0 var(--radius) var(--radius); }
.pg-help .hlp-steps li:has(a):hover { background: var(--paper); }
.pg-help .hlp-steps li[aria-current] { background: var(--accent-wash); }
.pg-help .hlp-steps b { font-weight: 600; }
.pg-help .hlp-steps p { margin: 0; font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }
.pg-help .hlp-steps li[aria-current] p { color: var(--ink); }
.pg-help .hlp-steps a { color: var(--ink); text-decoration: none; }
.pg-help .hlp-steps a::after { content: ""; position: absolute; inset: 0;
  border-radius: var(--radius); }

/* the words: a group's title with the words in it while it is shut, then each word at the left
   and what it means at the right */
.pg-help .hlp-sec { margin-top: var(--s7); }
.pg-help .hlp-g { flex: 1; display: grid; grid-template-columns: 240px minmax(0, 1fr);
  gap: 0 var(--s5); align-items: baseline; }
.pg-help .hlp-g b { font-weight: 600; }
.pg-help details[open] > summary .hlp-g small { display: none; }
.pg-help .hlp-in { max-width: none; margin: 0 0 var(--s3); }
.pg-help .hlp-words { margin: 0; }
.pg-help .hlp-words > div { display: grid; grid-template-columns: 240px minmax(0, 1fr);
  gap: 0 var(--s5); padding: var(--s2) 0; border-top: 1px solid var(--line); }
.pg-help .hlp-bare > div:first-child { padding-top: 0; border-top: 0; }
.pg-help .hlp-words dt { font-weight: 600; overflow-wrap: anywhere; }
.pg-help .hlp-words dt small { display: block; font-weight: 400; }
.pg-help .hlp-words dt .verdict { align-items: flex-start; gap: var(--s2);
  font: 600 var(--t2)/var(--l2) var(--sans); }
.pg-help .hlp-words dt .verdict svg.i { translate: 0 3px; }
/* a word with no mark lines up with the words beside the marks */
.pg-help .hlp-words:has(.k-plain) dt:not(.k-plain), .pg-help .hlp-words .k-plain small {
  padding-left: var(--s5); }
.pg-help .hlp-words dd { max-width: none; margin: 0; }
.pg-help .hlp-words > div:target { outline: 0; background: var(--accent-wash); }

/* two columns: reporting a problem, and what Mabillon does and does not do */
.pg-help .hlp-two { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: var(--s4) var(--s6); }
.pg-help .hlp-two h3 { margin: 0 0 var(--s2); }
.pg-help .hlp-two :is(ul, p) + h3 { margin-top: var(--s4); }
/* the three steps, numbered because the order matters */
.pg-help .hlp-do { margin: 0; padding: 0; list-style: none; counter-reset: do; }
.pg-help .hlp-do > li { counter-increment: do; display: grid;
  grid-template-columns: var(--s5) minmax(0, 1fr); align-items: baseline; margin: 0 0 var(--s4); }
.pg-help .hlp-do > li::before { content: counter(do) "."; color: var(--muted);
  font-variant-numeric: tabular-nums; }
.pg-help .hlp-do p { margin: 0; }
.pg-help .hlp-do a.button { margin: 0; }
.pg-help .hlp-do a.button + p { margin-top: var(--s2); }
.pg-help .hlp-file { max-height: 360px; overflow: auto; margin: 0; padding: var(--s3);
  font: 400 var(--t1)/var(--l1) var(--mono); background: var(--paper);
  border: 1px solid var(--line); border-radius: var(--radius); }
/* the address is one piece, so a double click takes all of it */
.pg-help .hlp-addr { -webkit-user-select: all; user-select: all; }
/* a pilot's flags as counts: the name, and the button beside it */
.pg-help .hlp-pilot { display: flex; flex-wrap: wrap; align-items: end; gap: var(--s2) var(--s3);
  margin: 0 0 var(--s2); }
.pg-help .hlp-pilot label { display: grid; gap: var(--s1); margin: 0;
  font: 500 var(--t1)/var(--l1) var(--sans); }
.pg-help .hlp-pilot :is(input, button) { margin: 0; }

@media (max-width: 960px) {
  .pg-help .hlp-top { grid-template-columns: minmax(0, 1fr); }
  .pg-help .hlp-stay { position: static; }
}
@media (max-width: 600px) {
  .pg-help section.hs { padding: var(--s4); }
  .pg-help .hlp-seek { flex: 1 0 100%; justify-items: stretch; gap: 0; }
  .pg-help .hlp-on a { display: inline-flex; align-items: center; min-height: 44px; }
  /* Find's button fills its field; a page's head would make it taller than that */
  .pg-help .hlp-seek button:not(.vh) { min-height: 0; }
  .pg-help :is(.hlp-do a.button, .hlp-pilot button:not(.vh)) { min-height: 44px; }
  .pg-help :is(.hlp-g, .hlp-words > div, .hlp-two, .hlp-pairs) {
    grid-template-columns: minmax(0, 1fr); }
  .pg-help .hlp-pairs { gap: 0; }
  .pg-help .hlp-pairs dd { margin-bottom: var(--s2); }
  .pg-help .hlp-steps li { padding: var(--s3) var(--s4); }
  .pg-help .hlp-words:has(.k-plain) dt:not(.k-plain) { padding-left: 0; }
  .pg-help .hlp-pilot, .pg-help .hlp-pilot :is(label, button:not(.vh)) { width: 100%; }
}
@media print {
  main:has(> .pg-help) { padding-bottom: 0; }
  .pg-help :is(.hlp-seek, .hlp-go, .hlp-pilot) { display: none; }
  .pg-help h2 { break-after: avoid; }
  .pg-help > h2 { margin-top: var(--s5); }
  .pg-help :is(.hlp-words > div, .hlp-steps li) { break-inside: avoid; }
  .pg-help .hlp-words > div { padding: var(--s1) 0; }
  .pg-help .hlp-words, .pg-help .hlp-words dt .verdict { font-size: var(--t1);
    line-height: var(--l1); }
}
"""

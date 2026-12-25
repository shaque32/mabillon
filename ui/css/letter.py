"""Request letter (/request-letter): the letter on its sheet at the left, why to ask, what happens
next and the claims it bears on at the right. Rules here are scoped to .pg-letter, with the prefix
rl-; the shared parts are in ui/css/parts.py. On paper only the letter prints.
"""

CSS = """
.pg-letter .rl-quiet { margin: var(--s2) 0 0; max-width: none; font-size: var(--t1);
  line-height: var(--l1); color: var(--muted); }
.pg-letter .k-limit { margin: var(--s3) 0 0; }
.pg-letter .rl-cols { display: grid; grid-template-columns: minmax(0, 1fr) 320px;
  grid-template-rows: auto 1fr; gap: var(--s6); align-items: start; }
.pg-letter .rl-letter { grid-column: 1; grid-row: 1 / span 2; min-width: 0; }
.pg-letter .rl-side { grid-column: 2; min-width: 0; }
.pg-letter .rl-side h2 { margin: 0 0 var(--s2); }
.pg-letter .rl-side p { margin: 0; overflow-wrap: anywhere; }
.pg-letter .rl-side small { display: block; }
.pg-letter .rl-now section + section { margin-top: var(--s6); }

/* the sheet holds the letter's words and nothing else, but for a tag on each note that must go */
.pg-letter .rl-paper { background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--radius); }
.pg-letter .rl-text { padding: var(--s6) var(--s7); }
.pg-letter .rl-text > * { margin: 0 0 var(--s4); }
.pg-letter .rl-text > :last-child { margin-bottom: 0; }
.pg-letter .rl-text p { max-width: none; }
.pg-letter .rl-lines { font-size: inherit; line-height: var(--l4); }
.pg-letter .rl-re { font-weight: 600; }
/* the numbers and the names of facts are the letter's own characters, so copying the page copies
   the letter */
.pg-letter .rl-req p, .pg-letter .rl-files p { padding-left: var(--s5);
  overflow-wrap: anywhere; }
.pg-letter .rl-req p, .pg-letter .rl-fn { text-indent: calc(-1 * var(--s5)); }
.pg-letter .rl-n { display: inline-block; width: var(--s5); text-indent: 0; white-space: pre; }
.pg-letter .rl-req p { margin: 0 0 var(--s2); }
.pg-letter .rl-files > div { margin: 0 0 var(--s4); }
.pg-letter .rl-files > div:last-child, .pg-letter .rl-req p:last-child { margin-bottom: 0; }
.pg-letter .rl-files p { margin: 0; }
.pg-letter .rl-files .rl-fn { margin: 0 0 var(--s1); font-weight: 600; }
.pg-letter .rl-fact { font-size: var(--t1); line-height: var(--l1); }
/* a long value goes on under itself, not under its name; a hash takes a line of its own */
.pg-letter .rl-lab { display: inline-block; min-width: 176px; color: var(--muted); }
.pg-letter .rl-val { display: inline-block; max-width: calc(100% - 180px); vertical-align: top; }
.pg-letter .rl-sha .rl-val { max-width: none; font: 400 var(--t1)/var(--l1) var(--mono); }
/* a blank for the lawyer: its brackets stay, its dashed edge finds it, and it is not a link */
.pg-letter .rl-blank { padding: 0 var(--s1); background: var(--accent-wash);
  border: 1px dashed var(--accent); border-radius: var(--radius-s); font-weight: 400; }
/* a note of Mabillon's, across the sheet from edge to edge: no part of the letter */
.pg-letter .rl-slip { padding: var(--s3) var(--s7); background: var(--well);
  border: 0 solid var(--line); border-bottom-width: 1px;
  border-radius: var(--radius) var(--radius) 0 0; font-size: var(--t1); line-height: var(--l1); }
.pg-letter .rl-slip.mid { border-top-width: 1px; border-radius: 0; }
.pg-letter .rl-slip.end { border-width: 1px 0 0;
  border-radius: 0 0 var(--radius) var(--radius); }
.pg-letter .rl-slip p { margin: 0; max-width: none; color: var(--muted);
  overflow-wrap: anywhere; }
.pg-letter .rl-tag { display: block; font-weight: 600; }

/* what the examiner does with it */
.pg-letter .rl-steps { margin: 0; padding: 0; list-style: none; }
.pg-letter .rl-steps li { display: grid; grid-template-columns: 24px minmax(0, 1fr);
  gap: 0 var(--s3); margin: 0 0 var(--s4); }
.pg-letter .rl-steps li:last-child { margin-bottom: 0; }
.pg-letter .rl-steps li p { font-weight: 600; }
.pg-letter .rl-steps details { margin: var(--s1) 0 0; font-size: var(--t1);
  line-height: var(--l1); }
.pg-letter .rl-steps details p { margin: 0 0 var(--s2); font-weight: 400; }

/* the claims more records could change */
.pg-letter .rl-claims { margin: 0; padding: 0; list-style: none; }
.pg-letter .rl-claims li { margin: 0; padding: var(--s3) 0; border-top: 1px solid var(--line); }
.pg-letter .rl-claims li:last-child { border-bottom: 1px solid var(--line); }
.pg-letter .rl-id { display: flex; flex-wrap: wrap; align-items: center; gap: 0 var(--s3);
  font-weight: 600; }
.pg-letter .rl-claims small { margin-top: var(--s1); }
.pg-letter .rl-more { margin: var(--s2) 0 0; }
.pg-letter .rl-side .rl-quiet { margin: var(--s3) 0 0; }

@media (max-width: 960px) {
  .pg-letter .rl-cols { grid-template-columns: minmax(0, 1fr); grid-template-rows: none; }
  .pg-letter .rl-side, .pg-letter .rl-letter { grid-column: 1; grid-row: auto; }
}
@media (max-width: 600px) {
  .pg-letter .rl-save { flex: 1 0 100%; }
  .pg-letter .rl-text { padding: var(--s5) var(--s4); }
  .pg-letter .rl-slip { padding: var(--s3) var(--s4); }
  .pg-letter .rl-lab, .pg-letter .rl-fact:not(.rl-sha) .rl-val { display: inline; }
}
@media print {
  body:has(.pg-letter) > header.top, main:has(> .pg-letter) > .flash,
  main:has(> .pg-letter) > #formats, .pg-letter .k-head, .pg-letter .rl-side,
  .pg-letter .rl-tag, .pg-letter .rl-quiet { display: none; }
  main:has(> .pg-letter) { max-width: none; padding: 0; }
  .pg-letter .rl-cols { display: block; }
  .pg-letter .rl-paper { border: 0; }
  .pg-letter .rl-text, .pg-letter .rl-slip { padding: var(--s2) 0; background: none;
    border: 0; }
  .pg-letter .rl-text > :has(+ .rl-files) { break-after: avoid; }
  .pg-letter .rl-files > div, .pg-letter .rl-req p { break-inside: avoid; }
}
"""

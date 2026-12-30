"""Settings (/account): one sheet with the name, where the AI runs and its key (and sign-in while
it is on), and beside it the facts you only look up. The page's head, its fields and its two
columns are the shared parts (ui/css/parts.py); this module holds only what no other page draws,
scoped to .pg-settings.
"""

CSS = """
/* one sheet, one subject after another */
.pg-settings .st-sheet { background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--radius); }
.pg-settings .st-sheet > section { padding: var(--s5); border-top: 1px solid var(--line); }
.pg-settings .st-sheet > section:first-child { border-top: 0; }
.pg-settings .st-sheet > section > :last-child { margin-bottom: 0; }
/* a subject and how it stands, on one line */
.pg-settings .st-h { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 var(--s3);
  margin: 0 0 var(--s2); }
.pg-settings .st-h h2 { margin: 0; }
.pg-settings .st-h span { color: var(--muted); }
/* a field and its button, on one line */
.pg-settings .st-line { display: flex; gap: var(--s2); }
.pg-settings .st-line input { flex: 1 1 200px; }
.pg-settings .st-line button { flex: none; }
/* two or three short facts: what it is at the left, the words at the right */
.pg-settings .st-facts { display: grid; grid-template-columns: max-content minmax(0, 1fr);
  gap: var(--s1) var(--s5); margin: 0 0 var(--s4); }
.pg-settings .st-facts dt { color: var(--muted); }
.pg-settings .st-facts dd { margin: 0; overflow-wrap: anywhere; }
.pg-settings .st-facts.reads dd { font-weight: 500; }
.pg-settings .st-facts.long { gap: var(--s4) var(--s5); }
.pg-settings .st-facts.long dt { color: var(--ink); font-weight: 500; }
.pg-settings .st-facts code { white-space: nowrap; }
/* a name goes to the next line whole, and breaks only when it is longer than a line */
.pg-settings .st-who { display: inline-block; max-width: 100%; }
.pg-settings .st-whole { white-space: nowrap; }
.pg-settings .st-steps { margin: 0 0 var(--s5); padding-left: var(--s5); }
.pg-settings .st-steps li { margin: 0 0 var(--s1); }
/* what is wrong with the file the key is saved in, above the forms */
.pg-settings .st-wrong { margin: 0 0 var(--s4); }
.pg-settings .st-fold { margin: 0 0 var(--s3); }
.pg-settings .st-fold > summary { font-weight: 500; }
.pg-settings .st-fold[open] > summary { margin-bottom: var(--s3); }
.pg-settings .st-fold > :last-child { margin-bottom: 0; }
/* what this copy is, beside the sheet: looked up, never pressed */
.pg-settings .st-side { padding: var(--s5) 0; }
.pg-settings .st-side dl { margin: 0; }
.pg-settings .st-side dt { margin: 0 0 var(--s1); font-weight: 600; }
.pg-settings .st-side dd { margin: 0 0 var(--s5); color: var(--muted); }
.pg-settings .st-side dd b { display: block; font-weight: 400; color: var(--ink); }
.pg-settings .st-side a { white-space: nowrap; }
.pg-settings .st-side .st-path { font: 400 var(--t1)/var(--l1) var(--mono); line-height: inherit;
  overflow-wrap: anywhere; -webkit-user-select: all; user-select: all; }
/* the key to a name that a message writes as a number (core/report/record_names.py) */
.pg-settings + .names-here { margin-top: var(--s5); }
@media (max-width: 960px) { .pg-settings .st-side { padding: 0; } }
@media (max-width: 600px) {
  .pg-settings .st-sheet > section { padding: var(--s4); }
  .pg-settings .st-line input { height: 44px; }
  .pg-settings .st-sheet button:not(.vh) { min-height: 44px; }
  .pg-settings .st-facts.long { grid-template-columns: minmax(0, 1fr); gap: 0; }
  .pg-settings .st-facts.long dd { margin: 0 0 var(--s3); }
}
"""

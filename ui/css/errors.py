"""The pages that say what went wrong, what is safe and the way on (ui/error_pages.py). Their head,
their find box and their folds are the shared parts (ui/css/parts.py); this module holds the rows
under them, the steps and what was typed, scoped to .pg-errors.
"""

CSS = """
.pg-errors .er-h { margin: var(--s6) 0 var(--s3); }
/* an address, a path or a name with no space in it breaks rather than widen the page */
.pg-errors .er-long { overflow-wrap: anywhere; }
.pg-errors .er-at { max-width: 760px; margin: var(--s2) 0 0; }

/* the situation at the left, what to do in it at the right */
.pg-errors .er-rows, .pg-errors .er-steps { max-width: 760px; margin: 0; padding: 0;
  list-style: none; background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--radius); }
.pg-errors .er-rows li { display: grid; grid-template-columns: 200px minmax(0, 1fr);
  gap: var(--s1) var(--s5); align-items: baseline; max-width: none; margin: 0;
  padding: var(--s4) var(--s5); border-top: 1px solid var(--line); }
.pg-errors .er-rows li:has(form) { align-items: center; }
.pg-errors .er-rows h3 { margin: 0; }
.pg-errors .er-rows p { max-width: none; margin: 0; }
.pg-errors .er-rows p a { white-space: nowrap; }
.pg-errors .er-end { max-width: 760px; margin: var(--s4) 0 0; }

/* what to do about an error, in order, with the button of a step at its right */
.pg-errors .er-steps li { display: grid; grid-template-columns: 24px minmax(0, 1fr) auto;
  gap: var(--s1) var(--s4); align-items: start; max-width: none; margin: 0;
  padding: var(--s4) var(--s5); border-top: 1px solid var(--line); }
.pg-errors .er-steps h3 { margin: 0; overflow-wrap: anywhere; }
.pg-errors .er-steps p { max-width: 60ch; margin: var(--s1) 0 0; }
.pg-errors .er-steps a.button { margin: 0; }
.pg-errors .er-rows li:first-child, .pg-errors .er-steps li:first-child { border-top: 0; }

/* what was typed in a form that was not saved, to copy */
.pg-errors .er-kept { display: grid; gap: var(--s4); max-width: 760px; margin: var(--s6) 0 0;
  padding: var(--s5); background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--radius); }
.pg-errors .er-kept h2 { margin: 0; font: 600 var(--t2)/var(--l2) var(--sans); }
.pg-errors .er-kept > small { margin: calc(-1 * var(--s3)) 0 0; }
.pg-errors .er-box { display: grid; gap: var(--s1); }
.pg-errors .er-box label { font: 600 var(--t2)/var(--l2) var(--sans); }
.pg-errors .er-box small { margin: 0 0 var(--s1); }
.pg-errors .er-box textarea { min-height: 66px; }

/* what a check or the database said, folded */
.pg-errors .er-why { max-width: 760px; margin: var(--s6) 0 0; }

@media (max-width: 600px) {
  .pg-errors .er-rows li { grid-template-columns: minmax(0, 1fr); padding: var(--s3) var(--s4); }
  .pg-errors .er-rows form { display: flex; }
  .pg-errors .er-steps li { grid-template-columns: 24px minmax(0, 1fr);
    gap: var(--s1) var(--s3); padding: var(--s4); }
  .pg-errors .er-steps a.button { grid-column: 2; min-height: 44px; margin-top: var(--s2); }
  .pg-errors .er-kept { padding: var(--s4); }
}
"""

"""Examiner activity (/activity).

The page is the plain page of ui/css/parts.py (one sentence, one card of rows, the rest in rows
and folds at the end). Only what that page has no part for is here.
"""

CSS = """
/* Examiner activity: an address that names nobody, and the name to enter first */
.pg-activity .act-missing { margin: var(--s5) 0 0; }
.pg-activity .act-missing .k-note { margin: 0; }
.pg-activity .act-missing + .pl-say { margin-top: var(--s5); }
.pg-activity form.act-name { margin: var(--s4) 0 0; }
/* a record's place in a file that has no rows is a long path: it wraps, the words keep room */
.pg-activity td.act-place { min-width: 16ch; color: var(--muted); overflow-wrap: anywhere; }
/* a claim's id can be any word an examiner typed */
.pg-activity .act-claims td:first-child { overflow-wrap: anywhere; }

@media (max-width: 600px) {
  .pg-activity :is(.pl-end, .act-name) :is(button:not(.vh), a.button) { min-height: 44px; }
  .pg-activity .act-name input { height: 44px; }
  .pg-activity :is(td.act-when, .act-claims td.act-first, .pl-card th) { white-space: normal; }
  .pg-activity td.act-place { min-width: 12ch; }
}
"""

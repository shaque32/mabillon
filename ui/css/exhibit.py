"""One exhibit (/exhibit) and one of its lines (/exhibit/match). Both are plain pages, made of the
shared parts (ui/css/parts.py, .pl-) and of what they share with Quoted messages
(ui/css/selection.py); this module holds only the ways to change an exhibit.
"""

CSS = """
/* what the last search did not take in, under the finding */
.pg-exhibit .exh-old { margin: var(--s4) 0 0; }
.pg-exhibit .exh-old .exh-go { margin: var(--s3) 0 0; }

/* correct, search again or remove: what each does stands beside it */
.pg-exhibit .exh-go { margin: 0; }
.pg-exhibit .exh-do { display: grid; grid-template-columns: 184px minmax(0, 1fr);
  gap: var(--s2) var(--s4); align-items: center; margin: var(--s4) 0 0; }
.pg-exhibit .exh-do p { margin: 0; color: var(--muted); }
.pg-exhibit .exh-fix > summary { display: block; margin: 0; padding: 0; }
.pg-exhibit .exh-fix > summary::before { content: none; }
.pg-exhibit .exh-fix > summary:hover { background: none; }
.pg-exhibit .exh-fix > summary > span { color: var(--accent); text-decoration: underline 1px;
  text-underline-offset: 0.2em; }
.pg-exhibit .exh-form { max-width: var(--measure); margin: var(--s4) 0 var(--s5); }
.pg-exhibit .exh-why { margin: 0 0 var(--s4); }
@media (max-width: 600px) {
  .pg-exhibit .exh-do { grid-template-columns: minmax(0, 1fr); }
}
"""

"""Quoted messages (/selection) and the messages around a quote (/selection/context). Both are
plain pages, made of the shared parts (ui/css/parts.py, .pl-); this module holds only what those do
not: for these two and the two exhibit pages (ui/css/exhibit.py), how long words wrap and how the
rest of a list folds; and the paragraph or the claim a link opened Quoted messages at.
"""

CSS = """
/* a long link, file name or account wraps where it must, and never widens the page; a word of
   usual length stays whole in a narrow column */
:is(.pg-exhibit, .pg-match, .pg-selection, .pg-context)
  :is(h2, p, blockquote, summary, td.f, td.w) { overflow-wrap: anywhere; }
:is(.pg-exhibit, .pg-match, .pg-selection, .pg-context) .pl-list td:not(.no, .r) {
  min-width: 9ch; overflow-wrap: anywhere; }

/* the quotes, or an exhibit's lines, to look at past the first ones (ui/quotes.py look) fold the
   way older messages do in a conversation */
:is(.pg-exhibit, .pg-selection, .pg-context) > details { margin: var(--s4) 0 0; }
:is(.pg-exhibit, .pg-selection, .pg-context) > details > summary { margin: 0; padding: 0;
  color: var(--accent); text-decoration: underline 1px var(--accent-line);
  text-underline-offset: 0.2em; }
:is(.pg-exhibit, .pg-selection, .pg-context) > details > summary::before { content: none; }
:is(.pg-exhibit, .pg-selection, .pg-context) > details > summary:hover { background: none;
  text-decoration-color: var(--accent); }
:is(.pg-exhibit, .pg-selection, .pg-context) > details[open] > summary {
  margin: 0 0 var(--s3); }

/* the paragraph, or the claim's list, that a claim's page linked to */
.pg-selection .pl-list tr:target > td { background: var(--accent-wash); }
.pg-selection .pl-card > details:target > summary { background: var(--accent-wash); }
"""

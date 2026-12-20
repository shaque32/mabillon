"""Help (/help).

This page's own CSS, scoped to its markup (see ui/css/__init__.py).

A row of links to the sections, then the sections divided by a hairline, prose kept under ~70
characters a line. The bug report's full text is folded under "Exactly what the file holds":
every byte stays on the page.
"""

CSS = """
/* Help and Account: each section a white card at a reading width. */
.pg-help, main:has(> .pg-help) > .banner { max-width: 760px; }
.pg-help section.hs { margin: 0 0 var(--s4); padding: var(--s5); background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius-l); box-shadow: var(--shadow-1); }
.pg-help section.hs > :last-child { margin-bottom: 0; }
.pg-help section.hs p.actions { display: flex; flex-wrap: wrap; gap: var(--s2); }
.pg-help section.hs p.actions button { margin: 0; }
.pg-help section.hs .flash { max-width: none; }
/* the row of links to the four sections, under the title */
.pg-help nav.onpage { display: flex; flex-wrap: wrap; gap: var(--s2);
  margin: 0 0 var(--s5); font: 500 var(--t1)/var(--l1) var(--sans); }
.pg-help nav.onpage a { display: inline-flex; align-items: center; min-height: 28px;
  padding: 0 var(--s3); background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: var(--radius-pill); color: var(--ink); text-decoration: none; }
.pg-help nav.onpage a:hover { background: var(--well); }
.pg-help section.hs h2 { margin: 0 0 var(--s2); }
.pg-help section.hs li::marker { color: var(--muted); }
.pg-help section.words dl { display: grid; gap: var(--s1) var(--s5); margin: 0 0 var(--s3);
  grid-template-columns: minmax(0, 14rem) minmax(0, 1fr); }
.pg-help section.words dt { font-weight: 600; }
.pg-help section.words dt, .pg-help section.words dd { padding-top: var(--s2);
  border-top: 1px solid var(--line); }
.pg-help section.words h3 { margin-top: var(--s6); }
.pg-help section.words h2 + h3 { margin-top: var(--s4); }
.pg-help section.words dd { margin: 0; color: var(--muted); }

/* the three steps of sending a bug report, numbered because the order matters */
.pg-help ol.howto { list-style: none; counter-reset: step; margin: var(--s4) 0 var(--s2);
  padding: 0; display: grid; gap: var(--s2); }
.pg-help ol.howto li { counter-increment: step; display: flex; align-items: center;
  flex-wrap: wrap; gap: var(--s1) var(--s2); margin: 0; min-height: var(--control); }
.pg-help ol.howto li { flex-wrap: nowrap; align-items: baseline; }
.pg-help ol.howto li::before { content: counter(step) "."; flex: none; width: var(--s4);
  color: var(--muted); font-variant-numeric: tabular-nums; }

/* the report's text, folded */
.pg-help details.filetext { margin: var(--s2) 0 var(--s4); }
.pg-help pre.bugreport { margin: 0; max-height: 480px; overflow: auto; padding: var(--s3);
  font: 400 var(--t1)/var(--l1) var(--mono); background: var(--paper);
  border: 1px solid var(--line); border-radius: var(--radius-l); scrollbar-width: thin; }

/* what it does and does not, side by side when there is room */
.pg-help .dodont { display: grid; gap: 0 var(--s6);
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); }
.pg-help .dodont h3 { margin-top: var(--s3); }
.pg-help section.about p.muted { font-size: var(--t1); line-height: var(--l1); }

@media (max-width: 600px) {
  .pg-help section.words dl { grid-template-columns: minmax(0, 1fr); gap: 0; }
  .pg-help section.hs { padding: var(--s4); }
  .pg-help section.words dd { margin: 0 0 var(--s2); padding-top: 0; border-top: 0; }
  .pg-help pre.bugreport { max-height: 360px; }
}
"""

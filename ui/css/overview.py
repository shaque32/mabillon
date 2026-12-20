"""Case overview (/).

This page's own CSS, scoped to its markup (see ui/css/__init__.py): the notices (.ov-notices),
then the page body (.pg-overview). One column, as wide as the status strip, so the notices, the
status, the set-up rows and the record line up on one left and one right edge. The set-up is
one card of rows; the record is another, its one line on top and its two folds as the rows under
it, so the run ids, versions and hashes stay present but quiet.
"""

CSS = """
/* The case page: its name, what waits on you, then the set-up and the record as cards of
   rows. The notices above are the shared one-line notices (ui/theme.py). */
.ov-notices, main:has(> .pg-overview) > .banner { max-width: 880px; }
.ov-notices { margin: 0 0 var(--s4); }
.ov-notices .banner details > p { margin-left: var(--s4); }
.pg-overview { max-width: 880px; }

/* what waits on you: one card. The page's one solid button at the left, then each verdict's
   count as on Claims: the number in the serif, the verdict's mark and its name. */
.pg-overview .casestatus { display: flex; flex-wrap: wrap; align-items: center;
  justify-content: space-between; gap: var(--s4) var(--s6); margin: 0 0 var(--s5);
  padding: var(--s5); background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--radius-l); box-shadow: var(--shadow-1); }
.pg-overview .casestatus > a.button { min-height: 40px; padding: 0 var(--s5); }
.pg-overview .casestatus .findings { display: flex; flex-wrap: wrap; gap: var(--s2) var(--s6);
  list-style: none; padding: 0; margin: 0; }
.pg-overview .casestatus .findings li { margin: 0; }
.pg-overview .casestatus .findings a { display: inline-flex; align-items: baseline;
  gap: var(--s3); color: var(--ink); text-decoration: none; }
.pg-overview .casestatus .findings .name { display: inline-flex; align-items: center;
  gap: var(--s2); font-weight: 600; }
.pg-overview .casestatus .findings a:hover .name { text-decoration: underline 1px var(--muted);
  text-underline-offset: 0.2em; }
.pg-overview .casestatus .findings b { order: -1; font: 400 var(--t4)/var(--l4) var(--serif); }
.pg-overview .casestatus .findings .name::before { content: ""; width: 12px;
  height: 12px; border-radius: 50%; border: 2px solid var(--muted); }
.pg-overview .casestatus .findings .t-con::before { background: var(--signal);
  border-color: var(--signal); }
.pg-overview .casestatus .findings .t-sup::before { border-color: var(--ink); }
/* the Supported mark follows the weakest supported claim, as on Claims (ui/css/claims.py):
   an ink ring unless _case_status marks the list sup-earned (green ring) or sup-confirmed
   (solid green, an expert confirmed every one). The counts on this page stay ink for every
   finding, Contradicted included: only the marks carry color here. */
.pg-overview .casestatus .findings.sup-earned .t-sup::before { border-color: var(--support); }
.pg-overview .casestatus .findings.sup-confirmed .t-sup::before {
  background: var(--support); border-color: var(--support); }
.pg-overview .casestatus .verdict { margin: 0; }
.pg-overview #withheld { margin: 0 0 var(--s4); }
.pg-overview #withheld ul { margin: var(--s1) 0 0; }

/* case setup and the record: rows with the label on the left */
.pg-overview ul.setuplist li { display: grid; grid-template-columns: 240px minmax(0, 1fr);
  gap: 0 var(--s5); align-items: baseline; }
.pg-overview .ov-dev { min-width: 0; }
.pg-overview .ov-dev:not(:has(b)) { font-weight: 600; }
.pg-overview .ov-dev .src { display: block; font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); font-weight: 400; }
.pg-overview .ov-who { min-width: 0; }
.pg-overview .ov-none { color: var(--muted); }
.pg-overview .ov-head { display: flex; align-items: baseline; justify-content: space-between;
  margin: var(--s7) 0 var(--s3); }
.pg-overview .ov-head a { font: 500 var(--t1)/var(--l1) var(--sans); }
.pg-overview .rec-line, .pg-overview details.custody { box-shadow: var(--shadow-1); }
.pg-overview details.custody > summary { color: var(--muted); }
.pg-overview details.custody > summary:hover, .pg-overview details.custody[open] > summary {
  color: var(--ink); }
.pg-overview .ov-head h2 { margin: 0; }
.pg-overview dl.record { grid-template-columns: calc(240px + var(--s5)) minmax(0, 1fr); gap: 0;
  margin: 0; border-top: 1px solid var(--line); }
.pg-overview dl.record dt, .pg-overview dl.record dd { padding: var(--s2) 0; max-width: none;
  border-bottom: 1px solid var(--line); }

/* the record in one line; the run id, its stored start and the versions are in the fold */
.pg-overview .rec-line { margin: 0; padding: var(--s3) var(--s4); max-width: none;
  background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--radius-l) var(--radius-l) 0 0; }
.pg-overview details.custody dl.record { border-top: 0; margin: var(--s1) 0 0; }
.pg-overview details.custody dl.record dt:last-of-type,
.pg-overview details.custody dl.record dd:last-of-type { border-bottom: 0; }

/* the folds under the record: its details, chain of custody and the reviewer */
.pg-overview details.custody { margin: 0; padding: var(--s2) var(--s4);
  background: var(--surface); border: 1px solid var(--line); border-top: 0; }
.pg-overview details.custody:last-child { border-radius: 0 0 var(--radius-l) var(--radius-l); }
.pg-overview details.custody[open] { overflow-x: auto; }
.pg-overview details.custody h2 { font: 600 var(--t2)/var(--l2) var(--sans);
  margin: var(--s4) 0 var(--s1); }
.pg-overview details.custody table { margin: 0 0 var(--s2); font-size: var(--t1);
  line-height: var(--l1); }
.pg-overview details.custody td { overflow-wrap: normal; }
.pg-overview details.custody td:nth-child(2), .pg-overview details.custody td:nth-child(3),
.pg-overview details.custody td:nth-child(4), .pg-overview details.custody td:nth-child(7) {
  white-space: nowrap; }
.pg-overview details.custody td.mono { min-width: 16ch; overflow-wrap: anywhere; }
.pg-overview details.custody form.box { display: flex; flex-wrap: wrap; gap: var(--s2);
  align-items: center; margin: var(--s2) 0 var(--s1); }
.pg-overview details.custody form.box input[type=text] { max-width: 280px; }

@media (max-width: 640px) {
  .pg-overview .casestatus { padding: var(--s4); }
  .pg-overview .casestatus > a.button { flex: 1 1 100%; min-height: 44px; }
  .pg-overview ul.setuplist li { grid-template-columns: minmax(0, 1fr); }
  .pg-overview dl.record { grid-template-columns: minmax(0, 1fr); }
  .pg-overview dl.record dt { border-bottom: 0; padding-bottom: 0; }
  .pg-overview dl.record dd { margin: 0; padding-top: 0; }
}
"""

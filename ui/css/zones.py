"""The question about each phone's time zone (ui/zone_question.py), on Set up and run and on Case
overview: a phone to a row, with its three answers alike and beside them the one button, or with
the answer given.
"""

CSS = """
.zone-question { margin: 0; }
/* on Set up it stands over the files, or under them */
.pg-setup .zone-question + .su-step, .pg-setup .su-step + .zone-question { margin: var(--s5) 0 0; }
.pg-setup .zone-question > .k-gh { margin: 0 0 var(--s3); }
.zq-list { background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--radius); }
.zone-phone { padding: var(--s4) var(--s5); border-top: 1px solid var(--line);
  scroll-margin-top: calc(var(--top) + var(--s4)); }
.zone-phone:first-child { border-top: 0; }
.zone-phone p { max-width: none; margin: 0; }
.zq-phone { font-size: var(--t1); line-height: var(--l1); color: var(--muted);
  overflow-wrap: anywhere; }
.zq-phone b { font-weight: 600; color: var(--ink); }
.zone-phone .zq-ask { margin: var(--s1) 0 0; font: 600 var(--t2)/var(--l2) var(--sans);
  overflow-wrap: anywhere; }
/* once it is answered, the answer leads */
.zone-phone:has(> .zone-answer) .zq-ask { font-weight: 400; color: var(--muted); }
.zq-form { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s2) var(--s3);
  margin: var(--s3) 0 0; }
/* the three answers: one size, that of the longest, in their order */
.zone-question .zq-pick { display: inline-grid; grid-template-columns: repeat(3, 1fr);
  margin: 0; }
.zq-form button { margin: 0; }
.zone-answer { overflow-wrap: anywhere; }
.zone-phone .k-limit { margin: var(--s1) 0 0; }
.zq-change { margin: var(--s2) 0 0; }
.zq-change > summary { font-size: var(--t1); line-height: var(--l1); color: var(--muted); }
.zq-change > p { font-size: var(--t1); line-height: var(--l1); }
.zone-phone .zq-wait { margin: var(--s2) 0 0; font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }

@media (max-width: 1200px) {
  .pg-setup .zq-pick { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 860px) {
  .zone-question .zq-pick { display: grid; flex: 1 0 100%;
    grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 600px) {
  .zone-phone { padding: var(--s4); }
  .zq-form button:not(.vh) { flex: 1 0 100%; min-height: 44px; }
}
"""

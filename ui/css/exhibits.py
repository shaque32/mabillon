"""Exhibits (/exhibits): the list and the form that adds one, under .pg-exhibits with the prefix
exb-.

Every value comes from the tokens in ui/theme.py; the shared parts are in ui/css/parts.py.
"""

CSS = """
/* ---- Exhibits: the list at the left, the form that adds one at the right */
/* an exhibit in the list: its name, what was found, why to open it, where it is cited. Its one
   link spans the row */
.pg-exhibits .exb-row { position: relative; margin: 0; max-width: none;
  padding: var(--s4) var(--s5); border-top: 1px solid var(--line); }
.pg-exhibits .exb-row:first-child { padding-top: var(--s5); border-top: 0;
  border-radius: var(--radius) var(--radius) 0 0; }
.pg-exhibits .exb-row:last-child { padding-bottom: var(--s5);
  border-radius: 0 0 var(--radius) var(--radius); }
.pg-exhibits .exb-row:only-child { border-radius: var(--radius); }
.pg-exhibits .exb-row:hover { background: var(--paper); }
.pg-exhibits .exb-row h2 { margin: 0 0 var(--s1); overflow-wrap: anywhere; }
.pg-exhibits .exb-row p { margin: 0 0 var(--s1); max-width: none; overflow-wrap: anywhere; }
.pg-exhibits .exb-row p:last-child { margin: 0; }
.pg-exhibits .exb-by { font-size: var(--t1); line-height: var(--l1); color: var(--muted); }
.pg-exhibits .exb-row .k-go::after { content: ""; position: absolute; inset: 0;
  border-radius: var(--radius); }
.pg-exhibits .exb-row .k-go:focus-visible { outline: 0; }
.pg-exhibits .exb-row .k-go:focus-visible::after { outline: 2px solid var(--accent);
  outline-offset: -2px; }
/* what the words mean */
.pg-exhibits .exb-key { display: grid; grid-template-columns: max-content minmax(0, 1fr);
  gap: var(--s2) var(--s4); margin: var(--s4) 0 0; font-size: var(--t1); line-height: var(--l1); }
.pg-exhibits .exb-key dt { font-weight: 600; }
.pg-exhibits .exb-key dd { margin: 0; max-width: none; }
/* with no exhibit yet: how to type one, and what comes back */
.pg-exhibits .exb-left > h2 { margin: var(--s6) 0 var(--s2);
  font: 600 var(--t2)/var(--l2) var(--sans); }
.pg-exhibits .exb-left > h2:first-child { margin-top: 0; }
.pg-exhibits .exb-small { margin: var(--s3) 0 0; max-width: none; font-size: var(--t1);
  line-height: var(--l1); color: var(--muted); }
/* the example: what an exhibit shows, and what of it goes in the box */
.pg-exhibits .exb-eg { display: grid; grid-template-columns: minmax(0, 1fr) 16px minmax(0, 1fr);
  gap: var(--s1) var(--s3); align-items: center; }
.pg-exhibits .exb-eg > small:last-of-type { grid-column: 3; }
.pg-exhibits .exb-eg > div { align-self: stretch; padding: var(--s3) var(--s4);
  border-radius: var(--radius); }
.pg-exhibits .exb-eg p { margin: 0; max-width: none; }
.pg-exhibits .exb-eg p + .exb-by { margin-top: var(--s2); }
.pg-exhibits .exb-shows { background: var(--sunk); }
.pg-exhibits .exb-types { background: var(--surface); border: 1px solid var(--line-strong); }
.pg-exhibits .exb-eg > svg.i { color: var(--muted); }
/* the form. Beside a long list it stays in view: its box stops growing where the buttons under it
   would leave the window, and in a low window the form scrolls by itself */
.pg-exhibits .exb-form { margin: 0; }
.pg-exhibits .exb-form > h2 { margin: 0 0 var(--s4); }
.pg-exhibits .exb-who > .nameform { margin: 0; }
.pg-exhibits .exb-all { max-width: none; }
.pg-exhibits .exb-form textarea { min-height: 96px; max-height: 60vh; field-sizing: content; }
.pg-exhibits .exb-form .select { display: grid; }
.pg-exhibits .exb-rule { color: var(--ink); }
.pg-exhibits .exb-ex { margin: 0 0 var(--s1); }
.pg-exhibits .exb-ex > summary { font-size: var(--t1); line-height: var(--l1); }
.pg-exhibits .exb-ex[open] { margin-bottom: var(--s3); }
.pg-exhibits .exb-ex .exb-small { margin-top: var(--s2); }
.pg-exhibits .exb-split { display: flex; flex-wrap: wrap; gap: var(--s1) var(--s5);
  margin: calc(-1 * var(--s2)) 0 var(--s4); }
.pg-exhibits .exb-press { margin-top: var(--s5); }
.pg-exhibits .exb-note { margin: var(--s1) 0 calc(-1 * var(--s2)); }
.pg-exhibits .exb-note .exb-press { margin-top: var(--s3); }
@media (min-width: 1101px) {
  .pg-exhibits .exb-jump { display: none; }
  /* a form that comes first, in the page and on a phone, stands at the right here too */
  .pg-exhibits .exb-new > .exb-form { grid-column: 2; grid-row: 1; }
  .pg-exhibits .exb-new > .exb-left { grid-column: 1; grid-row: 1; }
  .pg-exhibits .exb-form.stay { max-height: calc(100vh - var(--top) - var(--s6));
    overflow-y: auto; }
  .pg-exhibits .exb-form.stay textarea { max-height: calc(100vh - 568px); }
  .pg-exhibits .exb-form.stay:has(.exb-ex[open]) textarea { max-height: calc(100vh - 762px); }
}
@media (max-width: 600px) {
  .pg-exhibits .exb-press button:not(.vh) { flex: 1 0 100%; min-height: 44px; }
  .pg-exhibits .exb-row, .pg-exhibits .exb-row:first-child,
  .pg-exhibits .exb-row:last-child { padding: var(--s4); }
}
"""

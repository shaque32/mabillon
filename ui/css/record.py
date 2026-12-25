"""One record (/evidence): a record Mabillon found for a claim, with its conversation. Rules here
are scoped to .pg-evidence; the shared parts are in ui/css/parts.py.
"""

CSS = """
/* the question and its form at the left, the conversation at the right, what is known of the
   record below the form. In one column: question, form, conversation, then what is known */
.pg-evidence .rc-split { grid-template-rows: auto 1fr; }
.pg-evidence :is(.rc-ask, .rc-about) { grid-column: 1; min-width: 0; }
.pg-evidence .rc-conv { grid-column: 2; grid-row: 1 / span 2; min-width: 0; }
/* a record with no conversation: what is known of it takes the other column */
.pg-evidence .rc-alone { grid-template-rows: auto; }
.pg-evidence .rc-alone .rc-about { grid-column: 2; }
.pg-evidence .rc-ask .k-head { margin-bottom: var(--s4); }

/* the record the question is about, drawn as its conversation draws it */
.pg-evidence .rc-msg { margin: var(--s3) 0 0; }
.pg-evidence .rc-x { display: inline-block; max-width: 100%; padding: var(--s1) var(--s3);
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius);
  overflow-wrap: anywhere; white-space: pre-wrap; }
.pg-evidence .rc-x.out { background: var(--ink); border-color: var(--ink); color: var(--surface); }
.pg-evidence .rc-x.none { padding: 0; background: none; border: 0; color: var(--muted); }
.pg-evidence .rc-x svg.i { margin-right: var(--s1); vertical-align: -3px; }
.pg-evidence .rc-msg .f { display: flex; align-items: center; gap: var(--s1);
  font-size: var(--t1); line-height: var(--l1); }
.pg-evidence .rc-msg p { max-width: none; margin: var(--s1) 0 0; font-size: var(--t1);
  line-height: var(--l1); color: var(--muted); }
.pg-evidence .rc-msg b { color: var(--ink); font-weight: 500; }
.pg-evidence .rc-jump { display: none; }

/* how its decision stands: who decided, why and when, then the decisions before that one */
.pg-evidence .rc-done { display: flex; align-items: center; gap: var(--s2); }
.pg-evidence .rc-said { max-width: none; margin: var(--s2) 0 0; }
.pg-evidence .rc-by, .pg-evidence .rc-past { max-width: none; margin: var(--s1) 0 0;
  font-size: var(--t1); line-height: var(--l1); color: var(--muted); }
.pg-evidence .rc-past { padding: 0 0 0 var(--s4); list-style: none;
  border-left: 1px solid var(--line-strong); }
.pg-evidence .rc-past li { max-width: none; margin: 0 0 var(--s1); }

/* the card that holds the claim, its parts and the decision */
.pg-evidence .rc-card { grid-template-columns: minmax(0, 1fr); margin: 0;
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); }
.pg-evidence .rc-card.you { border-color: var(--accent-line); }
.pg-evidence .rc-card + .rc-card { margin-top: var(--s4); }
.pg-evidence .rc-card h2 { margin: 0; font: 600 var(--t3)/var(--l3) var(--sans); }
.pg-evidence .rc-card .k-src { margin-top: var(--s1); }
.pg-evidence .rc-card details { margin: 0; }
.pg-evidence .rc-n { font-weight: 400; color: var(--muted); }
.pg-evidence .rc-now { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s1) var(--s2); font-size: var(--t1); line-height: var(--l1); }
.pg-evidence .rc-fine { max-width: none; margin: var(--s2) 0 0; font-size: var(--t1);
  line-height: var(--l1); color: var(--muted); }
.pg-evidence .rc-card > .rc-fine { margin: 0; }
/* how one part stands, when the parts of the claim do not stand alike */
.pg-evidence .rc-own { flex: 1 0 100%; }
.pg-evidence .rc-own .rc-said { margin: 0; }
.pg-evidence .part > .k-err, .pg-evidence .why > .k-err { flex: 1 0 100%; grid-column: 1 / -1;
  margin: 0; font-weight: 500; }
.pg-evidence .rc-change { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--s3);
  margin: 0; }
.pg-evidence .rc-card details > .rc-change, .pg-evidence .rc-card details > .rc-name {
  padding-top: var(--s3); }
/* four short choices, two in a row */
.pg-evidence .rc-pick { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr));
  max-width: 320px; }
.pg-evidence .part .rc-pick { flex: 0 1 320px; }
.pg-evidence .rc-line { display: flex; flex-wrap: wrap; align-items: end;
  gap: var(--s2) var(--s3); }
.pg-evidence .rc-line .f { flex: 1 1 240px; }
.pg-evidence .rc-line label { margin: 0 0 var(--s1); font: 500 var(--t1)/var(--l1) var(--sans); }
.pg-evidence .rc-line input { width: 100%; min-width: 0; }
.pg-evidence .rc-line button { margin: 0; }

/* the two forms other pages draw in a card of their own (a name, a withheld reason) stand in
   this page's card or note */
.pg-evidence form.box { margin: var(--s2) 0 0; padding: 0; background: none; border: 0; }
.pg-evidence form.box button { margin: 0; }
.pg-evidence form.box > .muted { display: block; margin: var(--s2) 0 0; font-size: var(--t1);
  line-height: var(--l1); }
.pg-evidence .rc-name > p { margin: 0; }

/* what is known of the record */
.pg-evidence .rc-about h2 { margin: 0 0 var(--s3); }
.pg-evidence .rc-about > .k-limit { margin: 0 0 var(--s4); }
.pg-evidence .rc-about .k-facts small { display: block; }
.pg-evidence .rc-about .k-folds { margin-top: var(--s5); }
.pg-evidence .rc-about h3 { margin: 0 0 var(--s2); font: 600 var(--t2)/var(--l2) var(--sans); }
.pg-evidence .rc-about .rc-change + h3 { margin-top: var(--s5); }

/* the names in a large conversation, and what a fold of it does not list */
.pg-evidence .rc-who { grid-column: 1 / -1; margin: 0; font-size: var(--t1);
  line-height: var(--l1); }
.pg-evidence .rc-who ul { max-height: 240px; margin: var(--s1) 0 0; padding: 0;
  overflow-y: auto; list-style: none; }
.pg-evidence .rc-who li { max-width: none; margin: 0; }
.pg-evidence .rc-left { max-width: none; margin: 0; padding: var(--s2) var(--s5);
  font-size: var(--t1); line-height: var(--l1); color: var(--muted); }

@media (max-width: 1100px) {
  .pg-evidence .rc-split, .pg-evidence .rc-alone { grid-template-rows: none; }
  .pg-evidence :is(.rc-ask, .rc-about, .rc-conv), .pg-evidence .rc-alone .rc-about {
    grid-column: 1; grid-row: auto; }
  .pg-evidence .rc-jump { display: block; width: fit-content; }
}
@media (max-width: 600px) {
  .pg-evidence .rc-line button:not(.vh) { flex: 1 0 100%; min-height: 44px; }
  .pg-evidence .rc-left { padding: var(--s2) var(--s4); }
}
"""

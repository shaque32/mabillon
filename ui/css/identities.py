"""People and accounts (/identities).

Every rule sits under .pg-identities, the page's wrapper, and its own classes start with ids-, so
nothing here reaches another page. The head, the cards, the choices, the notices, the folds and
the conversations are the shared parts (ui/css/parts.py); this file holds only what this page
adds: the question beside its answer, the records for and against side by side, and the people
with their accounts, a table on a computer and a list on a phone.
"""

CSS = """
/* a name or a file name can be one long run of letters: it breaks where its line ends */
.pg-identities { overflow-wrap: anywhere; }

/* what the answer is judged by at the left, the answer at the right: it stays in view while the
   records scroll */
.pg-identities .ids-work { display: grid; grid-template-columns: minmax(0, 1fr) 368px;
  gap: var(--s5); align-items: start; }
.pg-identities .ids-left { min-width: 0; }
.pg-identities .ids-ans { position: sticky; top: calc(var(--top) + var(--s4));
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); }
.pg-identities .ids-ans .k-ask { padding: var(--s5); }
.pg-identities .ids-ans :is(.k-choices, .k-field) { margin: 0; }
.pg-identities .ids-ans textarea { min-height: 66px; }
.pg-identities .ids-ans .k-ask > button.primary { margin: 0; width: 100%; }
.pg-identities .ids-ans .nameform { margin: 0; padding: 0; border: 0; }
.pg-identities .ids-pick { display: none; }
.pg-identities form:has(#w2:checked) .ids-pick { display: grid; gap: var(--s1); }
.pg-identities .ids-pick label { margin: 0; font: 600 var(--t1)/var(--l1) var(--sans); }
.pg-identities .ids-pick .select { display: grid; margin: 0 0 var(--s2); }

/* the question */
.pg-identities .ids-q h2 { margin: 0; font: 600 var(--t4)/var(--l4) var(--sans); }
.pg-identities .ids-top { display: flex; flex-wrap: wrap; align-items: flex-start;
  justify-content: space-between; gap: var(--s1) var(--s4); }
.pg-identities .ids-top h2 { flex: 1 1 320px; }
.pg-identities .ids-fact { margin: var(--s1) 0 0; max-width: none; color: var(--muted); }
.pg-identities .ids-fact b { font-weight: 500; color: var(--ink); }
.pg-identities .ids-tier { margin: var(--s1) 0 0; max-width: none; }
.pg-identities .ids-go { display: inline-block; margin: var(--s3) 0 0; }
/* the answer stands beside the question here, so the way to it shows only to the keyboard, and
   the message about the last answer keeps to the left: at the right it would cover the next one */
@media (min-width: 901px) {
  .pg-identities .ids-go:not(:focus) { position: absolute; width: 1px; height: 1px; margin: 0;
    overflow: hidden; clip-path: inset(50%); }
  body:has(.pg-identities .ids-ans) .flash.toast { right: auto; left: var(--s5); }
}
/* the paragraph keeps the PDF's own line breaks in its text; here it wraps with the card */
.pg-identities .ids-doc { margin: var(--s4) 0 0; }
.pg-identities .ids-doc .q { white-space: normal; }
.pg-identities .ids-st .verdict { vertical-align: middle; }
.pg-identities .ids-none { margin: var(--s2) 0; max-width: none; color: var(--muted); }
.pg-identities .ids-acc { margin: 0; padding: 0; list-style: none; }
.pg-identities .ids-acc li { display: grid; grid-template-columns: 200px minmax(0, 1fr);
  gap: 0 var(--s4); margin: 0; max-width: none; padding: var(--s2) 0;
  border-top: 1px solid var(--line); }
.pg-identities .ids-acc li:first-child { border-top: 0; }

/* the records for and against, side by side, in the same ink */
.pg-identities .ids-two { display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 0 var(--s6);
  margin: var(--s5) 0 0; }
.pg-identities .ids-two h3 { margin: 0; padding: 0 0 var(--s2);
  border-bottom: 1px solid var(--line-strong); }
.pg-identities .ids-two .ids-none { margin: var(--s3) 0; }
.pg-identities .ids-sig { margin: 0; padding: 0; list-style: none; }
.pg-identities .ids-sig li { display: grid; justify-items: start; gap: var(--s1); margin: 0;
  padding: var(--s3) 0; max-width: none; border-top: 1px solid var(--line); }
.pg-identities .ids-sig li:first-child { border-top: 0; }
.pg-identities .ids-sig p { margin: 0; }
.pg-identities .ids-sig .nm { font-weight: 600; }
.pg-identities .ids-sig .msg { padding: var(--s1) var(--s3); background: var(--well);
  border-radius: var(--radius); }
.pg-identities .ids-rest { margin: 0; padding: var(--s2) 0; border-top: 1px solid var(--line); }
.pg-identities .ids-rest > summary { font: 500 var(--t1)/var(--l1) var(--sans); }
.pg-identities .ids-foot { margin: var(--s3) 0 0; padding: var(--s3) 0 0;
  border-top: 1px solid var(--line); }
.pg-identities .ids-foot details { margin: 0; }
.pg-identities .ids-foot dl { display: grid;
  grid-template-columns: minmax(0, max-content) minmax(0, 1fr); gap: 0 var(--s4);
  margin: var(--s2) 0 0; }
.pg-identities .ids-foot dd { margin: 0; max-width: none; color: var(--ink); }

/* the conversations: the messages in view keep a little space from the foot, and a fold between
   two runs of messages has an edge above and below it */
.pg-identities .ids-cv { margin: 0 0 var(--s4); }
.pg-identities .ids-pad { padding: 0 0 var(--s2); }
.pg-identities .ids-mid { border-top: 1px solid var(--line); }
.pg-identities .ids-cut { padding: 0 var(--s5); }

/* the people: who they are, then each account with its names and how much of it each file holds */
.pg-identities .ids-t { margin: 0; table-layout: fixed; }
.pg-identities .ids-t :is(th, td) { white-space: normal; overflow-wrap: anywhere; }
.pg-identities .ids-t th:nth-child(1) { width: 29%; }
.pg-identities .ids-t thead th:nth-child(2) { width: 26%; }
.pg-identities .ids-t thead th:nth-child(n + 4) { width: 15.5%; }
.pg-identities .ids-t.n1 thead th:nth-child(n + 4) { width: 22%; }
.pg-identities .ids-t.n3 thead th:nth-child(1) { width: 25%; }
.pg-identities .ids-t.n3 thead th:nth-child(n + 4) { width: 12%; }
.pg-identities .ids-t.four { border: 0; }
.pg-identities .ids-t.four thead th:nth-child(-n + 2) { width: 32%; }
.pg-identities .ids-t.four thead th:nth-child(n + 3) { width: 18%; }
.pg-identities .ids-t.four.n1 thead th:nth-child(n + 3) { width: 36%; }
.pg-identities .ids-t.four.n3 thead th:nth-child(-n + 2) { width: 29%; }
.pg-identities .ids-t.four.n3 thead th:nth-child(n + 3) { width: 14%; }
.pg-identities .ids-t tbody th { background: none; vertical-align: top; color: var(--ink);
  font: 400 var(--t2)/var(--l2) var(--sans); }
.pg-identities .ids-t tbody + tbody > tr:first-child > * {
  border-top: 1px solid var(--line-strong); }
.pg-identities .ids-t tbody > tr:last-child > * { border-bottom: 0; }
@media (min-width: 901px) {
  /* with a fold open the person can be taller than the accounts beside them: the last row takes
     the room, so an answer never drifts from its account */
  .pg-identities .ids-t tbody > tr:not(:last-child) { height: 1px; }
  /* an amount in a file's own column holds no name, so its words stay whole */
  .pg-identities .ids-t:is(.n2, .n3) td.n { overflow-wrap: normal; }
}
.pg-identities .ids-t .p { border-right: 1px solid var(--line); border-bottom: 0; }
.pg-identities .ids-t .p h3 { margin: 0; font: 600 var(--t3)/var(--l3) var(--sans); }
.pg-identities .ids-t .p p { margin: var(--s1) 0 0; font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }
.pg-identities .ids-t .p .cl { color: var(--ink); }
.pg-identities .ids-t tbody th.a { font-weight: 500; }
.pg-identities .ids-t :is(.no, .last > td, .off > .a, .off > td) { color: var(--muted); }
.pg-identities .ids-t .has > *:not(.p) { border-bottom: 0; padding-bottom: 0; }
.pg-identities .ids-t .st > td { padding-top: var(--s1); font-size: var(--t1);
  line-height: var(--l1); }
.pg-identities .ids-t .st b { color: var(--ink); }
.pg-identities .ids-t .on { display: none; }
.pg-identities .ids-t thead small { display: block; }
.pg-identities .ids-t .ids-rest { padding: 0; border-top: 0; }
.pg-identities .ids-more { margin: var(--s1) 0 0; font-size: var(--t1); line-height: var(--l1); }
.pg-identities .ids-more > summary { font-weight: 500; }
.pg-identities .ids-more > form { display: grid; gap: var(--s2); justify-items: start;
  margin: 0; padding: var(--s2) 0 0; }
.pg-identities .ids-more label { margin: 0; font: 600 var(--t1)/var(--l1) var(--sans); }
.pg-identities .ids-more input { width: 100%; }
.pg-identities .ids-more :is(button:not(.vh), .k-err) { margin: 0; }
.pg-identities .ids-more button:not(.vh) { height: auto; max-width: 100%; white-space: normal;
  text-align: left; }

/* one line that finds: a name the document has, or an account with a person */
.pg-identities .ids-row { display: flex; flex-wrap: wrap; align-items: flex-end;
  gap: var(--s2) var(--s3); margin: var(--s4) 0 0; }
.pg-identities .ids-row .f { display: grid; gap: var(--s1); margin: 0; min-width: 0;
  font: 600 var(--t1)/var(--l1) var(--sans); }
.pg-identities .ids-row .f.wide { flex: 0 1 380px; }
.pg-identities .ids-row .select { min-width: 0; }
.pg-identities .ids-row button { margin: 0; }
.pg-identities .ids-aside { margin: var(--s3) 0 0; max-width: none; color: var(--muted); }
.pg-identities .ids-in { margin: var(--s4) 0 0; }
.pg-identities .ids-look { margin: var(--s3) 0; }
.pg-identities .ids-look button:not(.vh) { margin: 0; }
/* the words of a notice, no wider than they read well */
.pg-identities .ids-line { max-width: var(--measure); }

@media (max-width: 1100px) {
  .pg-identities .ids-work { grid-template-columns: minmax(0, 1fr) 320px; }
  .pg-identities .ids-two { gap: 0 var(--s4); }
}
@media (max-width: 900px) {
  .pg-identities .ids-work { grid-template-columns: minmax(0, 1fr); gap: 0; }
  .pg-identities .ids-ans { position: static; }
  /* a table no more: each person, then their accounts as lines, each amount with its file */
  .pg-identities .ids-t, .pg-identities .ids-t :is(tbody, tr, th.p, td) { display: block; }
  .pg-identities .ids-t thead { display: none; }
  .pg-identities .ids-t tbody { padding: var(--s4); }
  .pg-identities .ids-t.four tbody { padding: 0; }
  .pg-identities .ids-t tbody + tbody { border-top: 1px solid var(--line-strong); }
  .pg-identities .ids-t tbody > tr > th:nth-child(1) { width: auto; }
  .pg-identities .ids-t tbody > tr > *,
  .pg-identities .ids-t tbody + tbody > tr:first-child > *,
  .pg-identities .ids-t .has > *:not(.p), .pg-identities .ids-t .st > td { padding: 0;
    border: 0; }
  .pg-identities .ids-t tbody tr { padding: var(--s2) 0; border-top: 1px solid var(--line); }
  .pg-identities .ids-t tbody tr:first-child { padding-top: 0; border-top: 0; }
  .pg-identities .ids-t tbody tr.has { padding-bottom: 0; }
  .pg-identities .ids-t tbody tr.st { padding-top: var(--s1); border-top: 0; }
  .pg-identities .ids-t tbody tr:last-child { padding-bottom: 0; }
  .pg-identities .ids-t tbody > tr > th.p { width: auto; margin: 0 0 var(--s2);
    padding: 0 0 var(--s3); border-right: 0; border-bottom: 1px solid var(--line); }
  .pg-identities .ids-t :is(tbody th.a, td.nm) { display: inline; }
  .pg-identities .ids-t td.nm::before { content: " · "; }
  .pg-identities .ids-t :is(td.nm.no, td.n.no) { display: none; }
  .pg-identities .ids-t td.n { font-size: var(--t1); line-height: var(--l1); }
  .pg-identities .ids-t .on { display: inline; color: var(--muted); }
}
@media (max-width: 720px) {
  .pg-identities .ids-ans .k-ask { padding: var(--s4); }
  .pg-identities :is(.ids-two, .ids-acc li) { grid-template-columns: minmax(0, 1fr); }
  .pg-identities .ids-two > div + div { margin-top: var(--s4); }
  .pg-identities .ids-cut { padding: 0 var(--s4); }
  .pg-identities .ids-foot dl { grid-template-columns: minmax(0, 1fr); }
  .pg-identities .ids-foot dd { margin: 0 0 var(--s2); }
  .pg-identities .ids-row :is(.f, .f.wide, button) { flex: 1 0 100%; }
  .pg-identities .ids-row :is(.select, input) { width: 100%; }
  .pg-identities :is(.ids-row, .ids-more, .ids-look) button:not(.vh) { min-height: 44px; }
}
"""

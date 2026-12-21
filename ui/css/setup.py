"""Set up and run (/setup, /run).

This page's own CSS, scoped to its markup (see ui/css/__init__.py).
"""

CSS = """
/* Set up's tables: words stay whole (a cell wraps only between words), controls sit on one
   row, and the claims table's wording column takes the room. */
table.tidy td { overflow-wrap: break-word; }
table.tidy td.nowrap { white-space: nowrap; }
table.tidy td .mono { white-space: nowrap; word-break: normal; overflow-wrap: normal; }
table.tidy td.controls { width: 1%; white-space: nowrap; }
table.tidy .row-actions { display: flex; flex-wrap: nowrap; gap: var(--s2); align-items: center; }
table.tidy .row-actions form.inline { display: flex; gap: var(--s2); align-items: center; }
table.tidy .row-actions input[type=text] { min-width: 0; width: 170px; }
table.tidy .row-actions button { margin: 0; }
table.tidy td.controls details { margin: var(--s1) 0 0; }
table.claim-order td.brief { white-space: nowrap; }
table.claim-order td .where, table.claim-order td .kind { font-size: var(--t1);
  line-height: var(--l1); color: var(--muted); }
table.claim-order td .where::before { content: "\\A"; white-space: pre; }
table.claim-order td .kind::before { content: " \\B7  "; white-space: pre; }
table.claim-order td.brief:nth-child(3) { font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); white-space: normal; min-width: 96px; }
table.claim-order details.claim-para { margin: var(--s1) 0 0; }
table.claim-order details.claim-para > summary { color: var(--muted); font-size: var(--t1);
  line-height: var(--l1); }
table.claim-order details.claim-para blockquote { margin: var(--s1) 0 0; }
table.claim-order td.decide { width: 1%; white-space: nowrap; overflow-wrap: normal; }
table.claim-order .claim-actions { display: inline-flex; flex-wrap: nowrap; gap: var(--s1);
  align-items: center; vertical-align: middle; }
table.claim-order .claim-actions form.inline { display: flex; gap: var(--s1); }
table.claim-order .claim-actions button { margin: 0; }
/* Quiet controls on every row: the arrows and Remove show a fill only on hover or focus */
table.claim-order .claim-actions button:not([value=accepted]) { background: transparent;
  border-color: transparent; box-shadow: none; font-weight: 400; color: var(--muted); }
table.claim-order .claim-actions button:not([value=accepted]):hover,
table.claim-order .claim-actions button:not([value=accepted]):focus-visible {
  background: var(--well); color: var(--ink); }
table.claim-order .claim-actions button[name=delta] { padding: 0 var(--s2); }
/* Remove stays apart from the reorder buttons, so a slip on Down does not land on it */
table.claim-order .claim-actions form:last-child { margin-left: var(--s3); }
table.claim-order td.decide details { display: inline-block; vertical-align: middle;
  margin: 0 0 0 var(--s3); white-space: normal; }
table.claim-order td.decide details[open] { display: block; margin: var(--s2) 0 0; }
table.claim-order td.decide details > summary { white-space: nowrap; color: var(--muted);
  font-size: var(--t1); line-height: var(--l1); }
table.claim-order td.decide textarea { width: 100%; min-width: 260px; margin: var(--s1) 0; }

/* Set up and run: a rail of five steps. A small line with one pip per step, then the page's
   headline: what waits on the examiner. */
.pg-setup .hero { margin: 0 0 var(--s5); }
.pg-setup .eyebrow { display: flex; align-items: center; gap: var(--s3); max-width: none;
  margin: 0 0 var(--s1); font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
.pg-setup .hero h1 { margin: 0; }
.pg-setup .pips { display: inline-flex; align-items: center; gap: var(--s1); }
.pg-setup .pips i { width: 18px; height: 5px; border-radius: var(--radius-s);
  border: 1px solid var(--ink); background: var(--ink); }
.pg-setup .pips i.o { background: transparent; border-color: var(--line-strong); }
.pg-setup .pips i.you { background: var(--accent-wash); border-color: var(--accent); }
.pg-setup .flash.recovery { max-width: none; }
.pg-setup .cols { display: grid; grid-template-columns: minmax(0, 1fr) 264px; gap: var(--s6);
  align-items: start; }

/* the rail: each step hangs on a node, and a line joins the nodes. A done step and a step still
   to do are one row each, and rows that touch read as one card; the step that needs the
   examiner is the one raised card; Run, until its turn, is a quiet dashed panel. */
ol.steps { list-style: none; display: flex; flex-direction: column; margin: 0; padding: 0; }
ol.steps > li.step { position: relative; max-width: none; margin: 0; padding-left: var(--s7); }
ol.steps > li.step + li.step { margin-top: var(--s4); }
ol.steps > li.row + li.row { margin-top: 0; }
.step .node { position: absolute; left: 0; top: var(--s4); z-index: 1; display: grid;
  place-items: center; width: 24px; height: 24px; margin-top: var(--s1); border-radius: 50%; }
.step .node.ok { background: var(--ink); color: var(--surface); }
.step .node.ok svg.i { width: 13px; height: 13px; stroke-width: 2.6; }
.step .node.cur { background: var(--accent-wash); border: 2px solid var(--accent);
  outline: 4px solid var(--accent-wash); }
.step .node.cur::after { content: ""; width: 8px; height: 8px; border-radius: 50%;
  background: var(--accent); }
.step .node.wait { background: var(--paper); border: 1px solid var(--line-strong);
  color: var(--muted); }
.step .node.wait svg.i { width: 12px; height: 12px; }
.step.now .node { top: var(--s5); margin-top: 0; }
.step.later .node { margin-top: 0; }
ol.steps > li.step::before { content: ""; position: absolute; left: 0; top: var(--s7);
  bottom: calc(-1 * var(--s4)); width: 13px; border-right: 2px solid var(--ink); }
ol.steps > li.step:has(+ .now)::before { bottom: calc(-1 * var(--s6)); }
ol.steps > li.step:has(+ .later)::before { bottom: calc(-1 * var(--s5)); }
ol.steps > li.now::before { margin-top: var(--s1); bottom: calc(-1 * var(--s5)); }
ol.steps > li.now::before, ol.steps > li.todo::before, ol.steps > li.idle::before {
  border-right: 2px dashed var(--line-strong); }
ol.steps > li.step:last-child::before { display: none; }

.step .panel { display: block; margin: 0; background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius-l); box-shadow: var(--shadow-1); }
.step details.panel { overflow: hidden; }
ol.steps > li.row:has(+ li.row) .panel { border-bottom-left-radius: 0;
  border-bottom-right-radius: 0; }
ol.steps > li.row + li.row .panel { border-top: 0; border-top-left-radius: 0;
  border-top-right-radius: 0; }
.steps h2 { margin: 0; font: 600 var(--t2)/var(--l2) var(--sans); }
.steps h2:target { outline: 0; }
details.srow > summary { display: grid; grid-template-columns: minmax(0, 1fr) auto 16px;
  gap: 0 var(--s3); align-items: center; width: auto; margin: 0;
  padding: var(--s3) var(--s4) var(--s3) var(--s5); border-radius: 0; }
details.srow > summary::before { content: none; }
details.srow[open] > summary { margin-bottom: 0; }
details.srow > summary:hover { background: var(--paper); }
details.srow > summary:focus-visible { outline-offset: -2px; }
details.srow > summary h2 { grid-column: 1; }
.srow .fact { grid-column: 1; grid-row: 2; font: 500 var(--t1)/var(--l1) var(--sans);
  color: var(--muted); }
.srow summary .chips { grid-column: 2; grid-row: 1 / span 2; justify-content: flex-end; }
.pg-setup .chips { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s1) var(--s2); }
.pg-setup .chev { grid-column: 3; grid-row: 1 / span 2; display: grid; color: var(--muted);
  transition: transform 0.2s var(--ease); }
.pg-setup details[open] > summary .chev { transform: rotate(180deg); }
.srow > .body { padding: var(--s1) var(--s5) var(--s5); }
.srow > .body > :last-child, .step .panel > :last-child { margin-bottom: 0; }

/* the step that needs you, and Run */
.step.now .panel { padding: var(--s5); border-color: var(--accent-line);
  border-radius: var(--radius-xl); box-shadow: var(--shadow-2); }
/* a step that never shuts, outside its turn: an open card as quiet as a row (the model step,
   whose two consent boxes stay in view once the choice is saved) */
.step.card .panel { padding: var(--s3) var(--s5) var(--s5); }
.step.card .phead { min-height: 40px; }
.step.later .panel { padding: var(--s4) var(--s5); background: transparent;
  border: 1px dashed var(--line-strong); box-shadow: none; }
.phead { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 0 var(--s4);
  align-items: center; margin: 0 0 var(--s3); }
.step.now .phead h2 { font: 400 var(--t4)/var(--l4) var(--serif); }
.phead h2, .phead .fact { grid-column: 1; }
.phead .fact { margin: 0; font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
.phead .chips { grid-column: 2; grid-row: 1 / span 2; }
.step .panel form.plain, .step .panel form.box { margin: var(--s3) 0 var(--s4); }

/* tables inside a step stack: each row is a short block, its cells one under another, and the
   header row stays for screen readers only. A step's column is too narrow for five columns. */
.steps table { margin: var(--s2) 0 var(--s4); box-shadow: none; }
.steps table:not(.tidy) { display: block; overflow-x: auto; }
table.tidy, table.tidy tbody { display: block; overflow: visible; }
table.tidy thead { position: absolute; width: 1px; height: 1px; overflow: hidden;
  clip-path: inset(50%); }
table.tidy tbody tr { display: grid; grid-template-columns: auto minmax(0, 1fr);
  gap: var(--s1) var(--s3); padding: var(--s3) var(--s4);
  border-bottom: 1px solid var(--line); }
table.tidy tbody tr:last-child { border-bottom: 0; }
table.tidy tbody td { display: block; grid-column: 1 / -1; width: auto; padding: 0;
  border: 0; white-space: normal; overflow-wrap: anywhere; }
table.tidy td .mono { white-space: normal; overflow-wrap: anywhere; }
table.claim-order tbody td:nth-child(1) { grid-column: 1; }
table.claim-order tbody td:nth-child(2) { grid-column: 2; }
table.claim-order td .where::before { content: "  "; }
table.claim-order td.brief:nth-child(3) { min-width: 0; }
table.claim-order td.decide { width: auto; white-space: normal; }
table.tidy .row-actions { flex-wrap: wrap; }
table.tidy .row-actions input[type=text] { flex: 0 1 220px; width: auto; }
/* a stacked cell says what it holds, since the header row is out of view */
table.tidy td[data-label]::before { content: attr(data-label); display: block;
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
table.tidy td.mono[data-label]::before { display: inline; margin-right: var(--s2); }
table.tidy td.dev { font-weight: 600; }
table.tidy td.dev .mono { font-weight: 400; }
table.tidy td.controls { margin-top: var(--s1); }
table.tidy tr:target { border-radius: var(--radius); }

/* the events form: each field under its label, two to a row */
#events form.box { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--s3) var(--s4); align-items: end; }
#events form.box > label { display: grid; gap: var(--s1); margin: 0;
  font: 600 var(--t1)/var(--l1) var(--sans); }
#events form.box > label:has(> textarea) { grid-column: 1 / -1; }
#events form.box > button { justify-self: start; margin: 0; }
#events input[type=date] { height: var(--control); padding: 0 var(--s3);
  font: 400 var(--t2)/var(--l2) var(--sans); color: var(--ink); background: var(--surface);
  border: 1px solid var(--line-strong); border-radius: var(--radius); }
#events .select { width: 100%; }

/* the files of the case: one block per file, its limits in view, the rest in its Read more */
ul.files { list-style: none; margin: 0 0 var(--s3); padding: 0; border: 1px solid var(--line);
  border-radius: var(--radius-l); }
ul.files > li { display: grid; grid-template-columns: 16px minmax(0, 1fr) auto;
  gap: var(--s1) var(--s3); align-items: start; max-width: none; margin: 0;
  padding: var(--s3) var(--s4); }
ul.files > li + li { border-top: 1px solid var(--line); }
ul.files > li > svg.i { margin-top: var(--s1); color: var(--muted); }
ul.files b { overflow-wrap: anywhere; }
ul.files .num { font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted);
  white-space: nowrap; font-variant-numeric: tabular-nums; }
ul.files .more { grid-column: 2 / -1; display: grid; gap: var(--s1); font-size: var(--t1);
  line-height: var(--l1); color: var(--muted); }
ul.files .more > div:first-of-type { font-size: var(--t2); line-height: var(--l2);
  color: var(--ink); }
ul.files .more p { max-width: none; }

/* where the case's AI runs: two cards to choose from, each with what it needs under it; then
   the two consent boxes, whole; then Save */
#cloud:target { outline: 0; }
#cloud h3 { margin: 0 0 var(--s1); }
#cloud .now { margin: 0 0 var(--s3); font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }
#cloud .now strong { font-weight: 500; }
.step.now #cloud .now strong { font-weight: 400; }
fieldset.opts { display: grid; grid-template-columns: 1fr 1fr; gap: var(--s3);
  align-items: start; margin: 0 0 var(--s3); }
.pg-setup .opt { display: flex; flex-direction: column; min-width: 0;
  background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: var(--radius-l); box-shadow: var(--shadow-1);
  transition: border-color 0.15s var(--ease), background-color 0.15s var(--ease); }
.pg-setup .opt:has(> label input:checked) { background: var(--accent-wash);
  border-color: var(--accent); }
.pg-setup .opt > label { display: grid; grid-template-columns: 18px minmax(0, 1fr);
  gap: 0 var(--s3); margin: 0; padding: var(--s3) var(--s4); cursor: pointer; }
.pg-setup .opt .name { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s1) var(--s2); font-weight: 600; }
.pg-setup .opt .desc { grid-column: 2; font: 500 var(--t1)/var(--l1) var(--sans);
  color: var(--muted); }
/* under a choice, what it needs (the key; the local model's check): a line that opens in place.
   "recommended" sits at the line's right end; a long line, or the open form, takes the row
   under it. */
.pg-setup .opt .foot { display: flex; flex-direction: row-reverse; flex-wrap: wrap;
  justify-content: space-between; align-items: flex-start; gap: 0 var(--s2);
  padding: var(--s1) var(--s4); border-top: 1px solid var(--line); font-size: var(--t1);
  line-height: var(--l1); }
.pg-setup .opt .foot > details { flex: 0 1 auto; min-width: 0; }
.pg-setup .opt .foot > details[open] { flex-basis: 100%; }
.pg-setup .opt .foot > details:only-child { margin-right: auto; }
.pg-setup .opt .foot > .chip { margin: var(--s1) 0; }
.pg-setup .opt .foot > p { flex: 1 1 100%; }
.pg-setup .opt:has(> label input:checked) .foot { border-color: var(--accent-line); }
.pg-setup .opt .foot:empty { display: none; }
.pg-setup .opt .foot details { margin: 0; }
.pg-setup .opt .foot details > summary { display: flex; align-items: flex-start; gap: var(--s2);
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
.pg-setup .opt .foot details > summary:hover { color: var(--ink); }
.pg-setup .opt .foot details > summary::before { order: 9; margin: 0; }
.pg-setup .opt .foot details > summary svg.i { width: 14px; height: 18px; }
.pg-setup .opt .foot details > summary::before { margin-top: var(--s1); }
.pg-setup .opt .foot details[open] { padding-bottom: var(--s3); }
.pg-setup .opt .foot p { margin: var(--s2) 0; }
.pg-setup .opt .foot .inline-actions input { flex: 1 1 140px; min-width: 0; }
.pg-setup .opt .foot .checks label { padding: var(--s2) var(--s3); }
.pg-setup .consent { display: grid; gap: var(--s2); margin: 0 0 var(--s4); }
.pg-setup label.tick { display: grid; grid-template-columns: 18px minmax(0, 1fr);
  gap: var(--s3); max-width: none; margin: 0; padding: var(--s3) var(--s4);
  background: var(--well); border: 1px solid var(--well); border-radius: var(--radius-l);
  cursor: pointer; text-wrap: pretty;
  transition: border-color 0.15s var(--ease), background-color 0.15s var(--ease); }
.pg-setup label.tick:hover { border-color: var(--line-strong); }
.pg-setup label.tick:has(input:checked) { background: var(--accent-wash);
  border-color: var(--accent-line); }
.pg-setup form.choice { margin: 0; }
.pg-setup .pfoot { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s3); }

/* beside the rail: the case's facts and its last audit, quiet */
.pg-setup .side { position: sticky; top: calc(var(--top) + var(--s5)); display: grid;
  gap: var(--s4); }
.pg-setup .sidecard { display: block; padding: var(--s4) var(--s5); background: var(--well);
  border-radius: var(--radius-l); color: var(--ink); text-decoration: none; }
.pg-setup .side h2 { margin: 0; font: 600 var(--t2)/var(--l2) var(--sans); }
.pg-setup dl.kv { margin: var(--s2) 0 0; }
.pg-setup dl.kv > div { display: flex; align-items: center; gap: var(--s3);
  padding: var(--s2) 0; }
.pg-setup dl.kv > div + div { border-top: 1px solid var(--line-strong); }
.pg-setup dl.kv dt { flex: 1; display: flex; align-items: center; gap: var(--s2);
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
.pg-setup dl.kv dd { margin: 0; text-align: right; font-variant-numeric: tabular-nums; }
.pg-setup a.audit { transition: background-color 0.15s var(--ease); }
.pg-setup a.audit:hover { background: var(--sunk); }
.pg-setup .audit .hd { display: flex; align-items: baseline; justify-content: space-between;
  gap: var(--s2); font-variant-numeric: tabular-nums; }
.pg-setup .audit .lbl { font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
/* one mark per claim, by verdict: against is the signal, unproven the neutral, not tested a
   dashed ring. Supported is an ink ring until its verdict earned the green (v-earned, which only
   _vcls writes): then a green ring for the code checks or counsel, solid for an expert. */
.pg-setup .tally { display: flex; margin: var(--s3) 0 0; }
.pg-setup .tally .s { flex: 1; min-width: 0; }
.pg-setup .tally .s::before { content: ""; display: block; width: calc(100% - 2px);
  height: 10px; border-radius: var(--radius-s); border: 1px solid var(--muted);
  background: var(--muted); }
.pg-setup .tally .s.first { margin-left: var(--s1); }
.pg-setup .tally .s:first-child { margin-left: 0; }
.pg-setup .tally .s.con::before { background: var(--signal); border-color: var(--signal); }
.pg-setup .tally .s.unp::before { background: var(--neutral); border-color: var(--neutral); }
.pg-setup .tally .s.v-nt::before { background: transparent; border-color: var(--muted);
  border-style: dashed; }
.pg-setup .tally .s.sup::before { background: transparent; border-color: var(--ink); }
.pg-setup .tally .s.v-earned::before { background: var(--support-wash);
  border-color: var(--support); }
.pg-setup .tally .s.v-sup.v-earned::before { background: var(--support); }
.pg-setup ul.legend { list-style: none; display: grid; gap: var(--s1);
  margin: var(--s3) 0 0; padding: 0; font: 500 var(--t1)/var(--l1) var(--sans);
  color: var(--muted); }
.pg-setup ul.legend li { display: grid; grid-template-columns: 18px 16px minmax(0, 1fr);
  gap: var(--s2); align-items: center; margin: 0; }
.pg-setup ul.legend .n { text-align: right; font: 400 var(--t2)/var(--l2) var(--sans);
  color: var(--ink); font-variant-numeric: tabular-nums; }
.pg-setup ul.legend li.con svg.i { color: var(--signal); }

/* the case file: housekeeping that is not a step (your name, encryption, backup), one card of
   rows. A row's one line that must not be missed stays in view while it is closed. */
.pg-setup h2.cf-head { margin: var(--s7) 0 var(--s3) var(--s7);
  font: 600 var(--t2)/var(--l2) var(--sans); }
.casefile { margin-left: var(--s7); background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--radius-l); box-shadow: var(--shadow-1); overflow: hidden; }
.casefile > * + * { border-top: 1px solid var(--line); }
.casefile details.cfold { margin: 0; }
.casefile details.cfold > summary, .casefile .cfrow { display: grid;
  grid-template-columns: 16px minmax(0, 1fr) auto; gap: 0 var(--s3); align-items: center;
  width: auto; margin: 0; padding: var(--s3) var(--s4); border-radius: 0; }
.casefile details.cfold > summary::before { content: none; }
.casefile details.cfold > summary:hover { background: var(--paper); }
.casefile details.cfold > summary:focus-visible { outline-offset: -2px; }
.casefile summary > svg.i, .casefile .cfrow > svg.i { grid-row: 1 / span 2;
  color: var(--muted); }
.casefile h2 { grid-column: 2; margin: 0; font: 400 var(--t2)/var(--l2) var(--sans); }
.casefile h2:target { outline: 0; }
.casefile .said { grid-column: 2; grid-row: 2; font: 500 var(--t1)/var(--l1) var(--sans);
  color: var(--muted); }
.casefile .said strong { color: var(--ink); }
.casefile .cfold > .body { padding: 0 var(--s4) var(--s4) var(--s7); }
.casefile .cfold > .body > :last-child { margin-bottom: 0; }
.casefile .cfold > .body form.box { margin: var(--s3) 0 0; }
.casefile .cfold > .body form.box input[type=password] { margin: 0 0 var(--s2); }
.casefile .cfold > .body h3:first-child { margin-top: 0; }
.casefile .cfrow > form.box { grid-column: 3; grid-row: 1 / span 2; margin: 0; }
.casefile .cfrow > p { grid-column: 2 / -1; margin: var(--s1) 0 0; }
.casefile .cfrow > form.nameform { grid-column: 2 / -1; grid-row: auto;
  justify-content: space-between; }
.casefile .cfrow > form.nameform p strong { font-weight: 400; }
.casefile .cfrow > form.nameform .row { flex: 0 1 auto; }
.casefile .cfrow.open { align-items: start; }
.casefile .cfrow.open > .body { grid-column: 2 / -1; margin: var(--s2) 0 0; }
.casefile .cfrow.open > .body form.box { margin: var(--s3) 0 0; }

@media (prefers-reduced-motion: reduce) {
  .pg-setup .chev, .pg-setup .opt, .pg-setup label.tick, .pg-setup a.audit {
    transition: none; }
}
@media (max-width: 1100px) {
  .pg-setup .cols { grid-template-columns: minmax(0, 1fr); gap: var(--s5); }
  .pg-setup .side { position: static; grid-template-columns: 1fr 1fr; align-items: start;
    margin-left: var(--s7); }
}
@media (max-width: 820px) {
  /* the rail folds into the cards: each node sits in its row, and the line goes */
  ol.steps > li.step { padding-left: 0; }
  ol.steps > li.step::before { display: none; }
  .step .node, .step.now .node, .step.later .node { position: static; margin: 0;
    grid-row: 1 / span 2; align-self: start; }
  .step .node.cur { margin: var(--s1); }
  details.srow > summary { grid-template-columns: 24px minmax(0, 1fr) 16px; gap: 0 var(--s3);
    padding: var(--s3) var(--s4); }
  details.srow > summary h2, .srow .fact { grid-column: 2; }
  .srow summary .chips { grid-column: 2; grid-row: 3; justify-content: flex-start;
    margin-top: var(--s2); }
  .srow > .body { padding: var(--s1) var(--s4) var(--s4); }
  .step.now .panel, .step.later .panel, .step.card .panel { padding: var(--s4); }
  .phead { grid-template-columns: auto minmax(0, 1fr); gap: 0 var(--s3); }
  .phead h2, .phead .fact { grid-column: 2; }
  .phead .chips { grid-column: 2; grid-row: auto; justify-self: start; margin-top: var(--s2); }
  fieldset.opts { grid-template-columns: minmax(0, 1fr); }
  .pg-setup .pfoot button { flex: 1 1 100%; min-height: 44px; }
  .pg-setup .chip { white-space: normal; }
  .pg-setup .side { grid-template-columns: minmax(0, 1fr); margin-left: 0; }
  .pg-setup h2.cf-head { margin-left: 0; }
  .casefile { margin-left: 0; }
  .casefile .cfold > .body { padding-left: var(--s4); }
  .casefile .cfrow > form.box { grid-column: 2 / -1; grid-row: auto; margin: var(--s2) 0 0; }
  table.tidy .row-actions form.inline { flex-wrap: wrap; }
  table.tidy .row-actions input[type=text] { flex: 1 1 160px; }
  ul.files > li { grid-template-columns: 16px minmax(0, 1fr); }
  ul.files .num { grid-column: 2; }
}
form.plain > p.muted { font-size: var(--t1); line-height: var(--l1); }
ul.files .coverage ul { margin: var(--s1) 0 0; padding-left: var(--s4); }
ul.files .rec-note { display: block; }
/* a file's block: the untested format's short notice in view, the detail in its Read more */
ul.files p.format-short { margin: 0; }
ul.files p.format-short strong { font-weight: 600; color: var(--ink); }
ul.files .coverage details.readmore { margin: var(--s1) 0 0; }
ul.files .coverage details.readmore > p { margin: 0 0 var(--s1); }
table.hashes td.hash { white-space: normal; overflow-wrap: anywhere; }
details.add-files { margin: var(--s1) 0 var(--s2); }
.uploads { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: var(--s5); }
.uploads form.box { margin: 0; }
.uploads form.box input[type=file] { width: 100%; margin: 0 0 var(--s2); }
.uploads form.box p .muted { display: block; margin-top: var(--s1); font-size: var(--t1);
  line-height: var(--l1); }
.removed ul { list-style: none; display: flex; flex-wrap: wrap; gap: var(--s2);
  margin: 0 0 var(--s3); padding: 0; }
.removed li { display: inline-flex; align-items: center; gap: var(--s2); margin: 0; }
ul.ready { list-style: none; margin: 0 0 var(--s3); padding: 0; }
ul.ready li { margin: 0 0 var(--s1); padding-left: var(--s4);
  text-indent: calc(-1 * var(--s4)); color: var(--muted); }
ul.ready li::before { content: ""; display: inline-block; width: var(--dot);
  height: var(--dot); margin-right: var(--s2); border-radius: 50%;
  border: 2px solid var(--muted); }
ul.ready li.ok::before { background: var(--muted); }
ul.ready li.todo { color: var(--ink); }
ul.ready li.todo::before { border-color: var(--accent); }
.checks { display: grid; gap: var(--s2); margin: 0 0 var(--s3); }
.checks label { display: flex; align-items: flex-start; gap: var(--s3); margin: 0;
  max-width: 88ch; padding: var(--s3) var(--s4); background: var(--well);
  border-radius: var(--radius-l); cursor: pointer; }
details.options { margin: 0 0 var(--s3); }
details.options > summary { color: var(--muted); }

/* Audit progress: the share of claims finished, as a plain bar under the count. It moves when
   the page refreshes itself; nothing runs between refreshes, and no bar pretends to. */
/* the audit's progress (/run): the head and the claims table in one column */
.pg-run, main:has(> .pg-run) > .banner { max-width: 880px; }
.pg-run .inline-actions { margin: var(--s4) 0; }
.pg-run .inline-actions a.button { min-height: 40px; padding: 0 var(--s5); }
.pg-run table.runlist td:nth-child(2) { font-weight: 600; }
.pg-run table.runlist td:nth-child(2) a { text-decoration: none; }
.pg-run table.runlist td:first-child, .pg-run table.runlist td:nth-child(3) {
  color: var(--muted); }
progress.run { display: block; width: 100%; max-width: var(--measure); height: var(--s2);
  margin: 0 0 var(--s4); border: 0; border-radius: var(--radius-pill); background: var(--sunk);
  color: var(--accent); -webkit-appearance: none; appearance: none; overflow: hidden; }
progress.run::-webkit-progress-bar { background: var(--sunk); }
progress.run::-webkit-progress-value { background: var(--accent); }
progress.run::-moz-progress-bar { background: var(--accent); }

/* On a phone the audit's progress table stacks. */
@media (max-width: 600px) {
  /* Audit progress: the claim and its finding first, so the finding is never off-screen;
     the state and counts on a small line under it, each count named by its data-label. */
  table.runlist, table.runlist tbody { display: block; }
  table.runlist thead { position: absolute; width: 1px; height: 1px; overflow: hidden;
    clip-path: inset(50%); }
  table.runlist tbody tr { display: grid; grid-template-columns: auto auto auto minmax(0, 1fr);
    gap: var(--s1) var(--s3); padding: var(--s3) var(--s4);
    border-bottom: 1px solid var(--line); }
  table.runlist tbody tr:last-child { border-bottom: 0; }
  table.runlist tbody td { display: block; padding: 0; border: 0; grid-row: 2;
    font-size: var(--t1); line-height: var(--l1); color: var(--muted); }
  table.runlist tbody td:nth-child(1) { grid-column: 1; grid-row: 1 / span 2; }
  table.runlist tbody td:nth-child(2) { grid-column: 2; grid-row: 1; }
  table.runlist tbody td:nth-child(6) { grid-column: 3 / -1; grid-row: 1; }
  table.runlist tbody td:nth-child(2), table.runlist tbody td:nth-child(6) {
    font-size: var(--t2); line-height: var(--l2); color: var(--ink); }
  /* a long claim id wraps instead of pushing the finding past the edge */
  table.runlist tbody td:nth-child(2) { min-width: 0; overflow-wrap: anywhere; }
  /* an empty cell (a claim not labeled yet) shows no label with nothing after it */
  table.runlist tbody td[data-label]:not(:empty)::before { content: attr(data-label) " "; }
}
"""

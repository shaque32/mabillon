"""The parts pages are made of: a page's head, its next step, cards, rows, folds, notices, forms,
a conversation, and the plain page.

One drawing of each, so a page learned is a pattern learned: the title, what stands and the one
solid button are in the same place on every page; a limit, a fold and a refusal look the same
wherever they are. ui/parts.py writes most of the markup. The classes start with k- (cv- for a
conversation, pl- for the plain page), so nothing here meets a class of the pages that keep
their own look (Claims, a claim, Timeline, the top bar). A page module never restyles one of
these classes: it adds its own, under its own prefix, in its own file.
"""

CSS = """
/* ---- every page but the three that keep their own look: an account, a file's name or a link can
   be one run of letters longer than any line. It breaks where its line ends, and never pushes the
   page sideways or runs out of its box */
main [class*="pg-"]:not(.pg-claims, .pg-claim, .pg-timeline) { overflow-wrap: anywhere; }

/* ---- the top of a page: the way back and the pager, the title with what the page is for, then
   how things stand in words with the page's one solid button beside them */
.k-head { margin: 0 0 var(--s5); }
.k-back { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
  gap: var(--s2) var(--s4); max-width: none; margin: 0 0 var(--s3);
  font: 500 var(--t1)/var(--l1) var(--sans); }
.k-back a:not(.step) { display: inline-flex; align-items: center; gap: var(--s1);
  color: var(--muted); text-decoration: none; }
.k-back a:not(.step):hover { color: var(--ink); }
.k-title { display: flex; flex-wrap: wrap; align-items: flex-start;
  justify-content: space-between; gap: var(--s2) var(--s4); }
main .k-head h1 { margin: 0; overflow-wrap: anywhere; }
.k-head h1.small { font: 600 var(--t4)/var(--l4) var(--sans); }
.k-purpose { max-width: var(--measure); margin: var(--s1) 0 0; color: var(--muted); }
.k-acts { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s2) var(--s3); }
.k-acts button, .k-acts a.button { margin: 0; }
.k-state { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s2) var(--s4);
  margin: var(--s4) 0 0; }
.k-state p { max-width: none; margin: 0; font: 600 var(--t3)/var(--l3) var(--sans); }
.k-state small { font-weight: 400; }
.k-state button, .k-state a.button { margin: 0; }
/* a line that waits on the examiner: a ring in the accent before its first word */
.k-you { position: relative; padding-left: var(--s4); }
.k-you::before { content: ""; position: absolute; left: 0; top: 0; width: var(--dot);
  height: var(--dot); border: 2px solid var(--accent); border-radius: 50%;
  translate: 0 calc(0.5lh - 4px); }
/* the pages that belong together, as links that look like tabs */
.k-tabs { display: flex; gap: var(--s5); margin: var(--s4) 0 var(--s5);
  border-bottom: 1px solid var(--line); }
.k-tabs a { padding: 0 0 var(--s2); border-bottom: 2px solid transparent; translate: 0 1px;
  font: 500 var(--t2)/var(--l2) var(--sans); color: var(--muted); text-decoration: none; }
.k-tabs a:hover { color: var(--ink); }
.k-tabs a[aria-current] { color: var(--ink); border-bottom-color: var(--accent); }
/* previous, where you are, next */
.k-pager { display: inline-flex; align-items: center; gap: var(--s2);
  font: 500 var(--t1)/var(--l1) var(--sans); white-space: nowrap; }
.k-pager .step { display: inline-flex; align-items: center; justify-content: center; width: 28px;
  height: 28px; color: var(--ink); background: var(--surface);
  border: 1px solid var(--line-strong); border-radius: var(--radius); text-decoration: none; }
.k-pager a.step:hover { background: var(--well); }
.k-pager span.step { color: var(--muted); background: transparent; border-color: var(--line); }

/* ---- the next thing to do, on a page whose job is to say it */
.k-next { padding: var(--s5); background: var(--surface); border: 1px solid var(--accent-line);
  border-radius: var(--radius); }
.k-next .step { margin: 0 0 var(--s1); font: 500 var(--t1)/var(--l1) var(--sans);
  color: var(--accent); }
.k-next h2 { margin: 0 0 var(--s2); font: 600 var(--t4)/var(--l4) var(--sans); }
.k-next p { margin: 0 0 var(--s4); }
.k-next > :last-child { margin-bottom: 0; }
/* a step's mark: a number while it waits, filled when it is the one to do, a check when done */
.k-mark { display: inline-grid; place-items: center; flex: none; width: 24px; height: 24px;
  background: var(--surface); border: 1.5px solid var(--line-strong); border-radius: 50%;
  font: 600 var(--t1)/var(--l1) var(--sans); font-variant-numeric: tabular-nums;
  color: var(--muted); }
.k-mark svg.i { width: 14px; height: 14px; }
.k-mark.now { background: var(--accent); border-color: var(--accent); color: var(--surface); }
.k-mark.done { background: var(--sunk); border-color: var(--sunk); color: var(--ink); }
.k-mark.stop { border-color: var(--signal); color: var(--signal); }
/* the steps as rows, each a link with its facts (Case overview, Set up and run) */
.k-steps { margin: 0; padding: 0; list-style: none; background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius); }
.k-steps li { position: relative; display: grid;
  grid-template-columns: 24px 200px minmax(0, 1fr) auto; gap: var(--s1) var(--s3);
  align-items: baseline; max-width: none; margin: 0; padding: var(--s3) var(--s4);
  border-top: 1px solid var(--line); }
.k-steps li:first-child { border-top: 0; border-radius: var(--radius) var(--radius) 0 0; }
.k-steps li:last-child { border-radius: 0 0 var(--radius) var(--radius); }
.k-steps .k-mark { align-self: start; }
.k-steps b a { color: var(--ink); text-decoration: none; }
.k-steps b a::after { content: ""; position: absolute; inset: 0; }
.k-steps li:hover { background: var(--paper); }
.k-steps .f { color: var(--muted); }
.k-steps .f p { max-width: none; margin: 0; }
/* a link or a button inside a row that is itself a link stays its own target */
.k-steps .f a, .k-steps .f button { position: relative; z-index: 1; }
.k-steps li[aria-current] { background: var(--accent-wash); }
.k-steps li[aria-current] .f { color: var(--ink); }
.k-steps .go { display: inline-flex; align-self: center; color: var(--muted); }

/* ---- cards, lists and rows */
.k-card { margin: 0 0 var(--s4); padding: var(--s5); background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius); }
.k-card > :first-child { margin-top: 0; }
.k-card > :last-child { margin-bottom: 0; }
.k-card > h2 { margin: 0 0 var(--s2); }
/* a heading over a list: what it holds, how many, and in one line what to do with them */
.k-gh { display: flex; flex-wrap: wrap; align-items: center; gap: 0 var(--s2);
  margin: var(--s6) 0 var(--s3); }
.k-gh h2 { display: inline-flex; align-items: center; gap: var(--s2); margin: 0; }
.k-gh .ct { font: 500 var(--t2)/var(--l2) var(--sans); color: var(--muted);
  font-variant-numeric: tabular-nums; }
.k-gh .ct.you { color: var(--accent); font-weight: 600; }
.k-gh p { flex: 1 0 100%; max-width: none; margin: 0; color: var(--muted); }
.k-gh .end { margin-left: auto; font: 500 var(--t1)/var(--l1) var(--sans); }
.k-list { margin: 0; padding: 0; list-style: none; background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius); }
/* a row that opens what it names: the one link in it (class cover) spans the row */
.k-row { position: relative; display: grid;
  grid-template-columns: 136px minmax(0, 1fr) minmax(0, 1fr) 16px; gap: var(--s1) var(--s4);
  align-items: baseline; max-width: none; margin: 0; padding: var(--s3) var(--s4);
  border-top: 1px solid var(--line); }
.k-row:first-child { border-top: 0; border-radius: var(--radius) var(--radius) 0 0; }
.k-row:last-child { border-radius: 0 0 var(--radius) var(--radius); }
.k-row:only-child { border-radius: var(--radius); }
.k-row:hover { background: var(--paper); }
.k-row p { max-width: none; margin: 0; }
.k-row .nm b { display: block; font: 600 var(--t2)/var(--l2) var(--sans); }
.k-row .nm small { display: block; }
.k-row .by { display: block; font-size: var(--t1); line-height: var(--l1); color: var(--muted); }
.k-row .go a, .k-go { display: inline-flex; align-items: center; gap: var(--s2);
  font: 600 var(--t2)/var(--l2) var(--sans); color: var(--accent); text-decoration: none; }
.k-row .cover::after { content: ""; position: absolute; inset: 0; border-radius: var(--radius); }
.k-row .cover:focus-visible { outline: 0; }
.k-row .cover:focus-visible::after { outline: 2px solid var(--accent); outline-offset: -2px; }
.k-row > svg.i, .k-row > a.cover { align-self: center; color: var(--muted); }
.k-row > a.cover svg.i { display: block; }
/* a verdict inside a row or a sentence is its mark and its words, no pill (ui/pages.py _pill) */
.k-row .verdict, .k-claims .verdict, .k-plain .verdict, .verdict.k-plain { min-height: 0;
  padding: 0; background: none; border: 0; white-space: normal; }
.k-row .verdict .w, .k-claims .verdict .w, .k-plain .verdict .w { align-self: baseline; }
/* one line that names a claim, anywhere outside Claims: link, words, status */
.k-claims { margin: 0; padding: 0; list-style: none; }
.k-claims li { display: grid; grid-template-columns: 48px minmax(0, 1fr) auto;
  gap: var(--s1) var(--s3); align-items: baseline; max-width: none; margin: 0;
  padding: var(--s2) 0; border-top: 1px solid var(--line); }
.k-claims li:first-child { border-top: 0; }
.k-claims a { font-weight: 600; }
/* facts: the name of a thing at the left, the thing at the right */
.k-facts { display: grid; grid-template-columns: minmax(120px, max-content) minmax(0, 1fr);
  gap: var(--s2) var(--s5); margin: 0; }
.k-facts dt { color: var(--muted); }
.k-facts dd { max-width: none; margin: 0; overflow-wrap: anywhere; }
/* short findings, each behind a mark */
.k-ticks { margin: 0; padding: 0; list-style: none; }
.k-ticks li { display: flex; gap: var(--s2); margin: 0 0 var(--s2); }
.k-ticks svg.i { translate: 0 3px; }
/* the document's own words, and where they stand */
.k-doc { max-width: var(--measure); margin: 0; padding: 0 0 0 var(--s4);
  border-left: 3px solid var(--line-strong); font: 400 var(--t3)/var(--l3) var(--sans); }
.k-src { max-width: none; margin: var(--s2) 0 0; font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }

/* ---- two columns: the work at the left, what it is judged by at the right (split), or the work
   with a narrower column of help or facts beside it (aside) */
.k-split { display: grid; grid-template-columns: minmax(0, 43fr) minmax(0, 57fr);
  gap: var(--s6); align-items: start; }
.k-split > .stay { position: sticky; top: calc(var(--top) + var(--s4)); }
.k-aside { display: grid; grid-template-columns: minmax(0, 1fr) 320px; gap: var(--s6);
  align-items: start; }

/* ---- things that fold. The title says what is inside and how many; the folded text stays on
   the page */
.k-folds { background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--radius); }
.k-folds > details { margin: 0; border-top: 1px solid var(--line); }
.k-folds > details:first-child { border-top: 0; }
.k-folds > details > summary { display: flex; align-items: baseline; gap: var(--s3); width: auto;
  margin: 0; padding: var(--s3) var(--s4); }
.k-folds > details > summary::before { order: 9; flex: none; align-self: center;
  margin: 0 0 0 auto; translate: 0 -2px; }
.k-folds > details[open] > summary::before { translate: 0 2px; }
.k-folds > details > summary small { font-weight: 400; }
.k-folds > details > .in { padding: 0 var(--s4) var(--s4); }
.k-folds > details > .in > :last-child { margin-bottom: 0; }
/* a word explained where it stands: a dotted underline, the meaning opens under it */
.k-term { display: inline; margin: 0; }
.k-term > summary { display: inline; margin: 0; padding: 0; border-radius: 0;
  text-decoration: underline dotted 1.5px var(--muted); text-underline-offset: 0.25em; }
.k-term > summary::before { content: none; }
.k-term:not([open])::details-content { display: none; }
.k-term > span { display: block; margin: var(--s1) 0 var(--s2); padding: var(--s2) var(--s3);
  background: var(--well); border-radius: var(--radius); font-size: var(--t1);
  line-height: var(--l1); color: var(--ink); }

/* ---- notices inside a page: something to know (plain), something that waits on the examiner
   (you), a refusal or an error (err) */
.k-note { display: grid; grid-template-columns: 16px minmax(0, 1fr); gap: 0 var(--s3);
  margin: 0 0 var(--s4); padding: var(--s3) var(--s4); background: var(--well);
  border-radius: var(--radius); }
.k-note > svg.i { color: var(--muted); translate: 0 3px; }
.k-note p { max-width: none; margin: 0 0 var(--s2); }
.k-note > div > :last-child { margin-bottom: 0; }
.k-note .k-acts { margin-top: var(--s3); }
.k-note.you { background: var(--accent-wash); }
.k-note.you > svg.i { color: var(--accent); }
.k-note.err { background: var(--signal-wash); }
.k-note.err > svg.i { color: var(--signal); }
/* a limit that stays in view beside what it limits: small, never folded */
.k-limit { display: flex; gap: var(--s2); max-width: none; margin: var(--s2) 0;
  font-size: var(--t1); line-height: var(--l1); color: var(--ink); }
.k-limit svg.i { width: 14px; height: 14px; color: var(--muted); translate: 0 2px; }
/* how to read what is above: tier, time zone, rows, coverage */
.k-read { display: grid; gap: var(--s1); font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }
.k-read p { max-width: none; margin: 0; }
.k-read b { color: var(--ink); font-weight: 500; }
/* nothing here yet: what it will hold, and the one thing to do */
.k-empty { padding: var(--s6) var(--s5); background: var(--surface);
  border: 1px dashed var(--line-strong); border-radius: var(--radius); }
.k-empty h2 { margin: 0 0 var(--s1); }
.k-empty p { margin: 0 0 var(--s4); color: var(--muted); }
.k-empty > :last-child { margin-bottom: 0; }

/* ---- forms. A field: its name, one line of help, the control, then what is wrong with it */
.k-field { display: grid; gap: var(--s1); max-width: 520px; margin: 0 0 var(--s4); }
.k-field > label, .k-field > .lab { margin: 0; font: 600 var(--t2)/var(--l2) var(--sans); }
.k-field > small { margin: 0 0 var(--s1); }
.k-field :is(input[type=text], input[type=password], input[type=file], textarea) { width: 100%; }
.k-err { display: flex; gap: var(--s2); max-width: none; margin: var(--s1) 0 0;
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--signal); }
.k-err svg.i { width: 14px; height: 14px; translate: 0 2px; }
.k-field:has(.k-err) :is(input, textarea, select) { border-color: var(--signal); }
/* one of several, each with what it means: the whole box is the choice */
.k-choices { display: grid; gap: var(--s2); margin: 0 0 var(--s4); }
.k-choices > legend { margin: 0 0 var(--s2); font: 600 var(--t2)/var(--l2) var(--sans); }
.k-choices label:has(> input[type=radio]) { display: grid;
  grid-template-columns: 18px minmax(0, 1fr); gap: 0 var(--s3); margin: 0;
  padding: var(--s3) var(--s4); background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: var(--radius); }
.k-choices label:hover { background: var(--paper); }
.k-choices label:has(> input:checked) { border-color: var(--accent);
  background: var(--accent-wash); }
.k-choices b { display: block; font-weight: 600; }
.k-choices small { display: block; }
/* a decision: the question, one required choice for each part, one reason, one button. Nothing
   is chosen beforehand, and Enter never records it (ui/pages.py NO_ENTER) */
.k-ask { display: grid; gap: var(--s3); padding: var(--s4) var(--s5); }
.k-ask h3 { margin: 0; font: 600 var(--t3)/var(--l3) var(--sans); }
.k-ask p { max-width: none; margin: 0; }
.k-ask .part { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s2) var(--s4);
  margin: 0; padding: var(--s3) 0 0; border-top: 1px solid var(--line); }
.k-ask .part > p { flex: 1 1 280px; font-weight: 500; }
.k-ask .part > p small { display: block; font-weight: 400; }
.k-pick { display: inline-flex; flex-wrap: wrap; gap: var(--s2); }
.k-pick label:has(> input[type=radio]) { display: inline-flex; align-items: center;
  gap: var(--s2); min-height: var(--control); margin: 0; padding: 0 var(--s3);
  background: var(--surface); border: 1px solid var(--line-strong); border-radius: var(--radius);
  font: 500 var(--t2)/var(--l2) var(--sans); white-space: nowrap; }
.k-pick label:hover { background: var(--well); }
.k-pick label:has(> input:checked) { border-color: var(--accent);
  background: var(--accent-wash); }
.k-pick input[type=radio] { width: 16px; height: 16px; translate: none; }
.k-ask .why { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: end;
  gap: var(--s1) var(--s3); }
.k-ask .why label { grid-column: 1 / -1; margin: 0; font: 500 var(--t1)/var(--l1) var(--sans); }
.k-ask .why textarea { min-height: var(--control); height: var(--control); field-sizing: content;
  padding: var(--s1) var(--s3); }
.k-ask .why button { margin: 0; }
.k-ask .after { font-size: var(--t1); line-height: var(--l1); color: var(--muted); }
/* find and narrow a list: plain links and one field */
.k-filter { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s2) var(--s3);
  margin: 0 0 var(--s4); }
.k-filter .end { margin-left: auto; }
.k-find { display: inline-flex; align-items: stretch; height: var(--control);
  background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: var(--radius); }
.k-find:focus-within { outline: 2px solid var(--accent); outline-offset: 0; }
.k-find label { display: flex; align-items: center; gap: var(--s2); margin: 0;
  padding: 0 0 0 var(--s3); color: var(--muted); }
.k-find input[type=search] { width: 220px; min-width: 0; height: 100%;
  padding: 0 var(--s2) 0 0; border: 0; outline: 0; background: transparent; }
.k-find button { min-height: 0; margin: 0; padding: 0 var(--s3); border: 0;
  border-left: 1px solid var(--line); border-radius: 0 var(--radius) var(--radius) 0;
  font: 500 var(--t1)/var(--l1) var(--sans); }
/* two or three ways to see the same list */
.k-seg { display: inline-flex; background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: var(--radius); }
.k-seg a { display: inline-flex; align-items: center; gap: var(--s1); height: 34px;
  padding: 0 var(--s4); border-left: 1px solid var(--line-strong);
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); text-decoration: none; }
.k-seg a:first-child { border-left: 0; border-radius: var(--radius) 0 0 var(--radius); }
.k-seg a:last-child { border-radius: 0 var(--radius) var(--radius) 0; }
.k-seg a:only-child { border-radius: var(--radius); }
.k-seg a:hover { color: var(--ink); }
.k-seg a[aria-current] { background: var(--sunk); color: var(--ink); }

/* ---- a conversation as rows in time order: time, who, words, the row in the file. This phone's
   own messages are ink and stand a step in. The record in question has the accent's edge */
.cv { background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); }
.cv-head { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: var(--s1) var(--s4);
  padding: var(--s4) var(--s5); border-bottom: 1px solid var(--line); }
.cv-head h2, .cv-head h3 { margin: 0; font: 600 var(--t3)/var(--l3) var(--sans); }
.cv-head p { grid-column: 1 / -1; max-width: none; margin: 0; font-size: var(--t1);
  line-height: var(--l1); color: var(--muted); }
.cv-head p b { color: var(--ink); font-weight: 500; }
.cv-key { display: flex; flex-wrap: wrap; gap: var(--s1) var(--s4); }
.cv-key .sw { display: inline-block; width: 12px; height: 12px; margin-right: var(--s1);
  border-radius: var(--radius-s); vertical-align: -1px; background: var(--ink); }
.cv ol { list-style: none; margin: 0; padding: 0; }
.cv-day { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 var(--s3); margin: 0;
  max-width: none; padding: var(--s3) var(--s5) var(--s1);
  font: 600 var(--t1)/var(--l1) var(--sans); }
.cv-day span { font-weight: 400; color: var(--muted); }
.cv-m { display: grid; grid-template-columns: 104px 112px minmax(0, 1fr) auto;
  gap: 0 var(--s3); align-items: baseline; max-width: none; margin: 0;
  padding: var(--s1) var(--s5); position: relative; }
/* a conversation of many people: their names take more room */
.cv.cv-many .cv-m { grid-template-columns: 104px 168px minmax(0, 1fr) auto; }
.cv-m .t { font-size: var(--t1); line-height: var(--l1); font-variant-numeric: tabular-nums;
  white-space: nowrap; }
.cv-m .w { font-size: var(--t1); line-height: var(--l1); }
.cv-m .w small { display: block; }
.cv-m.out .w { font-weight: 600; }
.cv-m.out .w small { font-weight: 400; }
.cv-m .b { display: grid; justify-items: start; gap: var(--s1); min-width: 0; }
.cv-m.out .b { padding-left: var(--s6); }
.cv-m .x { padding: var(--s1) var(--s3); border: 1px solid transparent;
  border-radius: var(--radius); background: var(--well); white-space: pre-wrap; }
.cv-m.out .x { background: var(--ink); color: var(--surface); }
.cv-m .x.none { padding-left: 0; background: none; color: var(--muted); }
/* a message the document or the exhibit leaves out: a dashed edge, and the words say it */
.cv-m.left .x { border: 1px dashed var(--ink); }
.cv-m.left.out .x { border-color: var(--muted); outline: 1px dashed var(--ink);
  outline-offset: 2px; }
.cv-m.left .x.none { padding-left: var(--s3); }
.cv-m.left.out .x.none { outline: 0; border-color: var(--ink); }
.cv-m .f { display: flex; align-items: center; gap: var(--s1); font-size: var(--t1);
  line-height: var(--l1); }
.cv-m .f svg.i { width: 14px; height: 14px; }
.cv-m .g { display: flex; flex-wrap: wrap; gap: 0 var(--s3);
  font: 500 var(--t1)/var(--l1) var(--sans); }
.cv-m .g .me { display: inline-flex; align-items: center; gap: var(--s1); color: var(--accent);
  font-weight: 600; }
.cv-m .g .me svg.i { width: 14px; height: 14px; }
.cv-m details { margin: 0; font-size: var(--t1); line-height: var(--l1); color: var(--muted); }
.cv-m details > summary { margin: 0; padding: 0; white-space: nowrap; }
.cv-m:has(> details[open]) > details { grid-column: 1 / -1; padding-top: var(--s2); }
.cv-m dl { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 0 var(--s4);
  margin: var(--s1) 0 var(--s2); }
.cv-m dd { max-width: none; margin: 0; color: var(--ink); }
.cv li.cv-m.target { margin: var(--s1) 0; padding-top: var(--s3); padding-bottom: var(--s3);
  background: var(--accent-wash); }
/* its bar takes no room, so every row starts where the day above it does */
.cv li.cv-m.target::before { content: ""; position: absolute; inset: 0 auto 0 0;
  border-left: 3px solid var(--accent); }
.cv-m.target:not(.out) .x { background: var(--surface); }
.cv-more { margin: 0; border-bottom: 1px solid var(--line); }
.cv-more.after { margin-top: var(--s2); border: 0; border-top: 1px solid var(--line); }
.cv-more.after + .cv-more.after { margin-top: 0; }
.cv ol + .cv-foot { margin-top: var(--s2); }
.cv-more > summary { width: auto; margin: 0; padding: var(--s3) var(--s5); border-radius: 0;
  font: 500 var(--t1)/var(--l1) var(--sans); }
.cv-foot { padding: var(--s3) var(--s5); background: var(--paper);
  border-top: 1px solid var(--line); border-radius: 0 0 var(--radius) var(--radius); }

/* ---- the plain page (an exhibit, one line of an exhibit, Quoted messages, the messages around a
   quote, Gaps in the records, Examiner activity): one column, one sentence that says the
   finding, one card of plain rows. The only mark is the highlighter on quoted words. What is
   kept for the record stands in one fold at the end */
.pl { max-width: 800px; }
main:has(> .pl) > .banner { max-width: 800px; }
main .pl h1 { margin: 0; overflow-wrap: anywhere; }
.pl h2 { margin: var(--s6) 0 var(--s3); }
.pl p { max-width: none; margin: 0; }
.pl .pl-back { margin: 0 0 var(--s2); }
.pl .pl-back a { color: var(--muted); text-decoration-color: var(--line-strong); }
.pl .pl-back a:hover { color: var(--ink); }
.pl .pl-say { margin: var(--s3) 0 0; font: 400 var(--t3)/var(--l3) var(--sans);
  color: var(--ink); text-wrap: balance; }
.pl .pl-note { max-width: var(--measure); margin: var(--s4) 0 0; color: var(--muted);
  text-wrap: pretty; }
.pl .pl-say + .pl-note { margin-top: var(--s2); }
.pl .k-tabs { margin: var(--s4) 0 0; }
.pl .k-tabs + .pl-say { margin-top: var(--s5); }
.pl .pl-doc { max-width: var(--measure); margin: var(--s4) 0 0; padding: 0 0 0 var(--s4);
  border-left: 3px solid var(--line-strong); font: 400 var(--t2)/var(--l2) var(--sans); }
.pl .pl-doc + .pl-say { margin-top: var(--s4); }
.pl-card { margin: var(--s5) 0 0; padding: var(--s5); background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius); }
.pl table { margin: 0; background: none; border: 0; border-radius: 0; }
.pl :is(thead, tbody) tr > :is(th, td) { padding: var(--s2) var(--s4) var(--s2) 0;
  background: none; border: 0; border-radius: 0; font: 400 var(--t2)/var(--l2) var(--sans); }
.pl :is(thead, tbody) tr > :is(th, td):last-child { padding-right: 0; }
/* messages: time, sender, words, and at the right what the exhibit or the document does */
.pl .pl-day { display: flex; flex-wrap: wrap; gap: 0 var(--s4); margin: 0 0 var(--s2); }
.pl * + .pl-day { margin-top: var(--s5); }
.pl-day b { font-weight: 600; }
.pl-day span { color: var(--muted); }
.pl-talk .t { width: 88px; color: var(--muted); white-space: nowrap; }
.pl-talk .f { width: 136px; color: var(--muted); }
.pl-talk .n { width: 1%; color: var(--muted); text-align: right; white-space: nowrap; }
.pl-talk .n b { font-weight: 400; color: var(--ink); }
.pl-talk .n a { color: inherit; text-decoration-color: var(--line-strong); }
.pl-talk mark { border-bottom: 0; }
.pl-talk tr.here .w { font-weight: 600; }
.pl-talk .file { color: var(--muted); }
/* the rest of the conversation, folded where it belongs: above and below */
.pl-card details { margin: 0; }
.pl-card details > summary { width: fit-content; margin: 0; padding: 0; color: var(--accent);
  text-decoration: underline 1px var(--accent-line); text-underline-offset: 0.2em; }
.pl-card details > summary::before { content: none; }
.pl-card details > summary:hover { background: none; text-decoration-color: var(--accent); }
.pl-card details[open] > summary { margin: 0 0 var(--s4); }
.pl-card details + *, .pl-card * + details { margin-top: var(--s5); }
/* a list you read down: a hairline between rows, nothing else */
.pl .pl-list thead tr > th { padding-top: 0; font: 400 var(--t1)/var(--l1) var(--sans);
  color: var(--muted); }
.pl .pl-list tbody tr > td { padding-top: var(--s3); padding-bottom: var(--s3);
  border-top: 1px solid var(--line); }
.pl-list .r { text-align: right; white-space: nowrap; }
.pl-list .no { color: var(--muted); white-space: nowrap; }
.pl-list td a { color: var(--ink); }
.pl-list td a:hover, .pl-talk .n a:hover { color: var(--accent); }
/* what else there is: one line each, a link, a button or a fold */
.pl-end { margin: var(--s6) 0 0; border-bottom: 1px solid var(--line); }
.pl .pl-end > p, .pl-end > details, .pl-end > form { margin: 0;
  border-top: 1px solid var(--line); }
.pl .pl-end > p, .pl-end > form { display: flex; flex-wrap: wrap; align-items: center;
  justify-content: space-between; gap: var(--s1) var(--s4); padding: var(--s3) 0; }
.pl-end > details > summary { display: flex; align-items: center;
  justify-content: space-between; width: auto; margin: 0; padding: var(--s3) 0;
  border-radius: 0; }
.pl-end > details > summary:hover { background: none;
  text-decoration: underline var(--line-strong); text-underline-offset: 0.2em; }
.pl-end > details > summary::before { order: 2; flex: none; margin: 0 var(--s1) 0 0; }
.pl-end > details > .in { padding: 0 0 var(--s4); }
.pl-end > details > .in > * + * { margin-top: var(--s3); }
.pl-end .in p, .pl-end .in li { max-width: var(--measure); }
.pl-end button { margin: 0; }
.pl-recs { overflow-x: auto; }
.pl .pl-recs :is(thead, tbody) tr > :is(th, td) { padding: var(--s1) var(--s4) var(--s1) 0;
  font: 400 var(--t1)/var(--l1) var(--sans); white-space: nowrap; }
.pl-recs th { color: var(--muted); }
.pl .pl-recs :is(thead, tbody) tr > td.w { min-width: 24ch; white-space: normal; }
.pl-recs td:not(.w) .q { white-space: nowrap; }

/* ---- narrower windows */
@media (max-width: 1100px) {
  .k-split { grid-template-columns: minmax(0, 1fr); gap: var(--s5); }
  .k-split > .stay { position: static; }
}
@media (max-width: 960px) {
  .k-aside { grid-template-columns: minmax(0, 1fr); gap: var(--s5); }
}
@media (max-width: 600px) {
  :is(.k-head, .k-next, .k-ask, .k-empty) :is(button:not(.vh), a.button) { min-height: 44px; }
  .k-state :is(a.button, form, button:not(.vh)), .k-next .k-acts form { flex: 1 0 100%; }
  .k-state form button:not(.vh) { width: 100%; }
  .k-tabs { gap: var(--s4); overflow-x: auto; }
  .k-tabs a { padding-bottom: var(--s3); white-space: nowrap; }
  .k-next, .k-card { padding: var(--s4); }
  :is(.k-next, .k-empty) :is(button:not(.vh), a.button) { width: 100%; }
  .k-steps li { grid-template-columns: 24px minmax(0, 1fr) auto; }
  .k-steps .f { grid-column: 2 / 4; }
  .k-steps .go { grid-column: 3; grid-row: 1; }
  .k-row { grid-template-columns: minmax(0, 1fr); padding: var(--s3) var(--s4); }
  .k-row .nm { display: flex; align-items: baseline; gap: var(--s2); }
  .k-row > svg.i, .k-row > a.cover svg.i { display: none; }
  .k-claims li { grid-template-columns: 48px minmax(0, 1fr); }
  .k-claims li > .verdict { grid-column: 2; justify-self: start; }
  .k-facts { grid-template-columns: minmax(0, 1fr); gap: 0; }
  .k-facts dd { margin: 0 0 var(--s3); }
  .k-ask { padding: var(--s4); }
  .k-pick { display: grid; flex: 1 0 100%; }
  .k-pick label:has(> input[type=radio]) { min-height: 44px; }
  .k-ask .why { grid-template-columns: minmax(0, 1fr); gap: var(--s2) var(--s3); }
  .k-ask .why textarea { height: auto; min-height: 66px; }
  .k-filter .end { margin-left: 0; }
  .k-find { flex: 1 0 100%; height: 44px; }
  .k-find label { flex: 1; }
  .k-find input[type=search] { width: 100%; }
  .k-seg { flex: 1 0 100%; }
  .k-seg a { flex: 1; justify-content: center; height: 42px; padding: 0 var(--s2); }
  .cv-head, .cv-foot, .cv-more > summary, .cv-day { padding-left: var(--s4);
    padding-right: var(--s4); }
  .cv-head { grid-template-columns: minmax(0, 1fr); }
  .cv-m, .cv.cv-many .cv-m { grid-template-columns: auto minmax(0, 1fr) auto;
    grid-template-areas: "t w p" "b b b"; gap: var(--s1) var(--s3);
    padding: var(--s2) var(--s4); }
  .cv-m .t { grid-area: t; }
  .cv-m .w { grid-area: w; }
  .cv-m .b { grid-area: b; }
  .cv-m > details { grid-area: p; }
  .cv-m:has(> details[open]) > details { grid-area: auto; grid-column: 1 / -1;
    padding-top: 0; }
  .pl table { display: table; overflow: visible; }
  .pl-card { padding: var(--s4); }
  .pl .pl-talk, .pl .pl-talk tbody { display: block; }
  .pl .pl-talk tr { display: grid; grid-template-columns: auto minmax(0, 1fr) auto;
    column-gap: var(--s3); padding: var(--s2) 0; }
  .pl .pl-talk tbody tr > td { width: auto; padding: 0; }
  .pl-talk .w { grid-row: 2; grid-column: 1 / -1; }
  .pl-talk .n { grid-column: 3; }
}
/* the message after a form, with the one link it may hold: a way back, or on. It stays long
   enough to be read and pressed, and never leaves while the pointer or the keyboard is on it */
.flash.toast a { margin-left: var(--s1); color: inherit; font-weight: 500; white-space: nowrap; }
.flash.toast:has(a) { animation-delay: 20s; }
.flash.toast:is(:hover, :focus-within) { animation: none; }
@media print {
  .k-back, .k-tabs, .k-filter, .k-acts, .k-ask, .pl-back { display: none; }
}
"""

"""One claim (/claim) and one evidence item (/evidence).

This page's own CSS, scoped to its markup (see ui/css/__init__.py): `.pg-claim` wraps the claim
page's split (ledger and main column), `.pg-evidence` the evidence item page.

The claim reads like the site's walk panel (site/index.html `.walk`): the claim, its rows of
facts each with one tag and one small detail line, and one status. Forms sit flat inside their
card (no box in a box), with the reason field and its buttons on one line. Settled evidence,
the rules' working, the other explanations and the secondary forms fold; every word stays.

The look is the Case file skin (ui/theme.py) on the same layout: the claim's text is the serif
headline, the verdict is a stamp-sized pill, each evidence item is a white card, and the
conversation inside it runs edge to edge so the record under review sits on its accent band.
"""

CSS = """
/* ---- one claim: the ledger beside a readable main column. The order is the reading order:
   the claim as the page's serif headline, its verdict as a stamp, why, then what has to be
   true, then the evidence. Hairlines part the sections; each evidence item is a card. */
.split { display: grid; grid-template-columns: 272px minmax(0, 1fr); gap: var(--s7);
  align-items: start; }
aside.side { position: sticky; top: calc(var(--top) + var(--s5));
  max-height: calc(100vh - var(--top) - var(--s7)); overflow-y: auto; scrollbar-width: thin;
  border-radius: var(--radius-l); }
aside.side .ledger .row { padding: var(--s3); }
aside.side .ledger .text { font-size: var(--t1); line-height: var(--l1); color: var(--muted);
  margin-top: var(--s1); display: -webkit-box; -webkit-line-clamp: 2;
  -webkit-box-orient: vertical; overflow: hidden; }
aside.side .ledger .verdict { font-weight: 400; }
/* the open claim: the accent wash, and an accent edge, because the wash alone is fainter than
   the hover fill on the rows beside it */
aside.side .ledger li.on { background: var(--accent-wash); }
aside.side .ledger li.on::before { content: ""; position: absolute; top: 0; bottom: 0; left: 0;
  width: 3px; background: var(--accent); }
aside.side .ledger li.on .text { color: var(--ink); }
.pg-claim .claim-main { min-width: 0; max-width: 820px; }
.pg-claim .claim-head { display: flex; justify-content: space-between; align-items: baseline;
  gap: var(--s3); flex-wrap: wrap; }
.pg-claim .claim-head h1 { font: 600 var(--t1)/var(--l1) var(--sans); margin: 0; }
.pg-claim .claim-head h1 .muted { font-weight: 400; }
blockquote.claimtext { font: 400 var(--t5)/var(--l5) var(--serif); border: 0; padding: 0;
  margin: var(--s2) 0 var(--s5); max-width: 24em; text-wrap: pretty; }

/* the verdict: the page's answer, as a stamp: the shared verdict pill (ui/theme.py) at the
   serif's size. It follows the mark as every pill does: tinted with its finding's wash where
   the mark is solid (support the expert confirmed, contradicted), an edge in the finding's
   color where the mark is a ring, neutral for unproven, and plain white for support that
   rests on the AI reviewer and for a Supported verdict that has not earned its green (no
   v-earned: something changed after the run). */
.pg-claim #verdict { margin: 0 0 var(--s5); }
.pg-claim .vhead { margin: 0 0 var(--s3); }
.pg-claim .vhead h2 { position: absolute; width: 1px; height: 1px; overflow: hidden;
  clip-path: inset(50%); white-space: nowrap; margin: 0; }
.pg-claim #verdict .vhead .verdict { font: 400 var(--t4)/var(--l4) var(--serif);
  gap: var(--s3); white-space: normal; min-height: 48px;
  padding: var(--s2) var(--s5) var(--s2) var(--s4); border-radius: var(--radius-l);
  box-shadow: var(--shadow-1); }
.pg-claim #verdict .vhead .verdict::before { width: var(--s3); height: var(--s3); }
.pg-claim ul.needs { list-style: none; margin: 0 0 var(--s3); padding: 0; }
.pg-claim ul.needs li { margin: 0 0 var(--s1); }
.pg-claim #verdict .gap, .pg-claim #verdict .gap-detail { margin: var(--s2) 0;
  font-size: var(--t1); line-height: var(--l1); color: var(--muted); overflow-wrap: anywhere; }
.pg-claim #verdict .gap b { color: var(--ink); margin-right: var(--s2); }
.pg-claim ol.cited { margin: var(--s1) 0 var(--s4); }
.pg-claim #verdict details.fmt p.format-notice { margin-left: var(--s4); }
.pg-claim #verdict details.fmt > summary strong { font-weight: 400; }
.pg-claim #verdict ul.why-lines { margin: var(--s2) 0 0; padding: 0; list-style: none; }
.pg-claim #verdict ul.why-lines li { margin: 0 0 var(--s1); }
.pg-claim #verdict details.why-tech { margin: var(--s2) 0 0 var(--s4); }
.pg-claim #verdict details.why-tech > summary, .pg-claim #verdict details.why-tech ul,
.pg-claim #verdict details.why-tech p { font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); overflow-wrap: break-word; }
.pg-claim p.signoff { margin: var(--s3) 0 0; }
.pg-claim #verdict > .in.vacts { display: flex; flex-wrap: wrap; align-items: baseline;
  gap: var(--s2) var(--s5); margin-top: var(--s4); padding-top: var(--s3);
  border-top: 1px solid var(--line); }
.pg-claim .vacts > details { margin: 0; }
.pg-claim .vacts > details[open] { flex-basis: 100%; }
.pg-claim .vacts > details.flag > summary { color: var(--muted); }
.pg-claim .vacts form.box + form.box { margin-top: var(--s4); padding-top: var(--s4);
  border-top: 1px solid var(--line); }
.pg-claim .vacts details > p.muted { margin: var(--s3) 0 0; font-size: var(--t1);
  line-height: var(--l1); }

/* where the claim comes from: the printed paragraph and the selection notes, as small lines */
.pg-claim .claim-src { display: grid; gap: var(--s2); margin: 0 0 var(--s5); }
.pg-claim .claim-src details { margin: 0; }
.pg-claim .claim-src details > summary, .pg-claim .claim-src p.caution { color: var(--muted);
  font-size: var(--t1); line-height: var(--l1); }
.pg-claim .claim-src p.caution { margin: 0; padding: 0; border: 0; background: transparent; }

/* what has to be true: one row per part of the claim, its state at the right */
.pg-claim .truths .checklist { list-style: none; padding: 0; margin: 0;
  border-top: 1px solid var(--line); }
/* ">": the row's own rules, never the evidence drawn under it (asm-ev) */
.pg-claim .checklist > li { display: grid; grid-template-columns: minmax(0, 1fr) auto;
  gap: 0 var(--s4); align-items: baseline; margin: 0; max-width: none; padding: var(--s4) 0;
  border-bottom: 1px solid var(--line); }
.pg-claim .checklist > li > .mark { display: none; }
.pg-claim .checklist > li > div > .meta { margin-top: var(--s1); }
.pg-claim .checklist > li > .said { font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); white-space: nowrap; }
/* "Records found" keeps the look it had before color: ink and bold, muted at the AI
   reviewer's tier. It is green only at a tier that earned it: the records themselves
   (observed, derived), counsel's review or an expert's acceptance, so a new tier is not green
   by default. And only on a row the page marks unopposed (_must_be_true in ui/pages.py): the
   rules cover an assumption whatever stands against it, so a covered one with a failed check
   or a contradicting or complicating record no expert dismissed stays ink. */
.pg-claim .checklist > li.ok > .said { color: var(--ink); font-weight: 600; }
.pg-claim .checklist > li.ok[data-tier=ai_reviewed] > .said { color: var(--muted);
  font-weight: 400; }
.pg-claim .checklist > li.ok.unopposed[data-tier=observed] > .said,
.pg-claim .checklist > li.ok.unopposed[data-tier=derived] > .said,
.pg-claim .checklist > li.ok.unopposed[data-tier=counsel_reviewed] > .said,
.pg-claim .checklist > li.ok.unopposed[data-tier=confirmed] > .said { color: var(--support); }
.pg-claim .checklist > li.con > .said { color: var(--signal); font-weight: 600; }
/* each line's evidence sits under it (claim_page), so the line is written once: indented
   under its words, the group's name small above its items */
.pg-claim .checklist > li > .asm-ev { grid-column: 1 / -1; margin: 0 0 0 var(--s4); }
.pg-claim .checklist .asm-ev h3.ev-group { margin: var(--s3) 0 0; font-size: var(--t1);
  line-height: var(--l1); color: var(--muted); }
.pg-claim .truths > p { margin: 0 0 var(--s3); }
.pg-claim .truths + p.cited-note { margin: var(--s3) 0 0; }

/* other explanations: one line per lead, the records behind them folded */
.pg-claim details.alts-fold { margin: var(--s5) 0 var(--s2); }
.pg-claim details.alts-fold > summary { display: grid;
  grid-template-columns: auto minmax(0, 1fr); align-items: baseline; }
.pg-claim details.alts-fold > summary::before { align-self: center; }
.pg-claim .claim-main details.alts-fold h2 { margin: 0; }
.pg-claim .alt-titles { grid-column: 2; display: grid; margin: var(--s1) 0 0; }
.pg-claim .alt-titles span { font: 400 var(--t2)/var(--l2) var(--sans); color: var(--muted); }
.pg-claim details.alts-fold[open] .alt-titles { display: none; }
.alts { margin: var(--s1) 0 0; }
.alt { border-top: 1px solid var(--line); padding: var(--s3) 0; }
.alt h3, .alt h4 { margin: var(--s1) 0; }
.alt p { margin: var(--s1) 0; }
.alt .fam, .alt .meta, .alt .searched { font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); overflow-wrap: anywhere; }
.alt ul { margin: var(--s1) 0; }

/* the evidence: each group a small heading, each item under the assumption it bears on */
.pg-claim h3.ev-group { margin: var(--s6) 0 0; }
.pg-claim h3.ev-group span { font-weight: 400; color: var(--muted); }
.pg-claim p.warn strong { font-weight: 600; }
.pg-claim .holdings p { margin: 0 0 var(--s1); }
.pg-claim .holdings ul { margin: 0 0 var(--s4); }
.pg-claim .holdings li { overflow-wrap: anywhere; }

/* one piece of evidence, a card (ui/theme.py .item): how it bears and where it comes from,
   the record, then the decision. Its conversation runs to the card's edges, so the record
   under review sits on a band the width of the card. */
.ev-tags { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s1);
  margin: 0 0 var(--s2); }
.ev-tags .badge + .badge { margin-left: 0; }
.ev-tags .badge:first-child { font-weight: 600; color: var(--ink); }
.ev-tags .badge.b-against:first-child { color: var(--signal); }
.item .thread { margin: var(--s3) calc(-1 * var(--s5)); }
.item .thread .msg { padding-left: var(--s5); padding-right: var(--s5); border-radius: 0; }
.item blockquote { margin: 0 0 var(--s2); }
.item p.quoted { margin: var(--s2) 0 var(--s1); }
p.ev-same, p.ev-rec { margin: var(--s1) 0 0; max-width: 80ch; font-size: var(--t1);
  line-height: var(--l1); color: var(--muted); overflow-wrap: anywhere; }
p.ev-rec { max-width: none; }
.ev-foot .ev-asx, .ev-row .ev-asx { font-weight: 600; }
p.ev-review { margin: var(--s3) 0 0; max-width: none; }
.ev-foot { display: flex; flex-wrap: wrap; align-items: baseline; gap: var(--s1) var(--s5);
  margin: var(--s2) 0 0; font-size: var(--t1); line-height: var(--l1); }
.ev-foot > details { margin: 0; }
.ev-foot > details[open] { flex-basis: 100%; }
.ev-foot summary { color: var(--muted); }
.ev-foot summary:hover { color: var(--ink); }
.ev-foot details p, .ev-row details.ev-detail p { margin: var(--s1) 0; }
.ev-foot .ev-around { margin-left: auto; }

/* a decided item as one row: its stance and tier on the left, the quote and the record line
   beside them, everything else in one Details fold under the quote */
.pg-claim .item:has(> .ev-row) { padding: var(--s3) var(--s5); }
.pg-claim .ev-row { display: grid; grid-template-columns: 14rem minmax(0, 1fr);
  gap: 0 var(--s4); }
.ev-row .ev-tags { flex-direction: column; align-items: flex-start; gap: var(--s1); margin: 0; }
.ev-row .badge.b-dismissed { color: var(--ink); font-weight: 600; }
.ev-row .ev-body { min-width: 0; }
.ev-row p.ev-q { margin: 0; max-width: 72ch; }
.ev-row p.ev-rec { margin: var(--s1) 0 0; }
.ev-row p.ev-review { margin: var(--s2) 0 0; font-size: var(--t1); line-height: var(--l1); }
.ev-row details.ev-detail { margin: var(--s2) 0 0; }
.ev-row details.ev-detail > summary { color: var(--muted); font-size: var(--t1);
  line-height: var(--l1); }
.ev-row details.ev-detail > summary:hover { color: var(--ink); }
.ev-row details.ev-detail[open] { padding: 0 0 var(--s2) var(--s4); }
/* the fold's content is indented, not its summary, so the label stays under the pointer */
.ev-row details.ev-detail[open] > summary { margin-left: calc(-1 * var(--s4)); }
.ev-row details.ev-detail p { font-size: var(--t1); line-height: var(--l1); max-width: 80ch; }
.ev-row details.ev-detail p.ev-sub { margin: var(--s4) 0 var(--s1); color: var(--ink);
  font-weight: 600; }
.ev-row .ev-same { color: var(--muted); }
.pg-claim p.ev-said { margin: var(--s3) 0 0; max-width: none; font-size: var(--t1);
  line-height: var(--l1); color: var(--muted); }
.pg-claim p.ev-said strong { color: var(--ink); }
@media (max-width: 600px) {
  .pg-claim .ev-row { grid-template-columns: minmax(0, 1fr); gap: var(--s1); }
  .ev-row .ev-tags { flex-direction: row; flex-wrap: wrap; align-items: center; }
}

/* a decision's form: the reason field and its buttons on one line */
.pg-claim form.box, .pg-evidence form.box { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s2); margin: var(--s2) 0 0; }
.pg-claim form.box br, .pg-evidence form.box br { display: none; }
.pg-claim form.box input[type=text].wide, .pg-evidence form.box input[type=text].wide {
  flex: 1 1 260px; width: auto; min-width: 0; }
.pg-claim form.box textarea { flex: 1 1 100%; }
.pg-claim form.box button, .pg-evidence form.box button { margin: 0; }
.pg-claim form.box > .muted, .pg-claim form.box > p,
.pg-evidence form.box > .muted, .pg-evidence form.box > p { flex: 1 1 100%; margin: 0;
  font-size: var(--t1); line-height: var(--l1); }
.pg-claim form.box button + .muted, .pg-evidence form.box button + .muted { flex: 1 1 200px; }

/* the agent's proposal */
.pg-claim .claim-main section.agent h2 { display: flex; flex-wrap: wrap; align-items: baseline;
  gap: var(--s1) var(--s3); margin: 0 0 var(--s2); }
.pg-claim section.agent ul.proposed li { margin: 0 0 var(--s3); }

/* the rest of the claim, folded: irrelevant records, the rules' working, a missed record */
.pg-claim .claim-more { display: grid; gap: var(--s2); margin: var(--s6) 0 0;
  padding-top: var(--s4); border-top: 1px solid var(--line); }
.pg-claim .claim-more:empty { display: none; }
.pg-claim .claim-more > details { margin: 0; }
.pg-claim .claim-more > details > summary { color: var(--muted); }
.pg-claim .claim-more > details > summary:hover { color: var(--ink); }
.pg-claim #irrelevant ul { margin: 0; font-size: var(--t1); line-height: var(--l1); }
.pg-claim #irrelevant li { margin: 0 0 var(--s2); max-width: 80ch; }
.pg-claim details.working { overflow-x: auto; }

/* the claim's wording: accept or remove on one line, a new wording folded */
.pg-claim .claim-main section.wording h2 { margin: var(--s7) 0 var(--s1); }
.pg-claim form.wording-acts { margin: var(--s2) 0 var(--s3); }
.pg-claim form.wording-acts.done button[value=accepted] { color: var(--ink);
  background: var(--surface); border-color: var(--line-strong); font-weight: 600; }
.pg-claim form.wording-acts.done button[value=accepted]:hover { background: var(--well); }

/* the side ledger keeps the open claim in view. A ledger link lands on that claim's row
   (#lg-<id>), which scrolls the ledger to it, a third of the way down; the window stays at
   the top of the new claim (the padding below is only set while a ledger row is the target).
   scroll-initial-target centres the open claim on any load, after a form or from the
   overview, where the browser supports it (Chrome, Edge). No script: the page's policy
   forbids it. */
.pg-claim aside.side .ledger { overflow: clip; } /* not a scroll box, so the aside is "nearest" */
.pg-claim aside.side .ledger li { scroll-margin-top: 30vh; outline: 0; }
.pg-claim aside.side .ledger li.on { scroll-initial-target: nearest; scroll-snap-align: center; }
/* where nothing scrolled the ledger (Safari after a form), the open claim's row still shows:
   it sticks to the ledger's top or bottom edge until the list is scrolled to it */
.pg-claim aside.side .ledger li.on { position: sticky; top: 0; bottom: 0; z-index: 1; }
/* only until the examiner is in a field: Safari keeps a box being typed in inside the padded
   view, and 100vh of padding leaves no room, so it scrolled the window up at the first key
   (Arsh, 2026-12-09; packaging/safari_scroll.py step 5). A focused button or fold title lets
   it go too: Tab from the reason box to Accept would otherwise scroll with the padding back.
   A focused link keeps it: Chrome focuses a ledger link on click, and the open claim's own row
   links within the page. */
html:not(:has(:is(input, textarea, select, button,
  summary):focus)):has(.pg-claim aside.side .ledger li:target) {
  scroll-padding-top: 100vh; }

/* the claims before and after this one, at the end of its column */
.pg-claim nav.prevnext { display: flex; flex-wrap: wrap; justify-content: space-between;
  gap: var(--s2) var(--s4); margin: var(--s6) 0 0; padding: var(--s3) 0 0;
  border-top: 1px solid var(--line); }
.pg-claim nav.prevnext a.next { margin-left: auto; }
/* ---- one evidence item: its card, then the conversation around it on a card of its own */
.pg-evidence { max-width: 820px; }
.pg-evidence > .thread { padding: var(--s4) 0; background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius-l); box-shadow: var(--shadow-1); }
.pg-evidence > .thread .msg { padding-left: var(--s5); padding-right: var(--s5);
  border-radius: 0; }
.pg-evidence p.ev-of { color: var(--muted); }
.pg-evidence h2 + p.muted { margin-bottom: var(--s3); }

@media (max-width: 960px) {
  .split { grid-template-columns: minmax(0, 1fr); gap: var(--s6); }
  aside.side { position: static; max-height: none; order: 2; }
  .pg-claim .claim-main { max-width: none; }
  /* the ledger sits below the claim here: opening a claim stays at the top of the page */
  .pg-claim aside.side .ledger li { scroll-margin-top: 100000px; }
  .pg-claim aside.side .ledger li.on { position: relative; }
}
@media (max-width: 600px) {
  blockquote.claimtext { font-size: var(--t4); line-height: var(--l4); }
  .item { padding: var(--s3) var(--s4); }
  .pg-claim .item:has(> .ev-row) { padding: var(--s3) var(--s4); }
  .item .thread { margin: var(--s3) calc(-1 * var(--s4)); }
  .item .thread .msg { padding-left: var(--s3); padding-right: var(--s3); }
  .pg-claim .checklist > li { grid-template-columns: minmax(0, 1fr); }
  .pg-claim .checklist > li > .said { justify-self: start; margin-top: var(--s1); }
  .ev-foot .ev-around { margin-left: 0; }
}
"""

"""Claims (/claims) and Add a claim (/claim/new).

This page's own CSS, scoped to its markup (see ui/css/__init__.py): `.pg-claims` wraps the claims
list and `.pg-newclaim` wraps Add a claim. The claim page's side ledger (`_ledger`, compact)
sits outside both wrappers and keeps the shared look in ui/theme.py.

The list reads top down: how many claims wait on the expert (the serif headline), every claim
as one segment of a verdict bar with its legend, the claims that wait as cards with one main
action each, then each verdict's claims as a card of rows.
"""

# The verdict bar's groups and their legend entries take their share of the width from a class,
# fx1 to fx60 (the page writes no style attribute): a group of 6 claims is fx6. ui/pages.py
# (_share) scales the counts down when a case has more claims than steps.
_FX = "".join(f".pg-claims .fx{n} {{ flex-grow: {n}; }}\n" for n in range(1, 61))

CSS = (
    """
/* The headline: how many claims there are, then how many need the expert, in the serif. Its
   two quiet actions sit at the right, on the headline's last line. */
.pg-claims .hero { display: flex; flex-wrap: wrap; align-items: flex-end;
  justify-content: space-between; gap: var(--s3) var(--s5); margin-top: var(--s6); }
.pg-claims .hero .total { margin: 0 0 var(--s2); font: 500 var(--t1)/var(--l1) var(--sans);
  color: var(--muted); }
.pg-claims .hero h1 { margin: 0; font-size: var(--t7); line-height: var(--l7);
  letter-spacing: -0.012em; }
.pg-claims .head-acts { display: inline-flex; align-items: center; gap: var(--s2);
  padding-bottom: var(--s2); }
.pg-claims .head-acts a.words { display: inline-flex; align-items: center; gap: var(--s2);
  height: var(--control); padding: 0 var(--s3); border-radius: var(--radius);
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); text-decoration: none; }
.pg-claims .head-acts a.words:hover { background: var(--sunk); color: var(--ink); }
.pg-claims .lede { margin: var(--s3) 0 0; }
/* Find a claim, first among the header's actions: one box holding a magnifier, the field and
   its button. A plain GET form; the line under the header says how many claims matched and how
   to show them all again (the verdict bar's counts are of the whole case, so it steps aside). */
.pg-claims form.find { display: inline-flex; align-items: stretch; height: var(--control);
  margin: 0 var(--s2) 0 0; background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: var(--radius); }
.pg-claims form.find:focus-within { outline: 2px solid var(--accent); outline-offset: 0;
  border-color: var(--accent); }
.pg-claims form.find label { display: inline-flex; align-items: center; gap: var(--s2);
  margin: 0; padding: 0 0 0 var(--s3); color: var(--muted); }
.pg-claims form.find label svg.i { flex: none; width: 16px; height: 16px; }
.pg-claims form.find input[type=search] { width: 168px; min-width: 0; height: 100%; padding: 0;
  background: none; border: 0; border-radius: 0; outline: 0;
  font: 400 var(--t1)/var(--l1) var(--sans); }
.pg-claims form.find button { min-height: 0; margin: 0; padding: 0 var(--s3); background: none;
  border: 0; border-left: 1px solid var(--line); border-radius: 0; box-shadow: none;
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
.pg-claims form.find button:hover { background: var(--sunk); color: var(--ink); }
.pg-claims form.find button:focus-visible { outline-offset: -2px; }
.pg-claims p.found { margin: var(--s6) 0 0; color: var(--muted); }

/* The verdict bar: one segment per claim, in its verdict's group. The legend under it carries
   the meaning in words (count, icon, verdict, how the count splits); the bar is one image.
   Against the claim is the signal; unproven is the neutral mid grey (--neutral); an
   expert-confirmed Supported is the solid support green, and support by the code checks or
   counsel is its outline. Support
   that rests on the AI reviewer, or that is not current, is an ink outline: no green. A claim
   nothing tested is hatched; one that waits on the expert wears the accent ring. */
.pg-claims .tally { margin: var(--s7) 0 0; }
.pg-claims .vbar { display: flex; gap: var(--s3); }
.pg-claims .vbar .g { display: flex; gap: var(--s1); flex-shrink: 1; flex-basis: 0;
  min-width: 0; }
.pg-claims .vbar .s { flex: 1 1 0; min-width: 0; height: 16px; overflow: hidden;
  background: var(--sunk); border: 1.5px solid var(--line-strong);
  border-radius: var(--radius-s);
  transition: transform 0.12s var(--ease); }
.pg-claims .vbar .s:hover { transform: scaleY(1.5); }
.pg-claims .vbar .s-con { background: var(--signal); border-color: var(--signal); }
.pg-claims .vbar .s-unp { background: var(--neutral); border-color: var(--neutral); }
.pg-claims .vbar .s-sup, .pg-claims .vbar .s.v-nt { background: var(--surface);
  border-color: var(--muted); }
.pg-claims .vbar .s-not { background: var(--surface); border-style: dashed; }
.pg-claims .vbar .s.v-earned { background: var(--support-wash); border-color: var(--support); }
.pg-claims .vbar .s.v-sup.v-earned { background: var(--support); }
.pg-claims .vbar .s.you { outline: 2px solid var(--accent); outline-offset: 1px; }
.pg-claims .vbar svg.hatch { display: block; width: 100%; height: 100%; fill: none;
  stroke: var(--muted); stroke-width: 1.5; }
.pg-claims .legend { display: flex; gap: var(--s3); margin-top: var(--s4); }
.pg-claims .tile { display: grid; grid-template-columns: auto auto; justify-content: start;
  align-content: start; align-items: baseline; gap: 0 var(--s3); flex-shrink: 1;
  flex-basis: 0; min-width: min-content; color: var(--ink); text-decoration: none; }
.pg-claims .tile.empty { flex-basis: auto; }
.pg-claims .tile .n { grid-row: 1 / span 2; font: 400 var(--t4)/var(--l4) var(--serif); }
.pg-claims .tile .name { display: flex; align-items: center; gap: var(--s2);
  font: 600 var(--t2)/var(--l2) var(--sans); color: var(--muted); white-space: nowrap; }
.pg-claims .tile .name span { color: var(--ink); }
.pg-claims .tile .sub { grid-column: 2; display: flex; flex-wrap: wrap; gap: 0 var(--s4);
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
.pg-claims .tile.t-con .name { color: var(--signal); }
.pg-claims .t-unp .name svg.i, .pg-claims #unp .ghead h2 svg.i,
.pg-claims .verdict.v-unp svg.i { stroke-dasharray: 3.2 3.4; }
/* The Supported legend entry and the Supported heading stand for every claim under them, so
   their icon follows the weakest one (_support_mark in ui/pages.py). With no class it is ink:
   there is no supported claim, or one rests on the AI reviewer or waits on a re-run. With
   sup-earned or sup-confirmed every one rests on an expert, counsel or the code checks, and
   the icon takes the support green; the words under it say how the count splits. */
.pg-claims .tile.t-sup .name, .pg-claims section#sup .ghead h2 { color: var(--ink); }
.pg-claims.sup-earned .t-sup .name, .pg-claims.sup-confirmed .t-sup .name,
.pg-claims.sup-earned section#sup .ghead h2,
.pg-claims.sup-confirmed section#sup .ghead h2 { color: var(--support); }
.pg-claims a.tile:hover .name span { text-decoration: underline 1px var(--muted);
  text-underline-offset: 0.2em; }
.pg-claims .tile.empty .n { color: var(--muted); }

/* A section: a small heading behind its verdict's icon, its count in a pill, then what the
   heading has to say at the right (which of its claims are listed above; show or hide). */
.pg-claims section.group { margin: var(--s8) 0 0; }
.pg-claims .ghead { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s1) var(--s2); margin: 0 0 var(--s4); }
.pg-claims .ghead h2 { display: inline-flex; align-items: center; gap: var(--s2); margin: 0;
  font: 600 var(--t2)/var(--l2) var(--sans); color: var(--muted); }
.pg-claims .ghead h2 span { color: var(--ink); }
.pg-claims .ghead h2 svg.i { width: 18px; height: 18px; }
.pg-claims section#con .ghead h2 { color: var(--signal); }
.pg-claims .ghead .count { display: inline-grid; place-items: center; min-width: 22px;
  height: 22px; padding: 0 var(--s2); border: 1px solid var(--sunk);
  border-radius: var(--radius-pill); background: var(--sunk);
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted);
  font-variant-numeric: tabular-nums; }
.pg-claims .ghead .count.you { background: var(--accent-wash);
  border-color: var(--accent-line); color: var(--ink); }
.pg-claims .ghead .basis { margin-left: var(--s2); }
.pg-claims .ghead .tail { margin-left: auto; font: 500 var(--t1)/var(--l1) var(--sans);
  color: var(--muted); }
/* Supported is a fold: its heading (count and basis split) is the fold's title */
.pg-claims details.grp { margin: 0; }
.pg-claims details.grp > summary.ghead { width: auto; margin: 0 calc(-1 * var(--s3));
  padding: var(--s2) var(--s3); border-radius: var(--radius-l); }
.pg-claims details.grp > summary.ghead::before { content: none; }
.pg-claims details.grp[open] > summary.ghead { margin-bottom: var(--s2); }
.pg-claims details.grp .tail .above { margin-right: var(--s4); }
.pg-claims details.grp .tail .o, .pg-claims details.grp[open] .tail .c { display: none; }
.pg-claims details.grp[open] .tail .o { display: inline; }
.pg-claims details.grp > summary > svg.i { color: var(--muted);
  transition: transform 0.2s var(--ease); }
.pg-claims details.grp[open] > summary > svg.i { transform: rotate(180deg); }

/* The verdict pill here carries an icon in place of the shared pill's dot. The icon takes the
   verdict's color; the words stay ink. Green only with v-earned, as everywhere. */
.pg-claims .verdict { gap: var(--s1); min-height: 26px; padding: 0 var(--s3) 0 var(--s2);
  font-weight: 500; color: var(--muted); }
.pg-claims .verdict::before { content: none; }
.pg-claims .verdict .w { color: var(--ink); }
.pg-claims .verdict.v-con, .pg-claims .verdict.v-confirm { color: var(--signal); }
.pg-claims .verdict.v-await { color: var(--accent); }
.pg-claims .verdict.v-earned { color: var(--support); }
/* the words beside a pill: what the verdict rests on, or what leaves it unproven */
.pg-claims .basis { display: inline-flex; flex-wrap: wrap;
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
.pg-claims .basis span + span::before { content: "·"; margin: 0 var(--s2); }

/* Needs you: a card per claim, two to a row. The claim in the serif, its verdict, then a
   footer with what waits and the one main action. The cards of a row share their rows'
   heights, so the footers line up. */
.pg-claims .needcards { list-style: none; display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0 var(--s5); margin: 0; padding: 0; }
.pg-claims .ncard { position: relative; display: grid; grid-template-rows: subgrid;
  grid-row: span 4; max-width: none; margin: 0; padding: var(--s5) var(--s5) var(--s4);
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius-xl);
  box-shadow: var(--shadow-2);
  transition: border-color 0.16s var(--ease); }
.pg-claims .ncard:nth-child(n + 3) { margin-top: var(--s5); }
.pg-claims .ncard:hover { border-color: var(--line-strong); box-shadow: var(--shadow-3); }
.pg-claims .ncard .cover { position: absolute; inset: 0; border-radius: var(--radius-xl); }
.pg-claims .ncard .meta { display: flex; align-items: center; gap: var(--s3);
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
.pg-claims .idtag { display: inline-flex; align-items: center; gap: var(--s2); min-height: 24px;
  padding: 0 var(--s2); background: var(--accent-wash); border: 1px solid var(--accent-line);
  border-radius: var(--radius); color: var(--ink); font-variant-numeric: tabular-nums; }
.pg-claims .idtag::before { content: ""; flex: none; width: var(--dot); height: var(--dot);
  border-radius: 50%; background: var(--accent); }
.pg-claims .ncard .loc { display: inline-flex; align-items: center; gap: var(--s2);
  margin-left: auto; text-align: right; }
.pg-claims .ncard .cq { margin: var(--s4) 0 0; max-width: none;
  font: 400 var(--t4)/var(--l4) var(--serif); text-wrap: pretty; }
.pg-claims .ncard .vrow { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s2) var(--s3); margin-top: var(--s4); }
.pg-claims .ncard .foot { display: grid; grid-template-columns: minmax(0, 1fr) auto;
  align-items: start; align-self: start; gap: var(--s3); margin: var(--s5) calc(-1 * var(--s5)) 0;
  padding: var(--s4) var(--s4) 0 var(--s5); border-top: 1px solid var(--line); }
.pg-claims .ncard .chips { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s2); font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
.pg-claims .chip.todo { background: var(--accent-wash); border-color: var(--accent-line);
  color: var(--ink); }
.pg-claims .chip.todo::before { content: ""; flex: none; width: var(--dot);
  height: var(--dot); margin-right: var(--s1); border-radius: 50%;
  border: 2px solid var(--accent); }
.pg-claims .chip.todo:has(svg)::before { content: none; }
.pg-claims .chip.todo svg.i { width: 14px; height: 14px; margin-right: var(--s1);
  color: var(--accent); }
.pg-claims .chip.plain { background: var(--sunk); border-color: var(--sunk); }
.pg-claims .ncard a.button, .pg-claims .ncard details { position: relative; }
.pg-claims .ncard a.button { min-height: 40px; }
.pg-claims .ncard details.readmore { margin: var(--s2) 0 0; }
.pg-claims .ncard details.readmore p { margin: 0 0 var(--s1); color: var(--ink); }
.pg-claims .ncard .gap { font-size: var(--t1); line-height: var(--l1); color: var(--muted); }
.pg-claims .ncard .gap b { color: var(--ink); margin-right: var(--s1); }

/* a claim row: name | claim | verdict and its basis | place | chevron */
.pg-claims .ledger .row { display: grid;
  grid-template-columns: 44px minmax(0, 1fr) 316px 72px 16px; align-items: center;
  gap: var(--s4); padding: var(--s3) var(--s4) var(--s3) var(--s5); }
.pg-claims .ledger .cid { font: 500 var(--t1)/var(--l1) var(--sans);
  font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.pg-claims .ledger .cid a { color: var(--muted); text-decoration: none; }
.pg-claims .ledger .cid a::after { content: ""; position: absolute; inset: 0; }
.pg-claims .ledger .cid a:focus-visible { outline: none; }
.pg-claims .ledger li:has(.cid a:focus-visible) { outline: 2px solid var(--accent);
  outline-offset: 2px; }
.pg-claims .ledger .text { text-wrap: pretty; }
.pg-claims .ledger .v { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s1) var(--s3); }
.pg-claims .ledger .pg { text-align: right; white-space: nowrap;
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted);
  font-variant-numeric: tabular-nums; }
.pg-claims .ledger .row > svg.i { color: var(--muted);
  transition: transform 0.12s var(--ease); }
.pg-claims .ledger li:hover .row > svg.i { transform: translateX(2px); color: var(--ink); }
.pg-claims .removed { margin: var(--s6) 0 0; }

@media (prefers-reduced-motion: reduce) {
  .pg-claims .vbar .s, .pg-claims details.grp > summary > svg.i, .pg-claims .ncard,
  .pg-claims .ledger .row > svg.i { transition: none; }
  .pg-claims .ncard.changed { animation: none; background: var(--accent-wash); }
}
@media (max-width: 1100px) {
  .pg-claims .ledger .row { grid-template-columns: 44px minmax(0, 1fr) 280px 72px 16px; }
}
@media (max-width: 820px) {
  .pg-claims .hero { display: block; margin-top: var(--s4); }
  .pg-claims .hero h1 { font-size: var(--t6); line-height: var(--l6); }
  .pg-claims .head-acts { display: flex; flex-wrap: wrap; margin-top: var(--s3);
    padding-bottom: 0; }
  .pg-claims form.find { flex: 1 0 100%; height: 44px; margin: 0 0 var(--s1); }
  .pg-claims form.find label { flex: 1; }
  .pg-claims form.find input[type=search] { flex: 1; width: auto;
    font-size: var(--t2); line-height: var(--l2); }
  .pg-claims .tally { margin-top: var(--s5); }
  .pg-claims .vbar { gap: var(--s2); }
  .pg-claims .legend { flex-direction: column; gap: var(--s2); }
  .pg-claims .tile { flex-basis: auto; }
  .pg-claims section.group { margin-top: var(--s7); }
  .pg-claims .needcards { display: flex; flex-direction: column; gap: var(--s4); }
  .pg-claims .ncard { display: flex; flex-direction: column;
    padding: var(--s4) var(--s4) var(--s4); }
  .pg-claims .ncard:nth-child(n + 3) { margin-top: 0; }
  .pg-claims .ncard .foot { grid-template-columns: minmax(0, 1fr);
    margin: var(--s4) calc(-1 * var(--s4)) 0; padding: var(--s4) var(--s4) 0; }
  .pg-claims .ncard a.button { min-height: 44px; }
  .pg-claims .ledger .row { grid-template-columns: auto minmax(0, 1fr) 16px;
    grid-template-areas: "id pg go" "txt txt txt" "v v v"; gap: var(--s2) var(--s3);
    padding: var(--s3) var(--s4); }
  .pg-claims .ledger .cid { grid-area: id; }
  .pg-claims .ledger .pg { grid-area: pg; text-align: left; white-space: normal; }
  .pg-claims .ledger .row > svg.i { grid-area: go; }
  .pg-claims .ledger .text { grid-area: txt; }
  .pg-claims .ledger .v { grid-area: v; }
  .pg-claims .ghead .basis { margin-left: 0; }
}
"""
    + _FX
    + """
/* add a claim: one form at a readable width. The lines of the form take its whole width, so
   the claim id and its type share one row; the paragraph list scrolls in a box no taller than
   0.4 of the window, so Add claim stays in view on a laptop screen */
.pg-newclaim form.box { max-width: 46rem; }
.pg-newclaim form.box p { margin: 0 0 var(--s4); max-width: none; }
.pg-newclaim .para-list { max-height: min(22rem, 40vh); overflow-y: auto; margin: 0 0 var(--s4);
  padding: 0 var(--s4); background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: var(--radius-l); scrollbar-width: thin; }
.pg-newclaim fieldset.paras { margin: 0; }
.pg-newclaim fieldset.paras legend { padding: var(--s2) 0; margin: 0;
  font: 600 var(--t2)/var(--l2) var(--sans); }
.pg-newclaim label.para-pick { display: grid; grid-template-columns: auto minmax(0, 1fr);
  gap: 0 var(--s3); margin: 0; padding: var(--s3) 0; border-top: 1px solid var(--line); }
.pg-newclaim label.para-pick input { grid-row: 1 / span 2; }
.pg-newclaim p.act { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s2) var(--s4); margin: var(--s1) 0 0; }
.pg-newclaim p.act .muted { font-size: var(--t1); line-height: var(--l1); }
@media (max-width: 600px) {
  .pg-newclaim .para-list { max-height: 15rem; }
}
"""
)

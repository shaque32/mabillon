"""One claim (/claim) and one evidence item (/evidence).

This page's own CSS, scoped to its markup (see ui/css/__init__.py): `.pg-claim` wraps the claim
page, `.pg-evidence` the evidence item page.

The claim page is the Case file split (the approved mockup): the argument on the left, the
evidence on the right.
- Left: a top row (All claims, the claim before and after with "C16 of 23", the next claim that
  needs the expert), where the claim is in the document, the claim as the serif headline, the
  verdict card (the stamp, the reason, each limit), then "What has to be true": one row per
  assumption with its full wording, a mark, its state in words and what waits there. Under it:
  the items already decided, one card per record, then every other section as one card of
  labeled folds.
- Right: the evidence viewer, a card as tall as the window that stays put while the left side
  scrolls. One item shows at a time: its thread and file, "1 of N", its stance and review state;
  the record in its conversation; its tier and place in the file; and the docked review bar
  with the part it is judged for, the reason field, Accept and Dismiss.

No script. Every item is in the page with a radio input before it, and the stylesheet shows only
the item whose radio is checked; the arrows, "Next item" and the "Item N" labels are <label>s for
those radios. With no stylesheet every item shows, stacked. The row of "What has to be true"
that owns the item on display takes the accent bar: its span.own carries the row's number (p3)
and the item's radio carries the same, and the rules at the end of this module pair them, up to
PARTS rows and ITEMS items (past that the bar and the picked label's fill are left out; the
card's "Judged for" line always names the part in words).

`.pg-claim` is `display: contents`, so its three blocks sit on the page's own grid: the banners
the page starts with stay in the left column, and the viewer starts level with the first of them.
Under 900px the page is one column: the top row, the claim, the verdict, the checklist, then the
viewer with the review bar at the end of each item's card, then the rest.
"""

PARTS = 12  # rows of "What has to be true" that can take the accent bar
ITEMS = 16  # items whose "Item N" label shows which one is on display


def _paired() -> str:
    """The rules that pair a checked item's radio with its part's row and its own label."""
    own = ",\n".join(f".pg-claim:has(.vpick.p{n}:checked) .own.p{n}" for n in range(1, PARTS + 1))
    pick = ",\n".join(f".pg-claim:has(.vpick.i{n}:checked) .pick.i{n}" for n in range(1, ITEMS + 1))
    arrow = ",\n".join(
        f".pg-claim:has(.vpick.i{n}:checked) .pick.i{n} svg" for n in range(1, ITEMS + 1)
    )
    return (
        f"{own} {{ background: var(--accent); }}\n"
        f"{pick} {{ background: var(--accent-wash); border-color: var(--accent); }}\n"
        f"{arrow} {{ display: block; }}\n"
    )


CSS = """
/* ---- one claim: the argument beside its evidence. The page's own grid holds the banners and
   the argument in the left column and the viewer in the right, from the first row down. */
main:has(> .pg-claim) { display: grid; align-content: start; column-gap: var(--s7);
  grid-template-columns: minmax(0, 43fr) minmax(0, 57fr); max-width: 1560px;
  padding-top: var(--s5); }
main:has(> .pg-claim) > * { grid-column: 1; }
.pg-claim { display: contents; }
.pg-claim > .c-head, .pg-claim > .c-rest { grid-column: 1; min-width: 0; }
.pg-claim > .viewer { grid-column: 2; grid-row: 1 / span 40; align-self: start; min-width: 0;
  position: sticky; top: calc(var(--top) + var(--s4));
  max-height: calc(100vh - var(--top) - var(--s6)); overflow-y: auto; scrollbar-width: thin; }
.pg-claim > .viewer.fill { height: calc(100vh - var(--top) - var(--s6)); overflow: visible; }

/* the top row: back to the list, the claim before and after, the next one that needs you */
.pg-claim .crumbs { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s2) var(--s4); margin: 0 calc(-1 * var(--s2));
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
.pg-claim a.back, .pg-claim a.nextup { display: inline-flex; align-items: center;
  gap: var(--s2); height: 32px; padding: 0 var(--s2); border-radius: var(--radius);
  color: var(--muted); text-decoration: none; white-space: nowrap; }
.pg-claim a.back:hover, .pg-claim a.nextup:hover { background: var(--sunk);
  color: var(--ink); }
.pg-claim .crumbs .pager { margin: 0 var(--s2) 0 auto; }
.pg-claim .pager { flex: none; display: inline-flex; align-items: center; gap: var(--s1);
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
.pg-claim .pager .arr { display: grid; place-items: center; width: 28px; height: 28px;
  background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: var(--radius); color: var(--ink);
  cursor: pointer; }
.pg-claim .pager .arr:hover { background: var(--well); }
.pg-claim .pager .arr.off { background: var(--well); border-color: var(--line);
  color: var(--muted); cursor: default; }
.pg-claim .pager .arr.off svg { stroke: var(--line-strong); }
.pg-claim .pager .pos { padding: 0 var(--s2); color: var(--ink);
  font-variant-numeric: tabular-nums; white-space: nowrap; }
.pg-claim p.next { display: flex; justify-content: flex-end; max-width: none;
  margin: var(--s5) 0 0; font: 500 var(--t1)/var(--l1) var(--sans); }

/* the claim: where it is in the document, then its words as the page's headline */
.pg-claim p.loc { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s1) var(--s2);
  max-width: none; margin: var(--s5) 0 0; font: 500 var(--t1)/var(--l1) var(--sans);
  color: var(--muted); }
.pg-claim p.loc span + span::before { content: "\\00B7"; margin-right: var(--s2); }
h1.claimtext { margin: var(--s2) 0 0; font: 600 var(--t4)/var(--l4) var(--sans);
  text-wrap: pretty; overflow-wrap: break-word; }
blockquote.claimtext { font: 600 var(--t4)/var(--l4) var(--sans); border: 0; padding: 0;
  margin: var(--s2) 0 var(--s5); max-width: 24em; text-wrap: pretty; }

/* the verdict, under the claim's words with no box of its own: the shared verdict pill
   (ui/theme.py) a step larger, so it keeps every pill's meaning (tinted where the mark is
   solid, an edge in the finding's color where it is a ring, and never green without
   v-earned), then each limit and the reason */
.pg-claim .vcard { margin: var(--s4) 0 0; }
.pg-claim .vcard > :last-child { margin-bottom: 0; }
.pg-claim .vhead { display: flex; flex-wrap: wrap; align-items: center;
  justify-content: space-between; gap: var(--s3) var(--s4); margin: 0 0 var(--s3); }
.pg-claim .vhead .verdict { font: 600 var(--t2)/var(--l2) var(--sans); white-space: normal;
  min-height: 32px; padding: var(--s1) var(--s4) var(--s1) var(--s3); }
.pg-claim .vhead .verdict.v-unp { background: var(--surface); border-color: var(--ink); }
.pg-claim .vhead .verdict.v-unp::before { border-color: var(--ink); }
.pg-claim details.limit { margin: 0; }
.pg-claim details.limit > summary { display: inline-flex; align-items: center;
  gap: var(--s1); min-height: 28px; margin: 0; padding: 0 var(--s2);
  background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: var(--radius); font: 500 var(--t1)/var(--l1) var(--sans);
  color: var(--muted); white-space: nowrap; }
.pg-claim details.limit > summary::before { content: none; }
.pg-claim details.limit > summary:hover { background: var(--well); color: var(--ink); }
.pg-claim details.limit > summary svg { width: 14px; height: 14px; }
.pg-claim details.limit[open] { flex-basis: 100%; }
.pg-claim .limit-body { margin: var(--s2) 0 0; padding: var(--s3) var(--s4);
  background: var(--well); border-radius: var(--radius); }
.pg-claim .limit-body p { margin: 0 0 var(--s1); max-width: none; font-size: var(--t1);
  line-height: var(--l1); }
.pg-claim .limit-body strong { font-weight: 600; }
.pg-claim ul.needs { list-style: none; margin: 0 0 var(--s2); padding: 0; }
.pg-claim ul.needs li { margin: 0 0 var(--s1); }
.pg-claim .vcard .gap { margin: 0 0 var(--s2); overflow-wrap: anywhere; }
.pg-claim .vcard .gap b { display: block; font: 500 var(--t1)/var(--l1) var(--sans);
  color: var(--muted); }
.pg-claim .vcard .gap-detail { margin: 0 0 var(--s2); max-width: none; font-size: var(--t1);
  line-height: var(--l1); color: var(--muted); overflow-wrap: anywhere; }
.pg-claim .vcard .gap-detail b { color: var(--ink); margin-right: var(--s1); }
.pg-claim .vcard p.format-notice { max-width: none; }
.pg-claim .vcard details.fmt { margin: 0 0 var(--s2); }
.pg-claim .vcard details.fmt > summary strong { font-weight: 400; }
.pg-claim .vcard p.warn { margin: 0 0 var(--s2); }
.pg-claim .vcard .why { margin: 0 0 var(--s2); }
.pg-claim .vcard ul.why-lines { margin: 0; padding: 0; list-style: none; }
.pg-claim .vcard ul.why-lines li { margin: 0 0 var(--s2); max-width: none; }
.pg-claim .vcard details.why-tech { margin: var(--s1) 0; }
.pg-claim .vcard details.why-tech > summary { font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }
.pg-claim .vcard details.why-tech > summary:hover { color: var(--ink); }
.pg-claim .vcard details.why-tech ul.why-lines li { font-size: var(--t1);
  line-height: var(--l1); overflow-wrap: break-word; }
.pg-claim p.signoff { margin: var(--s3) 0 0; padding-top: var(--s3);
  border-top: 1px solid var(--line); max-width: none; }

/* a section's heading with its count beside it */
.pg-claim .h2row { display: flex; flex-wrap: wrap; align-items: baseline;
  justify-content: space-between; gap: var(--s1) var(--s4); margin: var(--s6) 0 var(--s3); }
.pg-claim .h2row h2, .pg-claim .more-about h2, .pg-claim h2.v-h {
  font: 600 var(--t2)/var(--l2) var(--sans); margin: 0; }
.pg-claim .more-about h2 { margin: var(--s6) 0 var(--s3); }
.pg-claim .h2row .tally, .pg-claim .h2row .meta { display: inline-flex; flex-wrap: wrap;
  gap: 0 var(--s2); font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
.pg-claim .tally span + span::before { content: "\\00B7"; margin-right: var(--s2); }

/* what has to be true: one card, a row per part of the claim. The part's full wording, then
   its state in words with what waits there, then its kind. The mark is a plain list mark for
   "Records found", a tick only at the confirmed tier (an expert accepted the evidence), a
   dashed ring for what is not established and a signal mark for what the records contradict. */
.pg-claim .truths > p { margin: 0 0 var(--s3); max-width: none; }
.pg-claim .checklist { list-style: none; margin: 0; padding: 0; overflow: hidden;
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); }
/* ">": the row's own rules, never the records drawn under it (asm-ev) */
.pg-claim .checklist > li { position: relative; display: grid; align-items: center;
  grid-template-columns: 24px auto minmax(0, 1fr); gap: var(--s1) var(--s3); margin: 0;
  max-width: none; padding: var(--s3) var(--s4) var(--s3) var(--s5);
  border-bottom: 1px solid var(--line); }
.pg-claim .checklist > li:last-child { border-bottom: 0; }
.pg-claim .checklist > li > .own { position: absolute; top: 0; bottom: 0; left: 0;
  width: 3px; }
.pg-claim .checklist > li > .st { grid-column: 1; grid-row: 1 / span 3; align-self: start;
  display: grid; place-items: center; height: var(--l2); color: var(--muted); }
.pg-claim .checklist > li > .st svg { width: 20px; height: 20px; }
.pg-claim .checklist > li.no > .st svg, .pg-claim .checklist > li.na > .st svg {
  stroke-dasharray: 3.2 3.4; }
.pg-claim .checklist > li.con > .st { color: var(--signal); }
.pg-claim .checklist > li.ok.unopposed[data-tier=confirmed] > .st { color: var(--ink); }
.pg-claim .checklist > li > .ttl { grid-column: 2 / -1; text-wrap: pretty;
  overflow-wrap: anywhere; }
.pg-claim .checklist > li:has(> .counts .b-todo) > .ttl { font-weight: 600; }
.pg-claim .checklist > li > .said { grid-column: 2; font: 500 var(--t1)/var(--l1) var(--sans);
  color: var(--muted); }
/* "Records found" is muted words beside a list mark: it says the records were found, not that
   the part is proven. It is green only where an expert accepted the evidence (the confirmed
   tier), and only on a row the page marks unopposed (_must_be_true in ui/pages.py): the rules
   cover an assumption whatever stands against it, so a covered one with a failed check or a
   contradicting or complicating record no expert dismissed stays as it is. */
.pg-claim .checklist > li.ok.unopposed[data-tier=confirmed] > .said { color: var(--support);
  font-weight: 600; }
.pg-claim .checklist > li.con > .said { color: var(--signal); font-weight: 600; }
.pg-claim .checklist > li > .counts { grid-column: 3; display: inline-flex; flex-wrap: wrap;
  align-items: center; gap: var(--s1) var(--s2); }
.pg-claim .checklist a.done { font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted);
  text-decoration-color: var(--line-strong); }
.pg-claim .checklist a.done:hover { color: var(--ink); }
.pg-claim .checklist > li > .meta { grid-column: 2 / -1; }
.pg-claim .checklist > li > .picks { grid-column: 2 / -1; display: flex; flex-wrap: wrap;
  gap: var(--s2); margin: var(--s2) 0 var(--s1); }
.pg-claim .pick { display: inline-flex; align-items: center; gap: var(--s2); height: 32px;
  padding: 0 var(--s3); background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: var(--radius);
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--ink); cursor: pointer; }
.pg-claim .pick:hover { background: var(--well); }
.pg-claim .pick::before { content: ""; width: var(--dot); height: var(--dot);
  border-radius: 50%; border: 2px solid var(--accent); }
.pg-claim .pick svg { display: none; width: 14px; height: 14px; color: var(--accent); }
.pg-claim .checklist > li > .asm-ev { grid-column: 1 / -1; min-width: 0; overflow-x: auto; }
.pg-claim .golabel { color: var(--accent); cursor: pointer;
  text-decoration: underline 1px var(--accent-line); text-underline-offset: 0.2em; }
.pg-claim .c-rest > p.cited-note { margin: var(--s3) 0 0; }

/* tags on this page: what waits on you is ink behind the accent ring; what an expert decided
   is ink and bold. The AI reviewer's and counsel's sorting stay the quiet words every tag
   starts as, never the confirmed look. */
.pg-claim .badge.b-todo { color: var(--ink); }
.pg-claim .badge.b-todo::before { content: ""; width: var(--dot); height: var(--dot);
  border-radius: 50%; border: 2px solid var(--accent); }
.pg-claim .badge.b-decided { color: var(--ink); font-weight: 600; }

/* ---- the evidence viewer: one card, one item at a time */
.pg-claim .v-card { position: relative; display: flex; flex-direction: column;
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius);
  overflow: hidden; }
.pg-claim .viewer.fill .v-card { height: 100%; }
.pg-claim input.vpick { position: absolute; top: 0; left: 0; width: 1px; height: 1px;
  margin: 0; border: 0; opacity: 0; pointer-events: none; }
.pg-claim .v-item { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.pg-claim .vpick:not(:checked) + .v-item { display: none; }
.pg-claim .vpick:focus-visible + .v-item .pager { outline: 2px solid var(--accent);
  outline-offset: 2px; border-radius: var(--radius); }
.pg-claim .v-head { flex: none; display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s2) var(--s3); padding: var(--s3) var(--s4) var(--s3) var(--s5);
  border-bottom: 1px solid var(--line); }
.pg-claim .v-title { flex: 1 1 auto; display: flex; align-items: center; gap: var(--s3);
  min-width: 0; }
.pg-claim .v-title .app { flex: none; display: grid; place-items: center; width: 36px;
  height: 36px; background: var(--well); border: 1px solid var(--line);
  border-radius: var(--radius); color: var(--muted); }
.pg-claim .v-title b { display: block; font: 600 var(--t2)/var(--l2) var(--sans);
  overflow-wrap: anywhere; }
.pg-claim .v-title .sub { display: flex; flex-wrap: wrap; gap: 0 var(--s2);
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
.pg-claim .v-title .sub span + span::before { content: "\\00B7"; margin-right: var(--s2); }
.pg-claim .v-lab { display: inline-flex; flex-wrap: wrap; align-items: center;
  gap: var(--s1); }
.pg-claim .v-lab .badge { white-space: normal; }

/* the record in its conversation: every message says who, which way and when */
.pg-claim .v-thread { flex: 1 1 auto; min-height: 0; overflow-y: auto; display: flex;
  flex-direction: column; padding: var(--s4) 0; scrollbar-width: thin; }
.pg-claim a.earlier { flex: none; align-self: center; display: inline-flex;
  align-items: center; gap: var(--s2); height: 28px; margin: 0 0 var(--s3);
  padding: 0 var(--s3); background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--radius-pill);
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); text-decoration: none; }
.pg-claim a.earlier:hover { background: var(--well); color: var(--ink); }
.pg-claim a.earlier svg { width: 14px; height: 14px; }
.pg-claim ol.msgs { list-style: none; display: flex; flex-direction: column; gap: var(--s3);
  margin: 0; padding: 0; }
.pg-claim .msgs .msg { margin: 0; max-width: none; padding: var(--s1) var(--s5);
  border-radius: 0; }
.pg-claim .msgs .msg.target { padding: var(--s4) var(--s5); }
.pg-claim .msgs .who2 { display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s1) var(--s2); font-weight: 400; }
.pg-claim .msgs .msg.out .who2 { justify-content: flex-end; }
.pg-claim .msgs .own { color: var(--muted); }
.pg-claim .msgs .way { display: inline-flex; align-items: center; gap: var(--s1);
  color: var(--muted); }
.pg-claim .msgs .way svg, .pg-claim .msgs .cited svg { width: 14px; height: 14px; }
.pg-claim .msgs .cited { gap: var(--s1); }
.pg-claim .msgs .t { color: var(--ink); }
.pg-claim .v-thread p.quoted, .pg-claim .v-thread:not(.solo) > p.ev-rec {
  margin: var(--s3) var(--s5) 0; font-size: var(--t1);
  line-height: var(--l1); }
/* a record with no conversation around it (a contact, a call, a lone message): its words on a
   quiet block, then who, when and where */
.pg-claim .v-thread.solo { padding: var(--s5); gap: var(--s2); }
.pg-claim blockquote.v-quote { margin: 0; padding: var(--s3) var(--s4); border: 0;
  background: var(--well); border-radius: var(--radius); max-width: none;
  overflow-wrap: anywhere; }
.pg-claim .v-thread.solo p { margin: 0; max-width: none; font-size: var(--t1);
  line-height: var(--l1); }

/* the record's facts: its tier, its place in the file, the values as exported */
.pg-claim .v-facts { flex: none; display: flex; flex-wrap: wrap; align-items: center;
  gap: var(--s1) var(--s3); max-height: 45%; overflow-y: auto;
  padding: var(--s2) var(--s4) var(--s2) var(--s5); border-top: 1px solid var(--line);
  font-size: var(--t1); line-height: var(--l1); scrollbar-width: thin; }
.pg-claim .v-src { display: inline-flex; flex-wrap: wrap; align-items: center;
  gap: 0 var(--s2); }
.pg-claim .v-src svg { width: 14px; height: 14px; color: var(--muted); }
.pg-claim .v-src span + span::before { content: "\\203A"; margin-right: var(--s2);
  color: var(--muted); }
.pg-claim .v-facts > details { margin: 0; }
.pg-claim .v-facts > details.more { margin-left: auto; }
.pg-claim .v-facts > details[open] { flex-basis: 100%; margin-left: 0; }
.pg-claim .v-facts summary { color: var(--muted); }
.pg-claim .v-facts summary:hover { color: var(--ink); }
.pg-claim .v-facts details p { margin: var(--s1) 0; max-width: 80ch; }
.pg-claim .v-held { flex: none; padding: var(--s2) var(--s5); border-top: 1px solid var(--line);
  font-size: var(--t1); line-height: var(--l1); }
.pg-claim .v-held p { margin: 0 0 var(--s1); }

/* the docked review bar: the part the item is judged for, the instruction, then the reason
   field with Accept and Dismiss, always under the record */
.pg-claim .v-review { flex: none; padding: var(--s3) var(--s5) var(--s4);
  border-top: 1px solid var(--line); background: var(--paper); }
.pg-claim .v-review p { max-width: none; }
.pg-claim .v-review .for { margin: 0 0 var(--s1); text-wrap: pretty; }
.pg-claim .v-review .for .lbl { margin-right: var(--s1);
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); }
.pg-claim .v-review p.ev-review { margin: 0 0 var(--s1); font-size: var(--t1);
  line-height: var(--l1); }
.pg-claim .v-review .hint { margin: 0 0 var(--s2); font: 500 var(--t1)/var(--l1) var(--sans);
  color: var(--muted); }
.pg-claim .v-review .hint:last-child { margin: 0; }
.pg-claim .v-review .row { display: flex; align-items: center; gap: var(--s2); }
.pg-claim .v-review .row form.box { flex: 1 1 auto; min-width: 0; margin: 0; }
.pg-claim .nextitem { flex: none; display: inline-flex; align-items: center; gap: var(--s1);
  height: var(--control); padding: 0 var(--s2) 0 var(--s3); border-radius: var(--radius);
  font: 500 var(--t1)/var(--l1) var(--sans); color: var(--muted); white-space: nowrap;
  cursor: pointer; }
.pg-claim .nextitem:hover { background: var(--sunk); color: var(--ink); }
.pg-claim .nextitem svg { width: 14px; height: 14px; }

/* nothing waits in the viewer: a line that says so, then what fits (the records a failed
   check cites, an untested claim's sources and the agent's proposal, the accepted records) */
.pg-claim .v-empty { display: flex; gap: var(--s3); padding: var(--s4) var(--s5);
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); }
.pg-claim .v-empty svg { margin-top: var(--s1); color: var(--muted); }
.pg-claim .v-empty p { margin: 0 0 var(--s1); max-width: none; }
.pg-claim .v-empty p:last-child { margin: 0; }
.pg-claim .v-empty:only-child { padding: var(--s7) var(--s5); justify-content: center;
  background: transparent; border-style: dashed; border-color: var(--line-strong); }
.pg-claim .v-empty + .v-blocks { margin-top: var(--s3); }
.pg-claim .v-blocks { margin: 0; padding: var(--s4) var(--s5);
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius);
  overflow-x: auto; }
.pg-claim .v-blocks > :first-child { margin-top: 0; }
.pg-claim .v-blocks > :last-child { margin-bottom: 0; }
.pg-claim .v-blocks p { max-width: none; }
/* the column is narrower than a page: the file's place wraps, so no row runs under the edge */
.pg-claim .v-blocks table.recs td.src { white-space: normal; }
.pg-claim .v-blocks table.recs td.what { min-width: 14ch; }
.pg-claim .v-blocks table.recs th, .pg-claim .v-blocks table.recs td {
  padding-left: var(--s3); padding-right: var(--s3); }
.pg-claim .v-blocks section.agent { margin: var(--s4) 0 0; }
.pg-claim .v-blocks > section.agent:first-child { margin-top: 0; }
.pg-claim .v-blocks > section.agent + * { margin-top: var(--s4); }
.pg-claim h2.v-h { margin: var(--s5) 0 var(--s2); }
.pg-claim h2.v-h span { font-weight: 400; color: var(--muted); }
.pg-claim .viewer:not(.fill) .v-thread { flex: none; overflow: visible; }

/* ---- already decided: one card per record, a row per part it was judged for */
.pg-claim .d-card { margin: 0 0 var(--s3); background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius); }
.pg-claim .d-rec { padding: var(--s4) var(--s4) var(--s3); }
.pg-claim .d-rec p.ev-q { width: fit-content; max-width: 100%; margin: 0 0 var(--s2);
  padding: var(--s2) var(--s4); background: var(--well); border-radius: var(--radius);
  overflow-wrap: anywhere; }
.pg-claim .d-rec.msg p.ev-q { border-radius: var(--radius-bubble);
  border-bottom-left-radius: var(--radius-s); }
.pg-claim .d-rec.msg.out p.ev-q { margin-left: auto; background: var(--ink);
  color: var(--surface); font-weight: 500; border-bottom-left-radius: var(--radius-bubble);
  border-bottom-right-radius: var(--radius-s); }
.pg-claim .d-rec.msg.out p.ev-rec { text-align: right; }
.pg-claim .d-rec details.ev-thread { margin: var(--s2) 0 0; }
.pg-claim .d-rec details.ev-thread > summary { font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); }
.pg-claim .d-rec details.ev-thread .msg { padding-left: 0; padding-right: 0; }
.pg-claim .d-rec details.ev-thread .msg.target { padding: var(--s3); }
.pg-claim .d-rows { list-style: none; margin: 0; padding: 0; }
.pg-claim .d-rows > li { display: grid; grid-template-columns: 20px minmax(0, 1fr);
  align-items: start; gap: var(--s2) var(--s3); margin: 0; max-width: none;
  padding: var(--s3) var(--s4); border-top: 1px solid var(--line); }
.pg-claim .d-rows .n { font: 500 var(--t2)/var(--l2) var(--sans); color: var(--muted);
  font-variant-numeric: tabular-nums; }
/* a card with one decision does not number it */
.pg-claim .d-rows > li:only-child { grid-template-columns: minmax(0, 1fr); }
.pg-claim .d-rows > li:only-child > * { grid-column: 1; }
.pg-claim .d-rows > li:only-child > .n { display: none; }
.pg-claim .d-rows .nm { text-wrap: pretty; overflow-wrap: anywhere; }
/* the part's wording takes the row's width; stance and tier sit under it, not beside it */
.pg-claim .d-rows .tags { grid-column: 2; display: inline-flex; flex-wrap: wrap;
  gap: var(--s1); }
.pg-claim .decided .d-part { margin: 0 0 var(--s3); max-width: none; text-wrap: pretty;
  overflow-wrap: anywhere; }
.pg-claim .d-rows > li > p, .pg-claim .d-rows > li > .v-held,
.pg-claim .d-rows > li > details { grid-column: 2 / -1; margin: 0; }
.pg-claim .d-rows > li > .v-held { padding: 0; border: 0; }
.pg-claim details.why > summary { display: flex; align-items: center; gap: var(--s2);
  width: auto; margin: 0; padding: var(--s1) 0; font: 500 var(--t1)/var(--l1) var(--sans);
  color: var(--muted); }
.pg-claim details.why > summary::before { content: none; }
.pg-claim details.why > summary:hover { background: transparent; color: var(--ink); }
.pg-claim details.why > summary > svg { width: 14px; height: 14px; }
.pg-claim details.why .tog { margin-left: auto; padding-left: var(--s3); display: inline-flex;
  align-items: center; gap: var(--s1); white-space: nowrap; }
.pg-claim details.why .tog svg { width: 14px; height: 14px; }
.pg-claim details.why p { margin: var(--s1) 0; font-size: var(--t1); line-height: var(--l1);
  max-width: 80ch; overflow-wrap: anywhere; }
.pg-claim details.why p.reason { margin: var(--s2) 0; font-size: var(--t2);
  line-height: var(--l2); }
.pg-claim p.ev-sub { margin: var(--s4) 0 var(--s1); color: var(--ink); font-weight: 600;
  font-size: var(--t1); line-height: var(--l1); }
.pg-claim .body > p.ev-sub:first-child { margin-top: 0; }

/* ---- more about this claim: one card of labeled folds */
.pg-claim .folds { background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--radius); }
.pg-claim .fold { margin: 0; border-bottom: 1px solid var(--line); }
.pg-claim .fold:last-child { border-bottom: 0; }
.pg-claim .fold > summary { display: flex; align-items: center; gap: var(--s3); width: auto;
  margin: 0; padding: var(--s3) var(--s4); border-radius: 0; }
.pg-claim .fold:first-child > summary { border-radius: var(--radius) var(--radius) 0 0; }
.pg-claim .fold:last-child:not([open]) > summary {
  border-radius: 0 0 var(--radius) var(--radius); }
.pg-claim .fold > summary::before { content: none; }
.pg-claim .fold > summary:hover { background: var(--paper); }
.pg-claim .fold > summary > span { flex: 1; min-width: 0; text-wrap: pretty; }
.pg-claim .fold > summary > svg { color: var(--muted); }
.pg-claim .fold > .body { padding: 0 var(--s4) var(--s4) var(--s7); overflow-x: auto; }
.pg-claim .fold > .body > :first-child { margin-top: 0; }
.pg-claim .fold > .body > :last-child { margin-bottom: 0; }
.pg-claim .fold > .body p, .pg-claim .fold > .body li { max-width: 80ch; }
.pg-claim .fold > .body > blockquote { font: 400 var(--t3)/var(--l3) var(--sans);
  margin: 0; }
.pg-claim .fold > .body p.caution { margin: 0 0 var(--s2); padding: 0; border: 0;
  background: transparent; }
.pg-claim .fold > .body > ul { font-size: var(--t1); line-height: var(--l1); }
.pg-claim #irrelevant li { margin: 0 0 var(--s2); }
.pg-claim .fold form.box + form.box, .pg-claim .fold form.box + p.ev-sub {
  margin-top: var(--s4); }
.pg-claim details.limit > summary svg, .pg-claim details.why .tog svg,
.pg-claim .fold > summary > svg:last-child { transition: transform 0.15s var(--ease); }
.pg-claim details.limit[open] > summary svg:last-child,
.pg-claim details.why[open] .tog svg,
.pg-claim .fold[open] > summary > svg:last-child { transform: rotate(180deg); }
@media (prefers-reduced-motion: reduce) {
  .pg-claim details.limit > summary svg, .pg-claim details.why .tog svg,
  .pg-claim .fold > summary > svg:last-child { transition: none; }
}

/* other explanations: one block per lead, the records behind it */
.alts { margin: var(--s1) 0 0; }
.alt { border-top: 1px solid var(--line); padding: var(--s3) 0; }
.alt h3, .alt h4 { margin: var(--s1) 0; }
.alt p { margin: var(--s1) 0; }
.alt .fam, .alt .meta, .alt .searched { font-size: var(--t1); line-height: var(--l1);
  color: var(--muted); overflow-wrap: anywhere; }
.alt ul { margin: var(--s1) 0; }
/* the records a failed check cites, and an untested claim's sources */
/* an untested claim's own words, sorted into two lists */
.pg-claim .claim-words { margin: var(--s3) 0; }
.pg-claim .claim-words p { overflow-wrap: anywhere; }
.pg-claim h3.ev-group { margin: var(--s4) 0 var(--s1); }
.pg-claim h3.ev-group span { font-weight: 400; color: var(--muted); }
.pg-claim p.warn strong { font-weight: 600; }
.pg-claim .holdings p { margin: 0 0 var(--s1); }
.pg-claim .holdings ul { margin: 0 0 var(--s4); }
.pg-claim .holdings li { overflow-wrap: anywhere; }
.pg-claim ol.cited { margin: var(--s1) 0 var(--s4); }
.pg-claim .c-rest > h2 { font: 600 var(--t2)/var(--l2) var(--sans);
  margin: var(--s6) 0 var(--s3); }

/* one piece of evidence, a card (ui/theme.py .item): how it bears and where it comes from,
   the record, then the decision. Its conversation runs to the card's edges, so the record
   under review sits on a band the width of the card. */
.ev-tags { display: flex; flex-wrap: wrap; align-items: center; gap: var(--s1) var(--s4);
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
.ev-asx { font-weight: 600; }
p.ev-review { margin: var(--s3) 0 0; max-width: none; }
.ev-foot { display: flex; flex-wrap: wrap; align-items: baseline; gap: var(--s1) var(--s5);
  margin: var(--s2) 0 0; font-size: var(--t1); line-height: var(--l1); }
.ev-foot > details { margin: 0; }
.ev-foot > details[open] { flex-basis: 100%; }
.ev-foot summary { color: var(--muted); }
.ev-foot summary:hover { color: var(--ink); }
.ev-foot details p { margin: var(--s1) 0; }
.ev-foot .ev-around { margin-left: auto; }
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
.pg-claim section.agent h2 { display: flex; flex-wrap: wrap; align-items: baseline;
  gap: var(--s1) var(--s3); margin: 0 0 var(--s2); font: 600 var(--t2)/var(--l2) var(--sans); }
.pg-claim section.agent ul.proposed li { margin: 0 0 var(--s3); }
/* the claim search's parts: one under the other, a line between them. Its column is narrower
   than the records table at every width, so each record stacks: date and time, sender, words,
   then the place in the file and the tier. The header row stays for screen readers. */
.pg-claim ol.cs-parts { list-style: none; margin: var(--s3) 0; padding: 0; }
.pg-claim ol.cs-parts > li { margin: 0; max-width: none; padding: var(--s4) 0;
  border-top: 1px solid var(--line); overflow-wrap: anywhere; }
.pg-claim ol.cs-parts h3 { margin: 0 0 var(--s2); }
.pg-claim ol.cs-parts table.recs, .pg-claim ol.cs-parts table.recs tbody { display: block;
  overflow: visible; }
.pg-claim ol.cs-parts table.recs thead { position: absolute; width: 1px; height: 1px;
  overflow: hidden; clip-path: inset(50%); }
.pg-claim ol.cs-parts table.recs tr { display: grid; gap: 0 var(--s3);
  grid-template-columns: auto minmax(0, 1fr) auto;
  grid-template-areas: "d t t" "from from from" "what what what" "src src tier";
  padding: var(--s3) var(--s4); border-bottom: 1px solid var(--line); }
.pg-claim ol.cs-parts table.recs tr:last-child { border-bottom: 0; }
.pg-claim ol.cs-parts table.recs td { display: block; padding: 0; border: 0; border-radius: 0;
  min-width: 0; }
.pg-claim ol.cs-parts table.recs td.d { grid-area: d; }
.pg-claim ol.cs-parts table.recs td.d:empty { display: none; }
.pg-claim ol.cs-parts table.recs td.t { grid-area: t; }
.pg-claim ol.cs-parts table.recs td.d:empty + td.t { grid-column: 1 / -1; }
.pg-claim ol.cs-parts table.recs td.from { grid-area: from; color: var(--muted); }
.pg-claim ol.cs-parts table.recs td.what { grid-area: what; }
.pg-claim ol.cs-parts table.recs td.src { grid-area: src; text-align: left; white-space: normal; }
.pg-claim ol.cs-parts table.recs td.tier { grid-area: tier; }

/* the claim's wording: accept or remove on one line, then a new wording */
.pg-claim form.wording-acts { margin: 0 0 var(--s3); }
.pg-claim form.wording-acts.done button[value=accepted] { color: var(--ink);
  background: var(--surface); border-color: var(--line-strong); font-weight: 600; }
.pg-claim form.wording-acts.done button[value=accepted]:hover { background: var(--well); }

/* ---- one evidence item: its card, then the conversation around it on a card of its own */
.pg-evidence { max-width: 820px; }
.pg-evidence > .thread { padding: var(--s4) 0; background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius); }
.pg-evidence > .thread .msg { padding-left: var(--s5); padding-right: var(--s5);
  border-radius: 0; }
.pg-evidence p.ev-of { color: var(--muted); }
.pg-evidence h2 + p.muted { margin-bottom: var(--s3); }
/* a laptop's height: the conversation tightens so the whole item still fits the window */
@media (max-height: 800px) and (min-width: 901px) {
  .pg-claim .v-thread { padding: var(--s3) 0; }
  .pg-claim ol.msgs { gap: var(--s2); }
  .pg-claim a.earlier { margin: 0 0 var(--s2); }
  .pg-claim .msgs .msg.target { padding: var(--s3) var(--s5); }
  .pg-claim .v-head { padding: var(--s2) var(--s4) var(--s2) var(--s5); }
}
@media (max-width: 1280px) {
  main:has(> .pg-claim) { column-gap: var(--s6); }
  .pg-claim .v-lab { order: 2; flex: 1 1 100%; }
}
@media (max-width: 1100px) {
  main:has(> .pg-claim) { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    column-gap: var(--s5); }
}
/* one column: the top row, the claim, the verdict, the checklist, then the viewer with the
   review bar at the end of each item's card (never over the record), then the rest */
@media (max-width: 900px) {
  main:has(> .pg-claim) { display: block; }
  .pg-claim > .viewer, .pg-claim > .viewer.fill { position: static; height: auto;
    max-height: none; overflow: visible; margin: var(--s5) 0 0; }
  .pg-claim .viewer.fill .v-card { height: auto; }
  .pg-claim .v-thread { flex: none; overflow: visible; }
  .pg-claim .v-facts { max-height: none; overflow: visible; }
  .pg-claim .crumbs .nextup { margin-left: auto; }
}
@media (max-width: 600px) {
  .item { padding: var(--s3) var(--s4); }
  .item .thread { margin: var(--s3) calc(-1 * var(--s4)); }
  .item .thread .msg { padding-left: var(--s3); padding-right: var(--s3); }
  .ev-foot .ev-around { margin-left: 0; }
  .pg-claim .checklist > li { padding: var(--s3) var(--s3) var(--s3) var(--s4); }
  .pg-claim .v-head { padding: var(--s3) var(--s3) var(--s3) var(--s4); }
  .pg-claim .v-lab { order: 2; flex: 1 1 100%; }
  .pg-claim .msgs .msg { padding: var(--s1) var(--s3); }
  .pg-claim .msgs .msg.target { padding: var(--s3); }
  .pg-claim .v-facts { padding: var(--s2) var(--s3) var(--s2) var(--s4); }
  .pg-claim .v-facts > details.more { margin-left: 0; }
  .pg-claim .v-review { padding: var(--s3) var(--s4) var(--s4); }
  .pg-claim .v-review .row { flex-wrap: wrap; }
  .pg-claim .v-review .row form.box { flex: 1 1 100%; }
  .pg-claim .v-review form.box input[type=text].wide { flex: 1 1 100%; height: 44px; }
  .pg-claim .v-review form.box button { flex: 1; min-height: 44px; }
  .pg-claim .nextitem { height: 44px; margin-left: auto; }
  .pg-claim .fold > .body { padding-left: var(--s4); }
  .pg-claim details.why > summary { flex-wrap: wrap; }
}
""" + _paired()

"""Step 3 of Set up and run (ui/setup_page.py): the claims.

A claim is read against the words it came from, so the step shows one paragraph at a time, whole,
with its claims under it. One button accepts them and opens the next paragraph that still needs a
decision; a claim that is wrong is reworded or removed first. A claim code found something to check
in (it says too little to find its record, leaves out a limit its paragraph gives, writes a name
the paragraph does not, ...) is accepted on its own, with what to check under it (the held claims
of core/claims/left_out.py why_alone).

Under the open paragraph, folded: the paragraphs no claim came from, what the proposal left out,
every claim in one list (their order, and those removed), and the events the document defines."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from functools import cached_property

from core import pipeline
from core.audit import case_events
from core.claims.left_out import (
    WHOLE,
    Alone,
    LeftOut,
    Proposals,
    Retyped,
    left_out,
    retyped,
    why_alone,
)
from core.claims.pointers import Pointer, pointers
from core.claims.propose import PROPOSE_ACTION, load_paragraphs
from core.claims.whole.reading import READ_ONCE
from core.contracts import Claim, ClaimType
from core.ingest.govdoc import WholeParagraph, whole_paragraphs
from core.llm.cloud import is_cloud_sha
from core.report.fmt import e, q, typed, value
from core.review.status import claim_name, claim_sort_key
from ui import parts as k
from ui import standing as S
from ui.icons import icon
from ui.pages import Page, _select, link
from ui.records import MONTHS
from ui.setup_case import OPEN, Setup, Shown, at, first, on

STRIP = 40  # paragraphs shown at once; more fold behind the ones around the open one
IN_VIEW = 6  # paragraphs without a claim that stay in view on a finished step
SHOWN_NUMBERS = 8  # the paragraph numbers a fold's title still lists
_LOCKED = "<p class='su-foot'>Locked while the audit runs.</p>"
# what a claim of each kind says, beside the kind's own name
_SAYS = {
    ClaimType.COMMUNICATION: "someone sent, received or said something",
    ClaimType.IDENTITY: "who uses or owns an account, number or phone",
    ClaimType.TIMING: "when a message, call or record was made",
    ClaimType.CONTENT_MEANING: "what a message meant, or what a picture shows",
    ClaimType.COUNT: "how many messages, calls or contacts",
    ClaimType.ABSENCE: "something did not happen, or no contact took place",
    ClaimType.ROLE: "what part a person played",
    ClaimType.EVENT: "an act or event outside the phone records",
}


@dataclass(frozen=True)
class Claims:
    """The document's paragraphs and the claims taken from each."""

    conn: sqlite3.Connection
    paras: tuple[WholeParagraph, ...]
    each: dict[str, Claim]  # removed ones too
    of: dict[str, tuple[str, ...]]  # a paragraph's claims, by its id: proposed ones, then added
    titles: dict[str, str]  # the documents
    clouded: frozenset[str]  # the model runs Claude did

    @cached_property
    def by_id(self) -> dict[str, WholeParagraph]:
        return {part: p for p in self.paras for part in p.part_ids}

    @cached_property
    def waiting(self) -> frozenset[str]:
        return frozenset(i for i, c in self.each.items() if c.status.value == "proposed")

    @cached_property
    def why(self) -> dict[str, Alone]:
        """What to check in each proposed claim that is accepted one by one, and never with
        others."""
        log = Proposals(self.conn)
        each = ((i, self.each[i]) for i in self.waiting)
        found = {
            i: why_alone(self.conn, c.paragraph_id, c.text, c.claim_type, log) for i, c in each
        }
        return {i: why for i, why in found.items() if why}

    @property
    def held(self) -> frozenset[str]:
        return frozenset(self.why)

    @cached_property
    def moved(self) -> dict[str, Retyped]:
        """The claims whose type code changed (core/claims/safe_type.py)."""
        return retyped(self.conn)

    def open_ends(self, id: str) -> tuple[Pointer, ...]:
        """Where the document gives what the claim leaves open (core/claims/pointers.py)."""
        why = self.why.get(id, Alone())
        sent = {x.paragraph_id for x in (*why.places, *why.told)}
        claim = self.each[id]
        found = pointers(claim.text, claim.paragraph_id, *self._pointed)
        return tuple(p for p in found if p.paragraph_id not in sent)  # shown already

    @cached_property
    def _pointed(self) -> tuple:
        """The document, and the events the examiner entered: read once for a page."""
        entered = [ev.name for ev in case_events.stored(self.conn)]
        return load_paragraphs(self.conn), entered, {}

    @property
    def decided(self) -> int:
        return len(self.each) - len(self.waiting)

    @property
    def removed(self) -> tuple[str, ...]:
        return tuple(
            i for ids in self.of.values() for i in ids if self.each[i].status.value == "removed"
        )

    def open_in(self, para: str) -> tuple[str, ...]:
        """The paragraph's claims that still need a decision."""
        return tuple(i for i in self.of.get(para, ()) if i in self.waiting)

    def next_open(self, para: str) -> WholeParagraph | None:
        """The next paragraph with a claim to decide, after this one and round to the start;
        None when there is no other."""
        ids = [p.first.id for p in self.paras]
        here = ids.index(para) if para in ids else -1
        return next(
            (p for p in (*self.paras[here + 1 :], *self.paras[: max(here, 0)])
             if self.open_in(p.first.id)),
            None,
        )  # fmt: skip

    def name(self, claim: str) -> str:
        """ "¶4.1", or the id the examiner typed. Plain text."""
        return claim_name(self.conn, claim, self.each[claim].paragraph_id)


def read(conn: sqlite3.Connection) -> Claims:
    paras = tuple(p for p in whole_paragraphs(conn) if p.text.strip())
    home = {part: p.first.id for p in paras for part in p.part_ids}
    each = {c.id: c for c in pipeline.load_claims(conn, include_removed=True)}
    of: dict[str, list[str]] = {}
    for c in sorted(each.values(), key=lambda c: (c.model_run_id is None, claim_sort_key(c.id))):
        of.setdefault(home.get(c.paragraph_id, c.paragraph_id), []).append(c.id)
    return Claims(
        conn,
        paras,
        each,
        {pid: tuple(ids) for pid, ids in of.items()},
        dict(conn.execute("SELECT id, title FROM govdocs")),
        frozenset(
            run
            for run, sha in conn.execute(
                "SELECT id, model_sha256 FROM model_runs WHERE purpose = 'claims'"
            )
            if is_cloud_sha(sha)
        ),
    )


# ---------------------------------------------------------------- the step


def step(page: Page, conn: sqlite3.Connection, s: Setup) -> Shown:
    c = read(conn)
    if not c.paras:
        return Shown(
            "import the government's document first",
            "<section class='k-card su-step' aria-label='Claims'><p>Claims come from the "
            "government's document, and this case has none yet.</p><div class='su-go'>"
            + k.button(at(S.FILES), "Go to step 1: the files", not s.asks_first)
            + "</div></section>",
        )
    proposing = s.job is not None and s.job.kind == "propose"
    if proposing and not (c.each and (s.para or s.listed)):
        return _working(s, c)
    if not c.each:
        return _start(page, s, c)
    left = LeftOut() if proposing else left_out(conn)  # half a proposal is no measure of it
    n = len(c.each)
    gone = len(c.removed)
    kept = n - gone
    if c.waiting:
        says, act = "check the claims", ""
    elif not kept:
        says, act = "no claim is left to audit", ""
    else:
        every = {1: "the claim is", 2: "both claims are"}.get(n, f"all {n:,} claims are")
        says = (
            f"{k.count(kept, 'claim')} {'is' if kept == 1 else 'are'} accepted, {gone:,} removed"
            if gone
            else f"{every} accepted"
        )
        act = s.onward(S.CLAIMS)
    asked = c.by_id.get(s.para)
    para = asked if asked is not None and asked.first.id in c.of else None
    if para is None and c.waiting:
        para = c.next_open("")
    none, unread = _without(c, left)
    if proposing:
        read_ = _read(conn)
        none = [p for p in none if not read_.isdisjoint(p.part_ids)]
    if para is None:
        card, folded = _finished(page, s, c, none, proposing or bool(unread)), ""
    else:
        card, folded = _paragraph(page, s, c, para), _none_fold(page, s, c, none)
    return Shown(
        says,
        (_still_reading(s) if proposing else _unread_note(page, s, unread, left) + _once(c, left))
        + card
        + _suggested(c)
        + k.folds(folded, _left_fold(c, left), _list(page, s, c), events(page, s, c)),
        act,
        f"{c.decided:,} of {n:,} decided" if c.waiting else "",
    )


def fact(conn: sqlite3.Connection, s: Setup, now: bool) -> str:
    """The step's one line in the list of steps."""
    if s.job is not None and s.job.kind == "propose" and now:
        return _progress(s)
    by = dict(conn.execute("SELECT status, COUNT(*) FROM claims GROUP BY status"))
    n = sum(by.values())
    if not n:
        return "The AI suggests them, you accept each one"
    if now or by.get("proposed"):  # beside the open step, which says how many were accepted
        return f"{n - by.get('proposed', 0):,} of {n:,} decided"
    gone = by.get("removed", 0)
    return f"{n - gone:,} accepted, {gone if gone else 'none'} removed"


def still_to_do(conn: sqlite3.Connection) -> str:
    """What this step still needs before an audit, in the words the step itself uses."""
    by = dict(conn.execute("SELECT status, COUNT(*) FROM claims GROUP BY status"))
    if n := by.get("proposed", 0):
        return f"Check the claims: {n:,} still {'needs' if n == 1 else 'need'} your decision."
    if by:
        return "Every claim was removed: put one back, or add your own."
    return "Find the claims: the AI proposes them, or you add your own."


def _read(conn: sqlite3.Connection) -> set[str]:
    """The paragraphs a proposal has read, as each one is logged (core/claims/propose.py)."""
    logged = conn.execute("SELECT payload_json FROM audit_log WHERE action = ?", (PROPOSE_ACTION,))
    out: set[str] = set()
    for (payload,) in logged:
        entry = json.loads(payload)
        failed = entry.get("whole_document", {}).get("unread", ())  # sent, and no usable answer
        out |= set(entry.get("paragraphs", ())) - set(failed)
    return out


def unread(conn: sqlite3.Connection) -> tuple[tuple[str, ...], int]:
    """What the claims may not cover, because nobody has looked: the documents no claim came from
    and no proposal has read, by file, and how many paragraphs of the others the last proposal did
    not reach. Nothing while the case has no claim: this step then asks for the first."""
    claimed = {id for (id,) in conn.execute("SELECT DISTINCT paragraph_id FROM claims")}
    if not claimed:
        return (), 0
    read_ = _read(conn)
    left: dict[str, list[WholeParagraph]] = {}
    seen: set[str] = set()
    for p in whole_paragraphs(conn):
        if not (claimed | read_).isdisjoint(p.part_ids):
            seen.add(p.first.govdoc_id)
        elif p.text.strip():
            left.setdefault(p.first.govdoc_id, []).append(p)
    files = conn.execute(
        "SELECT g.id, s.file_name FROM govdocs g JOIN sources s ON s.id = g.source_id ORDER BY g.id"
    )
    rest = [p for doc in seen for p in left.get(doc, ())]
    return (
        tuple(str(name) for doc, name in files if doc not in seen),
        len(_counted(rest)[0]) if read_ else 0,
    )


def missed(s: Setup) -> list[str]:
    """The same in words, a line for each. HTML."""
    out = []
    if s.bare:
        which = q(s.bare[0]) if len(s.bare) == 1 else k.count(len(s.bare), "document")
        out.append(f"No claim yet from {which}")
    if s.unread:
        out.append(f"{k.count(s.unread, 'paragraph')} not read yet")
    return out


# ---------------------------------------------------------------- before any claim


def _start(page: Page, s: Setup, c: Claims) -> Shown:
    left = left_out(c.conn)
    none, unread = _without(c, left)
    tried = bool(left.unread or left.unclaimed or left.dropped or left.ask or left.apart)
    said = ""
    if tried:
        read_ = f"{len(none):,} of " if unread else ""  # it stopped before the last one
        # whichever AI it was: the case may have been given another one since
        said = k.note(
            f"<p>The AI read {read_}{k.count(len(none) + len(unread), 'paragraph')} and proposed "
            "no claim that passed its checks. Add one yourself, or propose claims again.</p>"
        )
    foot = (
        f"<p class='su-foot'>{e(first(s.ai))} suggests claims from the document. It can miss some. "
        "Read the document yourself, check each claim beside its paragraph, and add what is "
        "missing afterwards: once a paragraph has a claim, Mabillon proposes no others from it."
        "</p>"
    )
    return Shown(
        "find the claims",
        "<section class='k-card su-step' aria-label='Claims'><p>A claim is one statement from the "
        "document, to check against the phone records. Nothing is audited until you accept it."
        f"</p>{said}<div class='su-go'>"
        + _propose(page, s, "Propose claims", lead=True)
        + ("" if _shut(s, "audit", "propose") else "<a href='/claim/new'>Add a claim yourself</a>")
        + f"</div>{foot}</section>"
        + k.folds(
            _none_fold(page, s, c, none) if tried else "",
            _left_fold(c, left),
            events(page, s, c),
        ),
    )


def _shut(s: Setup, *kinds: str) -> bool:
    """A job at work keeps this shut (ui/app.py NEEDS_NO_JOB)."""
    return s.job is not None and s.job.kind in kinds


def _propose(page: Page, s: Setup, words: str, lead: bool = False) -> str:
    """The button that has the case's AI propose claims, or what it waits for."""
    if s.job is not None:
        return f"<p class='su-wait'>You can propose claims when {e(s.wait)}.</p>"
    if not s.done(S.AI):
        solid = lead and not s.asks_first
        return k.button(at(S.AI), "Go to step 2: where the AI runs", solid) + (
            "<p class='su-wait'>The AI proposes claims, and it is not ready yet.</p>"
        )
    solid = " class='primary'" if lead and not s.asks_first else ""
    return page.form(
        "/claims/propose",
        f"<button type='submit'{solid}>{words} with {e(s.ai)}</button>",
        "inline",
        back=at(S.CLAIMS),
    )


def _progress(s: Setup) -> str:
    """ "5 of 17 paragraphs read", or what a reading of the whole document is doing."""
    if s.job is None or not s.job.total:
        return "Starting"
    if s.job.stage:
        return f"{s.job.stage} ({s.job.done + 1:,} of about {s.job.total:,})"
    return f"{s.job.done:,} of {k.count(s.job.total, 'paragraph')} read"


def _still_reading(s: Setup) -> str:
    """Over the claims so far, while the proposal goes on."""
    return k.note(
        f"<p>{e(first(s.ai))} is still reading the document: {_progress(s)}. "
        f"<a href='{e(at(S.CLAIMS))}'>See its progress</a></p>"
    )


def _working(s: Setup, c: Claims) -> Shown:
    """The proposal at work. The page updates itself, so it holds no field and no fold."""
    done, total = (s.job.done, s.job.total) if s.job is not None else (0, 0)
    so_far = c.next_open("")
    links = "" if s.done(S.PHONES) else k.button(at(S.PHONES), "Meanwhile, say who used each phone")
    if so_far is not None:
        see = link("/setup", open=OPEN[S.CLAIMS], para=so_far.first.id)
        links += f"<a href='{e(see)}'>See the claims so far</a>"
    whole = s.job is not None and bool(s.job.stage)
    how = "It reads the document as a whole" if whole else "It works one paragraph at a time"
    of = "Readings done" if whole else "Paragraphs read"
    return Shown(
        f"{e(s.ai)} is reading the document",
        f"<section class='k-card su-step' aria-label='Claims'><p>{how}. "
        "You then check each claim beside its paragraph, and add what it missed.</p>"
        f"<progress class='su-bar' max='{total or 1}' value='{done}' aria-label='{of}'>"
        f"{done} of {total}</progress><p class='su-at'><b>{_progress(s)}</b>"
        "<span class='muted'>This page updates itself.</span></p>"
        + (f"<div class='su-go'>{links}</div>" if links else "")
        + "<p class='su-foot'>Until it is done, you cannot add a file or a claim, or change where "
        "the AI runs.</p></section>",
        waits=True,
    )


# ---------------------------------------------------------------- one paragraph and its claims


def label(p: WholeParagraph) -> str:
    """The paragraph's printed number, or its place in the document for one that has none."""
    return p.first.label or f"#{p.first.para_no}"


def _place(c: Claims, p: WholeParagraph, inside: bool = False) -> str:
    """ "Page 1, paragraph 4", with the document's name when the case has several. inside: it
    stands in the middle of a sentence. HTML."""
    pages = sorted(set(p.part_pages))
    on_ = f"Pages {pages[0]} to {pages[-1]}" if len(pages) > 1 else f"Page {p.first.page}"
    where = e(f"{on_}, paragraph {label(p)}")
    title = c.titles.get(p.first.govdoc_id, "")
    named = len(c.titles) > 1 and title
    if named or inside:
        where = where[0].lower() + where[1:]
    return f"{q(title)}, {where}" if named else where


def address(p: WholeParagraph) -> str:
    return link("/setup", open=OPEN[S.CLAIMS], para=p.first.id)


def _add(p: WholeParagraph) -> str:
    return link("/claim/new", paragraph=p.first.id)


def _strips(c: Claims, para: WholeParagraph | None) -> str:
    """The paragraphs with claims, one strip for each document: which are decided, which is open."""
    out: list[str] = []
    open_ = para.first.id if para is not None else ""
    for doc in dict.fromkeys(p.first.govdoc_id for p in c.paras):
        with_ = [p for p in c.paras if p.first.govdoc_id == doc and p.first.id in c.of]
        if not with_:
            continue
        several = len(c.titles) > 1
        same = Counter(label(p) for p in with_)

        def mark(p: WholeParagraph, same: Counter[str] = same) -> str:
            here = p.first.id == open_
            done = not c.open_in(p.first.id)
            page_ = f", page {p.first.page}" if same[label(p)] > 1 else ""
            name = f"paragraph {label(p)}{page_}{', decided' if done else ''}"
            cls = " class='ok'" if done and not here else ""
            return (
                f"<a href='{e(address(p))}'{cls}{' aria-current=page' if here else ''}"
                f" aria-label='{e(name)}'>{icon('check') if done and not here else ''}"
                f"{value(label(p))}</a>"
            )

        name = q(c.titles[doc]) + ", paragraph" if several else "Paragraph"
        about = f"Paragraphs with claims{f' in document {len(out) + 1}' if several else ''}"
        near = with_
        rest = ""
        if len(with_) > STRIP:
            i = next((n for n, p in enumerate(with_) if p.first.id == open_), 0)
            start = max(0, min(i - STRIP // 2, len(with_) - STRIP))
            near = with_[start : start + STRIP]
            left = sum(1 for p in with_ if c.open_in(p.first.id))
            rest = (
                f"<details class='su-more su-every-para'><summary>All {len(with_):,} paragraphs "
                f"with claims, {left:,} still to decide</summary>"
                f"<div class='su-strip'>{''.join(map(mark, with_))}</div></details>"
            )
        out.append(
            f"<nav class='su-strip' aria-label='{about}'><span>{name}</span>"
            f"{''.join(map(mark, near))}</nav>{rest}"
        )
    return "".join(out)


def _paragraph(page: Page, s: Setup, c: Claims, p: WholeParagraph) -> str:
    """One paragraph as printed, then what each claim from it says."""
    ids = c.of[p.first.id]
    scan = (
        k.limit("Read from a scanned page. Check these words against the document itself.")
        if p.first.ocr
        else ""
    )
    add = (
        ""
        if _shut(s, "audit", "propose")
        else f"<a class='su-add' href='{e(_add(p))}'>{icon('plus')}Add a claim<span class='vh'> "
        f"from paragraph {e(label(p))}</span></a>"
    )
    said = "as read from a scan" if p.first.ocr else "as printed"
    return (
        "<section class='k-card su-step su-claims' aria-labelledby='pn'>"
        "<p>Does each claim say what the paragraph says? If not, reword or remove it.</p>"
        + _LOCKED * s.locked
        + _strips(c, p)
        + f"<div class='su-para'><h2 id='pn'>{_place(c, p)}, {said}</h2>"
        f"<p class='k-doc su-flow'>{q(p.text)}</p>{scan}</div>"
        f"<div class='su-top'><h2>{_who(c, ids)}</h2>{add}</div>"
        f"<ol class='su-cl'>{''.join(_claim(page, s, c, p, i) for i in ids)}</ol>"
        + _bar(page, s, c, p)
        + "<p class='su-foot'>Nothing is audited until you accept it. Each acceptance is logged "
        "under your name.</p></section>"
    )


def _who(c: Claims, ids: Iterable[str]) -> str:
    """Who proposed these claims: "Claude proposed 2 claims, 1 added by hand"."""
    runs = [r for i in ids if (r := c.each[i].model_run_id) is not None]
    by_hand = len(list(ids)) - len(runs)
    if not runs:
        return f"{k.count(by_hand, 'claim')} added by hand"
    who = "Claude" if all(r in c.clouded for r in runs) else "The AI"
    more = f", {by_hand:,} added by hand" if by_hand else ""
    return f"{who} proposed {k.count(len(runs), 'claim')}{more}"


def _kind(claim: Claim) -> str:
    """What kind of statement it is, and what that means."""
    kind = claim.claim_type.value.replace("_", " ")
    return e(f"{kind}: {_SAYS[claim.claim_type]}")


def _status(claim: Claim) -> str:
    return {
        "accepted": "Accepted",
        "edited": "Accepted in your words",
        "removed": "Removed, not audited",
    }.get(claim.status.value, "")


def _decide(
    page: Page, p: WholeParagraph, id: str, status: str, inside: str, cls: str = "inline"
) -> str:
    """A form that decides one claim. The status goes by a hidden field, so its button is drawn as
    the plain one it is (the theme draws an "accepted" button solid)."""
    return page.form(
        "/claim/edit",
        f"<input type='hidden' name='claim' value='{e(id)}'>"
        f"<input type='hidden' name='status' value='{status}'>{inside}",
        cls,
        address(p),
        f"claim-{id}",
    )


def _claim(page: Page, s: Setup, c: Claims, p: WholeParagraph, id: str) -> str:
    """One claim: its words, what kind it is, and how to put it right."""
    claim, name = c.each[id], typed(c.name(id))
    gone = claim.status.value == "removed"
    of = f"<span class='vh'> {name}</span>"
    if s.locked:
        do = ""
    elif gone:
        do = _decide(page, p, id, "accepted", f"<button type='submit'>Put back{of}</button>")
    else:
        words = k.field(
            f"w-{id}",
            f"Wording of {name}",
            f"<textarea id='w-{e(id)}' name='text' rows='3' required>{e(claim.text)}</textarea>",
            help="Saving accepts the claim in these words.",
        )
        save = "<button type='submit'>Save the wording</button>"
        do = (
            f"<details><summary>Reword{of}</summary>"
            f"{_decide(page, p, id, 'edited', words + save, '')}</details>"
        ) + _decide(page, p, id, "removed", f"<button type='submit' class='rm'>Remove{of}</button>")
    stands = _status(claim)
    note, moved = "", c.moved.get(id)
    if moved is not None and not gone:
        shut = s.locked or _shut(s, "propose")
        note = _type_note(claim, moved, "" if shut else _type_back(page, p, id, moved.model))
    return (
        f"<li id='claim-{e(id)}'{' class=su-out' if gone else ''}><b class='id'>"
        f"<a href='{e(link('/claim', id=id))}'>{name}</a></b>"
        f"<div><p class='tx su-flow'>{q(claim.text)}</p><small>"
        + (f"<span class='su-st'>{stands}.</span> " if stands else "")
        + f"{_kind(claim)}</small>{note}"
        f"{_claim_marks(c.why[id]) if id in c.held else ''}{'' if gone else _open_ends(c, id)}"
        f"{_alone(page, s, c, p, id) if id in c.held else ''}</div>"
        f"<div class='do'>{do}</div></li>"
    )


def _type_back(page: Page, p: WholeParagraph, id: str, was: str) -> str:
    """The one button that gives a claim the type the AI gave it."""
    return page.form(
        "/claim/type",
        f"<input type='hidden' name='claim' value='{e(id)}'>"
        f"<button type='submit'>List it as {e(was.replace('_', ' '))} again</button>",
        "su-alone",
        address(p),
        f"claim-{id}",
    )


def _type_note(claim: Claim, moved: Retyped, back: str) -> str:
    """Under a claim whose type code changed (core/claims/safe_type.py): both types, the words
    behind the change, and back, the button that undoes it ("" while nothing can be changed)."""
    was, now = (e(name.replace("_", " ")) for name in (moved.model, moved.code))
    if moved.back_by:
        return (
            f"<p class='su-fine'>Listed as {was}, the type the AI gave it. "
            f"{typed(moved.back_by.removeprefix('expert:'))} set it back from {now}.</p>"
        )
    folded = (" ".join(x.split()).casefold() for x in (moved.words, claim.text))
    edited = claim.status.value == "edited" and next(folded) not in next(folded)
    return (
        f"<details class='su-more'><summary>Listed as {now}, not {was} as the AI had it</summary>"
        f"<p>{'Before you reworded it, it said' if edited else 'It says'} "
        f"\u201c{q(moved.words)}\u201d, which the phone's records alone cannot settle. As {now}, "
        "it needs a person to accept its evidence before it can be supported."
        + (" If nothing left in it needs a person, set the type back." if edited else "")
        + f"</p>{back}</details>"
    )


def _claim_marks(why: Alone) -> str:
    """What to check before a claim is accepted, each thing code found (core/claims/left_out.py
    why_alone). A mark is not a finding: the claim may be right."""

    def said(words: Iterable[str]) -> str:
        return k.listed(f"\u201c{q(w)}\u201d" for w in words)

    def of(kind: str) -> list[str]:
        return [x.words for x in why.limits if x.kind == kind]

    marks: list[str] = []
    if lost := of("lost"):
        marks.append(f"Its paragraph says {said(lost)}, and this claim does not.")
    if added := of("added"):
        marks.append(f"This claim says {said(added)}, and its paragraph does not.")
    if cut := of("cut"):
        marks.append(
            f"Its paragraph starts in the middle of a sentence ({said(cut)} \u2026). Read the "
            "printed page: the missing words can change what it says."
        )
    if quote := of("quote"):
        marks.append(
            f"This claim quotes part of {said(quote)}. The words it leaves out can change what the "
            "message says."
        )
    if told := of("reworded"):
        marks.append(f"This claim puts {said(told)} in its own words. Check that it says the same.")
    if inside := of("quoted"):
        them = "it" if len(inside) == 1 else "them"
        marks.append(
            f"Its paragraph writes {said(inside)} only inside quoted words. Check that this claim "
            f"does not give {them} as the record's own."
        )
    if other := why.elsewhere:
        belongs = "it belongs" if len(other) == 1 else "they belong"
        marks.append(
            f"This claim says {said(other)}, which its paragraph may say of another record. Check "
            f"that {belongs} to this one."
        )
    if ends := why.quote_ends:
        marks.append(
            f"The AI ended the quote{'s' if len(ends) > 1 else ''} {said(ends)} with a full stop "
            "or comma that is not there in the paragraph, so Mabillon took it out of the quote. "
            "Check that the quote is the whole message."
        )
    if why.points:
        marks.append(
            f"{said(why.points)} point{'s' if len(why.points) == 1 else ''} to something this "
            "claim does not say."
        )
    if why.names:
        marks.append(
            f"{said(why.names)} {'is' if len(why.names) == 1 else 'are'} not in this paragraph "
            "as written."
        )
    if why.broken:
        marks.append(
            f"The document breaks {said(why.broken)} across a line, so "
            f"{'it' if len(why.broken) == 1 else 'each'} may or may not have a hyphen. Check the "
            "page."
        )
    if why.unclear and not why.points:
        marks.append(
            "It does not say which message, call or other record it means. Find it in the "
            "paragraph, or reword the claim to give the date with the time, number, account or "
            "exact words."
        )
    marks += [f"{q(m[:1].upper() + m[1:])}." for m in why.marks]
    lines = [f"<span>{m}</span>" for m in marks]
    for place in why.told:
        what = (
            "Its sentence goes on in"
            if place.gives == "rest"
            else f"\u201c{q(place.fact)}\u201d is from"
            if place.fact
            else "A detail is from"
        )
        lines.append(
            f"<span>{what} {q(place.name)}:</span>"
            f"<blockquote>{q(' '.join(place.words.split()))}</blockquote>"
        )
    for place in why.places:  # last, each with its words right under it
        what = {"date": "Date", "row": "Row"}.get(place.kind, "Detail")
        lines.append(
            f"<span>{what} taken from {q(place.name)}:</span>"
            f"<blockquote>{'<br>'.join(map(q, place.parts))}</blockquote>"
        )
    if len(lines) == 1:
        return f"<div class='su-you'>{icon('ring')}<div>{lines[0]}</div></div>"
    source = "document" if why.told else "paragraph"
    return (
        f"<div class='su-you'>{icon('ring')}<div><span>Check {len(lines)} things against the "
        f"{source}:</span><ul>{''.join(f'<li>{x}</li>' for x in lines)}</ul></div></div>"
    )


def _open_ends(c: Claims, id: str) -> str:
    """Where the document gives what a claim leaves open, under the claim until it is reworded. A
    date is shown only as the document's words, never as the claim's date: the examiner reads the
    place and decides."""
    out = []
    for x in c.open_ends(id):
        at_ = c.by_id.get(x.paragraph_id or "")
        place = _place(c, at_, inside=True) if at_ is not None else ""
        said, words = f"\u201c{q(x.said)}\u201d", x.words
        line = fold = ""
        if x.kind == "date_here":
            dates = k.listed(f"\u201c{q(w)}\u201d" for w in x.words)
            line = (
                f"No date in this claim. Its paragraph writes {dates}: check the day, then reword."
            )
        elif x.kind == "date_before":
            line = (
                "No date in this claim or its paragraph. The last date before it may be another "
                "day: check, then reword."
            )
            fold = f"The last date before it ({place})"
        elif x.kind == "may_before":
            line = (
                "No date in this claim or its paragraph. A number before it may be a date: check, "
                "then reword."
            )
            fold = f"Dates and numbers before it (up to {place})"
        elif x.kind == "event":
            line = (
                f"No date in this claim. Its paragraph gives the day only as {said}: find that day "
                "in the document, then reword."
            )
        elif x.kind == "no_date":
            line = "No date in this claim, and the document writes none before it."
        elif x.kind == "defined":
            line = (
                f"This claim is dated only by {said}. <a href='#events'>Enter that event</a>, or "
                "reword the claim."
            )
            fold = f"Where the document defines it ({place})"
        elif x.kind == "table" and not x.words:
            line = f"{said} was not found in the table at {place}."
        else:  # a table's row, a cited paragraph, or "the same records"
            fold = f"{said} points to {place}"
            if x.kind != "table" and at_ is not None:
                words = (at_.text,)
        if line:
            out.append(f"<p class='su-fine'>{line}</p>")
        if fold:
            out.append(
                f"<details class='su-more'><summary>{fold}</summary><blockquote>"
                f"{'<br>'.join(q(w) for w in words)}</blockquote></details>"
            )
    return "".join(out)


def _alone(page: Page, s: Setup, c: Claims, p: WholeParagraph, id: str) -> str:
    """The button that accepts a claim with something to check in it, on its own."""
    if s.locked:
        return ""
    words, to = _next(s, c, p) if c.open_in(p.first.id) == (id,) else ("", "")
    press = f"<button type='submit'>Accept {typed(c.name(id))} as written{words}</button>"
    return _decide(page, p, id, "accepted", to + press, "su-alone")


def _next(s: Setup, c: Claims, p: WholeParagraph) -> tuple[str, str]:
    """What follows the paragraph's last decision: the words on its button, and the field that
    takes the examiner there."""
    to = c.next_open(p.first.id)
    if to is None:
        return " and finish", on(at(S.CLAIMS))
    return f", go to paragraph {e(label(to))}", on(address(to))


def _bar(page: Page, s: Setup, c: Claims, p: WholeParagraph) -> str:
    """The one button that accepts what is left in the paragraph, and the way on."""
    if s.locked:
        return ""
    still, to = c.open_in(p.first.id), c.next_open(p.first.id)
    if not still:
        # decided: the way on, or back to the finished step
        go = (
            k.button(address(to), f"Go to paragraph {e(label(to))}", not s.asks_first)
            if to is not None
            else k.button(at(S.CLAIMS), "Done with this paragraph")
        )
        return f"<div class='su-go'>{go}</div>"
    take = [i for i in still if i not in c.held]
    later = f"<a href='{e(address(to))}'>Decide later</a>" if to is not None else ""
    if not take:
        return f"<div class='su-go'>{later}</div>" if later else ""
    alone = len(take) == len(c.of[p.first.id])  # every claim of the paragraph is accepted here
    which = (
        ("this claim" if alone else "the other claim")
        if len(take) == 1
        else f"these {len(take):,}"
        if alone
        else f"the other {len(take):,}"
    )
    # one that is accepted on its own still waits here: the examiner stays with the paragraph
    words, then = _next(s, c, p) if len(take) == len(still) else ("", "")
    solid = "" if s.asks_first else " class='primary'"
    return page.form(
        "/claims/accept",
        f"<input type='hidden' name='paragraph' value='{e(p.first.id)}'>"
        f"<input type='hidden' name='claims' value='{e(','.join(take))}'>{then}"
        f"<button type='submit'{solid}>Accept {which}{words}</button>{later}",
        "su-go",
        back=address(p),
    )


# ---------------------------------------------------------------- paragraphs without a claim


def _without(c: Claims, left: LeftOut) -> tuple[list[WholeParagraph], list[WholeParagraph]]:
    """The paragraphs no claim came from, and those a proposal has not reached yet."""
    missed = {u.paragraph_id for u in left.unread if not u.has_claim}
    bare = [p for p in c.paras if p.first.id not in c.of]
    return (
        [p for p in bare if p.first.id not in missed],
        [p for p in bare if p.first.id in missed],
    )


def _counted(paras: list[WholeParagraph]) -> tuple[list[WholeParagraph], list[WholeParagraph]]:
    """The ones a reader looks for by number, and the parts (a title, a heading) that the document
    gives none. A document that numbers nothing has only the first kind, by place."""
    numbered = [p for p in paras if p.first.label]
    return (numbered, [p for p in paras if not p.first.label]) if numbered else (paras, [])


def _title(paras: list[WholeParagraph]) -> str:
    """ "No claim came from 4 paragraphs: 1, 2, 3 and 16"."""
    main, _ = _counted(paras)
    names = [value(label(p)) for p in main]
    if len(names) == 1:
        return f"No claim came from paragraph {names[0]}"
    listed = f": {k.listed(names)}" if len(names) <= SHOWN_NUMBERS else ""
    return f"No claim came from {k.count(len(names), 'paragraph')}{listed}"


def _none_list(s: Setup, c: Claims, paras: list[WholeParagraph]) -> str:
    """Each paragraph no claim came from, whole, with the way to add one from it."""
    main, other = _counted(paras)

    def row(p: WholeParagraph) -> str:
        add = (
            ""
            if _shut(s, "audit", "propose")
            else f"<a href='{e(_add(p))}'>{icon('plus')}Add a claim from it<span class='vh'>, "
            f"paragraph {e(label(p))}</span></a>"
        )
        return f"<li><small>{_place(c, p)}</small><p class='su-flow'>{q(p.text)}</p>{add}</li>"

    out = f"<ul class='su-none'>{''.join(map(row, main[:IN_VIEW]))}</ul>"
    if more := main[IN_VIEW:]:
        rest = "paragraph" if len(more) == 1 else k.count(len(more), "paragraph")
        out += (
            f"<details class='su-more'><summary>The other {rest}</summary>"
            f"<ul class='su-none'>{''.join(map(row, more))}</ul></details>"
        )
    if other:
        parts = k.count(len(other), "part")
        out += (
            f"<details class='su-more'><summary>{parts} the document gives no number"
            f"</summary><ul class='su-none'>{''.join(map(row, other))}</ul></details>"
        )
    return out


def _again(page: Page, s: Setup, c: Claims, paras: list[WholeParagraph]) -> str:
    """The paragraphs without a claim can be read once more, by the AI the case uses now."""
    if s.job is not None or not s.done(S.AI):
        return ""
    read_ = any(claim.model_run_id is not None for claim in c.each.values())
    what = "that paragraph" if len(paras) == 1 else "those paragraphs"
    words = f"Have {e(s.ai)} read {what}{' again' if read_ else ''}"
    return page.form(
        "/claims/propose",
        f"<button type='submit' class='su-quiet'>{words}</button>",
        "su-again-form",
        back=at(S.CLAIMS),
    )


def _none_fold(page: Page, s: Setup, c: Claims, paras: list[WholeParagraph]) -> str:
    if not paras:
        return ""
    return k.fold(_title(paras), _none_list(s, c, paras) + _again(page, s, c, paras), id="none")


def _finished(page: Page, s: Setup, c: Claims, none: list[WholeParagraph], partly: bool) -> str:
    """Every claim is decided: what the document says that no claim was taken from. partly: a
    proposal has not read all of it."""
    if len(c.removed) == len(c.each):
        return (
            "<section class='k-card su-step' aria-label='Claims'><p>Every claim was removed, so "
            "there is nothing to audit. Put one back, or <a href='/claim/new'>add one yourself</a>."
            f"</p>{_rows(page, s, c)}</section>"
        )
    if not none:
        see = "" if s.locked else ", or to change one"
        so_far = " read so far" if partly else ""
        return (
            "<section class='k-card su-step su-claims' aria-labelledby='no'><h2 id='no'>Every "
            f"paragraph{so_far} gave a claim</h2><p>The audit tests only the claims you accept. "
            f"Open a paragraph to see its claims{see}.</p>{_LOCKED * s.locked}{_strips(c, None)}"
            "</section>"
        )
    main, _ = _counted(none)
    one = len(main) == 1
    n = f"paragraph {e(label(main[0]))}" if one else f"{len(main):,} paragraphs"
    ask = "Does it say something" if one else "Does one of them say something"
    wait = s.wait if _shut(s, "audit", "propose") else ""
    when = f"you can add the claim when {e(wait)}" if wait else "add the claim yourself"
    return (
        "<section class='k-card su-step' aria-labelledby='no'>"
        f"<h2 id='no'>No claim came from {n}. {ask} about the phones?</h2><p>If so, {when}. "
        "The audit tests only the claims you accept.</p>"
        f"{_none_list(s, c, none)}{_again(page, s, c, none)}</section>"
    )


def _suggested(c: Claims) -> str:
    """Under the claims of an AI, on every page of the step: they are not all there may be."""
    if all(x.model_run_id is None for x in c.each.values()):
        return ""
    return (
        "<p class='su-foot'>These are suggestions, and some can be missing: a sentence that gave "
        "one can hold more. Read the document yourself, and add what is missing.</p>"
    )


def _on_pages(paras: list[WholeParagraph]) -> str:
    """ "It is on page 3.", "They are on pages 2 and 3."."""
    pages = sorted({n for p in paras for n in p.part_pages})
    which = f"page {pages[0]}" if len(pages) == 1 else f"pages {k.listed(list(map(str, pages)))}"
    return f"{'It is' if len(paras) == 1 else 'They are'} on {which}."


def _once(c: Claims, left: LeftOut) -> str:
    """The paragraphs whose claims no second reading checked, because its request failed."""
    paras = [
        c.by_id[a.paragraph_id]
        for a in left.ask
        if a.paragraph_id in c.by_id and any(why.startswith(READ_ONCE) for _, why in a.items)
    ]
    if not paras:
        return ""
    names = [value(label(p)) for p in paras]
    which = f"paragraph {names[0]}" if len(names) == 1 else f"paragraphs {k.listed(names)}"
    return k.note(
        f"<p><b>Read only once: {which}.</b> {_on_pages(paras)} The reading that checks the claims "
        f"gave no usable answer, so check {'its' if len(paras) == 1 else 'their'} claims with "
        "care.</p>",
        "you",
    )


def _unread_note(page: Page, s: Setup, unread: list[WholeParagraph], left: LeftOut) -> str:
    """A proposal that stopped early, a document added since, or a request that failed: what was
    never read."""
    if not unread:
        return ""
    main, _ = _counted(unread)
    names = [value(label(p)) for p in main]
    one = len(names) == 1
    listed = f": {k.listed(names)}" if len(names) <= SHOWN_NUMBERS else ""
    which = f"paragraph {names[0]}" if one else f"{len(names):,} paragraphs{listed}"
    it, has = ("it", "it has") if one else ("them", "they have")
    failed = {u.paragraph_id for u in left.unread if u.failed}
    lost = [p for p in unread if p.first.id in failed]
    if len(lost) == len(unread):
        why = f"No usable answer came for {it}. {_on_pages(unread)}"
        why += f" So {has} no proposed claim."
    else:
        why = f"The last proposal did not reach {it}, so {has} no proposed claim."
        if lost:
            why += f" For {len(lost):,} of them no usable answer came. {_on_pages(lost)}"
    return k.note(
        f"<p><b>Not read yet: {which}.</b> {why}</p>"
        f"<div class='k-acts'>{_propose(page, s, f'Propose claims from {it}')}</div>",
        "you",
    )


# ---------------------------------------------------------------- what the proposal left out


def _why_left(why: str, n: int) -> str:
    if why == WHOLE:
        return f"{why}, so every claim proposed from this paragraph is left out"
    return f"{n} left out because {why}"


def _left_fold(c: Claims, left: LeftOut) -> str:
    """What the claim proposal left out (core/claims/left_out.py): the paragraphs where a proposal
    was dropped, the paragraphs never read, each half sentence the AI was not sent, the words of a
    claim that stand for something said earlier, each sentence no proposed claim came from, and
    each sentence whose claims leave part of it out. The dropped proposals' own words are not shown:
    they failed their check against the document. A paragraph with no claim at all stands whole in
    the list of those (_none_fold), so its sentences are not listed a second time."""
    bare = {p.first.id for p in c.paras if p.first.id not in c.of}
    unclaimed = [u for u in left.unclaimed if u.paragraph_id not in bare]
    apart = [a for a in left.apart if a.paragraph_id not in bare]
    if replace(left, unclaimed=tuple(unclaimed), apart=tuple(apart)) == LeftOut():
        return ""

    def place(paragraph_id: str) -> str:
        p = c.by_id.get(paragraph_id)
        if p is None:
            return "Paragraph not found"
        where = _place(c, p)
        return f"<a href='{e(address(p))}'>{where}</a>" if p.first.id in c.of else where

    n_drop = sum(why != WHOLE for d in left.dropped for why in d.why)
    n_whole = sum(WHOLE in d.why for d in left.dropped)
    n_said = sum(len(u.sentences) for u in unclaimed)
    n_part = sum(len(p.sentences) for p in left.partly)
    n_half = sum(len(w.sentences) for w in left.withheld)
    n_ask = sum(len(a.items) for a in left.ask)
    n_apart = sum(len(a.items) for a in apart)
    counts = [
        *([f"{k.count(n_ask, 'place')} to read yourself"] if n_ask else []),
        *([f"{k.count(n_apart, 'line')} set apart"] if n_apart else []),
        *([f"{k.count(n_drop, 'proposed claim')} left out"] if n_drop else []),
        *([f"{k.count(n_whole, 'paragraph')} with no usable answer"] if n_whole else []),
        *([f"{k.count(len(left.unread), 'paragraph')} not read"] if left.unread else []),
        *([f"{k.count(n_half, 'half sentence')} not sent to the AI"] if n_half else []),
        *([f"{k.count(len(left.back), 'paragraph')} pointing back"] if left.back else []),
        *([f"{k.count(n_said, 'sentence')} with no proposed claim"] if n_said else []),
        *([f"{k.count(n_part, 'sentence')} claimed in part"] if n_part else []),
    ]
    out = ""
    for items, heading, intro in (
        (
            left.ask,
            "Places to read yourself",
            "The document leaves something open here, a claim was held back, or no claim gives "
            "these words. Read them in the document, and add or reword a claim if one is needed.",
        ),
        (
            apart,
            "Set apart",
            "The AI found nothing about phone evidence in these words, so no claim gives them.",
        ),
    ):
        if items:
            out += (
                f"<h3>{heading}</h3><p class='muted'>{intro}</p><ul class='su-left'>"
                + "".join(
                    f"<li>{place(a.paragraph_id)}"
                    + "".join(
                        f"<blockquote>{q(words)}</blockquote>"
                        f"<p class='unsaid'>{q(why[:1].upper() + why[1:])}</p>"
                        for words, why in a.items
                    )
                    + "</li>"
                    for a in items
                )
                + "</ul>"
            )
    if left.dropped:
        out += (
            "<h3>Proposed claims left out</h3><p class='muted'>Each failed a check against the "
            "document. Read the paragraph, and add the claim yourself if there is one.</p>"
            "<ul class='su-left'>"
            + "".join(
                f"<li>{place(d.paragraph_id)}: "
                + e("; ".join(_why_left(why, n) for why, n in Counter(d.why).items()))
                + ".</li>"
                for d in left.dropped
            )
            + "</ul>"
        )
    if left.unread:
        out += (
            "<h3>Paragraphs not read</h3><ul class='su-left'>"
            + "".join(
                f"<li>{place(u.paragraph_id)}: "
                + (
                    "it already had a claim, so none was proposed."
                    if u.has_claim and not u.failed
                    else "no usable answer came for it. Propose claims again to read it."
                    if u.failed
                    else "the proposal did not reach it. Propose claims again to read it."
                )
                + "</li>"
                for u in left.unread
            )
            + "</ul>"
        )
    if left.withheld:
        out += (
            "<h3>Half sentences not sent to the AI</h3><p class='muted'>Each one starts or ends in "
            "its paragraph as if words are missing. The page's layout or a page break can do that, "
            "or the document leaves out a full stop. Half a sentence can say what the whole one "
            "does not, so the AI was not given it. Read the whole sentence in the document, and "
            "add the claim yourself if there is one.</p><ul class='su-left'>"
            + "".join(
                f"<li>{place(w.paragraph_id)}"
                + "".join(f"<blockquote>{q(half)}</blockquote>" for half in w.sentences)
                + "</li>"
                for w in left.withheld
            )
            + "</ul>"
        )
    if left.back:
        out += (
            "<h3>Claims that point back without a name</h3><p class='muted'>A proposed claim uses "
            "these words, and the number, day or message they stand for is not in it. The document "
            "may give it earlier. Look there, and add it to the claim.</p><ul class='su-left'>"
            + "".join(
                f"<li>{place(b.paragraph_id)}: "
                + ", ".join(f"\u201c{q(w)}\u201d" for w in b.words)
                + "</li>"
                for b in left.back
            )
            + "</ul>"
        )
    if unclaimed:
        out += (
            "<h3>Sentences with no proposed claim</h3><p class='muted'>Many of these make no "
            "claim about the phones. If one does, add it yourself.</p><ul class='su-left'>"
            + "".join(
                f"<li>{place(u.paragraph_id)}"
                + "".join(f"<blockquote>{q(said)}</blockquote>" for said in u.sentences)
                + "</li>"
                for u in unclaimed
            )
            + "</ul>"
        )
    if left.partly:
        out += (
            "<h3>Sentences claimed in part</h3><p class='muted'>These gave a proposed claim, but "
            "no claim from them says the words below each one. The comparison is of words, so a "
            "claim that says them wrongly is not listed.</p><ul class='su-left'>"
            + "".join(
                f"<li>{place(p.paragraph_id)}"
                + "".join(
                    f"<blockquote>{q(said)}</blockquote><p class='unsaid'>Not in a proposed "
                    "claim: " + "; ".join(f"\u201c{q(part)}\u201d" for part in parts) + "</p>"
                    for said, parts in p.sentences
                )
                + "</li>"
                for p in left.partly
            )
            + "</ul>"
        )
    return k.fold(f"Not covered: {e(', '.join(counts))}", out, id="left-out")


# ---------------------------------------------------------------- every claim in one list


_LISTED = link("/setup", open=OPEN[S.CLAIMS], claims="1")


def _rows(page: Page, s: Setup, c: Claims) -> str:
    """Each claim on a line: where it stands in the audit's order, or how to put it back."""

    def row(id: str, i: int | None) -> str:
        claim, name = c.each[id], typed(c.name(id))
        hidden = f"<input type='hidden' name='claim' value='{e(id)}'>"
        if s.locked:
            do = ""
        elif i is None:
            do = page.form(
                "/claim/edit",
                f"{hidden}<input type='hidden' name='status' value='accepted'>"
                f"<button type='submit'>Put back<span class='vh'> {name}</span></button>",
                "mv",
                _LISTED,
                f"row-{id}",
            )
        else:
            up, down = " disabled" * (i == 0), " disabled" * (i == len(s.order) - 1)
            do = page.form(
                "/claims/move",
                f"{hidden}<button type='submit' name='delta' value='-1'{up}>{icon('arrow-up')}"
                f"<span class='vh'>Move {name} up</span></button><button type='submit' "
                f"name='delta' value='1'{down}>{icon('arrow-down')}<span class='vh'>Move {name} "
                "down</span></button>",
                "mv",
                _LISTED,
                f"row-{id}",
            )
        p = c.by_id.get(claim.paragraph_id)
        named = f"<a href='{e(address(p))}'>{name}</a>" if p is not None else name
        return (
            f"<li id='row-{e(id)}'{' class=su-out' if i is None else ''}><b>{named}</b>"
            f"<span class='su-flow'>{q(claim.text)}</span><small>{e(claim.status.value)}</small>"
            f"{do}</li>"
        )

    rows = [row(id, i) for i, id in enumerate(s.order)] + [row(id, None) for id in c.removed]
    return f"<ol class='su-all'>{''.join(rows)}</ol>"


def _list(page: Page, s: Setup, c: Claims) -> str:
    """Every claim: the order the audit runs them in, those removed, and one button for all that
    are still proposed. One claim has no order, and claims all removed stand on the page itself."""
    n = len(c.each)
    if n == 1 or len(c.removed) == n:
        return ""
    wait = bool(c.waiting) and not s.locked
    title = f"All {n:,} claims in one list" + ("" if s.locked else ": change the order")
    if wait and not _shut(s, "propose"):
        title += ", or accept every one"
    who = _who(c, c.each)
    if all(x.model_run_id is not None for x in c.each.values()):
        who = who.replace(f"proposed {n:,} claims", f"proposed all {n:,}")
    return k.fold(
        title,
        f"<p class='muted'>{who}. The audit runs them in this order. "
        + ("" if s.locked else "A removed claim is listed here too, to put back.")
        + f"</p>{_rows(page, s, c)}"
        + (_accept_all(page, s, c) if wait else ""),
        open=s.listed,
        id="claims-table",
    )


def beside(conn: sqlite3.Connection, claim: str) -> str:
    """The claim beside its paragraph, where the step says what to check in it; "" for one whose
    paragraph is not in the case."""
    c = read(conn)
    p = c.by_id.get(c.each[claim].paragraph_id) if claim in c.each else None
    return f"{address(p)}#claim-{claim}" if p is not None else ""


def _accept_all(page: Page, s: Setup, c: Claims) -> str:
    """Accept every proposed claim with nothing to check in it, and say how many wait."""
    if _shut(s, "propose"):
        return f"<p class='su-wait'>You can accept them all at once when {e(s.wait)}.</p>"
    waiting = [i for i in s.order if i in c.waiting]
    held = [i for i in waiting if i in c.held]
    notes = []
    if n := len(held):
        one = n == 1
        notes.append(
            f"{n:,} wait{'s' if one else ''} for you one by one, beside "
            f"{'its paragraph' if one else 'their paragraphs'}: Mabillon found something to check "
            f"in {'it' if one else 'each'}."
        )
    n = len(waiting) - len(held)
    if not n:
        return f"<p class='su-wait'>{' '.join(notes)}</p>"
    notes.insert(0, "Read them first. Each acceptance is logged under your name.")
    press = (
        f"<button type='submit'>Accept {f'all {n:,}' if n > 1 else 'the 1'} proposed "
        f"claim{'s' if n > 1 else ''} as written</button>"
    )
    return page.form(
        "/claims/accept_all",
        f"<input type='hidden' name='claims' value='{e(','.join(waiting))}'>{press}"
        f"<span class='muted'>{' '.join(notes)}</span>",
        "k-acts su-every",
        _LISTED,
        "claims-table",
    )


# ---------------------------------------------------------------- events the document defines


def _day(d: date) -> str:
    return f"{MONTHS[d.month - 1]} {d.day}, {d.year}"


def events(page: Page, s: Setup, c: Claims) -> str:
    """The events the document defines and claims are dated by ("the SEARCH"), as the expert
    entered them, with a form to add one (core/review/actions.add_event)."""
    stored = case_events.stored(c.conn)
    back = at(S.CLAIMS)

    def row(ev: case_events.CaseEvent) -> str:
        p = c.by_id.get(ev.paragraph_id)
        where = _place(c, p) if p is not None else "Paragraph not found"
        days = _day(ev.first_day) + ("" if ev.one_day else f" to {_day(ev.last_day)}")
        gone = (
            ""
            if s.locked
            else page.form(
                "/event/remove",
                f"<input type='hidden' name='name' value='{e(ev.name)}'><button type='submit'>"
                "Remove</button>",
                "mv",
                back,
                "events",
            )
        )
        return (
            f"<li><b>{q(ev.name)}</b><span class='su-flow'>{q(ev.defined_as)}<small>{days}. "
            f"{where}</small></span>{gone}</li>"
        )

    kept = s.draft if s.draft.get("form") == "/event/add" else {}
    options = "".join(
        f"<option value='{e(p.first.id)}'"
        f"{' selected' if kept.get('paragraph') == p.first.id else ''}>{_option(c, p)}</option>"
        for p in c.paras
    )

    def text(id: str, name: str, field: str, more: str) -> str:
        return k.field(
            id,
            name,
            f"<input id='{id}' name='{field}' value='{e(kept.get(field, ''))}' {more}>",
        )

    form = (
        _LOCKED
        if s.locked
        else page.form(
            "/event/add",
            "<div class='su-ev'>"
            + text("ev", "Event, as the document writes it", "name",
                   "type='text' maxlength='120' placeholder='SEARCH' required autocomplete='off'")
            + text("d1", "First day", "first_day", "type='date' required")
            + text("d2", "Last day", "last_day", "type='date'")
            + k.field("pa", "Paragraph", _select("paragraph", options, " id='pa'"))
            + k.field(
                "df",
                "Words that define it, as the paragraph writes them",
                "<textarea id='df' name='defined_as' maxlength='2000' rows='2' required>"
                f"{e(kept.get('defined_as', ''))}</textarea>",
                error=e(kept.get("why", "")),
            ).replace("k-field", "k-field wide", 1)
            + "</div><button type='submit'>Add event</button>",
            "",
            back,
            "events",
        )
    )  # fmt: skip
    title = (
        "Events the document defines"
        if stored
        else "Does the document date claims by an event it defines, like the SEARCH?"
    )
    rows = "".join(map(row, stored))
    return k.fold(
        title,
        "<p>When the document defines an event and dates later claims by it (\u201ctwo days "
        "before the SEARCH\u201d), enter the event, its day and the words that define it. The "
        "audit reads only a whole day tied to a one-day event: the day of, the day before or "
        "after, or a number of days before or after. Every report lists the events you entered."
        "</p>" + (f"<ul class='su-all su-events'>{rows}</ul>" if rows else "") + form,
        count=len(stored) or None,
        open=bool(kept),
        id="events",
    )


def _option(c: Claims, p: WholeParagraph) -> str:
    """A paragraph in the list to choose from; an option holds words only."""
    where = f"page {p.first.page}, paragraph {label(p)}"
    if len(c.titles) > 1:
        docs = list(dict.fromkeys(x.first.govdoc_id for x in c.paras))
        where = f"document {docs.index(p.first.govdoc_id) + 1}, {where}"
    return e(where)

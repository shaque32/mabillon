"""The messages around a quote, and any one message in its conversation (/selection/context).
Opened from a paragraph of the government's document, the page is about that paragraph's quotes;
from any other page, about the message the link names.

A plain page, like Quoted messages (ui/selection_pages.py) and one line of an exhibit
(ui/restore_pages.py): one sentence with the finding, the conversation, and at the end what is
kept for the record. ui/talk.py draws the conversation, ui/quotes.py words what was found and
ui/around.py says what else is near.

Pure functions of the case database, like ui/pages.py. Nothing here writes to the case, no model
is involved, and nothing changes a verdict.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from urllib.parse import parse_qsl, urlsplit

from core.contracts import MatchMethod, Stance
from core.report.fmt import e, q, value
from core.report.restore import NO_RELATED
from core.report.selection import anchor
from core.restore.store import load_excerpt, load_exhibit, load_match, searched_sources
from core.review.status import ClaimState, claim_states
from core.selection.audit import Mark, Passage, SelectionAudit, Unit, gap_text, selection_audit
from core.selection.picks import Lookup
from core.timeline.settings import Settings
from ui import parts as k
from ui import quotes
from ui.around import (
    Gap,
    Kin,
    call_log,
    elsewhere,
    gaps,
    kin,
    kin_body,
    kin_title,
    marked,
    nearby,
    numbered,
    para,
    paragraph,
    paragraph_link,
    pauses,
    quiet,
    related,
)
from ui.pages import Page, link
from ui.talk import (
    Files,
    Msg,
    Shown,
    Spans,
    Talk,
    View,
    account,
    around,
    browser_title,
    card,
    drawn,
    joined,
    number,
    observed,
    short,
    stored,
    untimed,
    upper,
    when,
)

OCR = (
    "This page of the document is a scan read by a program (OCR), so its quoted words may differ "
    "from the printed ones."
)


def context_page(
    conn: sqlite3.Connection,
    page: Page,
    record_id: str,
    came_from: str = "",
    settings: Settings | None = None,
    opened: str = "",
) -> str | None:
    """One message in its conversation. Opened from a quote of the document (came_from: its
    paragraph's anchor), the page is about that paragraph's quotes; from anywhere else, about the
    message. settings: the case's timeline settings, for the gaps the Gaps page lists. opened: the
    page the link was on (way_back)."""
    files = Files(conn)
    try:
        talk = files.talk(record_id)
    except LookupError:
        return None
    audit = selection_audit(conn)
    unit = _unit_of(audit, record_id, came_from)
    settings = settings or Settings()
    if unit is not None:
        page.path = "/selection/context"
        return _paragraph_page(files, page, audit, unit, record_id, settings)
    way = (
        way_back(conn, audit, record_id, opened)
        or _first_mark(audit.marks().get(record_id, []))
        or HOME
    )
    page.path = way.tab
    return _message_page(files, page, audit, talk, record_id, settings, way)


def _unit_of(audit: SelectionAudit, record_id: str, came_from: str) -> Unit | None:
    """The paragraph a message was opened from (`from`, its anchor), when a quote of it is, or
    may be, in that message."""
    return next(
        (
            u
            for u in audit.of("document")
            if anchor(u.id) == came_from and any(record_id in lk.hits for lk in u.lookups)
        ),
        None,
    )


# ---------------------------------------------------------------- the way back


@dataclass(frozen=True)
class Way:
    """The way back from a message: the page it was opened from, by an address made here, never
    the one the browser sent."""

    href: str
    words: str  # HTML
    tab: str  # the page of the bar it is under


HOME = Way("/selection", "Quoted messages", "/selection")
_FIXED = {
    "/selection": HOME,
    "/gaps": Way("/gaps", "Gaps in the records", "/gaps"),
    "/timeline": Way("/timeline", "Timeline", "/timeline"),
    "/exhibits": Way("/exhibits", "Exhibits", "/exhibits"),
    "/request-letter": Way("/request-letter", "Request letter", "/request-letter"),
}


def way_back(
    conn: sqlite3.Connection, audit: SelectionAudit, record_id: str, opened: str
) -> Way | None:
    """opened: the address of the page the link was on, as the browser sent it; "" when it sent
    none. Every id in it is looked up; one the case does not hold leads nowhere."""
    parts = urlsplit(opened)
    given = dict(parse_qsl(parts.query))
    path, rid = parts.path, given.get("id", "")
    if path in ("/claim", "/evidence"):
        for st in claim_states(conn):
            item = next((i for i in st.evidence if i.id == rid), None)
            # a link to a record is logged as that record shown (ui/app.py): only this one is
            if item and item.record_id == record_id:
                return Way(link("/evidence", id=rid), f"A record of {e(st.name)}", "/claims")
            if item or st.claim.id == rid:
                return Way(link("/claim", id=st.claim.id), f"Claim {e(st.name)}", "/claims")
        return None
    if path == "/exhibit" and (ex := load_exhibit(conn, rid)):
        return Way(link("/exhibit", id=ex.id), q(ex.label), "/exhibits")
    if path == "/exhibit/match" and (m := load_match(conn, rid)):
        x = load_excerpt(conn, m.excerpt_id)
        ex = load_exhibit(conn, x.exhibit_id) if x else None
        if x and ex:
            words = f"“{short(x.text, 40)}” in {q(ex.label)}"
            return Way(link("/exhibit/match", id=m.id), words, "/exhibits")
    if path == "/selection/context":
        row = conn.execute("SELECT body FROM messages WHERE id = ?", (rid,)).fetchone()
        unit = _unit_of(audit, rid, given.get("from", "")) if row else None
        if unit:
            return Way(paragraph_link(unit, rid), upper(paragraph(unit)), "/selection")
        words = f"“{short(row[0], 40)}”" if row and row[0].strip() else "A message with no text"
        return Way(link("/selection/context", id=rid), words, "/selection") if row else None
    return _FIXED.get(path)


def _first_mark(marks: Sequence[Mark]) -> Way | None:
    """Where to go back to when the browser does not say: the paragraph that quotes the message,
    else the exhibit that prints it, else one that may."""
    order = {"document": 0, "exhibit": 1, "tags": 2}
    first = min(marks, key=lambda m: (not m.placed, order[m.unit.kind]), default=None)
    if first is None or first.unit.kind == "tags":
        return None
    u = first.unit
    if u.kind == "exhibit":
        return Way(link("/exhibit", id=u.id), q(u.label), "/exhibits")
    return Way(_row(u), "Quoted messages", "/selection")


def _row(u: Unit) -> str:
    """A paragraph's row in the list on Quoted messages, which has one for each paragraph with a
    quote placed on a message; the page itself for any other."""
    return f"/selection#{anchor(u.id)}" if u.passages else "/selection"


# ---------------------------------------------------------------- the quotes of one paragraph


@dataclass(frozen=True)
class _Paragraph:
    """A paragraph and what its page draws: the exchanges its quotes are in, or one message a
    quote that is not placed may be from."""

    files: Files
    audit: SelectionAudit
    unit: Unit
    record_id: str  # the message the page was opened at
    maybe: Lookup | None  # a quote that is not placed, which that message may be
    passages: list[Passage]
    views: list[View]

    @property
    def alone(self) -> bool:
        """The page is about one message that may be the one quoted."""
        return self.maybe is not None and not self.passages

    @property
    def placed(self) -> list[Lookup]:
        return [lk for lk in self.unit.lookups if lk.places]


def _read(files: Files, audit: SelectionAudit, u: Unit, record_id: str) -> _Paragraph:
    passages = quotes.shown(u.passages)
    maybe = next((lk for lk in u.lookups if not lk.places and record_id in lk.hits), None)
    if maybe and not any(record_id in p.exchange_ids for p in passages):
        talk = files.talk(record_id)
        view = around(talk, [talk.pos[record_id]])
        return _Paragraph(files, audit, u, record_id, maybe, [], [view])
    return _Paragraph(files, audit, u, record_id, maybe, passages, quotes.views(files, passages))


def _paragraph_page(
    files: Files, page: Page, audit: SelectionAudit, u: Unit, record_id: str, settings: Settings
) -> str:
    r = _read(files, audit, u, record_id)
    msgs = drawn(r.views)
    text = re.sub(rf"^\W*{re.escape(numbered(u))}\W*\s", "", " ".join((u.text or "").split()))
    rows = [
        (f"“{short(lk.text)}”", quotes.check(files, u, lk))
        for lk in u.lookups
        if quotes.state(lk) not in ("placed", "aside") and not (r.alone and lk is r.maybe)
    ]
    ids = list(dict.fromkeys(i for p in r.passages for i in p.exchange_ids)) or [record_id]
    body = (
        f"<div class='pl pg-context'><p class='pl-back'><a href='{e(_row(u))}'>Quoted messages</a>"
        f"</p><h1>{upper(paragraph(u))}</h1><blockquote class='pl-doc'>{q(text)}</blockquote>"
        + k.plain(_paragraph_says(r), OCR if u.ocr else "")
        + quotes.look(rows, "quote", ("It quotes", "What to check"))
        + (f"<p class='pl-note'>{quotes.NEVER}</p>" if quotes.missing(u) else "")
        + card(r.views, _paragraph_notes(r, msgs))
        + k.closing(
            _which_one(r),
            _claims_about(files, ids, u),
            _to_next(audit, u),
            k.ending("For the record", _paragraph_record(r, msgs, settings)),
        )
        + "</div>"
    )
    title = f"Paragraph {numbered(u)}: messages around its quotes"
    return page.wrap(browser_title(title, "Messages around a quote"), body)


def _paragraph_says(r: _Paragraph) -> str:
    """The finding, as HTML: what was sent around the quotes and is not quoted."""
    if r.alone and r.maybe:
        return _may_quote(r.files, r.maybe, r.record_id)
    left = quotes.count_left(r.audit, [r.unit])
    said = quotes.left_out(r.files, r.passages, left, quotes.PARAGRAPH)
    part = sum(p.partial for p in quotes.once(r.passages))
    if part and len(r.placed) == 1:
        return f"{said} The quote itself is only part of a message."
    if part == 1:
        return f"{said} One of the quotes is only part of a message."
    if part:
        return f"{said} {upper(number(part))} of the quotes are only part of messages."
    return said


def _may_quote(files: Files, lk: Lookup, record_id: str) -> str:
    """The finding for a quote that is not placed, opened at one message it may be."""
    n, state, words = len(lk.hits), quotes.state(lk), quotes.cited(lk.text)
    not_looked_up = f"{words} was not looked up: {quotes.why(lk)}."
    if n == 1:
        if state == "aside":
            return f"{not_looked_up} This message is just that, so it may be the one quoted."
        if state == "part":
            return (
                f"This message holds only the words after a colon or dash of {words}"
                f"{quotes.cut_short(lk)}, so it may be the one quoted."
            )
        (m,) = files.messages([record_id])
        apart, _ = quotes.apart(lk, m.line.body, "document")
        return f"{words} may be quoted from this message. {apart}"
    this = f"This is one of them. See the other{'' if n == 2 else 's'}, then judge."
    if state == "aside":
        return f"{not_looked_up} {n:,} messages are just that. {this}"
    if state == "part" and (lk.loose or lk.near):
        return f"{words} is not found as printed. {quotes.to_check(files, lk, 'document')} {this}"
    held = "is" if state != "part" else "is only in part, the words after a colon or dash,"
    others = quotes.cut_short(lk) if state == "part" else quotes.otherwise(lk)
    return (
        f"{words} {held} in {n:,} messages{others}, so Mabillon cannot tell which "
        f"one the document quotes. {this}"
    )


def _which_one(r: _Paragraph) -> str:
    """The messages that all hold the same words, for a quote that may be any of them."""
    if not r.alone or r.maybe is None or (n := len(r.maybe.hits)) < 2:
        return ""
    title = "Both messages with these words" if n == 2 else f"All {n:,} messages with these words"
    rows = quotes.each(r.files, r.maybe.hits, lambda rid: paragraph_link(r.unit, rid), r.record_id)
    return k.ending(title, rows)


def _paragraph_notes(r: _Paragraph, msgs: Sequence[Msg]) -> Shown:
    """The words the paragraph quotes, marked, and a note on what it does not: a message left
    out, one another paragraph of the document quotes, and one it may quote."""
    left = {i for p in r.passages for i in p.left_out_ids}
    around_ = {i for p in r.passages for i in p.exchange_ids}
    marks = r.audit.marks()
    notes: dict[str, str] = {}
    spans: dict[str, Spans] = {}
    for m in msgs:
        mine = [mk for mk in marks.get(m.id, []) if mk.unit.id == r.unit.id]
        found = [
            p.spans for mk in mine if mk.lookup for p in mk.lookup.places if p.record_id == m.id
        ]
        if found:
            spans[m.id] = joined(s for each in found for s in each)
        elif mine:
            notes[m.id] = "May be quoted"
            if r.maybe:
                spans[m.id] = quotes.apart(r.maybe, m.line.body, "document")[1]
        elif m.id in left:
            notes[m.id] = "<b>Not quoted</b>"
        elif m.id in around_:
            notes[m.id] = _by_another(r.unit, m.id, marks.get(m.id, []))
    return Shown({i: said for i, said in notes.items() if said}, spans)


def _by_another(u: Unit, record_id: str, marks: Sequence[Mark]) -> str:
    """The other paragraph of the same document that quotes a message, or may; "" for none."""
    same = (m for m in marks if m.unit.kind == "document" and m.unit.doc == u.doc)
    other = next(same, None)
    if other is None:
        return ""
    if not other.placed:
        return "May be quoted"
    href = e(paragraph_link(other.unit, record_id))
    return f"<a href='{href}'>In paragraph {value(numbered(other.unit))}</a>"


def _claims_about(files: Files, ids: Sequence[str], u: Unit | None = None) -> str:
    """The claims these messages bear on: those taken from the paragraph (u), then any other
    whose evidence they are. The labels are the AI's or a person's; a claim's own page shows
    them."""
    states = claim_states(files.conn)
    own = {pid for pid in ((u.ids or (u.id,)) if u else ())}
    wanted = set(ids)

    def uses(st: ClaimState) -> bool:
        return any(i.record_id in wanted and i.stance != Stance.IRRELEVANT for i in st.evidence)

    first = [st for st in states if st.claim.paragraph_id in own]
    each = first + [st for st in states if st not in first and uses(st)]
    if not each:
        return ""
    names = ", ".join(
        f"<a href='{e(link('/claim', id=st.claim.id))}'>{e(st.name)}</a>" for st in each
    )
    if u is None:
        said = "Claim that uses this message" if len(each) == 1 else "Claims that use this message"
    else:
        said = f"Claims about {'this message' if len(ids) == 1 else 'these messages'}"
    return f"<p><span>{said}: {names}</span></p>"


def _to_next(audit: SelectionAudit, u: Unit) -> str:
    """The way to the next paragraph with a quote placed on a message, in the order of the list."""
    every = quotes.quoting(audit)
    here = next((i for i, x in enumerate(every) if x.id == u.id), len(every))
    if here + 1 >= len(every):
        return ""
    then = every[here + 1]
    first = next(lk.places[0].record_id for lk in then.lookups if lk.places)
    href = e(paragraph_link(then, first))
    return f"<p><span>Next: <a href='{href}'>{paragraph(then)}</a></span></p>"


_LIKE = {
    MatchMethod.EXACT: "character for character",
    MatchMethod.TOLERANT: "apart from letter case, spacing, or the style of quote marks and dashes",
    MatchMethod.TRANSLITERATION: "in the other alphabet, Cyrillic or Latin",
}


def _matched(r: _Paragraph) -> str:
    """How the paragraph's quotes were found, and which were not looked for."""
    by_code = "found by code, no AI (derived)"
    said = []
    if r.alone and r.maybe:
        these = "The message was" if len(r.maybe.hits) == 1 else "The messages were"
        said.append(f"{these} {by_code}.")
    elif r.placed:
        like = [_LIKE[lk.places[0].method or MatchMethod.EXACT] for lk in r.placed]
        one = len(like) == 1
        who = f"{'The' if one else 'Each'} quote matches one message"
        if len(set(like)) == 1:
            said.append(f"{who}, {like[0]}, {by_code}.")
        else:
            each = (
                f"{quotes.cited(lk.text)} {how}" for lk, how in zip(r.placed, like, strict=True)
            )
            said.append(f"{who}, {by_code}: {'; '.join(each)}.")
        if any(len(lk.places) > 1 for lk in r.placed):
            said.append(
                "A message in two files is read as one when its words are the same and its times "
                "are at most 2 minutes apart, unless the app or the people differ."
            )
    for lk in r.unit.lookups:
        if quotes.state(lk) == "aside" and not (r.alone and lk is r.maybe):
            said.append(f"{quotes.cited(lk.text)} was not looked up: {quotes.why(lk)}.")
    return " ".join(said)


def _paragraph_record(r: _Paragraph, msgs: Sequence[Msg], settings: Settings) -> str:
    files, u, marks = r.files, r.unit, r.audit.marks()
    out = []
    for p in r.passages:
        talk = files.talk(p.picked_ids[0])
        a, b = (talk.pos[p.exchange_ids[i]] for i in (0, -1))
        out += [
            para(marked(files, p.exchange_ids, marks, p.picked_ids, u.id)),
            para(pauses(talk, a, b), quiet(talk, a, b, settings)),
            nearby(files, p),
        ]
    if r.alone:
        talk = r.views[0].talk
        a, b = talk.together(talk.pos[r.record_id])
        out += [
            para(marked(files, [r.record_id], marks, but=u.id)),
            para(pauses(talk, a, b), quiet(talk, a, b, settings)),
        ]
    for v in r.views:
        times = [t for a, b in v.runs for t in (v.talk.times[a], v.talk.times[b]) if t]
        out.append(related(v.talk, *((times[0], times[-1]) if times else (None, None))))
    out.append(quotes.copies(files, u, marks))
    if quotes.missing(u):
        sources = searched_sources(files.conn)
        out += [
            para(quotes.searched(sources)),
            quotes.coverage(files, sources, {m.line.source_id for m in msgs}),
        ]
    title = u.title or next((t for d, t in r.audit.docs if d == u.doc), "")
    pages = f"page {u.page}" if u.last_page is None else f"pages {u.page} and {u.last_page}"
    out.append(para(f"The paragraph is on {pages} of {q(title)}." if title else ""))
    calls = [c for v in r.views for c in v.calls]
    return (
        para(_matched(r))
        + "".join(out)
        + observed(files, msgs)
        + stored(files, msgs, calls, named=len(r.views) > 1)
    )


# ---------------------------------------------------------------- one message


@dataclass(frozen=True)
class Beside:
    """The gaps the Gaps page lists that end at a message, and that start at it."""

    before: Gap | None
    after: Gap | None

    @property
    def span(self) -> tuple[datetime, datetime] | None:
        """From the start of the first gap to the end of the last."""
        both = [g for g in (self.before, self.after) if g]
        return (both[0].start, both[-1].end) if both else None


def _gaps_beside(talk: Talk, i: int, s: Settings) -> Beside:
    at = talk.times[i]
    if at is None:
        return Beside(None, None)
    prev = talk.times[i - 1] if i else None
    later = talk.times[i + 1] if i + 1 < len(talk.times) else None
    return Beside(
        next((g for g in gaps(talk, prev, at, s) if g.end == at), None),
        next((g for g in gaps(talk, at, later, s) if g.start == at), None),
    )


def _borders(talk: Talk, beside: Beside) -> str:
    """ "The last WhatsApp message before a gap of 4 days 10 h.", as HTML; "" beside no gap."""

    def what(g: Gap) -> str:
        return {
            "phone": "message or call on this phone",
            "app": f"{q(talk.info.app)} message",
            "thread": "message in this conversation",
        }[g.scope]

    def long(g: Gap) -> str:
        return re.sub(r"(\d) ", r"\1&nbsp;", g.length)

    a, b = beside.before, beside.after
    if a and b and a.scope == b.scope:
        return f"The only {what(a)} between a gap of {long(a)} and one of {long(b)}."
    first = f"The first {what(a)} after a gap of {long(a)}." if a else ""
    last = f"The last {what(b)} before a gap of {long(b)}." if b else ""
    return " ".join(filter(None, (first, last)))


def _sent(files: Files, m: Msg) -> str:
    """Who sent a message and when, in sentences."""
    who, at = account(m.line, m.app), when(files, m)
    known = m.line.direction in ("incoming", "outgoing")
    if m.sent:
        said = f"Sent from this phone{at}."
    elif who:
        said = f"Sent by {who}{at}."
    else:
        said = f"Received{at}." if known else f"Recorded{at}."
        said += " Who sent it is not known."
    if not known:
        said += " Which way it went is not known."
    return f"{said} {untimed(m)}".rstrip()


def _message_page(
    files: Files,
    page: Page,
    audit: SelectionAudit,
    talk: Talk,
    record_id: str,
    settings: Settings,
    way: Way,
) -> str:
    i, marks = talk.pos[record_id], audit.marks()
    (msg,) = files.messages([record_id])
    beside = _gaps_beside(talk, i, settings)
    # across a gap, the message on its other side is part of what the page is about
    about = [i]
    if beside.before and talk.pause(i - 1) is not None:
        about = [i - 1, i]
    if beside.after and talk.pause(i) is not None:
        about.append(i + 1)
    view = around(talk, about)
    msgs = drawn([view])
    notes = {talk.ids[y]: f"{gap_text(talk.pause(x) or 0)} later" for x, y in pairwise(about)}
    if beside.span:
        ends = beside.span
        during = "at the time" if beside.before and beside.after else "during the gap"
    else:
        times = [t for a, b in view.runs for t in (talk.times[a], talk.times[b]) if t]
        ends = (times[0], times[-1]) if times else (None, None)
        during = "from the same days"
    each = kin(talk, *ends)
    words = " ".join(msg.line.body.split())
    heading = f"“{short(words)}”" if words else "A file with no text" if msg.files else "No text"
    say = (_borders(talk, beside), _sent(files, msg), marked(files, [record_id], marks))
    body = (
        f"<div class='pl pg-context'><p class='pl-back'><a href='{e(way.href)}'>{way.words}</a>"
        f"</p><h1>{heading}</h1>"
        + k.plain(" ".join(filter(None, say)))
        + card([view], Shown(notes, {}, record_id))
        + k.closing(
            k.ending(kin_title(talk, each), kin_body(talk, each, during)) if each else "",
            _claims_about(files, [record_id]),
            k.ending(
                "For the record",
                _message_record(files, audit, talk, i, marks.get(record_id, []), each, settings)
                + observed(files, msgs)
                + stored(files, [*msgs, *_of_kin(files, each)], view.calls, named=bool(each)),
            ),
        )
        + "</div>"
    )
    return page.wrap(_message_title(words, beside), body)


def _message_title(words: str, beside: Beside) -> str:
    """The name of the browser's tab."""
    if beside.after or beside.before:
        return f"The {'last message before' if beside.after else 'first message after'} a gap"
    alone = "One message in its conversation"
    return browser_title(f"{words}, in its conversation", alone) if words else alone


def _of_kin(files: Files, each: Sequence[Kin]) -> list[Msg]:
    """The messages the page draws from the same people's other conversations."""
    return files.messages([ln.record_id for r in each if not r.copy for ln in r.related.lines])


def _message_record(
    files: Files,
    audit: SelectionAudit,
    talk: Talk,
    i: int,
    marks: Sequence[Mark],
    each: Sequence[Kin],
    settings: Settings,
) -> str:
    """What the government did with the message, and what else the case holds near it."""
    kinds = {m.unit.kind for m in marks}
    said = []
    if audit.docs and "document" not in kinds:
        said.append(
            "is not quoted in the government's document"
            if len(audit.docs) == 1
            else "is not quoted in a government document"
        )
    if audit.of("exhibit") and "exhibit" not in kinds:
        said.append(
            "no exhibit in this case prints it" if said else "is in no exhibit of this case"
        )
    a, b = talk.together(i)
    return (
        para(f"It {', and '.join(said)}." if said else "")
        + para(pauses(talk, a, b), quiet(talk, a, b, settings))
        + call_log(talk)
        + ("" if each else NO_RELATED)
        + para(elsewhere(talk, (r.related.thread.id for r in each)))
    )

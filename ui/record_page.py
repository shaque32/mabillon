"""One record (/evidence): one message, call, attachment or contact a claim uses, and the one
question it puts to the examiner.

The left column asks: the question, the record, how its decision stands, the form, then what is
known of the record. The right column shows the record in its conversation. One record can be
judged for several parts of a claim (one evidence item for each), and the page asks them
together: one choice for each part, one reason, one button. Nothing is chosen beforehand.

decide() records a form through core/review/actions.py, one review for each part, all of them or
none, and only while the audit, the parts and their decisions are the ones the page showed. A
refused form comes back as it was typed (Draft).

What the record shows beside a part is worked out by code from stored values (_shows), and is
left out where they do not settle it. Nothing here calls a model or sets a verdict.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import OrderedDict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from itertools import groupby
from urllib.parse import quote as urlquote

from core import encryption, pipeline
from core.audit import about_a_day, challenge
from core.audit.checks._common import CaseData, Key, account_key, in_window, parties
from core.audit.context import chat_members, context_ids
from core.contracts import (
    Assumption,
    ClaimStatus,
    EvidenceItem,
    EvidenceStatus,
    Fidelity,
    Stance,
    Verdict,
    display_tier,
)
from core.db import together
from core.enrich.local_time import epoch_note, parse_utc
from core.enrich.records import KIND_BY_PREFIX, get_record
from core.ingest import forwarded, tested
from core.report.fmt import e, q, said, typed, value
from core.report.html import (
    STANCE_LABEL,
    _side_note,
    ai_reason,
    group_call_note,
    held_message_note,
    labelled_by,
    near_day_note,
    rationale_html,
    written_twice_note,
)
from core.report.names import Names
from core.report.restore import highlighted
from core.report.selection import exhibit_name
from core.restore.view import Line
from core.review import actions, activity, as_shown, reworded
from core.review import flags as F
from core.review import withheld as W
from core.review.actions import ReviewError
from core.review.status import (
    CONTRADICTION_FOUND,
    ClaimState,
    claim_names,
    claim_sort_key,
    claim_state,
)
from core.selection.audit import gap_text, selection_audit
from core.usable_time import usable_or_null
from ui import parts as k
from ui import records as screen_records
from ui import standing
from ui.icons import icon
from ui.pages import (
    COUNSEL_GROUP,
    FLAG_HELP,
    Page,
    _acknowledge_form,
    _flag_fields,
    _vcls,
    _verdict_icon,
    claim_then,
    link,
    name_form,
    needs_you,
    run_banner,
)

NEAR = 5  # messages in view on each side of the record; the rest of the conversation folds
DRAWN = 200  # the most messages one fold lists, nearest first; its title counts them all
WHOLE = 10**9  # a window wider than any conversation
LONG = 900  # characters of a record printed beside the question; its conversation has them all
NAMED = 6  # people named in a conversation's head; the names of a larger group fold
REASON_MAX = 500
# The forms of the page, as the field `asks` names them: the one that asks, the one that changes
# a decision (with the item it changes), the one for a record no verdict rule reads, the flag.
ASK, CHANGE, ASIDE, FLAG = "ask", "change", "aside", "flag"
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
# For each label: the question's verb, the choice that accepts, and how it reads once made. A
# contradiction is confirmed, since that is the step that makes a claim Contradicted (rule 1b).
WORDS = {
    Stance.SUPPORTS: ("support", "Accept: it does", "Accepted: it does"),
    Stance.CONTRADICTS: ("contradict", "Confirm: it does", "Confirmed: it does"),
    Stance.COMPLICATES: ("complicate", "Accept: it does", "Accepted: it does"),
}
DISMISS = "Dismiss: it does not"
# A message near the record whose words the sender may not have written, by the reason stored for
# it (core/ingest/forwarded.py). On the record itself the whole caution stands.
COPIED = {
    "forwarded": "Forwarded: shown as sent by whoever forwarded it",
    "embedded": "Carries a forwarded or quoted message",
}
REASON = "Your reason, in one sentence. The report prints it with your name."
# What a part of a claim is about, by its template (core/audit/assumptions.py), for the one line
# that names every part of a record set aside.
ABOUT = {
    "sender": "who sent the quoted message",
    "record_time": "when it was sent",
    "caller": "who placed the call",
    "message_count": "how many there were",
    "no_contact": "whether there was contact",
    "same_account": "whether the names are one account",
    "contact_entry": "what the contact entry says",
    "weekday_date": "which date the weekday means",
    "meaning": "what the words mean",
    "authorship": "who wrote the words",
    "person_identity": "whose account it is",
    "role": "the role the claim states",
    "event": "whether the event happened",
}


# ---------------------------------------------------------------- what the page is drawn from


@dataclass(frozen=True)
class _Review:
    """One stored decision on one part."""

    seq: int
    kind: str  # expert, counsel or ai
    who: str
    status: str
    reason: str
    at: str
    asks: bool = False  # an audit asked again about it: the claim was reworded since

    @property
    def stamp(self) -> str:
        """When: on this computer's clock, and in UTC as the audit log keeps it."""
        return f"{e(k.clock(self.at))} · {e(k.utc(self.at))}"


@dataclass(frozen=True)
class _Part:
    """One part of the claim the record was judged for: its evidence item, and how it stands."""

    item: EvidenceItem
    rests: Assumption | None
    words: str  # the part as HTML, the case's ids shown by name
    reviews: tuple[_Review, ...]  # oldest first
    confirm: bool  # a contradiction that waits for the examiner's confirm (rule 1b)
    withheld: W.Withheld | None
    again: reworded.Again | None = None  # what it was decided for, when an audit asks again

    @property
    def last(self) -> _Review | None:
        return self.reviews[-1] if self.reviews else None

    @property
    def seen(self) -> str:
        """The number of its last decision: a form drawn before a newer one is refused."""
        return str(self.reviews[-1].seq if self.reviews else 0)

    @property
    def aside(self) -> bool:
        """Labeled irrelevant: no verdict rule reads it."""
        return self.item.stance is Stance.IRRELEVANT

    @property
    def decided(self) -> bool:
        """An expert accepted or dismissed it. One they reopened waits again."""
        return self.last is not None and self.last.kind == "expert" and self.last.status != "open"


@dataclass(frozen=True)
class _Account:
    key: Key  # the same on every phone of the case (core/audit/checks/_common.py)
    identifier: str
    phone: str  # the phone this row says it is an own account of; "" for anyone else's
    names: tuple[str, ...]  # the names the file gives it


@dataclass(frozen=True)
class _People:
    """The accounts on the page, and the person an expert tied each account or phone to. An
    account is one account on every phone of the case, as the checks read it."""

    accounts: dict[str, _Account]  # by account id
    linked: dict[Key, dict[str, list[str]]]  # link status -> people, as HTML
    phones: dict[Key, str]  # an account -> the phone of the case it is an own account of
    owners: dict[str, str]  # phone -> the person a confirmed stipulation names, as HTML
    labels: dict[str, str]  # phone -> its label, as HTML

    def called(self, aid: str) -> str:
        """The names the file gives an account: "account names @alex92 and @northstar"."""
        names = [q(n) for n in self.accounts[aid].names]
        return f"account name{'s' if len(names) > 1 else ''} {k.listed(names)}" if names else ""

    def told(self, aid: str, strong: bool = False) -> str:
        """An account in a sentence: "7001001 (this phone, account name Dan P)". strong: in the
        head of a conversation, whose rows give this phone's own names."""
        acc = self.accounts[aid]
        ident = value(acc.identifier)
        own = "this phone" if acc.phone else ""
        if strong:
            ident, more = f"<b>{ident}</b>", own or self.called(aid)
        else:
            more = ", ".join(x for x in (own, self.called(aid)) if x)
        return f"{ident} ({more})" if more else ident

    def used(self, phone: str) -> str:
        """Who a phone is tied to, in words that follow it."""
        if phone in self.owners:
            return f"tied to {self.owners[phone]} by the phone-owner stipulation"
        return "with no phone-owner stipulation to say whose phone it is"

    def tie(self, aid: str) -> str:
        """Which person an expert tied someone's account to, as a sentence."""
        acc = self.accounts[aid]
        by, phone = self.linked.get(acc.key, {}), self.phones.get(acc.key)
        if by.get("confirmed"):
            return f"An expert linked it to {k.listed(by['confirmed'])}."
        if phone is not None:
            return f"{self.labels.get(phone, '')} has it as its own account, {self.used(phone)}."
        if by.get("proposed"):
            return (
                f"A link to {k.listed(by['proposed'], 'or')} is proposed. No expert has "
                "confirmed it."
            )
        return "No person is linked to it."


@dataclass(frozen=True)
class _Record:
    """The record the page is about, as the case holds it."""

    row: screen_records.Row  # its file, its place there and its phone-local time
    held: bool = True  # False: the case no longer holds it
    words: str = ""  # its text, as it is quoted and labeled
    phone: str = ""  # the phone it is on
    way: str = ""  # outgoing, incoming, missed or unknown; "" for a contact
    sender: str | None = None  # the account that sent or placed it
    to: tuple[str, ...] = ()  # the accounts it went to
    utc: str | None = None  # its time as stored; None too when that is no usable one
    stored: str | None = None  # and whether usable or not
    raw: str | None = None  # and as the file prints it, with the offset printed there
    offset: int | None = None
    seconds: int | None = None  # a call's length
    two_lengths: bool = False  # its record writes two different ones, so none is stored
    message: str = ""  # the message it is, or is attached to
    files: tuple[str, ...] = ()  # the names of the files attached to that message
    extra: tuple[tuple[str, str], ...] = ()  # facts only its kind has, as HTML

    @property
    def id(self) -> str:
        return self.row.record_id

    @property
    def noun(self) -> str:
        return KIND_BY_PREFIX.get(self.id.split(":", 1)[0], "record")

    @property
    def at(self) -> datetime | None:
        return _at(self.utc)


@dataclass(frozen=True)
class Draft:
    """What a refused form of this page held. It fills the form once, for the same record."""

    case: str
    fields: Mapping[str, str]


@dataclass(frozen=True)
class _Judged:
    """A record as one claim uses it. The page is drawn from this, and decide() reads it again
    before it records, so what is recorded is what was shown."""

    item: EvidenceItem  # the item the page was opened on
    st: ClaimState  # the claim, as the audit on screen leaves it
    # the parts of it this record was judged for: those the rules read first, the core ones first
    parts: tuple[_Part, ...]
    current: bool  # the claim counts, and that audit uses the item; else the item stands alone

    @property
    def asked(self) -> list[_Part]:
        return [p for p in self.parts if not p.aside]

    @property
    def waiting(self) -> list[_Part]:
        return [p for p in self.asked if not p.decided] if self.current else []

    @property
    def settled(self) -> list[_Part]:
        return [p for p in self.asked if p.decided] if self.current else []

    def parts_of(self, asks: str) -> list[_Part]:
        """The parts that one of the page's deciding forms asks about, as the record stands."""
        if asks == ASK:
            return self.waiting
        if asks == ASIDE:
            return [p for p in self.parts if p.aside or not self.current]
        return [p for p in self.settled if asks == f"{CHANGE}:{p.item.id}"]


@dataclass(frozen=True)
class _Shown(_Judged):
    """Everything the page is drawn from, read once."""

    page: Page
    rec: _Record
    people: _People
    members: tuple[str, ...]  # the accounts of its conversation, this phone's own first
    copied: Mapping[str, str]  # message id -> why its words may be another's (forwarded.py)
    caution: str  # that it is a forwarded copy, or writes something twice, as HTML
    sources: screen_records.Sources
    draft: Draft | None

    @property
    def name(self) -> str:
        return e(self.st.name)

    @property
    def here(self) -> str:
        return link("/evidence", id=self.item.id)

    @property
    def file(self) -> str:
        return q(self.sources.get(self.item.ref.source_id)[0])

    def number(self, p: _Part) -> int:
        return self.parts.index(p) + 1

    def lead(self, p: _Part) -> str:
        """ "Part 2: " when the record was judged for more than one part, else ""."""
        return f"Part {self.number(p)}: " if len(self.parts) > 1 else ""

    def kept(self, asks: str) -> Mapping[str, str]:
        """What the last post of one of the page's forms held, when it was refused; else {}."""
        f = self.draft.fields if self.draft is not None else {}
        return f if f.get("asks") == asks and f.get("id") == self.item.id else {}


def _each(conn: sqlite3.Connection, sql: str, ids: Iterable[str]) -> Iterator[tuple]:
    """The rows of one query over many ids, a chunk at a time. sql holds {} where they go."""
    every = list(dict.fromkeys(ids))
    for at in range(0, len(every), screen_records.CHUNK):
        part = every[at : at + screen_records.CHUNK]
        yield from conn.execute(sql.format(",".join("?" * len(part))), part)


def _at(ts_utc: str | None) -> datetime | None:
    try:
        return parse_utc(ts_utc)
    except screen_records.UNREAD:
        return None


def _usable(sources: screen_records.Sources, source_id: str, ts_utc: str | None) -> str | None:
    """A stored time as it stands; None when it is no usable one."""
    return ts_utc if sources.usable(source_id, _at(ts_utc)) else None


def _judged(conn: sqlite3.Connection, evidence_id: str) -> _Judged | None:
    """None when the case holds no such item."""
    item = next(iter(pipeline.load_evidence(conn, [evidence_id])), None)
    if item is None:
        return None
    row = conn.execute(
        "SELECT claim_id FROM assumptions WHERE id = ?", (item.assumption_id,)
    ).fetchone()
    st = claim_state(conn, row[0]) if row else None
    if st is None:
        return None
    current = (
        st.decision is not None
        and st.claim.status is not ClaimStatus.REMOVED
        and any(x.id == item.id for x in st.evidence)
    )
    items = [x for x in st.evidence if x.record_id == item.record_id] if current else [item]
    items = _in_order(st, items)
    ids = list(dict.fromkeys(x.assumption_id for x in items))
    rests = {a.id: a for a in pipeline.load_assumptions(conn, ids)}
    reviews: dict[str, list[_Review]] = {}
    asked = reworded.asked(conn)
    for eid, rid, *r in _each(
        conn,
        "SELECT evidence_id, id, seq, reviewer_kind, reviewer, status, reason, decided_at_utc"
        " FROM evidence_reviews WHERE evidence_id IN ({}) ORDER BY evidence_id, seq",
        (x.id for x in items),
    ):
        reviews.setdefault(eid, []).append(_Review(*r, asks=rid in asked))
    withheld = {w.evidence_id: w for w in W.for_items(conn, items)}
    names = Names(conn)
    parts = []
    for x in items:
        a, words = rests.get(x.assumption_id), ""
        if a is not None:
            # words the part quotes are the document's. A claim edited since no longer holds
            # them, so the part's own quote is read beside the claim's text.
            quoted = names.for_claim(f"{st.claim.text}\n{a.params.quoted_text or ''}")
            words = quoted.html(a.text)
        confirm = current and st.contradiction_found and st.to_confirm(x)
        told = tuple(reviews.get(x.id, ()))
        again = reworded.asked_again(conn, x.id)
        parts.append(_Part(x, a, words, told, confirm, withheld.get(x.id), again))
    return _Judged(item, st, tuple(parts), current)


def _in_order(st: ClaimState, items: Iterable[EvidenceItem]) -> list[EvidenceItem]:
    """Items in the order of the claim's parts: what the rules read before what is labeled
    irrelevant, a core part before one that is not."""
    place = {a.id: n for n, a in enumerate(sorted(st.assumptions, key=lambda a: not a.is_core))}
    return sorted(
        items,
        key=lambda x: (x.stance is Stance.IRRELEVANT, place.get(x.assumption_id, len(place))),
    )


def _read(conn: sqlite3.Connection, item: EvidenceItem, sources: screen_records.Sources) -> _Record:
    rid = item.record_id
    row = screen_records.record_rows(conn, [rid], strip=True, sources=sources)[0]
    stored = get_record(conn, rid)
    if stored is None:
        return _Record(row, held=False)
    if stored.kind == "call":
        way, frm, to, utc, raw, offset, seconds = conn.execute(
            "SELECT direction, from_account_id, to_account_id, ts_utc, ts_raw, ts_offset_min,"
            " duration_s FROM calls WHERE id = ?",
            (rid,),
        ).fetchone()
        return _Record(
            row,
            words=stored.text,
            phone=row.device,
            way=way,
            sender=frm,
            to=(to,) if to else (),
            utc=_usable(sources, stored.ref.source_id, utc),
            stored=utc,
            raw=raw,
            offset=offset,
            seconds=seconds,
            two_lengths=rid in sources.two_lengths,
        )
    if stored.kind == "contact":
        phone, name, ident = conn.execute(
            "SELECT device_id, name, identifier FROM contacts WHERE id = ?", (rid,)
        ).fetchone()
        saved = q(name) if name else "The file gives it no name"
        return _Record(
            row,
            words=stored.text,
            phone=phone or "",
            extra=(("Saved as", saved), ("Number or account", value(ident))),
        )
    extra: tuple[tuple[str, str], ...] = ()
    if stored.kind == "attachment":
        mime, sha = conn.execute(
            "SELECT mime_type, sha256 FROM attachments WHERE id = ?", (rid,)
        ).fetchone()
        what = [value(mime) if mime else "Type not given", f"SHA-256 {e(sha)}" if sha else ""]
        extra = (("File type", what[0] + (f"<small>{what[1]}</small>" if what[1] else "")),)
    mid = row.carrier if stored.kind == "attachment" else rid
    m = conn.execute(
        "SELECT direction, sender_account_id, ts_utc, ts_raw, ts_offset_min FROM messages"
        " WHERE id = ?",
        (mid,),
    ).fetchone()
    if m is None:  # an attachment the file ties to no message
        return _Record(row, words=stored.text, phone=row.device, extra=extra)
    to = [
        r[0]
        for r in conn.execute(
            "SELECT account_id FROM message_recipients WHERE message_id = ? ORDER BY account_id",
            (mid,),
        )
    ]
    return _Record(
        row,
        words=stored.text,
        phone=row.device,
        way=m[0],
        sender=m[1],
        to=tuple(to),
        utc=_usable(sources, stored.ref.source_id, m[2]),
        stored=m[2],
        raw=m[3],
        offset=m[4],
        message=mid,
        files=tuple(_files(conn, [mid]).get(mid, ())),
        extra=extra,
    )


def _files(conn: sqlite3.Connection, ids: Iterable[str]) -> dict[str, list[str]]:
    """Message id -> the names of the files attached to it, "" for one with no name."""
    out: dict[str, list[str]] = {}
    for mid, name in _each(
        conn,
        "SELECT message_id, file_name FROM attachments WHERE message_id IN ({}) ORDER BY id",
        ids,
    ):
        out.setdefault(mid, []).append(name or "")
    return out


def _title_names(conn: sqlite3.Connection, message: str, members: Sequence[str]) -> dict[str, str]:
    """The title of a one-to-one conversation, as a name of its other side: that is how the
    checks and the proposed links read it (core/identity/links.py). {} for a group."""
    others = [
        r[0]
        for r in _each(
            conn, "SELECT id FROM accounts WHERE device_id IS NULL AND id IN ({})", members
        )
    ]
    if not message or len(others) != 1:
        return {}
    title = conn.execute(
        "SELECT t.title FROM threads t JOIN messages m ON m.thread_id = t.id WHERE m.id = ?",
        (message,),
    ).fetchone()[0]
    return {others[0]: title} if title else {}


def _people(
    conn: sqlite3.Connection,
    sources: screen_records.Sources,
    ids: Iterable[str],
    titles: Mapping[str, str],
) -> _People:
    accounts = {}
    for aid, app, ident, phone, display in _each(
        conn,
        "SELECT id, app, identifier, device_id, display_name FROM accounts WHERE id IN ({})",
        ids,
    ):
        names: list[str] = []
        for name in (display, titles.get(aid)):
            name = (name or "").strip()
            # a title can be the account itself, or a list of who is there: it names nobody then
            if name and ident not in name and "\n" not in name and name not in names:
                names.append(name)
        accounts[aid] = _Account(
            account_key(aid, app, ident, display), ident, phone or "", tuple(names)
        )
    linked: dict[Key, dict[str, list[str]]] = {}
    for aid, app, ident, display, status, person in conn.execute(
        "SELECT a.id, a.app, a.identifier, a.display_name, l.status, p.name FROM identity_links l"
        " JOIN accounts a ON a.id = l.account_id JOIN persons p ON p.id = l.person_id"
        " ORDER BY p.name"
    ):
        who = account_key(aid, app, ident, display)
        linked.setdefault(who, {}).setdefault(status, []).append(typed(person))
    phones = {
        account_key(aid, app, ident, display): phone
        for aid, app, ident, display, phone in conn.execute(
            "SELECT id, app, identifier, display_name, device_id FROM accounts"
            " WHERE device_id IS NOT NULL"
        )
    }
    owners = {
        phone: typed(person)
        for phone, person in conn.execute(
            "SELECT s.subject_id, p.name FROM stipulations s JOIN persons p ON p.id = s.person_id"
            " WHERE s.kind = 'device_owner' AND s.status = 'confirmed'"
        )
    }
    labels = {phone: value(label) for phone, (label, _file) in sources.labels.items()}
    return _People(accounts, linked, phones, owners, labels)


def _open(
    conn: sqlite3.Connection, page: Page, evidence_id: str, draft: Draft | None
) -> _Shown | None:
    on = _judged(conn, evidence_id)
    if on is None:
        return None
    sources = screen_records.Sources(conn)
    rec = _read(conn, on.item, sources)
    members = chat_members(conn, rec.id) or []
    ids = [*members, *rec.to, *([rec.sender] if rec.sender else [])]
    people = _people(conn, sources, ids, _title_names(conn, rec.message, members))
    members.sort(key=lambda a: (not people.accounts[a].phone, a))
    copied = forwarded.affected(conn)
    cautions = screen_records.warning(conn, rec.id, copied), _twice(conn, rec)
    return _Shown(
        **vars(on),
        page=page,
        rec=rec,
        people=people,
        members=tuple(members),
        copied=copied,
        caution=" ".join(x for x in cautions if x),
        sources=sources,
        draft=draft,
    )


def _twice(conn: sqlite3.Connection, rec: _Record) -> str:
    """What the record writes more than once, or names more people for than the case stores, in
    the report's own words, as HTML (core/report/html.py item_note)."""
    message, call = rec.noun == "message", rec.noun == "call"
    if not (message or call):
        return ""
    said = (
        e(screen_records.two_texts(rec.words, True)) if message else "",
        group_call_note(conn, rec.id) if call else "",
        written_twice_note(conn, rec.id),
        held_message_note(conn, rec.id),
    )
    return " ".join(x for x in said if x)


# ---------------------------------------------------------------- the page and its head


def evidence_page(
    conn: sqlite3.Connection, page: Page, evidence_id: str, draft: Draft | None = None
) -> str | None:
    """The page of one evidence item's record; None when the case holds no such item. draft: a
    form of this page that was refused just now."""
    s = _open(conn, page, evidence_id, draft)
    if s is None:
        return None
    talk = _talk(conn, s)
    ask = _head(conn, s, bool(talk)) + _cautions(s) + _cards(conn, s)
    banner = run_banner(conn, page, s.here)
    if s.waiting and page.expert:  # the one solid button is the one that records
        banner = banner.replace("<button type='submit' class='primary'>", "<button type='submit'>")
    body = (
        f"<div class='pg-evidence'><div class='k-split rc-split{'' if talk else ' rc-alone'}'>"
        f"<div class='rc-ask'>{ask}</div>{talk}{_about(conn, s, alone=not talk)}</div></div>"
    )
    title = f"A record {'of' if s.asked else 'set aside for'} {s.st.name}"
    return page.wrap(title, body, banner, wide=True)


def _question(s: _Shown) -> str:
    parts = s.waiting or s.asked
    if not parts:
        return f"Does this {s.rec.noun} matter to {s.name}?"
    of = f"{'this part' if len(parts) == 1 else f'these {len(parts)} parts'} of {s.name}"
    stances = {p.item.stance for p in parts}
    if len(stances) > 1:
        return f"What does this {s.rec.noun} show for {of}?"
    return f"Does this {s.rec.noun} {WORDS[stances.pop()][0]} {of}?"


def _head(conn: sqlite3.Connection, s: _Shown, talk: bool) -> str:
    # back to this item on the claim's page, not the top of it: `item` opens it there while it
    # waits, and the fragment is the item's own id
    claim = link("/claim", id=s.st.claim.id, item=s.item.id)
    return k.head(
        _question(s),
        stands=_stands(s),
        back=k.back(f"{claim}#{urlquote(s.item.id, safe='')}", f"Back to {s.name}")
        + _pager(conn, s),
        under=_box(s, talk),
        small=True,
    )


def _body(words: str, files: Sequence[str], cls: str) -> str:
    """A message's words (HTML, "" for none) as one box, and the files attached to it."""
    if not words:
        words = "Attachment, no text." if files else "No text."
        cls += " none"
    return f"<div class='{cls}'>{words}</div>" + "".join(
        f"<span class='f'>{icon('doc')}{q(name) if name else 'No file name'}</span>"
        for name in files
    )


def _box(s: _Shown, talk: bool) -> str:
    """The record beside the question: its words, whose they are and when, and its tier."""
    rec = s.rec
    if not rec.held:
        return (
            f"<div class='rc-msg'><div class='rc-x'>{q(s.item.quote)}</div><p>The words the "
            "label quotes. The case no longer holds the record they came from.</p></div>"
        )
    # a label can rest on part of a longer text: those words are told apart, never shown alone
    quoted = [x for x in dict.fromkeys(p.item.quote.strip() for p in s.parts) if x]
    part = [x for x in quoted if x != rec.words.strip()]
    lines = []
    text, cut = _around(rec.words, part[0] if part else "") if talk else (q(rec.words), False)
    if cut:
        lines.append(
            f"Shown in part: it has {len(rec.words):,} characters. "
            "<a href='#this'>All of it stands in its conversation</a>"
        )
    if part:
        lines.append(f"The label rests on these words: {k.listed(f'“{q(x)}”' for x in part)}")
    told = [_whose(s), screen_records.when(rec.row.local) if rec.row.local else ""]
    if all(display_tier(p.item) == p.item.tier for p in s.parts):
        told.append(f"<b>{e(s.item.tier.value)}</b>")  # else the tier stands with the decision
    line = "&nbsp;· ".join(x for x in told if x)  # a new line never begins with the dot
    if talk:
        words = "See the messages around it" if rec.noun == "call" else "See it in its conversation"
        line += f" <a class='rc-jump' href='#this'>{words}</a>"
    out = " out" if rec.way == "outgoing" else ""
    if rec.noun == "attachment":
        box = f"<div class='rc-x{out}'>{icon('doc')}{text}</div>"
    else:
        box = _body(text if rec.words.strip() else "", rec.files, f"rc-x{out}")
    return f"<div class='rc-msg'>{box}{''.join(f'<p>{x}</p>' for x in [*lines, line])}</div>"


def _around(text: str, quote: str) -> tuple[str, bool]:
    """(a text as HTML, whether it was cut). A very long one is cut, between two words, to what
    stands around the words the label quotes: its conversation has all of it."""
    if len(text) <= LONG:
        return q(text), False
    at = max(text.find(quote), 0)
    start = max(0, at - LONG // 3)
    if start:
        start = max(start, text.find(" ", start, at) + 1)
    end = start + LONG
    if end < len(text) and (gap := text.rfind(" ", at + len(quote), end)) > 0:
        end = gap
    return f"{'… ' if start else ''}{q(text[start:end])}{' …' if end < len(text) else ''}", True


def _whose(s: _Shown) -> str:
    """Whose record it is, with its direction where that does not follow from it."""
    rec, people = s.rec, s.people
    if rec.noun == "contact":
        phone = people.labels.get(rec.phone, "a phone the file does not name")
        return f"A contact saved on {phone}"
    unknown = "an unknown account"  # the file may name several, and no side be read from it
    if rec.noun == "call":
        frm = people.told(rec.sender) if rec.sender else unknown
        return f"From {frm} to {people.told(rec.to[0]) if rec.to else unknown}"
    if not rec.message:
        return "The file does not say which message it was attached to"
    file = rec.noun == "attachment"
    who = people.told(rec.sender) if rec.sender else unknown if file else "Sender not known"
    own = bool(rec.sender and people.accounts[rec.sender].phone)
    if not rec.sender or rec.way != ("outgoing" if own else "incoming"):
        who += f" · {e(screen_records.way_words(rec.way))}"
    return f"Attached to a message from {who}" if file else who


# ---------------------------------------------------------------- how the decision stands


def _review(r: _Review) -> str:
    """One decision as a sentence, by who made it: the AI reviewer's never reads as a person's,
    nor a lawyer's as an expert's."""
    if r.asks:  # Mabillon's own words, though the row names the expert who changed the claim
        return e(r.reason)
    if r.kind == "ai":
        if r.status == "ai_accepted":
            return f"Accepted by the AI reviewer: {ai_reason(r.reason)} Not confirmed by an expert."
        return f"Dismissed by the AI reviewer: {ai_reason(r.reason)}"
    what = {"dismissed": "Dismissed", "open": "Reopened"}.get(r.status, "Accepted")
    who, why = typed(screen_records.by(r.who)), said(r.reason)
    if r.kind == "counsel":
        who = f"counsel {typed(r.who.removeprefix('counsel:'))}, not an expert"
        why = typed(r.reason)
    return f"{what} by {who}" + (f": “{why}”" if r.reason.strip() else "")


def _told(p: _Part, lead: str = "") -> str:
    """A part's last decision in one quiet line, then the ones before it. lead: which part it
    is, where the line does not stand beside that part."""
    if p.last is None:
        return ""
    if p.again:  # the decision the audit asks again about, with the claim it was made for
        *_, last, _asks = p.reviews
        then = f"<br>{claim_then(p.again)}"
        return f"<p class='rc-by'>{lead}{_review(last)}<br>{last.stamp}{then}</p>{_before(p, 2)}"
    tier = f" · <b>{_decision(p)[1]}</b>" if p.item.status is EvidenceStatus.ACCEPTED else ""
    return f"<p class='rc-by'>{lead}{_review(p.last)}{tier}<br>{p.last.stamp}</p>{_before(p)}"


def _before(p: _Part, told: int = 1) -> str:
    """The decisions before the last one, newest first: none is ever dropped. told: how many of
    the last the lines above have said."""
    earlier = p.reviews[:-told]
    if not earlier:
        return ""
    rows = "".join(f"<li>{_review(r)}<br>{r.stamp}</li>" for r in reversed(earlier))
    return f"<p class='rc-by'>Before that:</p><ol class='rc-past'>{rows}</ol>"


def _decision(p: _Part) -> tuple[str, str]:
    """(an expert's decision in the words of its choice, the mark it earns)."""
    if p.item.status is EvidenceStatus.ACCEPTED:
        words = "Accepted" if p.aside else WORDS[p.item.stance][2]
        return words, "confirmed: accepted by an expert"
    return "Dismissed" if p.aside else "Dismissed: it does not", "dismissed by an expert"


def _signed(p: _Part) -> str:
    """The reason of a part's last decision, who gave it and when."""
    r = p.last
    if r is None:
        return ""
    return (
        f"<p class='rc-said'>“{said(r.reason)}”</p>"
        f"<p class='rc-by'>{typed(screen_records.by(r.who))}<br>{r.stamp}</p>"
    )


def _waits(s: _Shown, p: _Part) -> tuple[str, str]:
    """(how a part stands that waits for the examiner, a quieter line)."""
    r = p.last
    if p.confirm:
        effect = f"Confirming it makes {s.name} Contradicted."
        # no re-run decides it before the next full audit (core/review/redecide.py)
        later = s.st.needs_audit
        return e(CONTRADICTION_FOUND), "It waits for your decision." if later else effect
    if r is None:
        support = p.item.stance is Stance.SUPPORTS
        more = "It counts only if you accept it." if support else "It waits for your decision."
        return "Not reviewed", more
    if p.again:
        since = p.again.since
        return "Asked again", f"{since[:1].upper()}{since[1:]} after this was decided."
    if r.kind == "counsel" and r.status == "counsel_accepted":
        return e(COUNSEL_GROUP), "<b>counsel_reviewed</b>, not confirmed by an expert"
    if r.kind == "ai" and r.status == "ai_accepted":
        words = "AI-accepted, awaiting your decision"
        return words, "<b>ai_reviewed: AI-reviewed, not confirmed</b>"
    if r.kind == "ai":
        return "Dismissed by the AI reviewer, not reviewed by you", "It waits for your decision."
    return "Reopened", "It waits for a decision again."


def _unused(s: _Shown) -> str:
    """Why nothing counts an item the audit on screen does not use."""
    if s.st.claim.status is ClaimStatus.REMOVED:
        return f"{s.name} was removed, so no verdict counts this {s.rec.noun}."
    if s.st.decision is None:
        return f"{s.name} has no verdict in the audit on screen, so nothing counts this item now."
    return (
        f"This item is from an earlier audit. {s.name} no longer uses it, so a decision here "
        "changes nothing there."
    )


def _alike(parts: Sequence[_Part]) -> bool:
    """The parts stand the same way, so the page says it once: the same label, and the same
    decisions with the same reasons, recorded together."""

    def stands(p: _Part) -> tuple:
        decisions = [(r.kind, r.who, r.status, r.reason, k.clock(r.at)) for r in p.reviews]
        return p.item.stance, p.confirm, decisions, p.again and claim_then(p.again)

    return all(stands(p) == stands(parts[0]) for p in parts)


def _stands(s: _Shown) -> str:
    """How the decision on the record stands, with who decided and why. When its parts stand
    differently this line counts them, and each part says its own (_ask, _settled)."""
    every = "".join(_told(p, s.lead(p)) for p in s.parts)
    if not s.asked:  # labeled irrelevant for every part
        more = "It counts for nothing in the verdict, and nothing waits for you here."
        if any(p.withheld and not p.withheld.acknowledged for p in s.parts):
            more = "It counts for nothing in the verdict."  # its withheld reason does wait
        return k.state("Labeled irrelevant", more=more if s.current else _unused(s)) + every
    if not s.current:
        words = _decision(s.parts[0])[0] if s.parts[0].decided else "Not in use"
        return k.state(words, more=_unused(s)) + every
    parts = s.waiting or s.settled
    if not _alike(parts):
        if s.waiting:
            return k.state(f"{len(parts)} parts wait for your decision", you=True)
        yes = sum(p.item.status is EvidenceStatus.ACCEPTED for p in parts)
        return k.state(f"Decided: {yes} accepted, {len(parts) - yes} dismissed")
    if s.waiting:
        words, more = _waits(s, parts[0])
        return k.state(words, more=more, you=True) + _told(parts[0])
    words, mark = _decision(parts[0])
    if parts[0].item.status is EvidenceStatus.ACCEPTED:
        words = f"<span class='rc-done'>{icon('check')}{words}</span>"
    return k.state(words, more=f"<b>{mark}</b>") + _signed(parts[0]) + _before(parts[0])


def _cautions(s: _Shown) -> str:
    """What to know before deciding, in view between the record and the form: a forwarded copy's
    caution, and a model's reason that is not shown."""
    out = [k.note(f"<p>{s.caution}</p>", mark="warn")] if s.caution else []
    for p in s.parts:
        if p.withheld is None:
            continue
        # the id is where the acknowledge form comes back to
        words = f"<p id='{e(p.item.id)}'>{s.lead(p)}{rationale_html(p.item, p.withheld)}</p>"
        if p.withheld.acknowledged:
            out.append(k.note(words, mark="warn"))
        else:
            out.append(k.note(words + _acknowledge_form(s.page, p.item, s.here), "you", "warn"))
    return "".join(out)


# ---------------------------------------------------------------- previous and next


def _turns(conn: sqlite3.Connection, st: ClaimState) -> list[tuple[str, str]]:
    """(record id, evidence id) of each record the claim's rules read, in time order, one with no
    usable time last: what Previous and Next step through."""
    first: dict[str, str] = {}
    for x in _in_order(st, (x for x in st.evidence if x.stance is not Stance.IRRELEVANT)):
        first.setdefault(x.record_id, x.id)
    times: dict[str, str | None] = {}
    when = usable_or_null("m.ts_utc", "s.imported_at_utc")
    for sql in (
        f"SELECT m.id, {when} FROM messages m JOIN sources s ON s.id = m.source_id"  # noqa: S608
        " WHERE m.id IN ({})",
        f"SELECT m.id, {when} FROM calls m JOIN sources s ON s.id = m.source_id"  # noqa: S608
        " WHERE m.id IN ({})",
        f"SELECT a.id, {when} FROM attachments a JOIN messages m ON m.id = a.message_id"  # noqa: S608
        " JOIN sources s ON s.id = m.source_id WHERE a.id IN ({})",
    ):
        times.update(_each(conn, sql, first))

    def turn(rid: str) -> tuple:
        row = [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.split(r"(\d+)", rid)]
        return times.get(rid) is None, times.get(rid) or "", row

    return [(rid, first[rid]) for rid in sorted(first, key=turn)]


def _pager(conn: sqlite3.Connection, s: _Shown) -> str:
    if not (s.current and s.asked):
        return ""
    turns = [rid for rid, _ in _turns(conn, s.st)]
    if len(turns) < 2:
        return ""
    n = turns.index(s.rec.id)
    # The address names this record and the way to go, never the other record: a link to a
    # record's own page is logged as a record this page listed (ui/app.py listed_evidence).
    step = f"?id={urlquote(s.item.id, safe='')}&to="
    return k.pager(
        f"Record {n + 1} of {len(turns)}",
        f"{step}previous" if n else None,
        f"{step}next" if n + 1 < len(turns) else None,
        "record",
    )


def neighbour(conn: sqlite3.Connection, evidence_id: str, to: str) -> str:
    """The evidence id one step before or after an item's record on its claim; the item's own at
    either end, or when the audit on screen does not use it."""
    on = _judged(conn, evidence_id)
    if on is None:
        return evidence_id
    turns = _turns(conn, on.st)
    n = next((i for i, (rid, _) in enumerate(turns) if rid == on.item.record_id), None)
    step = {"previous": -1, "next": 1}.get(to, 0)
    if n is None or not step or not 0 <= n + step < len(turns):
        return evidence_id
    return turns[n + step][1]


# ---------------------------------------------------------------- the forms that decide


def _pick(
    name: str, options: Mapping[str, str], chosen: str, cls: str = "", focus: bool = False
) -> str:
    """One of several, none chosen beforehand. chosen: the one a refused form held. autocomplete:
    without it a browser's Back button brings an old choice back, beside whatever part the page
    asks about by then."""
    out = []
    for n, (v, words) in enumerate(options.items()):
        marks = (" checked" if v == chosen else "") + (" autofocus" if focus and not n else "")
        out.append(
            f"<label><input type='radio' name='{e(name)}' value='{e(v)}'{marks} required "
            f"autocomplete='off'>{e(words)}</label>"
        )
    return f"<span class='k-pick{f' {cls}' if cls else ''}'>{''.join(out)}</span>"


def _choices(p: _Part) -> dict[str, str]:
    """What the page offers for one part: the answer as it is posted and stored, and its words."""
    yes, no = ("Accept", "Dismiss") if p.aside else (WORDS[p.item.stance][1], DISMISS)
    out = {EvidenceStatus.ACCEPTED.value: yes, EvidenceStatus.DISMISSED.value: no}
    if p.decided:
        out[EvidenceStatus.OPEN.value] = "Reopen it"
    return out


def _bound(s: _Shown, asks: str, parts: Sequence[_Part]) -> str:
    """What ties a form to the page it was drawn on: the item, the audit on screen, the claim with
    its verdict, and each part with the number of its last decision. decide() records nothing once
    any of them changed."""
    fields = [("asks", asks), ("id", s.item.id), ("run", s.st.run_id or "")]
    fields.append(("seen", as_shown.of_claim(s.st)))
    for n, p in enumerate(parts, 1):
        fields += [(f"item{n}", p.item.id), (f"seen{n}", p.seen)]
    return "".join(f"<input type='hidden' name='{e(n)}' value='{e(v)}'>" for n, v in fields)


@dataclass(frozen=True)
class _Form:
    """One of the page's forms that record decisions, and what its last post held when that was
    refused."""

    s: _Shown
    asks: str

    @property
    def parts(self) -> list[_Part]:
        return self.s.parts_of(self.asks)

    @property
    def kept(self) -> Mapping[str, str]:
        return self.s.kept(self.asks)

    @property
    def missing(self) -> list[int]:
        """The parts a refused form gave no answer for, from 1."""
        numbers = range(1, len(self.parts) + 1)
        return [n for n in numbers if not self.kept.get(f"answer{n}")] if self.kept else []

    def bound(self) -> str:
        return _bound(self.s, self.asks, self.parts)

    def pick(self, p: _Part) -> str:
        """The choice for one part. A refused form's choice comes back only while the part and
        the audit stand as that form showed them."""
        n, f = self.parts.index(p) + 1, self.kept
        same = (
            f.get(f"item{n}") == p.item.id
            and f.get(f"seen{n}") == p.seen
            and f.get("run") == (self.s.st.run_id or "")
        )
        chosen = f.get(f"answer{n}", "") if same else ""
        out = _pick(f"answer{n}", _choices(p), chosen, focus=self.missing[:1] == [n])
        return out + (k.refused("Choose one of these.") if n in self.missing else "")

    def why(self, label: str, solid: bool = False) -> str:
        """One reason for every choice of the form, and the button, which says how many
        decisions it records. A text area, so Enter starts a new line and records nothing."""
        kept = self.kept.get("reason", "")
        blank = bool(self.kept) and not kept.strip()
        focus = " autofocus" if blank and not self.missing else ""
        fid = {ASK: "why", ASIDE: "why-aside"}.get(self.asks, "")
        fid = fid or f"why-{self.s.number(self.parts[0])}"  # each decided part has its own form
        # a browser's Back button must not put an earlier decision's reason in the form to change it
        fresh = " autocomplete='off'" if any(p.decided for p in self.parts) else ""
        n = len(self.parts)
        return (
            f"<div class='why'><label for='{fid}'>{label}</label>"
            f"<textarea id='{fid}' name='reason' rows='1' maxlength='{REASON_MAX}' required"
            f"{focus}{fresh}>{e(kept)}</textarea>"
            f"<button type='submit'{' class=primary' if solid else ''}>"
            f"{'Record decision' if n == 1 else f'Record {n} decisions'}</button>"
            + (k.refused("Say why, in one sentence.") if blank else "")
            + "</div>"
        )


def _cards(conn: sqlite3.Connection, s: _Shown) -> str:
    """The claim's words and what is asked of the record: the parts that wait, then the ones
    already decided; or, for a record no verdict rule reads, the flag form and a fold."""
    claim = _claim_words(conn, s)
    if not s.asked:
        return _card(claim + _aside_flag(s) + _aside(conn, s, s.parts))
    if not s.current:
        parts = "".join(_part(conn, s, p) for p in s.parts)
        return _card(claim + parts + _aside(conn, s, s.parts))
    aside = [p for p in s.parts if p.aside]
    rest = _aside(conn, s, aside) if aside else ""
    if not s.waiting:
        return _card(_claim_words(conn, s, _verdict_now(s)) + _settled(conn, s) + rest)
    if s.settled:
        rest = f"<h2>Already decided</h2>{_verdict_now(s)}{_settled(conn, s)}{rest}"
    return _ask(conn, s, claim) + (_card(rest) if rest else "")


def _card(body: str, you: bool = False) -> str:
    return f"<div class='k-ask rc-card{' you' if you else ''}'>{body}</div>"


def _claim_words(conn: sqlite3.Connection, s: _Shown, now: str = "") -> str:
    """The claim as the document has it, and its place there. now: a line on how it stands."""
    row = conn.execute(
        "SELECT g.title FROM govdoc_paragraphs p JOIN govdocs g ON g.id = p.govdoc_id"
        " WHERE p.id = ?",
        (s.st.claim.paragraph_id,),
    ).fetchone()
    several = conn.execute("SELECT COUNT(*) FROM govdocs").fetchone()[0] > 1
    title = f" {q(row[0])}" if row is not None and several else ""
    edited = ""
    if s.st.edited_after_run:
        did, was = standing.changed(s.st)
        edited = (
            f"<p class='rc-fine'>The claim{did} after this audit, so it needs the full audit "
            f"again. The parts below come from its earlier {was}.</p>"
        )
    return (
        f"<div><p class='k-doc'>{q(s.st.claim.text)}</p>"
        f"<p class='k-src'>The government's document{title}, {e(s.st.where)}</p>{now}{edited}</div>"
    )


def _verdict_now(s: _Shown) -> str:
    """The claim's verdict, beside a decided record. Once something it rests on changed, it is
    told as the last run's, without the marks that say what waits now ("Support found")."""
    st, lead = s.st, f"{s.name} is now"
    if st.stale:
        st = replace(st, ai_accepted=0, open_support=0, open_contradicts=0, agent_fails=[])
        lead = f"When the verdicts last ran, {s.name} was"
    return (
        f"<p class='k-plain rc-now'>{lead} <span class='verdict {_vcls(st)}'>"
        f"{icon(_verdict_icon(st))}<span class='w'>{e(st.label)}</span></span></p>"
    )


def _part(conn: sqlite3.Connection, s: _Shown, p: _Part, pick: str = "", own: str = "") -> str:
    """One part of the claim: its words, what the record shows for it, and the choice. own: how
    this part stands, when the parts do not stand alike."""
    n, near = s.number(p), e(near_day_note(conn, p.item))  # a day off "on or about June 2"
    shows = " ".join(filter(None, (_shows(conn, s, p), f"<b>{near}</b>" if near else "")))
    lead = f"<span class='rc-n'>{s.lead(p).strip()}</span> " if s.lead(p) else ""
    group = f" role='radiogroup' aria-labelledby='p{n}'" if pick else ""
    return (
        f"<div class='part'{group}><p id='p{n}'>{lead}{p.words}"
        f"{f'<small>{shows}</small>' if shows else ''}</p>{own}{pick}</div>"
    )


def _ask(conn: sqlite3.Connection, s: _Shown, claim: str) -> str:
    """The form that asks. A contradiction to confirm goes to the step that also re-runs the
    verdicts (ui/app.py _confirm)."""
    parts, form = s.waiting, _Form(s, ASK)
    confirm, alike = any(p.confirm for p in parts), _alike(parts)
    closed = _closed(conn, s, confirm)
    rows = []
    for p in parts:
        own = ""
        if not alike:
            words, more = _waits(s, p)
            own = (
                f"<div class='rc-own'><p class='k-you'>{words}</p><small>{more}</small>"
                f"{_told(p)}</div>"
            )
        rows.append(_part(conn, s, p, "" if closed else form.pick(p), own))
    body = claim + "".join(rows)
    if closed:
        why = form.kept.get("reason", "").strip()  # refused since the page was drawn
        lost = f"<p class='rc-fine'>Not recorded. You typed: “{said(why)}”</p>" if why else ""
        return _card(body + closed + lost, you=True)
    return s.page.form(
        "/evidence/confirm" if confirm else "/evidence/decide",
        form.bound()
        + body
        + _meaning(s, parts)
        + form.why(REASON, solid=True)
        + f"<p class='after'>{_next(conn, s, confirm)}</p>",
        "k-ask rc-card you",
        s.here,
    )


def _meaning(s: _Shown, parts: Sequence[_Part]) -> str:
    """What accepting does where it is not support, said before the choice is made."""
    out = []
    if any(p.confirm for p in parts):
        out.append(
            f"Confirm it only if the {s.rec.noun} shows that the part is wrong. Dismiss it if it "
            "does not."
        )
    if any(p.item.stance is Stance.COMPLICATES for p in parts):
        out.append(
            "Accept a complication if it bears on the part without settling it. Once accepted, "
            f"it keeps {s.name} from becoming Supported. Dismiss it if it has no bearing."
        )
    return "".join(f"<p class='rc-fine'>{x}</p>" for x in out) + _counted(s, parts)


def _counted(s: _Shown, parts: Sequence[_Part]) -> str:
    """What a decision does where a part of the claim is a count (rule 3g, core/audit/rules.py)."""
    if not any(
        p.item.stance is Stance.SUPPORTS and p.rests and p.rests.params.count_op is not None
        for p in parts
    ):
        return ""
    which = "This part" if len(parts) == 1 else "A part of the claim"
    return (
        f"<p class='rc-fine'>{which} is a count. Accept the {s.rec.noun} if it is one of those "
        "counted. Dismiss it if it is not, and the count leaves it out.</p>"
    )


def _closed(conn: sqlite3.Connection, s: _Shown, confirm: bool) -> str:
    """What stands where the choices would, while nothing can be recorded; "" when it can."""
    if not s.page.expert:
        return _name_first(s, "Enter your name to decide. It is recorded with every decision.")
    if confirm and s.page.busy:  # the app refuses it too (ui/app.py NEEDS_NO_JOB)
        return k.limit("Confirming this re-runs the verdicts, so it waits until the audit ends.")
    if confirm and _unfinished(conn):
        resume = f"<a href='{e(standing.HREF[standing.AUDIT])}'>Resume it</a>"
        return k.limit(
            f"The latest audit has not finished. {resume} before you confirm a contradiction."
        )
    return ""


def _unfinished(conn: sqlite3.Connection) -> bool:
    """The audit on screen has not finished, so the app re-runs no verdicts yet."""
    return pipeline.view_run(conn) != pipeline.last_run(conn)


def _name_first(s: _Shown, words: str) -> str:
    return f"<div class='rc-name'><p>{words}</p>{name_form(s.page, s.here)}</div>"


def _next(conn: sqlite3.Connection, s: _Shown, confirm: bool) -> str:
    """Where the button leads."""
    audit = f"Next: back to {s.name}. Its verdict waits for the full audit."
    if confirm and s.st.needs_audit:
        return audit
    if confirm:
        return f"This re-runs the verdicts, then takes you back to {s.name}."
    others = {x.record_id for x in standing.open_items(s.st)} - {s.rec.id}
    if others and needs_you(s.st):
        wait = "waits" if len(others) == 1 else "wait"
        return f"Next: back to {s.name}, where {k.count(len(others), 'more record')} {wait}."
    if s.st.needs_audit:
        return audit
    if s.page.busy or _unfinished(conn):
        return f"Next: back to {s.name}. The verdicts can be re-run once the audit has finished."
    if near := standing.near_misses(s.st):  # an answer there re-runs them
        return f"Next: back to {s.name}, with {near}."
    return f"Next: back to {s.name}, to re-run the verdicts."


def _settled(conn: sqlite3.Connection, s: _Shown) -> str:
    """The parts an expert decided, each with its own fold to change it."""
    said_above = not s.waiting and _alike(s.settled)
    out = []
    for p in s.settled:
        own = ""
        if not said_above:
            words, mark = _decision(p)
            own = f"<div class='rc-own'><p><b>{words}</b> <small>{mark}</small></p>"
            own += f"{_signed(p)}{_before(p)}</div>"
        out.append(_part(conn, s, p, own=own) + _change(s, p))
    return "".join(out)


def _change(s: _Shown, p: _Part) -> str:
    form = _Form(s, f"{CHANGE}:{p.item.id}")
    if s.page.expert:
        inside = s.page.form(
            "/evidence/decide",
            f"{form.bound()}<div class='part' role='radiogroup' aria-label='Your decision'>"
            f"{form.pick(p)}</div>{_counted(s, [p])}{form.why(REASON)}"
            "<p class='after'>Reopened, it waits for a decision again. Every decision stays "
            "listed here with its reason, name and time. The verdict changes only "
            f"{'with the next full audit' if s.st.needs_audit else 'when you re-run the verdicts'}"
            ".</p>",
            "rc-change",
            s.here,
        )
    else:
        inside = _name_first(s, "Enter your name to decide. It is recorded with every decision.")
    of = f" on part {s.number(p)}" if len(s.settled) > 1 else ""
    return _fold(f"Change this decision{of}", inside, bool(form.kept))


def _aside(conn: sqlite3.Connection, s: _Shown, parts: Sequence[_Part]) -> str:
    """Accept or dismiss a record the verdict does not read: labeled irrelevant, or from an
    earlier audit. In a fold, since it changes no verdict."""
    what = f"{_unused(s)} It is kept with your name and reason."
    if s.current:
        what = (
            "The verdict rules do not read a record labeled irrelevant, so a decision here does "
            f"not change {s.name}. It is kept with your name and reason."
        )
    if s.page.expert:
        form = _Form(s, ASIDE)
        rows = []
        for p in parts:
            pick = form.pick(p)
            if s.current:
                rows.append(_part(conn, s, p, pick))
            else:  # the card has the part's words above the fold
                group = "<div class='part' role='radiogroup' aria-label='Your decision'>"
                rows.append(f"{group}{pick}</div>")
        inside = s.page.form(
            "/evidence/decide",
            f"<p>{what}</p>{form.bound()}{''.join(rows)}"
            + form.why("Your reason, in one sentence"),
            "rc-change",
            s.here,
        )
    else:
        inside = _name_first(s, f"{what} Enter your name to decide.")
    title = "Accept or dismiss it anyway"
    if all(p.decided for p in parts):
        title = "Change this decision"
    elif s.current and s.asked:
        which = k.listed(f"part {s.number(p)}" for p in parts)
        title = f"Labeled irrelevant to {which}: accept or dismiss it anyway"
    return _fold(title, inside, bool(s.kept(ASIDE)))


def _fold(title: str, body: str, opened: bool = False) -> str:
    return f"<details{' open' if opened else ''}><summary>{title}</summary>{body}</details>"


# ---------------------------------------------------------------- flag a wrong label


def _flag_form(s: _Shown, asks: str, parts: Sequence[_Part], body: str) -> str:
    """The optional flag on a wrong label, kept once for each part that carries the label."""
    fields = _flag_fields(s.st.claim.id, F.WRONG_LABEL, s.st.run_id)
    return s.page.form("/flag/add", fields + _bound(s, asks, parts) + body, "rc-change", s.here)


def _all(parts: Sequence[_Part]) -> str:
    return "both parts" if len(parts) == 2 else f"all {len(parts)} parts"


def _aside_flag(s: _Shown) -> str:
    """What a record labeled irrelevant asks: if it matters, what its label should have been."""
    if not s.current:
        return ""  # a flag is kept only for a label of the audit on screen
    kinds = [ABOUT.get(p.rests.template_id, "") if p.rests else "" for p in s.parts]
    if len(kinds) > 1 and all(kinds) and len(set(kinds)) == len(kinds):
        about = f"For {'either' if len(kinds) == 2 else 'any'} part: {k.listed(kinds)}."
        if set(kinds) == {ABOUT["sender"], ABOUT["record_time"]}:
            about = "For either part: who sent the quoted message, and when."
    else:
        about = "; ".join(p.words for p in s.parts)
        about = f"For {'this part' if len(s.parts) == 1 else _all(s.parts)}: {about}"
    question = (
        "<p id='pf'>If it matters, the label is wrong. What should it be?"
        f"<small>{about}</small></p>"
    )
    if not s.page.expert:
        name = _name_first(s, "Enter your name to flag it. It is kept with every flag.")
        return f"<div class='part'>{question}</div>{name}"
    f = s.kept(FLAG)
    chosen = f.get("should_be", "")
    options = {v.value: STANCE_LABEL[v].capitalize() for v in Stance if v != Stance.IRRELEVANT}
    options[F.NOT_SURE] = "Not sure"
    pick = _pick("should_be", options, chosen, "rc-pick", focus=bool(f) and not chosen)
    missing = k.refused("Choose one of these.") if f and not chosen else ""
    times = f" It is kept once for each of the {len(s.parts)} parts." if len(s.parts) > 1 else ""
    return _flag_form(
        s,
        FLAG,
        s.parts,
        f"<div class='part' role='radiogroup' aria-labelledby='pf'>{question}{pick}{missing}</div>"
        "<div class='why'><label for='flag-note'>Note (optional)</label>"
        f"<textarea id='flag-note' name='note' rows='1' maxlength='{F.NOTE_MAX}'>"
        f"{e(f.get('note', ''))}</textarea><button type='submit'>Flag this label</button></div>"
        f"<p class='after'>{e(FLAG_HELP)}{times} To use this {s.rec.noun} now, name it in your "
        f"note when you confirm {s.name}'s verdict.</p>",
    )


def _flag_fold(s: _Shown) -> str:
    """The reason given with each label, and the form that flags a wrong one: optional, so it
    stands under everything the decision needs."""
    groups = _by_stance(s.parts)
    out, opened = [], False
    for n, (stance, parts) in enumerate(groups, 1):
        if len(groups) > 1:
            which = k.listed(f"part {s.number(p)}" for p in parts)
            out.append(f"<h3>Labeled {e(STANCE_LABEL[stance])}, for {which}</h3>")
        out.append(_rationales(s, parts))
        if not s.current:
            continue  # a flag is kept only for a label of the audit on screen
        if not s.page.expert:
            out.append("<p>To flag a wrong label, enter your name first.</p>")
            continue
        asks = f"{FLAG}:{stance.value}"
        f = s.kept(asks)
        opened = opened or bool(f)
        options = {F.NOT_SURE: "Not sure"}
        options |= {v.value: STANCE_LABEL[v].capitalize() for v in Stance if v != stance}
        pick = _pick("should_be", options, f.get("should_be") or F.NOT_SURE, "rc-pick")
        times = f" It is kept once for each of the {len(parts)} parts." if len(parts) > 1 else ""
        out.append(
            _flag_form(
                s,
                asks,
                parts,
                f"<p id='pf{n}'><b>If the label is wrong, it should be:</b></p>"
                f"<div role='radiogroup' aria-labelledby='pf{n}'>{pick}</div>"
                f"<div class='rc-line'><div class='f'><label for='fn{n}'>Note (optional)</label>"
                f"<input type='text' id='fn{n}' name='note' maxlength='{F.NOTE_MAX}' "
                f"value='{e(f.get('note', ''))}'></div>"
                "<button type='submit'>Flag this label</button></div>"
                f"<p class='rc-fine'>{e(FLAG_HELP)}{times}</p>",
            )
        )
    title = "Where the label comes from, and how to flag a wrong one"
    if not s.current:
        title = "Where the label comes from"
    return k.folds(k.fold(title, "".join(out), open=opened))


def _by_stance(parts: Iterable[_Part]) -> list[tuple[Stance, list[_Part]]]:
    groups: dict[Stance, list[_Part]] = {}
    for p in parts:
        groups.setdefault(p.item.stance, []).append(p)
    return list(groups.items())


def _rationales(s: _Shown, parts: Sequence[_Part]) -> str:
    """The reason a model gave with its label: a model's text, tier inferred."""
    given: dict[str, list[_Part]] = {}
    for p in parts:
        words = "The reason given with the label is withheld: the note above the form says why."
        if p.withheld is None:
            text = e(forwarded.shown_rationale(p.item.rationale))
            words = f"The reason given with the label (tier: inferred): “{text}”"
        given.setdefault(words, []).append(p)
    if len(given) == 1:
        return f"<p>{next(iter(given))}</p>"
    return "".join(
        f"<p>For {k.listed(f'part {s.number(p)}' for p in of)}. {words}</p>"
        for words, of in given.items()
    )


# ---------------------------------------------------------------- what the record shows


def _did(rec: _Record) -> str:
    """What the record's direction says happened, before a time: "Sent", "Received", "Placed"."""
    sent = {"outgoing": "Sent", "incoming": "Received"}
    if rec.noun == "call":
        sent = {"outgoing": "Placed", "incoming": "Received", "missed": "Missed"}
    return sent.get(rec.way, "Dated")


def _shows(conn: sqlite3.Connection, s: _Shown, p: _Part) -> str:
    """What the record shows for one part, as a sentence worked out from stored values; "" where
    they do not settle it. It says what the record is, never that the part is true. A copy
    carried in another message settles nothing: who first wrote it, and when, is not recorded.
    Nor does a record with a caution of its own, which says what is not known of it."""
    a, rec = p.rests, s.rec
    if a is None or not rec.held or s.caution or rec.noun not in ("message", "call"):
        return ""
    if a.template_id == ("caller" if rec.noun == "call" else "sender"):
        return _shows_sender(s, a)
    if a.template_id == "record_time":
        return _shows_time(rec)
    if a.template_id in ("message_count", "no_contact"):
        return _shows_counted(conn, rec, a)
    return ""


def _shows_sender(s: _Shown, a: Assumption) -> str:
    rec, people = s.rec, s.people
    verb = "Placed" if rec.noun == "call" else "Sent"
    if not rec.sender:
        return f"Which account {verb.lower()} it is not known."
    acc = people.accounts[rec.sender]
    ident = value(acc.identifier)
    if not acc.phone:
        return f"{verb} from {ident}. {people.tie(rec.sender)}"
    which = f" {ident}" if a.params.account_ids else ""
    out = f"{verb} from this phone's own account{which}, {people.used(acc.phone)}."
    if acc.phone in people.owners:
        out += " Whose phone it is does not say who used it."
    return out


def _shows_time(rec: _Record) -> str:
    day, at = _day_of(rec.row.local), rec.at
    if day is None or at is None:
        return "The file gives it no usable time."
    out = f"{_did(rec)} {screen_records.when(rec.row.local)}"
    out += f", {_length(rec.seconds)} long." if rec.seconds else "."
    # An export that prints UTC can print the day before or after. Said here, so that the date
    # printed in the file is not taken for a mistake.
    if rec.raw and rec.offset == 0 and at.date() != day and not epoch_note(rec.raw, rec.utc):
        way = "already" if at.date() > day else "still"
        out += f" The file prints the same moment in UTC, {way} {_short(at.date())}: {q(rec.raw)}."
    return out


def _shows_counted(conn: sqlite3.Connection, rec: _Record, a: Assumption) -> str:
    """Whether the record falls inside the dates a count names, and runs between its two sides:
    both as the check reads them (core/audit/checks)."""
    if rec.at is None or a.params.window is None:
        return ""
    bits = []
    if in_window(rec.at, a.params.window):
        bits.append("inside these dates")
    elif about_a_day.record_note(a.params.window, rec.at) is None:  # else it says how far
        bits.append("outside these dates")
    data = CaseData(conn)
    sides = [data.account_ids(party.keys) for party in parties(data, a.params)]
    if len(sides) == 2:
        (one, two), to = sides, set(rec.to)
        if (rec.sender in one and to & two) or (rec.sender in two and to & one):
            people = len(a.params.person_ids) == 2
            bits.append(f"between these two {'people' if people else 'accounts'}")
    where = f", {' and '.join(bits)}" if bits else ""
    return f"{_did(rec)} {screen_records.when(rec.row.local)}{where}."


TWO_LENGTHS = (
    "The record writes two different lengths<small>Which one is right is not known: open the "
    "record in the tool that made the export</small>"
)


def _length(seconds: int) -> str:
    """ "42 s", "3 min 38 s", "1 h 2 min"."""
    minutes, rest = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    given = [f"{n} {unit}" for n, unit in ((hours, "h"), (minutes, "min"), (rest, "s")) if n]
    return " ".join(given) or "0 s"


# ---------------------------------------------------------------- the conversation


@dataclass(frozen=True)
class _Marks:
    """What the document and the exhibits do with each message (core/selection/audit.py), by
    message id. Ids, places and labels only: no message's text."""

    quoted: dict[str, tuple[tuple[str, bool], ...]]  # "paragraph 6" as HTML, placed for certain
    spans: dict[str, tuple[tuple[int, int], ...]]  # the words the paragraphs quote
    exhibits: dict[str, tuple[tuple[str, str, bool], ...]]  # exhibit id, its name, placed
    left_out: frozenset[str]  # in an exchange a paragraph quotes from, and quoted by none
    tagged: frozenset[str]  # tagged in the file by whoever made it


# The marks of the last few cases read. Finding them reads every message of a case, so they are
# kept until the audit log names a change they could rest on, and dropped when a case locks.
_KEPT: OrderedDict[tuple[str, str], _Marks] = OrderedDict()
encryption.on_lock(_KEPT.clear)
# what the log names that touches no message, document or exhibit
_NO_CHANGE = (activity.VIEW, "evidence.decide", F.ADD, F.WITHDRAW, W.ACTION)


def _marks(conn: sqlite3.Connection) -> _Marks:
    path = next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"), "")
    newest = conn.execute(
        "SELECT hash FROM audit_log WHERE action NOT IN (?, ?, ?, ?, ?) ORDER BY seq DESC LIMIT 1",
        _NO_CHANGE,
    ).fetchone()
    if not path or newest is None:
        return _read_marks(conn)
    kept = (path, newest[0])
    if kept not in _KEPT:
        _KEPT[kept] = _read_marks(conn)
        while len(_KEPT) > 4:
            _KEPT.popitem(last=False)
    _KEPT.move_to_end(kept)
    return _KEPT[kept]


def _read_marks(conn: sqlite3.Connection) -> _Marks:
    audit = selection_audit(conn)
    quoted: dict[str, dict[str, bool]] = {}
    exhibits: dict[str, dict[tuple[str, str], bool]] = {}
    spans: dict[str, set[tuple[int, int]]] = {}
    left: set[str] = set()
    for u in audit.units:
        if u.kind == "tags":
            continue
        for passage in u.passages if u.kind == "document" else ():
            left.update(passage.left_out_ids)
        for lookup in u.lookups:
            placed = {place.record_id: place.spans for place in lookup.places}
            for rid in dict.fromkeys([*placed, *lookup.hits]):
                if u.kind == "exhibit":
                    of, name = exhibits.setdefault(rid, {}), (u.id, exhibit_name(u.label))
                else:
                    of, name = quoted.setdefault(rid, {}), f"paragraph {value(u.label.lstrip('¶'))}"
                    name += f" of {q(u.title)}" if u.title else ""
                    spans.setdefault(rid, set()).update(placed.get(rid, ()))
                of[name] = of.get(name, False) or rid in placed
    return _Marks(
        quoted={rid: tuple(of.items()) for rid, of in quoted.items()},
        spans={rid: _joined(found) for rid, found in spans.items() if found},
        exhibits={
            rid: tuple((eid, name, sure) for (eid, name), sure in of.items())
            for rid, of in exhibits.items()
        },
        left_out=frozenset(left.difference(quoted)),
        tagged=frozenset(audit.tagged_ids),
    )


def _joined(spans: Iterable[tuple[int, int]]) -> tuple[tuple[int, int], ...]:
    """Spans of one text in order, those that meet or overlap as one."""
    out: list[tuple[int, int]] = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(b, out[-1][1]))
        else:
            out.append((a, b))
    return tuple(out)


@dataclass(frozen=True)
class _Talk:
    """What the rows of a conversation are drawn from, read once for all of them."""

    s: _Shown
    target: str  # the message in question; a call's own id beside a call
    lines: dict[str, Line]
    at: dict[str, datetime | None]  # message id -> its time
    senders: dict[str, str | None]  # message id -> the account that sent it
    to: dict[str, tuple[str, ...]]  # an outgoing message -> whom it went to, where not plain
    files: dict[str, list[str]]
    marks: _Marks
    people: _People
    many: bool  # more than two people: every row gives its sender's names
    places: dict[str, str]  # message id -> its conversation, when the rows are of several

    @property
    def timed(self) -> bool:
        """Some row shows a time, so the page says how to read one."""
        return any(screen_records.reading(ln.local) for ln in self.lines.values())

    def day(self, mid: str) -> date | None:
        return _day_of(self.lines[mid].local) if self.at.get(mid) is not None else None


def _read_talk(
    conn: sqlite3.Connection,
    s: _Shown,
    drawn: Sequence[str],
    at: dict[str, datetime | None],
    also: Sequence[str] = (),
    many: bool = False,
    places: dict[str, str] | None = None,
) -> _Talk:
    """drawn: the messages the rows show. also: messages read only for the days they fall on."""
    senders = dict(
        _each(conn, "SELECT id, sender_account_id FROM messages WHERE id IN ({})", drawn)
    )
    sent: dict[str, list[str]] = {}
    if many or places:  # else it went to the one other account of the conversation
        for mid, aid in _each(
            conn,
            "SELECT r.message_id, r.account_id FROM message_recipients r"
            " JOIN messages m ON m.id = r.message_id"
            " WHERE m.direction = 'outgoing' AND m.id IN ({}) ORDER BY r.account_id",
            drawn,
        ):
            sent.setdefault(mid, []).append(aid)
    others = {a for a in s.members if not s.people.accounts[a].phone}
    to = {mid: tuple(ids) for mid, ids in sent.items() if set(ids) != others}
    people = s.people
    seen = [a for a in senders.values() if a] + [a for ids in to.values() for a in ids]
    if any(a not in people.accounts for a in seen):  # a call's neighbours
        people = _people(conn, s.sources, [*people.accounts, *seen], {})
    read = screen_records._lines(conn, list(dict.fromkeys([*drawn, *also])), s.sources)
    return _Talk(
        s=s,
        target=s.rec.message or s.rec.id,
        lines={ln.record_id: ln for ln in read},
        at=at,
        senders=senders,
        to=to,
        files=_files(conn, drawn),
        marks=_marks(conn),
        people=people,
        many=many,
        places=places or {},
    )


def _talk(conn: sqlite3.Connection, s: _Shown) -> str:
    """The record in its conversation; for a call, the messages around it. "" when the case has
    neither to show: a contact, or a call with no message near it."""
    if s.rec.noun == "call":
        return _around_call(conn, s)
    order = context_ids(conn, s.rec.message, WHOLE, include_target=True) if s.rec.message else ()
    if not order:
        return ""
    usable, source_id = s.sources.usable, s.rec.row.source_id
    at = {
        mid: usable(source_id, _at(ts))
        for mid, ts in conn.execute(
            "SELECT id, ts_utc FROM messages WHERE thread_id ="
            " (SELECT thread_id FROM messages WHERE id = ?)",
            (s.rec.message,),
        )
    }
    n = order.index(s.rec.message)
    first, last = max(0, n - NEAR), n + 1 + NEAR
    drawn = order[max(0, first - DRAWN) : last + DRAWN]
    timed = _timed(order, at)
    ends = [m for part in (timed, _timed(order[last:], at)) if part for m in (part[0], part[-1])]
    t = _read_talk(conn, s, drawn, at, ends, many=len(s.members) > 2)
    if first and t.day(order[first - 1]) == t.day(order[first]) != t.day(order[first + 1]):
        first += 1  # the one message left of a day that folds goes with its day
    before, near, after = order[:first], order[first:last], order[last:]
    out = [_talk_head(conn, t, order, timed, any(_out(t.lines[m]) for m in drawn))]
    if before:
        listed = before[-DRAWN:]
        rows = _unlisted(before, listed, "before") + _rows(t, listed, None)
        out.append(_more(t, "earlier", before, rows))
    out.append(_rows(t, near, before[-1] if before else None))
    if after:
        listed = after[:DRAWN]
        rows = _rows(t, listed, near[-1]) + _unlisted(after, listed, "after")
        out.append(_more(t, "later", after, rows))
    out.append(_talk_foot(conn, t, lone=len(order) == 1))
    many = " cv-many" if t.many else ""
    return f"<section class='cv rc-conv{many}' aria-labelledby='talk'>{''.join(out)}</section>"


def _timed(ids: Sequence[str], at: Mapping[str, datetime | None]) -> list[str]:
    return [m for m in ids if at.get(m) is not None]


def _out(ln: Line) -> bool:
    return ln.direction == "outgoing"


def _more(t: _Talk, way: str, ids: Sequence[str], rows: str) -> str:
    """The rest of the conversation on one side of the record, folded. Its title counts and
    dates every message there: "6 earlier messages, Feb 20 to Feb 27, 2026"."""
    timed, target = _timed(ids, t.at), t.at.get(t.target) is not None
    untimed = len(ids) - len(timed)
    if timed:
        words = k.count(len(timed), f"{way} message" if target else "message with a time")
        words = words if target or len(timed) == 1 else f"{len(timed):,} messages with a time"
        words += _span(t.day(timed[0]), t.day(timed[-1]))
        words += f", and {untimed:,} with no usable time" if untimed else ""
    elif target:
        words = k.count(untimed, "message with no usable time", "messages with no usable time")
    else:
        side = "before" if way == "earlier" else "after"
        words = k.count(untimed, f"message listed {side} it", f"messages listed {side} it")
    cls = "cv-more after" if way == "later" else "cv-more"
    return f"<details class='{cls}'><summary>{words}</summary>{rows}</details>"


def _unlisted(every: Sequence[str], listed: Sequence[str], way: str) -> str:
    """A fold lists the messages nearest the record; the ones it leaves out are counted."""
    left = len(every) - len(listed)
    if not left:
        return ""
    return (
        f"<p class='rc-left'>The nearest {len(listed)} are listed. The file holds {left:,} more "
        f"{way} them in this conversation.</p>"
    )


def _day_of(local: str) -> date | None:
    """The day a record falls on, on its phone's clock; None when no time was read."""
    return date.fromisoformat(local[:10]) if screen_records.reading(local) else None


def _short(day: date) -> str:
    return f"{screen_records.MONTHS[day.month - 1]} {day.day}"


def _span(first: date | None, last: date | None) -> str:
    """ ", Feb 20, 2026", ", Feb 20 to Mar 28, 2026", ", Dec 30, 2025 to Jan 2, 2026"."""
    if first is None or last is None:
        return ""
    if first == last:
        return f", {_short(first)}, {first.year}"
    year = "" if first.year == last.year else f", {first.year}"
    return f", {_short(first)}{year} to {_short(last)}, {last.year}"


def _talk_head(
    conn: sqlite3.Connection, t: _Talk, order: Sequence[str], timed: Sequence[str], dark: bool
) -> str:
    """What the conversation is, who is in it, how much of it the file holds, and how to read
    its colors and its times."""
    s = t.s
    app, title, phone = conn.execute(
        "SELECT t.app, t.title, t.device_id FROM threads t JOIN messages m ON m.thread_id = t.id"
        " WHERE m.id = ?",
        (order[0],),
    ).fetchone()
    held = f"{k.count(len(order), 'message')} in {s.file}"
    if len(order) == 1:
        held = f"The only message {s.file} holds in this conversation"
    if timed:
        held += _span(t.day(timed[0]), t.day(timed[-1]))
    return (
        f"<header class='cv-head'><h2 id='talk'>{value(app)} conversation"
        f"{f' {q(title)}' if title else ''}</h2><p>{_members(s)}{held}</p>{_everyone(s)}"
        f"{_key(t, phone or '', dark)}</header>"
    )


def _key(t: _Talk, phone: str, dark: bool) -> str:
    """How to read the rows: their colors, and the clock their times are on."""
    out = "<span><i class='sw'></i>Dark: sent by this phone's own account</span>" if dark else ""
    if t.timed:
        zone = t.s.sources.zones.get(phone)
        times = "Times: UTC, since the phone's time zone is not known"
        if zone is not None:
            times = f"Times: this phone's local time, <b>{e(zone.key)}</b>"
        out += f"<span>{times}</span>"
    return f"<p class='cv-key'>{out}</p>" if out else ""


def _members(s: _Shown) -> str:
    """Who is in the conversation: its accounts, or this phone's own and how many others."""
    who, people = list(s.members), s.people
    if not who:
        return ""
    named = [people.told(a, strong=True) for a in who]
    if len(who) > NAMED:
        own = [a for a in who if people.accounts[a].phone]
        named = [*named[: len(own)], f"{len(who) - len(own):,} other accounts"]
    return f"{'Between' if len(named) > 1 else 'With'} {k.listed(named)}<br>"


def _everyone(s: _Shown) -> str:
    """The members of a large conversation, in a fold of its head."""
    if len(s.members) <= NAMED:
        return ""
    others = [a for a in s.members if not s.people.accounts[a].phone]
    rows = "".join(f"<li>{s.people.told(a)}</li>" for a in others)
    summary = f"The {len(others):,} other accounts"
    return (
        f"<details class='rc-who'><summary>{summary}</summary>"
        f"<ul class='rc-names' tabindex='0'>{rows}</ul></details>"
    )


def _day_words(day: date | None) -> str:
    if day is None:
        return "No usable time"
    return f"{WEEKDAYS[day.weekday()]}, {_short(day)}, {day.year}"


def _rows(t: _Talk, ids: Sequence[str], above: str | None, gaps: bool = True) -> str:
    """Messages under a heading for each day, which says how long after the message above it the
    day begins. above: the message before these, drawn in the block before them."""
    out = []
    for day, of in groupby(ids, key=t.day):
        mids, gap = list(of), ""
        now, then = t.at.get(mids[0]), t.at.get(above or "")
        if gaps and day is not None and now and then and t.day(above or "") != day:
            since = gap_text((now - then).total_seconds())
            gap = f" <span>{since} after the message above</span>"
        rows = "".join(_message(t, m) for m in mids)
        out.append(f"<h3 class='cv-day'>{_day_words(day)}{gap}</h3><ol role='list'>{rows}</ol>")
        above = mids[-1]
    return "".join(out)


def _sender(t: _Talk, ln: Line, target: bool) -> str:
    """Who sent a message, as its row says it. The record in question and every row of a group
    also give the names the file has for the account; a name printed on the message's own row
    is given as that."""
    aid = t.senders.get(ln.record_id)
    acc = t.people.accounts.get(aid or "")
    who, small = "Sender not known", []
    if acc is not None and acc.phone:
        who = "This phone"
        small = [value(acc.identifier), t.people.called(aid or "")] if target else []
    elif acc is not None:
        who = value(acc.identifier)
        small = [q(n) for n in acc.names] if target or t.many else []
    if to := t.to.get(ln.record_id):
        short = len(to) <= NAMED  # else the row's fold lists them
        small.append(f"to {_accounts(t.people, to) if short else k.count(len(to), 'account')}")
    if ln.shown_as:
        small.append(f"shown as {q(ln.shown_as)}")
    follows = acc is not None and ln.direction == ("outgoing" if acc.phone else "incoming")
    if not follows and ln.record_id.startswith("msg:"):  # a call's words say its direction
        small.append(e(screen_records.way_words(ln.direction)))
    more = ", ".join(x for x in small if x)
    return f"<span class='w'>{who}{f'<small>{more}</small>' if more else ''}</span>"


def _accounts(people: _People, ids: Iterable[str]) -> str:
    return ", ".join(value(people.accounts[a].identifier) for a in ids)


def _clock(local: str) -> str:
    r = screen_records.reading(local)
    return f"<span class='t' title='{e(local)}'>{e(r.clock) if r else 'No time'}</span>"


def _message(t: _Talk, mid: str) -> str:
    """One message: its time, who sent it, its words, what marks it, and its row in the file."""
    ln, target = t.lines[mid], mid == t.target
    words = highlighted(ln.body, t.marks.spans.get(mid, ())) if ln.body.strip() else ""
    marks = "".join(f"<span{' class=me' if me else ''}>{x}</span>" for x, me in _on(t, ln, target))
    cls = " ".join(
        x
        for x, on in (
            ("cv-m", True),
            ("out", _out(ln)),
            ("left", mid in t.marks.left_out),
            ("target", target),
        )
        if on
    )
    here = " id='this' aria-current='true'" if target else ""
    return (
        f"<li class='{cls}'{here}>{_clock(ln.local)}{_sender(t, ln, target)}"
        f"<div class='b'>{_body(words, t.files.get(mid, ()), 'x')}"
        f"{f"<div class='g'>{marks}</div>" if marks else ''}</div>{_place(t, ln)}</li>"
    )


def _on(t: _Talk, ln: Line, target: bool) -> list[tuple[str, bool]]:
    """What marks a message, and whether it is the mark of the record in question: that it is
    the record and how an expert decided it, what quotes it or leaves it out, that its words may
    be another's, and, beside a call, the conversation it is from."""
    mid, s = ln.record_id, t.s
    out = []
    if target:
        its = "This record is its attachment" if s.rec.noun == "attachment" else "This record"
        out.append((icon("pin") + its, True))
        if s.settled and not s.waiting and _alike(s.settled):
            out.append((_decision(s.settled[0])[1], False))
    for name, sure in t.marks.quoted.get(mid, ()):
        out.append((f"{'Quoted in' if sure else 'May be quoted in'} {name}", False))
    if mid in t.marks.left_out:
        out.append(("Not quoted", False))
    for _id, name, sure in t.marks.exhibits.get(mid, ()):
        out.append((f"{'In' if sure else 'May be in'} {name}", False))
    if target and s.caution:
        out.append((s.caution, False))
    elif mid in s.copied:
        words = forwarded.copy_label(ln.locator) or COPIED.get(s.copied[mid], "")
        out.append((e(words), False))
    in_caution = target and s.rec.noun == "message"  # an attachment's caution is the file's own
    if not in_caution and (two := screen_records.two_texts(ln.body, mid in t.marks.spans)):
        out.append((e(two), False))
    if mid in t.places:
        out.append((t.places[mid], False))
    return out


def _place(t: _Talk, ln: Line) -> str:
    """Where a record stands in its file, and its values as the file holds them."""
    m = screen_records._SHEET_ROW.match(ln.locator)
    rowed = t.s.sources.sheet(ln.source_id, ln.locator) is not None and m is not None
    title = f"row {e(m['row'])}" if m and rowed else "in the file"
    printed = f"{q(ln.raw)}{e(ln.raw_note)}" if ln.raw else "not given"
    pairs = [("UTC", e(ln.utc)), ("As printed", printed)]
    if ln.record_id in t.to:
        pairs.append(("Sent to", _accounts(t.people, t.to[ln.record_id])))
    if not rowed:
        pairs.append(("Place", e(ln.locator)))
    pairs.append(("Record id", e(ln.record_id)))
    rows = "".join(f"<dt>{name}</dt><dd>{what}</dd>" for name, what in pairs)
    return f"<details><summary>{title}</summary><dl>{rows}</dl></details>"


def _talk_foot(conn: sqlite3.Connection, t: _Talk, lone: bool = False) -> str:
    """The tier of the rows, how to read their times and row numbers, and what the file can
    leave out: always in view."""
    s = t.s
    sheet = None
    if s.rec.noun != "call":  # its neighbours are in another sheet
        sheet = s.sources.sheet(s.item.ref.source_id, s.item.ref.locator)
    read = f"<b>observed</b> Every message is read straight from {s.file}"
    read += f", {q(sheet)} sheet." if sheet else "."
    read += _how(s, t.timed)
    if lone:
        read += " Others may exist that the file does not hold."
    limit = f"<p class='k-limit'>{icon('info')}<span>{_coverage(conn, s)}</span></p>"
    return f"<div class='cv-foot k-read'><p>{read}</p>{limit}</div>"


def _how(s: _Shown, timed: bool) -> str:
    """How to read the times and the row numbers on the page, as sentences that follow others;
    nothing for what it does not show."""
    out = ""
    if timed and s.sources.zones.get(s.rec.phone) is not None:
        out += " Local times are derived from UTC and the phone's time zone."
    if s.sources.excel([s.item.ref.source_id]):
        out += " A row number is the spreadsheet's own, not the report's # column."
    return out


def _coverage(conn: sqlite3.Connection, s: _Shown) -> str:
    """What a message missing from the file can mean, and what it cannot."""
    row = conn.execute(
        "SELECT fidelity FROM sources WHERE id = ?", (s.item.ref.source_id,)
    ).fetchone()
    if row is not None and row[0] == Fidelity.CURATED_REPORT:
        return (
            f"{s.file} is a curated report: whoever made it chose which records went in, so a "
            "message missing here may have been left out."
        )
    if row is not None and row[0] == Fidelity.FULL_EXTRACTION:
        return (
            f"{s.file} is recorded as a full extraction. A message missing here was not in what "
            "it read, which does not say that it was never sent."
        )
    return (
        f"Nothing says whether {s.file} holds every record of the phone, so a message missing "
        "here may have been left out."
    )


def _around_call(conn: sqlite3.Connection, s: _Shown) -> str:
    """The messages nearest a call in the same file, with the call in its place among them. They
    are from several conversations, so each row names its own and no gap is told between them."""
    rec = s.rec
    near = list(context_ids(conn, rec.id, NEAR))
    if not near:
        return ""
    usable, source_id = s.sources.usable, rec.row.source_id  # the messages are of its file
    known = screen_records._of_messages(conn, near)
    talks = len({v[0] for v in known.values()})
    places = {
        mid: f"In the {value(app)} conversation {screen_records.titled(title)}"
        for mid, (_thread, app, title, _name, _phone) in known.items()
    }
    at = {
        mid: usable(source_id, _at(ts))
        for mid, ts in _each(conn, "SELECT id, ts_utc FROM messages WHERE id IN ({})", near)
    }
    t = _read_talk(conn, s, near, at, places=places)
    dark = any(_out(ln) for ln in t.lines.values())
    call = Line(
        record_id=rec.id,
        source_id=rec.row.source_id,
        locator=rec.row.locator,
        sender="",
        shown_as=None,
        direction=rec.way,
        utc=k.utc(rec.utc) if rec.at else "time unknown",
        local=rec.row.local,
        raw=rec.raw,
        body=rec.words,
        tier=s.item.tier,
        raw_note=epoch_note(rec.raw, rec.stored),
    )
    t = replace(
        t,
        lines=t.lines | {rec.id: call},
        at=at | {rec.id: rec.at},
        senders=t.senders | {rec.id: rec.sender},
    )
    earlier = sum(1 for m in near if rec.at and (when := at.get(m)) and when < rec.at)
    rows = _rows(t, [*near[:earlier], rec.id, *near[earlier:]], None, gaps=False)
    apart = " They are not one conversation." if talks > 1 else ""
    return (
        "<section class='cv rc-conv' aria-labelledby='talk'><header class='cv-head'>"
        "<h2 id='talk'>Messages around this call</h2>"
        f"<p>{k.count(len(near), 'message')} near this call in {s.file}, from "
        f"{k.count(talks, 'conversation')}, listed by time.{apart}</p>"
        f"{_key(t, rec.phone, dark)}</header>{rows}{_talk_foot(conn, t)}</section>"
    )


# ---------------------------------------------------------------- what is known of the record


def _about(conn: sqlite3.Connection, s: _Shown, alone: bool) -> str:
    """The facts of the record. alone: no conversation stands beside them, and this says why."""
    rec = s.rec
    facts: list[tuple[str, str]] = []
    if rec.phone:
        used = (
            f"Used by {s.people.owners[rec.phone]}, by the phone-owner stipulation"
            if rec.phone in s.people.owners
            else "No phone-owner stipulation says whose phone it is. "
            f"<a href='{e(standing.HREF[standing.PHONES])}'>Who used each phone</a>"
        )
        facts.append(("Phone", f"{s.people.labels.get(rec.phone, '')}<small>{used}</small>"))
    facts += _sides(s)
    facts += rec.extra
    facts.append(("In the file", _filed(conn, s)))
    facts += _quoted(conn, s)
    facts.append(("Label", _label(conn, s)))
    facts.append(("Other claims", _others(conn, s)))
    why = how = ""
    if alone:
        why = {
            "contact": "A contact has no conversation, and Mabillon reads no time for it.",
            "call": f"{s.file} holds no message near this call. {_coverage(conn, s)}",
        }.get(rec.noun, "The case holds no conversation for this record.")
        why, how = k.limit(why), _how(s, bool(screen_records.reading(rec.row.local)))
    how = f"<p class='rc-fine'>{how.strip()}</p>" if how else ""
    return (
        f"<section class='rc-about' aria-labelledby='about'><h2 id='about'>About this {rec.noun}"
        f"</h2>{why}{k.facts(facts)}{how}{_flag_fold(s) if s.asked else ''}</section>"
    )


def _sides(s: _Shown) -> list[tuple[str, str]]:
    """Who sent the record to this phone or whom it went to, and the person an expert tied to
    that account."""
    rec = s.rec
    sender = [rec.sender] if rec.sender else []
    if rec.noun == "call":
        length = _length(rec.seconds) if rec.seconds is not None else "Not given"
        length = TWO_LENGTHS if rec.two_lengths else length
        return [("From", _side(s, sender)), ("To", _side(s, rec.to)), ("Length", length)]
    if not rec.message:
        return []
    out = [("Sent by", _side(s, sender)), ("Sent to", _side(s, rec.to))]
    return {"outgoing": out[1:], "incoming": out[:1]}.get(rec.way, out)


def _side(s: _Shown, ids: Sequence[str]) -> str:
    if not ids:  # the file names none, or more than one, or its words were not read
        return "Not known<small>Mabillon could not read it from the file</small>"
    if len(ids) > 1:
        return k.term(k.count(len(ids), "account"), _accounts(s.people, ids))
    acc, called = s.people.accounts[ids[0]], s.people.called(ids[0])
    line = value(acc.identifier) + (f", {called}" if called else "")
    if acc.phone:
        return f"{line}<small>This phone's own account</small>"
    tie = f"{s.people.tie(ids[0])} <a href='/identities'>People and accounts</a>"
    return f"{line}<small>{tie}</small>"


def _filed(conn: sqlite3.Connection, s: _Shown) -> str:
    """The record's place in its file, and its values as the file holds them."""
    rec, src, loc = s.rec, s.item.ref.source_id, s.item.ref.locator
    sheet, m = s.sources.sheet(src, loc), screen_records._SHEET_ROW.match(loc)
    place = f"{s.file}, at <span class='mono'>{e(loc)}</span>"
    if sheet and m:
        place = f"{s.file}, {q(sheet)} sheet, row {e(m['row'])}"
    lines = []
    if not rec.held:
        lines.append("The case no longer holds this record")
    elif rec.noun != "contact":
        lead = "Its message: " if rec.noun == "attachment" else ""
        time = "no usable time" if rec.raw else "no time given"
        lines.append(lead + (e(k.utc(rec.utc)) if rec.at else time))
        if rec.raw:
            lines.append(f"Printed {q(rec.raw)}{e(epoch_note(rec.raw, rec.stored))}")
        elif rec.at:
            lines.append("The time as the file prints it is not kept")
        # the service or the kind of call the checks read, with the source's own word for it
        side = _side_note(conn, rec.id, "kind" if rec.noun == "call" else "service")
        if side:
            lines.append(f"S{side.removeprefix('; s')}")
    lines.append(f"Record id {e(rec.id)}")
    if rec.noun == "attachment" and rec.message:
        lines.append(f"Its message's record id {e(rec.message)}")
    checked = tested.for_source(conn, src)
    if checked is not None and not checked.tested:
        lines.append("Untested export format: check it against the source tool.")
    return place + "".join(f"<small>{x[:1].upper()}{x[1:]}</small>" for x in lines)


def _quoted(conn: sqlite3.Connection, s: _Shown) -> list[tuple[str, str]]:
    """What the document and the exhibits do with the message, each with its page; nothing for a
    message they leave alone."""
    rid = s.rec.id
    if s.rec.noun != "message" or not s.rec.held:
        return []
    marks = _marks(conn)
    names = [name for name, sure in marks.quoted.get(rid, ()) if sure]
    perhaps = [name for name, sure in marks.quoted.get(rid, ()) if not sure]
    links, small = [], []
    if names:
        words = k.listed(names)
        words += "" if " of " in words else " of the document"
        links.append(f"<a href='{e(link('/selection/context', id=rid))}'>P{words[1:]}</a>")
    for exhibit, name, sure in marks.exhibits.get(rid, ()):
        if sure:
            links.append(f"<a href='{e(link('/exhibit', id=exhibit))}'>{name}</a>")
        else:
            perhaps.append(name)
    if perhaps:
        small.append(f"May {'also ' if links else ''}be in {k.listed(perhaps)}")
    if rid in marks.tagged:
        small.append(f"Tagged in {s.file} by whoever made that report")
    if not links and not small:
        return []
    words = ", and ".join(links) if len(links) == 2 else k.listed(links)
    return [("Quoted in", words + "".join(f"<small>{x}</small>" for x in small))]


def _label(conn: sqlite3.Connection, s: _Shown) -> str:
    """The label each part's item carries, which model gave it, and the marks on it."""
    groups = _by_stance(s.parts)
    if len(groups) == 1:
        words = e(STANCE_LABEL[groups[0][0]])
        words += f", for {_all(s.parts)}" if len(s.parts) > 1 else ""
    else:
        words = "; ".join(
            f"{e(STANCE_LABEL[stance])}, for {k.listed(f'part {s.number(p)}' for p in parts)}"
            for stance, parts in groups
        )
    if s.waiting:
        words += ". A proposal until you decide."
    by = dict.fromkeys(labelled_by(conn, p.item.model_run_id) for p in s.parts)
    lines = [f"{e(x)}." for x in by]
    if not s.asked:  # no fold on this page holds the reason, so it stands with the label
        texts = [forwarded.shown_rationale(p.item.rationale) for p in s.parts if not p.withheld]
        for text in dict.fromkeys(texts):
            lines.append(f"The reason given with it (inferred): “{e(text)}”")
        lines = [" ".join(lines)]
    flagged = {f.evidence_id for f in F.active_flags(conn, s.st.claim.id)}
    found = challenge.found_items(conn, pipeline.view_run(conn)) if s.current else frozenset()
    for mark, on in (
        ("Flagged by you", [p for p in s.parts if p.item.id in flagged]),
        ("Needs expert review", [p for p in s.parts if p.withheld is not None]),
        (e(challenge.FOUND_MARK.capitalize()), [p for p in s.parts if p.item.id in found]),
    ):
        if on:
            which = f", for {k.listed(f'part {s.number(p)}' for p in on)}"
            lines.append(f"<b>{mark}{which if len(on) < len(s.parts) else ''}</b>")
    return words + "".join(f"<small>{x}</small>" for x in lines)


def _others(conn: sqlite3.Connection, s: _Shown) -> str:
    """What the other claims of the audit on screen do with this record, the strongest use of it
    first."""
    run = pipeline.view_run(conn) or {}
    manifest = run.get("manifest", {})
    counted = {r[0] for r in conn.execute("SELECT id FROM claims WHERE status != 'removed'")}
    counted.discard(s.st.claim.id)
    uses: dict[str, tuple[int, str]] = {}  # claim id -> its strongest use of the record
    for eid, stance, cid, kind, status in conn.execute(
        "SELECT i.id, i.stance, a.claim_id, r.reviewer_kind, r.status FROM evidence_items i"
        " JOIN assumptions a ON a.id = i.assumption_id LEFT JOIN evidence_reviews r"
        " ON r.evidence_id = i.id AND r.seq ="
        " (SELECT MAX(seq) FROM evidence_reviews WHERE evidence_id = i.id)"
        " WHERE i.record_id = ?",
        (s.rec.id,),
    ):
        if cid in counted and eid in manifest.get(cid, {}).get("evidence", ()):
            use = _use(Stance(stance), kind or "", status or "open")
            uses[cid] = min(use, uses.get(cid, use))
    lines = _checked(conn, s.rec.id, run, counted)
    for use in sorted(set(uses.values())):
        claims = sorted((cid for cid, of in uses.items() if of == use), key=claim_sort_key)
        lines.append((use[0], f"{use[1]} {k.listed(e(n) for n in claim_names(conn, claims))}"))
    words = [x for _, x in sorted(lines, key=lambda line: line[0])]
    if not words:
        return "None in this audit"
    return words[0] + (f"<small>{'. '.join(words[1:])}</small>" if words[1:] else "")


def _use(stance: Stance, kind: str, status: str) -> tuple[int, str]:
    """(how strongly a claim uses the record, 1 first; the words that end in the claim's name)."""
    if stance is Stance.IRRELEVANT:
        return 9, "Labeled irrelevant to"
    as_ = {
        Stance.SUPPORTS: "as support for",
        Stance.CONTRADICTS: "as a contradiction of",
        Stance.COMPLICATES: "as a complication of",
    }[stance]
    return {
        ("expert", "accepted"): (1, f"Accepted by an expert {as_}"),
        ("counsel", "counsel_accepted"): (2, f"Accepted by counsel, not an expert, {as_}"),
        ("ai", "ai_accepted"): (3, f"Accepted by the AI reviewer, not confirmed, {as_}"),
        ("expert", "dismissed"): (6, f"Dismissed by an expert {as_}"),
        ("ai", "dismissed"): (7, f"Dismissed by the AI reviewer {as_}"),
    }.get((kind, status), (4, f"Waits for a decision {as_}"))


def _checked(
    conn: sqlite3.Connection, rid: str, run: Mapping, counted: set[str]
) -> list[tuple[int, str]]:
    """The failed checks that cite the record and make another claim Contradicted: those its
    verdict rests on, not one a rule set aside."""
    against = {
        cid: json.loads(rests_on).get("checks", ())
        for cid, rests_on in conn.execute(
            "SELECT claim_id, cited_json FROM verdicts WHERE pipeline_run_id = ? AND verdict = ?"
            " AND override_note IS NULL",
            (run.get("run_id", ""), Verdict.CONTRADICTED.value),
        )
        if cid in counted
    }
    out = []
    for check, cid, cited in conn.execute(
        "SELECT c.id, a.claim_id, c.record_ids_json FROM check_results c"
        " JOIN assumptions a ON a.id = c.assumption_id WHERE c.outcome = 'fail' AND a.is_core = 1"
        " ORDER BY c.id"
    ):
        if check not in against.get(cid, ()):
            continue
        ids = json.loads(cited)
        if rid not in ids:
            continue
        noun = "message" if all(x.startswith("msg:") for x in ids) else "record"
        which = f"One of the {len(ids):,} {noun}s" if len(ids) > 1 else f"The one {noun}"
        name = e(claim_names(conn, [cid])[0])
        out.append((5, f"{which} cited by the check that contradicts {name}"))
    return out


# ---------------------------------------------------------------- recording


@dataclass(frozen=True)
class Recorded:
    """What a form of the page recorded, and where the examiner goes next."""

    what: str  # "2 accepted"
    then: str  # the sentence after it, when the verdicts are not re-run at once
    onward: str  # the claim's page; "" to stay on the record


def _asked(form: Mapping[str, str]) -> list[tuple[str, str, str]]:
    """(evidence id, the number of its last decision when the page was drawn, the answer) for
    each part a form asked."""
    out: list[tuple[str, str, str]] = []
    while f"item{(n := len(out) + 1)}" in form:
        out.append((form[f"item{n}"], form.get(f"seen{n}", ""), form.get(f"answer{n}", "")))
    return out


def decide(conn: sqlite3.Connection, form: Mapping[str, str], actor: str) -> Recorded:
    """Record the choices of one form of the page: one review for each part it asked, each with
    the one reason, all of them or none. Refused when the audit on screen, the claim, its verdict,
    the parts the form asks or a decision on one of them is no longer what the page showed, so
    nothing is ever recorded on a record, a label, a claim or an audit the examiner did not see."""
    asked, asks = _asked(form), form.get("asks", "")
    reason = " ".join(form.get("reason", "").split())
    with together(conn) as one:
        now = datetime.now(UTC)  # one form is one moment, whatever number of parts it decides
        on = _judged(conn, form.get("id", ""))
        if on is None:
            raise ReviewError("no such record in this case")
        parts = on.parts_of(asks)
        same = [(eid, seen) for eid, seen, _ in asked] == [(p.item.id, p.seen) for p in parts]
        same = same and form.get("run") == (on.st.run_id or "")
        if not (parts and same):
            raise ReviewError(
                "this record was audited or decided again after the page opened. Read it as it "
                "stands now, then decide"
            )
        if form.get("seen") != as_shown.of_claim(on.st):
            raise ReviewError(
                "the claim or its verdict changed after the page opened. Read it as it stands "
                "now, then decide"
            )
        answers = [answer for _, _, answer in asked]
        if any(answer not in _choices(p) for p, answer in zip(parts, answers, strict=True)):
            raise ReviewError(f"choose an answer{' for each part' if len(parts) > 1 else ''}")
        if not reason:
            raise ReviewError("say why, in one sentence")
        for p, answer in zip(parts, answers, strict=True):
            actions.decide_evidence(
                one,
                p.item.id,
                EvidenceStatus(answer),
                actor,
                reason,
                clock=lambda: now,
            )
    words = [_past(p.item.stance, answer) for p, answer in zip(parts, answers, strict=True)]
    what = ", ".join(f"{words.count(w)} {w}" for w in dict.fromkeys(words))
    if len(words) == 1:
        what = "contradiction confirmed" if words == ["confirmed"] else words[0]
    if asks == ASIDE:
        then = f"The verdict on {on.st.name} does not read this record, so it does not change."
        return Recorded(what, then, "")
    then = "Re-run the verdicts when you are ready; the verdict does not change until then."
    if on.st.edited_after_run:
        did, _ = standing.changed(on.st)
        then = f"{on.st.name}{did}, so its verdict waits for the full audit."
    elif on.st.needs_audit:
        then = (
            "The verdict waits for the next full audit, because something an audit reads has "
            "changed since the last one."
        )
    return Recorded(what, then, link("/claim", id=on.st.claim.id))


def _past(stance: Stance, answer: str) -> str:
    if answer == EvidenceStatus.ACCEPTED:
        return "confirmed" if stance is Stance.CONTRADICTS else "accepted"
    return "dismissed" if answer == EvidenceStatus.DISMISSED else "reopened"


def flag(conn: sqlite3.Connection, form: Mapping[str, str], actor: str) -> str:
    """Keep the examiner's flag on a wrong label, once for each part that carries it, all of
    them or none (core/review/flags.py refuses one the audit on screen no longer shows)."""
    if not form.get("should_be"):
        raise ReviewError("choose what the label should be")
    asked = _asked(form)
    with together(conn) as one:
        for eid, _, _ in asked:
            F.add_flag(
                one,
                form.get("claim", ""),
                F.WRONG_LABEL,
                actor,
                evidence_id=eid,
                should_be=form["should_be"],
                note=form.get("note", ""),
                seen_run=form.get("seen_run"),
            )
    times = f", once for each of the {len(asked)} parts" if len(asked) > 1 else ""
    return f"Flag saved for your error log{times}. It changes no verdict and nothing is sent."

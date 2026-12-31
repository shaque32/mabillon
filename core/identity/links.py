"""Proposed identity links, and what the data says for and against each one. Code only.

A person is a name in the case: a phone owner from a device_owner stipulation, or a name the
expert added because the government document uses it ("ALEXANDER SOKOLOV"). An account is
grouped with its copies on other phones by app and identifier (the checks' key()).

Proposing. A link (account -> person) is proposed only where a record in the extraction puts a
form of the person's name on the account:
- a saved contact with the account's phone number, both read as account_names.holds reads one (a
  contact entry that is not a phone number counts only when it is exactly the account's
  identifier, and says the app is not stated);
- the account name the report printed, a one-to-one thread titled with it, or the sender text
  printed on its messages. A chat with no name of its own is titled with its list of
  participants, or with an id its app gave it, which is nobody's name;
- the letters of a user name or handle ("@alex92" holds "alex").
The form is one of: the full name, the one-word name, the surname, the first name alone, or a
short form of the first name (one is the start of the other, three letters or more: "Alex",
"Alexander"). Nicknames, transliteration and spelling variants are not guessed. Accounts on a
phone stipulated to the same person are skipped: the stipulation already ties them.

What counts against a link, shown beside it (never weighed by code):
- other names the same account carries that share no part of the person's name ("Sasha N");
- the account's user naming themselves in a message ("hey its alex turner") with a different
  surname, or with another name that the case's contact or account names use;
- the account being an owner account of a phone stipulated to someone else;
- other accounts that carry the same name at least as well.
Messages in the account's conversations that use the name are listed as context, unlabeled.

Nothing here confirms anything. A proposal is status 'proposed', tier 'inferred'. It widens
what retrieval searches for the person (core/audit/retrieval.py) and nothing else: checks use
a link only after an expert confirms it (core/review/actions.py), and every report lists each
confirmed link as a limitation. A claim that states the link itself ("@northstar is ALEXANDER
SOKOLOV") is flagged: confirming the link does not decide that claim.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import IntEnum
from functools import cached_property

from core.audit.checks._common import BY_NAME_ONLY, CaseData, Key, account_key, key, name_only
from core.contracts import short_hash
from core.identity import aliases, set_aside
from core.ingest.cellebrite_common import parse_parties
from core.review import account_names, audit_log, device_names

# 1.1.0: name words keep a designation's number (SUBJECT-2). 1.1.1: a chat's list of participants
# and the id an app gives it name nobody; a saved contact's number and an account's are read alike
# (account_names.holds).
PROPOSER_VERSION = "1.1.1"
PROPOSER = f"system:identity-names@{PROPOSER_VERSION}"
PROPOSE_ACTION = "identity.propose"
SHORT_MIN = 3  # letters in a short form ("Al" is too short to mean Alexander)

Clock = Callable[[], datetime]


class Level(IntEnum):
    """How a name seen on an account matches a person's name. Higher is closer."""

    SHORT = 1
    FIRST = 2
    SURNAME = 3
    NAME = 4
    FULL = 5


LEVEL_TEXT = {
    Level.FULL: "the full name",
    Level.NAME: "the name",
    Level.SURNAME: "the surname",
    Level.FIRST: "the first name alone",
    Level.SHORT: "a short form of the first name",
}


def level_phrase(level: Level, name: str) -> str:
    """'a short form of the first name of ALEXANDER SOKOLOV'."""
    who = cite(name)
    return f"{LEVEL_TEXT[level]} of {who}" if level is not Level.NAME else f"the name {who}"


# Words that are no name: after "its <name>", or beside one on an account ("Mike from work").
_NOT_SURNAME = frozenset(
    "btw here again now from bro man lol new too ok okay haha the and dont not just with at in "
    "on calling texting speaking again sorry hi hey yo".split()
)
_INTRO = re.compile(
    r"(?:^|[^\w])(?:it'?s|it’s|this is|i am|i'm|i’m|im)\s+([^\W\d_]+)(?:[ \t]+([^\W\d_]+))?",
    re.IGNORECASE,
)
# Runs of capitalised words in a claim: affidavits print names in capitals ("SOKOLOV").
# A designation keeps its number ("SUBJECT-1", "CW-1"), so the page offers it whole.
_CAPS_RUN = re.compile(
    r"\b[A-ZА-ЯЁ][A-ZА-ЯЁ'’\-]{2,}(?:(?<=-)\d+)?(?:\s+[A-ZА-ЯЁ][A-ZА-ЯЁ'’\-]{2,})*\b"
)
_CAPS_STOP = frozenset(
    "SMS MMS UTC GMT EST EDT CST PST GPS DEA FBI ATF HSI NYPD USA LLC INC IMEI IMSI ICCID PDF "
    "CSV URL WIFI NOTE UFED UFDR AXIOM APP IOS RCS VOIP CDR ESN MEID SIM USB IP".split()
)


CITE_OPEN, CITE_CLOSE = "\x02", "\x03"


def cite(value: object) -> str:
    """Mark text taken from the case (names, record text) inside a note, so a screen can show
    it as cited text and never as the tool's own words."""
    text = str(value).replace(CITE_OPEN, "").replace(CITE_CLOSE, "")
    return f"{CITE_OPEN}{text}{CITE_CLOSE}"


def plain(note: str) -> str:
    """A note with its citation marks removed, for storing (identity_links.basis)."""
    return note.replace(CITE_OPEN, "").replace(CITE_CLOSE, "")


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


_NAME_WORD = re.compile(r"[^\W\d_]+(?:-\d+(?![\w-]))?")


def tokens(text: str | None) -> list[str]:
    """Name words: runs of letters, two or more, casefolded. '@alex92' -> ['alex']. A
    designation keeps its number, so 'SUBJECT-1' and 'SUBJECT-2', as affidavits name people,
    stay two names: 'SUBJECT-2' -> ['subject-2']."""
    if not text:
        return []
    return [t for t in _NAME_WORD.findall(_nfc(text).casefold()) if len(t) >= 2]


def as_written(text: str, word: str) -> str:
    """One of a text's name words (tokens) as the text writes it: 'sokolov' in 'ALEXANDER
    SOKOLOV' is 'SOKOLOV'. The word itself when the text does not hold it."""
    return next(
        (m.group() for m in _NAME_WORD.finditer(_nfc(text)) if m.group().casefold() == word), word
    )


def _short(a: str, b: str) -> bool:
    """One word is a short form of the other: the start of it, three letters or more."""
    lo, hi = (a, b) if len(a) <= len(b) else (b, a)
    return lo != hi and len(lo) >= SHORT_MIN and hi.startswith(lo)


def match_level(person: list[str], name: Iterable[str]) -> Level | None:
    """How the words of a name seen in the data match a person's name words."""
    if not person:
        return None
    seen = set(name)
    first, last = person[0], person[-1]
    if len(person) > 1 and set(person) <= seen:
        return Level.FULL
    if len(person) == 1 and first in seen:
        return Level.NAME
    if len(person) > 1 and last in seen:
        return Level.SURNAME
    if len(person) > 1 and first in seen:
        return Level.FIRST
    if any(_short(first, t) for t in seen):
        return Level.SHORT
    return None


def person_id_for(name: str, taken: Iterable[str] = ()) -> str:
    """A readable, stable id for a person the expert adds: 'person:alexander-sokolov'."""
    slug = "-".join(tokens(name)) or "unnamed"
    pid = f"person:{slug}"
    return pid if pid not in set(taken) else f"{pid}-{short_hash(_nfc(name).casefold())[:8]}"


def link_id(account_id: str, person_id: str) -> str:
    return f"link:{account_id}|{person_id}"


# ---------------------------------------------------------------- what the data holds


@dataclass(frozen=True)
class Person:
    id: str
    name: str
    created_by: str
    words: tuple[str, ...]
    devices: tuple[str, ...]  # phones stipulated to this person (not withdrawn)
    # the document's other names for them, matched whole (core/identity/aliases.py)
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class Seen:
    """A name the extraction puts on an account: the text exactly as the record holds it."""

    text: str
    kind: str  # 'saved contact', 'account name', 'thread title', 'printed sender', 'user name'
    record_id: str
    source_id: str
    locator: str
    note: str = ""  # e.g. the contact list does not say which app

    @property
    def words(self) -> list[str]:
        return tokens(self.text)


# What a signal is besides a name on the account (Seen.kind)
INTRO = "introduction"  # the account's user names themselves in a message
OWNER = "own account"  # an account of a phone stipulated to someone else
RIVAL = "other account"  # another account that carries the name at least as well


@dataclass(frozen=True)
class Signal:
    """One record for or against a link, in parts: the screen says it in words
    (ui/identity_records.py)."""

    record_id: str
    source_id: str
    locator: str
    quote: str  # verbatim from the record
    kind: str  # a Seen.kind, INTRO, OWNER or RIVAL
    given: str = ""  # INTRO: the name the user gives, as the message writes it
    about: str = ""  # OWNER: the phone's device id; RIVAL: the other account's id


@dataclass
class AccountGroup:
    """An account and its copies on other phones (same app and identifier)."""

    key: Key
    account_ids: list[str]
    app: str
    identifier: str
    owner_devices: list[str]  # phones this is an owner account on
    names: list[Seen] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"{self.app} {self.identifier}{BY_NAME_ONLY if name_only(self.key) else ''}"


@dataclass
class Candidate:
    group: AccountGroup
    person: Person
    level: Level | None  # None: no record puts the name on the account (pair())
    account_id: str  # the representative account the link row points at
    support: list[Signal] = field(default_factory=list)
    against: list[Signal] = field(default_factory=list)
    basis: str = ""


@dataclass(frozen=True)
class Claimed:
    """A claim that is not removed, as this module reads it."""

    id: str
    text: str
    claim_type: str
    paragraph_id: str


@dataclass(frozen=True)
class Intro:
    """A message whose sender may name themselves: every "its <name>" in it."""

    at: tuple[str, str]  # the stored time and the message id, the order messages are read in
    source_id: str
    locator: str
    body: str
    said: tuple[re.Match[str], ...]  # in the body after NFC


@dataclass
class Case:
    """Everything the proposer and the identity screen read, loaded once."""

    conn: sqlite3.Connection
    data: CaseData
    persons: list[Person]
    groups: dict[Key, AccountGroup]
    device_labels: dict[str, str]
    stipulated: dict[str, str]  # device id -> person id, stipulations not withdrawn
    known_words: set[str]  # every word of every name in the case
    account_refs: dict[str, tuple[str, str]]  # account id -> (source id, locator)

    @cached_property
    def claims(self) -> list[Claimed]:
        return [
            Claimed(*r)
            for r in self.conn.execute(
                "SELECT id, text, claim_type, paragraph_id FROM claims WHERE status != 'removed'"
                " ORDER BY id"
            )
        ]

    @cached_property
    def introductions(self) -> dict[str, list[Intro]]:
        """Account id -> the messages it sent that may name their sender. Read in one pass over
        the case's messages, so ten people cost no more than one."""
        found: dict[str, list[Intro]] = defaultdict(list)
        for mid, sid, loc, aid, ts, body in self.conn.execute(
            "SELECT id, source_id, locator, sender_account_id, ts_utc, body FROM messages"
            " WHERE sender_account_id IS NOT NULL"
        ):
            if said := tuple(_INTRO.finditer(_nfc(body))):
                found[aid].append(Intro((ts or "", mid), sid, loc, body, said))
        return found

    def account_signal(self, account_id: str, quote: str, kind: str, about: str) -> Signal:
        sid, loc = self.account_refs.get(account_id, ("", ""))
        return Signal(account_id, sid, loc, quote, kind, about=about)

    def where(self, source_id: str) -> str:
        """How the screen names a source: its id, as record lines do ('item1')."""
        return source_id


def load_persons(
    conn: sqlite3.Connection, devices: Mapping[str, Sequence[str]] | None = None
) -> list[Person]:
    """The case's people with their other names, without reading its accounts. devices: person id
    -> the phones stipulated to them, when the caller has them (load)."""
    other_names = aliases.person_names(conn)
    return [
        Person(
            pid,
            name,
            created_by,
            tuple(tokens(name)),
            tuple((devices or {}).get(pid, ())),
            tuple(other_names.get(pid, (name, []))[1]),
        )
        for pid, name, created_by in conn.execute(
            "SELECT id, name, created_by FROM persons ORDER BY id"
        )
    ]


def _own_name(title: str, app: str, owned: Collection[Key]) -> bool:
    """Whether a chat's title is a name of its own. An import titles a chat that has none with its
    list of participants (cellebrite_common, ufdr), the phone's user among them: that list is
    nobody's name. owned: the phones' own accounts."""
    listed = parse_parties(title)
    ids = [p.identifier or (p.name or "").partition(" ")[0] for p in listed]
    if any(p.owner or key(app, i) in owned for p, i in zip(listed, ids, strict=True)):
        return False
    return len(listed) < 2 or not ("\n" in title or any(p.identifier for p in listed))


_NUMBERS = re.compile(r"[\d\s:;,._|+/()\-]+")
_LONG_ID = re.compile(r"\d{16}")  # no phone number is this long


def _an_id(title: str, identifiers: Iterable[str]) -> bool:
    """Whether a chat's title is an id its app gave it: only numbers, with an account's own id
    among them (TikTok: "0:1:6787436503258760198:6874298119962887173") or one of its own
    (Instagram: "340282366841710301244258692348146751210")."""
    return _NUMBERS.fullmatch(title) is not None and (
        _LONG_ID.search(title) is not None or any(i in title for i in identifiers)
    )


def load(conn: sqlite3.Connection) -> Case:
    data = CaseData(conn)
    device_labels = {
        did: label for did, label in conn.execute("SELECT id, label FROM devices ORDER BY id")
    }
    stipulated: dict[str, str] = {}
    by_person: dict[str, list[str]] = defaultdict(list)
    for _sid, device_id, pid, status in data.stipulations:
        if status != "rejected":
            stipulated[device_id] = pid
            by_person[pid].append(device_id)
    persons = load_persons(conn, by_person)

    groups: dict[Key, AccountGroup] = {}
    acc_rows = list(
        conn.execute(
            "SELECT id, source_id, locator, device_id, app, identifier, display_name"
            " FROM accounts ORDER BY id"
        )
    )
    for aid, sid, loc, dev, app, ident, display in acc_rows:
        k = account_key(aid, app, ident, display)
        g = groups.setdefault(k, AccountGroup(k, [], app, ident, []))
        g.account_ids.append(aid)
        if dev:
            g.owner_devices.append(dev)
        if display:
            g.names.append(Seen(display, "account name", aid, sid, loc))
        if k[0] != "tel" and tokens(ident) and not ident.strip().isdigit():
            g.names.append(Seen(ident, "user name", aid, sid, loc))
    by_account = {aid: k for k, g in groups.items() for aid in g.account_ids}

    holders = account_names.Holders[Key]()
    for aid, _sid, _loc, _dev, app, ident, _name in acc_rows:
        holders.add(by_account[aid], ident, app)
    for cid, sid, loc, name, ident in conn.execute(
        "SELECT id, source_id, locator, name, identifier FROM contacts ORDER BY id"
    ):
        if not name or not name.strip():
            continue
        for k, as_id in holders.of(ident).items():
            g, note = groups[k], ""
            if as_id and k[0] != "tel":  # not written as a number: which app's id is it?
                note = (
                    f"the entry {cite(ident.strip())} matches this {cite(g.app)} id; the "
                    "contact list does not say which app it is for"
                )
            g.names.append(Seen(name, "saved contact", cid, sid, loc, note))

    owned = {k for k, g in groups.items() if g.owner_devices}
    for tid, sid, loc, app, title in conn.execute(
        "SELECT id, source_id, locator, app, title FROM threads WHERE title IS NOT NULL ORDER BY id"
    ):
        if not _own_name(title, app, owned):
            continue
        parts = {
            by_account[a]
            for (a,) in conn.execute(
                "SELECT sender_account_id FROM messages WHERE thread_id = ?"
                " AND sender_account_id IS NOT NULL"
                " UNION SELECT r.account_id FROM message_recipients r"
                " JOIN messages m ON m.id = r.message_id WHERE m.thread_id = ?",
                (tid, tid),
            )
            if a in by_account
        }
        others = [k for k in parts if not groups[k].owner_devices]
        # a one-to-one thread names the other side, unless its title is an id
        if len(others) == 1 and not _an_id(title, [groups[k].identifier for k in parts]):
            groups[others[0]].names.append(Seen(title, "thread title", tid, sid, loc))

    if data.has_sender_raw:
        firsts: dict[tuple[Key, str], tuple[str, str, str]] = {}
        for mid, sid, loc, aid, raw in conn.execute(
            "SELECT id, source_id, locator, sender_account_id, sender_raw FROM messages"
            " WHERE sender_raw IS NOT NULL AND sender_account_id IS NOT NULL ORDER BY id"
        ):
            k = by_account.get(aid)
            if k is not None and raw.strip():
                firsts.setdefault((k, raw.strip()), (mid, sid, loc))
        for (k, raw), (mid, sid, loc) in firsts.items():
            groups[k].names.append(Seen(raw, "printed sender", mid, sid, loc))

    known = {w for g in groups.values() for s in g.names if s.kind != "user name" for w in s.words}
    known |= {w for p in persons for w in p.words}
    refs = {aid: (sid, loc) for aid, sid, loc, *_ in acc_rows}
    return Case(conn, data, persons, groups, device_labels, stipulated, known, refs)


# ---------------------------------------------------------------- one candidate link


def _sig(s: Seen) -> Signal:
    return Signal(s.record_id, s.source_id, s.locator, s.text, s.kind)


def _best(person: Person, group: AccountGroup) -> list[tuple[Level, Seen]]:
    out = []
    for s in group.names:
        lvl = match_level(list(person.words), s.words)
        if lvl is not None:
            out.append((lvl, s))
    return sorted(out, key=lambda x: (-x[0], x[1].record_id))


def _verbatim(raw: str, start: int, end: int) -> str:
    """The words of `raw` that its NFC form holds at start:end, as `raw` writes them. An accent
    may be a character of its own there, so the two can differ in length."""
    first, at = None, 0  # `at`: length of the NFC text read so far
    # A space never joins the letters beside it, so each run between spaces is read alone, and
    # the reading stops at the words' end: a long message costs one pass.
    for m in re.finditer(r"\s|\S+", raw):
        run, size = m.group(), len(_nfc(m.group()))
        if first is None and start < at + size:
            first = m.start() + _raw_length(run, start - at)
        if first is not None and end <= at + size:
            return raw[first : m.start() + _raw_length(run, end - at)]
        at += size
    return raw[first:] if first is not None else ""


def _raw_length(run: str, n: int) -> int:
    """How many characters of `run` its first `n` NFC characters are written in."""
    for i in range(len(run) + 1):
        near = run[: i + 32]  # what follows a place decides if it splits a letter from its mark
        if len(_nfc(run[:i])) == n and _nfc(run[:i]) + _nfc(near[i:]) == _nfc(near):
            return i
    return len(run)


def _intros(
    case: Case, group: AccountGroup, also: Iterable[str] = ()
) -> list[tuple[str, str, str, str, str, str, str]]:
    """Messages where the account's user names themselves: (id, source, locator, body, w1, w2,
    the words as the message writes them). w1 and w2 are folded, only to match names. A word is
    a name when some name in the case holds it, or `also` does (a person not added yet)."""
    out = []
    mine = [i for a in group.account_ids for i in case.introductions.get(a, ())]
    for i in sorted(mine, key=lambda i: i.at):
        for m in i.said:
            w1 = m.group(1).casefold()
            w2 = (m.group(2) or "").casefold()
            if w1 in case.known_words or w1 in also:
                w2 = w2 if w2 not in _NOT_SURNAME else ""
                named = _verbatim(i.body, m.start(1), m.end(2 if w2 else 1))
                out.append((i.at[1], i.source_id, i.locator, i.body, w1, w2, named))
                break
    return out


def _intro_side(person: Person, w1: str, w2: str) -> str | None:
    """'for' or 'against' the link, for a message in which the account's user gives the name w1
    w2; None when it says nothing."""
    first, last = person.words[0], person.words[-1]
    first_ok = w1 == first or _short(first, w1)
    if len(person.words) == 1:
        return "for" if first_ok else "against"
    if first_ok and w2:
        return "for" if w2 == last else "against"
    if w1 == last:
        return "for"
    return None if first_ok else "against"  # a first name alone counts from the names already


def name_words(person: Person, group: AccountGroup) -> set[str]:
    """The words that make a message in the account's conversations worth reading for a link: the
    person's name, and every word of a name on the account that could be one (a handle's letters
    only where they match the person). Context: such a message is neither for nor against."""
    words = set()
    for s in group.names:
        if s.kind != "user name" or match_level(list(person.words), s.words) is not None:
            words |= {w for w in s.words if len(w) >= SHORT_MIN}
    return (words - _NOT_SURNAME) | set(person.words)


def candidate(case: Case, person: Person, group: AccountGroup) -> Candidate | None:
    """The proposal for one person and one account, or None if no record names them."""
    if not person.words or any(d in person.devices for d in group.owner_devices):
        return None
    found = _names_found(case, person, group)
    return _weigh(case, person, group, found) if found.level is not None else None


@dataclass(frozen=True)
class _Found:
    """The person's name on one account, as the records hold it."""

    matched: list[tuple[Level, Seen]]
    intros: list[tuple[str, Signal]]  # 'for' or 'against', and the message

    @property
    def level(self) -> Level | None:
        if self.matched:
            return self.matched[0][0]
        return Level.NAME if any(side == "for" for side, _ in self.intros) else None


def _names_found(case: Case, person: Person, group: AccountGroup) -> _Found:
    intros = []
    for mid, sid, loc, body, w1, w2, given in _intros(case, group, person.words):
        side = _intro_side(person, w1, w2) if person.words else None
        if side is not None:
            intros.append((side, Signal(mid, sid, loc, body, INTRO, given)))
    return _Found(_best(person, group), intros)


def _weigh(case: Case, person: Person, group: AccountGroup, found: _Found) -> Candidate:
    """What the records hold for and against one person and one account."""
    matched, level = found.matched, found.level
    rep = matched[0][1].record_id if matched else group.account_ids[0]
    rep = rep if rep in group.account_ids else sorted(group.account_ids)[0]
    c = Candidate(group, person, level, rep)
    c.support += [_sig(s) for _, s in matched]
    matched_ids = {s.record_id for _, s in matched}
    seen_other: set[str] = set()
    for s in group.names:
        if s.record_id in matched_ids or s.kind == "user name" or "@" in s.text:
            continue  # a handle is a pseudonym, not another name
        if _nfc(s.text).casefold() in seen_other:
            continue
        seen_other.add(_nfc(s.text).casefold())
        if s.words:
            c.against.append(_sig(s))
    for side, message in found.intros:
        (c.support if side == "for" else c.against).append(message)
    for dev in sorted(set(group.owner_devices)):
        owner = case.stipulated.get(dev)
        if owner and owner != person.id:
            owned = next(a for a in group.account_ids if case.data.accounts[a].device_id == dev)
            c.against.append(case.account_signal(owned, group.label, OWNER, dev))
    if level is None:
        return c
    first = matched[0][1] if matched else None
    c.basis = (
        f"{cite(case.where(first.source_id))} {first.kind} {cite(first.text)} matches "
        f"{level_phrase(level, person.name)}."
        if first
        else f"The account's user gives a name matching {cite(person.name)}."
    ) + f" Proposed by code ({PROPOSER}) from names in the data; not confirmed."
    return c


def candidates(case: Case, person: Person) -> list[Candidate]:
    """Every account a record puts the person's name on, the closest match first."""
    out = [c for g in case.groups.values() if (c := candidate(case, person, g)) is not None]
    out.sort(key=lambda c: (-(c.level or 0), c.group.label))
    for c in out:
        _add_rivals(case, c, out)
    return out


def pair(case: Case, person: Person, group: AccountGroup) -> Candidate:
    """The records for and against any account and any person, for an expert who picked the two
    together: also where no record puts the person's name on the account (level None)."""
    c = _weigh(case, person, group, _names_found(case, person, group))
    _add_rivals(case, c, candidates(case, person))
    return c


def _add_rivals(case: Case, c: Candidate, others: list[Candidate]) -> None:
    """Against a link: the other accounts that carry the name at least as well."""
    c.against += [
        case.account_signal(o.account_id, o.group.label, RIVAL, o.account_id)
        for o in others
        if o.group is not c.group and o.level is not None and o.level >= (c.level or 0)
    ]


# ---------------------------------------------------------------- storing proposals


@dataclass
class ProposeResult:
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)


def propose_links(conn: sqlite3.Connection, clock: Clock | None = None) -> ProposeResult:
    """Store a 'proposed' link for every candidate that has no link row yet, and remove
    proposals whose names are no longer in the data (a person renamed or removed). A link an
    expert decided (confirmed, rejected, left unresolved) is never touched."""
    case = load(conn)
    wanted: dict[str, Candidate] = {}
    for p in case.persons:
        for c in candidates(case, p):
            wanted[link_id(c.account_id, p.id)] = c
    existing = {
        lid: (status, decided_by)
        for lid, status, decided_by in conn.execute(
            "SELECT id, status, decided_by FROM identity_links"
        )
    }
    by_pair = {
        (aid, pid) for aid, pid in conn.execute("SELECT account_id, person_id FROM identity_links")
    }
    result = ProposeResult()
    for lid, c in sorted(wanted.items()):
        same_group = any((a, c.person.id) in by_pair for a in c.group.account_ids)
        if lid in existing or same_group:
            continue
        result.added.append(lid)
    for lid, (status, decided_by) in sorted(existing.items()):
        if status == "proposed" and decided_by is None and lid not in wanted:
            result.removed.append(lid)
    if not result.added and not result.removed:
        return result
    now = (clock or (lambda: datetime.now(UTC)))()
    with conn:
        for lid in result.added:
            c = wanted[lid]
            conn.execute(
                "INSERT INTO identity_links (id, account_id, person_id, status, tier, basis)"
                " VALUES (?, ?, ?, 'proposed', 'inferred', ?)",
                (lid, c.account_id, c.person.id, plain(c.basis)),
            )
        for lid in result.removed:
            conn.execute("DELETE FROM identity_links WHERE id = ?", (lid,))
        audit_log.append(
            conn,
            now,
            "system",
            PROPOSE_ACTION,
            {"proposer": PROPOSER, "added": result.added, "removed": result.removed},
        )
    return result


# ---------------------------------------------------------------- names in the document


def names_person(person: Person, text: str) -> bool:
    """Whether a claim's text uses the person's full name or surname, the way the assumption
    filler resolves names, or one of their aliases, whole."""
    names = {" ".join(person.words), person.words[-1]} if person.words else set()
    flat = " ".join(_nfc(text).casefold().split())
    return any(_word_in(n, flat) for n in names) or any(
        aliases.written(a, text) is not None for a in person.aliases
    )


def claims_naming(conn: sqlite3.Connection, person: Person) -> list[tuple[str, str]]:
    """Claims (not removed) that use the person's name (names_person). (claim id, text)."""
    return [
        (cid, text)
        for cid, text in conn.execute(
            "SELECT id, text FROM claims WHERE status != 'removed' ORDER BY id"
        )
        if names_person(person, text)
    ]


def claims_stating(case: Case, c: Candidate) -> list[str]:
    """Identity claims that state this very link: they use the person's name and a name, user
    name or number the account carries."""
    names = {_nfc(s.text).casefold() for s in c.group.names} | {c.group.identifier.casefold()}
    return [
        x.id
        for x in case.claims
        if x.claim_type == "identity"
        and names_person(c.person, x.text)
        and any(n and _word_in(n, _nfc(x.text).casefold()) for n in names)
    ]


# a run of digits a claim may write a phone number with: "+1 (212) 555-0182"
_NUMBER = re.compile(r"\+?\(?\d[\d\s().-]{5,}\d")


def written_in(group: AccountGroup, text: str) -> str:
    """How a claim's text writes an account, as it writes it: its number or id, else a name on it
    ("+1 (212) 555-0182", "@northstar"). "" when the text writes neither."""
    text = _nfc(text)
    for m in _NUMBER.finditer(text):
        if account_names.holds(m.group(), group.identifier, group.app):
            return m.group()
    flat = text.casefold()
    for name in [group.identifier, *(s.text for s in group.names)]:
        found = _word(_nfc(name).strip().casefold(), flat) if len(name.strip()) >= 3 else None
        if found is not None:
            return text[found.start() : found.end()] if len(flat) == len(text) else name
    return ""


def _word(needle: str, hay: str) -> re.Match[str] | None:
    """Where a text writes a name whole, never inside a longer word or a handle."""
    return re.search(r"(?<![\w@])" + re.escape(needle) + r"(?!\w)", hay)


def _word_in(needle: str, hay: str) -> bool:
    return _word(needle, hay) is not None


def resolves(persons: Iterable[Person], name: str) -> list[str]:
    """Persons a name resolves to, by the assumption filler's rule (whole name or surname), or
    by one of their aliases, whole."""
    n = " ".join(tokens(name))
    k = aliases.key(name)
    return [
        p.id
        for p in persons
        if (p.words and (n == " ".join(p.words) or n == p.words[-1]))
        or (k and k in {aliases.key(a) for a in p.aliases})
    ]


@dataclass(frozen=True)
class UnplacedName:
    name: str
    claim_ids: tuple[str, ...]
    matches: int  # persons it resolves to: 0, or 2+ (ambiguous)


def unplaced_names(conn: sqlite3.Connection, persons: list[Person]) -> list[UnplacedName]:
    """Names the claims use that resolve to no person, or to several. Capitalised runs of words
    in the claim text, plus the names the assumption filler's model output proposed for a claim
    and that appear verbatim in it. Left out: a name the expert set aside
    (core/identity/set_aside.py), or already gave to a phone, an account or an event.
    Suggestions for the expert; nothing is created."""
    found: dict[str, set[str]] = defaultdict(set)
    shown: dict[str, str] = {}
    claims = dict(conn.execute("SELECT id, text FROM claims WHERE status != 'removed'"))

    def add(name: str, cid: str) -> None:
        words = [w for w in name.split() if w.strip("'’-").upper() not in _CAPS_STOP]
        name = " ".join(words).strip(" '’-")
        if not tokens(name):
            return
        k = " ".join(tokens(name))
        found[k].add(cid)
        shown.setdefault(k, name)

    for cid, text in claims.items():
        for m in _CAPS_RUN.finditer(text):
            add(m.group(0), cid)
    for cid, name in _filler_people(conn):
        if cid in claims and _word_in(_nfc(name).casefold(), _nfc(claims[cid]).casefold()):
            add(name, cid)
    out = []
    aside, taken = set_aside.names(conn), _names_of_things(conn)
    for k, cids in found.items():
        hits = resolves(persons, shown[k])
        if not hits and (aliases.key(shown[k]) in aside or aliases.forms(shown[k]) & taken):
            continue
        if len(hits) != 1:
            out.append(UnplacedName(shown[k], tuple(sorted(cids)), len(hits)))
    return sorted(out, key=lambda u: (-len(u.claim_ids), u.name.casefold()))


def _names_of_things(conn: sqlite3.Connection) -> set[str]:
    """Every form of a name the expert gave a phone, an account or an event, which is what a
    claim that prints it means."""
    names = [n for each in device_names.logged_names(conn).values() for n in each]
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'case_events'").fetchone():
        names += [r[0] for r in conn.execute("SELECT name FROM case_events")]
    return {f for n in names for f in aliases.forms(n)} | set(account_names.forms(conn))


def _filler_people(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    """(claim id, name) from stored assumption-filler outputs. Model output: only names that
    also appear verbatim in the claim are used, by the caller."""
    import json

    out = []
    for subject, raw in conn.execute(
        "SELECT c.subject_json, c.raw_output FROM model_calls c"
        " JOIN model_runs r ON r.id = c.model_run_id WHERE r.purpose = 'assumptions'"
        " AND c.outcome = 'ok'"
    ):
        try:
            ids = json.loads(subject)
            props = json.loads(raw).get("assumptions", [])
        except (ValueError, AttributeError):
            continue
        cid = ids[0] if isinstance(ids, list) and len(ids) == 1 else None
        if not isinstance(cid, str) or not isinstance(props, list):
            continue
        for p in props:
            people = p.get("people", []) if isinstance(p, dict) else []
            out += [(cid, n) for n in people if isinstance(n, str) and n.strip()]
    return out

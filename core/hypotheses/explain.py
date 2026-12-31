"""Other explanations for one claim, found by code in the case's own records. Read-only.

Each alternative is tied to the claim through its assumptions (core/audit/assumptions.py): the
words the document quotes, the people and accounts it names, the time window it states and the
apps it names. An alternative is shown only when a record, a saved name or a source fact in the
case fits it; Mabillon never offers a bare "maybe". What each one searched is stated with it.

- Someone else used the account or phone (claims about who sent something or who is behind an
  account): the account's user naming themselves as someone other than the person the claim
  names; names saved for the account that share no part of that person's name; words about
  using another person's phone, account or login on the same phone near the message; the
  account signed in as an owner account on more than one phone.
- Another clock (claims that state a time): records the document's time fits only when they
  are read on the clock the report printed, or in UTC, instead of on the phone's own clock.
- The day boundary (counts and no-contact claims over stated dates): records that move in or
  out of the stated dates when the same dates are read in UTC instead of the stated zone.
- Another app (claims about one app over a window): contact between the same people on other
  apps or calls inside the window.
- A whole app gone quiet (claims about silence or an event on one app): a phone with no record
  of that app in any conversation inside the window, while its other apps go on.
- A curated report (absence, count and event claims): sources that are examiner-curated or of
  unknown coverage, and logical extractions.
- The same words elsewhere (claims about what words mean): other messages in the same
  conversation that use the quoted words.

Nothing here says which explanation is right, and nothing here touches a verdict.
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from core.audit.checks._common import (
    CALL_CHANNEL,
    NOT_COPY,
    SERVICE_CHANNELS,
    CaseData,
    Key,
    Row,
    calls_for_accounts,
    channel_maybe,
    channel_ok,
    fmt_key,
    in_window,
    involves_all,
    length_fits,
    local_str,
    messages_by_id,
    messages_for_accounts,
    messages_with_text,
    on_shared_accounts,
    owners_calls,
    owners_messages,
    parties,
    phone_side,
)
from core.contracts import Assumption, AssumptionParams, Fidelity, TimeWindow
from core.identity import links as idl
from core.identity.links import cite
from core.zones import zone_info

# 1.2.0 #323: a row that may name one line twice, in two spellings, reads with no side
# (`_sides`, import check 2026-12-16 F1)
# 1.2.1: wording only: a name an account's user gives is quoted as the message writes it, and a
# summary states as many records as the list under it holds
# 1.2.2: wording only: a time LEAPP holds as a bare number is named beside it, "(printed 1706799845
# (UTC epoch seconds))" (`local_str`, #392)
# 1.2.3: a source's "Mms" may be RCS too, and only a LEAPP source tells the phone's services
# apart (`checks/_common.py`)
# 1.2.4: a Skype id is one id with and without Skype's own "8:" before it (`norm_identifier`)
# 1.2.5: a date outside 1990 to the import day plus two days is no usable time
# (`core/usable_time.py`)
# 1.2.6: a call or a received text that names only the other side counts as the phone owner's, as
# the checks read it: the count on other apps, the day boundary and the clock left them out
# 1.2.7: a saved contact names every account that holds its number, a WhatsApp account too, and a
# chat's list of participants names nobody (core/identity/links.py)
VERSION = "1.2.7"
MAX_FITS = 6  # records shown per alternative; the total is always given
HANDOFF_DAYS = 2  # how far either side of a message the hand-off search looks, on its phone

Kind = Literal[
    "other_user", "clock", "day_boundary", "other_app", "app_quiet", "curated", "same_words"
]
Family = Literal["authorship", "timing", "completeness", "meaning"]

FAMILY_TEXT: dict[Family, str] = {
    "authorship": "Who wrote it or who is behind the account",
    "timing": "When it happened",
    "completeness": "What the record holds",
    "meaning": "What the words mean",
}

_IDENTITY_TEMPLATES = frozenset({"sender", "authorship", "person_identity"})
_WINDOW_TEMPLATES = frozenset({"message_count", "no_contact"})
_SILENCE_TEMPLATES = frozenset({"no_contact", "event"})
_TIMED_QUOTES = frozenset({"record_time", "weekday_date"})
_QUOTE_TEMPLATES = frozenset({"sender", "authorship", "record_time", "weekday_date", "meaning"})

# The user of an account naming themselves: "hey its alex turner", "its ilya btw". Only at the
# start of a message or a sentence, or after a greeting, so "the gym is ..." is not read as one.
_INTRO = re.compile(
    r"(?:^|[.!?,;:]\s*|\b(?:hey|hi|hello|yo|ok|okay)[\s,]+)"
    r"(?:it'?s|it’s|this is|i am|i'm|i’m|im)\s+([^\W\d_]+)(?:[ \t]+([^\W\d_]+))?",
    re.IGNORECASE,
)
_NOT_SURNAME = frozenset(
    "btw here again now from bro man lol new too ok okay haha the and dont not just with at in "
    "on calling texting speaking sorry hi hey yo".split()
)
# Words about using another person's phone, account or login. An app named in them must be the
# message's app; an account or login must be spoken of in a conversation on that app; a phone or
# other device counts for every app on it.
_APP_WORDS = {
    "insta": "instagram",
    "instagram": "instagram",
    "ig": "instagram",
    "whatsapp": "whatsapp",
    "telegram": "telegram",
}
_DEVICE_WORDS = frozenset("phone cell ipad tablet laptop computer pc iphone samsung".split())
_THINGS = "|".join(
    ["account", "acct", "login", "log-?in", "password", *_APP_WORDS, *sorted(_DEVICE_WORDS)]
)
_CREDENTIALS = r"(?:account|acct|login|log-?in|password)"
_WHOSE = r"(?:ur|your|his|her|their|my|[^\W\d_]+'s|[^\W\d_]+’s)"
_HANDOFF = re.compile(
    r"\b(?:using|used|use|borrow(?:ed|ing)?|took|take|taking|grab(?:bed)?|gave|shared|"
    rf"lent|give)\s+(?:me\s+)?(?P<whose1>{_WHOSE})\s+(?P<thing>{_THINGS})\b"
    # Leaving a login with someone hands it over; leaving a phone somewhere ("he left his phone
    # at home") says nothing about who used it, so "left" counts only for a login or account.
    rf"|\bleft\s+(?:me\s+)?(?P<whose3>{_WHOSE})\s+(?P<thing3>{_CREDENTIALS})\b"
    # A login counts only on someone else's phone or account ("logged in on his ipad"); "logged
    # in from home" or "signed in as Daniel" names no one else's.
    r"|\b(?:logged|signed)\s+(?:in(?:to)?|on)\s+(?:(?:on|to|with|from|as|into)\s+)?"
    rf"(?P<whose>{_WHOSE})\s+(?P<thing2>{_THINGS})\b",
    re.IGNORECASE,
)
_WORD = re.compile(r"[^\W\d_]{4,}")
_STOP = frozenset(
    "that this with from have will what when where there their they them then than your yours "
    "about would could should been were just like into over only some more most very also back "
    "here dont didnt cant wont aint gonna wanna gotta tonight today tomorrow okay yeah sure "
    "need know want come going said tell call text later still really thing things time".split()
)


@dataclass(frozen=True)
class Fit:
    """One thing in the case that fits an alternative: a record, a saved name or a source."""

    record_id: str  # messages.id, calls.id, contacts.id, accounts.id, threads.id or sources.id
    source_id: str
    locator: str
    quote: str  # exactly as the case holds it: a message body, a name, a file name; '' for a call
    when: str  # the record's time on its phone's own clock; '' for names and sources
    note: str  # Mabillon's words; text from the case inside is marked with cite()
    local: bool = False  # True only when `when` is a local time derived from the phone's zone
    label: str = ""  # Mabillon's words for a record with no text of its own (a call), never quoted


@dataclass(frozen=True)
class Alternative:
    kind: Kind
    family: Family
    title: str
    summary: str  # one plain sentence in Mabillon's words; case text marked with cite()
    fits: tuple[Fit, ...]  # at most MAX_FITS, most relevant first
    total: int  # everything that fits, shown or not
    searched: str  # what code searched, so a short list is never read as "nothing else"
    assumption_ids: tuple[str, ...] = ()


@dataclass
class Case:
    """Lookups every claim's alternatives share, loaded once per screen or report."""

    conn: sqlite3.Connection
    data: CaseData
    ids: idl.Case  # names on accounts, persons and every name word in the case
    files: dict[str, tuple[str, str, str]]  # source id -> (file name, fidelity, extraction)
    # (source id, app) -> when each of the app's records on that phone was, and which record
    app_times: dict[tuple[str, str], list[tuple[datetime | None, str, str]]] = field(
        default_factory=dict
    )
    # What the claims' people share, read once however many claims name them: the records
    # between two sides, and the messages in which an account's user may name themselves.
    between: dict[tuple[frozenset[str], ...], list[Row]] = field(default_factory=dict)
    intros: dict[frozenset[str], list[Row]] = field(default_factory=dict)

    def person(self, person_id: str) -> idl.Person | None:
        return next((p for p in self.ids.persons if p.id == person_id), None)

    def offsets(self, ids: Iterable[str]) -> dict[str, int | None]:
        """The UTC offset the report printed on each message or call."""
        ids = sorted(set(ids))
        out: dict[str, int | None] = dict.fromkeys(ids)
        for table in ("messages", "calls"):  # one query per table, however many records
            out.update(
                self.conn.execute(
                    f"SELECT id, ts_offset_min FROM {table}"  # noqa: S608
                    " WHERE id IN (SELECT value FROM json_each(?))",
                    (json.dumps(ids),),
                ).fetchall()
            )
        return out

    def locator(self, record_id: str) -> tuple[str, str]:
        for table in ("messages", "calls", "contacts", "accounts", "threads"):
            r = self.conn.execute(
                f"SELECT source_id, locator FROM {table} WHERE id = ?",  # noqa: S608
                (record_id,),
            ).fetchone()
            if r is not None:
                return r[0], r[1]
        return "", ""


def load(conn: sqlite3.Connection) -> Case:
    files = {
        sid: (name, fid, ext)
        for sid, name, fid, ext in conn.execute(
            "SELECT id, file_name, fidelity, extraction_type FROM sources WHERE kind != 'govdoc'"
            " ORDER BY id"
        )
    }
    ids = idl.load(conn)
    return Case(conn, ids.data, ids, files)


# ---------------------------------------------------------------- shared helpers


def _fit(case: Case, row: Row, note: str) -> Fit:
    """A record's fit. Its locator is looked up later, only for the fits a lead shows."""
    when = local_str(case.data, row) if row.ts_utc is not None else ""  # no time, none derived
    local = row.ts_utc is not None and case.data.tz_for(row.source_id) is not None
    if row.kind == "call":  # a call has no words: describe it, never show it as quoted text
        return Fit(row.id, row.source_id, "", "", when, note, local, _call_label(row))
    return Fit(row.id, row.source_id, "", row.text or "", when, note, local)


def _located(case: Case, alt: Alternative) -> Alternative:
    """The shown fits with their locators: one lookup per shown record, not per match."""
    out = []
    for f in alt.fits:
        if not f.locator:
            src, loc = case.locator(f.record_id)
            f = replace(f, source_id=src or f.source_id, locator=loc) if loc else f
        out.append(f)
    return replace(alt, fits=tuple(out))


def _call_label(row: Row) -> str:
    dur = f", {row.duration_s} s" if row.duration_s is not None else ""
    return f"A call on {row.app}{dur}"


def _who(data: CaseData, account_id: str | None) -> str:
    """An account as both phones would name it (app and identifier), not by its per-phone id."""
    if account_id is None:
        return ""
    acct = data.accounts.get(account_id)
    return repr(acct.key) if acct else account_id


def _thread_ids(case: Case, message_ids: list[str]) -> dict[str, str]:
    """Each message's conversation, read in one query."""
    return dict(
        case.conn.execute(
            "SELECT id, thread_id FROM messages WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(set(message_ids))),),
        ).fetchall()
    )


def _thread_recipients(case: Case, thread_id: str) -> dict[str, tuple[str, ...]]:
    """Every message's recipient accounts in one conversation, read in one query."""
    out: dict[str, list[str]] = {}
    for mid, acct in case.conn.execute(
        "SELECT r.message_id, r.account_id FROM message_recipients r"
        " JOIN messages m ON m.id = r.message_id WHERE m.thread_id = ?"
        " ORDER BY r.message_id, r.account_id",
        (thread_id,),
    ):
        out.setdefault(mid, []).append(acct)
    return {k: tuple(v) for k, v in out.items()}


def _recipients(case: Case, message_id: str) -> tuple[str, ...]:
    """A message's recipient accounts, so copies are told apart by who they went to."""
    return tuple(
        r[0]
        for r in case.conn.execute(
            "SELECT account_id FROM message_recipients WHERE message_id = ? ORDER BY account_id",
            (message_id,),
        )
    )


def _copy_key(data: CaseData, row: Row) -> tuple[str, ...]:
    """What two copies of one message or call on two phones share: kind, app, words or length,
    time, sender and recipients. Only rows from different sources are ever taken as copies;
    two rows on one phone are two records."""
    when = row.ts_utc.isoformat() if row.ts_utc else row.id
    to = sorted(_who(data, x) for x in row.recipients)
    return (
        row.kind,
        row.app.strip().casefold(),
        row.text or "",
        str(row.duration_s),
        when,
        _who(data, row.sender),
        "|".join(to),
    )


def _dedupe(data: CaseData, rows: Iterable[Row]) -> list[Row]:
    """The same record held on two phones shows once. For each copy key the phone holding the
    most such rows is kept (the first seen on a tie), so two identical replies on one phone stay
    two, whichever phone comes first."""
    rows = list(rows)
    counts: dict[tuple[str, ...], dict[str, int]] = {}
    for r in rows:
        per = counts.setdefault(_copy_key(data, r), {})
        per[r.source_id] = per.get(r.source_id, 0) + 1
    keep = {k: max(per, key=lambda sid: per[sid]) for k, per in counts.items()}
    return [r for r in rows if keep[_copy_key(data, r)] == r.source_id]


def _by_time(rows: Iterable[Row], anchor: datetime | None = None) -> list[Row]:
    far = datetime.max.replace(tzinfo=UTC)

    def k(r: Row) -> tuple:
        if anchor is not None and r.ts_utc is not None:
            return (0, abs((r.ts_utc - anchor).total_seconds()), r.id)
        return (1 if r.ts_utc is None else 0, r.ts_utc or far, r.id)

    return sorted(rows, key=k)


def _zone(name: str | None) -> ZoneInfo | None:
    return zone_info(name)


def _wall(window: TimeWindow) -> tuple[datetime, datetime] | None:
    """The window as wall-clock times (naive) in the zone it was stated in."""
    z = _zone(window.tz)
    if z is None:
        return None
    return (
        window.start_utc.astimezone(z).replace(tzinfo=None),
        window.end_utc.astimezone(z).replace(tzinfo=None),
    )


def _offset_text(minutes: int) -> str:
    sign = "-" if minutes < 0 else "+"
    h, m = divmod(abs(minutes), 60)
    return f"UTC{sign}{h:02d}:{m:02d}"


def _day(t: datetime) -> str:
    return f"{t:%Y-%m-%d %H:%M}"


def _account_label(case: Case, keys: Iterable[Key]) -> str:
    labels = []
    for k in sorted(set(keys)):
        g = case.ids.groups.get(k)
        labels.append(cite(g.label if g else fmt_key(k)))
    return ", ".join(labels) or "no account"


def _quoted_rows(case: Case, a: Assumption) -> list[Row]:
    """Messages holding the assumption's quote as the checks match it, within its scope: the
    phones and apps it names, and messages its parties sent or received. For a time statement
    every named party must be on the message, as in the time checks. Otherwise, when no copy
    involves a party (the claim may name the wrong sender), every copy in scope is kept."""
    p = a.params
    if not p.quoted_text:
        return []
    rows = messages_with_text(case.data, p.quoted_text)
    if p.device_ids:
        srcs = set(case.data.sources_for(p.device_ids))
        rows = [r for r in rows if r.source_id in srcs]
    apps = [c for c in p.channels if c.strip().lower() != CALL_CHANNEL]
    if p.channels and not apps:
        return []  # calls only: a quote names no message in that scope
    if apps:
        rows = [r for r in rows if channel_ok(r, apps)]
    party_ids = [case.data.account_ids(x.keys) for x in parties(case.data, p)]
    if a.template_id in _TIMED_QUOTES:
        # The time checks' rule: every named party on the message, or no party named.
        return [r for r in rows if not party_ids or involves_all(r, party_ids)]
    if a.template_id == "sender":
        return rows  # the sender check weighs every copy in scope, the wrong sender's too
    accounts = set().union(*party_ids) if party_ids else set()
    involved = [r for r in rows if r.accounts & accounts]
    return involved or rows


def _claimed_rows(case: Case, assumptions: list[Assumption]) -> dict[str, list[Row]]:
    """For each assumption that cites a quote, the messages it points to (by assumption id)."""
    return {
        a.id: _quoted_rows(case, a)
        for a in assumptions
        if a.template_id in _QUOTE_TEMPLATES and a.params.quoted_text
    }


def _persons(case: Case, assumptions: list[Assumption]) -> list[idl.Person]:
    seen: dict[str, idl.Person] = {}
    for a in assumptions:
        if a.template_id in _IDENTITY_TEMPLATES:
            for pid in a.params.person_ids:
                p = case.person(pid)
                if p is not None and p.words:
                    seen.setdefault(p.id, p)
    return list(seen.values())


def _same_word(a: str, b: str) -> bool:
    """Equal, or one is a short form of the other (its start, three letters or more)."""
    lo, hi = (a, b) if len(a) <= len(b) else (b, a)
    return a == b or (len(lo) >= 3 and hi.startswith(lo))


def _shares_word(person: idl.Person, words: Iterable[str]) -> bool:
    """A saved name shares a part of the person's name: any word of it, middle names too."""
    return any(_same_word(w, pw) for w in words for pw in person.words)


def _intro_conflicts(person: idl.Person, words: list[str]) -> bool:
    """A self-introduction names someone else: no word in common with the person's name, or
    the same first name with a different surname ("Daniel Jones" for Daniel Petrov)."""
    if not _shares_word(person, words):
        return True
    if len(words) > 1 and len(person.words) > 1:
        first_ok = _same_word(words[0], person.words[0])
        # The introduction may be cut after two words ("John Michael" of John Michael Smith),
        # so its second word conflicts only when it is no part of the person's name.
        return first_ok and not any(_same_word(words[-1], w) for w in person.words[1:])
    return False


# ---------------------------------------------------------------- someone else used it


def _intro_rows(case: Case, accounts: set[str]) -> list[Row]:
    """The messages these accounts sent that hold a self-introduction, copies on two phones
    once. Copies share their words, so leaving the other messages out first changes no choice
    _dedupe makes."""
    key = frozenset(accounts)
    if key not in case.intros:
        sent = case.conn.execute(
            "SELECT m.id, m.body FROM messages m"  # noqa: S608  (constant SQL)
            f" WHERE m.sender_account_id IN (SELECT value FROM json_each(?)) AND {NOT_COPY}",
            (json.dumps(sorted(accounts)),),
        )
        ids = [mid for mid, body in sent if _INTRO.search(body or "")]
        rows = [r for r in messages_by_id(case.data, ids) if r.sender in accounts]
        case.intros[key] = _dedupe(case.data, rows)
    return case.intros[key]


def _intro_fits(
    case: Case, keys: set[Key], persons: list[idl.Person]
) -> tuple[list[tuple[Row, str]], str]:
    accounts = case.data.account_ids(keys)
    found: list[tuple[Row, str]] = []
    for row in _intro_rows(case, accounts):
        for m in _INTRO.finditer(row.text or ""):
            if (row.text or "")[m.end() : m.end() + 1] in ("'", "’"):
                continue  # "this is Daniel's phone" names whose phone, not who is writing
            w1 = m.group(1).casefold()
            w2 = (m.group(2) or "").casefold()
            if w1 not in case.ids.known_words:
                continue
            # The second word is read as a surname only when the case knows it as a name word,
            # so "I'm Daniel working today" stays "Daniel".
            known = w2 and w2 not in _NOT_SURNAME and w2 in case.ids.known_words
            words = [w1] + ([w2] if known else [])
            # Folded only to match: the note quotes the words as the message writes them, an
            # accent stored as its own character included (fidelity check, 2026-12-22).
            body, end = row.text or "", m.end(2 if known else 1)
            while unicodedata.combining(body[end : end + 1] or " "):
                end += 1
            named = body[m.start(1) : end]
            if persons and not all(_intro_conflicts(p, words) for p in persons):
                continue  # this one fits the claimed person; a later one may not
            if persons:
                who = " or ".join(cite(p.name) for p in persons)
                note = (
                    f"The account's user gives the name “{cite(named)}”, which does not match "
                    f"{who} as written."
                )
            else:
                note = (
                    f"The account's user gives the name “{cite(named)}”; compare it with the "
                    "person the claim names."
                )
            found.append((row, note))
            break
    searched = f"messages sent by {_account_label(case, keys)} for a user naming themselves"
    return found, searched


# Saved names that say who someone is to the phone's owner, not what they are called.
_ROLE_WORDS = frozenset(
    "me my myself i dad daddy mom mommy mum mother father papa mama bro brother sis sister "
    "son daughter wife husband hubby wifey babe baby bae honey hun love boss work home office "
    "uncle aunt auntie grandma grandpa cousin friend bestie buddy boo kid kids family new old "
    "phone cell mobile main other second private personal".split()
)


def _nickname_of(word: str, name_word: str) -> bool:
    """A familiar form of a name word: the same first three letters ("danny", "dani" of
    "daniel"). Used only to keep a saved name off the list, never to link anyone."""
    return len(word) >= 3 and len(name_word) >= 3 and word[:3] == name_word[:3]


def _name_fits(case: Case, keys: set[Key], persons: list[idl.Person]) -> list[Fit]:
    out: list[Fit] = []
    # Per account and name, as many lines as the phone holding the most such records: its
    # copies on both phones show once, two records on one phone show twice.
    lines: dict[tuple[Key, str, str], int] = {}
    per_phone: dict[tuple[Key, str, str, str], int] = {}
    placed: set[tuple[Key, str]] = set()  # (account, record): a record listed twice
    for k in sorted(keys):
        g = case.ids.groups.get(k)
        if g is None:
            continue
        for s in g.names:
            text = s.text.strip()
            if s.kind == "user name" or "@" in text or not s.words or (k, s.record_id) in placed:
                continue
            if any(_shares_word(p, s.words) for p in persons):
                continue
            if all(w in _ROLE_WORDS for w in s.words):
                continue  # "Dad", "Boss", "Me": how the phone's owner knows them, not a name
            if any(_nickname_of(w, pw) for p in persons for w in s.words for pw in p.words):
                continue  # "Danny" for Daniel: a short form, not someone else
            name = (k, s.kind, text.casefold())  # an account name and a contact are no copies
            n = per_phone[(*name, s.source_id)] = per_phone.get((*name, s.source_id), 0) + 1
            placed.add((k, s.record_id))
            if n <= lines.get(name, 0):
                continue  # a copy of a record already shown, on another phone
            lines[name] = n
            who = " or ".join(cite(p.name) for p in persons)
            extra = f" ({s.note})" if s.note else ""
            out.append(
                Fit(
                    s.record_id,
                    s.source_id,
                    s.locator,
                    s.text,
                    "",
                    f"{cite(s.source_id)} {s.kind} for {cite(g.label)} shares no part of "
                    f"{who}{extra}.",
                )
            )
    return out


_WORD_IN_CLAUSE = (
    r"(?!(?:but|and|so|then|yet|because|though|although|or|until|unless|since|when|while|"
    r"after|before)\b)[^\W\d_]+"
)
_NEGATED = re.compile(
    r"\b(?:never|not|no|cannot|nobody|noone|neither|nor|none|"
    r"(?:did|do|wo|ca|have|was|could|would|should|is|are|were|has|had)n['’]?t|cant|wont)\b"
    # Up to five words between the denial and the verb ("did not have a chance to use"), and an
    # aside between two commas ("did not, in fact, use"), but not across a word that starts a
    # new clause ("no idea but i used his phone") or a single comma ("not now, im using").
    rf"(?:\s+{_WORD_IN_CLAUSE}){{0,5}}(?:\s*,(?:\s+{_WORD_IN_CLAUSE}){{1,3}}\s*,)?"
    rf"(?:\s+{_WORD_IN_CLAUSE}){{0,5}}\s*$",
    re.IGNORECASE,
)


# "his phone number", "his phone's number", "her phone call": a contact detail or a call, not
# the device.
_NUMBER_AFTER = re.compile(
    r"(?:['’]s)?\s*(?:number|num|no\b|nr\b|#|(?:a\s+)?(?:calls?|ring)\b)", re.IGNORECASE
)


def _handoff(body: str, app: str, claimed_app: str) -> re.Match[str] | None:
    """The first words in a message about using another person's phone, account or login that
    bear on a message sent on claimed_app."""
    for m in _HANDOFF.finditer(body):
        if _NEGATED.search(body[max(0, m.start() - 60) : m.start()]):
            continue  # "i never used his account" denies a hand-off
        if (m.group("whose1") or m.group("whose") or m.group("whose3") or "").casefold() == "my":
            continue  # logging in on one's own phone or account names no one else's
        thing = (m.group("thing") or m.group("thing2") or m.group("thing3") or "").casefold()
        if thing in _APP_WORDS:
            ok = _APP_WORDS[thing] == claimed_app.strip().casefold()
        elif thing in _DEVICE_WORDS:
            ok = True
        else:  # an account, a login, signed in: only in a conversation on the same app
            ok = app.strip().casefold() == claimed_app.strip().casefold()
        if ok and _NUMBER_AFTER.match(body, m.end()) is None:
            return m
    return None


def _handoff_fits(case: Case, claimed: list[Row]) -> tuple[list[tuple[Row, str]], str]:
    pad = timedelta(days=HANDOFF_DAYS)
    out: dict[str, tuple[Row, str]] = {}
    claimed_ids = {r.id for r in claimed}
    spans: list[str] = []
    # Per phone, the claimed messages in time order, each with its place in the claim, so the
    # phone's records near them are read once however many messages are claimed.
    anchors: dict[str, list[tuple[datetime, int, Row]]] = {}
    for i, c in enumerate(claimed):
        if c.ts_utc is None:
            continue
        spans.append(
            f"{cite(c.source_id)} from {_day(c.ts_utc - pad)} to {_day(c.ts_utc + pad)} UTC"
        )
        anchors.setdefault(c.source_id, []).append((c.ts_utc, i, c))
    for sid, near in anchors.items():
        near.sort(key=lambda x: (x[0], x[1]))
        times = [t for t, _, _ in near]
        for r in _phone_rows(case, sid, [(t - pad, t + pad) for t in times]):
            if r.kind != "message" or r.ts_utc is None:
                continue
            # The claimed messages within the pad of this one, exactly, in the claim's order.
            lo = bisect_left(times, r.ts_utc - pad)
            hi = bisect_right(times, r.ts_utc + pad)
            for _, _, c in sorted(near[lo:hi], key=lambda x: x[1]):
                m = _handoff(r.text or "", r.app, c.app)
                if m is None:
                    continue
                out[r.id] = (
                    replace(r, recipients=_recipients(case, r.id)),
                    f"The message itself speaks of using another person's phone, account or "
                    f"login (“{cite(m.group(0))}”)."
                    if r.id in claimed_ids
                    else f"Speaks of using another person's phone, account or login "
                    f"(“{cite(m.group(0))}”), on the same phone near the message.",
                )
                break
    # Nearest first to any claimed message on the record's own phone, measured on every copy
    # before copies on the other phone are dropped.
    gap: dict[tuple[str, ...], float] = {}
    for r, _ in out.values():
        d = min(abs((r.ts_utc - t).total_seconds()) for t, _, _ in anchors[r.source_id])  # type: ignore[operator]
        k = _copy_key(case.data, r)
        gap[k] = min(d, gap.get(k, d))
    rows = sorted(
        _dedupe(case.data, [r for r, _ in out.values()]),
        key=lambda r: (gap[_copy_key(case.data, r)], r.ts_utc, r.id),
    )
    found = [out[r.id] for r in rows]
    searched = (
        "messages on " + "; ".join(dict.fromkeys(spans)) + " for words about using another "
        "person's phone, account or login"
        if spans
        else ""
    )
    return found, searched


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else None


def _multi_owner_fits(case: Case, keys: set[Key], persons: list[idl.Person]) -> list[Fit]:
    out: list[Fit] = []
    # Phones an expert confirmed as the named people's: a proposed stipulation is not ownership.
    named = {p.id for p in persons}
    theirs = {
        d for _, d, pid, status in case.data.stipulations if status == "confirmed" and pid in named
    }
    for k in sorted(keys):
        g = case.ids.groups.get(k)
        if g is None or len(set(g.owner_devices)) < 2:
            continue
        if theirs and set(g.owner_devices) <= theirs:
            continue  # every phone belongs to the people the claim names: no one else
        devices = sorted(set(g.owner_devices))
        rep = next(a for a in g.account_ids if case.data.accounts[a].device_id == devices[0])
        src, loc = case.ids.account_refs.get(rep, ("", ""))
        phones = ", ".join(cite(case.ids.device_labels.get(d, d)) for d in devices)
        out.append(
            Fit(
                rep,
                src,
                loc,
                "",  # the label is Mabillon's composition of the account, not text the case holds
                "",
                f"{cite(g.label)} is an owner account on more than one phone ({phones}); a "
                "message from it may have been written on any of them.",
                label="An owner account on more than one phone",
            )
        )
    return out


def _other_user(
    case: Case, assumptions: list[Assumption], keep_empty: bool = False
) -> Alternative | None:
    mine = [a for a in assumptions if a.template_id in _IDENTITY_TEMPLATES]
    if not mine:
        return None
    claimed_by_quote = _claimed_rows(case, mine)
    fits: list[Fit] = []
    searched: list[str] = []
    # The statements that found something, by the people they name: what each found, for one
    # sentence that counts the records of all of them.
    against: dict[str, list[_Found]] = {}
    held_by: dict[str, set[Key]] = {}  # the accounts those statements are about
    about_account = all(a.template_id == "person_identity" for a in mine)
    hand_pairs: list[tuple[Row, str]] = []  # collapsed across statements, as copies may repeat
    for a in mine:
        before = len(fits)
        # Each statement on its own: its accounts against its own people, so a name another
        # statement gives for another account never hides a conflict here.
        claimed = claimed_by_quote.get(a.id, [])
        # The accounts that sent the quote: those of the statement's own parties when any copy
        # was sent from one, so another sender's copy of the same words ("ok") never brings that
        # sender's names in as someone else behind this account. When no copy was sent by a
        # party, the claim may name the wrong sender, and every sender is weighed.
        party_accounts = set().union(
            set(), *(case.data.account_ids(x.keys) for x in parties(case.data, a.params))
        )
        senders = [r for r in claimed if r.sender in party_accounts] or claimed
        keys: set[Key] = set()
        for r in senders:
            acc = case.data.accounts.get(r.sender or "")
            if acc is not None:
                keys.add(acc.key)
        for aid in a.params.account_ids:
            acc = case.data.accounts.get(aid)
            if acc is not None:
                keys.add(acc.key)
        if a.params.handles:
            for p in parties(case.data, a.params)[len(a.params.person_ids) :]:
                keys |= p.keys
        persons = _persons(case, [a])
        if keys:
            if persons or a.template_id == "person_identity":  # a name, or a claim about it
                intros, s = _intro_fits(case, keys, persons)
                searched.append(s)
                fits += [_fit(case, r, n) for r, n in _sorted_pairs(intros)]
            if persons:
                fits += _name_fits(case, keys, persons)
                searched.append(f"names saved for {_account_label(case, keys)}")
            fits += _multi_owner_fits(case, keys, persons)
            searched.append("which phones hold each account as their own")
        hands: list[tuple[Row, str]] = []
        if claimed:
            hands, s = _handoff_fits(case, claimed)
            if s:
                searched.append(s)
            hand_pairs += hands
        if hands or len(fits) > before:
            who = " or ".join(cite(p.name) for p in persons)
            against.setdefault(who, []).append((hands, fits[before:]))
            held_by.setdefault(who, set()).update(keys)
    # A hand-off message held on both phones, found by statements about each, shows once.
    # Hand-off words near the message come first: evidence about the message itself, ahead of
    # names and introductions from the account's whole history.
    fits = _merge(_collapse(case, hand_pairs) + fits)
    if not fits and not keep_empty:
        return None
    title = (
        "Someone else may be behind the account"
        if about_account
        else "Someone else may have written it"
    )
    sentences: list[tuple[int, str]] = []
    for who, found in against.items():
        n = _listed(case, found)
        # each record's own line names its account
        one = len(held_by[who]) < 2
        using = "using the account or phone" if one else "using one of the accounts or phones"
        words = (
            f"For the statement{'s' if len(found) > 1 else ''} naming {who}: {n} record(s) point "
            f"to someone else {using}."
            if who
            else f"{n} record(s) give {'the' if one else 'an'} account's user a name, or point to "
            f"another person {using}; compare them with the person the claim names."
        )
        sentences.append((n, words))
    return Alternative(
        "other_user",
        "authorship",
        title,
        _counts(sentences, len(fits)),
        tuple(fits[:MAX_FITS]),
        len(fits),
        _searched(searched),
        tuple(a.id for a in mine),
    )


_Period = tuple[str, datetime, datetime]  # a stated time: its words, start and end


# What one statement found: hand-off rows, whose copies on two phones share a line, and lines.
_Found = tuple[list[tuple[Row, str]], list[Fit]]


def _listed(case: Case, found: list[_Found]) -> int:
    """How many lines the records these statements found make in the list: a record two of them
    found, or a copy of it on another phone, is one."""
    pairs = [p for hands, _ in found for p in hands]
    return len(_merge(_collapse(case, pairs) + [f for _, own in found for f in own]))


def _counts(sentences: list[tuple[int, str]], total: int) -> str:
    """The summary: each sentence with the number it states, and the number listed when the
    sentences share records, so what the reader adds up is what the list shows."""
    words = " ".join(w for _, w in sentences)
    if sum(n for n, _ in sentences) != total:
        words += f" Each is listed once, {total} record(s) in all."
    return words


def _merge(fits: list[Fit]) -> list[Fit]:
    """One line per record: a record that fits twice shows once, with both notes."""
    out: dict[str, Fit] = {}
    for f in fits:
        if f.record_id in out:
            prev = out[f.record_id]
            if f.note in prev.note:
                continue  # the same finding from another statement
            out[f.record_id] = replace(prev, note=f"{prev.note} {f.note}")
        else:
            out[f.record_id] = f
    return list(out.values())


def _collapse(case: Case, pairs: Iterable[tuple[Row, str]], name_copies: bool = False) -> list[Fit]:
    """One line per record across every statement. A record found again adds its note to its
    line. Copies on different phones share lines: the n-th identical row on a phone joins the
    n-th line of that copy key, so a key shows as many lines as the phone holding the most such
    rows (as in _dedupe), whichever phone comes first. name_copies prefixes a note that a copy
    on another phone adds with that phone, for notes that read the copy on its own phone."""
    fits: list[Fit] = []
    lines: dict[tuple[str, ...], list[int]] = {}  # copy key -> its lines, as indexes in fits
    count: dict[tuple[tuple[str, ...], str], int] = {}  # (copy key, phone) -> rows placed
    at: dict[str, int] = {}  # record id -> index in fits
    for r, note in pairs:
        i = at.get(r.id)
        if i is None:
            key = _copy_key(case.data, r)
            n = count.get((key, r.source_id), 0)
            count[(key, r.source_id)] = n + 1
            slots = lines.setdefault(key, [])
            if n >= len(slots):
                slots.append(len(fits))
                at[r.id] = len(fits)
                fits.append(_fit(case, r, note))
                continue
            i = at[r.id] = slots[n]
        old = fits[i]
        if name_copies and r.source_id != old.source_id:
            note = f"{cite(r.source_id)}'s copy: {note}"
        if note not in old.note:
            fits[i] = replace(old, note=f"{old.note} {note}")
    return fits


def _sorted_pairs(pairs: list[tuple[Row, str]]) -> list[tuple[Row, str]]:
    notes = {r.id: n for r, n in pairs}
    return [(r, notes[r.id]) for r in _by_time(r for r, _ in pairs)]


def _joined(values: list[str]) -> str:
    return ", ".join(cite(v) for v in dict.fromkeys(values))


def _searched(parts: list[str]) -> str:
    parts = [p for p in dict.fromkeys(parts) if p]
    return ("Searched " + "; ".join(parts) + ".") if parts else ""


# ---------------------------------------------------------------- another clock


def _clock_rows(case: Case, a: Assumption, claimed: dict[str, list[Row]]) -> list[Row]:
    p = a.params
    if p.quoted_text:
        return claimed.get(a.id, [])
    if CALL_CHANNEL in p.channels:
        # The same scope as the time check: the named phones, and every named party on the call.
        party_ids = [case.data.account_ids(x.keys) for x in parties(case.data, p)]
        if not party_ids or not all(party_ids):
            return []
        sources = set(case.data.sources_for(p.device_ids))
        rows = calls_for_accounts(case.data, set().union(*party_ids))
        if p.duration_s:
            length = p.duration_s
            rows = [r for r in rows if length_fits(case.data, r.id, r.duration_s, length)]
        owners = owners_calls(case.data, p, rows, party_ids) if len(party_ids) == 2 else set()
        return [
            r
            for r in rows
            if r.source_id in sources
            and channel_ok(r, p.channels)
            and (involves_all(r, party_ids) or r.id in owners)
        ]
    return []


def _clock(
    case: Case, assumptions: list[Assumption], keep_empty: bool = False
) -> Alternative | None:
    # Only record_time: a weekday_date window is the day a message refers to, counted from its
    # send date, so another clock would move the target day too. Reading the send time alone on
    # another clock against the old target would mislead.
    mine = [a for a in assumptions if a.template_id == "record_time" and a.params.window]
    if not mine:
        return None
    claimed = _claimed_rows(case, mine)
    pairs: list[tuple[Row, str]] = []
    used: list[str] = []
    tried: list[str] = []  # the statements searched, for keep_empty
    # Every copy is read on its own phone's clocks (phones can print different offsets). A
    # record shows once, from the first copy whose reading fits, across every statement; a copy
    # on another phone that fits too adds its own reading to that line.
    for a in mine:
        window = a.params.window
        wall = _wall(window) if window is not None else None
        if window is None or wall is None:
            continue
        tried.append(a.id)
        rows: list[tuple[Row, datetime, ZoneInfo]] = []
        for r in _clock_rows(case, a, claimed):
            at = r.ts_utc
            if at is None or in_window(at, window):
                continue  # no usable time, or inside the stated time on the real clock
            tz = case.data.tz_for(r.source_id)
            if tz is None:
                continue  # the phone's own zone is unknown, so no reading is "another" clock
            if wall[0] <= at.astimezone(tz).replace(tzinfo=None) <= wall[1]:
                continue  # the stated time fits on the phone's own clock too; no other clock needed
            rows.append((r, at, tz))
        offsets = case.offsets(r.id for r, _, _ in rows)  # only for records still in the running
        for r, at, tz in rows:
            own = at.astimezone(tz).utcoffset()
            readings: list[tuple[str, datetime]] = []
            off = offsets.get(r.id)
            if off is not None and timedelta(minutes=off) != own:
                printed = (at + timedelta(minutes=off)).replace(tzinfo=None)
                readings.append((f"the clock the report printed ({_offset_text(off)})", printed))
            if own != timedelta(0) and off != 0:
                readings.append(("UTC", at.replace(tzinfo=None)))
            for label, t in readings:
                if wall[0] <= t <= wall[1]:
                    phone = (
                        f"on the phone's own clock ({case.data.sources[r.source_id].tz}) it is "
                        f"{local_str(case.data, r)}"
                    )
                    pairs.append(
                        (
                            r,
                            f"Read on {label}, this record is at {_day(t)}, inside the stated "
                            f"time {cite(window.raw)}; {phone}.",
                        )
                    )
                    used.append(a.id)
                    break
    fits = _collapse(case, pairs, name_copies=True)  # each record once, every copy's reading
    if not fits and not (keep_empty and tried):
        return None
    return Alternative(
        "clock",
        "timing",
        "The stated time may come from another clock",
        "The time the document states fits these records only when they are read on the clock "
        "the report printed, or in UTC, instead of on the phone's own clock.",
        tuple(fits[:MAX_FITS]),
        len(fits),
        "Searched the records each time statement names (by its quoted words, or the call's "
        "parties and length) and read each on the phone's own clock, the report's printed clock "
        "and UTC.",
        tuple(dict.fromkeys(used or tried)),
    )


# ---------------------------------------------------------------- the day boundary


def _message_count(case: Case, accounts: set[str]) -> int:
    """How many messages name these accounts, near enough to pick the side with fewer."""
    ids = json.dumps(sorted(accounts))
    return case.conn.execute(
        "SELECT (SELECT COUNT(*) FROM messages"
        "  WHERE sender_account_id IN (SELECT value FROM json_each(?)))"
        " + (SELECT COUNT(*) FROM message_recipients"
        "  WHERE account_id IN (SELECT value FROM json_each(?)))",
        (ids, ids),
    ).fetchone()[0]


def _between(case: Case, sets: list[set[str]]) -> list[Row]:
    """The records with a time that name every side, messages then calls, each in id order.
    A record that names every side names the one with the fewest messages, so only that side's
    are read, not the phone owner's every message."""
    key = tuple(frozenset(s) for s in sets)
    if key not in case.between:
        few = min(sets, key=lambda s: _message_count(case, s))
        rows = messages_for_accounts(case.data, few) + calls_for_accounts(case.data, few)
        case.between[key] = [r for r in rows if r.ts_utc is not None and involves_all(r, sets)]
    return case.between[key]


def _party_rows(
    case: Case, a: Assumption
) -> tuple[list[Row], list[set[str]], frozenset[str]] | None:
    """The records between a statement's sides, its sides' accounts, and which of the records
    name the other side only and are read as the phone owner's by the confirmed stipulation, as
    the count, absence, caller and time checks read them (`owners_calls`, `owners_messages`;
    a LEAPP call log and its received texts)."""
    ps = parties(case.data, a.params)
    sets = [case.data.account_ids(p.keys) for p in ps]
    if len(sets) < 2 or not all(sets):
        return None
    both = _between(case, sets)
    owners = _owners_rows(case, a.params, sets) if len(sets) == 2 else []
    ids = frozenset(r.id for r in owners) - {r.id for r in both}
    return [*both, *(r for r in owners if r.id in ids)], sets, ids


def _owners_rows(case: Case, p: AssumptionParams, sets: list[set[str]]) -> list[Row]:
    """The records with a time that name the phone owner's other side alone."""
    pids: list[str | None] = [*p.person_ids, *([None] if p.account_ids or p.handles else [])]
    if len(pids) != 2:
        return []
    phones = p.device_ids or [d for (d,) in case.conn.execute("SELECT id FROM devices")]
    owner_at = {phone_side(case.data, d, pids) for d in phones} - {None}
    out: dict[str, Row] = {}
    for at in sorted(x for x in owner_at if x is not None):
        other = sets[1 - at]
        for rows, mine in (
            (calls_for_accounts(case.data, other), owners_calls),
            (messages_for_accounts(case.data, other), owners_messages),
        ):
            ids = mine(case.data, p, rows, sets)
            out |= {r.id: r for r in rows if r.id in ids and r.ts_utc is not None}
    return list(out.values())


_BY_OWNER = (
    " It names only the other side, and is read as the phone owner's by the confirmed stipulation."
)


def _day_boundary(
    case: Case, assumptions: list[Assumption], keep_empty: bool = False
) -> Alternative | None:
    fits: list[Fit] = []
    used: list[str] = []
    tried: list[str] = []  # the statements searched, for keep_empty
    summaries: list[str] = []
    pairs: list[tuple[Row, str]] = []
    for a in assumptions:
        window = a.params.window
        if a.template_id not in _WINDOW_TEMPLATES or window is None or window.tz == "UTC":
            continue
        wall = _wall(window)
        got = _party_rows(case, a)
        if wall is None or got is None:
            continue
        tried.append(a.id)
        # A message count counts messages only, so a call cannot move it; no_contact covers calls.
        msgs_only = a.template_id == "message_count"
        srcs = set(case.data.sources_for(a.params.device_ids))
        rows = _dedupe(
            case.data,
            [
                r
                for r in got[0]
                if r.source_id in srcs
                and channel_ok(r, a.params.channels)
                and not (msgs_only and r.kind == "call")
            ],
        )
        lo, hi = wall[0].replace(tzinfo=UTC), wall[1].replace(tzinfo=UTC)
        stated = {r.id for r in rows if r.ts_utc and in_window(r.ts_utc, window)}
        as_utc = {r.id for r in rows if r.ts_utc and lo <= r.ts_utc <= hi}
        moved = [r for r in rows if (r.id in stated) != (r.id in as_utc)]
        if not moved:
            continue
        used.append(a.id)
        summaries.append(
            f"Read in UTC instead of {cite(window.tz)}, the stated dates {cite(window.raw)} "
            f"hold {len(as_utc)} record(s) between these parties instead of {len(stated)}."
        )
        for r in _by_time(moved):
            zone = cite(window.tz)
            side = (
                f"inside them read in the stated zone {zone}, outside them in UTC"
                if r.id in stated
                else f"outside them read in the stated zone {zone}, inside them in UTC"
            )
            owned = _BY_OWNER if r.id in got[2] else ""
            pairs.append(
                (r, f"For the stated dates {cite(window.raw)}, this record is {side}.{owned}")
            )
    fits = _collapse(case, pairs)  # a record two statements both move shows once
    if not fits and not (keep_empty and tried):
        return None
    return Alternative(
        "day_boundary",
        "timing",
        "The day boundary depends on the time zone",
        " ".join(dict.fromkeys(summaries)),
        tuple(fits[:MAX_FITS]),
        len(fits),
        "Searched messages (and calls, for a statement of no contact) between the parties the "
        "claim names, on the apps it names, and compared the stated dates in the stated zone "
        "with the same dates in UTC.",
        tuple(used or tried),
    )


# ---------------------------------------------------------------- another app


def _side_names(case: Case, a: Assumption) -> str:
    """The parties of a statement, by name, or by account where it gives no person."""
    out = []
    for i, side in enumerate(parties(case.data, a.params)):
        p = case.person(a.params.person_ids[i]) if i < len(a.params.person_ids) else None
        out.append(cite(p.name) if p is not None else _account_label(case, side.keys))
    return " and ".join(out)


def _other_app(
    case: Case, assumptions: list[Assumption], keep_empty: bool = False
) -> Alternative | None:
    fits: list[Fit] = []
    used: list[str] = []
    tried: list[str] = []  # the statements searched, for keep_empty
    # What was found between each two people, inside each window and outside each set of apps:
    # one sentence for each, so no sentence adds up records of different people.
    found: dict[tuple[frozenset[frozenset[str]], _Period, str, str], list[_Found]] = {}
    who: dict[frozenset[frozenset[str]], str] = {}
    several: set[frozenset[frozenset[str]]] = set()
    for a in assumptions:
        p = a.params
        apps = [c for c in p.channels if c.strip().lower() != CALL_CHANNEL]
        if (
            p.window is None
            or not apps
            or a.template_id not in {*_SILENCE_TEMPLATES, "message_count"}
        ):
            continue
        got = _party_rows(case, a)
        if got is None:
            continue
        tried.append(a.id)
        window = p.window
        srcs = set(case.data.sources_for(p.device_ids))
        others = [
            r
            for r in got[0]
            if r.source_id in srcs
            and r.ts_utc
            and in_window(r.ts_utc, window)
            and not channel_ok(r, p.channels)
            # a message that may be on a service the statement names (its service not given,
            # or an SMS that may be an MMS) is not shown as outside it
            and not channel_maybe(r, p.channels)
        ]
        others = _dedupe(case.data, others)
        if not others:
            continue
        used.append(a.id)
        services = {c.strip().lower() for c in apps} & SERVICE_CHANNELS
        elsewhere = "other services, apps or calls" if services else "other apps or calls"
        pairs: list[tuple[Row, str]] = []
        shared = False
        for r in _by_time(others):
            what = "A call" if r.kind == "call" else f"A {cite(r.app)} message"
            if r.kind == "message" and services and r.service:
                what += f" stored as {r.service}"
            whose = "the same people"
            if on_shared_accounts(case.data, p.person_ids, [r.id]):
                whose, shared = "accounts of the same people, one with several users,", True
            pairs.append(
                (
                    r,
                    f"{what} between {whose} inside {cite(window.raw)}, outside "
                    f"{_joined(apps)}." + (_BY_OWNER if r.id in got[2] else ""),
                )
            )
        sides = frozenset(frozenset(s) for s in got[1])
        # an account several people use does not show who was in contact
        who.setdefault(sides, _side_names(case, a))
        if shared:
            several.add(sides)
        period = (window.raw, window.start_utc, window.end_utc)
        found.setdefault((sides, period, _joined(apps), elsewhere), []).append((pairs, []))
    fits = _collapse(case, [p for fs in found.values() for pairs, _ in fs for p in pairs])
    if not fits and not (keep_empty and tried):
        return None
    sentences: list[tuple[int, str]] = []
    periods = {period for _, period, _, _ in found}
    for (sides, period, named, elsewhere), fs in found.items():
        n = _listed(case, fs)
        raw, start, end = period
        inside = cite(raw)
        if sum(p[0] == raw for p in periods) > 1:  # "that night" of two dates
            inside += f" ({_day(start)} to {_day(end)} UTC)"
        people = "the same people" if len(who) == 1 else who[sides]
        if sides in several:
            people = f"accounts of {people}, one with several users,"
        sentences.append(
            (
                n,
                f"Inside {inside} {people} were in contact outside {named}: {n} record(s) on "
                f"{elsewhere}.",
            )
        )
    return Alternative(
        "other_app",
        "completeness",
        "The conversation may have gone on another app",
        _counts(sentences, len(fits)),
        tuple(fits[:MAX_FITS]),
        len(fits),
        "Searched messages and calls between the parties the claim names, inside its window, on "
        "every app it does not name.",
        tuple(used or tried),
    )


# ---------------------------------------------------------------- a whole app gone quiet

# Every message and call on one phone. Times are compared in Python as datetimes, to the
# microsecond, never as text or through SQLite's millisecond julianday().
_PHONE_MESSAGES = (
    "SELECT m.id, 'message', m.source_id, t.app, m.sender_account_id, m.ts_utc, m.ts_raw,"
    " m.body, NULL, NULL FROM messages m JOIN threads t ON t.id = m.thread_id"
    " WHERE m.source_id = ?"
)
_PHONE_CALLS = (
    "SELECT c.id, 'call', c.source_id, c.app, c.from_account_id, c.ts_utc, c.ts_raw, NULL,"
    " c.duration_s, c.to_account_id FROM calls c WHERE c.source_id = ?"
)
# Whether a stored time may fall on one of some days. A time not written as a day first may be
# any day, so it is always read.
_ON_DAYS = (
    " AND (substr({0}, 1, 10) IN (SELECT value FROM json_each(?))"
    " OR {0} NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*')"
)


def _days(spans: Iterable[tuple[datetime, datetime]]) -> set[str]:
    """Every day a stored time inside one of these spans may be written with. An offset moves
    the written day by one at most, so a day is added at each end."""
    out: set[str] = set()
    for start, end in spans:
        first, last = (t.astimezone(UTC).date().toordinal() for t in (start, end))
        for n in range(max(first - 1, 1), min(last + 1, date.max.toordinal()) + 1):
            out.add(date.fromordinal(n).isoformat())
    return out


def _phone_row(case: Case, r: tuple) -> Row:
    # A call's callee is read here; a message's recipients only for the edges shown.
    to = (r[9],) if r[9] else ()
    return Row(
        r[0], r[1], r[2], r[3], r[4], to, case.data.usable(r[2], _parse(r[5])), r[6], r[7], r[8]
    )


def _phone_rows(case: Case, sid: str, spans: Iterable[tuple[datetime, datetime]]) -> list[Row]:
    """One phone's messages and calls near these spans: every record with a time in one of them,
    and others the caller still has to compare. A large phone holds far more than a claim needs."""
    days = json.dumps(sorted(_days(spans)))
    found = case.conn.execute(
        _PHONE_MESSAGES
        + _ON_DAYS.format("m.ts_utc")
        + " UNION ALL "
        + _PHONE_CALLS
        + _ON_DAYS.format("c.ts_utc"),
        (sid, days, sid, days),
    )
    return [_phone_row(case, r) for r in found]


def _phone_record(case: Case, sid: str, kind: str, record_id: str) -> Row:
    sql = _PHONE_MESSAGES + " AND m.id = ?" if kind == "message" else _PHONE_CALLS + " AND c.id = ?"
    return _phone_row(case, case.conn.execute(sql, (sid, record_id)).fetchone())


def _app_times(case: Case, sid: str, app: str) -> list[tuple[datetime | None, str, str]]:
    """The time, id and kind of each record an app has on one phone (its name's letter case and
    outer spaces aside), read once per case."""
    key = (sid, app.strip().casefold())
    if key not in case.app_times:
        named = [
            a
            for (a,) in case.conn.execute(
                "SELECT app FROM threads UNION SELECT app FROM calls WHERE source_id = ?", (sid,)
            )
            if a.strip().casefold() == key[1]
        ]
        case.app_times[key] = [
            (case.data.usable(sid, _parse(ts)), rid, kind)
            for ts, rid, kind in case.conn.execute(
                "SELECT m.ts_utc, m.id, 'message' FROM messages m JOIN threads t"
                " ON t.id = m.thread_id"
                " WHERE m.source_id = ? AND t.app IN (SELECT value FROM json_each(?))"
                " UNION ALL SELECT ts_utc, id, 'call' FROM calls"
                " WHERE source_id = ? AND app IN (SELECT value FROM json_each(?))",
                (sid, json.dumps(named)) * 2,
            )
        ]
    return case.app_times[key]


def _app_quiet(
    case: Case, assumptions: list[Assumption], keep_empty: bool = False
) -> Alternative | None:
    pairs: list[tuple[Row, str]] = []
    used: list[str] = []
    tried: list[str] = []  # the statements searched, for keep_empty
    # Per app and window, the phones where that app is quiet: one sentence each, so no sentence
    # joins an app to a window it was not found quiet in.
    quiet: dict[tuple[str, str, datetime, datetime], list[str]] = {}
    for a in assumptions:
        p = a.params
        apps = [c for c in p.channels if c.strip().lower() != CALL_CHANNEL]
        if a.template_id not in _SILENCE_TEMPLATES or p.window is None or not apps:
            continue
        tried.append(a.id)
        window = p.window
        for app in apps:
            for sid in case.data.sources_for(p.device_ids):
                mine_ = _app_times(case, sid, app)
                if not mine_:
                    continue  # this phone holds no records of the app at all
                if any(t is None or in_window(t, window) for t, _, _ in mine_):
                    continue  # the app has records in the window, or some that cannot be placed
                rest = sum(
                    1
                    for r in _phone_rows(case, sid, [(window.start_utc, window.end_utc)])
                    if r.app.strip().casefold() != app.strip().casefold()
                    and r.ts_utc
                    and in_window(r.ts_utc, window)
                )
                if not rest:
                    continue  # the whole phone is quiet; the gaps view covers that
                used.append(a.id)
                # Keyed by the resolved window too: one wording can mean different periods.
                key = (app, window.raw, window.start_utc, window.end_utc)
                phones = quiet.setdefault(key, [])
                phones.append(f"{cite(sid)} ({rest} other record(s))")
                before = [x for x in mine_ if x[0] < window.start_utc]  # type: ignore[operator]
                after = [x for x in mine_ if x[0] > window.end_utc]  # type: ignore[operator]
                edges = (
                    ("last before", max(before, default=None)),
                    ("first after", min(after, default=None)),
                )
                for edge, at in edges:
                    if at is None:
                        continue
                    row = _phone_record(case, sid, at[2], at[1])
                    if row.kind == "message":  # copies are told apart by who they went to
                        row = replace(row, recipients=_recipients(case, row.id))
                    pairs.append(
                        (
                            row,
                            f"The {edge} {cite(window.raw)} on {cite(sid)}: its nearest "
                            f"{cite(app)} record in any conversation.",
                        )
                    )
    # An edge two windows share, or its copy on the other phone, shows once with each note.
    fits = _collapse(case, pairs)
    if not fits and not (keep_empty and tried):
        return None
    return Alternative(
        "app_quiet",
        "completeness",
        "The whole app is quiet, not one conversation",
        " ".join(
            f"{cite(app)} has no record in any conversation in {cite(window)} on "
            f"{'; '.join(dict.fromkeys(phones))}, while the phone's other apps and calls go on."
            for (app, window, _, _), phones in quiet.items()
        )
        + " A silence across a whole app can come from the app or the extraction, not only from "
        "one conversation.",
        tuple(fits[:MAX_FITS]),
        len(fits),
        "Searched every conversation of the app the claim names on each phone that holds the "
        "app, inside the claim's window, and counted the phone's other records then.",
        tuple(dict.fromkeys(used or tried)),
    )


# ---------------------------------------------------------------- a curated report


def _curated(
    case: Case, assumptions: list[Assumption], keep_empty: bool = False
) -> Alternative | None:
    mine = [
        a
        for a in assumptions
        if a.template_id in {*_SILENCE_TEMPLATES, "message_count"} and a.params.window
    ]
    if not mine:
        return None
    sids: list[str] = []
    for a in mine:
        sids += case.data.sources_for(a.params.device_ids)
    fits: list[Fit] = []
    for sid in dict.fromkeys(sids):
        name, fid, ext = case.files.get(sid, (sid, "unknown", "unknown"))
        notes = []
        if fid == Fidelity.CURATED_REPORT.value:
            notes.append(
                "is an examiner-curated report: records the examiner left out are not in it"
            )
        elif fid == Fidelity.UNKNOWN.value:
            notes.append("does not say whether it holds the full extraction")
        if ext == "logical":
            notes.append(
                "comes from a logical extraction, which holds what the phone's apps still showed "
                "when it was extracted"
            )
        if notes:
            fits.append(Fit(sid, sid, "", name, "", f"{cite(name)} " + "; it ".join(notes) + "."))
    if not fits and not keep_empty:
        return None
    return Alternative(
        "curated",
        "completeness",
        "The report may not hold every record",
        "A count, a silence or an event read from these sources rests on what they hold, and "
        "they may not hold everything the phone did.",
        tuple(fits[:MAX_FITS]),
        len(fits),
        "Read each source's recorded coverage and extraction type.",
        tuple(a.id for a in mine),
    )


# ---------------------------------------------------------------- the same words elsewhere


def _words(text: str) -> list[str]:
    out = []
    for w in _WORD.findall(text.casefold()):
        if w not in _STOP and w not in out:
            out.append(w)
    return out


def _same_words(
    case: Case, assumptions: list[Assumption], keep_empty: bool = False
) -> Alternative | None:
    mine = [a for a in assumptions if a.template_id == "meaning" and a.params.quoted_text]
    pairs: list[tuple[Row, str]] = []
    used: list[str] = []
    tried: list[str] = []  # the statements searched, for keep_empty
    # Copy key -> seconds from the nearest quoted message. Keyed by copy, not record id: copies
    # share a line, and each copy's distance from its own phone's quote counts for the line.
    near: dict[tuple[str, ...], float] = {}
    for a in mine:
        qt = a.params.quoted_text or ""
        words = _words(qt)
        claimed = _quoted_rows(case, a)
        if not words or not claimed:
            continue
        tried.append(a.id)
        copies = {_copy_key(case.data, r) for r in claimed}
        claimed_ids = {r.id for r in claimed}
        # Each quoted message's time, by its conversation: a match is near only to a quote in
        # its own conversation.
        quoted_at: dict[str, list[datetime]] = {}
        thread_ids = _thread_ids(case, [r.id for r in claimed])
        for r in claimed:
            times = quoted_at.setdefault(thread_ids[r.id], [])
            if r.ts_utc is not None:
                times.append(r.ts_utc)
        pattern = re.compile(r"\b(?:" + "|".join(re.escape(w) for w in words) + r")\b", re.I)
        found: list[tuple[Row, str]] = []
        thread_of: dict[str, str] = {}
        for tid in quoted_at:
            to = _thread_recipients(case, tid)
            for mid, sid, app, sender, ts, raw, body in case.conn.execute(
                "SELECT m.id, m.source_id, t.app, m.sender_account_id, m.ts_utc, m.ts_raw, m.body"
                " FROM messages m JOIN threads t ON t.id = m.thread_id WHERE m.thread_id = ?"
                " ORDER BY m.ts_utc, m.id",
                (tid,),
            ):
                m = pattern.search(body or "")
                if m is None:
                    continue
                at = case.data.usable(sid, _parse(ts))
                row = Row(mid, "message", sid, app, sender, to.get(mid, ()), at, raw, body)
                if row.id in claimed_ids or _copy_key(case.data, row) in copies:
                    continue  # the claimed message, or its copy on the other phone
                found.append((row, f"Uses “{cite(m.group(0))}” in the same conversation."))
                thread_of[mid] = tid
        rows = _dedupe(case.data, [r for r, _ in found])
        notes = {r.id: n for r, n in found}
        anchor = claimed[0].ts_utc
        pairs += [(r, notes[r.id]) for r in _by_time(rows, anchor)]
        # From every quoted message in the match's own conversation: one quote can stand in
        # several messages. Every copy counts, before copies on the other phone are dropped.
        for r, _ in found:
            gap = min(
                (
                    abs((r.ts_utc - t).total_seconds())
                    for t in quoted_at[thread_of[r.id]]
                    if r.ts_utc
                ),
                default=float("inf"),
            )
            k = _copy_key(case.data, r)
            near[k] = min(gap, near.get(k, gap))
        if rows:
            used.append(a.id)
    fits = _collapse(case, pairs)  # a message, or its copies, two statements share shows once
    # Nearest in time first across every statement, so one quote's far matches never crowd
    # out another quote's near ones.
    key_of = {r.id: _copy_key(case.data, r) for r, _ in pairs}
    fits.sort(key=lambda f: near.get(key_of[f.record_id], float("inf")))
    if not fits and not (keep_empty and tried):
        return None
    return Alternative(
        "same_words",
        "meaning",
        "The words may mean something else here",
        f"The same words appear in {len(fits)} other message(s) of the conversation. How they "
        "are used there may point to another meaning; nearest in time first.",
        tuple(fits[:MAX_FITS]),
        len(fits),
        "Searched every message in the conversation that holds the quoted words, for the "
        "longer words of the quote (four letters or more, common words left out).",
        tuple(used or tried),
    )


# ---------------------------------------------------------------- one claim


def alternatives(
    case: Case, assumptions: list[Assumption], keep_empty: bool = False
) -> list[Alternative]:
    """Every alternative the records raise for one claim's assumptions, in a fixed order.
    Read-only: nothing is written, and the claim's verdict is never read or changed.

    keep_empty also returns each search that applies to the claim but found nothing, with no
    fits and its `searched` text, so a caller can say what was searched (the challenge step,
    core/audit/challenge.py). The report shows only alternatives a record fits."""
    finders = (_other_user, _clock, _day_boundary, _other_app, _app_quiet, _curated, _same_words)
    return [
        _located(case, alt)
        for find in finders
        if (alt := find(case, assumptions, keep_empty)) is not None
    ]

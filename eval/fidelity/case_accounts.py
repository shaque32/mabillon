"""The accounts of a case with the names its files put on them, how much of each a file holds, and
which carry a person's name; the names the claims use that are nobody's yet.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING

from eval.fidelity.case_facts import BY_NAME, Source, entry_for, ways
from eval.fidelity.case_people import listed
from eval.fidelity.case_words import Claim, by_name
from eval.fidelity.page_tree import fold

if TYPE_CHECKING:
    from eval.fidelity.read_words import PageReader

type Key = tuple[str, str]
# what holds a name, in the page's words for one and for several
HELD_BY = {
    "own": ("account name", "account names"),
    "contact": ("saved contact", "saved contacts"),
    "title": ("conversation title", "conversation titles"),
    "printed": ("sender the report prints", "senders the report prints"),
}
_WORD = re.compile(r"[^\W\d_]+(?:-\d+(?![\w-]))?")
# "it's Alex Turner": a sender who names themselves
_NAMES_SELF = re.compile(
    r"(?:^|[^\w])(?:it'?s|it’s|this is|i am|i'm|i’m|im)\s+([^\W\d_]+)(?:[ \t]+([^\W\d_]+))?", re.I
)
_NO_SURNAME = frozenset(
    "btw here again now from bro man lol new too ok okay haha the and dont not just with at in on"
    " calling texting speaking sorry hi hey yo".split()
)
# capitals that stand alone in a claim, and those that are nobody's name: agencies, companies'
# endings, zones, file formats and phone terms
_CAPITALS = re.compile(r"\b[A-Z][A-Z'’\-]{2,}(?:(?<=-)\d+)?(?:\s+[A-Z][A-Z'’\-]{2,})*\b")
_NOBODY = frozenset(
    "SMS MMS RCS UTC GMT EST EDT CST PST GPS DEA FBI ATF HSI NYPD USA LLC INC IMEI IMSI ICCID ESN"
    " MEID SIM USB IP PDF CSV URL WIFI NOTE UFED UFDR AXIOM APP IOS VOIP CDR".split()
)
FULL, ONE_NAME, SURNAME, FIRST, SHORT = 5, 4, 3, 2, 1  # how close a name is to a person's


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def name_words(text: str | None) -> list[str]:
    """A name as its words, two letters or more; "SUBJECT-2" keeps its number."""
    return [w for w in _WORD.findall(nfc(text or "").casefold()) if len(w) >= 2]


def same_name(a: str, b: str) -> bool:
    """Two spellings of one name: case, spaces and stops aside."""
    x, y = (re.sub(r"[\W_]+", "", nfc(n).casefold()) for n in (a, b))
    return (x or a) == (y or b)


def _starts(a: str, b: str) -> bool:
    """One word is the start of the other, three letters or more."""
    short, long = sorted((a, b), key=len)
    return short != long and len(short) >= 3 and long.startswith(short)


def closeness(person: Sequence[str], name: Iterable[str]) -> int:
    """How a name holds a person's name; 0 when it does not."""
    seen = set(name)
    if not person:
        return 0
    first, last, many = person[0], person[-1], len(person) > 1
    ways = (
        (FULL, many and set(person) <= seen),
        (ONE_NAME, not many and first in seen),
        (SURNAME, many and last in seen),
        (FIRST, many and first in seen),
        (SHORT, any(_starts(first, w) for w in seen)),
    )
    return next((level for level, so in ways if so), 0)


def holds_word(needle: str, hay: str) -> bool:
    """A name stands in a text whole, never in a longer word or a handle."""
    return re.search(rf"(?<![\w@]){re.escape(needle)}(?!\w)", hay) is not None


@dataclass
class Name:
    """One name on an account, wherever the files hold it."""

    text: str
    seen: list[tuple[str, str, bool]] = field(default_factory=list)  # what holds it, file, unsure

    @property
    def kinds(self) -> list[str]:
        return [k for k in HELD_BY if k in {x[0] for x in self.seen}]

    @property
    def unsure(self) -> bool:
        """Only a contact list holds it, and it does not say for which app."""
        return all(x[2] for x in self.seen)


@dataclass
class Account:
    """An account and its rows on every phone."""

    key: Key
    app: str
    ident: str
    ids: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)  # whose own account it is
    files: set[str] = field(default_factory=set)  # that list it
    raw: list[tuple[str, str, str, bool]] = field(default_factory=list)  # name, holder, file, ...

    @property
    def label(self) -> str:
        return f"{self.app} {self.ident}{BY_NAME if self.by_name else ''}"

    @property
    def by_name(self) -> bool:
        """The files show it by a name alone (case_facts.by_name_only)."""
        return "\0" in self.key[1]

    @cached_property
    def handle(self) -> list[str]:
        """The words of a user name: not a number's, nor an id's."""
        if self.key[0] == "a phone line" or self.ident.strip().isdigit():
            return []
        return name_words(self.ident)

    @cached_property
    def names(self) -> list[Name]:
        """Each name once: the account's own first, one that may be for another app last. A name
        that only repeats the identifier is none."""
        order = list(HELD_BY)
        found: dict[str, Name] = {}
        for text, holder, file, unsure in self.raw:
            said = nfc(text.strip())
            if said.casefold() != nfc(self.ident.strip()).casefold():
                found.setdefault(said, Name(said)).seen.append((holder, file, unsure))
        for n in found.values():
            n.seen.sort(key=lambda x: (order.index(x[0]), x[1]))
        return sorted(found.values(), key=lambda n: (n.unsure, order.index(n.seen[0][0])))


def _apps_number(title: str, there: Sequence[str]) -> bool:
    """A conversation's title of no letter that holds the number of one who is in it, or one
    longer than a telephone's: its app wrote it, nobody chose it."""
    if re.search(r"[^\d\s:;,._|+/()-]", title) or not title:
        return False
    return re.search(r"\d{16}", title) is not None or any(x in title for x in there)


class Accounts:
    def __init__(self, r: PageReader) -> None:
        self.r, self.f = r, r.facts
        self.of: dict[Key, Account] = {}
        self.at: dict[str, Account] = {}  # by the id of one of its rows
        db = self.f.db
        for aid, app, ident, name, phone, file in db.execute(
            "SELECT id, app, identifier, display_name, device_id, source_id FROM accounts"
            " ORDER BY id"
        ):
            k = r.people.one(aid)
            a = self.at[aid] = self.of.setdefault(k, Account(k, app, ident))
            a.ids.append(aid)
            a.files.add(file)
            a.phones += [phone] if phone else []
            a.raw += [(name, "own", file, False)] if name else []
        self._contacts()
        self._titles()
        self._printed()

    # ---- the names

    def _contacts(self) -> None:
        """A saved number is every app's that uses it, however either writes it; any other entry
        names the account that is exactly that, for an app the list does not state."""
        by: dict[str, list[tuple[Account, str]]] = defaultdict(list)
        for a in self.of.values():
            for x in {self.f.accounts[i][1] for i in a.ids}:
                for k in ways(x):
                    by[k].append((a, x))
        for name, ident, file in self.f.db.execute(
            "SELECT name, identifier, source_id FROM contacts ORDER BY id"
        ):
            if not (name or "").strip():
                continue
            told: dict[Key, bool] = {}
            for a, x in (y for k in ways(ident or "") for y in by.get(k, ())):
                if how := entry_for(ident or "", a.app, x):
                    told[a.key] = how == "id" or told.get(a.key, False)
            for k, unsure in told.items():
                self.of[k].raw.append((name, "contact", file, unsure))

    def saved(self, person: str) -> str | None:
        """An account whose own number a contact list holds under the whole of a person's name,
        however the list and the account write the number."""
        digits = {re.sub(r"\D", "", a.ident.split("@")[0])[-10:]: a for a in self.of.values()}
        for name, ident in self.f.db.execute("SELECT name, identifier FROM contacts ORDER BY id"):
            n = re.sub(r"\D", "", (ident or "").split("@")[0])[-10:]
            if len(n) == 10 and n in digits and closeness(name_words(person), name_words(name)) > 3:
                return digits[n].label
        return None

    def _titles(self) -> None:
        """The title of a conversation with one other account names it; a list of who is in the
        conversation, or a number its app gave it, names nobody."""
        there: dict[str, set[Key]] = defaultdict(set)
        for m in self.f.recs.values():
            if m.kind == "message" and m.thread:
                there[m.thread] |= {self.at[x].key for x in (m.sender, *m.to) if x in self.at}
        for tid, title, file in self.f.db.execute(
            "SELECT id, title, source_id FROM threads WHERE title IS NOT NULL ORDER BY id"
        ):
            others = [k for k in there[tid] if not self.of[k].phones]
            own = [self.of[k].ident for k in there[tid] if self.of[k].phones]
            if len(others) != 1 or _apps_number(title, [*own, self.of[others[0]].ident]):
                continue
            if "\n" not in title and not any(x in title for x in own):
                self.of[others[0]].raw.append((title, "title", file, False))

    def _printed(self) -> None:
        """The sender a report prints on an account's messages."""
        seen: set[tuple[Key, str]] = set()
        for i in sorted(i for i, m in self.f.recs.items() if m.kind == "message" and m.shown_as):
            m = self.f.recs[i]
            said = (m.shown_as or "").strip()
            if said and m.sender in self.at and (self.at[m.sender].key, said) not in seen:
                seen.add((self.at[m.sender].key, said))
                self.at[m.sender].raw.append((said, "printed", m.source, False))

    @cached_property
    def _known(self) -> set[str]:
        """Every word of a name in the case."""
        out = {w for a in self.of.values() for x in a.raw for w in name_words(x[0])}
        return out | {w for p in self.f.people.values() for w in name_words(p)}

    @cached_property
    def _selves(self) -> dict[Key, list[list[tuple[str, str]]]]:
        """The messages in which a sender may give a name, as the names they may give."""
        out: dict[Key, list[list[tuple[str, str]]]] = defaultdict(list)
        for m in self.f.recs.values():
            if m.kind == "message" and m.sender in self.at:
                if said := _NAMES_SELF.findall(nfc(m.words)):
                    out[self.at[m.sender].key].append(
                        [(a.casefold(), b.casefold()) for a, b in said]
                    )
        return out

    def _gives(self, person: Sequence[str], a: Account) -> bool:
        """Whether the account's user gives the person's name in a message."""
        for said in self._selves.get(a.key, ()):
            hit = next((x for x in said if x[0] in self._known or x[0] in person), None)
            if hit is None:
                continue
            first, last = hit[0], "" if hit[1] in _NO_SURNAME else hit[1]
            same = first == person[0] or _starts(person[0], first)
            if len(person) == 1:
                if same:
                    return True
            elif (last == person[-1]) if same and last else first == person[-1]:
                return True
        return False

    # ---- the accounts that carry a name

    def level(self, person: Sequence[str], a: Account) -> int:
        """How closely a record puts the person's name on the account."""
        best = max([closeness(person, name_words(x[0])) for x in a.raw], default=0)
        best = max(best, closeness(person, a.handle))
        return best or (ONE_NAME if self._gives(person, a) else 0)

    def carrying(self, name: str, phones: Iterable[str] = ()) -> list[Account]:
        """The accounts that carry a name, but for those of the person's own phones: one the
        document ties to the name first, then the closest."""
        person = name_words(name)
        if not person:
            return []
        found = [
            (level, a)
            for a in self.of.values()
            if not set(a.phones) & set(phones) and (level := self.level(person, a))
        ]
        found.sort(key=lambda x: (-x[0], x[1].label))
        return sorted((a for _, a in found), key=lambda a: not self._stated(person, a))

    def _stated(self, person: Sequence[str], a: Account) -> bool:
        """Whether an identity claim names both the person and the account."""
        names = {nfc(x[0]).casefold() for x in a.raw} | {a.ident.casefold()}
        names |= {nfc(a.ident).casefold()} if a.handle else set()
        return any(
            c.kind == "identity"
            and names_person(person, c.text)
            and any(n and holds_word(n, nfc(c.text).casefold()) for n in names)
            for c in self.r.words.claims.values()
            if c.status != "removed"
        )

    # ---- the files

    @cached_property
    def files(self) -> list[Source]:
        return sorted(
            (s for s in self.f.sources.values() if s.kind != "govdoc"), key=lambda s: s.id
        )

    @cached_property
    def held(self) -> dict[tuple[Key, str], list[int]]:
        """(account, file) -> the messages and the calls there that name it: as the case stores
        them, and as the import lists everyone it read on a record that names several people on one
        side or writes its sides twice."""
        out: dict[tuple[Key, str], list[int]] = defaultdict(lambda: [0, 0])
        for m in self.f.recs.values():
            if m.kind in ("message", "call"):
                several = self.f.several.get(m.id, {}).values()
                more = [*self.f.no_side.get(m.id, ()), *(x for side in several for x in side)]
                for k in {self.at[x].key for x in (m.sender, *m.to, *more) if x in self.at}:
                    out[k, m.source][m.kind == "call"] += 1
        return out

    @cached_property
    def phone_names(self) -> dict[str, str]:
        """Each phone's label, with its file where two have the same."""
        labels = {i: p.label for i, p in sorted(self.f.phones.items())}
        many = Counter(labels.values())
        return {
            i: x if many[x] == 1 else f"{x} in {self.f.file(self.f.phones[i].source)}"
            for i, x in labels.items()
        }

    @cached_property
    def phone_shorts(self) -> dict[str, str]:
        """The same without a model number at the end, where that still tells them apart."""
        cut = {i: re.sub(r"\s*\([^()]*\)$", "", x) or x for i, x in self.phone_names.items()}
        many = Counter(cut.values())
        return {i: x if many[x] == 1 else self.phone_names[i] for i, x in cut.items()}


def held_as(a: Account, person: Sequence[str]) -> str:
    """The names on an account that hold a person's: 'Account name and saved contact "Alex".'"""
    by: dict[tuple[str, ...], list[str]] = {}
    for n in a.names:
        if closeness(person, name_words(n.text)):
            # a title is most often the contact's name again
            kinds = [k for k in n.kinds if k != "title"] or n.kinds
            by.setdefault(tuple(kinds), []).append(f'"{n.text}"')
    out = []
    for kinds, texts in by.items():
        said = listed(HELD_BY[k][len(texts) > 1] for k in kinds)
        out.append(f"{said[:1].upper()}{said[1:]} {listed(texts)}.")
    if out:
        return " ".join(out)
    handle = closeness(person, a.handle)
    return "Its user name holds it." if handle else "Its user gives it in a message."


# ---------------------------------------------------------------- the document's names


def names_person(person: Sequence[str], text: str) -> bool:
    """Whether a claim uses a person's whole name or last name."""
    flat = " ".join(nfc(text).casefold().split())
    return bool(person) and any(holds_word(n, flat) for n in (" ".join(person), person[-1]))


def naming(r: PageReader, name: str) -> list[Claim]:
    """The claims that use a person's name, in the document's order."""
    person = name_words(name)
    return [c for i in r.words.order if names_person(person, (c := r.words.claims[i]).text)]


def unplaced(r: PageReader, shared: bool = False) -> list[tuple[str, list[str]]]:
    """Every name the claims use that is neither a person of the case nor what the document calls
    one of its phones, with its claims, the most used first. shared: also one that several people
    of the case have, so that nobody knows whom it means."""
    uses: dict[str, set[str]] = {}
    said: dict[str, str] = {}
    each = [" ".join(name_words(p)) for p in r.facts.people.values()]
    has = Counter(x for p in each if p for x in {p, p.split()[-1]})
    people = {x for x, n in has.items() if n == 1 or not shared}

    def use(name: str, claim: str) -> None:
        left = [w for w in name.split() if w.strip("'’-").upper() not in _NOBODY]
        if k := " ".join(name_words(" ".join(left))):
            uses.setdefault(k, set()).add(claim)
            said.setdefault(k, " ".join(left).strip(" '’-"))

    claims = {i: r.words.claims[i] for i in r.words.order}  # a removed claim uses none
    for i, c in claims.items():
        for m in _CAPITALS.finditer(c.text):
            use(m[0], i)
    for i, names in r.words.read_people.items():
        for name in names:
            at = claims.get(i)
            if at and holds_word(nfc(name).casefold(), nfc(at.text).casefold()):
                use(name, i)
    named = {" ".join(name_words(x)) for p in r.facts.phones.values() for x in p.names}
    free = [k for k in uses if k not in people and k not in named]
    free.sort(key=lambda k: (-len(uses[k]), said[k].casefold()))
    return [(fold(said[k]), sorted(uses[k], key=by_name)) for k in free]


def reasons(r: PageReader) -> dict[str, str]:
    """Why an examiner answered a link as they did, by the link's id: only the log keeps it."""
    out: dict[str, str] = {}
    for x in r.words.log:
        if x[3] in ("identity.decide", "identity.link"):
            d = json.loads(x[4])
            out[d.get("link_id", "")] = d.get("note") or ""
    return out

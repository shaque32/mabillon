"""What People and accounts (ui/identity_pages.py) reads from the case, each kind of thing once
for the whole page.

A case can hold thousands of accounts and hundreds of thousands of messages, and the page lists
every person with their accounts, so nothing here asks the database once for each of them. It
decides nothing: the accounts, the names on them and the records for and against a link come
from core/identity/links.py, the answers from the case's links, and the reason an expert gave
from the audit log, the only place that keeps it.
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import cached_property

from core import pipeline
from core.audit.checks._common import BY_NAME_ONLY, Key, account_key, name_only
from core.contracts import Fidelity
from core.identity import aliases, phone_users, set_aside
from core.identity import links as L
from core.review.status import (
    ClaimState,
    audit_start,
    claim_name,
    claim_sort_key,
    claim_state,
)
from ui.records import Sources

# How a name got onto an account, in reading words, in the order the page lists the names: a
# user name is the account's own identifier, which the page already prints.
KINDS = {
    "account name": "account name",
    "saved contact": "saved contact",
    "thread title": "conversation title",
    "printed sender": "sender the report prints",
}
MANY = {
    "account name": "account names",
    "saved contact": "saved contacts",
    "conversation title": "conversation titles",
    "sender the report prints": "senders the report prints",
}
_MODEL = re.compile(r"\s*\([^()]*\)$")  # "Apple iPhone 13 (A2482)"


@dataclass(frozen=True)
class File:
    """A file with phone records: never the government's document."""

    id: str
    name: str
    fidelity: Fidelity
    phones: tuple[str, ...]  # the ids of the phones it is from


@dataclass(frozen=True)
class Link:
    """An account and a person the case ties together, and what the expert answered."""

    id: str
    account_id: str
    person_id: str
    status: str
    by_hand: bool  # the expert linked it, code did not propose it
    by: str
    at: str
    reason: str

    @property
    def answered(self) -> bool:
        return self.status != "proposed"

    @property
    def counts(self) -> bool:
        """Whether checks count the account's messages as the person's."""
        return self.status == "confirmed"


@dataclass(frozen=True)
class Name:
    """One name on an account, exactly as the records hold it, wherever they hold it."""

    text: str
    seen: tuple[L.Seen, ...]

    @property
    def kinds(self) -> list[str]:
        have = {s.kind for s in self.seen}
        return [words for kind, words in KINDS.items() if kind in have]

    @property
    def unsure(self) -> bool:
        """Only a contact list holds it, and it does not say which app the entry is for."""
        return all(s.note for s in self.seen)


@dataclass(frozen=True)
class Changes:
    """What this page changed after the audit the verdicts came from. waiting: only a new full
    audit takes it in, even when nothing can be counted (a proposal code withdrew)."""

    added: int = 0
    removed: int = 0
    renamed: int = 0
    answered: int = 0
    waiting: bool = False

    @property
    def total(self) -> int:
        return self.added + self.removed + self.renamed + self.answered


def same_text(text: str) -> str:
    """How two records are said to hold the same name: letter for letter."""
    return unicodedata.normalize("NFC", text.strip())


def names_on(group: L.AccountGroup) -> list[Name]:
    """The names the records put on an account, each once: the account's own first, a contact that
    may be for another app last. A name that only repeats the account's identifier says nothing."""
    found: dict[str, list[L.Seen]] = defaultdict(list)
    own = same_text(group.identifier).casefold()
    for s in group.names:
        if s.kind in KINDS and same_text(s.text).casefold() != own:
            found[same_text(s.text)].append(s)
    order = list(KINDS)
    names = [
        Name(text, tuple(sorted(seen, key=lambda s: (order.index(s.kind), s.source_id))))
        for text, seen in found.items()
    ]
    return sorted(names, key=lambda n: (n.unsure, order.index(n.seen[0].kind)))


def account_label(conn: sqlite3.Connection, account_id: str) -> str:
    """An account as the page names it ("SMS +12125550182"): its copies on every phone, and a
    number's under every phone app, are one account, named by the first of them."""
    keys: dict[Key, str] = {}
    for aid, app, identifier, name in conn.execute(
        "SELECT id, app, identifier, display_name FROM accounts ORDER BY id"
    ):
        k = account_key(aid, app, identifier, name)
        label = keys.setdefault(k, f"{app} {identifier}{BY_NAME_ONLY if name_only(k) else ''}")
        if aid == account_id:
            return label
    return account_id


def linked_label(conn: sqlite3.Connection, link_id: str) -> str:
    """The account of a link, as the page names it."""
    row = conn.execute("SELECT account_id FROM identity_links WHERE id = ?", (link_id,)).fetchone()
    return account_label(conn, row[0]) if row else link_id


class Facts:
    """The case as the page needs it. Every property is read once, when the page first asks."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.case = L.load(conn)
        self.sources = Sources(conn)
        self.run = pipeline.view_run(conn)
        self._found: dict[str, list[L.Candidate]] = {}
        self._ordered: dict[str, list[Link]] = {}
        self._claims: dict[str, ClaimState | None] = {}

    # ---- the files and the phones

    @cached_property
    def files(self) -> list[File]:
        phones: dict[str, list[str]] = defaultdict(list)
        for did, sid in self.conn.execute("SELECT id, source_id FROM devices ORDER BY id"):
            phones[sid].append(did)
        return [
            File(sid, name, Fidelity(fidelity), tuple(phones[sid]))
            for sid, name, fidelity in self.conn.execute(
                "SELECT id, file_name, fidelity FROM sources WHERE kind != 'govdoc' ORDER BY id"
            )
        ]

    @cached_property
    def phones(self) -> dict[str, str]:
        """Each phone's label, with its file where two phones have the same one."""
        labels = self.case.device_labels
        many = Counter(labels.values())
        return {
            d: label if many[label] == 1 else f"{label} in {self.sources.labels[d][1]}"
            for d, label in labels.items()
        }

    @cached_property
    def short(self) -> dict[str, str]:
        """Each phone's label without the model number it ends in, while that still tells the
        phones apart: "Apple iPhone 13" for "Apple iPhone 13 (A2482)"."""
        cut = {d: _MODEL.sub("", label) or label for d, label in self.phones.items()}
        many = Counter(cut.values())
        return {d: c if many[c] == 1 else self.phones[d] for d, c in cut.items()}

    @cached_property
    def unnamed_phones(self) -> list[str]:
        """The phones nobody has said the user of."""
        return [d for d in self.case.device_labels if d not in self.case.stipulated]

    @cached_property
    def withdrawn(self) -> dict[str, str]:
        """Person id -> the phone they were stipulated as the user of, and no longer are."""
        return {
            pid: device
            for _sid, device, pid, status in self.case.data.stipulations
            if status == "rejected" and device not in self.case.stipulated
        }

    @cached_property
    def earlier(self) -> dict[str, list[str]]:
        """Person id -> the phones they were stipulated as the user of until another person was
        named, for somebody who is in the case for that alone. Of the phones still in the case."""
        users = {p.id for p in self.case.persons if p.devices}
        here = {p.id for p in self.case.persons} - users - set(self.withdrawn)
        out: dict[str, list[str]] = {}
        for s in phone_users.statements(self.conn) if here else ():
            if s.person_id in here:
                phones = out.setdefault(s.person_id, [])
                if s.device_id in self.phones and not s.of_a_removed_file:
                    phones.append(s.device_id)
        named = phone_users.added(self.conn) if out else set()
        return {p: list(dict.fromkeys(phones)) for p, phones in out.items() if p not in named}

    # ---- the people and their accounts

    @cached_property
    def people(self) -> list[L.Person]:
        """The people the document names first, then the phones' users, phone by phone."""
        return sorted(self.case.persons, key=lambda p: (bool(p.devices), p.devices))

    def person(self, person_id: str) -> L.Person | None:
        return next((p for p in self.case.persons if p.id == person_id), None)

    @cached_property
    def shared_names(self) -> set[str]:
        """The names more than one person has, folded."""
        many = Counter(aliases.key(p.name) for p in self.case.persons)
        return {name for name, n in many.items() if n > 1}

    @cached_property
    def _by_account(self) -> dict[str, L.AccountGroup]:
        return {a: g for g in self.case.groups.values() for a in g.account_ids}

    def group(self, account_id: str) -> L.AccountGroup | None:
        return self._by_account.get(account_id)

    def own(self, person: L.Person) -> list[L.AccountGroup]:
        """The accounts of the phone the person is stipulated to have used, named ones first."""
        mine = [g for g in self.case.groups.values() if set(g.owner_devices) & set(person.devices)]
        return sorted(mine, key=lambda g: (not names_on(g), g.label.casefold()))

    @cached_property
    def _links(self) -> dict[str, list[Link]]:
        reasons: dict[str, str] = {}
        for (payload,) in self.conn.execute(
            "SELECT payload_json FROM audit_log WHERE action IN ('identity.decide',"
            " 'identity.link') ORDER BY seq"
        ):
            said = json.loads(payload)
            reasons[said.get("link_id", "")] = said.get("note") or ""
        found: dict[str, list[Link]] = defaultdict(list)
        code = L.PROPOSER.split("@")[0]
        for lid, account, person, status, basis, by, at in self.conn.execute(
            "SELECT id, account_id, person_id, status, basis, decided_by, decided_at_utc"
            " FROM identity_links ORDER BY id"
        ):
            reason = reasons.get(lid, "") if at else ""
            found[person].append(
                Link(lid, account, person, status, code not in basis, by or "", at or "", reason)
            )
        return found

    def links(self, person: L.Person) -> list[Link]:
        """The person's links in the order they are asked about, whatever was answered."""
        if person.id not in self._ordered:
            asked = self._asked(self.found(person))
            rank = {a: i for i, c in enumerate(asked) for a in c.group.account_ids}
            self._ordered[person.id] = sorted(
                self._links.get(person.id, []),
                key=lambda x: (rank.get(x.account_id, len(rank)), x.account_id),
            )
        return self._ordered[person.id]

    def _asked(self, found: list[L.Candidate]) -> list[L.Candidate]:
        """The order accounts are asked about: one the document itself ties to the person first,
        then the closest match (core's own order)."""
        return sorted(found, key=lambda c: not L.claims_stating(self.case, c))

    def link(self, link_id: str) -> Link | None:
        return next((k for each in self._links.values() for k in each if k.id == link_id), None)

    def linked(self, person: L.Person, group: L.AccountGroup) -> Link | None:
        """The link between the two, on any phone's copy of the account."""
        mine = self._links.get(person.id, [])
        return next((k for k in mine if k.account_id in group.account_ids), None)

    def found(self, person: L.Person) -> list[L.Candidate]:
        """The accounts a record puts the person's name on (core/identity/links.py)."""
        if person.id not in self._found:
            self._found[person.id] = L.candidates(self.case, person)
        return self._found[person.id]

    def carrying(self, name: str) -> list[L.Candidate]:
        """The accounts that carry a part of a name nobody here has yet, as they would be asked
        about."""
        return self._asked(L.candidates(self.case, self._unnamed(name)))

    def _unnamed(self, name: str) -> L.Person:
        """The person a name would be, before anybody adds it."""
        return L.Person("", name, "", tuple(L.tokens(name)), ())

    @cached_property
    def not_listed(self) -> int:
        """Accounts that carry a name on this page and have no link yet: code looks when a person
        is added or a phone's user is named, not when a file is."""
        return sum(
            self.linked(p, c.group) is None for p in self.case.persons for c in self.found(p)
        )

    @cached_property
    def others(self) -> list[L.AccountGroup]:
        """The accounts tied to nobody, by the first file that holds one."""
        tied = {k.account_id for each in self._links.values() for k in each}
        first = {f.id: i for i, f in enumerate(self.files)}
        loose = [
            g
            for g in self.case.groups.values()
            if not tied & set(g.account_ids)
            and not any(d in self.case.stipulated for d in g.owner_devices)
        ]

        def place(g: L.AccountGroup) -> tuple[int, str]:
            held = [first[s] for s in self.held_in(g) if s in first]
            return min(held, default=len(first)), g.label.casefold()

        return sorted(loose, key=place)

    def held_in(self, group: L.AccountGroup) -> set[str]:
        """The files that list the account."""
        return {self.case.account_refs[a][0] for a in group.account_ids}

    # ---- how much of each account each file holds

    @cached_property
    def amounts(self) -> dict[tuple[Key, str], tuple[int, int]]:
        """(account, file) -> the messages and the calls there that name it."""
        messages: Counter[tuple[Key, str]] = Counter()
        calls: Counter[tuple[Key, str]] = Counter()
        keys = {a: g.key for a, g in self._by_account.items()}
        for account, source, n in [
            *self.conn.execute(
                "SELECT sender_account_id, source_id, COUNT(*) FROM messages"
                " WHERE sender_account_id IS NOT NULL GROUP BY 1, 2"
            ),
            *self.conn.execute(  # a message to oneself is one message
                "SELECT r.account_id, m.source_id, COUNT(*) FROM message_recipients r"
                " JOIN messages m ON m.id = r.message_id"
                " WHERE r.account_id IS NOT m.sender_account_id GROUP BY 1, 2"
            ),
        ]:
            messages[keys[account], source] += n
        for at, n in self._listed_twice.items():  # the exact number, in place of the sum
            messages[at] = n
        for source, sender, receiver, n in self.conn.execute(
            "SELECT source_id, from_account_id, to_account_id, COUNT(*) FROM calls GROUP BY 1, 2, 3"
        ):
            for k in {keys[a] for a in (sender, receiver) if a in keys}:
                calls[k, source] += n
        for call, source, named in self._named_beside():
            (calls if call else messages).update((k, source) for k in named)
        return {at: (messages[at], calls[at]) for at in messages.keys() | calls.keys()}

    def _named_beside(self) -> Iterator[tuple[bool, str, set[Key]]]:
        """The records on which the import read more people than the case stores with them: a call
        with several callers or callees, and a record that writes its sides twice. For each, whether
        it is a call, its file and the accounts of the people not stored with it."""
        listed = {i: a | b for i, (a, b) in self.case.data.several_on_a_side.items()}
        for i, named in self.case.data.named_with_no_side.items():
            listed[i] = listed.get(i, set()) | named
        stored: dict[tuple[str, bool, str], set[Key]] = defaultdict(set)
        for i, call, source, account in self.conn.execute(
            "WITH listed(id) AS (SELECT value FROM json_each(?))"
            " SELECT id, 1, source_id, from_account_id FROM calls JOIN listed USING (id) UNION ALL"
            " SELECT id, 1, source_id, to_account_id FROM calls JOIN listed USING (id) UNION ALL"
            " SELECT id, 0, source_id, sender_account_id FROM messages JOIN listed USING (id)"
            " UNION ALL SELECT m.id, 0, m.source_id, r.account_id FROM listed JOIN messages m"
            " USING (id) JOIN message_recipients r ON r.message_id = m.id",
            (json.dumps(list(listed)),),
        ):
            stored[i, bool(call), source] |= self._keys([account])
        for (i, call, source), known in stored.items():
            yield call, source, self._keys(listed[i]) - known

    def _keys(self, accounts: Iterable[str | None]) -> set[Key]:
        return {self._by_account[a].key for a in accounts if a in self._by_account}

    @cached_property
    def _listed_twice(self) -> dict[tuple[Key, str], int]:
        """The messages of accounts one file lists more than once, such as a number under Phone
        and SMS: two of its entries can stand on one message, which counts once."""
        groups = [
            g
            for g in self.case.groups.values()
            if len({self.case.account_refs[a][0] for a in g.account_ids}) < len(g.account_ids)
        ]
        entries = json.dumps([[a, i] for i, g in enumerate(groups) for a in g.account_ids])
        rows = self.conn.execute(
            "WITH entry(id, account) AS MATERIALIZED (SELECT json_extract(value, '$[0]'),"
            " json_extract(value, '$[1]') FROM json_each(?))"
            " SELECT account, source_id, COUNT(*) FROM ("
            " SELECT e.account, m.source_id, m.id FROM entry e"
            " JOIN messages m ON m.sender_account_id = e.id UNION"
            " SELECT e.account, m.source_id, m.id FROM entry e"
            " JOIN message_recipients r ON r.account_id = e.id"
            " JOIN messages m ON m.id = r.message_id) GROUP BY 1, 2",
            (entries,),
        )
        return {(groups[i].key, source): n for i, source, n in rows}

    # ---- the document's names and claims

    @cached_property
    def names(self) -> list[L.UnplacedName]:
        """The names the claims use that no person here has, or that more than one has."""
        return L.unplaced_names(self.conn, self.case.persons)

    @cached_property
    def aside(self) -> list[set_aside.SetAside]:
        """The names the expert set aside, that nobody here has been given since."""
        return [
            s
            for s in set_aside.names(self.conn).values()
            if not L.resolves(self.case.persons, s.name)
        ]

    @cached_property
    def other_names(self) -> dict[str, list[str]]:
        """Person id -> the document's other names for them, one shared with somebody included."""
        found: dict[str, list[str]] = defaultdict(list)
        for a in aliases.stored(self.conn):
            found[a.person_id].append(a.alias)
        return found

    def claims_using(self, name: str, use: L.UnplacedName | None) -> list[L.Claimed]:
        """The claims that use a name nobody here has: those the list of names gives for it. One
        that list leaves out was set aside, and is a name only where it is written whole, or was
        typed by the expert: then the claims that would name the person once they are added."""
        if use is not None:
            return self.in_order(c for c in self.case.claims if c.id in use.claim_ids)
        if any(aliases.key(s.name) == aliases.key(name) for s in self.aside):
            return self.in_order(c for c in self.case.claims if aliases.written(name, c.text))
        return self.claims_with(self._unnamed(name))

    def claims_with(self, person: L.Person) -> list[L.Claimed]:
        """The claims that use the person's name, in the document's order."""
        return self.in_order(c for c in self.case.claims if L.names_person(person, c.text))

    def in_order(self, claims: Iterable[L.Claimed]) -> list[L.Claimed]:
        return sorted(claims, key=lambda c: claim_sort_key(c.id))

    def claim_name(self, claim: L.Claimed) -> str:
        return claim_name(self.conn, claim.id, claim.paragraph_id)

    def claim(self, claim_id: str) -> ClaimState | None:
        """A claim with its place in the document and its verdict."""
        if claim_id not in self._claims:
            self._claims[claim_id] = claim_state(self.conn, claim_id)
        return self._claims[claim_id]

    @cached_property
    def documents(self) -> dict[str, str]:
        """Paragraph id -> the title of the government document it is in."""
        return dict(
            self.conn.execute(
                "SELECT p.id, d.title FROM govdoc_paragraphs p JOIN govdocs d ON d.id = p.govdoc_id"
            )
        )

    # ---- what the verdicts do not hold yet

    @cached_property
    def audited_at(self) -> str:
        """When the full audit the verdicts came from started: re-running them reads no new name
        and no new link (core/review/status.py changed_since_audit). "" before the first audit."""
        return "" if self.run is None else audit_start(self.conn, self.run)

    @cached_property
    def changes(self) -> Changes:
        if self.run is None:
            return Changes()
        added, removed, renamed, answered = set(), set(), set(), set()
        waiting = False
        for action, payload in self.conn.execute(
            "SELECT action, payload_json FROM audit_log WHERE at_utc > ? AND"
            " (action LIKE 'identity.%' OR action LIKE 'person.%') ORDER BY seq",
            (self.audited_at,),
        ):
            said = json.loads(payload)
            if said.get("user_of"):  # who used a phone changed, which is not of this page
                continue
            waiting, person = True, said.get("person_id", "")
            if action == "person.add":
                added.add(person)
                removed.discard(person)
            elif action == "person.remove":
                if person in added:  # added and taken off again: nothing is left of it
                    added.discard(person)
                else:
                    removed.add(person)
            elif action in (aliases.ADD_ACTION, aliases.REMOVE_ACTION):
                renamed.add((person, aliases.key(said.get("alias", ""))))
            elif action in ("identity.decide", "identity.link"):
                answered.add(said.get("link_id", ""))
        people = {p.id for p in self.case.persons}
        held = {k.id for each in self._links.values() for k in each}
        return Changes(
            len(added & people),
            len(removed - people),
            sum(person in people for person, _ in renamed),
            len(answered & held),
            waiting,
        )

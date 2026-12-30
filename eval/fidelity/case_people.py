"""Who the case says an account or a phone belongs to: the accounts that are one on every phone,
the names their files give them, the links an examiner recorded and the phone-owner stipulations.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence

from eval.fidelity.case_facts import Fact, Facts
from eval.fidelity.case_words import CaseWords

_PHONE_LINE = {"sms", "mms", "phone", "call", "calls", "imessage", "rcs"}


def listed(words: Iterable[str], last: str = "and") -> str:
    """ "a", "a and b", "a, b and c"."""
    each = list(words)
    return f"{', '.join(each[:-1])} {last} {each[-1]}" if len(each) > 1 else "".join(each)


def counted(n: int, one: str, many: str = "") -> str:
    """ "1 message", "1,954 messages"."""
    return f"{n:,} {one if n == 1 else many or one + 's'}"


class People:
    def __init__(self, facts: Facts, words: CaseWords) -> None:
        self.facts = facts
        self.owner = {
            s["subject_id"]: s["person_id"]
            for s in words.stipulations
            if s["kind"] == "device_owner" and s["status"] == "confirmed"
        }
        self.owners: dict[str, set[str]] = {}
        for s in words.stipulations:
            if s["kind"] == "device_owner" and s["status"] == "confirmed":
                self.owners.setdefault(s["subject_id"], set()).add(s["person_id"])
        # a phone's own accounts, and what an examiner said of the others: status -> people
        self.phone_of: dict[tuple[str, str], str] = {}
        for aid, phone in facts.db.execute(
            "SELECT id, device_id FROM accounts WHERE device_id IS NOT NULL ORDER BY rowid"
        ):
            self.phone_of[self.one(aid)] = phone
        self.links: dict[tuple[str, str], dict[str, list[str]]] = {}
        for x in sorted(words.links, key=lambda x: facts.people.get(x["person_id"], "")):
            by = self.links.setdefault(self.one(x["account_id"]), {})
            by.setdefault(x["status"], []).append(x["person_id"])

    def one(self, aid: str) -> tuple[str, str]:
        """What two rows of one account share, whichever phone each is on. An account the file
        shows by a name alone is itself: two chats may each hold an "Alex". A call is in no chat
        to tell two of them apart by, so a file's calls under one name are one account."""
        app, ident, _name, _own = self.facts.accounts[aid]
        app = app.strip().lower()
        ident = unicodedata.normalize("NFC", ident.strip())
        if app in _PHONE_LINE:
            return "a phone line", re.sub(r"[\s().\-]", "", ident)
        if app == "skype" and ident.startswith("8:live:"):
            ident = ident[2:]
        if self.facts.by_name(aid):
            alone = re.sub(r":name:(?:sms:)?row:.*", ":name:row:", aid, flags=re.DOTALL)
            return app, f"{ident}\0{alone}"
        return app, ident.lower() if app in ("instagram", "email") else ident

    def users(self, aid: str) -> set[str]:
        """Everyone confirmed as a user of an account: by an examiner, or as its phone's owner."""
        key = self.one(aid)
        phones = [self.phone_of_account(a) for a in self.facts.accounts if self.one(a) == key]
        owners = set().union(*(self.owners.get(p, ()) for p in phones))
        return owners | set(self.links.get(key, {}).get("confirmed", ()))

    def covers(self, aid: str) -> str:
        """What a link on this account covers, where it stands for every call and message in no
        chat that a file shows by one name: 'all 3 calls that Viber in a.xlsx shows only as
        "Kay R"'."""
        f, key = self.facts, self.one(aid)
        if not key[1].endswith(":name:row:"):
            return ""
        held = [
            x
            for x in f.recs.values()
            if x.kind in ("call", "message")
            and any(self.one(a) == key for a in (x.sender, *x.to) if a)
        ]
        calls = sum(x.kind == "call" for x in held)
        each = [(calls, "call"), (len(held) - calls, "message")]
        much = " and ".join(counted(n, one) for n, one in each if n) or "records"
        app, ident, _, _ = f.accounts[aid]
        file = f.file(f.account_place[aid][0])
        return (
            f"{'the' if len(held) == 1 else 'all'} {much} that {app} in {file} shows only as"
            f' "{ident}"'
        )

    def ident(self, aid: str) -> str:
        return self.facts.accounts[aid][1]

    def own(self, aid: str) -> bool:
        return self.facts.accounts[aid][3]

    def phone_of_account(self, aid: str) -> str:
        """The phone whose own account this row is."""
        row = self.facts.db.execute("SELECT device_id FROM accounts WHERE id = ?", (aid,))
        return (row.fetchone() or ("",))[0] or ""

    def of(self, person: str) -> set[tuple[str, str]]:
        """Every account that is a person's: the ones of the phone they own, by stipulation, and
        the ones an examiner confirmed."""
        mine = {k for k, phone in self.phone_of.items() if self.owner.get(phone) == person}
        return mine | {k for k, by in self.links.items() if person in by.get("confirmed", ())}

    # ---- the accounts of one conversation

    def members(self, thread: str) -> list[str]:
        """Everyone who sent a message of a conversation or is listed as getting one, the phone's
        own first."""
        there = {a for f in self.facts.in_thread(thread) for a in (f.sender, *f.to) if a}
        return sorted(there, key=lambda a: (not self.own(a), a))

    def names(self, aid: str, title: str = "") -> list[str]:
        """What the file calls an account: its own name, and the title of the conversation it
        alone is on the other side of. One that holds the account itself, or a list of who is
        there, names nobody."""
        _app, ident, name, _own = self.facts.accounts[aid]
        out: list[str] = []
        for x in (name.strip(), title.strip()):
            if x and ident not in x and "\n" not in x and x not in out:
                out.append(x)
        return out

    def titles(self, f: Fact, members: Sequence[str]) -> dict[str, str]:
        """A one-to-one conversation's title, as a name of its other side."""
        others = [a for a in members if not self.own(a)]
        row = self.facts.db.execute("SELECT title FROM threads WHERE id = ?", (f.thread,))
        title = (row.fetchone() or ("",))[0]
        return {others[0]: title} if len(others) == 1 and title else {}

    # ---- in words

    @staticmethod
    def called(names: list[str]) -> str:
        return f"account name{'s' if len(names) > 1 else ''} {listed(names)}" if names else ""

    def told(self, aid: str, names: list[str], head: bool = False) -> str:
        """An account in a sentence: "7001001 (this phone, account name Dan P)". head: in a
        conversation's head, whose rows give this phone's own names."""
        own = "this phone" if self.own(aid) else ""
        more = [own or self.called(names)] if head else [own, self.called(names)]
        said = ", ".join(x for x in more if x)
        return f"{self.ident(aid)} ({said})" if said else self.ident(aid)

    def used(self, phone: str) -> str:
        who = self.owner.get(phone)
        if who is None:
            return "with no phone-owner stipulation to say whose phone it is"
        return f"tied to {self.facts.people[who]} by the phone-owner stipulation"

    def tie(self, aid: str) -> str:
        """Which person an examiner tied someone's account to."""
        key = self.one(aid)
        by = {k: [self.facts.people[p] for p in v] for k, v in self.links.get(key, {}).items()}
        if by.get("confirmed"):
            return f"An expert linked it to {listed(by['confirmed'])}."
        if key in self.phone_of:
            phone = self.phone_of[key]
            return (
                f"{self.facts.phones[phone].label} has it as its own account, {self.used(phone)}."
            )
        if by.get("proposed"):
            return (
                f"A link to {listed(by['proposed'], 'or')} is proposed. No expert has confirmed it."
            )
        return "No person is linked to it."

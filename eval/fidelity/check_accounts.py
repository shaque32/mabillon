"""Read what a check says of accounts, of who uses them, and of calls and messages its own search
passed over, against the case's stored rows (check_statements.py runs it).

Each sentence is held to what it states: a person confirmed, rejected or never tied to an account,
an account the file shows by a name alone, the app, file, length, direction and sides of a call,
the words a message holds. Read-only, and imports nothing from Mabillon.
"""

from __future__ import annotations

import ast
import re
import sqlite3
import unicodedata
from collections import defaultdict
from collections.abc import Callable
from functools import cached_property
from typing import TYPE_CHECKING

from eval.fidelity.case_facts import BY_NAME, by_name_only, entry_for
from eval.fidelity.import_lines import several_on_a_side
from eval.fidelity.phone_numbers import may_be_one

if TYPE_CHECKING:
    from eval.fidelity.check_statements import Statements

PHONE_APPS = {"sms", "mms", "rcs", "imessage", "phone", "call", "calls"}  # printed as "tel"
CALL_LOG = "unknown"  # the app of a call the source names none for
APART = "\n‖\n"  # between the texts of a record that writes two
_REPR = r"(?:'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")"
_PERSON = r"person:[\w:.-]+?"
_START = re.compile(r"(?:^|(?<=[.:;?] )|(?<=, )|(?<= and ))")
_WORDS = re.compile(r"\w+")
_EMOJI_STYLE = re.compile("[\ufe0e\ufe0f]")
_CALL = (
    r"(?P<id>call:[^\s;]+) on (?P<app>[^;]+?) in (?P<src>\S+) at (?P<at>[^;,]+), "
    r"(?:(?P<s>\d+) s|no recorded length), logged '(?P<way>\w+)'"
    r"(?:, (?P<by>[^;,]+?) placed it|(?P<form>, with a number written another way that may be a"
    r" party's)|; its record (?P<lacks>names several people on one side, of whom only the first is"
    r" stored|names neither side|names only the phone's own side|leaves the phone's own side blank,"
    r" and that phone may be a party's))?"
)
_CALLS = re.compile(_CALL)
_ONE = re.sub(r"\?P<\w+>", "?:", _CALL)
CALL_LINES = rf"(?P<calls>{_ONE}(?:; {_ONE})*)(?:; and (?P<more>\d+) more)?"


def flat(text: str) -> str:
    """Text as words are looked for in it: one kind of quote mark, single spaces, no letter case,
    and an emoji without its style mark."""
    x = unicodedata.normalize("NFC", _EMOJI_STYLE.sub("", text)).translate(
        str.maketrans("‘’“”", "''\"\"")
    )
    return " ".join(x.split()).casefold()


class Accounts:
    """The accounts of a case, and what an examiner said of who uses each."""

    def __init__(self, s: Statements) -> None:
        self.s, self.c = s, s.c
        has = {r[1] for r in s.c.execute("PRAGMA table_info(accounts)")}
        wanted = ("source_id", "device_id", "app", "identifier", "display_name")
        # a unit test's case has the columns it needs
        columns = ", ".join(x if x in has else "NULL" for x in wanted)
        self.rows = {
            r[0]: r[1:]
            for r in s.c.execute(f"SELECT id, {columns} FROM accounts")  # noqa: S608
        }
        self.named: dict[str, set[str]] = defaultdict(set)  # an account's printed name -> its ids
        for i, (_, _, app, ident, _) in self.rows.items():
            self.named[self.name(i, app, ident)].add(i)
        self.tied: dict[str, set[str]] = defaultdict(set)  # account -> people confirmed
        self.denied: dict[str, set[str]] = defaultdict(set)
        for a, p, status in self._all("SELECT account_id, person_id, status FROM identity_links"):
            if status in ("confirmed", "rejected"):
                (self.tied if status == "confirmed" else self.denied)[a].add(p)
        self.owner: dict[str, set[str]] = defaultdict(set)  # phone -> people
        for d, p in self._all(
            "SELECT subject_id, person_id FROM stipulations WHERE status = 'confirmed'"
        ):
            self.owner[d].add(p)
        for i, (_, d, *_) in self.rows.items():
            if d is not None:
                self.tied[i] |= self.owner[d]

    def _all(self, sql: str) -> list[tuple]:
        try:
            return self.c.execute(sql).fetchall()
        except sqlite3.OperationalError:  # a unit test's case without these tables
            return []

    def name(self, i: str, app: str, ident: str) -> str:
        low = app.strip().casefold()
        x = "tel" if low in PHONE_APPS else low
        by_name = self.by_name_only(i)
        if x == "tel" and "@" not in ident and re.search(r"\d", ident):
            ident = re.sub(r"[\s().-]", "", ident)
        return f"{x} {ident.strip()}".casefold() + (BY_NAME if by_name else "")

    def by_name_only(self, i: str) -> bool:
        """The import gave the account a name for its id, as its file writes no identifier."""
        return by_name_only(i, *self.rows[i][3:5])

    def users(self, name: str) -> set[str]:
        """Everyone confirmed on an account of this printed name."""
        return set().union(*(self.tied[i] for i in self.named.get(name.casefold(), ())))

    def last(self, before: str) -> str | None:
        """The account named last in these words."""
        for m in _START.finditer(before):
            if (x := before[m.end() :].casefold()) in self.named:
                return x
        return None

    @cached_property
    def contacts(self) -> list[tuple[str, str, str]]:
        return self._all("SELECT id, name, identifier FROM contacts ORDER BY id")

    def gives(self, how: str, name: str, i: str) -> bool:
        """Whether a contact, an account's own name or a chat's title gives an account a name, in
        any letter case."""
        source, _, app, ident, shown = self.rows[i]
        kind, _, at = how.partition(" in " if how.startswith("account name") else " ")
        if how.startswith("account name"):
            return source == at and flat(shown or "") == flat(name)
        rid = how.rpartition("saved contact ")[2] if how.startswith("saved") else ""
        may = rid.endswith(MAY_BE)
        rid = rid.removesuffix(MAY_BE)
        if rid:
            return any(
                c == rid
                and flat(n or "") == flat(name)
                and (entry_for(x or "", app, ident) is None) == may
                and (not may or may_be_one(x or "", ident))
                for c, n, x in self.contacts
            )
        tid = how.removeprefix("participant of thread ")
        titles = self.c.execute("SELECT title FROM threads WHERE id = ?", (tid,)).fetchall()
        there = self.c.execute(
            "SELECT 1 FROM messages m LEFT JOIN message_recipients r ON r.message_id = m.id"
            " WHERE m.thread_id = ? AND ? IN (m.sender_account_id, r.account_id)",
            (tid, i),
        ).fetchone()
        return there is not None and any(flat(t or "") == flat(name) for (t,) in titles)

    def split(self, text: str) -> list[str] | None:
        """The accounts of a list "a, b, c"; None where a piece names none."""
        out, piece = [], ""
        for x in text.split(", "):
            piece = f"{piece}, {x}" if piece else x
            if piece.casefold() in self.named:
                out.append(piece.casefold())
                piece = ""
        return out if out and not piece else None


def same_letters(name: str) -> str:
    return unicodedata.normalize("NFC", name.strip())


MAY_BE = ", whose number may be this one"
# where a name is found on another account: "tel +19195550103 (saved contact contact:p1:7)"
HOW = re.compile(
    r"(?P<a>[^()]+?(?:\([^()]*\)[^()]*)*?) \((?P<how>(?:saved contact|account name in"
    r"|participant of thread) (?:[^()]|\([^()]*\))+)\)(?P<next>, )?"
)


class AccountLines:
    """One check's sentences about accounts and passed-over records."""

    def __init__(
        self, k: Accounts, where: str, params: dict, detail: str, searched: str, cited: list[str]
    ) -> None:
        self.k, self.s, self.p = k, k.s, params
        self.where, self.detail, self.searched, self.cited = where, detail, searched, cited
        self.spans: list[tuple[int, int]] = []
        self.wider: int | None = None  # how many records another account of a name brings in

    def each(self, kind: str, pattern: str, test: Callable[[re.Match[str]], list[str]]) -> None:
        for m in re.finditer(pattern, self.detail):
            self.s.read[kind] += 1
            self.spans.append(m.span())
            self.s.bad += [(self.where, f"{x}: {m[0][:200]!r}") for x in test(m)]

    def about(self, m: re.Match[str]) -> str | None:
        """The account a sentence begins with, its name standing before the words matched."""
        return self.k.last(self.detail[: m.start()])

    # ---- facts of a record

    def body(self, rid: str) -> str:
        return str(self.s._one("body", rid) or "")

    def on(self, rid: str) -> set[str]:
        return {x for side in self.s.sides(rid) for x in side}

    def device(self, rid: str) -> str | None:
        if rid.startswith("call:"):
            return self.s._one("device_id", rid)  # type: ignore[return-value]
        return None

    @cached_property
    def sources(self) -> set[str]:
        """The files of the phones the claim is about; every one when it names none."""
        got = self.s.c.execute("SELECT id, source_id FROM devices").fetchall()
        mine = set(self.p.get("device_ids") or ())
        return {s for d, s in got if d in mine or not mine}

    @cached_property
    def several(self) -> dict[str, dict[str, list[str]]]:
        return several_on_a_side(self.s.c)

    def holds(self, rid: str) -> bool:
        """The message holds the words the claim quotes."""
        q, b = flat(self.p.get("quoted_text") or ""), flat(self.body(rid))
        if not q or not any(ch.isalnum() for ch in q):
            return bool(q) and q.replace(" ", "") in b.replace(" ", "")
        return " ".join(_WORDS.findall(q)) in " ".join(_WORDS.findall(b))

    def within(self, rid: str) -> bool:
        """In the window the check searched, or with no time that puts it outside."""
        t, w = self.s.when(rid), self.p.get("window") or {}
        if t is None or not w:
            return True
        lo, hi = (w.get(x) and self.s.moment(w[x]) for x in ("start_utc", "end_utc"))
        return (not lo or t >= lo) and (not hi or t <= hi)

    # ---- sentences

    def run(self) -> list[tuple[int, int]]:
        self.who_uses()
        self.messages()
        self.calls()
        self.handles()
        self.saved_names()
        return self.spans

    def who_uses(self) -> None:
        k = self.k

        def several(m: re.Match[str]) -> list[str]:
            a = self.about(m)
            if a is None:
                return ["it names no account of the case"]
            said = re.split(r", | and ", m["who"])
            real = sorted(k.users(a))
            return [] if said == real and int(m["n"]) == len(real) else [f"confirmed: {real}"]

        def nobody(m: re.Match[str]) -> list[str]:
            a = self.about(m)
            if a is None:
                return ["it names no account of the case"]
            out = [f"confirmed: {sorted(u)}"] if (u := k.users(a)) else []
            if "own account" in m[0] and not any(k.rows[i][1] for i in k.named[a]):
                out.append("it is no phone's own account")
            if "rejected" in m[0] and not any(m["who"] in k.denied[i] for i in k.named[a]):
                out.append("nobody rejected that link")
            return out

        self.each(
            "accounts with several users",
            rf" has (?P<n>\d+) confirmed users, (?P<who>{_PERSON}(?:, {_PERSON})* and {_PERSON}),"
            r" and the record does not show which of them it was",
            several,
        )
        self.each(
            "accounts nobody is tied to",
            r" is a phone's own account, and no confirmed fact says who used that phone",
            nobody,
        )

        def rejected(m: re.Match[str]) -> list[str]:
            a = m["a"].casefold()
            if a not in k.named:
                return ["it names no account of the case"]
            out = [f"confirmed: {sorted(u)}"] if (u := k.users(a)) else []
            no = any(m["who"] in k.denied[i] for i in k.named[a])
            return out + ([] if no else ["nobody rejected that link"])

        self.each(
            "links an examiner rejected",
            rf"the link from (?P<a>[^;]+?) to (?P<who>{_PERSON}) was rejected, and no confirmed"
            r" fact says whose account it is",
            rejected,
        )

        def alike(m: re.Match[str]) -> list[str]:
            a = self.about(m)
            if a is None:
                return ["it names no account of the case"]
            theirs = [i for i in k.rows if m["who"] in k.tied[i]]
            return [] if any(self.alike(i, j) for i in k.named[a] for j in theirs) else ["none is"]

        self.each(
            "accounts of one shown name",
            rf" carries the name an account of (?P<who>{_PERSON})'s is shown by, and the export"
            r" does not say whether the two are one account",
            alike,
        )

        def shared(m: re.Match[str]) -> list[str]:
            on = k.split(m["who"])
            if on is None:
                return ["it names an account the case does not hold"]
            out = [f"{a} has one user or none" for a in on if len(k.users(a)) < 2]
            return out + (["one is not each"] if (m["it"] == "it") != (len(on) == 1) else [])

        self.each(
            "records on a shared account left out",
            r"The records on (?P<who>[^;]+?) are left out, as more than one person is confirmed to"
            r" use (?P<it>it|each)\.",
            shared,
        )

        def doubtful(m: re.Match[str]) -> list[str]:
            a = self.about(m)
            if a is None:
                return ["it names no account of the case"]
            on = k.named[a]
            said = k.split(m["others"]) or []
            files = {(k.rows[i][0], k.name(i, *k.rows[i][2:4])) for i in on if k.tied[i]}
            real: set[tuple[str, str]] = set()
            for j, (src, _, app, ident, _) in k.rows.items():
                one = k.by_name_only(j) and ":row:" in j  # those of one file are one account
                key = (src, k.name(j, app, ident)) if one else (j, "")
                if not (one and key in files) and any(self.alike(i, j) for i in on):
                    users = set().union(*(k.tied[i] for i in on))
                    if k.tied[j] != users or not k.tied[j]:
                        real.add(key if one else ("", k.name(j, app, ident)))
            out = [] if int(m["n"]) == len(real) else [f"the case holds {len(real)}"]
            more = len(said) < int(m["n"])
            return out + (["it lists too few or too many"] if more != bool(m["more"]) else [])

        self.each(
            "accounts that share a shown name",
            r" stands for calls and messages in no chat that the file shows only by that name, and"
            r" the case holds (?P<n>\d+) other accounts? on the app shown by it"
            r" \((?P<others>[^;]+?)(?P<more>, and more)?\), so",
            doubtful,
        )

    def alike(self, i: str, j: str) -> bool:
        """Two accounts of one app that carry one name, one of them with no identifier."""
        k = self.k
        a, b = k.rows[i], k.rows[j]
        names = [{flat(x) for x in r[3:5] if x} for r in (a, b)]
        return (
            i != j
            and a[2].casefold() == b[2].casefold()
            and (k.by_name_only(i) or k.by_name_only(j))
            and bool(names[0] & names[1])
        )

    def messages(self) -> None:
        rid = r"(?P<id>msg:[^\s,;]+?)"

        def reads(m: re.Match[str]) -> list[str]:
            said, body = ast.literal_eval(m["t"]), self.body(m["id"])
            out = [] if said == body else [f"it reads {body[:80]!r}"]
            how = m["how"]
            if how.startswith("holds") and not self.holds(m["id"]):
                out.append("it does not hold the words")
            if how.startswith("holds two") and APART not in body:
                out.append("it holds one text")
            if how.startswith("holds the") and flat(self.p.get("quoted_text") or "") == flat(body):
                out.append("it holds nothing else")
            return out

        self.each(
            "messages that hold more than the words",
            rf"{rid}(?: on (?:(?!msg:)[^;])+?)? (?P<how>"
            r"holds the words only inside a longer sentence|holds the"
            r" quoted emoji beside something else|holds two different texts)[^;]*?; (?:the whole"
            rf" message|it) reads (?P<t>{_REPR})",
            reads,
        )

        def service(m: re.Match[str]) -> list[str]:
            ids = re.findall(r"msg:[^\s,;]+?(?=[,.;]|\s|$)", m["ids"])
            out = [
                f"{i} is stored as {self.s.stated.get(i)}"
                for i in ids
                if self.s.stated.get(i) != m["kept"].casefold()
            ]
            if m["n"] and int(m["n"]) != len(ids):
                out.append(f"it lists {len(ids)}")
            return out

        self.each(
            "messages stored as another service",
            r"(?P<n>)(?P<ids>msg:[^\s,;]+?) on [^;,]+? is stored as (?P<kept>[A-Z]+), so it may not"
            r" be the message the claim means",
            service,
        )
        self.each(
            "messages stored as another service",
            r"(?P<n>\d+) messages with the words are on [^;,]+? but stored as (?P<kept>[A-Z]+), so"
            r" they may not be what the claim means: (?P<ids>msg:\S+(?:, msg:\S+)*)",
            service,
        )

        def possible(m: re.Match[str]) -> list[str]:
            i, out = m["id"], []
            if not self.holds(i):
                out.append("it does not hold the words")
            if not self.within(i):
                out.append("it is outside the window")
            if i not in self.cited:
                out.append("the check does not cite it")
            why = m["why"]
            if t := re.search(r"no confirmed fact ties (.+?) to anyone", why):
                on = {self.k.name(x, *self.k.rows[x][2:4]) for x in self.on(i)}
                for a in self.k.split(t[1]) or ["none"]:
                    if a not in on:
                        out.append(f"it is not on {a}")
                    elif u := self.k.users(a):
                        out.append(f"confirmed: {sorted(u)}")
            if t := re.search(r"it is in (\S+), which the claim does not name", why):
                src = self.s._one("source_id", i)
                out += [] if src == t[1] else [f"it is in {src}"]
                out += ["the claim is about that phone"] if t[1] in self.sources else []
            if "two different texts" in why and APART not in self.body(i):
                out.append("it holds one text")
            if t := re.search(rf"inside a longer message, ({_REPR})", why):
                out += [] if ast.literal_eval(t[1]) == self.body(i) else ["it reads otherwise"]
            if t := re.search(r"it may have gone by ([\w ]+)", why):
                kept = self.s.stated.get(i)
                out += [f"it went by {kept}"] if kept and t[1].casefold() == kept else []
            return out

        self.each(
            "messages that may be the one described",
            rf"The message {rid} at (?P<at>[^,;]+?) holds the words too, and"
            r" (?P<why>(?:(?!, so it may be the message described).)+), so it may be the message"
            r" described",
            possible,
        )

        def with_words() -> list[str]:
            return [
                i
                for (i,) in self.s.c.execute("SELECT id FROM messages").fetchall()
                if self.holds(i)
            ]

        def at_most(m: re.Match[str]) -> list[str]:
            k = len(set(with_words()) - {*re.findall(r"msg:[^\s,;]+?(?=[,.;]|\s|$)", self.detail)})
            return [] if int(m["n"]) <= k else [f"{k} others hold the words"]

        self.each(
            "more messages that may be the one described",
            r"(?P<n>\d+) more messages may be it too",
            at_most,
        )

        def no_side(m: re.Match[str]) -> list[str]:
            times = re.match(r"\. Their times: ([^.]+)", self.detail[m.end() :])
            ids = re.findall(r"msg:[^\s,;]+(?= at )", times[1]) if times else []
            out = [f"{i} does not hold the words" for i in ids if not self.holds(i)]
            n, all_ = int(m["n"]), with_words()
            if n > len(all_):
                out.append(f"{len(all_)} hold the words")
            if times and (len(ids) < n) != ("and more" in times[1]):
                out.append(f"it lists {len(ids)}")
            return out

        self.each(
            "messages with the words and other sides",
            r"(?P<n>\d+) messages? with the words do(?:es)? not name (?:both sides|the party) the"
            r" claim names",
            no_side,
        )
        self.each(
            "messages with the words and no known side",
            r"The files hold (?P<n>\d+) messages? with the words, but no account of a side the"
            r" claim names to match",
            lambda m: [] if int(m["n"]) == (k := len(with_words())) else [f"{k} hold the words"],
        )

        def another(m: re.Match[str]) -> list[str]:
            ids = re.findall(r"(?:msg|call):[^\s,;]+?(?=[,.;]|\s|$)", m["ids"])
            named = self.k.split(m["who"]) or []
            out = [] if int(m["n"]) == len(ids) else [f"it lists {len(ids)}"]
            for i in ids:
                on = {self.k.name(x, *self.k.rows[x][2:4]) for x in self.on(i)}
                out += [] if on & {*named} else [f"{i} is on none of them"]
            return out + ([] if named else ["it names an account the case does not hold"])

        self.each(
            "records on an account of a party's shown name",
            r"(?P<n>\d+) (?:messages|calls|rows|matching \w+)\b[^:;]*? name (?P<who>[^;:]+?),"
            r" another account with the name a party's account is shown by[^:]*:"
            r" (?P<ids>(?:msg|call):[^\s,;]+(?:, (?:msg|call):[^\s,;]+)*)",
            another,
        )

    def calls(self) -> None:
        def lines(test: Callable[[re.Match[str]], list[str]]) -> Callable:
            def run(m: re.Match[str]) -> list[str]:
                got = list(_CALLS.finditer(m["calls"]))
                out = [f"{x['id']} {y}" for x in got for y in [*self.call(x), *test(x)]]
                if m["more"]:
                    every = self.s.c.execute("SELECT count(*) FROM calls").fetchone()[0]
                    out += ["the case has no more"] if len(got) + int(m["more"]) > every else []
                return out

            return run

        def app(x: re.Match[str]) -> str:
            return str(self.s._one("app", x["id"])).strip().casefold()

        self.each(
            "calls on other apps",
            rf"(?:The claim names no app, and these calls on other apps are or may be between them"
            rf"|The claim names no app, and these calls between them are on other apps):"
            rf" {CALL_LINES}",
            lines(lambda x: ["is in the phone's own call log"] if app(x) == CALL_LOG else []),
        )
        ends = r"(?: is or may be between them, so it may be this call| may be the claim's):"
        self.each(
            "calls in another phone's log",
            rf"A call in the log of a phone the claim does not name{ends} {CALL_LINES}",
            lines(
                lambda x: ["is on a phone the claim is about"] if x["src"] in self.sources else []
            ),
        )
        self.each(
            "calls on another app or with several people",
            rf"A call on another app, or one that names several people,{ends} {CALL_LINES}",
            lines(
                lambda x: (
                    (
                        ["is in the call log and names one person a side"]
                        if app(x) == CALL_LOG and x["id"] not in self.several
                        else []
                    )
                    + ([] if x["src"] in self.sources else ["is on another phone"])
                )
            ),
        )
        self.each(
            "calls on another app or phone",
            r"A call on another app, one that names several people, or one in another phone's log"
            rf"{ends} {CALL_LINES}",
            lines(lambda x: []),
        )

        def lasted(m: re.Match[str]) -> list[str]:
            lo, hi = (int(m[x]) for x in ("lo", "hi"))
            out = []
            for i, s in re.findall(r"(call:[^\s;]+) at [^;]+?, (\d+) s", m["ids"]):
                out += [f"{i} lasted {s} s"] if lo <= int(s) <= hi else []
                out += [] if self.within(i) else [f"{i} is outside the window"]
            asked = re.search(r"lasting (\d+) to (\d+) s", self.searched)
            if asked and (int(asked[1]), int(asked[2])) != (lo, hi):
                out.append(f"the check asked for {asked[1]} to {asked[2]} s")
            return out

        self.each(
            "calls of another length",
            r"Every call between them(?: on [^:]+?)? in the window has a recorded length outside"
            r" (?P<lo>\d+) to (?P<hi>\d+) s: (?P<ids>call:[^\s;]+ at [^;]+?, \d+ s(?:; call:[^\s;]+"
            r" at [^;]+?, \d+ s)*)",
            lasted,
        )

    def call(self, x: re.Match[str]) -> list[str]:
        """One call as a line gives it, against its row."""
        i, k = x["id"], self.k
        real = {c: self.s._one(c, i) for c in ("app", "source_id", "duration_s", "direction")}
        if real["app"] is None:
            return ["is not in the case"]
        app = "the call log" if str(real["app"]).strip().casefold() == CALL_LOG else real["app"]
        says = {"app": x["app"], "source_id": x["src"], "direction": x["way"]}
        out = [
            f"has {c} {real[c] if c != 'app' else app}"
            for c, v in says.items()
            if v != (app if c == "app" else real[c] or "unknown")
        ]
        length = None if x["s"] is None else int(x["s"])
        out += [] if length == real["duration_s"] else [f"lasted {real['duration_s']} s"]
        out += [] if self.within(i) else ["is outside the window"]
        # one with a number written another way can be said beside a result that rests on others
        out += [] if i in self.cited or x["form"] else ["is not cited"]
        on, dev, lacks = self.on(i), self.device(i), x["lacks"] or ""
        own = {a for a in on if dev and k.rows[a][1] == dev}
        wrong = (
            (lacks.startswith("names several") and i not in self.several)
            or (lacks.startswith("names neither") and on)
            or (lacks.startswith("names only") and (len(on) != 1 or not own))
            or (lacks.startswith("leaves") and (len(on) != 1 or own))
        )
        out += ["does not lack that"] if wrong else []
        if x["by"]:
            theirs = self.is_phones(x["by"], dev)
            out += ["was placed by the other side"] if theirs != (x["way"] == "outgoing") else []
        return out

    def is_phones(self, by: str, dev: str | None) -> bool:
        """Whether a line's words for a side ("the phone" the claim is about, a person, an
        account) are for the user of the phone whose log holds the call."""
        if by == "the phone":
            return dev in (self.p.get("device_ids") or ())
        own = {i for i, r in self.k.rows.items() if r[1] == dev}
        if by.startswith("person:"):
            return by in self.k.owner[dev or ""] or any(by in self.k.tied[i] for i in own)
        numbers = {re.sub(r"[\s().-]", "", self.k.rows[i][3]) for i in own}
        return any(
            re.sub(r"[\s().-]", "", self.k.rows[a][3]) in numbers
            for a in by.split("/")
            if a in self.k.rows
        )

    def saved_names(self) -> None:
        """What a check says of a name that several accounts, or the contact list alone, hold."""

        def one(name: str, account: str, how: str) -> list[str]:
            ids = self.k.named.get(account.casefold())
            if not ids:
                return [f"no account is {account}"]
            return [] if any(self.k.gives(how, name, i) for i in ids) else [f"{how} does not"]

        theirs: set[str] = set()

        def also(m: re.Match[str]) -> list[str]:
            out, at, more = [], m.end(), True
            while more and (x := HOW.match(self.detail, at)):
                theirs.update(self.k.named.get(x["a"].casefold(), ()))
                out += one(m["name"], x["a"], x["how"])
                at, more = x.end(), x["next"] is not None
            self.spans.append((m.start(), at))
            return [*out, "names no account"] if more else out

        self.each("names that another account may have", r"\"(?P<name>[^\"]+)\" -> also ", also)

        def wider(m: re.Match[str]) -> list[str]:
            ids = m["ids"].split(", ") if m["ids"] else []
            self.wider = len(ids) + int(m["more"] or 0)
            return [f"{i} is on no such account" for i in ids if not self.on(i) & theirs]

        self.each(
            "records of the other accounts of a name",
            r"(?:Reading (?:that account|those accounts) too would change this answer|The claim may"
            r" mean (?:that account|one of those accounts) alone, whose records do not contradict"
            r" it), so it stays open"
            r"(?:: (?P<ids>[^\s,]*[^\s,.](?:, [^\s,]*[^\s,.])*)"
            r"(?: and (?P<more>\d+) more)?(?=\.?(?:\s|$)))?",
            wider,
        )

        def alone(m: re.Match[str]) -> list[str]:
            """Every contact of the name, and none on an account or a chat."""
            name, rows = same_letters(m["name"]), self.k.contacts
            true = [
                f"{i} ({(x or '').strip() or 'no number or id'})"
                for i, n, x in rows
                if same_letters(n or "") == name
            ]
            said = f"{', '.join(true[:3])}{f' and {len(true) - 3} more' if true[3:] else ''}"
            out = [] if said == (m["on"] or "") else [f"the contact list has {said or 'none'}"]
            rows = {} if self.p.get("channels") else self.k.rows  # else an account of another app
            on = [i for i, r in rows.items() if r[1] is None and same_letters(r[4] or "") == name]
            return out + [f"{i} shows it" for i in on]

        self.each(
            "names no account has",
            r"\"(?P<name>[^\"]+)\" matched no account, thread(?:,| or) sender(?: or contact|\. Only"
            r" the contact list has it: (?P<on>.+?(?: and \d+ more|\)))(?=\. |\.?$))",
            alone,
        )

    def handles(self) -> None:
        def found(m: re.Match[str]) -> list[str]:
            want = m["handle"].strip().removeprefix("@").casefold()
            got = [
                i
                for i in self.k.named.get(m["a"].casefold(), ())
                if self.k.rows[i][0] == m["src"]
                and re.sub(r"[\s().-]", "", self.k.rows[i][3].casefold().removeprefix("@"))
                == re.sub(r"[\s().-]", "", want)
            ]
            return [] if got else ["no account of that file has it for its identifier"]

        self.each(
            "handles that are an account's own id",
            r"[\"'](?P<handle>[^\"']+)[\"'] -> (?P<a>(?:(?! -> )[^;])+?) \(account identifier in"
            r" (?P<src>[^\s;)]+)",
            found,
        )

        def one_account(m: re.Match[str]) -> list[str]:
            on = self.k.split(m["who"])
            if on is None:
                return ["it names an account the case does not hold"]
            a, b = (x.partition(" ")[2] for x in on[:2]) if len(on) > 1 else ("", "")
            digits = [re.sub(r"\D", "", x) for x in (a, b)]
            why, ids = m["why"], [i for x in on for i in self.k.named[x]]
            files = [{self.k.rows[i][0] for i in self.k.named[x]} for x in on]
            true = (
                (why.startswith("the export shows") and any(map(self.k.by_name_only, ids)))
                or (why.startswith("they differ") and a.lstrip("@") == b.lstrip("@"))
                or (why.startswith("one is a phone number and the other an address")
                    and ("@" in a) != ("@" in b))
                or (why.startswith("they may be one phone number")
                    and digits[0][-7:] == digits[1][-7:] and len(digits[0]) >= 7)
                or (why.startswith("they are two addresses") and "@" in a and "@" in b)
                or (why.startswith("no one file") and not files[0] & files[1])
                or (why.startswith("one is a") and "one account can have both" in why)
            )  # fmt: skip
            return [] if true else ["the accounts do not stand so"]

        self.each(
            "handles that may be one account",
            r"The handles resolve to (?P<who>[^;]+?), but (?P<why>[^;.]+?), so they may be one"
            r" account",
            one_account,
        )
        self.each(
            "handles whose name another account has",
            r"The handles resolve to (?P<who>[^;]+?), but a name of theirs is on another account"
            r" too, so whether they are one is open",
            lambda m: (
                ["it names an account the case does not hold"]
                if self.k.split(m["who"]) is None
                else []
                if " -> also " in self.detail
                else ["it names no other account"]
            ),
        )

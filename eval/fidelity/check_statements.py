"""Read what each check says its records hold against the case's stored rows.

The tracer proves that a check's sentence stands on the page word for word. This proves that the
sentence is true: each account it names is on a record it lists, each side it calls missing is
missing, each count is the number of records listed, and each record it puts inside or outside
the window is there. A count in a form it cannot read is a finding, never a pass.

Read-only, and imports nothing from Mabillon, like the tracer.
"""

from __future__ import annotations

import json
import re
import sqlite3
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import cached_property
from pathlib import Path

from eval.fidelity.case_facts import utc
from eval.fidelity.check_accounts import AccountLines, Accounts
from eval.fidelity.check_near import NearMiss, weekday
from eval.fidelity.import_lines import several_on_a_side, two_lengths
from eval.fidelity.last_audit import only_the_last
from eval.fidelity.near_misses import DATE, RECORD
from eval.fidelity.not_tested import untrue
from eval.fidelity.phone_zones import HELD, WRITTEN, PhoneZones, ends, reread
from eval.fidelity.room_left import SHORT, about, rough, short
from eval.fidelity.usable import Usable

ID = r"(?:msg|call):[A-Za-z0-9_.-]+:[^\s,;]+?(?=[,;)]|[.:](?:\s|$)|\s|$)"
_IDS = rf"(?:{ID}(?:, {ID})*)"
# a long list ends "and 17 more"
_MORE = r"(?: and (?P<more>\d+) more)?"
_AT = r"(?: \((?:message|call) on [^)]*\))?(?: at [^(]*?\(printed [^()]*(?:\([^()]*\))?[^()]*\))?"
_ROWS = rf"(?:{ID}{_AT}(?:; {ID}{_AT})*)"
_WINDOW = re.compile(
    r"\((\d{4}-\d\d-\d\d \d\d:\d\d:\d\d|open) to (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d|open) UTC\)"
)
# a number that counts something: "3 calls", "sent 12 of them", "Counted 21;", "Found 6 inside"
_COUNT = re.compile(
    r"(?:(?<=^)|(?<=[.:;] )|(?<=\bCounted )|(?<=\bFound )|(?<=\bsent ))\d+(?= [a-z]|[;.])"
)
# "3 calls in the window or with no usable time", "2 matching messages", up to the next count
_WHAT = (
    r"(?P<n>\d+) (?:matching )?(?P<what>messages|calls|rows)\b"
    r"(?:(?!\b\d+ (?:matching )?(?:messages|calls|rows)\b|: ).)*?"
)
# a check's sentence that counts or places records, by the words it is told by
SENTENCE = re.compile(
    r"\b(?P<n>\d+)(?= rows (?:name|could not be placed)"
    r"| (?:matching )?(?:calls|messages|rows)\b[^.:]{0,120}? (?:name (?:no|neither|only)\b"
    r"|name (?:every|the) party the claim"
    r"|may name one|have no (?:usable time|recorded sender|message service)|do not say their kind"
    r"|are stored as|are on another app than\b"
    r"|are on a (?:party's own number|phone the claim|number confirmed))"
    r"| of them carr(?:y|ies)\b| pairs? of counted\b| inside the window: )"
    r"|\b(?P<n3>\d+)(?= (?:messages?|calls?|records?) (?:is|are|in a chat|in chats) with )"
    r"|\bCounted (?P<n1>\d+)(?=(?: calls)?; the claim says)|\) sent (?P<n2>\d+)(?= of them|\.)"
)
# records with a number nobody is tied to, which may be a party's too
_NOBODYS = (
    r"\b(?P<n>\d+) (?P<what>messages?|calls?|records?) (?:is|are) with (?P<who>.+?)"
    r"(?: and (?P<rest>\d+) more)?\. No confirmed link says who used (?:that account|those"
    rf" accounts), so (?:it|they) may be between the two: (?P<ids>{_IDS}){_MORE}"
)
# the same for messages stored with no side, in the chat of such a number
_SILENT = _NOBODYS.replace(
    "(?P<what>messages?|calls?|records?) (?:is|are) with ",
    "(?P<what>messages?) in (?:a chat|chats) with ",
).replace(r"more)?\. No", r"more)? stores? no sender and no receiver\. No")
# messages with a side missing, in the chat of a number a party may write another way: a confirmed
# fact ties each such number to someone
_SPELLED = (
    r"\b(?P<n>\d+) (?P<what>messages) name no sender or no receiver and are in a chat with"
    r" (?P<who>.+?)(?: and (?P<rest>\d+) more)?, whose number may be a party's in another form, so"
    rf" they may be between the two: (?P<ids>{_IDS})"
)
# a result the claim's own words for its time hold open
_LOOSE = re.compile(
    r'The claim\'s words "(?P<words>[^"]+)" (?:leave room for the time of'
    rf" (?P<ids>{_IDS}), so it does not contradict the claim"
    r"|can mean another time, and read so this check gives another result, so it does not settle"
    r" the claim)"
)


# "shortly after", "a little before", "not long after": near a time, on the side they name
_NEARLY = re.compile(
    r"\b(?:shortly|soon|just|right|immediately|moments?|minutes|seconds|little|long)"
    r" (?:after|before)\b"
)


def _reach(words: str) -> tuple[timedelta, timedelta]:
    """How far before and after its window a record may stand and still be what these words mean:
    an hour for "shortly after", a day for "midnight" and "the night of", and 15 minutes more on
    each side; any distance for "after" and "before" alone."""
    near, hour, any_ = timedelta(minutes=15), timedelta(hours=1), timedelta(days=366 * 60)
    if _NEARLY.search(words):
        return (near, hour) if " after " in words else (hour, near)
    if re.search(r"midnight|night|evening|late ", words):
        day = timedelta(days=1, hours=1) + near  # a night the clocks change is 25 hours
        return (day, day) if "midnight" in words else (near, day)
    if re.search(r"\b(?:before|until|till|prior|earlier than|by|up to|or earlier)\b", words):
        return (any_, timedelta(0))
    return (timedelta(0), any_)


# the phone's own message and call services, as an import names them
_PHONE_APPS = "sms|mms|rcs|imessage|phone|calls?"


def _held(named: str, accounts: set[str]) -> bool:
    """Whether an account a sentence names ("tel +19195550103") is one of these, each written with
    its own app's name and as stored ("sms +1 (919) 555-0103"). The phone's own services are all
    "tel" to a check, which drops a number's layout; any other app is only itself."""
    named = named.removesuffix(" (shown by name only)")
    if not named.startswith("tel "):
        return named in {re.sub(r"^skype 8:(?=live:)", "skype ", a) for a in accounts}
    ident = named.removeprefix("tel ")
    own = {i for a in accounts if (i := re.sub(rf"^(?:{_PHONE_APPS}) ", "", a)) != a}
    return ident in own or ident in {re.sub(r"[\s().\-]", "", i) for i in own if "@" not in i}


class Statements:
    """The checks of one case, read against its records."""

    def __init__(self, case_db: Path, zones: PhoneZones | None = None) -> None:
        self.zones = zones
        self.c = sqlite3.connect(f"file:{case_db}?mode=ro", uri=True)
        only_the_last(self.c)
        self.account = {
            i: f"{app} {ident}".casefold()
            for i, app, ident in self.c.execute("SELECT id, app, identifier FROM accounts")
        }
        # accounts a confirmed link, or a confirmed owner of their phone, ties to a person
        self.tied: set[str] = set()
        held = {r[0] for r in self.c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        # the service a message was sent by and a call's kind, for the records that state one
        self.stated: dict[str, str] = {}
        for table, key, value in (
            ("message_services", "message_id", "service"),
            ("call_kinds", "call_id", "kind"),
        ):
            if table in held:
                rows = self.c.execute(f"SELECT {key}, {value} FROM {table}")  # noqa: S608
                self.stated |= {i: str(v).casefold() for i, v in rows if v}
        if {"identity_links", "stipulations"} <= held:
            for sql in (
                "SELECT account_id FROM identity_links WHERE status = 'confirmed'",
                "SELECT a.id FROM accounts a JOIN stipulations s ON s.subject_id = a.device_id"
                " WHERE s.status = 'confirmed'",
            ):
                self.tied |= {self.account.get(i, "") for (i,) in self.c.execute(sql)}
        # records the import lists as possible copies, and as MMS that may have more receivers
        self.copies: set[str] = set()
        self.fewer: set[str] = set()
        self.not_sent: set[str] = set()
        if "source_coverage" in held:
            for (x,) in self.c.execute("SELECT payload_json FROM source_coverage"):
                p = json.loads(x)
                self.copies |= {*(p.get("numbered_copy_records") or [])}
                self.fewer |= {*(p.get("messages_that_may_have_more_receivers") or [])}
                self.not_sent |= {*(p.get("messages_not_shown_as_sent") or {})}
        self.read: Counter[str] = Counter()
        self.bad: list[tuple[str, str]] = []

    def close(self) -> None:
        self.c.close()

    # ---- a record's stored values

    def _one(self, column: str, rid: str) -> object:
        table = "calls" if rid.startswith("call:") else "messages"
        row = self.c.execute(
            f"SELECT {column} FROM {table} WHERE id = ?",  # noqa: S608 - names from this file
            (rid,),
        ).fetchone()
        return row[0] if row else None

    def sides(self, rid: str) -> tuple[list[str], list[str]]:
        """The accounts stored on a record's two sides."""
        if rid.startswith("call:"):
            a, b = self._one("from_account_id", rid), self._one("to_account_id", rid)
            return [str(a)] if a else [], [str(b)] if b else []
        s = self._one("sender_account_id", rid)
        to = self.c.execute(
            "SELECT account_id FROM message_recipients WHERE message_id = ?", (rid,)
        )
        return [str(s)] if s else [], [str(x) for (x,) in to if x]

    def in_chat(self, rid: str) -> list[str]:
        """The accounts stored on any message of a message's chat."""
        chat = "SELECT id FROM messages WHERE thread_id = ?"
        rows = self.c.execute(
            f"SELECT sender_account_id FROM messages WHERE id IN ({chat})"  # noqa: S608
            f" UNION SELECT account_id FROM message_recipients WHERE message_id IN ({chat})",
            (self._one("thread_id", rid),) * 2,
        )
        return [str(x) for (x,) in rows if x]

    def when(self, rid: str) -> datetime | None:
        ts = Usable(self.c).of(rid)
        if not ts:
            return None
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=UTC)

    def empty(self, rid: str) -> bool:
        """A message with nothing to read in it: no letter, sign or picture, and no attachment."""
        words = "".join(ch for ch in str(self._one("body", rid) or "") if ch.isprintable())
        held = self.c.execute("SELECT 1 FROM attachments WHERE message_id = ?", (rid,)).fetchone()
        return not words.replace("\ufffc", "").strip() and held is None

    # ---- the sentences

    def run(self) -> None:
        for claim, name, searched, ids, detail, params, outcome in self.c.execute(
            "SELECT a.claim_id, r.check_name, r.searched, r.record_ids_json, r.detail,"
            " a.params_json, r.outcome FROM check_results r"
            " JOIN assumptions a ON a.id = r.assumption_id"
            " ORDER BY r.id"
        ).fetchall():
            if name in (RECORD, DATE):
                self.near(f"{claim} {name}", json.loads(params), searched, detail, json.loads(ids))
                continue
            self.check(
                f"{claim} {name}",
                detail or "",
                searched or "",
                json.loads(ids or "[]"),
                json.loads(params),
            )
            self.zone(f"{claim} {name}", json.loads(params), detail or "", outcome, claim)
            self.loose(f"{claim} {name}", json.loads(params), detail or "", outcome)
            self.rounded(f"{claim} {name}", json.loads(params), detail or "", outcome)
        self.not_tested()

    def not_tested(self) -> None:
        """Why a claim was not tested, as its last audit logged it, held to the case's rows."""
        if (
            self.c.execute("SELECT 1 FROM sqlite_master WHERE name = 'audit_log'").fetchone()
            is None
        ):
            return
        last: dict[str, str | None] = {}
        audited: dict[str, str] = {}  # the claim's words then, where they were edited since
        for action, x in self.c.execute(
            "SELECT action, payload_json FROM audit_log"
            " WHERE action IN ('pipeline.claim', 'claim.status') ORDER BY seq"
        ):
            p = json.loads(x)
            if action == "pipeline.claim":
                last[p["claim_id"]] = p.get("not_tested")
                audited.pop(p["claim_id"], None)
            elif p.get("text") is not None and p.get("was_text") is not None:
                audited.setdefault(p["claim_id"], p["was_text"])
        texts = dict(self.c.execute("SELECT id, text FROM claims")) | audited
        for claim, logged in last.items():
            if logged:
                self.read["why a claim was not tested"] += 1
                bad = untrue(self.c, texts.get(claim, ""), logged)
                self.bad += [(f"{claim} not tested", x) for x in bad]

    def _beside(self, claim: str, raw: str) -> bool:
        """Whether the claim writes a zone right after these words, each time it has them."""
        row = self.c.execute("SELECT text FROM claims WHERE id = ?", (claim,)).fetchone()
        after = (row[0] or "").split(raw)[1:] if row and raw else []
        return bool(after) and all(WRITTEN.match(x.lstrip(" \t\n([,")) for x in after)

    def zone(self, where: str, params: dict, detail: str, outcome: str, claim: str = "") -> None:
        """A result not used because another time zone would change it: the zone is the one its
        window is read in and a phone's file states, no words of the claim write one, the answers
        were as it says when the audit began, and its window holds other records in the other
        zone."""
        if not re.search(r"Waits for the examiner|Not used, as the answer", detail):
            return
        self.read["results another zone would change"] += 1
        m, at = HELD.search(detail), ends(params)
        if m is None or at is None or self.zones is None:
            self.bad.append((where, f"a held result in a form no check reads: {detail[-200:]!r}"))
            return
        w, z = params["window"], self.zones
        mine = z.phones(params, z.at_audit)
        bad = [] if outcome == "inconclusive" else [f"stored as {outcome}"]
        bad += [] if m["zone"] == w["tz"] else [f"its window is read in {w['tz']}"]
        bad += [] if mine else ["no phone waits for an answer about this zone"]
        bad += ["the other result is the same one"] * (m["was"] == m["would"])
        said = str(w.get("raw") or "")
        if WRITTEN.search(said) or self._beside(claim, said):
            bad.append(f"the claim writes its own zone: {w['raw']!r}")
        if (m["said"] or "") != z.said(mine, z.at_audit):
            bad.append(f"the answers were {z.said(mine, z.at_audit) or 'not given'}")
        if m["two"] and at[1] - at[0] <= timedelta(hours=1):
            bad.append("its window is no longer than an hour")
        if m["other"]:
            try:
                there = reread(*at, w["tz"], m["other"], m["other"])
            except (ValueError, KeyError):
                there = at
            if self.inside(*at) == self.inside(*there):
                bad.append(f"the window holds the same records in {m['other']}")
        self.bad += [(where, f"{x}: {m[0]!r}") for x in bad]

    def loose(self, where: str, params: dict, detail: str, outcome: str) -> None:
        """A result held open because the claim's words for its time leave room: the words are the
        claim's, and each record named stands outside the window, as near as the words allow."""
        for m in _LOOSE.finditer(detail):
            self.read["results the claim's loose words hold open"] += 1
            bad = [] if outcome == "inconclusive" else [f"stored as {outcome}"]
            raw, said = str((params.get("window") or {}).get("raw") or ""), m["words"]
            if said not in " ".join(raw.split()):
                bad.append(f"the claim's time is {raw!r}")
            low, wide = said.lower(), where.endswith((" count", " absence"))
            vague = _NEARLY.search(low) or re.search(r"midnight|night|evening|late", low)
            tz = str((params.get("window") or {}).get("tz") or "UTC")
            if (m["ids"] is None) != wide or wide and not (vague or rough(said)):
                bad.append("another check says this")
            before, after = _reach(low)
            if rough(said) and not vague and not re.search(r"\b(?:after|before)\b", low):
                before = after = timedelta(0)  # only as near as "about" allows
            at = ends(params)
            for i in re.findall(ID, m["ids"] or ""):
                t = self.when(i)
                if t is None or at is None:
                    bad.append(f"{i} has no time")
                elif at[0] <= t <= at[1]:
                    bad.append(f"{i} at {t} is inside the window")
                elif about(said, t, tz):
                    continue
                elif not at[0] - before <= t <= at[1] + after:
                    bad.append(f"{i} at {t} is too far from the window")
            self.bad += [(where, f"{x}: {m[0]!r}") for x in bad]

    def rounded(self, where: str, params: dict, detail: str, outcome: str) -> None:
        """A result held open because a call is a few seconds short of a length told in round
        numbers."""
        if "gives a round length" not in detail:
            return
        self.read["results a round length holds open"] += 1
        m = SHORT.search(detail)
        bad = [] if outcome == "inconclusive" else [f"stored as {outcome}"]
        if m is None or not where.endswith((" time", " caller")):
            bad.append("in a form no check reads")
        else:
            bad += short(m, params, lambda i: self._one("duration_s", i))
        self.bad += [(where, f"{x}: {detail[-200:]!r}") for x in bad]

    def inside(self, a: datetime, b: datetime) -> tuple[int, int]:
        """Where a window falls among the times of the case's records."""
        return bisect_left(self.times, a), bisect_right(self.times, b)

    @cached_property
    def times(self) -> list[datetime]:
        got = [
            utc(x)
            for table in ("messages", "calls", "locations")
            for (x,) in self.c.execute(f"SELECT ts_utc FROM {table}")  # noqa: S608
        ]
        return sorted(t for t in got if t is not None)

    def near(self, where: str, params: dict, searched: str, detail: str, ids: list[str]) -> None:
        """A near miss, whole: every sentence of it is known and true."""
        date = where.endswith(DATE)
        said = NearMiss(self.c, params, searched, detail, ids).run() if ids else ["no record"]
        self.read["the date a claim writes" if date else "near misses"] += 1
        self.bad += [(where, x) for x in (weekday(params, detail) if date else said)]

    @cached_property
    def accounts(self) -> Accounts:
        return Accounts(self)

    @staticmethod
    def moment(at: str) -> datetime:
        t = datetime.fromisoformat(at.replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=UTC)

    def check(
        self,
        where: str,
        detail: str,
        searched: str,
        cited: list[str],
        params: dict | None = None,
    ) -> None:
        about = AccountLines(self.accounts, where, params or {}, detail, searched, cited)
        spans = about.run()

        def each(kind: str, pattern: str, test: Callable[[re.Match[str]], list[str]]) -> None:
            for m in re.finditer(pattern, detail):
                self.read[kind] += 1
                spans.append(m.span())
                self.bad += [(where, f"{x}: {m.group(0)[:160]!r}") for x in test(m)]

        def listed(m: re.Match[str], unit: str = "") -> list[str]:
            ids = re.findall(ID, m["ids"])
            k = len(ids) + int(m.groupdict().get("more") or 0)
            out = [] if int(m["n"]) == k else [f"says {m['n']}, lists {k}"]
            out += [f"{i} is not in the case" for i in ids if self._one("id", i) is None]
            wrong = [i for i in ids if unit and not i.startswith(unit)]
            return out + ([f"{len(wrong)} of them are not that kind of record"] if wrong else [])

        def unit(m: re.Match[str]) -> str:
            return {"messages": "msg:", "calls": "call:"}.get(m["what"], "")

        def rows_name(m: re.Match[str]) -> list[str]:
            held = {
                i: {self.account.get(x, "") for s in self.sides(i) for x in s}
                for i in re.findall(ID, m["ids"])
            }
            named = [x.casefold() for x in m["who"].split(", ")]
            on = set().union(*held.values()) if held else set()
            out = [f"{x} is on none of them" for x in named if x not in on]
            counted = listed(m) if "n" in m.groupdict() else []
            return counted + out + [f"{i} names none" for i, h in held.items() if not h & {*named}]

        def someone_elses(m: re.Match[str]) -> list[str]:
            named = [x.casefold() for x in m["who"].split(", ")]
            return rows_name(m) + [f"{x} is not confirmed" for x in named if x not in self.tied]

        def rest_of(m: re.Match[str]) -> list[str]:
            """The records behind "and 3 more": an "exactly" cites each, right after those its
            line lists; an "at most" cites none of them."""
            last = re.findall(ID, m["ids"])[-1]
            if not m["more"] or "the claim says exactly" not in detail or last not in cited:
                return []
            at = cited.index(last) + 1
            return cited[at : at + int(m["more"])]

        def nobodys(m: re.Match[str], chat: bool = False) -> list[str]:
            """Each record listed holds an account no confirmed fact ties to anyone, and each
            account named is such a one, on one of the records unless the list is cut short. With
            `chat`, each stores no side, and the accounts are those of its chat."""
            named = [x.casefold() for x in m["who"].split(", ")]
            what = {"m": "msg:", "c": "call:"}.get(m["what"][0], "")
            loose: set[str] = set()
            out = listed(m, what)
            for i in [*re.findall(ID, m["ids"]), *rest_of(m)]:
                on = {self.account.get(x, "") for s in self.sides(i) for x in s}
                if chat:
                    out += [f"{i} stores a side"] if on else []
                    on = {self.account.get(x, "") for x in self.in_chat(i)}
                on -= self.tied
                out += [] if on else [f"{i} holds no account that is not confirmed as someone's"]
                if on and not m["rest"] and not any(_held(x, on) for x in named):
                    out.append(f"{i} is on none of the accounts named")
                loose |= on
            if m["more"] is None:
                wanted = len(named) + int(m["rest"] or 0)
                out += [] if len(loose) >= wanted else [f"they hold {len(loose)} such accounts"]
                out += [f"{x} is on none of them" for x in named if not _held(x, loose)]
            known = [x for x in named if _held(x, self.tied) and not _held(x, loose)]
            return out + [f"{x} is confirmed as someone's" for x in known]

        def blank(m: re.Match[str]) -> list[str]:
            hedged = "or a spelling" in m["how"]
            both = [i for i in re.findall(ID, m["ids"]) if all(self.sides(i))]
            out = [f"{i} stores both sides" for i in both if not hedged]
            return listed(m, unit(m)) + out

        def spelled(m: re.Match[str]) -> list[str]:
            """Each record listed is in the chat of a number named, and each number named is
            confirmed as someone's and stands in another account of the case too."""
            named = [x.casefold() for x in m["who"].split(", ")]
            chats = [
                {self.account.get(x, "") for x in self.in_chat(i)} for i in re.findall(ID, m["ids"])
            ]
            out = listed(m, "msg:")
            out += [f"{i} stores a side" for i in re.findall(ID, m["ids"]) if any(self.sides(i))]
            if not m["rest"] and not all(any(_held(x, on) for x in named) for on in chats):
                out.append("one is in no chat with a number named")
            for x in named:
                if not any(_held(x, on) for on in chats):
                    out.append(f"none is in a chat with {x}")
                elif not _held(x, self.tied):
                    out.append(f"{x} is not confirmed as someone's")
                tail = re.sub(r"\D", "", x)[-7:]
                others = [a for a in self.account.values() if not _held(x, {a})]
                if len(tail) == 7 and not any(tail in re.sub(r"\D", "", a) for a in others):
                    out.append(f"no other account writes the number of {x}")
            return out

        def filled(want: int) -> Callable[[re.Match[str]], list[str]]:
            def test(m: re.Match[str]) -> list[str]:
                out = listed(m, unit(m)) if "n" in m.groupdict() else []
                return out + [
                    f"{i} stores {k} sides"
                    for i in re.findall(ID, m["ids"])
                    if (k := sum(map(bool, self.sides(i)))) != want
                ]

            return test

        def every(test: Callable[[str], str]) -> Callable[[re.Match[str]], list[str]]:
            """Each record listed, by a test that says what is wrong with one."""

            def run(m: re.Match[str]) -> list[str]:
                out = listed(m, unit(m)) if "n" in m.groupdict() else []
                return out + [f"{i} {x}" for i in re.findall(ID, m["ids"]) if (x := test(i))]

            return run

        blank_side = "stores a side that is blank"

        def one_line(rid: str) -> str:
            """Both sides stored, and the same phone line by its last seven digits."""
            tails = [
                {re.sub(r"\D", "", self.account.get(x, ""))[-7:] for x in s}
                for s in self.sides(rid)
            ]
            both = {t for t in tails[0] & tails[1] if len(t) == 7}
            return "" if both else "does not store one line on both sides"

        def stored_as(m: re.Match[str]) -> list[str]:
            names = {x.casefold() for x in m["service"].split(" or ")}
            on = {i: self.stated.get(i, "") for i in re.findall(ID, m["ids"])}
            out = [f"{i} is stored as {v or 'none'}" for i, v in on.items() if v not in names]
            return out + (listed(m, unit(m)) if "n" in m.groupdict() else [])

        each(
            "rows that name accounts",
            rf"{_WHAT} name (?P<who>(?:(?! name ).)+?), which may write a"
            rf"(?:(?!: {ID}).)*: (?P<ids>{_IDS})",
            rows_name,
        )
        each(
            "rows on a party's own number",
            rf"{_WHAT} are on a party's own number \((?P<who>.+?)\), and the two (?:(?!: {ID}).)*"
            rf": (?P<ids>{_IDS})",
            rows_name,
        )
        each(
            "rows on a number confirmed as someone else's",
            rf"{_WHAT} are on a number confirmed as someone else's \((?P<who>.+?)\), written so"
            rf"(?:(?!: {ID}).)*: (?P<ids>{_IDS})",
            someone_elses,
        )
        each(
            "rows on a number confirmed as someone else's",
            r"A call on a number confirmed as someone else's \((?P<who>.+?)\), written so"
            rf"(?:(?!: {ID}).)*: (?P<ids>{ID} at [^;]+?, \d+ s(?:; {ID} at [^;]+?, \d+ s)*)",
            someone_elses,
        )
        each(
            "rows on a look-alike number beside the parties",
            rf"{_WHAT} name (?:every|the) party the claim names, and also (?P<who>.+?), written so"
            rf"(?:(?!: {ID}).)*: (?P<ids>{_IDS})",
            lambda m: rows_name(m) + every(lambda i: "" if all(self.sides(i)) else blank_side)(m),
        )
        each(
            "records that may name one line twice",
            rf"{_WHAT} may name one phone line twice[^:]*: (?P<ids>{_IDS}){_MORE}",
            every(one_line),
        )
        each(
            "records that may name one line twice",
            rf"(?P<ids>{ID}) on [^.;]+? may name one phone line twice",
            every(one_line),
        )
        each(
            "records that may name one line twice",
            rf"A call that may name one phone line twice[^:]*: (?P<ids>{_IDS})",
            every(one_line),
        )
        each(
            "calls on another phone",
            rf"{_WHAT} are on a phone the claim does not name[^:]*: (?P<ids>{_IDS})",
            every(lambda i: ""),
        )
        each(
            "messages with no service stored",
            rf"{_WHAT} have no message service stored[^:]*: (?P<ids>{_IDS})",
            every(lambda i: "stores one" if i in self.stated else ""),
        )
        each(
            "messages with no service stored",
            rf"(?P<ids>{ID}) on [^.;]+? has no message service stored",
            every(lambda i: "stores one" if i in self.stated else ""),
        )
        each(
            "messages by their service",
            rf"{_WHAT} are stored as (?P<service>[A-Z]+(?: or [A-Z]+)*), and SMS[^:]*:"
            rf" (?P<ids>{_IDS})",
            stored_as,
        )
        each(
            "messages by their service",
            rf"(?P<ids>{ID}) on [^.;]+? is stored as (?P<service>[A-Z]+), and SMS",
            stored_as,
        )
        each(
            "calls with no kind stored",
            rf"{_WHAT} do not say their kind[^:]*: (?P<ids>{_IDS})",
            every(lambda i: "stores one" if i in self.stated else ""),
        )
        listed_by = r"(?:is|are) listed by the import as a possible copy of another row"
        each(
            "possible copies the import lists",
            rf"(?P<n>\d+) of the matching (?P<what>calls) {listed_by}[^:]*: (?P<ids>{_IDS})",
            every(lambda i: "" if i in self.copies else "is not listed as one"),
        )
        each(
            "possible copies the import lists",
            rf"(?P<n>\d+) of the matching messages {listed_by}",
            lambda m: (
                []
                if 1 <= int(m["n"]) <= (k := len({*cited} & self.copies))
                else [f"{k} of the records cited are listed as one"]
            ),
        )
        each(
            "messages not shown as sent",
            rf"(?P<id>{ID}) is not shown as sent by its source, so its time is not used",
            lambda m: (
                ([] if m["id"] in self.not_sent else ["the import does not list it as one"])
                + ([] if m["id"] in cited else ["the check does not cite it"])
            ),
        )
        each(
            "messages with no words",
            rf"{_WHAT} have no words and no attachment stored[^:]*: (?P<ids>{_IDS})",
            every(lambda i: "" if self.empty(i) else "holds words or an attachment"),
        )
        each(
            "MMS that may have more receivers",
            rf"{_WHAT} are sent MMS whose source writes one receiver[^:]*: (?P<ids>{_IDS})",
            every(lambda i: "" if i in self.fewer else "is not listed as one"),
        )
        each(
            "records with no time",
            rf"{_WHAT} have no usable time: (?P<ids>{_IDS})",
            every(lambda i: "stores one" if self.when(i) else ""),
        )
        each(
            "records with no sender",
            rf"{_WHAT} have no recorded sender[^:]*: (?P<ids>{_IDS})",
            every(lambda i: "stores one" if self.sides(i)[0] else ""),
        )
        each(
            "records with a side missing",
            rf"(?P<n>\d+) (?P<what>messages|calls)(?P<how>(?:(?!\d+ (?:messages|calls))[^:])*?"
            r"name (?:no sender or no receiver(?! and are in a chat)|no other side|only one side)"
            r"[^:]*):"
            rf" (?P<ids>{_IDS})",
            blank,
        )
        each("records with a side missing", _SPELLED, spelled)
        each(
            "calls between them on another app",
            r"(?P<n>\d+) (?P<what>calls) between them are on another app than the phone's own call"
            rf" log[^:]*: (?P<ids>{_IDS})",
            every(
                lambda i: (
                    "is in the phone's own call log"
                    if (self._one("app", i) or "").strip().casefold() == "unknown"
                    else ""
                    if any(self.sides(i))
                    else "names nobody"
                )
            ),
        )
        each(
            "records with an account nobody is tied to",
            _NOBODYS,
            nobodys,
        )
        each(
            "records with no side in a chat with an account nobody is tied to",
            _SILENT,
            lambda m: nobodys(m, chat=True),
        )
        each(
            "records with both sides missing",
            rf"{_WHAT} name neither side[^:]*: (?P<ids>{_IDS})" + _MORE,
            filled(0),
        )
        each(
            "records with one side only",
            rf"{_WHAT} name only the phone's own side[^:]*:"
            rf" (?P<ids>{_IDS})",
            filled(1),
        )
        each(
            "records with one side only", rf"(?P<ids>{_IDS}) names? only the other side", filled(1)
        )
        each(
            "records with no receiver",
            rf"(?P<ids>{_IDS}) stores? no receiver",
            lambda m: [f"{i} stores one" for i in re.findall(ID, m["ids"]) if self.sides(i)[1]],
        )
        each(
            "records not placed",
            rf"(?P<n>\d+) rows could not be placed in the window or tied to both parties:"
            rf" (?P<ids>{_IDS})",
            listed,
        )

        # who sent it, how long it was, how it was logged
        def sent_by(m: re.Match[str]) -> list[str]:
            on = [self.account.get(x, "") for x in self.sides(m["id"])[0]]
            said = m["who"].casefold()
            by = set(self.sides(m["id"])[0]) & self.accounts.named.get(said, set())
            return [] if by or said in on else [f"its sender is {on}"]

        each(
            "senders",
            rf"(?P<id>{ID}) on [^.;]+? was sent by (?P<who>[^;]+?) \((?:[^()]|\([^()]*\))*\)\.",
            sent_by,
        )
        each(
            "records with no sender",
            rf"(?P<id>{ID}) on [^.;]+? has no recorded sender",
            lambda m: ["it stores one"] if self.sides(m["id"])[0] else [],
        )
        each(
            "call lengths",
            r"(?P<id>call:[^\s;]+)(?: on [^;]+? in \S+)? at [^;:]*(?::\d\d){1,2}[^;:.]*?,"
            r" (?P<s>\d+) s(?=[;,.]|$)",
            lambda m: (
                []
                if (d := self._one("duration_s", m["id"])) == int(m["s"])
                else [f"stored as {d} s"]
            ),
        )
        each(
            "calls with no length",
            rf"(?P<id>{ID}){_AT} has no recorded length",
            lambda m: ["it stores one"] if self._one("duration_s", m["id"]) is not None else [],
        )
        each(
            "logged directions",
            rf"(?P<id>{ID}){_AT} is logged '(?P<way>\w+)'",
            lambda m: (
                [] if m["way"] == (d := self._one("direction", m["id"])) else [f"stored as {d}"]
            ),
        )

        # pairs a few seconds apart
        def close_pairs(m: re.Match[str]) -> list[str]:
            pairs = [re.findall(ID, x) for x in m["pairs"].split("; ")]
            out = []
            if m["n"] and int(m["n"]) != len(pairs):
                out.append(f"says {m['n']}, lists {len(pairs)}")
            for p in pairs:
                at = [t for i in p if (t := self.when(i)) is not None]
                if (
                    len(p) != 2
                    or len(at) != 2
                    or abs((at[0] - at[1]).total_seconds()) > int(m["s"])
                ):
                    out.append(f"{p} are not two records that close")
            return out

        pair = rf"{ID} and {ID}"
        each(
            "pairs a few seconds apart",
            rf"(?P<n>)Rows (?P<pairs>{pair}(?:; {pair})*) are within (?P<s>\d+) seconds",
            close_pairs,
        )
        each(
            "pairs a few seconds apart",
            r"(?P<n>\d+) pairs? of counted (?:calls|messages) (?:are|is) within (?P<s>\d+) seconds"
            rf" of each other \((?P<pairs>{pair}(?:; {pair})*)\)",
            close_pairs,
        )

        # inside and outside the window
        windows = [
            tuple(None if x == "open" else datetime.fromisoformat(x + "+00:00") for x in m.groups())
            for m in _WINDOW.finditer(searched)
        ]

        def placed(inside: bool) -> Callable[[re.Match[str]], list[str]]:
            def test(m: re.Match[str]) -> list[str]:
                out = listed(m) if "n" in m.groupdict() else []
                if not windows:
                    return [*out, "the check states no window"]
                for i in re.findall(ID, m["ids"]):
                    t = self.when(i)
                    t = t.replace(microsecond=0) if t else None
                    held = t is not None and any(
                        (a is None or a <= t) and (b is None or t <= b) for a, b in windows
                    )
                    if held != inside:
                        out.append(f"{i} at {t} is {'outside' if inside else 'inside'}")
                return out

            return test

        each("records inside the window", rf"Inside the window: (?P<ids>{_ROWS})", placed(True))
        each("records outside the window", rf"Outside the window: (?P<ids>{_ROWS})", placed(False))
        each(
            "records inside the window",
            rf"Found (?P<n>\d+) inside the window: (?P<ids>{_ROWS})",
            placed(True),
        )

        # calls whose record names several people on one side, of whom the call stores the first
        several = several_on_a_side(self.c) if "several people on one side" in detail else {}
        on_a_side = (
            r"(?P<n>\d+) calls? names?, or may name, several people on one side, of whom only the "
            r"first is stored"
            rf"[^:]*: (?P<ids>{_ROWS}){_MORE}"
        )
        each(
            "calls that name several people on one side",
            on_a_side,
            lambda m: (
                listed(m)
                + [f"{i} names no several" for i in re.findall(ID, m["ids"]) if i not in several]
            ),
        )

        # what a count check counted: the records it cites, less those it could not place
        apart = {
            i
            for m in re.finditer(rf"\d+ (?:rows|calls|messages) [^:]*: ({_IDS})", detail)
            for i in re.findall(ID, m.group(1))
        }
        apart |= {i for m in re.finditer(on_a_side, detail) for i in re.findall(ID, m["ids"])}
        for form in (_NOBODYS, _SILENT):
            for m in re.finditer(form, detail):
                apart |= {*re.findall(ID, m["ids"]), *rest_of(m)}
        counted = [i for i in cited if i not in apart]
        if about.wider is not None:  # and less those of another account the name may be
            counted = counted[: len(counted) - about.wider]
        each(
            "counts",
            r"Counted (?P<n>\d+)(?: calls)?; the claim says",
            lambda m: [] if int(m["n"]) == (k := len(counted)) else [f"the check cites {k}"],
        )
        silent = [i for i in counted if i.startswith("call:") and not self._one("duration_s", i)]
        twice = two_lengths(self.c) if silent else {}
        # two lengths above 0 connected, unless the call is logged missed
        may_not = [
            i
            for i in silent
            if i in twice and (twice[i] != "answered" or self._one("direction", i) == "missed")
        ]
        each(
            "counts of calls with no length",
            r"(?P<n>\d+) counted calls have no length or a zero length",
            lambda m: (
                [] if int(m["n"]) == (k := sum(i not in twice for i in silent)) else [f"{k} do"]
            ),
        )
        each(
            "counts of calls with two lengths",
            r"(?P<n>\d+) counted calls? writes? two different lengths",
            lambda m: [] if int(m["n"]) == len(may_not) else [f"{len(may_not)} do"],
        )
        each(
            "counts of deleted records",
            r"(?P<n>\d+) of them carr(?:y|ies) the source's deletion flag",
            lambda m: (
                []
                if int(m["n"]) == (k := sum(bool(self._one("deleted_flag", i)) for i in counted))
                else [f"{k} do"]
            ),
        )

        def sent(m: re.Match[str]) -> list[str]:
            listed = m["who"].casefold().split(", ")
            who = {i for x in listed for i in self.accounts.named.get(x, ())}
            who |= {i for i, x in self.account.items() if x in listed}
            k = sum(bool(who & set(self.sides(i)[0])) for i in counted)
            return [] if k == int(m["n"]) else [f"{k} are from those accounts"]

        each("counts by sender", r"\((?P<who>[^;]+?)\) sent (?P<n>\d+)(?: of them)?\b", sent)

        for m in _COUNT.finditer(detail):
            if not any(a <= m.start() and m.end() <= b for a, b in spans):
                at = detail[max(0, m.start() - 20) : m.end() + 60]
                self.bad.append((where, f"a count in a form no check reads: {at!r}"))

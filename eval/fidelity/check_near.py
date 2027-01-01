"""Read what a near miss says of its record against the case's stored rows and the claim's words.

A near miss (rule 1c) asks an expert to contradict a claim, so each thing it says is worked out
again: that no message has the claim's words, that the one it names has them but for the words it
gives, on that app, from that side; that a call is that far from the minute the claim states, or
in it and placed by the other side. A sentence in a form this does not know is a finding.

Used by check_statements.py; read-only, and imports nothing from core/ or ui/.
"""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from eval.fidelity.near_misses import weekday_said
from eval.fidelity.usable import Usable

ID = r"(?:msg|call):[A-Za-z0-9_.-]+:[^\s,;]+?(?=[,;)]|[.:](?:\s|$)|\s|$)"
_PRINTED = r"\(printed [^()]*(?:\([^()]*\)[^()]*)*\)"
_WHEN = rf" at \d{{4}}-\d\d-\d\d \d\d:\d\d:\d\d [^\s,;.()]+(?: {_PRINTED})?"
_AT = ID + _WHEN
_BLANK = r"(?: \(no recorded length\))?"
_Q = r'"[^"]*"(?: then "[^"]*")*'
_WORD = re.compile(r"[\w']+")
_MINUTE = timedelta(minutes=1)
_STEP = {"one hour": timedelta(hours=1), "12 hours": timedelta(hours=12), "one day": timedelta(1)}

Params = dict


def _words(text: str) -> list[str]:
    return [w.casefold() for w in _WORD.findall(text.translate({0x2018: "'", 0x2019: "'"}))]


def _said(quoted: str) -> str:
    return " ".join(re.findall(r'"([^"]*)"', quoted))


class NearMiss:
    """One near miss: its record, the claim's part it stands on, and what is wrong with it."""

    def __init__(
        self, c: sqlite3.Connection, params: Params, searched: str, detail: str, cited: list[str]
    ) -> None:
        self.c, self.params, self.searched, self.detail = c, params, searched, detail
        self.id = cited[0] if len(cited) == 1 else ""
        self.bad: list[str] = []
        self.changes: list[tuple[str, str]] = []  # (the record's words, the claim's)
        self.window = params.get("window")

    # ---- stored values

    def one(self, sql: str, rid: str) -> object:
        row = self.c.execute(sql, (rid,)).fetchone()
        return row[0] if row else None

    def field(self, column: str, rid: str) -> object:
        table = "calls" if rid.startswith("call:") else "messages"
        return self.one(f"SELECT {column} FROM {table} WHERE id = ?", rid)  # noqa: S608

    def when(self, rid: str) -> datetime | None:
        ts = Usable(self.c).of(rid)
        t = datetime.fromisoformat(str(ts)) if ts else None
        return t if t is None or t.tzinfo else t.replace(tzinfo=UTC)

    def app(self) -> str:
        if self.id.startswith("call:"):
            return str(self.field("app", self.id))
        sql = "SELECT t.app FROM messages m JOIN threads t ON t.id = m.thread_id WHERE m.id = ?"
        return str(self.one(sql, self.id))

    def stated(self) -> datetime | None:
        """The minute the claim states, in the zone it is read in."""
        w = self.window
        clock = re.findall(r"\b(\d{1,2}):(\d\d)\s*([ap])\.?m\b", w["raw"], re.I) if w else []
        if w is None or len(clock) != 1:
            return None
        start, end = (datetime.fromisoformat(w[k]) for k in ("start_utc", "end_utc"))
        middle = (start + (end - start) / 2).astimezone(ZoneInfo(w["tz"]))
        h, m, half = clock[0]
        hour = int(h) % 12 + (12 if half.lower() == "p" else 0)
        return middle.replace(hour=hour, minute=int(m), second=0, microsecond=0)

    def inside(self, rid: str) -> bool:
        w, t = self.window, self.when(rid)
        if w is None or t is None:
            return False
        a, b = (datetime.fromisoformat(w[k]) for k in ("start_utc", "end_utc"))
        return a <= t <= b

    def in_minute(self, rid: str) -> bool:
        at, t = self.stated(), self.when(rid)
        return at is not None and t is not None and at <= t < at + _MINUTE

    def bodies(self) -> list[tuple[str, str]]:
        """Every message on the sources searched, with its words."""
        m = re.match(r"Messages in ([\w.-]+(?:, [\w.-]+)*) for ", self.searched)
        on = m[1].split(", ") if m else []
        marks = ", ".join("?" * len(on))
        sql = f"SELECT id, body FROM messages WHERE source_id IN ({marks}) AND body != ''"  # noqa: S608
        return self.c.execute(sql, on).fetchall()

    # ---- the sentences

    def expect(self, ok: object, what: str) -> None:
        if not ok:
            self.bad.append(what)

    def names(self, m: re.Match[str]) -> None:
        got = re.findall(ID, m[0])
        self.expect(got[:1] == [self.id] and self.id, f"names {got[:1]}, cites {self.id!r}")

    def none_has(self, _: re.Match[str]) -> None:
        want = _words(self.params.get("quoted_text") or "")
        same = [i for i, body in self.bodies() if _words(body) == want]
        self.expect(want and not same, f"{len(same)} have them: {', '.join(same[:3])}")

    def exact(self, m: re.Match[str]) -> None:
        self.names(m)
        want = _words(self.params.get("quoted_text") or "")
        body = _words(str(self.field("body", self.id) or ""))
        self.expect(want and body == want, "its words are not the claim's")
        at = self.when(self.id)
        for i, other in self.bodies():
            if i != self.id and _words(other) == want:
                t = self.when(i)
                near = at is not None and t is not None and abs(t - at) <= _MINUTE
                self.expect(near, f"{i} has them too")

    def change(self, m: re.Match[str]) -> None:
        d = m.groupdict()
        record, claim = _said(d.get("record") or ""), _said(d.get("claim") or "")
        self.changes.append((record, claim))
        body = str(self.field("body", self.id) or "")
        for part in re.findall(r'"([^"]*)"', d.get("record") or ""):
            self.expect(part in body, f"the message does not say {part!r}")
        for part in re.findall(r'"([^"]*)"', d.get("claim") or ""):
            quoted = self.params.get("quoted_text") or ""
            self.expect(part in quoted, f"the claim does not say {part!r}")

    def differ(self) -> None:
        """With those words changed, the claim's quote is a run of the message."""
        if not self.changes:
            return
        want = Counter(_words(self.params.get("quoted_text") or ""))
        for record, claim in self.changes:
            want.subtract(_words(claim))
            want.update(_words(record))
        n, body = want.total(), _words(str(self.field("body", self.id) or ""))
        runs = (Counter(body[k : k + n]) for k in range(len(body) - n + 1))
        low = min(want.values(), default=0) < 0
        self.expect(not low and +want in runs, "the two differ in other words too")

    def on_app(self, m: re.Match[str]) -> None:
        self.expect(self.app() == m["app"], f"it is on {self.app()}")
        kept = self.kept("message_services", "message_id", "service")
        self.expect(kept == (m["service"] or "").lower(), f"stored as {kept or 'none'}")
        self.claim_says(m["says"])

    def nameless(self, m: re.Match[str]) -> None:
        self.expect(self.app().strip().lower() in ("", "unknown"), f"it is on {self.app()}")
        self.claim_says(m["says"])

    def claim_says(self, apps: str) -> None:
        says = {x.casefold() for x in self.params.get("channels") or ()} - {"call"}
        self.expect(says == {*apps.casefold().split(", ")}, f"the claim says {sorted(says)}")

    def kept(self, table: str, key: str, value: str) -> str:
        """A message's service or a call's kind, when the case stores one."""
        if not self.one("SELECT 1 FROM sqlite_master WHERE name = ?", table):
            return ""
        return str(self.one(f"SELECT {value} FROM {table} WHERE {key} = ?", self.id) or "")  # noqa: S608

    def step(self, m: re.Match[str]) -> None:
        self.names(m)
        at, t = self.stated(), self.when(self.id)
        if at is None or t is None:
            self.bad.append("no minute to compare")
            return
        far = _STEP.get(m["step"])
        if far is None:
            h = re.match(r"(\d+) hours(?: (\d+) minutes)?, the zone's offset", m["step"])
            far = timedelta(hours=int(h[1]), minutes=int(h[2] or 0)) if h else timedelta(0)
            self.expect(abs(at.utcoffset() or timedelta(0)) == far, "not the zone's offset")
        want = at - far if m["way"] == "earlier" else at + far
        self.expect(want - _MINUTE <= t < want + 2 * _MINUTE, f"it began at {t}, not {want}")

    def logged(self, m: re.Match[str]) -> None:
        way = self.field("direction", self.id)
        self.expect(way == m["way"], f"stored as {way}")
        self.from_file(m["file"])
        self.of_kind(m["kind"])

    def of_kind(self, said: str | None) -> None:
        kind = self.kept("call_kinds", "call_id", "kind")
        self.expect(kind == (said or ""), f"its kind is stored as {kind or 'none'}")

    def from_file(self, said: str) -> None:
        source = self.field("source_id", self.id)
        self.expect(source == said, f"it is in {source}")

    def unlogged(self, m: re.Match[str]) -> None:
        self.of_kind(m["kind"])
        way = self.field("direction", self.id)
        self.expect(way not in ("incoming", "outgoing", "missed"), f"stored as {way}")

    def began(self, m: re.Match[str]) -> None:
        self.names(m)
        self.lasting(m)
        if m["apps"]:
            self.claim_says(m["apps"])
        self.expect(self.in_minute(self.id), "it did not begin in that minute")

    def lasting(self, m: re.Match[str]) -> None:
        """The length the claim gives, and what each call listed says of its own."""
        want = self.params.get("duration_s")
        if "low" in m.groupdict():
            said = [int(m["low"]), int(m["high"])] if m["low"] else None
            self.expect(said == (list(want) if want else None), f"the claim says {want}")
        for i, blank in re.findall(rf"({ID}){_WHEN}( \(no recorded length\))?", m[0]):
            s = self.field("duration_s", i)
            self.expect(bool(blank) == (bool(want) and s is None), f"{i} stores {s} s")
            fits = s is None or not want or want[0] <= int(str(s)) <= want[1]
            self.expect(fits, f"{i} lasted {s} s")

    def by_owner(self, rid: str) -> bool | None:
        """Whether the phone's own side placed a call; None: the record does not say who did."""
        sql = "SELECT a.device_id IS NOT NULL FROM calls c JOIN accounts a"
        own = self.one(f"{sql} ON a.id = c.from_account_id WHERE c.id = ?", rid)
        if own is None:
            way = self.field("direction", rid)
            return {"outgoing": True, "incoming": False, "missed": False}.get(str(way))
        return bool(own)

    def other_side(self, _: re.Match[str]) -> None:
        by = self.params.get("sent_by") or self.params.get("called_by") or [""]
        mine = "SELECT device_id IS NOT NULL FROM accounts WHERE id = ?"
        # a person is a phone's user by an examiner's statement, and else by nobody's word here
        user = "SELECT COUNT(*) FROM stipulations WHERE person_id = ? AND status != 'rejected'"
        claimed = self.one(mine, by[0]) if by[0].startswith("acct:") else self.one(user, by[0])
        placed = self.by_owner(self.id)
        self.expect(placed is not None and placed != bool(claimed), "the claim's caller placed it")

    def twice(self, m: re.Match[str]) -> None:
        mine = self.when(self.id)
        for i in re.findall(ID, m["ids"]):
            t = self.when(i)
            together = t and mine and f"{t:%F %H:%M}" == f"{mine:%F %H:%M}"
            self.expect(together, f"{i} began in another minute")
            self.expect(self.by_owner(i) == self.by_owner(self.id), f"{i} was placed another way")
            if self.id.startswith("call:"):
                long = {self.field("duration_s", x) for x in (i, self.id)} - {None}
                self.expect(len(long) < 2, f"{i} is of another length")

    def others(self, m: re.Match[str]) -> None:
        self.lasting(m)
        ids = re.findall(ID, m["ids"])
        self.expect(len({*ids} - {self.id}) == int(m["n"]), f"says {m['n']}, lists {len(ids)}")
        for i in ids:
            self.expect(self.inside(i), f"{i} is not in the claim's time range")

    def as_claimed(self, m: re.Match[str]) -> None:
        self.others(m)
        for i in re.findall(ID, m["ids"]):
            turned = {self.by_owner(i), self.by_owner(self.id)} == {True, False}
            self.expect(turned, f"{i} was placed as the call it names")

    def zone(self, m: re.Match[str]) -> None:
        phones = self.params.get("device_ids") or []
        rows = self.c.execute("SELECT id, timezone FROM devices").fetchall()
        for d, kept in rows:
            if not phones or d in phones:
                parts = m["zone"].split("/")
                held = str(kept or "").replace(" ", "")
                ok = held and all(x.replace(" ", "") in held for x in parts)
                self.expect(ok, f"{d} records {kept}")
        t, raw = self.when(self.id), self.field("ts_raw", self.id) or "not kept"
        self.expect(m["raw"] == raw, f"stored as {raw}")
        self.expect(t is not None and f"{t:%Y-%m-%d %H:%M:%S}" == m["utc"], f"stored as {t}")

    def no_sender(self, m: re.Match[str]) -> None:
        self.expect(not self.field("sender_account_id", self.id), "it stores one")
        way = {"outgoing": "sent", "incoming": "received"}.get(
            str(self.field("direction", self.id))
        )
        said = m.groupdict().get("way")
        self.expect(way == said, f"recorded as {way or 'neither'}")
        if said:
            self.from_file(m["file"])

    def sender(self, m: re.Match[str]) -> None:
        sql = "SELECT a.app || ' ' || a.identifier FROM messages m JOIN accounts a"
        by = self.one(f"{sql} ON a.id = m.sender_account_id WHERE m.id = ?", self.id)
        self.expect(str(by).casefold() == m["who"].casefold(), f"its sender is {by}")

    def a_sender(self, _: re.Match[str]) -> None:
        self.expect(self.field("sender_account_id", self.id), "no sender is stored")

    def outside(self, _: re.Match[str]) -> None:
        self.expect(self.window and not self.inside(self.id), "it is in the claim's time range")

    def nothing(self, _: re.Match[str]) -> None:
        """Said about links nobody has confirmed: check_statements.py knows the confirmed ones."""

    def run(self) -> list[str]:
        """Every sentence in turn, each in a form that is known and true."""
        rest = self.detail
        while rest:
            for form, test in FORMS:
                if m := re.match(rf"{form}\.(?: |$)", rest):
                    test(self, m)
                    rest = rest[m.end() :]
                    break
            else:
                self.bad.append(f"a sentence no check reads: {rest[:120]!r}")
                break
        self.differ()
        return self.bad


_ON = r"It is on (?P<app>[^,]+?)(?:, stored as (?P<service>[A-Z]+))?"
_SAYS = r"and the claim says (?P<says>[^\n]+?)"
_CALLS = rf"(?P<ids>{_AT}{_BLANK}(?:, {_AT}{_BLANK})*)"
_RANGE = r"calls? in the claim's time range"
_FILE = r"(?P<file>[\w.-]+)"
FORMS: tuple[tuple[str, Callable[[NearMiss, re.Match[str]], None]], ...] = (
    ("None has these words", NearMiss.none_has),
    (rf"One message is close: {_AT}", NearMiss.names),
    (rf"One message has these exact words: {_AT}", NearMiss.exact),
    (rf"It says (?P<record>{_Q}) where the claim says (?P<claim>{_Q})", NearMiss.change),
    (rf"It also says (?P<record>{_Q}), which the claim does not", NearMiss.change),
    (rf"It does not say (?P<claim>{_Q}), which the claim does", NearMiss.change),
    (rf"The record does not name its app, {_SAYS}", NearMiss.nameless),
    (rf"{_ON}, {_SAYS}", NearMiss.on_app),
    (
        rf"{_ON}, which does not settle whether it was sent as the claim says \((?P<says>[^)]+)\)",
        NearMiss.on_app,
    ),
    ("Its time is outside the claim's time range", NearMiss.outside),
    ("Who sent it is not recorded", NearMiss.no_sender),
    (rf"{_FILE} recorded it as (?P<way>sent|received), and names no sender", NearMiss.no_sender),
    (r"It was sent by (?P<who>[^\n]+?)", NearMiss.sender),
    (r"No confirmed link ties its sender to [^\n]+?", NearMiss.a_sender),
    (r"No confirmed link ties anyone on it to [^\n]+?", NearMiss.nothing),
    (r"It does not record [^\n]+? on it", NearMiss.nothing),
    ("None is in the window", NearMiss.outside),
    (
        rf"One call is close: {_AT}, (?P<step>one hour|12 hours|one day"
        r"|\d+ hours(?: \d+ minutes)?, the zone's offset from UTC) (?P<way>earlier|later)",
        NearMiss.step,
    ),
    (
        rf"{_FILE} logged it as (?P<way>outgoing|incoming|missed)(?: \((?P<kind>[a-z]+)\))?",
        NearMiss.logged,
    ),
    (
        r"The log(?: has it as (?P<kind>[a-z]+), and)? does not say who placed it",
        NearMiss.unlogged,
    ),
    ("It was placed by the other side", NearMiss.other_side),
    (
        r"One call(?: lasting (?P<low>\d+) to (?P<high>\d+) s)?(?: on (?P<apps>[^\n]+?))? began in"
        rf" the minute the claim states: {_AT}{_BLANK}",
        NearMiss.began,
    ),
    (
        rf"(?P<ids>{_AT}(?:, {_AT})*) began in the same minute and was placed the same way, so it"
        " may be this call stored twice",
        NearMiss.twice,
    ),
    (
        rf"(?P<n>\d+) other (?:such )?{_RANGE} (?:was|were) placed as the claim says, so the claim"
        rf" may mean (?:that one|one of those): {_CALLS}",
        NearMiss.as_claimed,
    ),
    (
        r"The caller check says why it does not rule out (?P<n>\d+) other"
        rf" {_RANGE}: {_CALLS}",
        NearMiss.others,
    ),
    (
        r"Time zone used: (?P<zone>[\w/+-]+), recorded in the extraction\. Time as stored:"
        r" (?P<raw>.+?) \((?P<utc>\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) UTC\)",
        NearMiss.zone,
    ),
)


def weekday(params: Params, detail: str) -> list[str]:
    """A calendar line about the date the claim writes."""
    raw = (params.get("window") or {}).get("raw", "")
    if (true := weekday_said(raw)) is not None:
        return [] if detail == f"The claim says {raw}. {true}." else [f"the calendar: {true}"]
    ok = (
        "The weekday fits the date. This says nothing about the records.",
        "These words are not a weekday and a full date, so nothing was worked out.",
    )
    return [] if detail in ok else ["the claim writes no wrong weekday"]

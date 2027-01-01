"""Count again what each page says there are so many of.

The tracer proves that quoted words, times and places are the source's; check_statements.py
proves a check's own sentence. This reads the counts the pages state in Mabillon's words ("Found
in 4 messages", "The phones hold 3 records within 5 min of it", "holds 101 records in this
stretch") and counts the stored rows each one stands for. A count in a form it cannot read is a
finding, never a pass.

Read-only, and imports nothing from Mabillon, like the tracer.
"""

from __future__ import annotations

import html
import re
import sqlite3
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from eval.fidelity.exact_words import holds as as_written
from eval.fidelity.exact_words import holds_whole
from eval.fidelity.last_audit import only_the_last
from eval.fidelity.levelled import number_in_front
from eval.fidelity.near_misses import BAR, texts_in
from eval.fidelity.other_numbers import with_another
from eval.fidelity.printed_beside import cores, several, words
from eval.fidelity.signs import holds, holds_cut, same_signs
from eval.fidelity.two_messages import TwoMessages, pairs
from eval.fidelity.usable import Usable
from eval.fidelity.word_numbers import ending

HOUR = timedelta(hours=1)
COPY = timedelta(minutes=2)  # "at most 2 minutes apart, so read as copies of one message"
OTHERWISE = ("different punctuation", "other symbols or numbers")  # how else a quote is held
AT_LEAST = 8  # "the series' pace would put at least 8 records in it"
_TAG = re.compile(r"<[^>]+>")
_Q = r"<span class=\"q\">([^<]*)</span>"
_MONO = r"<span class='mono'>([^<]*)</span>"


@lru_cache(maxsize=4096)
def endings(body: str, n: int) -> frozenset[int]:
    """Where, in the run of one of a message's texts, the letters after an apostrophe start."""
    text = texts_in(body)[n]
    before = (words(text[:k]) for k in range(1, len(text)) if ending(text, k))
    return frozenset(sum(len(w) + 1 for w in x) for x in before)


def plain(fragment: str) -> str:
    return " ".join(html.unescape(_TAG.sub(" ", fragment)).split())


def number(s: str | None) -> int:
    return int(s.replace(",", "")) if s else 0


@dataclass(frozen=True)
class Quoted:
    """The messages holding a quote: as written; with other punctuation between its words; with
    another symbol or number; and, of what follows a colon or dash in it, with another number."""

    whole: set[str]
    loose: set[str]
    near: set[str]
    late: set[str]
    part: bool  # only what follows a colon or dash was found, or found with another number

    @property
    def every(self) -> set[str]:
        return self.whole | self.loose | self.near | self.late


def when(value: str | None) -> datetime | None:
    if not value:
        return None
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def without_exhibits(page: str) -> str:
    """A page without what it says of the exhibits pasted into the case: each exhibit's own box,
    its card and lines in the Selection audit, and its lines in the draft request. Every count
    there is worked out from the rows by read_exhibits.py and read_selection.py, a whole line at a
    time; the counts read here are of what the document quotes."""
    head, *boxes = re.split(r"(?=<div class='exhibit' id=')", page)
    if boxes:  # they stand together, up to the section after them
        page = head + "".join(boxes[-1].partition("<h2")[1:])
    page = re.sub(r"<section class='sel-unit' id='sel-exh:.*?</section>", "", page, flags=re.S)
    page = re.sub(r"<li><a href='#sel-exh:.*?</li>", "", page, flags=re.S)
    inside = r"(?:(?!</li>).)*"
    page = re.sub(rf"<li>{inside}quoted messages? placed[;.]{inside}</li>", "", page)
    page = re.sub(r"^  - .*: \d+ of \d+ quoted messages? not located$", "", page, flags=re.M)
    note = (
        r"^\[Before sending: (?:this draft does not say|\d+ quoted messages? (?:is|are) not"
        r"|\d+ parts? of (?:an exhibit is|the exhibits are) not) .*\]$"
    )
    return re.sub(note, "", page, flags=re.M)


def without_search(page: str) -> str:
    """A claim's page without the card on what the AI found for the claim. read_search.py holds
    every line there to the stored answer, and works out its counts anew; a reason in it is the
    model's own sentence, which may speak of calls as a check does."""
    return re.sub(r"<section class='agent' id='claim-search'>.*?</section>", "", page, flags=re.S)


def _body(bubble: str) -> str:
    """A bubble's words, its quoted parts still marked."""
    m = re.search(r"<div class='body'>(.*?)</div>", bubble, re.S)
    return re.sub(r"</?span[^>]*>", "", m[1]) if m else ""


def _natural(locator: str) -> tuple[object, ...]:
    return tuple((0, int(x)) if x.isdigit() else (1, x) for x in re.split(r"(\d+)", locator) if x)


def lengths(seconds: float) -> set[str]:
    """How a length of time may be printed: whole units, the last one cut or rounded."""
    out = set()
    for s in {int(abs(seconds)), round(abs(seconds))}:
        out |= {f"{s} s"} if s < 60 else set()
        for m in {s // 60, round(s / 60)}:
            out |= {f"{m} min"} if m < 60 else set()
            h, r = divmod(m, 60)
            out |= {f"{h} h {r} min" if r else f"{h} h"} if h else set()
        for h in {s // 3600, round(s / 3600)}:
            d, r = divmod(h, 24)
            day = f"{d} day{'' if d == 1 else 's'}"
            out |= {f"{day} {r} h" if r else day} if d else set()
    return out


@dataclass(frozen=True)
class Rec:
    id: str
    source: str
    app: str
    thread: str | None
    place: str
    at: datetime | None
    text: str  # a message's words
    sender: str
    parties: tuple[str, ...]  # a call's two sides, digits only
    call: bool = False


@dataclass(frozen=True)
class Stretch:
    source: str
    scope: str
    app: str | None
    thread: str | None
    start: datetime
    end: datetime
    ends: tuple[str, str]
    per_day: float
    expected: float


class Counts:
    """One case's stored rows, and the counts its pages state."""

    def __init__(self, case_db: Path, zones: dict[str, str] | None = None) -> None:
        self.c = c = sqlite3.connect(f"file:{case_db}?mode=ro", uri=True)
        only_the_last(c)
        self.recs: dict[str, Rec] = {}
        usable = Usable(c)
        for r in c.execute(
            "SELECT m.id, m.source_id, t.app, m.thread_id, m.locator, m.ts_utc, m.body,"
            " COALESCE(m.sender_account_id, m.sender_raw, '')"
            " FROM messages m JOIN threads t ON t.id = m.thread_id"
        ):
            self.recs[r[0]] = Rec(*r[:5], when(usable(r[1], r[5])), r[6] or "", r[7], ())
        for r in c.execute(
            "SELECT c.id, c.source_id, c.app, c.locator, c.ts_utc, a.identifier, b.identifier"
            " FROM calls c LEFT JOIN accounts a ON a.id = c.from_account_id"
            " LEFT JOIN accounts b ON b.id = c.to_account_id"
        ):
            sides = tuple(re.sub(r"\D", "", x) for x in r[5:7] if x)
            self.recs[r[0]] = Rec(
                r[0], r[1], r[2], None, r[3], when(usable(r[1], r[4])), "", "", sides, True
            )
        # the accounts on each record's two sides: who sent or called, and who received
        self.sides: dict[str, tuple[set[str], set[str]]] = defaultdict(lambda: (set(), set()))
        for i, x in c.execute("SELECT id, sender_account_id FROM messages"):
            self.sides[i][0].update([x] if x else [])
        for i, x in c.execute("SELECT message_id, account_id FROM message_recipients"):
            self.sides[i][1].update([x] if x else [])
        for i, x, y in c.execute("SELECT id, from_account_id, to_account_id FROM calls"):
            self.sides[i][0].update([x] if x else [])
            self.sides[i][1].update([y] if y else [])
        self.two_messages = TwoMessages(c)
        self.at_place = {(r.source, r.place): r for r in self.recs.values()}
        self.messages = [r for r in self.recs.values() if not r.call]
        # each message's words, one after the other, for each text its record writes
        self.runs = {
            r.id: [f" {' '.join(words(x))} " for x in texts_in(r.text)] for r in self.messages
        }
        self.flat = {r.id: " ".join(r.text.split()) for r in self.messages}
        threads: dict[str, list[Rec]] = defaultdict(list)
        for r in self.messages:
            threads[str(r.thread)].append(r)
        last = datetime.max.replace(tzinfo=UTC)
        self.threads = {
            t: sorted(rs, key=lambda r: (r.at is None, r.at or last, _natural(r.place), r.id))
            for t, rs in threads.items()
        }
        self.timed = sorted((r for r in self.recs.values() if r.at), key=lambda r: (r.at, r.id))
        self._at = [r.at for r in self.timed]
        self.file = {
            s: f for s, f in c.execute("SELECT id, file_name FROM sources WHERE kind != 'govdoc'")
        }
        self.zone = {s: ZoneInfo(z) for s, z in (zones or {}).items()}
        self.bad: list[tuple[str, str, str]] = []  # page, shown, detail
        self.read: Counter[str] = Counter()
        self._stretches: dict[int, list[Stretch]] = {}

    def close(self) -> None:
        self.c.close()

    # ---- one count

    def same(self, page: str, kind: str, shown: object, true: object, line: str) -> None:
        self.read[kind] += 1
        if shown != true:
            self.bad.append((page, line[:160], f"{kind}: says {shown}, the rows give {true}"))

    def unread(self, page: str, line: str, why: str) -> None:
        self.bad.append((page, line[:160], why))

    # ---- records

    def between(self, a: datetime | None, b: datetime | None, closed: bool = True) -> list[Rec]:
        lo = 0 if a is None else (bisect_left if closed else bisect_right)(self._at, a)
        hi = len(self._at) if b is None else (bisect_right if closed else bisect_left)(self._at, b)
        return self.timed[lo:hi]

    def holding(self, quote: str, cut: bool = False) -> set[str]:
        """Messages holding a quote's words in a run (pieces around an ellipsis, in order), none
        cut at an apostrophe unless `cut`: "so I can" is not in "so I can't"."""
        pieces = [
            f" {' '.join(w)} "
            for x in re.split(r"\.{3,}|…|(?:\. ){2,}\.", quote)
            if (w := words(x))
        ]
        out = set()
        for i, runs in self.runs.items() if pieces else ():
            for n, run in enumerate(runs):
                pos = 0
                for p in pieces:
                    k = run.find(p, pos)
                    while (
                        k >= 0 and not cut and {k, k + len(p) - 1} & endings(self.recs[i].text, n)
                    ):
                        k = run.find(p, k + 1)
                    if k < 0:
                        break
                    pos = k + len(p) - 1
                else:
                    out.add(i)
        return out

    def numbered(self, said: str, front: int) -> set[str]:
        """The messages holding these words but for a number (other_numbers.py)."""
        return {i for i in self.runs if with_another(self.recs[i].text, said, front)}

    def quoted(self, quote: str) -> Quoted:
        """The messages holding a quote, by how they hold it. What follows a colon or dash of it is
        looked for where the whole is not found, unless a message holds the whole, or a longer part
        of it, but for a number."""
        found: set[str] = set()
        cut: dict[str, int] = {}  # held but for a number, and how long the part held so is
        whole, *tails = cores(quote)
        said = whole
        looked: list[str] = []
        for x in (whole, *(t for t in tails if several(t))):
            for y in looked:
                for i in self.numbered(y, len(y) - len(x)):
                    cut.setdefault(i, len(y))
            if any(words(whole[len(whole) - n : len(whole) - len(x)]) for n in cut.values()):
                continue
            said = x
            looked.append(x)
            there = self.holding(said, cut=True)
            front = number_in_front(quote, len(quote) - len(said))
            found = {i for i in there if holds(self.recs[i].text, said, front)}
            short = {i for i in there - found if holds_cut(self.recs[i].text, said, front)}
            cut = dict.fromkeys(short, len(said)) | cut
            if found:
                break
        other = self.holding(quote) - found
        near = {i for i in other if not same_signs(self.recs[i].text, quote)}
        near |= {i for i, n in cut.items() if n == len(whole)} - found - other
        late = {*cut} - found - other - near
        above = words(quote[: len(quote) - len(said)])
        return Quoted(found, other - near, near, late, bool(above if found else late))

    def just(self, quote: str) -> set[str]:
        """Messages whose whole text is a quote's words, or, for a mark, just that mark."""
        if words(quote):
            key = f" {' '.join(words(quote))} "
            return {i for i, runs in self.runs.items() if key in runs}
        key = "".join(quote.split())
        return {i for i, x in self.flat.items() if key and "".join(x.split()) == key}

    def exchange(self, rec: Rec) -> tuple[list[Rec], int, int]:
        """A message's conversation, and the first and last place of the run it stands in with
        no pause longer than an hour."""
        th = self.threads[str(rec.thread)]
        a = b = th.index(rec)

        def near(x: Rec, y: Rec) -> bool:
            return x.at is not None and y.at is not None and y.at - x.at <= HOUR

        while a and near(th[a - 1], th[a]):
            a -= 1
        while b + 1 < len(th) and near(th[b], th[b + 1]):
            b += 1
        return th, a, b

    # ---- the Selection audit

    def looked_up(self, page: str, text: str) -> tuple[set[str], set[str]]:
        """Every quote the page lists, with where it says code found it: the messages the
        document quotes, and those that may be quoted."""
        sure: set[str] = set()
        maybe: set[str] = set()
        tally: Counter[str] = Counter()
        units = re.split(r"<section class='sel-unit'", text)
        self._labels = {
            label
            for part in units[1:]
            if "class='piece'" in part and (label := re.search(r"<h3>([^<]*?) ?<", part)[1])  # type: ignore[index]
        } | {*re.findall(rf"<tr><td>([^<]*)</td><td>{_Q}</td><td>[^<]*</td></tr>", text)}
        self._labels = {x if isinstance(x, str) else x[0] for x in self._labels}
        above = len(re.findall(rf"<span class='piece'>{_Q}</span>", text))
        listed = [
            (html.unescape(m[1]), plain(m[2]))
            for m in re.finditer(rf"<span class='piece'>{_Q}</span>(.*?)</li>", text, re.S)
        ] + [
            (html.unescape(m[1]), plain(m[2]))
            for m in re.finditer(rf"<tr><td>[^<]*</td><td>{_Q}</td><td>([^<]*)</td></tr>", text)
        ]
        for k, (quote, note) in enumerate(listed):
            line = f"“{quote}” {note}"
            if note.startswith("Not looked up"):
                got = self.just(quote)
                m = re.search(r"([\d,]+) messages? (?:is|are) just", note)
                self.same(
                    page, "messages that are just the quote", number(m and m[1]), len(got), line
                )
                maybe |= got
                tally["skipped"] += 1
                tally["above"] += k < above
                continue
            m = re.search(r"Found in ([\d,]+) messages?|were found, in ([\d,]+) messages?", note)
            late = re.search(r"dash, with other symbols or numbers, are in ([\d,]+) mess", note)
            none = late or note.startswith(("Not found in the messages", "Not found as printed"))
            if m is None and not none:
                self.unread(page, line, "a quote's note in a form no check reads")
                continue
            held = self.quoted(quote)
            whole, loose, near = held.whole, held.loose, held.near
            n = number(m and (m[1] or m[2]))
            self.same(page, "messages holding a quote", n, len(whole), line)
            says, part = bool(late or m and m[2]), held.part
            self.same(page, "a quote found only after a colon or dash", says, part, line)
            n, alone = number(late and late[1]), 0 if whole else len(held.late)
            self.same(page, "messages with another number", n, alone, line)
            near = near | held.late if whole else near
            for how, ids in zip(OTHERWISE, (loose, near), strict=True):
                there = re.search(rf"{how} (?:are )?in ([\d,]+) (?:more )?messages?", note)
                self.same(page, f"messages with {how}", number(there and there[1]), len(ids), line)
            got = held.every
            if apart := re.search(r"on ([\d,]+) sources and at most ([\d,]+) minutes", note):
                says = (number(apart[1]), number(apart[2]))
                on = {self.recs[i].source for i in got}
                self.same(page, "copies on phones", says, (len(on), COPY.seconds // 60), line)
            if note.startswith("Found in 1 message.") or "with the same text" in note:
                sure |= got
                tally["placed"] += 1
            else:
                maybe |= got
                tally["unplaced" if whole or loose else "missing"] += 1
                tally["above"] += k < above
        self._tally = tally
        return sure, maybe - sure

    def selection(self, page: str, text: str) -> None:
        if "sel-passage" not in text:
            return
        sure, maybe = self.looked_up(page, text)
        heads = {
            "sets": r"puts ([\d,]+) sets? of words",
            "paragraphs": r"in quotation marks, in ([\d,]+) paragraphs?",
            "placed": r"([\d,]+) (?:is|are) placed on a message",
            "missing": r"[;,] ([\d,]+) not found(?: but|[,.])",
            "unplaced": r"([\d,]+) found but not placed",
            "skipped": r"([\d,]+) not looked up \(",
            "above": r"([\d,]+) more quotes? not placed (?:is|are) listed above",
        }
        flat = plain(text)
        self._tally["sets"] = sum(n for k, n in self._tally.items() if k != "above")
        self._tally["paragraphs"] = len(self._labels)
        for k, rx in heads.items():
            if found := re.findall(rx, flat):
                self.same(page, f"quotes {k}", sum(map(number, found)), self._tally[k], rx)
        units: list[tuple[str, list[dict[str, object]], str]] = []
        for part in re.split(r"(?=<section class='sel-unit')", text)[1:]:
            part = part.split("</section>", 1)[0]
            label = re.search(r"<h3>([^<]*?) ?<", part)
            passages = [
                got
                for x in re.split(r"(?=<article class='sel-passage')", part)[1:]
                if (got := self.passage(page, x, sure, maybe)) is not None
            ]
            badge = re.search(r"<span class='sel-n[^>]*>([\d,]+) not quoted", part)
            t = self.totals(passages)
            self.same(page, "messages not quoted", number(badge and badge[1]), t["left"], part[:80])
            if at := re.match(r"<section class='sel-unit' id='([^']+)'", part):
                here = (
                    rf"<a href='#{re.escape(at[1])}'>(?:(?!</a>).)*</a><span class='muted'>([^<]*)<"
                )
                for said in re.findall(here, text, re.S):
                    n = re.search(r"([\d,]+) not quoted", said)
                    self.same(page, "messages not quoted", number(n and n[1]), t["left"], said)
            units.append((html.unescape(label[1]) if label else "", passages, part))
        t = self.totals([p for _, ps, _ in units for p in ps])
        for m in re.finditer(
            r"In the ([\d,]+) exchanges? those quotes come from, ([\d,]+) messages? (?:is|are) not"
            r" quoted anywhere in (?:the|that) document(?:, ([\d,]+) of them between)?",
            flat,
        ):
            says = tuple(map(number, m.groups()))
            self.same(page, "messages not quoted", says, (t["runs"], t["left"], t["between"]), m[0])

    def totals(self, passages: list[dict[str, object]]) -> dict[str, int]:
        """Counts over passages, one message seen on two phones counted once."""
        ids = {i for p in passages for i in p["run"]}  # type: ignore[attr-defined]
        by_text: dict[str, list[Rec]] = defaultdict(list)
        for i in sorted(ids):  # either text of a record that writes two
            for x in {" ".join(t.split()) for t in texts_in(self.recs[i].text)}:
                by_text[x].append(self.recs[i])
        head = {i: i for i in ids}
        holds = {i: {i} for i in ids}

        def root(i: str) -> str:
            while head[i] != i:
                i = head[i]
            return i

        last = datetime.max.replace(tzinfo=UTC)
        for group in by_text.values():
            group.sort(key=lambda r: (r.at or last, r.id))
            for k, x in enumerate(group):
                for y in group[k + 1 :]:
                    if not (x.at and y.at) or y.at - x.at > COPY:
                        break
                    a, b = root(x.id), root(y.id)
                    if x.source == y.source or self.two_messages(x.id, y.id):
                        continue
                    if a != b and not any(
                        self.recs[i].source == self.recs[j].source or self.two_messages(i, j)
                        for i in holds[a]
                        for j in holds[b]
                    ):
                        head[max(a, b)] = min(a, b)
                        holds[min(a, b)] |= holds.pop(max(a, b))

        def one(key: str) -> set[str]:
            return {root(i) for p in passages for i in p[key]}  # type: ignore[attr-defined]

        runs: list[set[str]] = []
        for p in passages:
            mine = {root(i) for i in p["run"]}  # type: ignore[attr-defined]
            runs = [r for r in runs if not r & mine] + [mine.union(*(r for r in runs if r & mine))]
        return {
            "picked": len(one("picked")),
            "left": len(one("left")),
            "between": len(one("between")),
            "runs": len(runs),
        }

    def passage(
        self, page: str, part: str, sure: set[str], maybe: set[str]
    ) -> dict[str, object] | None:
        """One exchange as the page shows it, counted again in the conversation it stands in."""
        head = part.split("<div class='sel-convo'>", 1)[0]
        line = plain(head.split("<ul class='sum'>")[-1])
        convo = part.split("<div class='sel-convo'>", 1)[-1].split("<div class='in foot'>", 1)[0]
        shown: list[tuple[str, Rec | None, str]] = []  # what stands in the conversation
        for x in re.split(r"(?=<div class='(?:bub|divider)[ '])", convo)[1:]:
            if x.startswith("<div class='divider'>"):
                shown.append(("divider", None, plain(x)))
                continue
            at = re.search(r"<span title='(\S+) ([^']+)'>", x) or re.search(
                r"</span><span>([\w.-]+) ([^<]+)</span></div></div>", x
            )
            rec = self.at_place.get((html.unescape(at[1]), html.unescape(at[2]))) if at else None
            if rec is None:
                self.unread(page, plain(x), "a message in a conversation not found in the case")
                return None
            shown.append((" pick" if re.match(r"<div class='bub[^']* pick", x) else "", rec, x))
        picks = [r for k, r, _ in shown if k == " pick" and r]
        if not picks:
            self.unread(page, line, "an exchange that shows no quoted message")
            return None
        th, a, b = self.exchange(picks[0])
        run = th[a : b + 1]
        spots = sorted(th.index(r) for r in picks)
        chosen = {r.id for r in picks}
        kind = {
            r.id: "picked"
            if r.id in chosen
            else "elsewhere"
            if r.id in sure
            else "maybe"
            if r.id in maybe
            else "left"
            for r in run
        }
        first, last = spots[0], spots[-1]

        def left(rs: Iterable[Rec]) -> list[str]:
            return [r.id for r in rs if kind[r.id] == "left"]

        out: dict[str, object] = {
            "run": [r.id for r in run],
            "picked": sorted(chosen),
            "left": left(run),
            "between": left(th[first + 1 : last]),
        }
        if any(not a <= i <= b for i in spots):
            self.unread(page, line, "its quoted messages are not in one exchange")
            return out

        def says(rx: str) -> int:
            m = re.search(rx, line)
            return number(m[1]) if m else 0

        if "no usable time in the source" not in line:
            m = re.search(
                r"(?:quotes|tagged) (?:(\d+) of the (\d+) messages|all (\d+) messages|(the only)"
                r" message) in this exchange",
                line,
            )
            if m is None:
                self.unread(page, line, "an exchange whose counts no check reads")
                return out
            pair = (1, 1) if m[4] else (number(m[1] or m[3]), number(m[2] or m[3]))
            self.same(page, "messages in an exchange", pair, (len(picks), len(run)), line)
        senders = {r.sender for r in picks if r.sender}
        others = sum(
            bool(r.sender) and r.sender not in senders for r in run if kind[r.id] == "left"
        )
        n_left = len(out["left"])  # type: ignore[arg-type]
        for what, shown_n, true in (
            ("not quoted, before", says(r"(\d+) just before"), len(left(th[a:first]))),
            ("not quoted, between", says(r"(\d+) between the quoted"), len(out["between"])),  # type: ignore[arg-type]
            ("not quoted, after", says(r"(\d+) just after"), len(left(th[last + 1 : b + 1]))),
            (
                "quoted elsewhere",
                says(r"(\d+) more messages? in this exchange (?:is|are) quoted"),
                sum(k == "elsewhere" for k in kind.values()),
            ),
            (
                "may be quoted",
                says(r"(\d+) more messages? in this exchange may be"),
                sum(k == "maybe" for k in kind.values()),
            ),
        ):
            self.same(page, what, shown_n, true, line)
        m = re.search(r"(\d+) of the (\d+) not quoted (?:is|are) from someone other", line)
        if m or not re.search(r"not quoted (?:is|are) from someone other", line):
            pair = (number(m[1]), number(m[2])) if m else (0, n_left)
        else:
            every = re.search(r"All (\d+) not quoted are from", line)
            pair = (number(every[1]), number(every[1])) if every else (1, 1)
        self.same(
            page, "not quoted, by another sender", pair, (others if senders else 0, n_left), line
        )
        picked = [re.split(rf"\n{BAR}\n", _body(x)) for k, _, x in shown if k == " pick"]
        cut = 0
        for held in picked:  # of a message of two texts, those the words were found in
            marked = [t for t in held if "<mark>" in t]
            rest = [re.split(r"<mark>.*?</mark>", t, flags=re.S) for t in marked]
            cut += bool(marked) and all(any(words(x) for x in parts) for parts in rest)
        two = says(
            r"(\d+) (?:tagged )?messages? (?:[^.]{1,60}? quotes? )?holds? two different texts"
        )
        self.same(page, "of two texts", two, sum(len(held) > 1 for held in picked), line)
        self.same(page, "quoted in part", says(r"quotes only part of (\d+) messages?"), cut, line)
        self.pauses(page, line, th, a, b)
        self.dividers(page, shown, th, a, b)
        self.nearby(page, part, picks, run)
        self.elsewhere(page, plain(head), picks, run)
        return out

    def elsewhere(self, page: str, line: str, picks: list[Rec], run: list[Rec]) -> None:
        """The same exchange on another phone: what each side holds that the other lacks."""
        m = re.search(
            r"also on (\S+?) ?,? but this exchange is not the same there: it (?:holds ([\d,]+)"
            r" messages? that the exchange there does not)?(?:,? and )?(?:lacks ([\d,]+) that it"
            r" holds)?",
            line,
        )
        if not m:
            if "not the same there" in line:
                self.unread(page, line, "an exchange on two phones no check reads")
            return
        there = next((s for s, f in self.file.items() if f == m[1].rstrip(" ,")), None)
        twin = next((r for p in picks for r in self.messages if self._twin(p, r, there)), None)
        if twin is None:
            self.unread(page, line, "no copy of the quoted message on the other phone")
            return
        th, a, b = self.exchange(twin)
        there_run = th[a : b + 1]
        n = pairs([[k for k, x in enumerate(there_run) if self._twin(r, x, there)] for r in run])
        says = (number(m[2]), number(m[3]))
        true = (len(run) - n, len(there_run) - n)
        self.same(page, "messages on one phone only", says, true, line)

    def _twin(self, a: Rec, b: Rec, there: str | None) -> bool:
        return bool(
            b.source == there
            and self.flat[a.id] == self.flat[b.id]
            and a.at
            and b.at
            and abs(a.at - b.at) <= COPY
            and not self.two_messages(a.id, b.id)
        )

    def pauses(self, page: str, line: str, th: list[Rec], a: int, b: int) -> None:
        """The pause on each side of an exchange, and the quiet stretches listed in it."""
        for side, i, j in (("before", a - 1, a), ("after", b, b + 1)):
            t0 = th[i].at if i >= 0 else None
            t1 = th[j].at if j < len(th) else None
            m = re.search(
                rf"In the pause {side} this exchange, the Gaps check lists (?:(\d+) quiet|a quiet)",
                line,
            )
            held = [
                s
                for s in self.stretches()
                if t0 and t1 and s.source == th[a].source and t0 <= s.start < s.end <= t1
                if s.scope == "phone"
                or (s.app == th[a].app if s.scope == "app" else s.thread == th[a].thread)
            ]
            n = (number(m[1]) if m[1] else 1) if m else 0
            self.same(page, "quiet stretches in a pause", n, len(held), line)
            said = line[m.start() :].split(" . ")[0] if m else ""
            x = re.search(r"quiet stretch(?:es\. The longest)?: no [^(]*\(([^)]*)\)", said)
            if m and x is None:
                self.unread(page, line, "a quiet stretch in a pause whose length no check reads")
            elif x:
                self.length(page, x[1], [max(s.end - s.start for s in held)] if held else [], line)
        for rx, i, j in (
            (r"previous message in this thread is (.+?) earlier", a - 1, a),
            (r"next message in this thread is (.+?) later", b, b + 1),
        ):
            if m := re.search(rx, line):
                gap = (
                    [y - x for x, y in [(th[i].at, th[j].at)] if 0 <= i and x and y]
                    if j < len(th)
                    else []
                )
                self.length(page, m[1], gap, line)

    def length(self, page: str, shown: str, true: list[timedelta], line: str) -> None:
        self.read["lengths of time"] += 1
        if not any(shown in lengths(t.total_seconds()) for t in true):
            self.bad.append((page, line[:160], f"length: says {shown}, the records give {true}"))

    def dividers(
        self, page: str, shown: list[tuple[str, Rec | None, str]], th: list[Rec], a: int, b: int
    ) -> None:
        """The lines between the messages shown: how many are not shown, and how long a pause."""
        for k, (kind, _, line) in enumerate(shown):
            if kind != "divider":
                continue
            prev = next((r for _, r, _ in reversed(shown[:k]) if r), None)
            nxt = next((r for _, r, _ in shown[k + 1 :] if r), None)
            i = th.index(prev) if prev in th else -1
            j = th.index(nxt) if nxt in th else len(th)
            m = re.match(
                r"([\d,]+) messages? (?:more of this exchange (before|after)|more in between),"
                r" not shown",
                line,
            )
            if m:
                lo = max(i + 1, a)
                hi = min(j, b + 1)
                self.same(page, "messages not shown", number(m[1]), hi - lo, line)
            elif m := re.match(r"(\d.*?) later\b", line):
                gap = [nxt.at - prev.at] if prev and nxt and prev.at and nxt.at else []
                self.length(page, m[1], gap, line)
            elif re.search(r"\d", line):
                self.unread(page, line, "a line between messages in a form no check reads")

    def nearby(self, page: str, part: str, picks: list[Rec], run: list[Rec]) -> None:
        m = re.search(
            r"Other conversations in this source within an hour of this exchange:"
            r" (?:([\d,]+) of )?([\d,]+) messages?</summary>(.*?)</details>",
            part,
            re.S,
        )
        t0, t1 = run[0].at, run[-1].at
        held = (
            [
                r
                for r in self.between(t0 - HOUR, t1 + HOUR)
                if not r.call and r.source == run[0].source and r.thread != run[0].thread
            ]
            if t0 and t1
            else []
        )
        line = plain(m[0])[:120] if m else "no other conversations"
        self.same(page, "messages in other conversations", number(m and m[2]), len(held), line)
        if m:
            rows = m[3].count("<tr") - m[3].count("<thead")
            self.same(page, "rows shown", number(m[1] or m[2]), rows, line)

    # ---- quiet stretches

    def stretches(self, hours: int = 72) -> list[Stretch]:
        """The quiet stretches the Gaps page should list, worked out from the stored times."""
        if hours in self._stretches:
            return self._stretches[hours]
        found: list[Stretch] = []
        for (source, scope, app, thread), rs in self.series().items():
            t = [r for r in rs if r.at]
            if len(t) < 2 or t[-1].at == t[0].at:
                continue
            pace = (len(t) - 1) / (t[-1].at - t[0].at).total_seconds()  # type: ignore[operator]
            for x, y in zip(t, t[1:], strict=False):
                s = (y.at - x.at).total_seconds()  # type: ignore[operator]
                if s >= hours * 3600 and pace * s >= AT_LEAST:
                    found.append(
                        Stretch(
                            source,
                            scope,
                            app,
                            thread,
                            x.at,
                            y.at,
                            (x.id, y.id),  # type: ignore[arg-type]
                            pace * 86400,
                            pace * s,
                        )  # fmt: skip
                    )
        rank = {"phone": 0, "app": 1, "thread": 2}
        out = [
            g
            for g in found
            if not any(
                w.source == g.source
                and rank[w.scope] < rank[g.scope]
                and (w.scope == "phone" or w.app == g.app)
                and w.start <= g.start
                and g.end <= w.end
                for w in found
            )
        ]
        return self._stretches.setdefault(hours, out)

    def series(self) -> dict[tuple[str, str, str | None, str | None], list[Rec]]:
        """Records by phone, by app (the call log is one) and by conversation, in time order; one
        with no usable time (usable.py) after them."""
        if not hasattr(self, "_series"):
            last = datetime.max.replace(tzinfo=UTC)
            got: dict[tuple[str, str, str | None, str | None], list[Rec]] = defaultdict(list)
            for r in sorted(self.recs.values(), key=lambda r: (r.at or last, r.id)):
                got[(r.source, "phone", None, None)].append(r)
                got[(r.source, "app", "Calls" if r.call else r.app, None)].append(r)
                if r.thread:
                    got[(r.source, "thread", r.app, r.thread)].append(r)
            self._series = dict(got)
        return self._series

    # ---- the Timeline

    def timeline(self, page: str, text: str) -> None:
        start = text.find("<ol class='tl")
        if start < 0:
            return
        flat = plain(text)
        rows = re.split(r"(?=<li(?: class='[^']*')? id='st:)", text[start:])[1:]
        chips: Counter[str] = Counter()
        apart = "Not compared", "Absence not checked", "Negation not read", "Time words not read"
        compared = 0
        for x in rows:
            x = x.split("</ol>", 1)[0]
            chip = re.search(r"<span class='chip[^>]*>([^<]*)", x)
            chips[plain(chip[1]) if chip else ""] += 1
            aside = chip and plain(chip[1]) in apart
            compared += not (aside or re.search(r">\s*Not compared: ", x))
            self.timeline_row(page, x)
        for sec in re.split(r"(?=<h2>)", text)[1:]:
            if m := re.match(r"<h2>([^<]*) <span class='n'>([\d,]+)</span></h2>", sec):
                k = len(re.findall(r"<li(?: class='[^']*')? id='st:", sec))
                self.same(page, "dates in a section", number(m[2]), k, m[1])
        for m in re.finditer(
            r"document states ([\d,]+) dates? or times?; ([\d,]+) could be compared", flat
        ):
            says = (number(m[1]), number(m[2]))
            self.same(page, "dates the document states", says, (len(rows), compared), m[0])
        for rx, chip in (
            (r"([\d,]+) (?:is|are) not at the stated time:", "Not at the stated time"),
            (r"([\d,]+) names? a weekday the", "Weekday differs"),
            (r"([\d,]+) puts? a record on the other side", "Order differs"),
            (r"([\d,]+) names? a record that is not at", "Order or distance stated"),
            (r"([\d,]+) names? a record within the stated time", "Distance not read"),
            (r"([\d,]+) speaks? of records that are absent", "Absence not checked"),
            (r"([\d,]+) names? a record beside a negation", "Negation not read"),
            (r"([\d,]+) names? a record beside other words about", "Time words not read"),
            (r"([\d,]+) (?:is|are) at the stated time, and", "At the stated time"),
            (r", and ([\d,]+) names? no record", "No record tied"),
        ):
            m = re.search(rx, flat)
            if m or chips[chip]:
                self.same(page, "dates by outcome", number(m and m[1]), chips[chip], rx)
        m = re.search(r"<p class='tl-summary'>(.*?)</p>", text, re.S)
        if m:
            line = plain(m[1])
            total = re.match(r"([\d,]+) dates? or times?: ", line)
            each = {k: number(n) for k, n in re.findall(r"([A-Z][a-z ]+?) ([\d,]+)[,.]", line)}
            self.same(
                page, "dates the document states", number(total and total[1]), len(rows), line
            )
            self.same(page, "dates by outcome", each, dict(chips), line)

    def timeline_row(self, page: str, x: str) -> None:
        line = plain(x)
        m = re.search(
            r"Read as [^(]*\((\S+ \S+|open) to (\S+ \S+|open) UTC\); the end is exclusive", line
        )
        t0, t1 = (
            None if v == "open" else datetime.fromisoformat(v).replace(tzinfo=UTC)
            for v in (m.groups() if m else ("open", "open"))
        )
        n = re.search(
            r"The phones (?:compared )?hold ([\d,]+) records? within (\d+) min of it", line
        )
        if n and m:
            pad = timedelta(minutes=int(n[2]))
            held = self.between(t0 and t0 - pad, t1 and t1 + pad)
            self.same(page, "records around a stated time", number(n[1]), len(held), n[0])
            around = re.search(r"Records around it \(not tied by the document\)(.*)", x, re.S)
            if around:
                self.listed(page, around[1], number(n[1]), n[0])
        elif n:
            self.unread(page, n[0], "records around a time whose window is not read")
        for lead, quote, rest in re.findall(
            rf"(Quoted words &ldquo;|Calls with ){_Q}(.*?)"
            r"(?=<div>(?:Quoted words|Calls with)|</div>"
            r"<details class='exported'|<div class='st'>)",
            x,
            re.S,
        ):
            quote = html.unescape(quote)
            said = f"{plain(lead)} {quote}"
            f = re.match(r"(?:&rdquo;)?[^:<]*: ([\d,]+) found", rest)
            none = re.match(r"(?:&rdquo;)?[^:<]*: no (?:message holds|call in the case)", rest)
            if not f and not none:
                self.unread(page, said + plain(rest), "a tied record's count no check reads")
                continue
            if lead.startswith("Calls"):
                tail = re.sub(r"\D", "", quote)[-10:]
                k = sum(any(p.endswith(tail) for p in r.parties) for r in self.recs.values())
            else:
                k = sum(as_written(r.text, quote) for r in self.messages)
                # less the document's own full stop, only where a clause of a message ends with it
                # (case_timeline.py says which of the two the document's quote asks for)
                if number(f and f[1]) != k:
                    k = sum(holds_whole(r.text, quote) for r in self.messages)
            total = number(f and f[1])
            self.same(page, "records the sentence names", total, k, said)
            if total:
                self.listed(page, rest, total, said)
        held_at = re.search(
            r"Records the phones hold in this time</summary><ul>(.*?)</ul>", x, re.S
        )
        if held_at:
            says = {
                (html.unescape(a), html.unescape(c)): number(b)
                for a, b, c in re.findall(rf"<li>{_Q}: ([\d,]+) {_Q} records?</li>", held_at[1])
            }
            inside = self.between(t0, t1) if m else []
            true = Counter(
                (self.file[r.source], "Calls" if r.call else r.app) for r in inside if r.at != t1
            )
            short = {(a.split(", ")[0], c): n for (a, c), n in says.items()}
            self.same(page, "records on a stated day", short, dict(true), line)
        for n_, body in re.findall(
            r"<summary>Exported values for (?:these )?(\d+|this) records?</summary><ul>(.*?)</ul>",
            x,
            re.S,
        ):
            k = 1 if n_ == "this" else number(n_)
            self.same(page, "exported values", k, body.count("<li>"), line)
        for li in re.findall(r"<li>(.*?)</li>", x, re.S) if m else ():
            d = re.search(r"<span class='d-(?:ok|flag)'>([^<]*?) (before|after) the stated", li)
            at = re.search(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (\w+)", li)
            if not d or not at:
                continue
            t = [r.at for r in self.at_line(li)]
            edge = [
                e - y if d[2] == "before" else y - e
                for y in t
                if y
                for e in ((t0,) if d[2] == "before" else (t1, t1 and t1 - timedelta(minutes=1)))
                if e
            ]
            self.length(page, d[1], edge, plain(li))
        # the nearest record the row's own sentence names is the first of one of its lists
        first = {
            (t[1], t[2], t[3])
            for li in re.findall(r"<ul><li>(.*?)(?=</li>)", x, re.S)
            if (
                t := re.match(
                    r"([^:]*:\d\d:\d\d [AP]?M? ?\w+).*?: ([^:]*?) (before|after) the stated",
                    plain(li),
                )
            )
        }
        for m in re.finditer(r", is ([^,()]*?) (before|after) it \(([^)]*)\)", line):
            says = (m[3], m[1], m[2])
            self.same(page, "the nearest record", says in first, True, f"{m[0]} {sorted(first)}")

    def at_line(self, li: str) -> list[Rec]:
        """The record a line gives by its file and place, or by its id."""
        ids = re.findall(r"(?:msg|call):[^\s<]+", html.unescape(li))
        if ids and ids[0] in self.recs:
            return [self.recs[ids[0]]]
        place = re.search(r"<span class='mono'>(?:<span[^>]*>[^<]*</span> )?([^<]*)<", li)
        file = re.search(rf"<span class='meta'>(?:<a [^>]*>)?{_Q}", li)
        return [
            r
            for s, f in self.file.items()
            if place and file and f == html.unescape(file[1])
            if (r := self.at_place.get((s, html.unescape(place[1])))) is not None
        ]

    def listed(self, page: str, rest: str, total: int, line: str) -> None:
        """A count with its list: those shown, those folded and those it says are left out."""
        rest = rest.split("<details class='exported'", 1)[0]
        shown = len(re.findall(r"<li>(?=(?:<span class='lt'|\d{4}-|no usable))", rest))
        out = re.search(
            r"The other (\d+) are not listed|\b(1) other is not listed"
            r"|<div class='meta'>([\d,]+) more(?:,|<)",
            rest,
        )
        away = number(next(filter(None, out.groups()))) if out else 0
        self.same(page, "records listed", total, shown + away, line)
        fold = re.search(r"<summary>([\d,]+) more[^<]*</summary>(.*)", rest, re.S)
        if fold:
            k = len(re.findall(r"<li>(?=(?:<span class='lt'|\d{4}-|no usable))", fold[2]))
            self.same(page, "records folded", number(fold[1]), k + away, line)

    # ---- the Gaps page

    def gaps(self, page: str, text: str) -> None:
        cards = [
            x
            for x in re.split(r"(?=<div class='gap'>)", text)[1:]
            if re.match(
                r"<div class='gap'>(?:<div class='meta'>[^<]*</div>)?<div class='stmt'>No ", x
            )
        ]
        if not cards:
            return
        seen = []
        hours = re.search(r"case settings \((\d+) h\)|shortest quiet stretch (\d+) h", plain(text))
        due = self.stretches(int(hours[1] or hours[2]) if hours else 72)
        for x in cards:
            line = plain(x)[:200]
            ids = [
                i for i in re.findall(r"(?:msg|call):[^\s<]+", html.unescape(x)) if i in self.recs
            ]
            ends = tuple(dict.fromkeys(ids))[:2]
            what = plain(x.split("<div class='stmt'>", 1)[1].split("</div>", 1)[0])
            scope = (
                "phone"
                if what.startswith("No messages or calls ")
                else "thread"
                if " thread " in what and what.startswith("No messages in the ")
                else "app"
            )
            hit = [g for g in due if g.scope == scope and g.ends == ends]
            if not hit:
                self.unread(page, line, f"not a quiet stretch by {scope} between {ends}")
                continue
            g = hit[0]
            seen.append(g)
            flat = plain(x)
            pace = re.search(r"([\d.]+) a day(?: between[^;]*)?; about (\d+) would fall", flat)
            says = (pace[1], pace[2]) if pace else None
            self.same(page, "pace", says, (f"{g.per_day:.1f}", f"{g.expected:.0f}"), line)
            key = (g.source, g.scope, "Calls" if g.app == "Calls" else g.app, g.thread)
            untimed = sum(r.at is None for r in self.series()[key])
            m = re.search(r"([\d,]+) records? in this series have no usable time", flat)
            self.same(page, "records with no time", number(m and m[1]), untimed, line)
            true = Counter(
                self.file[r.source]
                for r in self.between(g.start, g.end, closed=False)
                if r.source != g.source
            )
            says_on = {
                html.unescape(f).split(", ")[0]: number(n)
                for f, n in re.findall(rf"{_Q} holds ([\d,]+) records? of any app", x)
            }
            none = "No other phone in the case holds a record in this stretch" in flat
            if not says_on and not none:
                self.unread(page, line, "what the other phones hold is not read")
            self.same(page, "records on other phones", says_on, dict(true), line)
        for n in re.findall(r"would put at least ([\d,]+) records", plain(text)):
            self.same(page, "records a quiet stretch needs", number(n), AT_LEAST, "the pace rule")
        more = re.search(r"([\d,]+) more stretches inside single threads", plain(text))
        if more:
            k = sum(g.scope == "thread" for g in due)
            self.same(page, "quiet stretches in threads", number(more[1]), k, more[0])
            due = [g for g in due if g.scope != "thread"]
        self.same(page, "quiet stretches listed", len(seen), len(due), "the page's quiet stretches")
        for n, rest in re.findall(
            r"<summary>Quiet stretches[^<(]*\((\d+)\)</summary>(.*?)(?=</main>|<h2|$)", text, re.S
        ):
            self.same(page, "quiet stretches folded", number(n), rest.count("<div class='gap'>"), n)
        self.strips(page, text)

    def strips(self, page: str, text: str) -> None:
        """The bars of records per day or week on each phone, and each app's pace."""
        for block in re.split(r"(?=<div class='strips'>)", text)[1:]:
            name = re.search(rf"<strong>{_Q}</strong>", block)
            unit = re.search(r"records per local (day|week)", block)
            source = next(
                (
                    s
                    for s, f in self.file.items()
                    if name and html.unescape(name[1]).split(", ")[0] == f
                ),
                None,
            )
            if source is None or unit is None:
                self.unread(page, plain(block)[:120], "a strip of counts no check reads")
                continue
            zone = self.zone.get(source) or UTC  # as the strip of a phone with no zone says
            step = 1 if unit[1] == "day" else 7
            for app, bars, pace in re.findall(
                rf"<div class='strip'><div>{_Q}</div><div class='bars'[^>]*>(.*?)</div>"
                r"<div class='meta'>([^<]*)</div>",
                block,
                re.S,
            ):
                app = html.unescape(app)
                rs = [r for r in self.series().get((source, "app", app, None), []) if r.at]
                days = [r.at.astimezone(zone).date() for r in rs if r.at]
                for day, n in re.findall(r"title='(\d{4}-\d\d-\d\d): ([\d,]+)'", bars):
                    d0 = date.fromisoformat(day)
                    k = bisect_left(days, d0 + timedelta(days=step)) - bisect_left(days, d0)
                    self.same(page, "records in a bar", number(n), k, f"{app} {day}")
                span = (rs[-1].at - rs[0].at).total_seconds() if len(rs) > 1 else 0  # type: ignore[operator]
                want = f"{(len(rs) - 1) / span * 86400:.1f} a day" if span else ""
                self.same(page, "pace", pace, want, app)

"""What the government document and each exhibit quote, found again in the stored messages: each
quote's messages, the exchange each stands in, and the quiet stretches around it.

Part of the citation tracer (read_selection.py uses it); imports nothing from core/ or ui/.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import cached_property

from eval.fidelity.case_exhibits import CaseExhibits, Pasted
from eval.fidelity.case_facts import Fact, Facts, utc
from eval.fidelity.case_words import CaseWords, Paragraph
from eval.fidelity.check_counts import COPY, HOUR, Counts, words
from eval.fidelity.signs import holds

QUOTED = re.compile(r"\"([^\"]+)\"|“([^”]+)”")
TOO_MANY = 4  # found in more messages than this, a quote is never placed
SHOWN_AROUND = 5  # messages of other conversations shown beside an exchange
NAME, NO_WORDS, ONE_WORD = (
    "a name in the case, not a quoted message",
    "no letters or digits to look up",
    "a single word, too short to place a message",
)
BESIDE = "only a name, a time, or one word printed beside them"


def pause(seconds: float) -> str:
    """ "16 days 17 h", "3 h 5 min"."""
    s = round(abs(seconds))
    if s < 60:
        return f"{s} s"
    h, m = divmod(s // 60, 60)
    if not h:
        return f"{m} min"
    if h < 48:
        return f"{h} h {m} min" if m else f"{h} h"
    d, h = divmod(h, 24)
    return f"{d} days {h} h" if h else f"{d} days"


@dataclass(eq=False)
class Quote:
    words: str
    paragraph: str  # the paragraph's first part, or the exhibit
    skipped: str | None = None
    sure: frozenset[str] = frozenset()  # the message it is, or that message's copies
    maybe: frozenset[str] = frozenset()  # messages holding its words, when it is not placed
    number: int = 0  # its place in an exhibit
    held: dict[str, str] = field(default_factory=dict)  # an exhibit's: how each holds it
    core: str = ""  # and the words of it that were found


@dataclass(eq=False)
class Exchange:
    """The run of messages a paragraph's or an exhibit's quotes stand in, no pause longer than an
    hour."""

    paragraph: str  # the paragraph's first part, or the exhibit
    row: list[Fact]  # the whole conversation
    a: int  # the run's first and last place in it
    b: int
    picks: list[int]
    lacking: tuple[int, int] = (0, 0)  # as a copy: held only here, held only there
    copies: list[Exchange] = field(default_factory=list)

    @property
    def run(self) -> list[Fact]:
        return self.row[self.a : self.b + 1]


class CaseQuotes:
    def __init__(self, facts: Facts, said: CaseWords, counts: Counts) -> None:
        self.facts, self.said, self.counts = facts, said, counts
        self.names = self._names()
        self.paragraphs: list[Paragraph] = []
        self.quotes: dict[str, list[Quote]] = {}
        firsts: dict[tuple[str, int], Paragraph] = {}
        for p in said.paragraphs.values():
            firsts.setdefault((p.doc, p.number), p)
        for _, p in sorted(firsts.items()):
            found = [self._look(" ".join(x.split()), p) for m in QUOTED.finditer(p.whole)
                     if (x := m[1] if m[1] is not None else m[2]).split()]  # fmt: skip
            if found:
                self.paragraphs.append(p)
                self.quotes[p.id] = found
        every = [q for qs in self.quotes.values() for q in qs]
        self.sure = {i for q in every for i in q.sure}
        self.maybe = {i for q in every for i in q.maybe} - self.sure
        # an exhibit counts what it quotes itself and nothing else as quoted
        self.pasted = CaseExhibits(facts, counts)
        self.exhibits: dict[str, Pasted] = {x.id: x for x in self.pasted.all if x.parts}
        self.lines: dict[str, list[Quote]] = {i: self._parts(x) for i, x in self.exhibits.items()}
        units = [*(p.id for p in self.paragraphs), *self.exhibits]
        self.exchanges = {i: self._exchanges(i) for i in units}

    def of(self, unit: str) -> list[Quote]:
        """What a paragraph or an exhibit quotes."""
        return self.lines[unit] if unit in self.exhibits else self.quotes[unit]

    def label(self, p: Paragraph) -> str:
        return f"¶{p.label or f'#{p.number}'}"

    def called(self, ex: Pasted, start: bool = False) -> str:
        """An exhibit by its label, with the word exhibit when the label lacks it."""
        if re.search(r"\b(?:ex|exhibit|gx)\b", ex.label, re.IGNORECASE):
            return ex.label
        return f"{'Exhibit' if start else 'exhibit'} {ex.label}"

    def _parts(self, ex: Pasted) -> list[Quote]:
        """An exhibit's lines or paragraphs, looked for again."""
        out = []
        for p in ex.parts:
            q = Quote(" ".join(p.text.split()), ex.id, number=p.number)
            q.held, q.core = self.pasted.held(p.text)
            if self.pasted.aside(p):
                q.skipped = BESIDE
            got = frozenset(q.held)
            same = not {"loose", "near"} & {*q.held.values()}
            if got and not q.skipped and len(got) <= TOO_MANY and self._one(set(got)) and same:
                q.sure = got
            else:
                q.maybe = got
            out.append(q)
        return out

    def note(self, q: Quote) -> str:
        """Where a part of an exhibit was found, as the Selection audit says it."""
        n = len(q.held)
        many = f"{n:,} message{'' if n == 1 else 's'}"
        it = "it is" if n == 1 else "they are"
        if q.skipped == BESIDE:  # an exhibit's part: a message may hold its words and say more
            some = (
                f" {many} {'holds' if n == 1 else 'hold'} words from it, so {it} marked as may be"
            )
            return f"Not counted as a quoted message: {BESIDE}.{f'{some} quoted.' if n else ''}"
        if q.skipped:
            just = f" {many} {'is' if n == 1 else 'are'} just these words, so {it} marked as may be"
            return f"Not looked up: {q.skipped}.{f'{just} quoted.' if n else ''}"
        if not n:
            return (
                "Not found in the messages searched. This does not show that the message was never"
                " sent or received."
            )
        hows = [*q.held.values()]
        other = [
            (how, k)
            for how, k in (
                ("different punctuation", hows.count("loose")),
                ("other symbols or numbers", hows.count("near")),
            )
            if k
        ]
        found = n - sum(k for _, k in other)
        some = [f"{k:,} more message{'' if k == 1 else 's'}" for _, k in other]
        if not found:
            first = f"{other[0][1]:,} message{'' if other[0][1] == 1 else 's'}"
            rest = f", and with {other[1][0]} in {some[1]}" if other[1:] else ""
            return (
                f"Not found as printed. The same words with {other[0][0]} are in {first}{rest}, so"
                f" it is not placed and {it} marked as may be quoted."
            )
        if found > TOO_MANY:
            return (
                f"Found in {found:,} messages, too many to tell which one is meant. Not placed."
                + "".join(
                    f" The same words with {how} are in {m}."
                    for (how, _), m in zip(other, some, strict=True)
                )
            )
        if other:
            held = " and with ".join(
                f"{how} in {m}" for (how, _), m in zip(other, some, strict=True)
            )
            return (
                f"Found in {found} message{'' if found == 1 else 's'}, and the same words with"
                f" {held}. Code does not decide which one is meant. Not placed."
            )
        if not q.sure:
            return (
                f"Found in {found} messages. Code cannot confirm they are one message seen on"
                " different phones, so it does not decide which one is meant. Not placed."
            )
        how = "Tolerant match."
        i = min(
            q.sure, key=lambda i: (self.facts.recs[i].source, self.facts.recs[i].thread or "", i)
        )
        if q.held[i] == "exact":
            how = "Exact match: character for character."
        if found == 1:
            return f"Found in 1 message. {how}"
        return (
            f"Found in {found} messages with the same text, on {found} sources and at most 2"
            f" minutes apart, so read as copies of one message. {how}"
        )

    def left(self, unit: str) -> dict[str, int]:
        """How many exchanges an exhibit's quotes come from and how many messages of them it
        leaves out, a message seen on two phones counted once."""
        every = [y for x in self.exchanges[unit] for y in (x, *x.copies)]
        return self.counts.totals(
            [
                {
                    "run": [f.id for f in x.run],
                    "picked": [x.row[i].id for i in x.picks],
                    "left": [
                        x.row[i].id for i in range(x.a, x.b + 1) if self.status(x, i) == "left"
                    ],
                    "between": [],
                }
                for x in every
            ]
        )

    def _names(self) -> set[str]:
        """What a quote may just name: a contact, an account, a conversation, a person."""
        c, out = self.facts.db, set()
        for sql in (
            "SELECT name FROM contacts",
            "SELECT identifier FROM accounts",
            "SELECT display_name FROM accounts",
            "SELECT title FROM threads",
            "SELECT name FROM persons",
            "SELECT alias FROM person_aliases",
        ):
            out |= {_key(v) for (v,) in c.execute(sql) if v}
        return out - {""}

    def _look(self, text: str, p: Paragraph) -> Quote:
        q = Quote(text, p.id)
        n = len(words(text))
        q.skipped = (
            NAME if _key(text) in self.names else NO_WORDS if not n else ONE_WORD if n < 2 else None
        )
        if q.skipped:
            q.maybe = frozenset(self.counts.just(text) if n <= 6 else ())
            return q
        got = self.counts.holding(text)
        close = all(holds(self.facts.recs[i].words, text) for i in got)
        if got and len(got) <= TOO_MANY and self._one(got) and close:
            q.sure = frozenset(got)
        else:
            q.maybe = frozenset(got)
        return q

    def _one(self, ids: set[str]) -> bool:
        """One message, or that message on several phones."""
        fs = [self.facts.recs[i] for i in ids]
        return all(self.copies(x, y) for k, x in enumerate(fs) for y in fs[k + 1 :])

    @staticmethod
    def copies(x: Fact, y: Fact) -> bool:
        return (
            x.source != y.source
            and " ".join(x.words.split()) == " ".join(y.words.split())
            and x.utc is not None
            and y.utc is not None
            and abs(x.utc - y.utc) <= COPY
        )

    @cached_property
    def placed(self) -> set[str]:
        """The Selection audit's line on each exhibit: how many of its messages were placed, and
        what their exchanges hold beside them."""
        out = set()
        for ex in self.pasted.all:
            name = " ".join(self.called(ex, True).split())
            if ex.id not in self.exhibits:
                out.add(
                    f"{name} has not been searched on the Exhibits screen yet, so it is not checked"
                    " here."
                )
                continue
            parts, t = [q for q in self.lines[ex.id] if not q.skipped], self.left(ex.id)
            many = f"{t['left']:,} message{'' if t['left'] == 1 else 's'}"
            are = "is" if t["left"] == 1 else "are"
            rest = f"; {many} in their exchanges {are} not in the exhibit" if t["runs"] else ""
            out.add(
                f"{name}: {sum(bool(q.sure) for q in parts):,} of {len(parts):,} quoted"
                f" message{'' if len(parts) == 1 else 's'} placed{rest}."
            )
        return out

    def _exchanges(self, unit: str) -> list[Exchange]:
        by: dict[tuple[str, int, int], Exchange] = {}
        for i in {i for q in self.of(unit) for i in q.sure}:
            f = self.facts.recs[i]
            row = self.facts.in_thread(f.thread or "")
            k = a = b = row.index(f)
            while a and _near(row[a - 1], row[a]):
                a -= 1
            while b + 1 < len(row) and _near(row[b], row[b + 1]):
                b += 1
            by.setdefault((f.thread or "", a, b), Exchange(unit, row, a, b, [])).picks.append(k)
        out: list[Exchange] = []
        far = utc("9999-01-01T00:00:00Z")
        for x in sorted(
            by.values(), key=lambda x: (x.run[0].utc or far, x.row[0].source, x.row[0].thread)
        ):
            x.picks.sort()
            first = next((y for y in out if self._folds(x, y)), None)
            if first is None:
                out.append(x)
            else:
                x.lacking = self._lacking(x, first)
                first.copies.append(x)
        return out

    def _folds(self, x: Exchange, y: Exchange) -> bool:
        """Whether an exchange's quotes are the other's, seen on another phone."""
        return len(x.picks) == len(y.picks) and all(
            self.copies(x.row[i], y.row[k]) for i, k in zip(x.picks, y.picks, strict=True)
        )

    def _lacking(self, x: Exchange, y: Exchange) -> tuple[int, int]:
        left, ours = sorted((f for f in y.run if f.utc), key=lambda f: f.utc), 0  # type: ignore[arg-type,return-value]
        for f in x.run:
            hit = next((g for g in left if self.copies(f, g)), None)
            if hit is None:
                ours += 1
            else:
                left.remove(hit)
        return ours, len(left) + sum(f.utc is None for f in y.run)

    # ---- what is said of an exchange

    def status(self, x: Exchange, i: int) -> str:
        f = x.row[i]
        if i in x.picks:
            return "picked"
        if x.paragraph in self.exhibits:
            qs = self.lines[x.paragraph]
            if any(f.id in q.sure for q in qs):
                return "sure"
            return "maybe" if any(f.id in q.maybe for q in qs) else "left"
        return "sure" if f.id in self.sure else "maybe" if f.id in self.maybe else "left"

    def minute(self, t: datetime, source: str) -> str:
        z = self.facts.zones.get(source)
        return f"{t.astimezone(z):%Y-%m-%d %H:%M %Z}" if z else f"{t:%Y-%m-%d %H:%M} UTC"

    def span(self, x: Exchange) -> str:
        t0, t1 = x.run[0].utc, x.run[-1].utc
        if t0 is None or t1 is None:
            return "time unknown"
        a, b = self.minute(t0, x.row[0].source), self.minute(t1, x.row[0].source)
        if t0 == t1:
            return a
        (d0, h0, z0), (d1, h1, z1) = a.split(), b.split()
        return f"{d0} {h0} to {h1} {z1}" if (d0, z0) == (d1, z1) else f"{a} to {b}"

    def sentences(self, x: Exchange) -> list[str]:
        """Every line under an exchange, in order."""
        ours = x.paragraph in self.exhibits
        who = "This exhibit" if ours else self.label(self.said.paragraphs[x.paragraph])
        lack = "not in this exhibit" if ours else "not quoted"
        n, held = len(x.picks), [self.status(x, i) for i in range(x.a, x.b + 1)]
        first, last = x.picks[0], x.picks[-1]
        them = "the quoted message" + ("" if n == 1 else "s")
        if x.run[0].utc is None:
            return [
                f"{who} quotes a message with no usable time in the source, so code cannot tell"
                " what was exchanged with it. It is listed after the thread's messages that have a"
                " time, so the messages shown beside it are not necessarily the ones sent or"
                " received around it."
            ]
        what = f"{n} of the {len(held)} messages"
        if len(held) == n:
            what = "the only message" if n == 1 else f"all {n} messages"
        out = [f"{who} quotes {what} in this exchange ({self.span(x)})."]

        def left(a: int, b: int) -> int:
            return sum(self.status(x, i) == "left" for i in range(a, b))

        before, between, after = left(x.a, first), left(first, last), left(last + 1, x.b + 1)
        parts = [
            f"{k} {w}"
            for k, w in (
                (between, f"between {them}"),
                (before, "just before"),
                (after, "just after"),
            )
            if k
        ]
        if parts:
            head = "Not in this exhibit" if ours else "Not quoted anywhere in the document"
            out.append(f"{head}: {', '.join(parts)}.")
        if k := held.count("sure"):
            out.append(
                f"{k} more message{'' if k == 1 else 's'} in this exchange"
                f" {'is' if k == 1 else 'are'} quoted in another"
                f" {'place' if ours else 'paragraph'}."
            )
        if k := held.count("maybe"):
            it = ("it holds", "it is") if k == 1 else ("they hold", "they are")
            out.append(
                f"{k} more message{'' if k == 1 else 's'} in this exchange may be quoted: {it[0]}"
                f" words {'this exhibit' if ours else 'the document'} quotes that are also found in"
                f" other messages, so {it[1]} not counted as {lack}."
            )
        senders = {x.row[i].sender for i in x.picks if x.row[i].sender}
        lefts = [x.row[i] for i in range(x.a, x.b + 1) if self.status(x, i) == "left"]
        k = sum(bool(f.sender) and f.sender not in senders for f in lefts) if senders else 0
        if k:
            all_ = len(lefts)
            subject = f"{k} of the {all_} {lack} {'is' if k == 1 else 'are'}"
            if k == all_:
                subject = f"The message {lack} is" if k == 1 else f"All {k} {lack} are"
            whose = "the sender" if n == 1 else "the senders"
            out.append(f"{subject} from someone other than {whose} of {them}.")
        out += self._edges(x)
        for side, i, j in (("before", x.a - 1, x.a), ("after", x.b, x.b + 1)):
            out += self._quiet(x, side, i, j)
        if k := sum(self._cut(x, i) for i in x.picks):
            out.append(
                f"{who} quotes only part of {k} message{'' if k == 1 else 's'}; the whole message"
                " is shown, the quoted words marked."
            )
        return out

    def _edges(self, x: Exchange) -> list[str]:
        out, t0, t1 = [], x.run[0].utc, x.run[-1].utc
        if x.picks[0] == x.a:
            if x.a == 0:
                out.append("The source holds no earlier message in this thread.")
            elif (t := x.row[x.a - 1].utc) and t0:
                gap = pause((t0 - t).total_seconds())
                out.append(f"The previous message in this thread is {gap} earlier.")
        if x.picks[-1] == x.b:
            if x.b == len(x.row) - 1:
                out.append("The source holds no later message in this thread.")
            elif (t := x.row[x.b + 1].utc) and t1:
                gap = pause((t - t1).total_seconds())
                out.append(f"The next message in this thread is {gap} later.")
            else:
                out.append("The next message in this thread has no usable time.")
        return out

    def _quiet(self, x: Exchange, side: str, i: int, j: int) -> list[str]:
        t0 = x.row[i].utc if i >= 0 else None
        t1 = x.row[j].utc if j < len(x.row) else None
        f = x.row[0]
        held = [
            s
            for s in self.counts.stretches(self.said.settings["gap_hours"])
            if t0 and t1 and s.source == f.source and t0 <= s.start < s.end <= t1
            if s.scope == "phone" or (s.app == f.app if s.scope == "app" else s.thread == f.thread)
        ]
        if not held:
            return []
        s = max(held, key=lambda s: (s.end - s.start, -s.start.timestamp()))
        none = {
            "phone": "messages or calls on this phone",
            "app": "messages in this app on this phone",
            "thread": "messages in this thread",
        }[s.scope]
        a, b = self.minute(s.start, f.source), self.minute(s.end, f.source)
        what = f"no {none} from {a} to {b} ({pause((s.end - s.start).total_seconds())})."
        lists = (
            f"a quiet stretch: {what}"
            if len(held) == 1
            else f"{len(held)} quiet stretches. The longest: {what}"
        )
        return [f"In the pause {side} this exchange, the Gaps check lists {lists}"]

    def quiet(self, x: Exchange) -> int:
        """How many stretches the lines of an exchange name."""
        out = 0
        for side, i, j in (("before", x.a - 1, x.a), ("after", x.b, x.b + 1)):
            for line in self._quiet(x, side, i, j):
                m = re.search(r"lists (\d+) quiet", line)
                out += int(m[1]) if m else 1
        return out

    def _cut(self, x: Exchange, i: int) -> bool:
        """Whether the paragraph quotes only some of a message's words."""
        f = x.row[i]
        rest = f" {' '.join(words(f.words))} "
        for q in self.of(x.paragraph):
            if f.id in q.sure:
                said = q.core or q.words
                for piece in re.split(r"\.{3,}|…", said):
                    if w := words(piece):
                        rest = rest.replace(f" {' '.join(w)} ", " ", 1)
        return bool(rest.strip())

    def tags(self, x: Exchange, i: int) -> list[str]:
        """What a message in an exchange is marked with: quoted here, not quoted, or quoted in
        another paragraph."""
        f, st = x.row[i], self.status(x, i)
        out: list[str] = []
        ours = x.paragraph in self.exhibits
        if st == "picked":
            mine = "In this exhibit"
            if not ours:
                mine = f"Quoted in {self.label(self.said.paragraphs[x.paragraph])}"
            out.append(mine)
        elif st == "left" and x.a <= i <= x.b:
            out.append("Not in this exhibit" if ours else "Not quoted")
        for p in self.paragraphs:
            for q in self.quotes[p.id]:
                for held, word in ((q.sure, "Quoted"), (q.maybe, "May be quoted")):
                    if f.id in held and f"{word} in {self.label(p)}" not in out:
                        out.append(f"{word} in {self.label(p)}")
        for u, ex in self.exhibits.items():
            for q in self.lines[u]:
                own = u == x.paragraph and st == "picked"
                for held, word in ((q.sure, "In"), (q.maybe, "May be in")):
                    said = f"{word} {self.called(ex)}"
                    if f.id in held and said not in out and not (own and word == "In"):
                        out.append(said)
        return out

    def nearby(self, x: Exchange) -> tuple[list[Fact], int]:
        """Messages of the phone's other conversations within an hour of an exchange: those
        nearest the quotes, in time order, and how many there are."""
        t0, t1 = x.run[0].utc, x.run[-1].utc
        at = [t for i in x.picks if (t := x.row[i].utc)]
        if t0 is None or t1 is None or not at:
            return [], 0
        f = x.row[0]
        held = [
            self.facts.recs[r.id]
            for r in self.counts.between(t0 - HOUR, t1 + HOUR)
            if not r.call and r.source == f.source and r.thread != f.thread
        ]
        near = sorted(held, key=lambda r: (min(abs(r.utc - t) for t in at), r.id))  # type: ignore[operator]
        return sorted(near[:SHOWN_AROUND], key=lambda r: (r.utc, r.id)), len(held)

    def layout(self, x: Exchange) -> list[tuple[int, int] | int]:
        """What of a conversation is shown: places, and (how many, before or after) not shown."""
        first, last = x.picks[0], x.picks[-1]
        out: list[tuple[int, int] | int] = []
        out += range(max(0, x.a - max(0, 3 - (first - x.a))), x.a)
        out += _part(range(x.a, first), 8, end=True)
        k = first
        for i in x.picks:
            out += _middle(range(k, i))
            out.append(i)
            k = i + 1
        out += _part(range(last + 1, x.b + 1), 8, end=False)
        out += range(x.b + 1, min(len(x.row), x.b + 1 + max(0, 3 - (x.b - last))))
        return out


def _part(span: range, keep: int, end: bool) -> list[tuple[int, int] | int]:
    cut = len(span) - keep
    if cut <= 0:
        return [*span]
    return [(cut, -1), *span[cut:]] if end else [*span[:keep], (cut, 1)]


def _middle(span: range) -> list[tuple[int, int] | int]:
    cut = len(span) - 10
    return [*span] if cut <= 0 else [*span[:5], (cut, 0), *span[-5:]]


def _near(x: Fact, y: Fact) -> bool:
    return x.utc is not None and y.utc is not None and y.utc - x.utc <= timedelta(hours=1)


def _key(text: str) -> str:
    return " ".join(text.split()).strip().lstrip("@").casefold()

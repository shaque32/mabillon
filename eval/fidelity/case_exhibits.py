"""The exhibits pasted into a case, counted and looked up again from the stored rows: which parts
of one are quoted messages, which were found, and what a match does not cover.

Part of the citation tracer (read_exhibits.py uses it); imports nothing from core/ or ui/ on
purpose. A part is a name, a time or one word beside them, and no quoted message, when that is
all that is left of it once the case's own names and the times are taken away.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, field
from functools import cached_property

from eval.fidelity.case_facts import Fact, Facts
from eval.fidelity.check_counts import COPY, Counts
from eval.fidelity.levelled import in_order, level, number_in_front, plain_marks
from eval.fidelity.near_misses import texts_in
from eval.fidelity.numbers import cuts
from eval.fidelity.printed_beside import (
    CUT,
    LABEL,
    LABEL_END,
    cores,
    ends,
    opening,
    several,
    shapes,
    without_times,
    words,
)
from eval.fidelity.signs import same_signs, text_of

MATCHER = "1.3.0"  # the matcher whose results are current; an older one's are due a search
AROUND = 20  # messages shown on each side of a match
RELATED = 40  # messages shown of a related conversation
_CYRILLIC = re.compile(r"[\u0400-\u04ff]")


@dataclass(eq=False)
class Match:
    record: str
    source: str
    locator: str
    method: str
    spans: list[tuple[int, int]]  # in the message
    parts: list[tuple[int, int]]  # in the exhibit's part, one for each
    matcher: str


@dataclass(eq=False)
class Part:
    """One line or paragraph of an exhibit."""

    id: str
    number: int
    text: str
    searched: str
    sources: list[str]
    matcher: str
    matches: list[Match] = field(default_factory=list)


@dataclass(frozen=True)
class Look:
    """The messages holding a part's words, by how each does; the words of it that were found;
    and what stands in front of the words that some of the messages hold without it."""

    held: dict[str, str]
    core: str
    before: str = ""


@dataclass(eq=False)
class Pasted:
    """An exhibit as the examiner pasted it."""

    id: str
    label: str
    sha: str
    split: str
    by: str
    at: str
    text: str
    parts: list[Part] = field(default_factory=list)


def _capitals(text: str) -> frozenset[str]:
    """The words of a text that do not start with a small letter."""
    every = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text))
    return frozenset(w for x in every if not x[0].islower() for w in words(x))


def differs(there: str, here: str) -> list[str]:
    """What an exhibit's words and a message's differ in, in the page's words for it."""
    out: list[str] = []
    for name, same in (
        ("spacing or line breaks", lambda s: " ".join(s.split())),
        ("quote, apostrophe or dash style", plain_marks),
        ("Unicode form", lambda s: unicodedata.normalize("NFKC", s)),
        ("letter case", lambda s: s.casefold().replace("ё", "е")),
    ):
        x, y = same(there), same(here)
        if there != here and (x, y) != (there, here):
            out.append(name)
        there, here = x, y
    return [*out, "other"] if there != here else out


class CaseExhibits:
    def __init__(self, facts: Facts, counts: Counts) -> None:
        self.facts, self.counts = facts, counts
        c = facts.db
        self.all: list[Pasted] = []
        self._looks: dict[str, Look] = {}
        if "exhibits" not in facts.held:
            return
        for r in c.execute(
            "SELECT id, label, sha256, split, added_by, added_at_utc, text FROM"
            " exhibits ORDER BY added_at_utc, id"
        ):
            self.all.append(Pasted(*r))
        for ex in self.all:
            for r in c.execute(
                "SELECT id, seq, text, searched, source_ids_json, matcher_version FROM"
                " exhibit_excerpts WHERE exhibit_id = ? ORDER BY seq",
                (ex.id,),
            ).fetchall():
                p = Part(*r[:4], json.loads(r[4]), r[5])
                ex.parts.append(p)
                for m in c.execute(
                    "SELECT record_id, source_id, locator, method, spans_json, excerpt_spans_json,"
                    " matcher_version FROM exhibit_matches WHERE excerpt_id = ?",
                    (p.id,),
                ):
                    spans, parts = ([tuple(s) for s in json.loads(x)] for x in m[4:6])
                    p.matches.append(Match(*m[:4], spans, parts, m[6]))
                p.matches.sort(
                    key=lambda m: (m.source, facts.recs[m.record].ts_utc or "", m.record)
                )

    # ---- the names an exhibit may print

    @cached_property
    def names(self) -> set[tuple[frozenset[str], frozenset[str]]]:
        """Each name's words, and those of them it writes with a capital."""
        c, out = self.facts.db, set()
        for sql in (
            "SELECT identifier FROM accounts",
            "SELECT display_name FROM accounts",
            "SELECT identifier FROM contacts",
            "SELECT name FROM contacts",
            "SELECT name FROM persons",
            "SELECT alias FROM person_aliases",
        ):
            if sql.rsplit(" ", 1)[1] in self.facts.held:
                out |= {(self._name(v), _capitals(v)) for (v,) in c.execute(sql) if v}
        return out

    @cached_property
    def _by_word(self) -> dict[str, list[tuple[frozenset[str], frozenset[str]]]]:
        out: dict[str, list[tuple[frozenset[str], frozenset[str]]]] = {}
        for n in self.names:
            for w in n[0]:
                out.setdefault(w, []).append(n)
        return out

    @staticmethod
    def _name(text: str) -> frozenset[str]:
        """A name's words; a phone number is its last ten digits, however it is written."""
        digits = "".join(words(text.split("@")[0] or text))
        if digits.isdigit():
            return frozenset({digits[-10:]})
        return frozenset(words(unicodedata.normalize("NFKC", text)))

    def is_name(self, text: str, sure: bool = False) -> bool:
        """Whether a text is a name of the case, or words of one; sure: words of one only where
        both write them with a capital, as "gym" of "Jake gym" may be just a word."""
        said = self._name(text)
        if not said:
            return False
        there = self._by_word.get(next(iter(said)), ())
        if not sure:
            return any(said <= n for n, _ in there)
        return any(said == n or said <= n and said <= caps & _capitals(text) for n, caps in there)

    @cached_property
    def confirmed(self) -> dict[str, str]:
        """An account's person, where an expert confirmed one."""
        sql = "SELECT account_id, person_id FROM identity_links WHERE status = 'confirmed'"
        return dict(self.facts.db.execute(sql))

    @cached_property
    def people(self) -> dict[str, set[str]]:
        """Each conversation's participants: their identifiers as compared across sources, and
        the persons an expert confirmed them to be."""
        who = self.confirmed
        out: dict[str, set[str]] = {}
        for f in self._messages:
            held = out.setdefault(f.thread or "", set())
            for a in (f.sender, *f.to):
                if a in self.facts.accounts:
                    held.add(party(self.facts.accounts[a][1], self.facts.accounts[a][0] or ""))
                    held |= {f"person:{who[a]}"} if a in who else set()
        return {t: held for t, held in out.items() if held}

    # ---- what counts

    def beside(self, p: Part) -> bool:
        """Whether a part is only what an exhibit prints beside a message."""
        left = without_times(p.text, days=True)
        if not words(left) or self.is_name(left):
            return True
        rest = without_times(p.text)
        label = rest != p.text
        near = rest[:LABEL]
        ends = [m.end() for m in LABEL_END.finditer(near)]
        ends += [i + 1 for i, ch in enumerate(near) if ch == "\n"]
        if (end := next((i for i in ends if self.is_name(rest[:i])), None)) is not None:
            rest, label = rest[end:], True
        return label and len(words(rest)) < 2

    def aside(self, p: Part) -> bool:
        """Whether a part is left out of the count: it is only printed beside a message, and it
        is not the whole of a message found."""
        if not self.beside(p):
            return False
        return not any(
            not words(self._outside(self.facts.recs[m.record].words, m.spans)) for m in p.matches
        )

    @staticmethod
    def _outside(text: str, spans: list[tuple[int, int]]) -> str:
        """What the text of the message that holds a match has beside it."""
        at, end = text_of(text, spans)
        out = []
        for a, b in [*spans, (end, end)]:
            out.append(text[at:a])
            at = b
        return " ".join(out)

    def unsure(self, p: Part) -> bool:
        """Whether a match leaves out words, or a time after them, that may be the message's."""
        for m in p.matches:
            before = without_times(p.text[: m.parts[0][0]], days=True)
            if words(p.text[m.parts[-1][1] :]) or (
                words(before) and not self.is_name(before, sure=True)
            ):
                return True
        return False

    @staticmethod
    def split(ex: Pasted) -> str:
        """What is stored of an exhibit that its pasted text does not say: another text than the
        one its hash was taken of, or other parts than the text splits into."""
        if hashlib.sha256(ex.text.encode()).hexdigest() != ex.sha:
            return "its text is not the one its SHA-256 was taken of"
        whole = (
            ex.text.splitlines()
            if ex.split == "line"
            else re.split(r"\n[ \t\f\v\r\xa0]*\n", ex.text)
        )
        parts = [x.strip() for x in whole if any(ch.isalnum() for ch in x)]
        if [(p.number, p.text) for p in ex.parts] != [*enumerate(parts, 1)]:
            return f"{len(ex.parts)} parts stored that are not the {len(parts)} it splits into"
        return ""

    def changed(self, ex: Pasted) -> str:
        """What is stored of an exhibit that is not what was pasted: by its own text, or by the
        log's entry of the paste."""
        if self.pasted.get(ex.id) != (ex.label, ex.sha, ex.split, ex.by, ex.at):
            return "its name, text, split, author or time is not what the log says was pasted"
        return self.split(ex)

    @cached_property
    def pasted(self) -> dict[str, tuple[str, ...]]:
        """Each exhibit as it was pasted, by the log."""
        out = {}
        for at, by, p in self.facts.db.execute(
            "SELECT at_utc, actor, payload_json FROM audit_log WHERE action = 'exhibit_add'"
            " ORDER BY seq"
        ):
            d = json.loads(p)
            out[d["exhibit_id"]] = (d["label"], d["sha256"], d["split"], by, at)
        return out

    def same_files(self, ex: Pasted) -> bool:
        """Whether the files an exhibit was searched in are still the ones in the case, so that
        what the search covered can be counted again."""
        return all(
            s in self.files and self.imported.get(s, 0) <= self.searched_at.get(ex.id, 0)
            for s in ex.parts[0].sources
        )

    def due(self, ex: Pasted) -> str:
        """Why an exhibit is to be searched again."""
        if not ex.parts:
            return "This exhibit has not been searched yet."
        if any(p.matcher != MATCHER for p in ex.parts):
            return "It was searched with an older matcher version."
        if set(ex.parts[0].sources) != {f.source for f in self._messages} or any(
            self.imported.get(s, 0) > self.searched_at.get(ex.id, 0) for s in ex.parts[0].sources
        ):  # a file that took another's place may have its name
            return "Sources were imported or removed after it was searched."
        return ""

    @cached_property
    def files(self) -> set[str]:
        """The files in the case."""
        return {i for (i,) in self.facts.db.execute("SELECT id FROM sources")}

    @cached_property
    def imported(self) -> dict[str, int]:
        """The log's last entry of each file's import: a file that took another's place has its
        name, so its place in the case does not tell them apart."""
        return {
            json.loads(p).get("source_id", ""): seq
            for seq, p in self.facts.db.execute(
                "SELECT seq, payload_json FROM audit_log WHERE action = 'import' ORDER BY seq"
            )
        }

    @cached_property
    def searched_at(self) -> dict[str, int]:
        """The log's last entry of a search of each exhibit."""
        return {
            json.loads(p).get("exhibit_id", ""): seq
            for seq, p in self.facts.db.execute(
                "SELECT seq, payload_json FROM audit_log WHERE action = 'exhibit_match'"
                " ORDER BY seq"
            )
        }

    @cached_property
    def _messages(self) -> list[Fact]:
        return [f for f in self.facts.recs.values() if f.kind == "message"]

    def reworded(self, p: Part) -> list[str]:
        """The messages holding a quoted message that was not found as it is written, with other
        marks between the same words. What the report says of the part, its count, the Selection
        audit and the draft request all go by this."""
        if p.matches or not p.sources or self.aside(p):
            return []
        held = self.held(p.text)[0]
        if not set(held.values()) <= {"loose", "near"}:
            return []
        return sorted(i for i, how in held.items() if how == "loose")

    def other_signs(self, p: Part) -> list[str]:
        """The messages holding a quoted message's words only with another symbol or number, where
        none holds the words themselves."""
        if p.matches or not p.sources or self.aside(p):
            return []
        held = self.held(p.text)[0]
        return sorted(held) if set(held.values()) == {"near"} else []

    def in_front(self, p: Part) -> str:
        """What a part prints in front of the words that some of those messages hold, where it is
        more than a time and a name of the case."""
        if not (self.reworded(p) or self.other_signs(p)):
            return ""
        before = self._look(p.text).before
        left = without_times(before, days=True)
        return before if words(left) and not self.is_name(left, sure=True) else ""

    def found(self, ex: Pasted) -> tuple[int, int]:
        """How many quoted messages were found, of how many. Two of them can be one message of the
        phones: the page must then say so beside the count (CaseQuotes.twice)."""
        held = [p for p in ex.parts if not self.aside(p)]
        return sum(bool(p.matches) for p in held), len(held)

    def messages(self, held: list[set[str]]) -> int:
        """How many of these parts can each be a message of its own, given the messages that hold
        each one's words; one seen on two phones is one message."""
        first: dict[str, str] = {}
        for i in sorted({i for ids in held for i in ids}):
            first[i] = next((k for k in first if first[k] == k and self._same(i, k)), i)
        taken: dict[str, int] = {}

        def place(k: int, tried: set[str]) -> bool:
            for m in {first[i] for i in held[k]} - tried:
                tried.add(m)
                if m not in taken or place(taken[m], tried):
                    taken[m] = k
                    return True
            return False

        return sum(place(k, set()) for k in range(len(held)))

    def _same(self, a: str, b: str) -> bool:
        x, y = self.counts.recs[a], self.counts.recs[b]
        return (
            x.source != y.source
            and self.counts.flat[a] == self.counts.flat[b]
            and x.at is not None
            and y.at is not None
            and abs(x.at - y.at) <= COPY
            and not self.counts.two_messages(a, b)
        )

    def sentence(self, ex: Pasted) -> str:
        if not any(p.sources for p in ex.parts):
            return (
                "Not searched yet: no message was in the case when this exhibit was last searched."
            )
        got, of = self.found(ex)
        out = "No quoted message to look for."
        if of:
            out = f"{got} of {of} quoted message{'' if of == 1 else 's'} found in the extraction."
        if k := sum(bool(self.reworded(p)) for p in ex.parts):
            out += (
                f" For {k} more, a message holds the same words with different punctuation;"
                f" {'it is' if k == 1 else 'they are'} not counted as found."
            )
        n, unit = sum(self.aside(p) for p in ex.parts), unit_of(ex)
        rest = "only a name, a time, or one word printed beside them."
        if n == 1:
            out += f" 1 {unit} is not counted: it is {rest}"
        elif n:
            out += f" {n} {unit}s are not counted: each is {rest}"
        if k := sum(not self.aside(p) and self.unsure(p) for p in ex.parts):
            out += (
                f" In {k} of those found, the exhibit prints words or a time beside the message"
                " that the match does not cover."
            )
        return out

    # ---- the words looked for again

    def held(self, text: str) -> tuple[dict[str, str], str]:
        """The messages holding a part's words, each with how: "exact" or "tolerant" as they are
        written, "loose", with other punctuation between them, or "near", with another symbol or
        number too ("$500" and "€500"); and the words of it that were found."""
        look = self._look(text)
        return look.held, look.core

    def _look(self, text: str) -> Look:
        if text not in self._looks:
            self._looks[text] = self._look_up(text)
        return self._looks[text]

    def _look_up(self, text: str) -> Look:
        """As written, all of a part is looked for, then what follows each label, then the same
        without a time printed after it, which a message holds only at its end; the first of these
        that any message holds. Words that cut a number of a message short are not held by it.
        Where a message holds one of these but for a number, what follows a later label is not
        looked for, in any message."""
        starts = cores(text)
        spots = [len(text) - len(x) for x in starts]
        shorter = [ends(x) for x in starts]
        whole = [(a, x, False) for a, x in zip(spots, starts, strict=True)]
        for k in range(max(map(len, shorter))):
            whole += [(a, c[k], True) for a, c in zip(spots, shorter, strict=True) if len(c) > k]
        tries = [
            (opening(text, a, x), x, timed)
            for i, (a, x, timed) in enumerate(whole)
            if not i or several(x)
        ]
        nets = [(at, x) for at, x, timed in tries if not timed]
        out: dict[str, str] = {}
        cut: dict[str, int] = {}  # held but for a number, and where in the part those words start
        behind: dict[str, int] = {}  # and those that hold words from there behind another number
        core = text
        for k, (at, said, timed) in enumerate(tries):
            for a, x, _ in tries[:k]:
                if a < at:
                    for i in self.counts.numbered(x, at - a):
                        cut[i] = min(a, cut.get(i, a))
            if any(words(text[x:at]) for x in cut.values()):
                continue
            front = number_in_front(text, at)
            for i in self.counts.holding(said, cut=True):
                how = self._as_written(i, said, timed, front)
                if how in ("cut", "behind"):
                    cut[i] = min(at, cut.get(i, at))
                    if how == "behind":
                        behind.setdefault(i, at)
                elif how:
                    out[i] = how
            if out:
                core = said
                nets += [(at, said)] if timed else []
                break
        fullest = min(cut.values(), default=len(text))
        if not out:  # one that holds more of the part leaves out those that hold less of it
            cut = {i: at for i, at in cut.items() if at == fullest}
        nets = [(at, net) for at, net in nets if at <= fullest]
        holding = [(at, self.counts.holding(net), net) for at, net in nets]
        same = [
            (at, {i for i in there if at < behind.get(i, at + 1) and self._signs(i, net)})
            for at, there, net in holding
        ]
        every = [(at, there) for at, there, _ in holding]
        # a cut after marks alone is one of the whole part
        every += [(at if words(text[:at]) else 0, {i}) for i, at in cut.items()]
        loose = {i for _, there in same for i in there if i not in out}
        near = {i for _, there in every for i in there if i not in out} - loose
        by = same if loose else every
        first = nets[0][0] if nets else 0
        compared = {i for i, at in behind.items() if at == cut.get(i)}
        rest = (loose or near) - compared - {i for at, there in by for i in there if at <= first}
        before = next((text[:at].strip() for at, there in by if there & rest), "")
        out |= dict.fromkeys(sorted(loose), "loose") | dict.fromkeys(sorted(near), "near")
        return Look(out, core, before)

    def _signs(self, record: str, net: str) -> bool:
        return same_signs(self.facts.recs[record].words, net)

    def _as_written(self, record: str, said: str, last: bool, front: str) -> str:
        """How a message holds these words: "exact", "tolerant", "cut" where it does only by
        cutting a number of its own short, "behind" where it does only behind another number than
        the one in front of them, or "" for not as they are written."""
        short = ""
        for shape in shapes(said):
            pieces = [x.strip() for x in CUT.split(shape) if words(x)]
            for how in ("exact", "tolerant") if pieces else ():
                exact = how == "exact"
                if self._in_order(record, pieces, exact, last, front=front):
                    return how
                if not self._in_order(record, pieces, exact, front=front) and self._in_order(
                    record, pieces, exact, any_number=True
                ):
                    short = "behind" if self._in_order(record, pieces, exact) else "cut"
        return short

    def _in_order(
        self,
        record: str,
        pieces: list[str],
        exact: bool,
        last: bool = False,
        any_number: bool = False,
        front: str = "",
    ) -> bool:
        """Whether a message, in one of its texts, holds these pieces in order."""
        texts = texts_in(self.facts.recs[record].words)
        return any(in_order(x, pieces, exact, last, any_number, front) for x in texts)

    def every(self, p: Part) -> set[str]:
        """Every message the words a part was matched on are in, matched the same way."""
        m = p.matches[0]
        pieces = [p.text[a:b] for a, b in m.parts]
        timed = bool(words(p.text[m.parts[-1][1] :]))
        exact = m.method == "exact"
        there = self.counts.holding(" … ".join(pieces))
        front = number_in_front(p.text, m.parts[0][0])
        return {i for i in there if self._in_order(i, pieces, exact, timed, front=front)}

    def exact(self, m: Match, p: Part) -> str:
        """What is wrong with a match, from the two texts alone; "" for nothing."""
        f = self.facts.recs.get(m.record)
        if f is None or (f.source, f.locator) != (m.source, m.locator):
            return "a match on a record the case does not hold there"
        if m.method == "transliteration":
            return "a match between two alphabets, which this tracer does not read"
        if text_of(f.words, m.spans) == (0, 0):
            return "a match on words of two texts"
        for (a, b), (c, d) in zip(m.parts, m.spans, strict=True):
            x, y = p.text[a:b], f.words[c:d]
            if x != y if m.method == "exact" else level(x) != level(y):
                return f"marked {y!r} for {x!r}"
            for text, i, j in ((f.words, c, d), (p.text, a, b)):
                if re.match(r"\w\w", text[max(0, i - 1) : i + 1]) and i:
                    return f"{text[i:j]!r} starts inside a word"
                if re.match(r"\w\w", text[j - 1 : j + 1]):
                    return f"{text[i:j]!r} ends inside a word"
            at, end = text_of(f.words, m.spans)
            if cuts(f.words[at:end], c - at, d - at):
                return f"{y!r} cuts a number of the message short"
        return ""


def party(ident: str, app: str = "") -> str:
    """An identifier as it is compared across sources: a phone number by its digits, a Skype id
    without the "8:" Skype may write before it."""
    head = ident.split("@")[0] if ident.endswith("whatsapp.net") else ident
    if re.fullmatch(r"\+?[\d\s().-]{7,}", head):
        return "tel:" + re.sub(r"\D", "", head)
    if app.casefold().startswith("skype"):
        ident = ident.strip().removeprefix("8:")
    return "id:" + ident.strip().lstrip("@").casefold()


def unit_of(ex: Pasted) -> str:
    return "line" if ex.split == "line" else "paragraph"

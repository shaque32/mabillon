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
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property

from eval.fidelity.case_facts import Fact, Facts
from eval.fidelity.check_counts import Counts, words
from eval.fidelity.near_misses import texts_in
from eval.fidelity.signs import same_signs, text_of

MATCHER = "1.1.1"  # the matcher whose results are current; an older one's are due a search
AROUND = 20  # messages shown on each side of a match
RELATED = 40  # messages shown of a related conversation
LABEL = 120  # a name or time printed in front ends within this many characters
FEW = 4  # words of a name printed on a line of its own

_MONTH = (
    "(?:january|february|march|april|may|june|july|august|september|october|november|december"
    r"|(?:jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\.?)"
)
_ZONE = r"(?:(?:utc|gmt)(?: ?[+−-]\d{1,2}(?::?\d{2})?)?|[ecmp][sd]t)"
_CLOCK = re.compile(
    rf"(?<![\w:])\d{{1,2}}(?::\d{{2}}){{1,2}}(?![\d:])(?:\s?[ap]\.?m\b\.?)?(?:\s?\(?{_ZONE}\b\)?)?",
    re.IGNORECASE,
)
_DATE = re.compile(
    rf"(?<!\w)(?:\d{{1,4}}([/.-])\d{{1,2}}\1\d{{2,4}}|{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+"
    rf"\d{{4}})?|\d{{1,2}}\s+{_MONTH}(?:,?\s+\d{{4}})?)(?!\w)",
    re.IGNORECASE,
)
_DAY = (
    r"\b(?:mon(?:day)?|tues?(?:day)?|wed(?:nesday|nes)?|thu(?:rsday|rs)?|fri(?:day)?"
    r"|sat(?:urday|ur)?|sun(?:day)?|today|yesterday)\b"
)
_SPACE = r"[\s,.()\[\]|·•–—-]*"
_AT = "\x00"  # where a time stood
_LABEL_END = re.compile(r"[:\])>|]\s+|\s[-–—]\s+")
_CUT = re.compile(r"\[\s*(?:…|\.\s?\.\s?\.)\s*\]|…|\.(?:\s?\.){2,}")
_CYRILLIC = re.compile(r"[\u0400-\u04ff]")
_SAME = {
    **dict.fromkeys("‘’‚‛′`´ʼ", "'"),
    **dict.fromkeys("“”„‟«»″", '"'),
    **dict.fromkeys("‐‑‒–—―−", "-"),
}
_PAIRS = frozenset(('""', "“”", "„“", "«»", "''", "‘’"))
_UNSEEN = frozenset([0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0xAD, *range(0xFE00, 0xFE10)])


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


def without_times(text: str, days: bool = False) -> str:
    """The text without its times and dates. A day goes when it stands beside one at the start or
    the end of the text, where it is printed with it; days: every day goes."""
    text = _DATE.sub(_AT, _CLOCK.sub(_AT, text))
    if days:
        text = re.sub(_DAY, " ", text, flags=re.IGNORECASE)
    else:
        edge = _SPACE.replace(r"\s", r"\s\x00")
        text = re.sub(rf"^({edge}){_DAY}(?={_SPACE}{_AT})", r"\1", text, flags=re.IGNORECASE)
        text = re.sub(rf"({_AT}{_SPACE}){_DAY}(?={_SPACE}$)", r"\1", text, flags=re.IGNORECASE)
    return text.replace(_AT, " ")


def plain_marks(text: str) -> str:
    return "".join(_SAME.get(c, c) for c in text if ord(c) not in _UNSEEN)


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


def _unwrapped(text: str) -> str:
    text = text.strip()
    while len(text) > 1 and text[0] + text[-1] in _PAIRS:
        text = text[1:-1].strip()
    return text


def shapes(text: str) -> list[str]:
    """A part's words as a message may hold them: without the quotation marks around them, then
    without each mark that closes them, up to a space."""
    text = _unwrapped(text)
    out = [text]
    while text and text[-1] in ".,;:!?":
        text = text[:-1]
        out.append(_unwrapped(text))
    return out


def _edges(piece: str) -> str:
    """A pattern for a piece that does not start or end inside a word."""
    before = r"(?<!\w)" if re.match(r"\w", piece) else ""
    return before + re.escape(piece) + (r"(?!\w)" if re.search(r"\w$", piece) else "")


def level(text: str) -> str:
    """A text as it is compared: spacing, letter case and the shape of its marks aside."""
    text = unicodedata.normalize("NFKC", plain_marks(text)).casefold().replace("ё", "е")
    return " ".join(plain_marks(text).split())


class CaseExhibits:
    def __init__(self, facts: Facts, counts: Counts) -> None:
        self.facts, self.counts = facts, counts
        c = facts.db
        self.all: list[Pasted] = []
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
        ends = [m.end() for m in _LABEL_END.finditer(near)]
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
    def changed(ex: Pasted) -> str:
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
        if ex.parts and [(p.number, p.text) for p in ex.parts] != [*enumerate(parts, 1)]:
            return f"{len(ex.parts)} parts stored that are not the {len(parts)} it splits into"
        return ""

    def due(self, ex: Pasted) -> str:
        """Why an exhibit is to be searched again."""
        if not ex.parts:
            return "This exhibit has not been searched yet."
        if any(p.matcher != MATCHER for p in ex.parts):
            return "It was searched with an older matcher version."
        if set(ex.parts[0].sources) != {f.source for f in self._messages}:
            return "Sources were imported or removed after it was searched."
        return ""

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

    def in_front(self, p: Part) -> str:
        """What a part prints in front of the words that some of those messages hold, where it is
        more than a time and a name of the case."""
        same = self.reworded(p)
        rest = {i for i in same if not self._loosely(i, p.text)}
        for core in self.cores(p.text)[1:]:
            if len(words(core)) > 1 and any(self._loosely(i, core) for i in rest):
                # up to the words, so with a quotation mark that opens them
                at = p.text.index(_unwrapped(core), len(p.text) - len(core))
                before = p.text[:at].strip()
                left = without_times(before, days=True)
                return before if words(left) and not self.is_name(left, sure=True) else ""
        return ""

    def found(self, ex: Pasted) -> tuple[int, int]:
        """How many quoted messages were found, of how many."""
        held = [p for p in ex.parts if not self.aside(p)]
        return sum(bool(p.matches) for p in held), len(held)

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

    def cores(self, text: str) -> list[str]:
        """The words a part may quote: all of it, what follows each label it starts with, and
        each of those without the times after it."""
        starts = [0, *(m.end() for m in _LABEL_END.finditer(text[:LABEL]))]
        for m in re.finditer("\n", text[:LABEL]):
            above = text[: m.start()]
            named = [w for w in without_times(above, days=True).split() if words(w)]
            small = any(w.lstrip("([{<\"'“‘«*•·-–—")[:1].islower() for w in named)
            if (_CLOCK.search(above) or _DATE.search(above)) and len(named) <= FEW and not small:
                starts.append(m.end())
        return [text[a:] for a in sorted(set(starts))]

    def ends(self, text: str) -> list[str]:
        """A text without the time or times printed at its end, one less each."""
        out: list[str] = []
        shut = _CLOCK.sub(lambda m: "\x01" * len(m[0]), text)
        timed, end = False, len(text)
        spots = [(*m.span(), True) for m in _CLOCK.finditer(text)]
        spots += [(*m.span(), False) for m in _DATE.finditer(shut)]
        for a, b, clock in sorted(spots, reverse=True):
            if words(text[b:end]):
                break
            timed, end = timed or clock, a
            if timed:
                out.append(text[:a].rstrip(" \t\r\n\f\v([|·•-–—"))
        return out

    def held(self, text: str) -> tuple[dict[str, str], str]:
        """The messages holding a part's words, each with how: "exact" or "tolerant" as they are
        written, "loose", with other punctuation between them, or "near", with another symbol or
        number too ("$500" and "€500"). As written, all of the part is
        looked for, then what follows each label, then the same without a time printed after it,
        which a message holds only at its end; the first of these that any message holds, which is
        returned too."""
        starts = self.cores(text)
        tries = [(x, False) for i, x in enumerate(starts) if not i or len(words(x)) > 1]
        cuts = [self.ends(x) for x in starts]
        for k in range(max(map(len, cuts))):
            tries += [(c[k], True) for c in cuts if len(c) > k and len(words(c[k])) > 1]
        out: dict[str, str] = {}
        core = text
        nets = [x for x, timed in tries if not timed]
        for said, timed in tries:
            for i in self.counts.holding(said):
                if (how := self._as_written(i, said, timed)) != "loose":
                    out[i] = how
            if out:
                core = said
                nets += [said] if timed else []
                break
        other = {i: net for net in reversed(nets) for i in self.counts.holding(net) if i not in out}
        for i in other:
            same = any(self._loosely(i, net) for net in nets)
            out[i] = "loose" if same else "near"
        return out, core

    def _loosely(self, record: str, net: str) -> bool:
        return record in self.counts.holding(net) and same_signs(self.facts.recs[record].words, net)

    def _as_written(self, record: str, said: str, last: bool) -> str:
        for shape in shapes(said):
            pieces = [x.strip() for x in _CUT.split(shape) if words(x)]
            if pieces and not (last and not self._closes(record, pieces[-1])):
                for how, read in (("exact", str), ("tolerant", level)):
                    if self._in_order(record, pieces, read):
                        return how
        return "loose"

    def _closes(self, record: str, piece: str) -> bool:
        said = f" {' '.join(words(piece))} "
        return any(run.endswith(said) for run in self.counts.runs[record])

    def _in_order(self, record: str, pieces: list[str], read: Callable[[str], str]) -> bool:
        """Whether a message holds these pieces in order, each from one word's edge to another's."""
        rx = r"[\s\S]*?".join(_edges(p) for p in map(read, pieces))
        texts = texts_in(self.facts.recs[record].words)
        return any(re.search(rx, read(x)) for x in texts)

    def every(self, p: Part) -> set[str]:
        """Every message the words a part was matched on are in, matched the same way."""
        m = p.matches[0]
        pieces = [p.text[a:b] for a, b in m.parts]
        timed = bool(words(p.text[m.parts[-1][1] :]))
        read = str if m.method == "exact" else level
        return {
            i
            for i in self.counts.holding(" … ".join(pieces))
            if self._in_order(i, pieces, read) and (not timed or self._closes(i, pieces[-1]))
        }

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

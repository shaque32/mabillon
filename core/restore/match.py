"""Find a quoted exhibit message in the extraction, and verify every match by code.

No model takes part. For one excerpt (one quoted message from the exhibit):

1. Cores. The excerpt as pasted, then, if that finds nothing, the text after a label the
   exhibit printed in front of the message ("3/12/2026 4:15 PM PETROV: ..."), then each of those
   without a closing period, comma or other sentence mark. A label may also be the line or lines
   above the message, when they hold only a time or date and a name ("Petrov 8:03 PM"). Last, the
   same without a time printed after the message ("... by friday 8:03 PM"), which counts only
   where the phone's message ends too. Wrapping quotation marks and leading or
   trailing ellipses are set aside. A core found after a label must still be at least two words.
2. Methods, in order: exact (character for character), tolerant, then transliteration
   (core/restore/fold.py). The first core and method that finds anything decides the excerpt.
3. An ellipsis inside a core means the exhibit left words out. Each piece must be found, in order,
   in the same message; the words between the pieces are what the exhibit omitted.
4. Every match is re-verified from the stored message body before it is returned: the paired
   spans are compared again under the method's own rule, they must start and end on word
   boundaries, and a transliteration match needs one side written in Cyrillic. A match that fails
   is dropped and counted, never shown.

Message bodies are the only text searched. Translations, attachments, call logs, contacts and
images are not.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import NamedTuple

from core.contracts import MatchMethod, SourceRef
from core.enrich.records import TEXTS_APART
from core.restore.fold import even_variants, fold, folded_text, has_cyrillic

# 1.1.0: a name and time printed on the lines above a message, and a time printed after it, are
# set aside like a label in front of it.
# 1.1.1: a record that writes two texts is stored with both (TEXTS_APART), and each is searched on
# its own.
MATCHER_VERSION = "1.1.1"
MAX_MATCHES = 25  # per excerpt; more than this and the text is too common to place
LABEL_SCAN = 120  # a printed label (time, sender) is looked for in this many leading characters

METHODS = (MatchMethod.EXACT, MatchMethod.TOLERANT, MatchMethod.TRANSLITERATION)
_LEVEL = {MatchMethod.TOLERANT: "tolerant", MatchMethod.TRANSLITERATION: "transliteration"}

ELLIPSIS_RE = re.compile(r"\[\s*(?:…|\.\s?\.\s?\.)\s*\]|…|\.(?:\s?\.){2,}")
LABEL_END_RE = re.compile(r"[:\]\)>|]\s+|\s[-–—]\s+")
WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
WRAPPERS = (('"', '"'), ("“", "”"), ("„", "“"), ("«", "»"), ("'", "'"), ("‘", "’"))
CLOSING_MARKS = ".,;:!?"

# A time or date as an exhibit prints it beside a message.
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
CLOCK_RE = re.compile(
    r"(?<![\w:])\d{1,2}:\d{2}(?::\d{2})?(?![\d:])(?:\s?[ap]\.?m\b\.?)?"
    r"(?:\s?\(?(?:(?:utc|gmt)(?:\s?[+−-]\d{1,2}(?::?\d{2})?)?|[ecmp][sd]t)\b\)?)?",
    re.IGNORECASE,
)
DATE_RE = re.compile(
    r"(?<!\w)(?:\d{1,4}([/.-])\d{1,2}\1\d{2,4}"
    rf"|{_MONTH}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?"
    rf"|\d{{1,2}}\s+{_MONTH}\.?(?:,?\s+\d{{4}})?)(?!\w)",
    re.IGNORECASE,
)
DAY_RE = re.compile(
    r"\b(?:(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?|today|yesterday)\b",
    re.IGNORECASE,
)
# Beside a time or date (each written as NUL): a day at the start of the text, or at its end.
_GAP = r"[\s,.()\[\]|·•–—-]*"
_DAY_BEFORE_RE = re.compile(rf"^[\0\s,.()\[\]|·•–—-]*{DAY_RE.pattern}(?={_GAP}\0)", re.IGNORECASE)
_DAY_AFTER_RE = re.compile(rf"(?<=\0){_GAP}{DAY_RE.pattern}(?={_GAP}$)", re.IGNORECASE)
LABEL_WORDS = 4  # a name printed with the time is at most this many words


class Body(NamedTuple):
    """One message's text and where it comes from. A large phone has hundreds of thousands, so
    the ref is made only for the ones that are found. A record that writes two texts has a Body
    for each, `at` where it starts in the stored one."""

    record_id: str
    source_id: str
    locator: str
    text: str
    at: int = 0

    @property
    def ref(self) -> SourceRef:
        return SourceRef(source_id=self.source_id, locator=self.locator)


@dataclass(frozen=True)
class Found:
    """One verified place where an excerpt appears. Spans are (start, end) character offsets:
    `spans` in the message body, `excerpt_spans` in the excerpt text, paired one to one."""

    record_id: str
    ref: SourceRef
    method: MatchMethod
    spans: tuple[tuple[int, int], ...]
    excerpt_spans: tuple[tuple[int, int], ...]


@dataclass
class Outcome:
    found: list[Found] = field(default_factory=list)
    total: int = 0  # verified matches before the MAX_MATCHES cap
    dropped: int = 0  # candidate matches that failed verification
    core: tuple[int, int] | None = None  # the part of the excerpt that was searched for, if found


def texts_of(body: str) -> list[tuple[int, int]]:
    """Where each text of a stored body stands: all of it, or each of the two a record wrote."""
    starts, out = 0, []
    for text in body.split(TEXTS_APART):
        out.append((starts, starts + len(text)))
        starts += len(text) + len(TEXTS_APART)
    return out


def around(body: str, spans: Sequence[tuple[int, int]]) -> tuple[str, str]:
    """What stands before and after a match in the text that holds it."""
    held = ((a, b) for a, b in texts_of(body) if a <= spans[0][0] and spans[-1][1] <= b)
    a, b = next(held, (0, len(body)))
    return body[a : spans[0][0]], body[spans[-1][1] : b]


# ---------------------------------------------------------------- the excerpt side


def _word_char(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _trim(text: str, a: int, b: int) -> tuple[int, int]:
    while a < b and text[a].isspace():
        a += 1
    while b > a and text[b - 1].isspace():
        b -= 1
    return a, b


def _unwrap(text: str, a: int, b: int) -> tuple[int, int]:
    a, b = _trim(text, a, b)
    changed = True
    while changed and b - a >= 2:
        changed = False
        for left, right in WRAPPERS:
            if text[a] == left and text[b - 1] == right:
                a, b = _trim(text, a + 1, b - 1)
                changed = True
                break
    return a, b


def segments(text: str, a: int, b: int) -> list[tuple[int, int]]:
    """The pieces of text[a:b] between ellipses, trimmed; pieces with no letter or digit go."""
    out: list[tuple[int, int]] = []
    pos = a
    for m in ELLIPSIS_RE.finditer(text, a, b):
        out.append(_trim(text, pos, m.start()))
        pos = m.end()
    out.append(_trim(text, pos, b))
    return [(x, y) for x, y in out if any(ch.isalnum() for ch in text[x:y])]


def without_times(text: str, days: bool = False) -> str:
    """The text without the times and dates in it. A day goes with a time or date it is printed
    beside, at the start or the end of the text: anywhere else it may be a word of the message
    ("Friday confirmed", "paid today 8:03 PM"). With days, every day goes."""
    text = DATE_RE.sub("\0", CLOCK_RE.sub("\0", text))
    text = DAY_RE.sub(" ", text) if days else _DAY_AFTER_RE.sub("", _DAY_BEFORE_RE.sub("", text))
    return text.replace("\0", " ")


def _time_only(text: str) -> bool:
    return not WORD_RE.search(DATE_RE.sub(" ", CLOCK_RE.sub(" ", text)))


def _printed_above(text: str) -> bool:
    """The text above a message is only what a phone's screen prints there: a time or date and,
    at most, a name. A word in lower case is a sentence's, not a name's (a handle has its @).
    A short sentence in capitals still passes, so a match says when what was set aside is no name
    the case holds (core/restore/store.py, Tally.unsure)."""
    if not (CLOCK_RE.search(text) or DATE_RE.search(text)):
        return False
    rest = [w for w in without_times(text, days=True).split() if WORD_RE.search(w)]
    first = (w.lstrip("([{<\"'“‘«*•·-–—") for w in rest)
    return len(rest) <= LABEL_WORDS and not any(w[:1].islower() for w in first)


def _label_ends(excerpt: str) -> list[int]:
    """Where the words may start after what the exhibit printed in front of or above them."""
    stop = min(len(excerpt), LABEL_SCAN)
    ends = {m.end() for m in LABEL_END_RE.finditer(excerpt, 0, stop)}
    for m in re.finditer(r"\n", excerpt[:stop]):
        if _printed_above(excerpt[: m.start()]):
            ends.add(m.end())
    return sorted(ends)


def _time_starts(excerpt: str) -> list[int]:
    """Where the times and dates printed after the message may start, the last first. A date with
    no time is not one: it is more often the message's own word."""
    clocks = [m.span() for m in CLOCK_RE.finditer(excerpt)]
    blanked = CLOCK_RE.sub(lambda m: "\0" * len(m.group()), excerpt)
    dates = [m.span() for m in DATE_RE.finditer(blanked)]
    starts: list[int] = []
    end, timed = len(excerpt), False
    for a, b in sorted((*clocks, *dates), reverse=True):
        if WORD_RE.search(excerpt, b, end):
            break
        timed = timed or (a, b) in clocks
        if timed:
            starts.append(a)
        end = a
    return starts


def core_groups(excerpt: str, times: bool = False) -> list[list[tuple[int, int]]]:
    """Candidate parts of the excerpt to search for, the fullest first, grouped by where they
    start (the excerpt as pasted, then after each printed label): each group holds the part with
    and without its closing marks. With times, the same groups without a time printed after the
    message come last."""
    starts = [0, *_label_ends(excerpt)]
    stops = [len(excerpt), *(_time_starts(excerpt) if times else ())]
    seen: list[tuple[int, int]] = []
    groups: list[list[tuple[int, int]]] = []
    for s, stop in ((s, stop) for stop in stops for s in starts if s < stop):
        cut = s > 0 or stop < len(excerpt)
        if stop < len(excerpt):  # and the mark that set the time apart: "(8:03 PM)", "- 8:03 PM"
            stop = s + len(excerpt[s:stop].rstrip(" \t\r\n\f\v([|·•-–—"))
        a, b = _unwrap(excerpt, s, stop)
        if cut and len(WORD_RE.findall(excerpt[a:b])) < 2:
            continue
        variants = [(a, b)]
        while b > a and excerpt[b - 1] in CLOSING_MARKS:
            b -= 1
            a2, b2 = _unwrap(excerpt, a, b)
            variants.append((a2, b2))
        group = []
        for v in variants:
            if v not in seen and segments(excerpt, *v):
                seen.append(v)
                group.append(v)
        if group:
            groups.append(group)
    return groups


def cores(excerpt: str) -> list[tuple[int, int]]:
    """Candidate parts of the excerpt to search for, the fullest first."""
    return [c for group in core_groups(excerpt, times=True) for c in group]


# ---------------------------------------------------------------- the search


def _aligned(hay: str, i: int, j: int) -> bool:
    left_ok = i == 0 or not (_word_char(hay[i - 1]) and _word_char(hay[i]))
    right_ok = j == len(hay) or not (_word_char(hay[j]) and _word_char(hay[j - 1]))
    return left_ok and right_ok


def _find_aligned(needle: str, hay: str, start: int) -> int:
    i = hay.find(needle, start)
    while i != -1:
        if _aligned(hay, i, i + len(needle)):
            return i
        i = hay.find(needle, i + 1)
    return -1


def _find_in_order(
    needles: Sequence[str], hay: str, last: bool = False
) -> list[tuple[int, int]] | None:
    """Leftmost word-aligned placement of each needle, in order, not overlapping. With last, the
    final needle is placed where it occurs last."""
    spans: list[tuple[int, int]] = []
    pos = 0
    for n in needles:
        i = _find_aligned(n, hay, pos)
        if i == -1:
            return None
        spans.append((i, i + len(n)))
        pos = i + len(n)
    if last:
        n, (at, _) = needles[-1], spans[-1]
        i = hay.rfind(n)
        while i > at and not _aligned(hay, i, i + len(n)):
            i = hay.rfind(n, 0, i + len(n) - 1)
        if i > at:
            spans[-1] = (i, i + len(n))
    return spans


class Index:
    """Every message body in the case, with folded texts made once and reused per excerpt. Only
    the text is kept: the map back to the original characters is made for a message that holds
    the excerpt, when it is found."""

    def __init__(self, bodies: Iterable[Body]) -> None:
        whole = list(bodies)
        self.bodies = [
            b if len(places) == 1 else b._replace(text=b.text[x:y], at=x)
            for b in whole
            for places in (texts_of(b.text),)
            for x, y in places
        ]
        self._folded: dict[str, list[str]] = {}
        self._cyrillic: bool | None = None
        self._whole = whole
        self._texts: dict[str, str] | None = None

    @property
    def texts(self) -> dict[str, str]:
        """Record id -> stored body, for re-verifying matches; made once per index."""
        if self._texts is None:
            self._texts = {b.record_id: b.text for b in self._whole}
        return self._texts

    @property
    def any_cyrillic(self) -> bool:
        """Some message is written (partly) in Cyrillic."""
        if self._cyrillic is None:
            self._cyrillic = any(has_cyrillic(b.text) for b in self.bodies)
        return self._cyrillic

    @classmethod
    def from_db(cls, conn: sqlite3.Connection) -> Index:
        rows = conn.execute(
            "SELECT id, source_id, locator, body FROM messages ORDER BY source_id, ts_utc, id"
        )
        return cls(Body(*r) for r in rows)

    def folded(self, level: str) -> list[str]:
        """Every body's folded text, in the order of `bodies`. In memory only, never stored."""
        if level not in self._folded:
            if level == "transliteration":
                self._folded[level] = [
                    even_variants(t) if b.text.isascii() else folded_text(b.text, level)
                    for b, t in zip(self.bodies, self.folded("tolerant"), strict=True)
                ]
            else:
                self._folded[level] = [folded_text(b.text) for b in self.bodies]
        return self._folded[level]

    def search(self, excerpt: str, method: MatchMethod, segs: list[tuple[int, int]]) -> list[Found]:
        out: list[Found] = []
        # a time was set aside after these words, so they count only at a message's end (verify)
        last = WORD_RE.search(excerpt, segs[-1][1]) is not None
        if method is MatchMethod.EXACT:
            needles = [excerpt[a:b] for a, b in segs]
            for body in self.bodies:
                if needles[0] not in body.text:
                    continue
                spans = _find_in_order(needles, body.text, last)
                if spans:
                    out.append(
                        Found(body.record_id, body.ref, method, _in(body, spans), tuple(segs))
                    )
            return out
        level = _LEVEL[method]
        cyrillic_excerpt = any(has_cyrillic(excerpt[a:b]) for a, b in segs)
        if method is MatchMethod.TRANSLITERATION and not (cyrillic_excerpt or self.any_cyrillic):
            return out  # no Cyrillic on either side: nothing can count as a transliteration
        needles = [fold(excerpt[a:b], level).text for a, b in segs]  # type: ignore[arg-type]
        if not all(needles):
            return out
        for body, text in zip(self.bodies, self.folded(level), strict=True):
            if needles[0] not in text:
                continue
            if method is MatchMethod.TRANSLITERATION and not (
                cyrillic_excerpt or has_cyrillic(body.text)
            ):
                continue  # same script on both sides: not a transliteration
            f = fold(body.text, level)  # type: ignore[arg-type]
            spans = _find_in_order(needles, f.text, last)
            if spans:
                mapped = _in(body, [f.span(i, j) for i, j in spans])
                out.append(Found(body.record_id, body.ref, method, mapped, tuple(segs)))
        return out

    def body_text(self, record_id: str) -> str | None:
        return self.texts.get(record_id)


def _in(body: Body, spans: Sequence[tuple[int, int]]) -> tuple[tuple[int, int], ...]:
    """The spans of a text as they stand in the stored body."""
    return tuple((a + body.at, b + body.at) for a, b in spans)


def _rather(new: Found, held: Found, body: str) -> bool:
    """Whether to keep `new` over the match already held in the same record: only of a record of
    two texts, where the words are the whole of one and only a part of the other."""

    def whole(m: Found) -> bool:
        return not any(ch.isalnum() for t in around(body, m.spans) for ch in t)

    return len(texts_of(body)) > 1 and whole(new) and not whole(held)


def find(excerpt: str, index: Index) -> Outcome:
    """Search for one excerpt. Only verified matches are returned."""
    texts = index.texts
    for core in cores(excerpt):
        segs = segments(excerpt, *core)
        for method in METHODS:
            candidates = index.search(excerpt, method, segs)
            if not candidates:
                continue
            good = [c for c in candidates if verify(excerpt, texts[c.record_id], c)]
            if not good:
                continue
            dropped = len(candidates) - len(good)
            # one place in a record, whichever of its texts holds the words
            one: dict[str, Found] = {}
            for c in good:
                held = one.setdefault(c.record_id, c)
                if _rather(c, held, texts[c.record_id]):
                    one[c.record_id] = c
            good = list(one.values())
            return Outcome(
                found=good[:MAX_MATCHES],
                total=len(good),
                dropped=dropped,
                core=core,
            )
    return Outcome()


def find_every(excerpt: str, index: Index, times: bool = False) -> Outcome:
    """Every message the excerpt is verified in, for a caller that must not guess which one is
    meant (core/selection/picks.py). As in find, the first starting point that finds anything
    decides (the excerpt as pasted, then after a printed label), but there every part, with and
    without its closing marks, is searched with every method. Each message is returned once,
    with its first match: the fullest part, the strictest method. times: as in core_groups, for
    an exhibit's message, never for words a document quotes."""
    texts = index.texts
    for group in core_groups(excerpt, times):
        best: dict[str, Found] = {}
        dropped = 0
        decided: tuple[int, int] | None = None
        for core in group:
            segs = segments(excerpt, *core)
            for method in METHODS:
                candidates = index.search(excerpt, method, segs)
                good = [c for c in candidates if verify(excerpt, texts[c.record_id], c)]
                dropped += len(candidates) - len(good)
                if good and decided is None:
                    decided = core
                for c in good:
                    held = best.setdefault(c.record_id, c)
                    if _rather(c, held, texts[c.record_id]):
                        best[c.record_id] = c
        if best:
            found = list(best.values())
            return Outcome(found=found, total=len(found), dropped=dropped, core=decided)
    return Outcome()


# ---------------------------------------------------------------- verification


def _valid_spans(spans: Sequence[tuple[int, int]], length: int) -> bool:
    prev = 0
    for a, b in spans:
        if a < prev or b <= a or b > length:
            return False
        prev = b
    return True


def verify(excerpt: str, body: str, m: Found) -> bool:
    """Re-check a match against the stored text, independently of how it was found."""
    if not m.spans or len(m.spans) != len(m.excerpt_spans):
        return False
    if not _valid_spans(m.spans, len(body)) or not _valid_spans(m.excerpt_spans, len(excerpt)):
        return False
    if not any(a <= m.spans[0][0] and m.spans[-1][1] <= b for a, b in texts_of(body)):
        return False  # words of two texts are no quotation of either
    after = excerpt[m.excerpt_spans[-1][1] :]
    if WORD_RE.search(after) and not (
        _time_only(after) and not WORD_RE.search(around(body, m.spans)[1])
    ):
        return False  # only a printed time may be set aside there, and only at the message's end
    for (a, b), (c, d) in zip(m.excerpt_spans, m.spans, strict=True):
        x, y = excerpt[a:b], body[c:d]
        if not any(ch.isalnum() for ch in x) or not _aligned(body, c, d):
            return False
        if m.method is MatchMethod.EXACT:
            ok = x == y
        elif m.method is MatchMethod.TOLERANT:
            ok = fold(x).text == fold(y).text
        elif m.method is MatchMethod.TRANSLITERATION:
            ok = (has_cyrillic(x) or has_cyrillic(y)) and (
                fold(x, "transliteration").text == fold(y, "transliteration").text
            )
        else:
            ok = False
        if not ok:
            return False
    return True


def omitted(body: str, spans: Sequence[tuple[int, int]]) -> list[str]:
    """The message text between consecutive matched pieces: what the exhibit left out."""
    return [body[spans[i][1] : spans[i + 1][0]] for i in range(len(spans) - 1)]

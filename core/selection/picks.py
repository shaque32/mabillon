"""What the government picked out of the extraction, found by code. No model is involved.

Three kinds of pick:
- document: words a government-document paragraph puts in quotation marks ("..." or “...”),
  found in message bodies with the Context Restore matcher (core/restore/match.py: exact,
  tolerant and transliteration, every match re-verified against the stored body). Line breaks
  inside the quotation marks are read as spaces, because a PDF wraps lines where the quoted
  message had none. Quoted words that are a name in the case (a contact, an account's
  identifier or display name, a thread title, a person), fewer than two words, or marks with no
  letter or digit are not looked up, and the screen lists them as not looked up. A message whose
  whole text is such a quote may still be the one quoted, so it is kept as a hit.
- exhibit: each quoted message of an exhibit the expert pasted (Context Restore's excerpts),
  looked up again the same way, so every match is known and not only the ones Context Restore
  keeps.
- tag: messages a report marks with an examiner tag (messages.bookmarked = 1).

Placing a quote fails closed. Its words are looked for with every method of the matcher, not only
the first that finds something, and also as the same words with any punctuation between them
(Lookup.loose), or with other symbols or numbers ("$500" and "€500", Lookup.near), which is never
called other punctuation. It is placed only when every message they are found in is one message: a
single message, or copies of it on different sources (same_message), at most MAX_PLACES of them.
Otherwise Mabillon does not decide which message the document means and says how often the words
were found. Every message the words were found in is kept (Lookup.hits), so a message that may be
the one quoted is never counted as left out.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from itertools import combinations
from typing import NamedTuple
from weakref import WeakKeyDictionary

from core.contracts import MatchMethod
from core.enrich.local_time import parse_utc
from core.enrich.records import TEXTS_APART
from core.identity.aliases import KEY_MARK as ALIAS_MARK
from core.identity.aliases import key as alias_key
from core.identity.aliases import stored as stored_aliases
from core.restore.fold import fold
from core.restore.match import (
    LONG_NUMBER,
    NUMBER,
    WORD_RE,
    Found,
    Index,
    Outcome,
    between_groups,
    core_groups,
    digits_at,
    find_every,
    numbers_in,
    segments,
    spaced_thousands,
    word_endings,
)
from core.restore.store import load_excerpts, load_exhibits, tally
from core.selection.parties import Chats, Who, told_apart
from core.usable_time import UsableTimes

MIN_WORDS = 2  # a single quoted word is a term or a name, not a quoted message
SHORT_WORDS = 6  # a quote not looked up is still matched to messages of at most this many words
MAX_PLACES = 4  # one message seen on more sources than this is not plausible; too common
COPY_WINDOW = timedelta(minutes=2)  # copies of one message on two phones, sent and received

# A text's words, numbers and symbols, for telling other punctuation from another meaning.
_FACE = r"(?<!\w)[:;=][-']?[()]"  # ":)" and ":("
_PART_RE = re.compile(rf"{NUMBER}|[^\W_]+(?:(?<=\d)[.,:/\u2044]\d[^\W_]*)*|{_FACE}|[^\w\s]")
_DASH_INSIDE_RE = re.compile(r"(?<=\w)-(?=\d)")

QUOTE_RE = re.compile(r"\"([^\"]+)\"|“([^”]+)”")


@dataclass(frozen=True)
class Place:
    """One message a pick lands on."""

    record_id: str
    thread_id: str
    spans: tuple[tuple[int, int], ...] = ()  # the picked words in the message body; () for a tag
    method: MatchMethod | None = None  # how the words were found; None for a tag


@dataclass(frozen=True)
class Lookup:
    """One quote (a paragraph's quoted words, or one quoted message of an exhibit) and where
    code found it."""

    text: str  # as printed, line breaks read as spaces
    seq: int  # position in its paragraph or exhibit, from 1
    places: tuple[Place, ...] = ()  # one message, or its copies on other sources
    found: int = 0  # messages the matcher found the words in, in the whole case
    loose: int = 0  # more messages holding the same words with different punctuation
    near: int = 0  # more messages holding the same words, but other symbols or numbers
    # text in front of those words that some of these messages do not hold: of the loose ones, or
    # of the near ones where there are no loose ones
    before: str = ""
    skipped: str | None = None  # why the words were not looked up
    beside: bool = False  # what an exhibit prints beside a message, not counted as quoted
    part: bool = False  # only the words after a colon or dash were found, not the whole quote
    cut_part: int = 0  # messages holding only those words, and with another number (not found)
    span: tuple[int, int] | None = None  # in the paragraph text, quotation marks excluded
    hits: tuple[str, ...] = ()  # every message the words were found in, placed or not
    reworded: tuple[str, ...] = ()  # those of them that differ only in punctuation (loose)


@dataclass(frozen=True)
class Facts:
    """What decides whether two messages are copies of one message."""

    id: str
    thread_id: str
    source_id: str
    texts: frozenset[str]  # whitespace folded; two for a record that writes two
    utc: datetime | None
    who: Who | None = None  # who it is between; None where that was not read


def paragraph_quotes(text: str) -> list[tuple[int, int, str]]:
    """(start, end, words) for each pair of quotation marks in a paragraph, in reading order."""
    out = []
    for m in QUOTE_RE.finditer(text):
        g = 1 if m.group(1) is not None else 2
        words = " ".join(m.group(g).split())
        if words:
            out.append((m.start(g), m.end(g), words))
    return out


def _key(text: str) -> str:
    return " ".join(text.split()).strip().lstrip("@").casefold()


def case_names(conn: sqlite3.Connection) -> set[str]:
    """Every name a quote may just be: contacts, account identifiers and display names, thread
    titles, persons and the other names the expert gave them, compared ignoring case, spacing
    and a leading '@'."""
    names: set[str] = set()
    for sql in (
        "SELECT name FROM contacts",
        "SELECT identifier FROM accounts",
        "SELECT display_name FROM accounts",
        "SELECT title FROM threads",
        "SELECT name FROM persons",
    ):
        names.update(_key(r[0]) for r in conn.execute(sql) if r[0])
    # A person's other names (#181), also by the alias key, so a quote that writes one in
    # another spelling the alias matcher reads alike ("Big Owen" for "Big-Owen") is a name too.
    for a in stored_aliases(conn):
        names.update({_key(a.alias), ALIAS_MARK + alias_key(a.alias)})
    names.discard("")
    return names


def skip_reason(words: str, names: set[str]) -> str | None:
    """Why quoted words are not looked up in the messages, or None to look them up."""
    if _key(words) in names or ALIAS_MARK + alias_key(words) in names:
        return "a name in the case, not a quoted message"
    n = len(WORD_RE.findall(words))
    if n == 0:
        return "no letters or digits to look up"
    if n < MIN_WORDS:
        return "a single word, too short to place a message"
    return None


def _marks(folded: str) -> str:
    """A text with no letter or digit, as compared: its characters other than spaces, emoji skin
    tones aside (the tolerant fold already drops variation selectors)."""
    return "".join(
        ch for ch in folded if not ch.isspace() and not "\U0001f3fb" <= ch <= "\U0001f3ff"
    )


class _Net(NamedTuple):
    """Where the words from one place in a quote are held."""

    start: int
    same: frozenset[str]  # with the same symbols and numbers, so only the punctuation differs
    every: frozenset[str]


@dataclass
class _Words:
    """Every message of an index by its words (tolerant fold, letter case and marks aside)."""

    seq: list[str]  # per message, ' w1 w2 w3 ', for finding a run of words
    short: dict[tuple[str, ...], list[str]]  # messages of at most SHORT_WORDS words, by words
    marks: dict[str, list[str]]  # messages with no letter or digit, by their marks
    # (quoted words, whole quote or not) -> where the matcher and same_words found them, so a
    # page that shows the same quotes again does not read every message for them again
    looked: dict[tuple[str, bool], tuple[Outcome, tuple[_Net, ...]]] = field(default_factory=dict)
    chats: Chats = field(default_factory=Chats)  # who is in each conversation, once read
    # per message, by its place in the index: its tokens, and where no quote may begin or end
    parts: dict[int, str] = field(default_factory=dict)
    whole: dict[int, tuple[str, dict[int, bool]]] = field(default_factory=dict)


_WORDS: WeakKeyDictionary[Index, _Words] = WeakKeyDictionary()


def _words_of(index: Index) -> _Words:
    w = _WORDS.get(index)
    if w is None:
        w = _Words([], defaultdict(list), defaultdict(list))
        for b, text in zip(index.bodies, index.folded("tolerant"), strict=True):
            words = WORD_RE.findall(text)
            w.seq.append(" " + " ".join(words) + " ")
            if not words:
                if key := _marks(text):
                    w.marks[key].append(b.record_id)
            elif len(words) <= SHORT_WORDS:
                w.short[tuple(words)].append(b.record_id)
        _WORDS[index] = w
    return w


def chats_of(index: Index) -> Chats:
    """The conversations read for the quotes of an index, kept with it."""
    return _words_of(index).chats


def whole_messages(words: str, index: Index) -> tuple[str, ...]:
    """Messages whose whole text is the quoted words, letter case and punctuation aside; for a
    quote with no letter or digit ("?"), messages that are just those marks. A quote that is not
    looked up (a name, a single word, a mark) may still be one of them, so they are never counted
    as left out."""
    folded = fold(words).text
    key = tuple(WORD_RE.findall(folded))
    w = _words_of(index)
    if not key:
        marks = _marks(folded)
        return tuple(sorted(set(w.marks.get(marks, ())))) if marks else ()
    if len(key) > SHORT_WORDS:
        return ()
    return tuple(sorted(set(w.short.get(key, ()))))  # its two texts may read the same


def _tokens(folded: str) -> Iterator[tuple[str, int, int]]:
    """A folded text's words, numbers and symbols (emoji, currency, "+", "%", "&", ":)") in
    order, each with where it is. Every other mark is punctuation and is left out."""
    for m in _PART_RE.finditer(folded):
        part = "".join(m.group().split()).replace("\u2044", "/")
        mark = len(part) == 1 and not part.isalnum()
        if (
            mark
            and part not in "%\u2030\u066a&"
            and unicodedata.category(part) not in ("So", "Sm", "Sc")
        ):
            continue
        at = m.start()
        for piece in _DASH_INSIDE_RE.split(m.group()):  # "555-1234" may be printed "555 1234"
            yield "".join(piece.split()).replace("\u2044", "/"), at, at + len(piece)
            at += len(piece) + 1


def _parts(folded: str) -> str:
    """The tokens of a folded text, ' p1 p2 p3 '."""
    return " " + " ".join(part for part, _a, _b in _tokens(folded)) + " "


def _cuts_a_word(pieces: list[str], text: str) -> bool:
    """The words are in a message's text in order only where a piece begins or ends before the last
    letters of a word of it ("so I can" in "so I can't"): not the same words at all."""
    endings = dict(word_endings(text))
    if not endings:
        return False
    f = fold(text)
    seq, inside = " ", dict[int, bool]()
    for m in WORD_RE.finditer(f.text):
        if f.span(m.start(), m.end())[0] in endings:
            inside[len(seq) - 1] = False
        seq += m.group() + " "
    return not _in_order(pieces, seq, inside)


def _whole_parts(text: str) -> tuple[str, dict[int, bool]]:
    """The tokens of a message's text as _parts gives them, and where in them no quote may begin or
    end: inside a number ("have, 2" is not in "have 2 1/2", nor "have, two" in "have two
    hundred"). True where one may that has seven
    digits or more of the number, as in the matcher (cuts_short)."""
    f = fold(text)
    numbers = (*numbers_in(text), *spaced_thousands(text))
    seq, end = " ", 0
    inside: dict[int, bool] = {}
    for part, a, b in _tokens(f.text):
        start, stop = f.span(a, b)
        if held := [n for n in numbers if n[0] < end and start < n[1]]:
            # the space before this part is within one number
            inside[len(seq) - 1] = all(between_groups(text, start, n) for n in held)
        seq += part + " "
        end = stop
    return seq, inside


_NONE: Mapping[int, bool] = {}


def _may_part(piece: str, long: bool | None, last: bool = False) -> bool:
    """Whether a piece may begin, or with last end, at a place: None where no number is cut."""
    return long is None or (long and digits_at(piece.strip(), last) >= LONG_NUMBER)


def _in_order(pieces: list[str], seq: str, inside: Mapping[int, bool] = _NONE) -> bool:
    pos = 0
    for piece in pieces:
        i = seq.find(piece, pos)
        while i >= 0:
            end = i + len(piece) - 1
            if _may_part(piece, inside.get(i)) and _may_part(piece, inside.get(end), last=True):
                break
            i = seq.find(piece, i + 1)
        if i < 0:
            return False
        pos = i + len(piece) - 1  # its closing space opens the next piece
    return True


def _net(text: str, start: int, end: int, index: Index) -> _Net:
    """Messages holding the text's words in a run, letter case and every mark between the words
    aside; and those of them that hold its symbols and numbers too, so that only the punctuation
    differs. The pieces around an ellipsis must come in order in one message, as in the matcher."""
    pieces, parts = [], []
    for a, b in segments(text[start:end], 0, end - start):
        folded = fold(text[start:end][a:b]).text
        words = WORD_RE.findall(folded)
        if words:
            pieces.append(" " + " ".join(words) + " ")
        if (part := _parts(folded)).strip():
            parts.append(part)
    if not pieces:
        return _Net(start, frozenset(), frozenset())
    same, every = [], []
    w = _words_of(index)
    bodies = zip(index.bodies, w.seq, index.folded("tolerant"), strict=True)
    for i, (body, seq, folded) in enumerate(bodies):
        if pieces[0] in seq and _in_order(pieces, seq) and not _cuts_a_word(pieces, body.text):
            every.append(body.record_id)
            if i not in w.parts:
                w.parts[i] = _parts(folded)
            if not _in_order(parts, w.parts[i]):
                continue
            if i not in w.whole:
                w.whole[i] = _whole_parts(body.text)
            if _in_order(parts, *w.whole[i]):
                same.append(body.record_id)
    return _Net(start, frozenset(same), frozenset(every))


def folded_texts(body: str) -> frozenset[str]:
    """A message's text with its spaces folded, or each of the two its record writes."""
    return frozenset(" ".join(t.split()) for t in body.split(TEXTS_APART))


def facts(
    conn: sqlite3.Connection, record_ids: list[str], chats: Chats | None = None
) -> dict[str, Facts]:
    """What decides whether these messages are copies of one another. chats: the conversations
    read so far, to which this adds."""
    if not record_ids:
        return {}
    marks = ",".join("?" * len(record_ids))
    rows = conn.execute(
        "SELECT id, thread_id, source_id, body, ts_utc, sender_account_id, direction"  # noqa: S608
        f" FROM messages WHERE id IN ({marks})",
        record_ids,
    ).fetchall()
    read = (chats or Chats()).of(conn, {r[1] for r in rows})
    usable = UsableTimes(conn)
    return {
        r[0]: Facts(
            r[0],
            r[1],
            r[2],
            folded_texts(r[3]),
            usable(r[2], parse_utc(r[4])),
            read[r[1]].who(r[5], r[6]),
        )
        for r in rows
    }


def same_message(a: Facts, b: Facts) -> bool:
    """Two records are copies of one message: on different sources, the same text (either one of
    a record that writes two), times within COPY_WINDOW, and nothing the files say that makes them
    two messages: another app, another sender or other people in the conversation
    (core/selection/parties.py). A record with no usable time is never called a copy."""
    return (
        a.source_id != b.source_id
        and not a.texts.isdisjoint(b.texts)
        and a.utc is not None
        and b.utc is not None
        and abs(a.utc - b.utc) <= COPY_WINDOW
        and not told_apart(a.who, b.who)
    )


def place(conn: sqlite3.Connection, found: list[Found], chats: Chats) -> tuple[Place, ...]:
    """Where one quote lands, from every verified match: on all of them when they are one
    message (a single record, or copies on different sources), otherwise nowhere."""
    if not found or len(found) > MAX_PLACES:
        return ()
    info = facts(conn, [f.record_id for f in found], chats)
    if not all(
        same_message(info[x.record_id], info[y.record_id]) for x, y in combinations(found, 2)
    ):
        return ()
    return tuple(
        sorted(
            (Place(f.record_id, info[f.record_id].thread_id, f.spans, f.method) for f in found),
            key=lambda p: (info[p.record_id].source_id, p.thread_id, p.record_id),
        )
    )


def look_up(
    conn: sqlite3.Connection, words: str, seq: int, index: Index, whole: bool = False
) -> Lookup:
    """One quote looked up in every message, with every method and as the same words with other
    punctuation, or other symbols or numbers. With whole (a document's quote), only the whole
    quote is looked for that way,
    and a match on only the words after a colon or dash (the matcher reads what comes before as
    a printed label) is not placed. Without it (an exhibit's quoted message), the words after
    each printed label are looked for too."""
    looked = _words_of(index).looked
    if (words, whole) not in looked:
        outcome = find_every(words, index, times=not whole)
        fullest = [group[0] for group in core_groups(words)]  # from each start: as pasted, labels
        nets = fullest[:1] if whole else fullest
        if outcome.core is not None and WORD_RE.search(words, outcome.core[1]):
            nets = [*nets, outcome.core]  # found without the time the exhibit prints after it
        looked[words, whole] = (
            outcome,
            tuple(_net(words, a, b, index) for a, b in nets),
        )
    outcome, nets_found = looked[words, whole]
    matched = {f.record_id for f in outcome.found}
    # where some message holds more of the quote, but for a number it cuts short, the words after
    # a label alone say nothing (as in find_every)
    refused = min(outcome.cut.values(), default=len(words))
    nets_found = tuple(n for n in nets_found if n.start <= refused)
    # the same words behind another number are not the same with other punctuation
    behind = outcome.behind
    nets_found = tuple(
        n._replace(same=n.same - {rid for rid, at in behind.items() if at <= n.start})
        for n in nets_found
    )
    loose = frozenset().union(*(n.same for n in nets_found)) - matched
    held = [(n.start, n.every) for n in nets_found]
    # held only by cutting a number short; in Cyrillic and Latin letters, the words alone miss it
    for rid, start in outcome.cut.items():
        label = any(ch.isalnum() for ch in words[:start])  # not only a quotation mark
        if not whole or not label:
            held.append((start if label else 0, frozenset({rid})))
    near = frozenset().union(*(ids for _start, ids in held)) - matched - loose
    # of a document's quote, only the words after a colon or dash, and those with a number cut short
    late = frozenset(outcome.cut) - matched - loose - near if whole else frozenset()
    hits = tuple(sorted(matched | loose | near | late))
    if loose:
        held = [(n.start, n.same) for n in nets_found]
    first = nets_found[0].start if nets_found else 0
    # held only from after a label; behind another number, what is in front was compared
    compared = {rid for rid, at in behind.items() if at == outcome.cut.get(rid)}
    rest = (loose or near).difference(compared, *(ids for start, ids in held if start <= first))
    before = next((words[:start].strip() for start, ids in held if ids & rest), "")
    text = " ".join(words.split())
    part = (
        whole and outcome.core is not None and any(ch.isalnum() for ch in words[: outcome.core[0]])
    )
    placed = not (part or loose or near or late)
    places = place(conn, outcome.found, chats_of(index)) if placed else ()
    return Lookup(
        text,
        seq,
        places,
        len(matched),
        len(loose),
        len(near),
        part=part,
        cut_part=len(late),
        hits=hits,
        reworded=tuple(sorted(loose)),
        before=before,
    )


# ---------------------------------------------------------------- the three kinds of pick


def one_message(found: Iterable[tuple[int, Iterable[Place]]]) -> list[tuple[int, ...]]:
    """Of an exhibit's quoted messages, each with where it is placed (place), those placed on one
    and the same message, by number: the exhibit prints its text twice, or over two lines."""
    groups: list[tuple[set[str], list[int]]] = []
    for seq, places in found:
        ids = {p.record_id for p in places}
        held = next((g for g in groups if g[0] & ids), None)
        if held:
            held[0].update(ids)
            held[1].append(seq)
        elif ids:
            groups.append((ids, [seq]))
    return [tuple(seqs) for _ids, seqs in groups if len(seqs) > 1]


def document_lookups(
    conn: sqlite3.Connection, paragraph_text: str, index: Index, names: set[str]
) -> list[Lookup]:
    """Every quote in one paragraph, looked up in the case's messages unless it is a name or a
    single word."""
    out = []
    for seq, (a, b, words) in enumerate(paragraph_quotes(paragraph_text), start=1):
        skipped = skip_reason(words, names)
        if skipped:
            hits = whole_messages(words, index)
            out.append(Lookup(words, seq, skipped=skipped, span=(a, b), hits=hits))
        else:
            out.append(replace(look_up(conn, words, seq, index, whole=True), span=(a, b)))
    return out


def exhibit_lookups(conn: sqlite3.Connection, exhibit_id: str, index: Index) -> list[Lookup]:
    """Each quoted message of a pasted exhibit, as Context Restore split it, looked up again; a
    name or a time printed beside one, which Context Restore does not count, is not placed, but
    every message holding it may be one the exhibit quotes. Empty when Context Restore has not
    searched the exhibit yet."""
    aside = tally(conn, exhibit_id).aside
    return [
        Lookup(
            " ".join(x.text.split()),
            x.seq,
            skipped="only a name, a time, or one word printed beside them",
            beside=True,
            hits=look_up(conn, x.text, x.seq, index).hits,
        )
        if x.id in aside
        else look_up(conn, x.text, x.seq, index)
        for x in load_excerpts(conn, exhibit_id)
    ]


def exhibit_ids(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    """(id, label) of each exhibit, in the order they were added."""
    return [(ex.id, ex.label) for ex in load_exhibits(conn)]


def tagged(conn: sqlite3.Connection) -> list[Place]:
    """Every message a report marks with an examiner tag."""
    return [
        Place(rid, tid)
        for rid, tid in conn.execute(
            "SELECT id, thread_id FROM messages WHERE bookmarked = 1 ORDER BY source_id, id"
        )
    ]

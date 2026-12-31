"""Exhibits (/exhibits): the exhibits added to the case, and the form that adds one.

Each exhibit says how many of its messages were found, what it leaves out around them and which
claims its paragraph makes. The counts are the ones core/selection makes for Quoted messages and
the report: a message is found when code can tell which one it is, so a line whose words are in 75
messages is not. What is typed in is read before it is saved: a line that is only a name or a time
is asked about, by a rule in code (not_messages).

Adding, searching again and removing go through core/restore/store.py, which writes the audit log.
One exhibit and one of its messages are in ui/restore_pages.py.
"""

from __future__ import annotations

import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from hashlib import sha256
from time import monotonic
from weakref import WeakKeyDictionary

from core.contracts import ExcerptSplit, Exhibit, ExhibitExcerpt, exhibit_id
from core.identity import aliases
from core.report.fmt import e, q, value
from core.report.letter import has_evidence, needs_request
from core.report.restore import same_sentence
from core.report.selection import totals
from core.restore.match import (
    CLOCK_RE,
    DATE_RE,
    DAY_RE,
    LABEL_WORDS,
    MATCHER_VERSION,
    WORD_RE,
    Index,
    without_times,
)
from core.restore.store import (
    MAX_EXHIBIT_CHARS,
    MAX_LABEL_CHARS,
    _Names,
    imported_since,
    load_excerpts,
    load_exhibit,
    load_exhibits,
    searched_sources,
    split_excerpts,
    stale_reason,
    tally,
)
from core.restore.view import ThreadInfo
from core.review.status import claim_names
from core.selection.audit import Unit, _index, _same_messages, _Threads, _unit_passages
from core.selection.parties import stated_users
from core.selection.picks import chats_of, exhibit_lookups, one_message
from ui import parts as k
from ui import quotes
from ui.icons import icon
from ui.pages import Page, _select, format_notices, link, name_form
from ui.records import titled

PURPOSE = "Find a government exhibit's messages in the phone records, and see what it leaves out."

# ---------------------------------------------------------------- what code says of an exhibit

# How long one page may count before it answers. In a case of 200,000 messages an exhibit takes
# about a second the first time and nothing after that, so a long list is counted over a few
# views instead of holding the page for a minute.
COUNT_FOR = 3.0

FILES = 4  # phone files a line names; it counts more, and each exhibit's page names them


@dataclass(frozen=True)
class Shown:
    """What code says of one exhibit now. A line is one message as typed in."""

    stale: str = ""  # why it must be searched again, in HTML; only `searched` holds until it is
    searched: bool = True  # False when the case held no message to search
    found: int = 0  # lines placed on one message, or on the same one in two phones
    missing: int = 0  # lines whose words are in no message
    marks: int = 0  # lines whose words are in a message with other punctuation only
    symbols: int = 0  # lines whose words are in one with other symbols or numbers only ("€500")
    many: tuple[int, ...] = ()  # for each line in several messages, in how many
    aside: int = 0  # not counted as messages: a name, a time, or one word beside them
    beside: int = 0  # lines found beside words or a time that may be part of the message
    left: int = 0  # messages sent around the ones found that were not typed in
    side: str = ""  # "before", "between" or "after", when all of those stand there in one run
    untimed: bool = False  # a message found has no usable time, so nothing says what was near it
    places: tuple[ThreadInfo, ...] = ()  # the conversations that each hold every line found
    conversations: int = 0  # how many the lines found are in
    same: tuple[str, ...] = ()  # for each message that several lines are, those lines in words

    @property
    def lines(self) -> int:
        return self.found + self.missing + self.marks + self.symbols + len(self.many)

    @property
    def typing(self) -> int:
        """Lines to compare with the exhibit once more."""
        return self.missing + self.marks + self.symbols


# What was counted, kept for as long as core/selection/audit.py keeps its index of the messages,
# which it drops when a case is locked. By exhibit, with what a count rests on beside the
# messages: the names in the case, who used each phone, and the lines as they were last searched.
_COUNTED: WeakKeyDictionary[Index, tuple[tuple, dict[str, tuple[tuple, Shown]]]] = (
    WeakKeyDictionary()
)


def counts(conn: sqlite3.Connection, ids: Iterable[str]) -> dict[str, Shown]:
    """What code says of these exhibits, by id. One that is not in the answer has yet to be
    counted: this view has counted for COUNT_FOR seconds, and the next goes on from there."""
    ids = list(ids)
    if not ids:
        return {}  # and the messages need no reading
    index = _index(conn)
    names = (
        *conn.execute("SELECT identifier, display_name FROM accounts ORDER BY id"),
        *conn.execute("SELECT identifier, name FROM contacts ORDER BY id"),
        *conn.execute("SELECT name FROM persons ORDER BY id"),
        *(a.alias for a in aliases.stored(conn)),
        *sorted(stated_users(conn).items()),
    )
    kept = _COUNTED.get(index)
    if kept is None or kept[0] != names:
        kept = _COUNTED[index] = (names, {})
    lines: dict[str, list[tuple]] = defaultdict(list)
    for ex_id, *line in conn.execute(
        "SELECT exhibit_id, text, source_ids_json, matcher_version FROM exhibit_excerpts"
        " ORDER BY exhibit_id, seq"
    ):
        lines[ex_id].append(tuple(line))
    out: dict[str, Shown] = {}
    began, fresh = monotonic(), 0
    for ex_id in ids:
        rests_on = (*lines[ex_id], imported_since(conn, ex_id))
        got = kept[1].get(ex_id)
        if got is None or got[0] != rests_on:
            if fresh and monotonic() - began > COUNT_FOR:
                continue
            fresh += 1
            got = kept[1][ex_id] = (rests_on, _count(conn, ex_id, index))
        out[ex_id] = got[1]
    return out


def _count(conn: sqlite3.Connection, ex_id: str, index: Index) -> Shown:
    lines = load_excerpts(conn, ex_id)
    searched = any(x.source_ids for x in lines)
    if stale_reason(conn, ex_id):
        return Shown(stale=_why_again(conn, lines), searched=searched)
    if not searched:
        return Shown(searched=False)
    looked = exhibit_lookups(conn, ex_id, index)
    states = Counter(quotes.state(lk) for lk in looked)
    close = [lk for lk in looked if quotes.state(lk) == "close"]
    marks = sum(lk.loose > 0 for lk in close)
    # What is left out, as Quoted messages and the report count it.
    places = [p for lk in looked for p in lk.places]
    picked = {p.record_id for p in places}
    maybe = {h for lk in looked for h in lk.hits} - picked
    chats = chats_of(index)
    passages = _unit_passages(conn, ex_id, places, picked, maybe, _Threads(conn, chats))
    unit = Unit("exhibit", ex_id, "", lookups=tuple(looked), passages=tuple(passages))
    left = totals([unit], _same_messages(conn, [unit], chats)).left_out
    side = ""
    if left and len(unit.primary) == 1:
        p = unit.primary[0]
        runs = {"before": (p.before, p.lead), "between": (p.between,), "after": (p.after, p.trail)}
        side = next((s for s, n in runs.items() if set(n) == {left}), "")
    ex = load_exhibit(conn, ex_id)
    noun = _part(ex.split) if ex else "line"
    found = [{p.thread_id for p in lk.places} for lk in looked if lk.places]
    every = set.intersection(*found) if found else set()
    return Shown(
        found=len(found),
        missing=states["missing"],
        marks=marks,
        symbols=len(close) - marks,
        many=tuple(len(lk.hits) for lk in looked if quotes.state(lk) == "several"),
        aside=states["aside"],
        beside=len(tally(conn, ex_id).unsure),
        left=left,
        side=side,
        untimed=any(p.untimed for p in passages),
        places=tuple({p.thread.id: p.thread for p in passages if p.thread.id in every}.values()),
        conversations=_apart(found),
        same=tuple(
            same_sentence(seqs, noun) for seqs in one_message((lk.seq, lk.places) for lk in looked)
        ),
    )


def _why_again(conn: sqlite3.Connection, lines: Sequence[ExhibitExcerpt]) -> str:
    """Why what was found for an exhibit no longer holds, with the phone files added since. HTML."""
    then = set(lines[0].source_ids) if lines else set()
    later = imported_since(conn, lines[0].exhibit_id) if lines else set()
    new = [q(s[1]) for s in searched_sources(conn) if s[0] not in then or s[0] in later]
    files = k.listed(new) if len(new) <= FILES else f"{len(new)} phone files"
    since = f"before {files} {'was' if len(new) == 1 else 'were'} added"
    if not then:
        return f"Not searched yet: it was typed in {since}." if new else "Not searched yet."
    if any(x.matcher_version != MATCHER_VERSION for x in lines):
        since = "by an older version of Mabillon"
    elif not new:
        since = "before a phone file was removed"
    return f"It was last searched {since}, so what was found may have changed."


def _apart(groups: Iterable[set[str]]) -> int:
    """How many groups there are, when two that share a member are one: a message found on two
    phones is in two threads, and they are one conversation."""
    out: list[set[str]] = []
    for g in groups:
        out = [x for x in out if not x & g] + [g.union(*(x for x in out if x & g))]
    return len(out)


# ---------------------------------------------------------------- the same in words

OPEN = "Open this exhibit"


def _found(s: Shown, searched: int, phone: Callable[[ThreadInfo], str]) -> str:
    """How many of an exhibit's messages were found, where, and why the others were not. HTML."""
    if not s.lines:
        return "Only names and times are typed in, so there is no message to find."
    said = f"{s.found} of {k.count(s.lines, 'message')} found"
    if s.missing == s.lines:
        return f"{said} in the {k.count(searched, 'message')} searched."
    why, one = [], "It" if s.lines == 1 else "1"
    if s.missing:
        why.append(f"{s.missing} {'was' if s.missing == 1 else 'were'} not found")
    for n, what in ((s.marks, "punctuation"), (s.symbols, "symbols or numbers")):
        if n:
            why.append(f"{f'{one} has' if n == 1 else f'{n} have'} other {what} than the phone")
    if len(s.many) == 1:
        why.append(f"{one} is in {s.many[0]:,} messages, so code cannot tell which one is meant")
    elif s.many:
        why.append(
            f"{len(s.many)} are each in several messages, so code cannot tell which ones are meant"
        )
    where = also = ""
    if s.places:
        t = s.places[0]
        where = f", in the {q(t.app)} conversation {titled(t.title)} on {phone(t)}"
        others = list(dict.fromkeys(map(phone, s.places[1:])))
        if others:
            same = "message is" if s.found == 1 else "messages are"
            also = f" The same {same} also on {k.listed(others)}."
    elif s.found and not why:
        where = f", in {k.count(s.conversations, 'conversation')}"
    but = ", and ".join(filter(None, (", ".join(why[:-1]), why[-1]))) + "." if why else ""
    return " ".join(filter(None, (f"{said}{where}.{also}", *s.same, but)))


def _leaves_out(s: Shown) -> str:
    """What an exhibit leaves out around the messages found, as the end of "It leaves out"."""
    if s.side == "after":
        return "the next message" if s.left == 1 else f"the next {s.left:,} messages"
    if s.side == "before":
        return "the message before" if s.left == 1 else f"the {s.left:,} messages before"
    if s.side == "between":
        return f"{k.count(s.left, 'message')} between them"
    return f"{k.count(s.left, 'message')} sent around {'it' if s.found == 1 else 'them'}"


def _why_open(s: Shown) -> str:
    """The words of the link to an exhibit: what there is to see or do there."""
    if s.typing:
        return f"Check the typing of {k.count(s.typing, 'message')}"
    if not s.lines:
        return "Check the typing"
    if s.many:
        return f"Find {k.count(len(s.many), 'message')} by hand"
    if s.left:
        return f"It leaves out {_leaves_out(s)}"
    return OPEN if s.untimed else "Nothing left out in the messages searched"


def _part(split: ExcerptSplit) -> str:
    """What the text typed in is made of: lines, or parts with an empty line between them."""
    return "part" if split is ExcerptSplit.BLOCK else "line"


def _besides(s: Shown, split: ExcerptSplit) -> list[str]:
    """What else to know of an exhibit, in small print."""
    said = []
    if s.found and (s.typing or s.many):
        said.append(
            f"As typed in, it leaves out {k.count(s.left, 'message')}."
            if s.left
            else "As typed in, it leaves out no message around the ones found."
        )
    if s.untimed:
        said.append("A message found has no usable time, so code cannot say what was sent near it.")
    if s.beside:
        said.append(
            f"Beside {s.beside} of the messages found, it prints words or a time that Mabillon did "
            "not compare."
        )
    if s.aside and s.lines:
        hold, they = ("holds", "it is") if s.aside == 1 else ("hold", "they are")
        said.append(
            f"{k.count(s.aside, _part(split))} {hold} only a name, a time or one word beside them, "
            f"so {they} not counted."
        )
    return said


def _how_many(s: Shown) -> str:
    """The count for the message on the next page. Plain text."""
    if not s.searched:
        return "It is not searched yet: the case holds no phone messages."
    if not s.lines:
        return "Only names and times are typed in, so there was no message to find."
    if s.lines > 1:
        return " ".join((f"Found {s.found} of its {s.lines} messages.", *s.same))
    if s.many:
        return f"Its one message is in {s.many[0]:,} messages, so find the right one by hand."
    return "Found its one message." if s.found else "Its one message was not found as typed."


def added(conn: sqlite3.Connection, ex: Exhibit, typed: str) -> str:
    """What saving an exhibit did. Plain text. typed: the text as the form sent it, which may hold
    lines that the examiner then left out."""
    out = len(split_excerpts(typed, ex.split)) - len(split_excerpts(ex.text, ex.split))
    less = f" without {k.count(out, _part(ex.split))}" if out else ""
    return f"Added {ex.label}{less}. {_how_many(counts(conn, [ex.id])[ex.id])}"


def searched_again(conn: sqlite3.Connection, n: int, ex_id: str) -> str:
    """What searching again did: one exhibit (ex_id), or all of them. Plain text, without the
    exhibit's name: that form sends none, so the page could not tell a word in it from
    Mabillon's own (App._keep_typed)."""
    if n == 1:
        ex_id = ex_id or load_exhibits(conn)[0].id
        return f"Searched again. {_how_many(counts(conn, [ex_id])[ex_id])}"
    return f"Searched {k.count(n, 'exhibit')} again." if n else "There is no exhibit to search."


# ---------------------------------------------------------------- lines that are not messages

# a time as a phone or a report prints it ("8:03 PM", "20:03:11"), not as a person types it
_PRINTED = re.compile(r"\d:\d\d(?::\d\d)?\s[AP]\.?M\b|\d:\d\d:\d\d")
_YEAR = re.compile(r"^\d+[/.-]|\d{4}$")
_STATUS = re.compile(r"\b(?:read|delivered|sent|received)\b", re.IGNORECASE)
_AT = re.compile(r"\bat\b", re.IGNORECASE)  # "Mar 12 at 8:03 PM"
_ROLE = re.compile(r"^\s*(?:from|to|sender|recipient)\s*:|\(\s*owner\s*\)", re.IGNORECASE)
_HANDLE = re.compile(r"[@_\d]|\w\.\w")


@dataclass(frozen=True)
class Odd:
    """A line that looks like what an exhibit prints beside a message, not like a message."""

    start: int  # in the text as typed
    end: int
    text: str
    who: bool  # it says who sent a message
    when: bool  # it says when
    sure: int  # 1: a person may well type it; 2: seldom; 3: never

    @property
    def key(self) -> str:
        """Names the line in the form, so that only a line that was shown is left out."""
        return sha256(self.text.encode()).hexdigest()[:12]


def _reads_as(line: str, names: _Names) -> tuple[bool, bool, int]:
    """(says who, says when, how sure) of a line that is only a name, a time, or both, and how
    sure 0 for any other. A person types small letters ("dinner 7:00"), asks and exclaims; a
    screen or a report prints "Petrov" and "7:00 PM"."""
    message = (False, False, 0)
    clock, date, day = CLOCK_RE.search(line), DATE_RE.search(line), DAY_RE.search(line)
    when = bool(clock or date)
    rest = _ROLE.sub(" ", without_times(line))
    if clock:
        rest = _STATUS.sub(" ", rest)
    if clock and (date or day):
        rest = _AT.sub(" ", rest)
    words = WORD_RE.findall(rest)
    if re.search(r"[?!]", line) or len(words) > LABEL_WORDS or not (words or when):
        return message
    year = bool(date and _YEAR.search(date[0]))
    printed = year or bool(_PRINTED.search(line))
    if not words:
        if any(m and m[0][0].islower() for m in (day, date)):
            return message  # "friday 8:30"
        # two of a clock time, a year and a weekday with its date
        whole = (bool(clock) + year + bool(day and date)) > 1
        return False, True, 3 if whole and printed else 2 if printed else 1
    known = names.holds(rest)
    number = sum(ch.isdigit() for ch in rest) >= 7 and not re.search(r"[^\W\d_]", rest)
    small = any(w[0].islower() for w in words) and not (known and _HANDLE.search(rest))
    if when:
        if known:
            return True, True, 3 if printed and not small else 1
        return (True, True, 2) if printed and not small else message
    if _ROLE.match(line) and not small:
        return True, False, 3 if known else 2
    if known and not (small or number):
        return True, False, 2
    return (True, False, 1) if known or number else message


def _full_name(text: str) -> bool:
    """Two to four words, each with a capital: how a sender's full name is printed."""
    words = WORD_RE.findall(text)
    plain = not re.search(r"[?!,;:]", text)
    return plain and 1 < len(words) <= 4 and all(w.isalpha() and w[0].isupper() for w in words)


def _read(text: str, spans: Sequence[tuple[int, int]], names: _Names) -> list[Odd]:
    """What each part typed in reads as (_reads_as), sure 0 for a message."""
    parts = []
    for a, b in spans:
        reads = [_reads_as(x, names) for x in text[a:b].splitlines() if WORD_RE.search(x)]
        sure = max(r[2] for r in reads) if all(r[2] for r in reads) else 0
        who, when = any(r[0] for r in reads), any(r[1] for r in reads)
        parts.append(Odd(a, b, " ".join(text[a:b].split()), who, when, sure))
    # A sender the case does not know: a full name over the time, over every time there is.
    times = [i for i, o in enumerate(parts) if o.when and not o.who and o.sure > 1]
    over = [i - 1 for i in times if i and not parts[i - 1].sure]
    if len(times) > 1 and all(_full_name(parts[i].text) for i in over):
        for i in over:
            parts[i] = replace(parts[i], who=True, sure=1)
    return parts


def _whole(run: Sequence[Odd]) -> bool:
    """These lines say both who and when, as an exhibit prints it over a message."""
    return any(o.who for o in run) and any(o.when for o in run)


def not_messages(conn: sqlite3.Connection, text: str, split: ExcerptSplit) -> list[Odd]:
    """The lines typed in that say who sent a message or when, and are not one. Code goes by
    their form, the names in the case and where they stand; no model does.

    People text each other a name or a time too ("where r u", "Home"), so such lines are asked
    about only when one of them is a line that no person types ("Petrov, 8:03 PM"), or when they
    make up a good part of the text and stand over its first message or under its last, as they do
    when every message is printed with them. What stands under a name and a time is their message,
    whatever it says."""
    parts = _read(text, split_excerpts(text, split), _Names(conn))
    runs: list[list[Odd]] = [[]]  # lines that follow each other with no message between
    for o in parts:
        above = _whole(runs[-1])
        said = not o.sure or (above and o.sure < 3)
        if above or said:
            runs.append([])
        if not said:
            runs[-1].append(o)
    often = Counter(o.text for run in runs for o in run if o.who)

    def last_word(o: Odd) -> bool:
        """A name with nothing under it: the last thing said."""
        return o is parts[-1] and len(parts) > 1 and o.who and not o.when and o.sure < 3

    odd = [
        o
        for run in runs
        for o in run
        if (o.sure > 1 or _whole(run) or often[o.text] > 1) and not last_word(o)
    ]
    if not odd or any(o.sure == 3 for o in odd):
        return odd
    if odd[0] is not parts[0] and odd[-1] is not parts[-1]:
        return []
    likely = sum(o.sure > 1 or often[o.text] > 1 for o in odd)
    most = 2 * len(odd) >= len(parts) and (likely > 0 or _whole(odd))
    return odd if most or (likely > 1 and 4 * len(odd) >= len(parts)) else []


def without(text: str, odd: Sequence[Odd]) -> str:
    """The text as typed, less these lines. odd: in the order they stand in."""
    out, pos, i = [], 0, 0
    for line in text.splitlines(keepends=True):
        end = pos + len(line)
        while i < len(odd) and odd[i].end <= pos:
            i += 1
        if i == len(odd) or odd[i].start >= end:
            out.append(line)
        pos = end
    return "".join(out)


# ---------------------------------------------------------------- an exhibit that was not saved


@dataclass(frozen=True)
class Refusal:
    """Why an exhibit was not saved, in HTML: under the bar, and at the field it is about."""

    field: str  # "label", "text", or "name" (the examiner's own)
    top: str
    by: str


NO_NAME = Refusal("name", "enter your name first.", "Your name goes with every exhibit you add.")


@dataclass(frozen=True)
class Draft:
    """An exhibit that was not saved, as typed. The app keeps it in memory; the form shows it once
    more, in the case it was typed in and in no other."""

    case: str
    label: str = ""
    text: str = ""
    split: str = ExcerptSplit.LINE.value
    paragraph: str = ""
    another: bool = False  # it was sent to add another one after it
    refused: Refusal | None = None
    check: bool = False  # it waits for a word on the lines that do not look like messages

    @property
    def said(self) -> bool:
        """The page itself says why it came back, so the app's own message need not."""
        return self.refused is not None or self.check

    def now(self, case: str, expert: str | None) -> Draft | None:
        """What the form shows of it in this case: nothing in another, and no reason once the name
        it waited for is given."""
        if self.case != case:
            return None
        named = expert and self.refused is NO_NAME
        return replace(self, refused=None) if named else self


def draft(f: dict[str, str], case: str) -> Draft:
    """What the form sent, whichever of its buttons sent it."""
    go = f.get("go", "")
    return Draft(
        case,
        label=f.get("label", ""),
        text=f.get("text", "").replace("\r\n", "\n"),
        split=f.get("split", ExcerptSplit.LINE.value),
        paragraph=f.get("paragraph", ""),
        another=go == "another" or (go in ("leave", "typed") and f.get("then") == "another"),
    )


def refusal(
    conn: sqlite3.Connection, expert: str | None, label: str, text: str, split: ExcerptSplit
) -> Refusal | None:
    """Why this exhibit cannot be saved, or None. core/restore/store.py refuses the same things;
    here each is said in the words of the form."""
    label = " ".join(label.split())
    if not expert:
        return NO_NAME
    if not label:
        return Refusal("label", "the exhibit needs a name.", "Give the exhibit a name.")
    if len(label) > MAX_LABEL_CHARS:
        long = f"over {MAX_LABEL_CHARS} characters"
        return Refusal("label", f"the exhibit name is {long}.", f"The name is {long}. Shorten it.")
    if not text.strip():
        return Refusal("text", "no message is typed in.", "Type at least one message.")
    if len(text) > MAX_EXHIBIT_CHARS:
        long = f"over {MAX_EXHIBIT_CHARS:,} characters"
        return Refusal("text", f"the text is {long}.", f"The text is {long}. Make it two exhibits.")
    if not split_excerpts(text, split):
        words = "Type the words of at least one message."
        return Refusal("text", "there are no words to search for.", words)
    same = load_exhibit(conn, exhibit_id(label, text))
    if same is None:
        return None
    return Refusal(
        "label",
        f"{q(label)} is already here with the same messages.",
        "It is already in the list, with the same messages. "
        f"<a href='{e(link('/exhibit', id=same.id))}'>Open it</a>",
    )


def _asked(conn: sqlite3.Connection, d: Draft | None) -> tuple[list[Odd], int]:
    """The lines of a draft to ask about, and how many lines it has."""
    if d is None or not d.check:
        return [], 0
    split = ExcerptSplit(d.split)
    return not_messages(conn, d.text, split), len(split_excerpts(d.text, split))


def _unlike(m: int, n: int, d: Draft, whose: str) -> str:
    """ "4 of these 6 lines do not look like messages", as the strip ("your") and the note
    ("these") say it. With an empty line between the messages, a line is a part."""
    line = _part(ExcerptSplit(d.split))
    if n == 1:
        return f"{'this' if whose == 'these' else 'your one'} {line} does not look like a message"
    if m == n:
        return f"{'neither' if n == 2 else 'none'} of {whose} {n} {line}s looks like a message"
    looks = "does not look like a message" if m == 1 else "do not look like messages"
    return f"{m} of {whose} {n} {line}s {looks}"


NAMED = 6  # lines the note names in its sentence; it folds the whole list under it


def _lines(texts: Sequence[str], more: int = 0) -> str:
    """Lines as typed, in a sentence: "Petrov, 8:03 PM and 5551234", with a semicolon between
    them when one holds a comma itself. HTML."""
    said = [q(t) for t in texts] + ([f"{more} more"] if more else [])
    if any("," in t for t in texts) and len(said) > 1:
        return f"{'; '.join(said[:-1])}; and {said[-1]}"
    return k.listed(said)


def _note(odd: list[Odd], n: int, d: Draft, do: str) -> str:
    """The lines that do not look like messages, and the two ways on. do: "search" or "save"."""
    m = len(odd)
    texts = list(dict.fromkeys(o.text for o in odd))
    more = len(texts) - NAMED if len(texts) > NAMED + 1 else 0
    who, when = any(o.who for o in odd), any(o.when for o in odd)
    what = (
        "who sent a message and when"
        if who and when
        else "who sent a message"
        if who
        else "when a message was sent"
    )
    head = _unlike(m, n, d, "these")
    leave = (
        "<button type='submit' class='primary' name='go' value='leave'>"
        f"Leave {'it' if m == 1 else f'these {m}'} out and {do}</button>"
        if m < n
        else ""
    )
    said = (
        f"<p><b>{head[0].upper()}{head[1:]}.</b> {_lines(texts[: len(texts) - more], more)} "
        f"{'looks' if len(texts) == 1 else 'look'} like {what}. Only the words of messages are "
        f"searched, so {'it' if m == 1 else 'these'} would likely come back as not found.</p>"
        + (k.fold(f"Show all {len(texts)}", f"<p>{_lines(texts)}</p>") if more else "")
        + f"<div class='k-acts exb-press'>{leave}<button type='submit' name='go' value='typed'>"
        f"{do.capitalize()} {'it' if n == 1 else 'both' if n == 2 else f'all {n}'} as typed"
        "</button></div>"
        f"<input type='hidden' name='odd' value='{' '.join(dict.fromkeys(o.key for o in odd))}'>"
        + ("<input type='hidden' name='then' value='another'>" if d.another else "")
    )
    return f"<div class='exb-note' id='x-note'>{k.note(said, 'you')}</div>"


# ---------------------------------------------------------------- the page


def exhibits_page(conn: sqlite3.Connection, page: Page, back: Draft | None = None) -> str:
    """back: an exhibit that was not saved, to fill the form in with."""
    exhibits = load_exhibits(conn)
    shown = counts(conn, [ex.id for ex in exhibits])
    each = [(ex, shown.get(ex.id)) for ex in exhibits]
    sources = searched_sources(conn)
    # With no exhibit yet, or one to put right, the form comes first on a phone.
    first = back is not None or not exhibits
    words, action, you = _stands(page, [s for _, s in each])
    head = k.head(
        "Exhibits",
        PURPOSE,
        k.state(words, action, you=you),
        acts=""
        if first
        else f"<a class='button exb-jump' href='#add'>{icon('plus')}Add an exhibit</a>",
        under=k.tabs(
            "Related pages",
            (("/selection", "Quoted messages"), ("/exhibits", "Exhibits")),
            "/exhibits",
        ),
    )
    if exhibits:
        lead = MAY if any(s and s.stale for _, s in each) else "Searched:"
        left = _list(conn, each, sources) + _searched(conn, sources, lead) + KEY
    else:
        left = _how(conn, sources)
    left = f"<div class='exb-left'>{left}</div>"
    odd, n = _asked(conn, back)
    form = _form(conn, page, back, odd, n, bool(sources), more=bool(exhibits), quiet=bool(action))
    notices = "" if page.stand_in else format_notices(conn)
    if back is not None and back.said:
        why = back.refused.top if back.refused else f"{_unlike(len(odd), n, back, 'your')}."
        notices += f"<div class='banner'><strong>Not saved yet: {why}</strong></div>"
    return page.wrap(
        "Exhibits",
        f"<div class='pg-exhibits'>{head}<div class='k-split{' exb-new' if first else ''}'>"
        f"{form + left if first else left + form}</div></div>",
        notices,
    )


# the order exhibits are listed in: what waits on the examiner first, then as they were added
_ORDER = ("stale", "typing", "hand", "uncounted", "unsearched", "found")


def _sort(s: Shown | None) -> str:
    if s is None:
        return "uncounted"
    if s.stale:
        return "stale"
    if not s.searched:
        return "unsearched"
    if s.typing or not s.lines:
        return "typing"
    return "hand" if s.many else "found"


def _stands(page: Page, each: Sequence[Shown | None]) -> tuple[str, str, bool]:
    """How the exhibits stand in one line, the button that goes with it, and whether it waits on
    the examiner."""
    n = len(each)
    if not n:
        return "No exhibits yet", "", False
    of = Counter(_sort(s) for s in each)
    has = f"{k.count(n, 'exhibit')}, "

    def some(m: int, words: str) -> str:
        """ "2 exhibits, 1 with typing to check"."""
        who = "" if n == 1 else f"{m} " if m < n else "both " if n == 2 else "all "
        return f"{has}{who}{words}"

    if m := of["stale"]:
        who = (
            f"{m} of {n} exhibits need{'s' if m == 1 else ''}"
            if m < n
            else "The exhibit needs"
            if n == 1
            else f"{'Both' if n == 2 else f'All {n}'} exhibits need"
        )
        again = " again" if any(s.stale and s.searched for s in each if s) else ""
        search = page.form(
            "/exhibit/rematch",
            f"<button type='submit' class='primary'>Search{again or ' now'}</button>",
            cls="",
            back="/exhibits",
        )
        return f"{who} searching{again}", search, True
    if m := of["uncounted"]:
        return f"{has}{m} still to count", k.button("/exhibits", "Count the rest", True), False
    if of["unsearched"]:
        return f"{has}not searched yet", "", False
    if m := of["typing"]:
        return some(m, "with typing to check"), "", True
    if m := of["hand"]:
        return some(m, "with a message to find by hand"), "", True
    return f"{has}every message found", "", False


def _list(
    conn: sqlite3.Connection, each: list[tuple[Exhibit, Shown | None]], sources: list[tuple]
) -> str:
    phone, cited = _phone_names(conn), _cited(conn)
    searched = sum(s[4] for s in sources)
    rows = []
    for ex, s in sorted(each, key=lambda x: _ORDER.index(_sort(x[1]))):
        small: list[str] = []
        if s is None:
            said, go = "Not counted yet: in a case this large, that takes a moment.", OPEN
        elif s.stale:
            said, go = s.stale, OPEN
        elif not s.searched:
            said, go = "Not searched yet: the case holds no phone messages.", OPEN
        else:
            said, go, small = _found(s, searched, phone), _why_open(s), _besides(s, ex.split)
        by = " ".join(filter(None, (*small, cited(ex))))
        rows.append(
            f"<li class='exb-row'><h2>{q(ex.label)}</h2><p>{said}</p>"
            f"<p><a class='k-go' href='{e(link('/exhibit', id=ex.id))}'><span><span class='vh'>"
            f"{q(ex.label)}: </span>{go}</span>{icon('forward')}</a></p>"
            + (f"<p class='exb-by'>{by}</p>" if by else "")
            + "</li>"
        )
    return f"<ul class='k-list'>{''.join(rows)}</ul>"


# the maker's code for the model, as in "Apple iPhone 13 (A2482)"
_MODEL = re.compile(r"\s+\((?=[^()]*\d)[A-Z0-9 ,./_-]+\)$")


def _phone_names(conn: sqlite3.Connection) -> Callable[[ThreadInfo], str]:
    """Names the phone a conversation is on, in HTML: without its model code when no other phone
    would then read alike, and with its file when two phones have one name."""
    labels = Counter(r[0] for r in conn.execute("SELECT label FROM devices") if r[0])
    short = Counter(_MODEL.sub("", x) for x in labels)

    def name(t: ThreadInfo) -> str:
        said = _MODEL.sub("", t.device)
        said = q(said if short[said] == 1 else t.device)
        return f"{said} ({q(t.file_name)})" if labels[t.device] > 1 else said

    return name


def _cited(conn: sqlite3.Connection) -> Callable[[Exhibit], str]:
    """Says where the government's document cites an exhibit, and the claims of that paragraph, in
    HTML. A paragraph over two pages is stored as two, and its claims may rest on either."""
    paras = {
        pid: rest
        for pid, *rest in conn.execute(
            "SELECT p.id, p.govdoc_id, p.para_no, p.page, p.label, g.title"
            " FROM govdoc_paragraphs p JOIN govdocs g ON g.id = p.govdoc_id"
        )
    }
    if not paras:
        return lambda ex: ""
    claims: dict[tuple, list[str]] = defaultdict(list)
    for cid, pid in conn.execute("SELECT id, paragraph_id FROM claims WHERE status != 'removed'"):
        claims[tuple(paras[pid][:2])].append(cid)
    many = len({p[0] for p in paras.values()}) > 1

    def said(ex: Exhibit) -> str:
        if ex.paragraph_id not in paras:
            return "No paragraph given."
        doc, no, at, label, title = paras[ex.paragraph_id]
        where = f"Cited in {_paragraph(label, no, q)}, page {at}" + (
            f" of {q(title)}" if many else ""
        )
        named = claim_names(conn, claims[doc, no])
        if not named:
            return f"{where}. No claim is from that paragraph." if claims else where
        return f"{where}: {'claim' if len(named) == 1 else 'claims'} {k.listed(map(e, named))}"

    return said


# ---------------------------------------------------------------- what is searched, and the words

KEY = (
    "<dl class='exb-key'><dt>Found</dt><dd>The same words are in a message in the phone records. "
    "Compare who sent it and when yourself.</dd><dt>Not found</dt><dd>They are not in the messages "
    "searched. That does not show the message was never sent.</dd><dt>Left out</dt><dd>Messages "
    "sent before, between or after, with no pause longer than an hour, that were not typed in."
    "</dd></dl>"
)
EXAMPLE = (
    "<div class='exb-eg'><small>The exhibit shows</small><small>You type</small>"
    "<div class='exb-shows'><p class='exb-by'>Sam, 6:40 PM</p><p><mark>running late</mark></p>"
    "<p class='exb-by'>Lee, 6:42 PM</p><p><mark>ok. see u at 8</mark></p></div>"
    f"{icon('forward')}<div class='exb-types'><p>running late</p><p>ok. see u at 8</p></div></div>"
    "<p class='exb-small'>A made-up example. Where the exhibit cuts words out of a message, type "
    "three dots. Skip a message that is only a picture or an emoji: only words are searched.</p>"
)


def _how(conn: sqlite3.Connection, sources: list[tuple]) -> str:
    """With no exhibit yet: how to type one, and what comes back."""
    return (
        f"<h2>Type the words, not the names or times</h2>{EXAMPLE}<h2>What you get</h2>"
        "<p>Each message beside the phone's own record, with who sent it and when. Then the "
        "messages the exhibit leaves out: those sent before, between and after, with no pause "
        f"longer than an hour.</p>{_searched(conn, sources, MAY)}"
        + k.limit(
            "Not found: its words are not in the messages searched. That does not show the message "
            "was never sent."
        )
    )


MAY = "Mabillon searches"  # what a search reads, where not every exhibit has been searched in it


def _searched(conn: sqlite3.Connection, sources: list[tuple], lead: str) -> str:
    """What a search reads, and why a message can be missing from it. sources: the files that hold
    messages (core/restore/store.py searched_sources)."""
    asks = len(needs_request(conn))
    request = (
        " <a href='/request-letter'>Draft a request for the full "
        f"extraction{'' if asks == 1 else 's'}</a>"
        if asks
        else ""
    )
    if not has_evidence(conn):
        return k.limit(
            "No phone file is in this case yet, so there is nothing to search. You can type "
            "exhibits in now. <a href='/setup?open=files#files'>Add a phone file</a>"
        )
    if not sources:
        return k.limit(
            "The phone files in this case hold no messages, so there is nothing to search. You can "
            f"type exhibits in now.{request}"
        )
    files = [q(s[1]) for s in sources]
    where = k.listed(files) if len(files) <= FILES else f"{len(files)} phone files"
    n = k.count(sum(s[4] for s in sources), "message")
    return k.limit(f"{lead} the text of {n} in {where}. {_coverage(sources)}{request}")


def _coverage(sources: list[tuple]) -> str:
    """What the files searched can hold. HTML."""
    n = len(sources)
    of: dict[str, list[str]] = defaultdict(list)
    for s in sources:
        of[s[2]].append(q(s[1]))
    chosen, full = of.pop("curated_report", []), of.pop("full_extraction", [])
    unsaid = [name for names in of.values() for name in names]

    def who(files: list[str]) -> str:
        if len(files) == n:
            return "It" if n == 1 else "Both" if n == 2 else f"All {n}"
        return k.listed(files) if len(files) <= 2 else f"{len(files)} of them"

    said = []
    if chosen:
        one = len(chosen) == 1
        said.append(
            f"{who(chosen)} {'is a curated report' if one else 'are curated reports'}: whoever "
            f"made {'it' if one else 'them'} chose which records went in, so a message can be "
            "missing."
        )
    if unsaid:
        one = len(unsaid) == 1
        said.append(
            f"{who(unsaid)} {'does' if one else 'do'} not say how much of the phone "
            f"{'it holds' if one else 'they hold'}, so a message can be missing."
        )
    if full and not said:
        said.append(
            f"{who(full)} {'is a full extraction' if n == 1 else 'are full extractions'}: "
            "everything the forensic tool copied from the phone."
        )
    return " ".join(said)


# ---------------------------------------------------------------- the form


def _paragraph(label: str | None, no: int, cite: Callable[[str], str]) -> str:
    """A paragraph by the number printed with it. One without is named by its place, as Add a
    claim names it, so that a title does not read as paragraph 1. cite: `q` in a sentence,
    `value` in a choice."""
    return f"paragraph {cite(label)}" if label else f"unnumbered text {no}"


def _option_text(text: str, label: str, limit: int = 80) -> str:
    """A paragraph's opening words for a select option: without its own leading number, which
    the option already shows, and cut at a word with an ellipsis."""
    text = " ".join(text.split())
    for lead in (f"{label}.", f"{label})", f"¶{label}"):
        if label and text.startswith(lead):
            text = text[len(lead) :].lstrip()
            break
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:") + "…"


def _paragraphs(conn: sqlite3.Connection, chosen: str) -> str:
    """The paragraphs of the government's document as choices, or "" when the case has none. Under
    each document's title when there are several."""
    docs: dict[tuple[str, str], list[str]] = defaultdict(list)
    for doc, title, pid, at, no, label, text in conn.execute(
        "SELECT p.govdoc_id, g.title, p.id, p.page, p.para_no, p.label, p.text"
        " FROM govdoc_paragraphs p JOIN govdocs g ON g.id = p.govdoc_id"
        " ORDER BY p.govdoc_id, p.para_no, p.page"
    ):
        docs[doc, title].append(
            f"<option value='{e(pid)}'{' selected' if pid == chosen else ''}>Page {at}, "
            f"{_paragraph(label, no, value)}: {value(_option_text(text, label or ''))}</option>"
        )
    if not docs:
        return ""
    return "<option value=''>Not cited, or not sure</option>" + "".join(
        "".join(options)
        if len(docs) == 1
        else f"<optgroup label='{e(title)}'>{''.join(options)}</optgroup>"
        for (_doc, title), options in docs.items()
    )


ROWS = 4, 14  # lines of the box: as it opens, and at most, for a browser that does not fit it


def _form(
    conn: sqlite3.Connection,
    page: Page,
    back: Draft | None,
    odd: list[Odd],
    n: int,
    searches: bool,
    *,
    more: bool,
    quiet: bool,
) -> str:
    """odd: the lines to ask about, of the n typed in. searches: the case holds messages to
    search. more: there are exhibits already, so what is beside the form shows no example. quiet:
    the page's one solid button is elsewhere."""
    d = back or Draft("")
    wrong = {d.refused.field: k.refused(d.refused.by)} if d.refused is not None else {}

    def error(field: str) -> str:
        return " aria-invalid='true'" if field in wrong else ""

    name = (
        "<div class='k-field exb-all'><label for='x-name'>Exhibit name</label>"
        f"<input type='text' id='x-name' name='label' required maxlength='{MAX_LABEL_CHARS}' "
        f"placeholder='Government Exhibit 12' value='{e(d.label)}'{error('label')}>"
        f"{wrong.get('label', '')}</div>"
    )
    before = (
        _note(odd, n, d, "search" if searches else "save")
        if odd
        else f"<details class='exb-ex'><summary>Show an example</summary>{EXAMPLE}</details>"
        if more
        else ""
    )
    splits = "".join(
        f"<label><input type='radio' name='split' value='{v}'"
        f"{' checked' if v == d.split else ''}>{words}</label>"
        for v, words in (
            (ExcerptSplit.LINE.value, "One message on each line"),
            (ExcerptSplit.BLOCK.value, "An empty line between messages"),
        )
    )
    who = name_form(page, "/exhibits")
    if who:
        who = f"<div class='k-field exb-all exb-who'>{who}{wrong.get('name', '')}</div>"
    text = (
        "<div class='k-field exb-all'><label for='x-text'>The messages it shows</label>"
        "<small id='x-text-h' class='exb-rule'>Type or paste the words as printed, mistakes "
        f"included. Leave out who sent it and when.</small>{before}"
        "<textarea id='x-text' name='text' required "
        f"rows='{min(max(ROWS[0], d.text.count(chr(10)) + 1), ROWS[1])}' "
        f"aria-describedby='x-text-h{' x-note' if odd else ''}'{error('text')}>"
        f"\n{e(d.text)}</textarea>{wrong.get('text', '')}</div>"
        "<fieldset class='exb-split'><legend class='vh'>How the messages are kept apart</legend>"
        f"{splits}</fieldset>"
    )
    options = _paragraphs(conn, d.paragraph)
    cite = (
        "<div class='k-field exb-all'><label for='x-cite'>Where the government's document cites it "
        "(optional)</label><small id='x-cite-h'>The exhibit then lists the claims from that "
        "paragraph.</small>"
        + _select("paragraph", options, " id='x-cite' aria-describedby='x-cite-h'")
        + "</div>"
        if options
        else ""
    )
    main = "" if quiet or 0 < len(odd) < n else " class='primary'"
    do = "Find these messages" if searches else "Save it"
    acts = f"<button type='submit'{main}>{do}</button>"
    if more:
        acts += (
            f"<button type='submit' name='go' value='another'>{'Find' if searches else 'Save it'}, "
            "then add another</button>"
        )
    # A form that came back may be taller than the window, so it does not stay in place then.
    return (
        f"<section class='k-card exb-form{'' if back else ' stay'}' id='add' "
        f"aria-labelledby='add-h'><h2 id='add-h'>Add an exhibit</h2>{who}"
        + page.form(
            "/exhibit/add",
            f"{name}{text}{cite}<div class='k-acts exb-press'>{acts}</div>"
            "<p class='exb-small'>Code searches, no AI. The report prints every exhibit. An "
            "exhibit never changes a verdict.</p>",
            cls="",
            back="/exhibits",
        )
        + "</section>"
    )

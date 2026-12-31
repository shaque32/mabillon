"""Exhibits in the case database: add, match, load, remove.

An exhibit is the expert's paste of a government exhibit's quoted messages. It is stored exactly
as pasted and never edited. Adding or removing one is an expert action in the audit log.
Its excerpts and matches are derived: match_exhibit() deletes and rewrites them, so a new import
or a new matcher version is applied by matching again. Every match written here passed
core/restore/match.verify against the stored message body; nothing else is ever written.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from core.contracts import (
    ExcerptSplit,
    Exhibit,
    ExhibitExcerpt,
    ExhibitMatch,
    MatchMethod,
    SourceRef,
    excerpt_id,
    exhibit_id,
    exhibit_match_id,
)
from core.identity import aliases
from core.restore.fold import fold
from core.restore.match import (
    DAY_RE,
    LABEL_END_RE,
    LABEL_SCAN,
    MATCHER_VERSION,
    WORD_RE,
    Found,
    Index,
    around,
    find,
    omitted,
    without_times,
)
from core.review import audit_log
from core.usable_time import usable_or_null

Clock = Callable[[], datetime]
MAX_EXHIBIT_CHARS = 100_000  # the review screen's form limit allows this much Cyrillic
MAX_LABEL_CHARS = 120
_BLANK_LINE_RE = re.compile(r"\n[ \t\f\v\r ]*\n")


class ExhibitError(Exception):
    pass


def _now(clock: Clock | None) -> datetime:
    return (clock or (lambda: datetime.now(UTC)))()


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------- splitting


def split_excerpts(text: str, split: ExcerptSplit) -> list[tuple[int, int]]:
    """(start, end) of each quoted message in the exhibit text, trimmed of surrounding spaces.

    line: every line is one message. block: blank lines separate messages, so a message that
    runs over several lines stays whole. Parts with no letter or digit are skipped.
    """
    if split is ExcerptSplit.LINE:
        bounds, pos = [], 0
        for line in text.splitlines(keepends=True):
            bounds.append((pos, pos + len(line)))
            pos += len(line)
    else:
        bounds, pos = [], 0
        for m in _BLANK_LINE_RE.finditer(text):
            bounds.append((pos, m.start()))
            pos = m.end()
        bounds.append((pos, len(text)))
    out = []
    for a, b in bounds:
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b - 1].isspace():
            b -= 1
        if any(ch.isalnum() for ch in text[a:b]):
            out.append((a, b))
    return out


# ---------------------------------------------------------------- what was searched


def searched_sources(conn: sqlite3.Connection) -> list[tuple]:
    """(id, file_name, fidelity, extraction_type, messages, first ts_utc, last ts_utc) for each
    source with messages, in id order. A date that is no usable time is neither first nor last."""
    timed = usable_or_null("m.ts_utc", "s.imported_at_utc")
    return list(
        conn.execute(
            "SELECT s.id, s.file_name, s.fidelity, s.extraction_type, COUNT(m.id),"  # noqa: S608
            f" MIN({timed}), MAX({timed}) FROM sources s JOIN messages m ON m.source_id = s.id"
            " GROUP BY s.id ORDER BY s.id"
        )
    )


FIDELITY_WORDS = {
    "curated_report": "examiner-curated report",
    "full_extraction": "full extraction",
    "unknown": "coverage unknown",
}


def searched_statement(conn: sqlite3.Connection) -> tuple[str, tuple[str, ...]]:
    """What a search covers, in plain words, and the ids of the sources searched."""
    srcs = searched_sources(conn)
    if not srcs:
        return (
            "No messages are imported in this case, so nothing was searched.",
            (),
        )
    total = sum(s[4] for s in srcs)
    parts = []
    for _sid, name, fidelity, extraction, n, first, last in srcs:
        span = f", {first[:10]} to {last[:10]} UTC" if first and last else ""
        parts.append(
            f"{name} ({FIDELITY_WORDS.get(fidelity, fidelity)}, {extraction.replace('_', ' ')}"
            f" extraction, {n:,} messages{span})"
        )
    text = (
        f"Searched the text of {total:,} messages in {len(srcs)} source"
        f"{'' if len(srcs) == 1 else 's'}: {'; '.join(parts)}. Matching tried exact, then "
        "tolerant (letter case, spacing and line breaks, quote and dash styles, Unicode form), "
        "then Cyrillic-Latin transliteration. Only message text was searched, not translations, "
        f"attachments, call logs, contacts or images. Matcher {MATCHER_VERSION}."
    )
    return text, tuple(s[0] for s in srcs)


# ---------------------------------------------------------------- writing


def add_exhibit(
    conn: sqlite3.Connection,
    label: str,
    text: str,
    split: ExcerptSplit,
    actor: str,
    paragraph_id: str | None = None,
    clock: Clock | None = None,
) -> Exhibit:
    """Store a pasted exhibit as an expert action, then match it."""
    if not actor.startswith("expert:") or len(actor) <= len("expert:"):
        raise ExhibitError("an exhibit is added by an expert")
    label = " ".join(label.split())
    if not label or len(label) > MAX_LABEL_CHARS:
        raise ExhibitError(f"name the exhibit (up to {MAX_LABEL_CHARS} characters)")
    if not text.strip():
        raise ExhibitError("paste the exhibit's quoted messages")
    if len(text) > MAX_EXHIBIT_CHARS:
        raise ExhibitError(f"the exhibit text is longer than {MAX_EXHIBIT_CHARS:,} characters")
    if not split_excerpts(text, split):
        raise ExhibitError("the exhibit text has no words to search for")
    if paragraph_id is not None and (
        conn.execute("SELECT 1 FROM govdoc_paragraphs WHERE id = ?", (paragraph_id,)).fetchone()
        is None
    ):
        raise ExhibitError("no such paragraph in the government document")
    now = _now(clock)
    ex = Exhibit(
        id=exhibit_id(label, text),
        label=label,
        paragraph_id=paragraph_id,
        text=text,
        sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        split=split,
        added_by=actor,
        added_at_utc=now,
    )
    if conn.execute("SELECT 1 FROM exhibits WHERE id = ?", (ex.id,)).fetchone():
        raise ExhibitError("this exhibit is already in the case")
    with conn:
        conn.execute(
            "INSERT INTO exhibits (id, label, paragraph_id, text, sha256, split, added_by,"
            " added_at_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (ex.id, ex.label, ex.paragraph_id, ex.text, ex.sha256, ex.split.value, actor)
            + (_iso(now),),
        )
        audit_log.append(
            conn,
            now,
            actor,
            "exhibit_add",
            {
                "exhibit_id": ex.id,
                "label": ex.label,
                "sha256": ex.sha256,
                "split": ex.split.value,
                "paragraph_id": ex.paragraph_id,
            },
        )
        _match(conn, ex, Index.from_db(conn), now)
    return ex


def remove_exhibit(
    conn: sqlite3.Connection, exhibit_id_: str, actor: str, clock: Clock | None = None
) -> None:
    if not actor.startswith("expert:") or len(actor) <= len("expert:"):
        raise ExhibitError("an exhibit is removed by an expert")
    ex = load_exhibit(conn, exhibit_id_)
    if ex is None:
        raise ExhibitError("no such exhibit")
    now = _now(clock)
    with conn:
        _clear(conn, ex.id)
        conn.execute("DELETE FROM exhibits WHERE id = ?", (ex.id,))
        audit_log.append(
            conn, now, actor, "exhibit_remove", {"exhibit_id": ex.id, "label": ex.label}
        )


def match_exhibits(
    conn: sqlite3.Connection, exhibit_ids: list[str] | None = None, clock: Clock | None = None
) -> int:
    """Match exhibits again (all of them by default), against the messages imported now."""
    exhibits = [e for e in load_exhibits(conn) if exhibit_ids is None or e.id in exhibit_ids]
    if not exhibits:
        return 0
    index = Index.from_db(conn)
    now = _now(clock)
    with conn:
        for ex in exhibits:
            _match(conn, ex, index, now)
    return len(exhibits)


def _clear(conn: sqlite3.Connection, ex_id: str) -> None:
    conn.execute(
        "DELETE FROM exhibit_matches WHERE excerpt_id IN"
        " (SELECT id FROM exhibit_excerpts WHERE exhibit_id = ?)",
        (ex_id,),
    )
    conn.execute("DELETE FROM exhibit_excerpts WHERE exhibit_id = ?", (ex_id,))


def derived_rows(
    conn: sqlite3.Connection, ex: Exhibit, index: Index
) -> tuple[list[tuple], list[tuple], tuple[str, ...], int]:
    """An exhibit's excerpt rows and match rows as matching it now writes them (in the
    exhibit_excerpts and exhibit_matches column order), the sources searched, and the matches
    dropped for failing verification. core/bundle/verify.py re-derives them with this."""
    searched, source_ids = searched_statement(conn)
    excerpts: list[tuple] = []
    matches: list[tuple] = []
    dropped = 0
    for seq, (a, b) in enumerate(split_excerpts(ex.text, ex.split), start=1):
        text = ex.text[a:b]
        outcome = find(text, index)
        dropped += outcome.dropped
        statement = searched
        if outcome.total > len(outcome.found):
            statement += (
                f" Found in {outcome.total:,} messages; the first {len(outcome.found)} are shown,"
                " so this text is too common to place on its own."
            )
        exc = ExhibitExcerpt(
            id=excerpt_id(ex.id, seq),
            exhibit_id=ex.id,
            seq=seq,
            char_start=a,
            char_end=b,
            text=text,
            searched=statement,
            source_ids=source_ids,
            matcher_version=MATCHER_VERSION,
        )
        excerpts.append(
            (
                exc.id,
                ex.id,
                seq,
                a,
                b,
                text,
                statement,
                json.dumps(list(source_ids)),
                MATCHER_VERSION,
            )
        )
        matches.extend(_match_values(exc.id, f) for f in outcome.found)
    return excerpts, matches, source_ids, dropped


def _match(conn: sqlite3.Connection, ex: Exhibit, index: Index, now: datetime) -> None:
    """Rewrite one exhibit's excerpts and matches. Runs inside the caller's transaction."""
    _clear(conn, ex.id)
    excerpts, matches, source_ids, dropped = derived_rows(conn, ex, index)
    conn.executemany(
        "INSERT INTO exhibit_excerpts (id, exhibit_id, seq, char_start, char_end, text,"
        " searched, source_ids_json, matcher_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        excerpts,
    )
    conn.executemany(
        "INSERT INTO exhibit_matches (id, excerpt_id, record_id, source_id, locator, method,"
        " spans_json, excerpt_spans_json, matcher_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        matches,
    )
    found = {m[1] for m in matches}
    matched = sum(e[0] in found for e in excerpts)
    audit_log.append(
        conn,
        now,
        "system",
        "exhibit_match",
        {
            "exhibit_id": ex.id,
            "matcher_version": MATCHER_VERSION,
            "excerpts_found": matched,
            "excerpts_not_found": len(excerpts) - matched,
            "matches_failed_verification": dropped,
            "source_ids": list(source_ids),
        },
    )


def _match_values(exc_id: str, f: Found) -> tuple:
    m = ExhibitMatch(
        id=exhibit_match_id(exc_id, f.record_id),
        excerpt_id=exc_id,
        record_id=f.record_id,
        ref=f.ref,
        method=f.method,
        spans=f.spans,
        excerpt_spans=f.excerpt_spans,
        matcher_version=MATCHER_VERSION,
    )
    return (
        m.id,
        exc_id,
        m.record_id,
        m.ref.source_id,
        m.ref.locator,
        m.method.value,
        json.dumps([list(s) for s in m.spans]),
        json.dumps([list(s) for s in m.excerpt_spans]),
        MATCHER_VERSION,
    )


# ---------------------------------------------------------------- reading


def _exhibit(r: tuple) -> Exhibit:
    return Exhibit(
        id=r[0],
        label=r[1],
        paragraph_id=r[2],
        text=r[3],
        sha256=r[4],
        split=ExcerptSplit(r[5]),
        added_by=r[6],
        added_at_utc=datetime.fromisoformat(r[7].replace("Z", "+00:00")),
    )


_EXHIBIT_COLS = "id, label, paragraph_id, text, sha256, split, added_by, added_at_utc"


def has_restore_tables(conn: sqlite3.Connection) -> bool:
    """False for a case database made before Context Restore (contracts 0.3.0)."""
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'exhibit_matches'"
        ).fetchone()
        is not None
    )


def load_exhibits(conn: sqlite3.Connection) -> list[Exhibit]:
    if not has_restore_tables(conn):
        return []
    rows = conn.execute(f"SELECT {_EXHIBIT_COLS} FROM exhibits ORDER BY added_at_utc, id")  # noqa: S608
    return [_exhibit(r) for r in rows]


def load_exhibit(conn: sqlite3.Connection, ex_id: str) -> Exhibit | None:
    r = conn.execute(f"SELECT {_EXHIBIT_COLS} FROM exhibits WHERE id = ?", (ex_id,)).fetchone()  # noqa: S608
    return _exhibit(r) if r else None


_EXCERPT_COLS = (
    "id, exhibit_id, seq, char_start, char_end, text, searched, source_ids_json, matcher_version"
)


def _excerpt(r: tuple) -> ExhibitExcerpt:
    return ExhibitExcerpt(
        id=r[0],
        exhibit_id=r[1],
        seq=r[2],
        char_start=r[3],
        char_end=r[4],
        text=r[5],
        searched=r[6],
        source_ids=tuple(json.loads(r[7])),
        matcher_version=r[8],
    )


def load_excerpts(conn: sqlite3.Connection, ex_id: str) -> list[ExhibitExcerpt]:
    rows = conn.execute(
        f"SELECT {_EXCERPT_COLS} FROM exhibit_excerpts WHERE exhibit_id = ? ORDER BY seq",  # noqa: S608
        (ex_id,),
    )
    return [_excerpt(r) for r in rows]


def load_excerpt(conn: sqlite3.Connection, exc_id: str) -> ExhibitExcerpt | None:
    r = conn.execute(
        f"SELECT {_EXCERPT_COLS} FROM exhibit_excerpts WHERE id = ?",  # noqa: S608
        (exc_id,),
    ).fetchone()
    return _excerpt(r) if r else None


def _match_row(r: tuple) -> ExhibitMatch:
    return ExhibitMatch(
        id=r[0],
        excerpt_id=r[1],
        record_id=r[2],
        ref=SourceRef(source_id=r[3], locator=r[4]),
        method=MatchMethod(r[5]),
        spans=tuple(tuple(s) for s in json.loads(r[6])),
        excerpt_spans=tuple(tuple(s) for s in json.loads(r[7])),
        matcher_version=r[8],
    )


_MATCH_COLS = (
    "x.id, x.excerpt_id, x.record_id, x.source_id, x.locator, x.method, x.spans_json,"
    " x.excerpt_spans_json, x.matcher_version"
)


def load_matches(conn: sqlite3.Connection, exc_id: str) -> list[ExhibitMatch]:
    rows = conn.execute(
        f"SELECT {_MATCH_COLS} FROM exhibit_matches x JOIN messages m ON m.id = x.record_id"  # noqa: S608
        " WHERE x.excerpt_id = ? ORDER BY x.source_id, m.ts_utc, x.record_id",
        (exc_id,),
    )
    return [_match_row(r) for r in rows]


def load_match(conn: sqlite3.Connection, match_id: str) -> ExhibitMatch | None:
    r = conn.execute(
        f"SELECT {_MATCH_COLS} FROM exhibit_matches x WHERE x.id = ?",  # noqa: S608
        (match_id,),
    ).fetchone()
    return _match_row(r) if r else None


@dataclass(frozen=True)
class Tally:
    """How many of an exhibit's quoted messages were found, as every screen, the report and the
    request letter count them."""

    found: int
    quoted: int  # the excerpts counted as quoted messages
    aside: frozenset[str]  # excerpt ids not counted: what an exhibit prints beside a message
    searched: bool  # False when no message was in the case to search
    # found excerpts where the exhibit prints, beside the words matched, more than a time and a
    # name the case holds in front of them: the rest may belong to the message quoted
    unsure: frozenset[str] = frozenset()

    @property
    def missing(self) -> int:
        return self.quoted - self.found


class _Names:
    """The names an exhibit may print beside a message: the case's accounts, contacts, persons
    and the other names the expert gave them."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.by_word: dict[str, list[tuple[frozenset[str], str]]] = {}  # word -> names holding it
        stored = conn.execute(
            "SELECT identifier FROM accounts UNION SELECT display_name FROM accounts"
            " UNION SELECT identifier FROM contacts UNION SELECT name FROM contacts"
            " UNION SELECT name FROM persons"
        )
        # each once: a large phone holds thousands, and an account's name is often a contact's too
        for name in {r[0] for r in stored if r[0]} | {a.alias for a in aliases.stored(conn)}:
            words = _words(name)
            for w in words:
                self.by_word.setdefault(w, []).append((words, name))

    def holds(self, text: str, sure: bool = False) -> bool:
        """The text is a name, or words of one ("Petrov" for "Daniel Petrov"). With sure, words of
        one count only where both write them with a capital: "gym" of "Jake gym" may be a word."""
        words = _words(text)
        return bool(words) and any(
            words == n or (words <= n and (not sure or words <= _capitals(name) & _capitals(text)))
            for n, name in self.by_word.get(min(words), ())
        )


def _words(text: str) -> frozenset[str]:
    """A name's words; a telephone number is one word, however it is spaced or marked and with or
    without its country code (only to read what an exhibit prints, never to link accounts)."""
    digits = re.sub(r"[\W_]", "", text.split("@", 1)[0] or text)
    if digits.isdigit():
        return frozenset({digits[-10:]})
    return frozenset(WORD_RE.findall(fold(text).text))


def _capitals(text: str) -> frozenset[str]:
    """Its words that start with a capital, or are in a script that has none, folded."""
    return frozenset(w for x in WORD_RE.findall(text) if not x[0].islower() for w in _words(x))


def _beside_a_message(text: str, names: _Names) -> bool:
    """The text is only a name, a time, or one word printed beside them ("Petrov", "8:03 PM",
    "Petrov: ok"), so the search cannot say whether a quoted message is in the records."""
    if names.holds(without_times(text, days=True)) or not WORD_RE.search(DAY_RE.sub(" ", text)):
        return True
    rest = without_times(text)
    label = rest != text
    stop = min(len(rest), LABEL_SCAN)
    for m in (*LABEL_END_RE.finditer(rest, 0, stop), *re.finditer(r"\n", rest[:stop])):
        if names.holds(rest[: m.end()]):
            rest, label = rest[m.end() :], True
            break
    return label and len(WORD_RE.findall(rest)) <= 1


def _more_beside(text: str, m: ExhibitMatch, names: _Names) -> bool:
    """The exhibit prints more beside the words matched than a time and a known name in front of
    them. A time after them may be the message's own last word ("meet me at 8:03 PM")."""
    return bool(WORD_RE.search(text, m.excerpt_spans[-1][1])) or not _known_label(
        text[: m.excerpt_spans[0][0]], names
    )


def _known_label(before: str, names: _Names) -> bool:
    rest = without_times(before, days=True)
    return not WORD_RE.search(rest) or names.holds(rest, sure=True)


def known_label(conn: sqlite3.Connection, before: str) -> bool:
    """What an exhibit prints in front of a message is only a time and a name the case holds."""
    return _known_label(before, _Names(conn))


def tally(conn: sqlite3.Connection, ex_id: str) -> Tally:
    """Count an exhibit's quoted messages and those found, as last searched. A name, a time, or
    one word beside them is no quoted message, unless it is the whole text of a message found."""
    excerpts = load_excerpts(conn, ex_id)
    names = _Names(conn) if excerpts else None
    found, aside, unsure = 0, set(), set()
    for x in excerpts:
        matches = load_matches(conn, x.id)
        if names is not None and _beside_a_message(x.text, names):
            if not any(_whole(conn, m) for m in matches):
                aside.add(x.id)
                continue
        found += bool(matches)
        if names is not None and any(_more_beside(x.text, m, names) for m in matches):
            unsure.add(x.id)
    return Tally(
        found,
        len(excerpts) - len(aside),
        frozenset(aside),
        any(x.source_ids for x in excerpts),
        frozenset(unsure),
    )


def _whole(conn: sqlite3.Connection, m: ExhibitMatch) -> bool:
    (body,) = conn.execute("SELECT body FROM messages WHERE id = ?", (m.record_id,)).fetchone()
    rest = (*around(body, m.spans), *omitted(body, m.spans))
    return not any(WORD_RE.search(t) for t in rest)


def imported_since(conn: sqlite3.Connection, ex_id: str) -> frozenset[str]:
    """The sources imported after the exhibit was last searched, by the audit log. A source is
    named after its file, so one that replaced another of the same name has its id."""
    last = conn.execute(
        "SELECT MAX(seq) FROM audit_log WHERE action = 'exhibit_match'"
        " AND json_extract(payload_json, '$.exhibit_id') = ?",
        (ex_id,),
    ).fetchone()[0]
    if last is None:
        return frozenset()
    rows = conn.execute(
        "SELECT json_extract(payload_json, '$.source_id') FROM audit_log"
        " WHERE seq > ? AND action = 'import'",
        (last,),
    )
    return frozenset(r[0] for r in rows if r[0])


def stale_reason(conn: sqlite3.Connection, ex_id: str) -> str | None:
    """Why an exhibit's stored matches may be out of date, or None if they are current."""
    excerpts = load_excerpts(conn, ex_id)
    if not excerpts:
        return "This exhibit has not been searched yet."
    if any(x.matcher_version != MATCHER_VERSION for x in excerpts):
        return "It was searched with an older matcher version."
    _, now_ids = searched_statement(conn)
    if set(excerpts[0].source_ids) != set(now_ids) or imported_since(conn, ex_id) & set(now_ids):
        return "Sources were imported or removed after it was searched."
    return None

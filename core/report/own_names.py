"""A record's own name that holds a word Mabillon never prints, shown in quotation marks.

Telegram names a closed account "Deleted Account". Printed bare, "sent by telegram 5551234 (Deleted
Account)" could be read as Mabillon saying that something was deleted, so such a name of an account,
a contact, a person, a thread or a phone is put in quotation marks wherever a page or the report
prints it, also in the line Mabillon writes for a cited call. Any other stored value made of
ordinary words, such as a file called "not guilty", is marked too: with no marks nobody could tell
it from Mabillon's own words.

The marks never make a page pass the word check (core/audit/record_words.py): a name gets them only
where that check already takes its words for the record's, beside its app or number or in another
place where Mabillon prints a name. A sentence that says "the leader" of its own is left as it is,
also when a contact has that name, and is refused (Claude duet on PR 380).

No other name changes, and nothing inside a quoted message does: when a message, a translation, a
claim or the document holds a name's words, a cited span that is just those words may be a quote, so
it is printed as it is. A call's line is marked unless such a text holds that whole line."""

from __future__ import annotations

import html
import re
import sqlite3
from collections.abc import Iterable

from core.audit.invariants import (
    EXPERT_SPAN,
    FORBIDDEN_WORDS,
    QUOTED_SPAN,
    WITHHELD_WORD,
    WORDS,
)
from core.audit.record_words import NAME_FIELDS, TEXT_FIELDS, RecordWords, ordinary

_NAMES = (
    ("accounts", "display_name"),
    ("contacts", "name"),
    ("persons", "name"),
    ("person_aliases", "alias"),
    ("threads", "title"),
    ("devices", "label"),
    ("messages", "sender_raw"),
    ("messages", "forwarded_from_raw"),
    ("message_recipients", "raw"),
)
_NUMBERED = (("accounts", "identifier", "display_name"), ("contacts", "identifier", "name"))
_TOKEN = re.compile(r"(<[^>]*>)")
_CITED = re.compile(r"<span class=['\"]q['\"]>")
_SAID = re.compile(r"<span class=['\"]said['\"]>")  # what a person typed: as they typed it
# Mabillon's own line for a cited call, whole: "Incoming call from A to B, 5 s". No sentence of the
# document or of a message starts like that and goes on to say "to".
_CALL = re.compile(
    r"\A(?:incoming|outgoing|missed|unknown)(?: \S+){0,3}? call from \S.* to \S", re.I | re.S
)
_LEFT_OUT = (QUOTED_SPAN, EXPERT_SPAN, WITHHELD_WORD)  # what the word check does not read
_TAG_NAME = re.compile(r"</?([a-zA-Z0-9]+)")
_LEAVE = frozenset({"blockquote", "textarea", "script", "style"})  # as they are
_CLOSE = {"'": "'", '"': '"', "\u201c": "\u201d", "\u2018": "\u2019"}


def _held(conn: sqlite3.Connection, select: str, table: str, column: str) -> list[tuple]:
    """The rows of one column that hold one of the words; none for a table or column it lacks."""
    have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    if column not in have:
        return []
    where = " OR ".join(f"{column} LIKE ?" for _ in WORDS)
    return [
        row
        for row in conn.execute(
            f"SELECT DISTINCT {select} FROM {table} WHERE {where}",  # noqa: S608 - names above
            [f"%{w}%" for w in WORDS],
        )
        if FORBIDDEN_WORDS.search(row[-1])
    ]


def _folded(text: str) -> str:
    """With each run of spaces and line breaks as one space, as a page may print a quote."""
    return " ".join(text.split())


def _own_text(parts: list[str]) -> dict[int, tuple[str, int]]:
    """For each text between tags that is Mabillon's own: the text the word check reads there and
    where this one starts in it. The check leaves out a cited or typed span whole, tags and all, so
    the texts on both sides of it are one."""
    out: dict[int, tuple[str, int]] = {}
    here: list[tuple[int, str]] = []

    def close() -> None:
        text, at = "".join(t for _, t in here), 0
        for index, piece in here:
            out[index] = (text, at)
            at += len(piece)
        here.clear()

    at = 0
    while at < len(parts):  # texts at the even places, tags at the odd ones
        if at % 2 == 0:
            here.append((at, html.unescape(parts[at])))
        elif any(p.fullmatch("".join(parts[at : at + 3])) for p in _LEFT_OUT):
            at += 2
        else:
            close()
        at += 1
    close()
    return out


def _only_the_word(name: str) -> bool:
    """A name that is only the word, or the word and marks ("deleted.")."""
    return not re.search(r"\w", FORBIDDEN_WORDS.sub("", name))


def _quoted_spans(text: str) -> list[tuple[int, int]]:
    """Where the text stands between quotation marks, each mark paired with the next that can
    close it (an apostrophe inside a word cannot)."""
    out, at = [], 0
    while at < len(text):
        close = _CLOSE.get(text[at])
        if close is not None and not (at and text[at - 1].isalnum()):
            stop = text.find(close, at + 1)
            while stop != -1 and stop + 1 < len(text) and text[stop + 1].isalnum():
                stop = text.find(close, stop + 1)
            if stop != -1:
                out.append((at, stop))
                at = stop
        at += 1
    return out


def _any_of(names: set[str]) -> re.Pattern[str] | None:
    """Any of the names, whole. A name that is only the word itself ("Leader") is a name only in
    brackets after its number, as a check prints an account."""
    forms = [
        rf"(?<=\d \(){re.escape(n)}(?=\))" if _only_the_word(n) else rf"(?<!\w){re.escape(n)}(?!\w)"
        for n in sorted(names, key=len, reverse=True)
    ]
    return re.compile("|".join(forms)) if forms else None


class OwnNames:
    """The names of one case that hold one of the words, read once. `typed`: names a person gave
    that the case may not hold (the examiner's, the cases')."""

    def __init__(
        self,
        conn: sqlite3.Connection | None,
        typed: Iterable[str] = (),
        records: RecordWords | None = None,
    ) -> None:
        """`records`: the case's words, when the caller has read them, with the same `typed`."""
        typed = list(typed)
        self._records = records or RecordWords(conn, WORDS, typed)
        plain = {n for n in typed if FORBIDDEN_WORDS.search(n)}
        names: set[str] = set()
        self._parties: set[str] = set()  # "number (name)", as a page prints a party
        self._texts: list[str] = []  # what may be quoted, where it holds one of the words
        self._cited: set[str] = set()  # the names no such text holds
        if conn is not None:
            names = {v for t, c in _NAMES for (v,) in _held(conn, c, t, c)}
            plain |= {v for t, c in NAME_FIELDS for (v,) in _held(conn, c, t, c)}
            plain |= {v.partition(":")[2] for (v,) in _held(conn, "actor", "audit_log", "actor")}
            for table, number, name in _NUMBERED:
                rows = _held(conn, f"{number}, {name}", table, name)
                self._parties |= {f"{ident} ({shown})" for ident, shown in rows}
            if names:
                texts = [v for t, c in TEXT_FIELDS for (v,) in _held(conn, c, t, c)]
                self._texts = [_folded(t) for t in texts]
            whole = {n: re.compile(rf"(?<!\w){re.escape(_folded(n))}(?!\w)") for n in names}
            self._cited = {n for n in names if not any(whole[n].search(t) for t in self._texts)}
        self._own = _any_of(names | {v for v in plain if ordinary(v) and not _only_the_word(v)})
        self._called = _any_of(names)

    def _marked(
        self, text: str, names: re.Pattern[str] | None, own: tuple[str, int] | None = None
    ) -> str:
        """Each whole name in the text, outside quotation marks. In Mabillon's own text (`own`: the
        text the word check reads there, and where this one starts in it) only where the check
        takes the name for the record's as it stands."""
        if names is None or not FORBIDDEN_WORDS.search(text):
            return text
        plain = html.unescape(text)
        quoted = _quoted_spans(plain)

        def mark(m: re.Match[str]) -> str:
            if any(a <= m.start() and m.end() <= b for a, b in quoted):
                return m[0]
            if own and not self._records.stands(own[0], own[1] + m.start(), own[1] + m.end()):
                return m[0]
            return f"\u201c{m[0]}\u201d"

        out = names.sub(mark, plain)
        return text if out == plain else html.escape(out)

    def _in_citation(self, text: str, before: str) -> str:
        """A cited span that is a name, a party's number and name, or a call's line; never the
        words of a message."""
        plain = html.unescape(text)
        if plain in self._cited and before[-1:] not in _CLOSE:
            return f"\u201c{text}\u201d"
        if (plain in self._parties or _CALL.match(plain)) and not any(
            _folded(plain) in t for t in self._texts
        ):
            return self._marked(text, self._called)
        return text

    def quote(self, page: str) -> str:
        """The page with such names in quotation marks; any other page comes back as it is."""
        if self._own is None or not FORBIDDEN_WORDS.search(page):
            return page
        out: list[str] = []
        leave = 0
        before, span = "", None
        parts = _TOKEN.split(page)
        own = _own_text(parts)
        for at, part in enumerate(parts):
            if part.startswith("<"):
                tag = _TAG_NAME.match(part)
                if tag and tag[1].lower() in _LEAVE:
                    leave += -1 if part.startswith("</") else 1
                span = (
                    _CITED if _CITED.fullmatch(part) else _SAID if _SAID.fullmatch(part) else None
                )
            elif part:
                shown = part
                if not leave and span is not _SAID:
                    shown = (
                        self._in_citation(part, before)
                        if span
                        else self._marked(part, self._own, own.get(at, (html.unescape(part), 0)))
                    )
                before = part
                part = shown
            out.append(part)
        return "".join(out)


def quote_names(
    page: str,
    conn: sqlite3.Connection | None,
    typed: Iterable[str] = (),
    records: RecordWords | None = None,
) -> str:
    """The page with such names in quotation marks (`OwnNames`)."""
    return OwnNames(conn, typed, records).quote(page) if FORBIDDEN_WORDS.search(page) else page

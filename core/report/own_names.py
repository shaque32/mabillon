"""A record's own name that holds a word Mabillon never prints, shown in quotation marks.

Telegram names a closed account "Deleted Account". Printed bare, "sent by telegram 5551234 (Deleted
Account)" could be read as Mabillon saying that something was deleted, so such a name of an account,
a contact, a person, a thread or a phone is put in quotation marks wherever a page or the report
prints it. No other name changes, and nothing inside a citation or a quoted message does: those are
the record's words, printed as they are."""

from __future__ import annotations

import html
import re
import sqlite3

from core.audit.invariants import FORBIDDEN_WORDS, WORDS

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
_CITED = re.compile(r"<span class=['\"](?:q|said)['\"]>")
_TAG_NAME = re.compile(r"</?([a-zA-Z0-9]+)")
_LEAVE = frozenset({"blockquote", "textarea", "script", "style", "title"})  # as they are
_CLOSE = {"'": "'", '"': '"', "\u201c": "\u201d", "\u2018": "\u2019"}


def _names(conn: sqlite3.Connection) -> tuple[set[str], set[str]]:
    """The names that hold one of the words, and "number (name)" as a page prints a party."""
    like = [f"%{w}%" for w in WORDS]
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}

    def held(select: str, table: str, column: str) -> list[tuple]:
        where = " OR ".join(f"{column} LIKE ?" for _ in like)
        return conn.execute(
            f"SELECT DISTINCT {select} FROM {table} WHERE {where}",  # noqa: S608 - names above
            like,
        ).fetchall()

    names = {
        v
        for table, column in _NAMES
        if table in tables
        for (v,) in held(column, table, column)
        if FORBIDDEN_WORDS.search(v)
    }
    parties = {
        f"{number} ({name})"
        for table, number_col, column in _NUMBERED
        if table in tables
        for number, name in held(f"{number_col}, {column}", table, column)
        if FORBIDDEN_WORDS.search(name)
    }
    return names, parties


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


def _in_text(text: str, names: set[str]) -> str:
    """Mabillon's own sentence: each whole name in it, outside quotation marks. A name that is
    only the word itself ("Leader") is a name only in brackets after its number."""
    if not FORBIDDEN_WORDS.search(text):
        return text
    plain = html.unescape(text)
    quoted = _quoted_spans(plain)
    forms = [
        rf"(?<!\w){re.escape(n)}(?!\w)" if FORBIDDEN_WORDS.sub("", n).strip()
        # after its number, as a check prints an account
        else rf"(?<=\d \(){re.escape(n)}(?=\))"
        for n in sorted(names, key=len, reverse=True)
    ]  # fmt: skip

    def mark(m: re.Match[str]) -> str:
        if any(a <= m.start() and m.end() <= b for a, b in quoted):
            return m[0]
        return f"\u201c{m[0]}\u201d"

    out = re.sub("|".join(forms), mark, plain)
    return text if out == plain else html.escape(out)


def _in_citation(text: str, before: str, names: set[str], parties: set[str]) -> str:
    """A cited span that is a name, or a party's number and name; never a longer one."""
    plain = html.unescape(text)
    if plain in names and before[-1:] not in _CLOSE:
        return f"\u201c{text}\u201d"
    if plain in parties:
        number, _, name = text.partition(" (")
        return f"{number} (\u201c{name[:-1]}\u201d)"
    return text


def quote_names(page: str, conn: sqlite3.Connection) -> str:
    """The page with such names in quotation marks; any other page comes back as it is."""
    if not FORBIDDEN_WORDS.search(page):
        return page
    names, parties = _names(conn)
    if not names:
        return page
    out: list[str] = []
    leave = 0
    before, cited = "", False
    for part in _TOKEN.split(page):
        if part.startswith("<"):
            tag = _TAG_NAME.match(part)
            if tag and tag[1].lower() in _LEAVE:
                leave += -1 if part.startswith("</") else 1
            cited = bool(_CITED.fullmatch(part))
        elif part:
            shown = part
            if not leave:
                shown = (
                    _in_citation(part, before, names, parties) if cited else _in_text(part, names)
                )
            before = part
            part = shown
        out.append(part)
    return "".join(out)

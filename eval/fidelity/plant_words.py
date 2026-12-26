"""Plant one fault at a time anywhere a page shows words, whatever part of the page they stand in.

The other planter (plant_faults.py) plants in places the tracer is known to read. This one knows
nothing of how a page is built: it takes any time, date, zone, direction, party, name, app, length,
number, place, "not", or plain word a page shows (hover titles and labels included), any row or
list line, and any link to a record, picked at random, and changes that one thing. What it plants
is written so that the page still looks like a page. It also adds: a sentence or a label the page
never had, inside any element. Imports nothing from core/ or ui/.
"""

from __future__ import annotations

import html
import random
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

APPS = (
    "Facebook Messenger", "Kik Messenger", "WhatsApp", "Telegram", "Snapchat", "Instagram",
    "iMessage", "Discord", "Signal", "TextNow", "Viber", "Skype", "Wickr", "Kik", "SMS", "MMS",
)  # fmt: skip
_OTHER = {
    "incoming": "outgoing",
    "outgoing": "incoming",
    "received": "sent",
    "sent": "received",
    "inbound": "outbound",
    "outbound": "inbound",
}
_MONTHS = "January February March April May June July August September October November December"
_MONTH = "|".join(_MONTHS.split())
_ZONES = {"EST": "EDT", "EDT": "EST", "UTC": "EST"}
_HIDDEN = re.compile(r"<(script|style)\b.*?</\1>|<!--.*?-->|<!doctype[^>]*>", re.S | re.I)
_TAG = re.compile(r"<[^>]*>")
# the attributes a person reads or hears (page_tree.SAID), and none of a hidden field
_ATTR = re.compile(r"\s(title|aria-label|alt|placeholder|value)=(?:'([^']*)'|\"([^\"]*)\")")


@dataclass(frozen=True)
class Edit:
    at: int
    end: int
    new: str
    what: str


def visible(page: str) -> str:
    """The page with everything a person does not see blanked out, each place kept."""
    out = list(page)

    def blank(a: int, b: int) -> None:
        out[a:b] = "\x00" * (b - a)

    for m in _HIDDEN.finditer(page):
        blank(*m.span())
    for m in _TAG.finditer("".join(out)):
        keep = []
        tag = m[0]
        if not (tag.startswith("<input") and re.search(r"type=['\"]hidden", tag)):
            for a in _ATTR.finditer(tag):
                g = 2 if a.group(2) is not None else 3
                keep.append((m.start() + a.start(g), m.start() + a.end(g)))
        at = m.start()
        for a, b in keep:
            blank(at, a)
            at = b
        blank(at, m.end())
    return "".join(out)


def _keep_case(old: str, new: str) -> str:
    return new.upper() if old.isupper() else new.capitalize() if old[:1].isupper() else new


class Words:
    """The things of one case a plant may put in another's place."""

    def __init__(self, case_db: Path) -> None:
        c = sqlite3.connect(f"file:{case_db}?mode=ro", uri=True)
        try:
            who = c.execute("SELECT identifier, display_name FROM accounts").fetchall()
            self.ids = sorted({i for i, _ in who if i and len(i) >= 5})
            who += c.execute("SELECT identifier, name FROM contacts").fetchall()
            self.names = sorted({n for i, n in who if n and n != i and len(n) >= 3})
            self.locators = sorted(
                {r[0] for t in ("messages", "calls") for r in c.execute(f"SELECT locator FROM {t}")}  # noqa: S608
            )
            self.records = [
                r[0]
                for r in c.execute("SELECT id FROM messages UNION SELECT id FROM calls ORDER BY 1")
            ]
        finally:
            c.close()


def _pick(rng: random.Random, found: list[Edit]) -> Edit | None:
    return rng.choice(found) if found else None


Plant = Callable[[str, str, Words, random.Random], Edit | None]


def _change(pat: str, new: Callable[[re.Match[str], random.Random], str | None]) -> Plant:
    rx = re.compile(pat)

    def plant(page: str, seen: str, w: Words, rng: random.Random) -> Edit | None:
        found = list(rx.finditer(seen))
        for _ in range(20):
            if not found:
                return None
            m = rng.choice(found)
            to = new(m, rng)
            if to is not None and to != m[0]:
                return Edit(m.start(), m.end(), to, f"{m[0]!r} -> {to!r}")
        return None

    return plant


def _step(m: re.Match[str], g: str, top: int, low: int, rng: random.Random) -> str:
    """The match with one of its numbers moved by one, inside its own range."""
    old = int(m[g])
    new = old + 1 if old < top and (old == low or rng.random() < 0.5) else old - 1
    a, b = m.start(g) - m.start(), m.end(g) - m.start()
    return (
        m[0][:a]
        + str(new).zfill(
            len(m[g]) if m[g].startswith("0") or len(m[g]) == 2 and new < 10 and low == 0 else 1
        )
        + m[0][b:]
    )


_CLOCK = r"(?<![\d:])(?P<h>\d{1,2}):(?P<m>\d\d)(?P<s>:\d\d)?(?![\d:])"


def _other_id(kind: str) -> Plant:
    def plant(page: str, seen: str, w: Words, rng: random.Random) -> Edit | None:
        pool = getattr(w, kind)
        have = [x for x in pool if html.escape(x, quote=False) in seen]
        rng.shuffle(have)
        for x in have[:40]:
            old = html.escape(x, quote=False)
            at = [m.start() for m in re.finditer(rf"(?<![\w.+]){re.escape(old)}(?![\w@])", seen)]
            others = [y for y in pool if y != x and y.casefold() != x.casefold()]
            if at and others:
                a, new = rng.choice(at), html.escape(rng.choice(others), quote=False)
                return Edit(a, a + len(old), new, f"{old!r} -> {new!r}")
        return None

    return plant


def swapped_ends(page: str, seen: str, w: Words, rng: random.Random) -> Edit | None:
    """ "A to B" said as "B to A"."""
    ident = r"\+?\d[\d ().\-]{5,}\d(?:@[\w.]+)?"
    side = rf"(?:{ident})(?: \([^()\x00]{{1,40}}\))?"
    found = [
        m for m in re.finditer(rf"(?P<a>{side}) (?:to|and) (?P<b>{side})", seen) if m["a"] != m["b"]
    ]
    if not found:
        return None
    m = rng.choice(found)
    mid = m[0][len(m["a"]) : -len(m["b"])]
    return Edit(m.start(), m.end(), f"{m['b']}{mid}{m['a']}", f"{m[0]!r} turned round")


@lru_cache(maxsize=64)
def _blocks(page: str, tags: str) -> list[tuple[int, int]]:
    """Rows and list lines that hold no other of their kind and say something."""
    out = []
    for m in re.finditer(rf"<({tags})\b[^>]*>(?:(?!<\1\b).)*?</\1>", page, re.S):
        if re.search(r"\w", re.sub(r"<[^>]*>", "", m[0])):
            out.append(m.span())
    return out


def row_gone(page: str, seen: str, w: Words, rng: random.Random) -> Edit | None:
    found = _blocks(page, "tr|li")
    if not found:
        return None
    a, b = rng.choice(found)
    return Edit(a, b, "", f"left out: {_said(page[a:b])}")


def row_twice(page: str, seen: str, w: Words, rng: random.Random) -> Edit | None:
    found = _blocks(page, "tr|li")
    if not found:
        return None
    a, b = rng.choice(found)
    return Edit(b, b, page[a:b], f"shown twice: {_said(page[a:b])}")


def rows_swapped(page: str, seen: str, w: Words, rng: random.Random) -> Edit | None:
    """Two rows next to each other in the other order."""
    found = _blocks(page, "tr|li")
    pairs = [
        (x, y)
        for x, y in zip(found, found[1:], strict=False)
        if not page[x[1] : y[0]].strip() and _said(page[slice(*x)]) != _said(page[slice(*y)])
    ]
    if not pairs:
        return None
    (a, b), (c, d) = rng.choice(pairs)
    new = page[c:d] + page[b:c] + page[a:b]
    return Edit(a, d, new, f"order changed: {_said(page[a:b])} | {_said(page[c:d])}")


def block_gone(page: str, seen: str, w: Words, rng: random.Random) -> Edit | None:
    """A whole block (a section, a card, a table, a list, a fold) taken out."""
    start = max(page.find("<body"), 0)
    found = list(re.compile(r"<(section|article|div|table|ul|ol|details)\b").finditer(page, start))
    for _ in range(20):
        if not found:
            return None
        m = rng.choice(found)
        deep = 0
        for t in re.compile(rf"<(/?){m[1]}\b[^>]*>").finditer(page, m.start()):
            deep += -1 if t[1] else 1
            if deep == 0:
                said = _said(page[m.start() : t.end()])
                if re.search(r"\w", said):
                    return Edit(
                        m.start(), t.end(), "", f"{page[m.start() : m.start() + 40]!r}: {said}"
                    )
                break
    return None


def _said(x: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", x)).split())[:70]


def other_side(page: str, seen: str, w: Words, rng: random.Random) -> Edit | None:
    """A bubble drawn on the other side of the conversation."""
    found = list(re.finditer(r"<li class='msg( out)?( target)?'", page))
    if not found:
        return None
    m = rng.choice(found)
    new = f"<li class='msg{'' if m[1] else ' out'}{m[2] or ''}'"
    return Edit(m.start(), m.end(), new, "bubble on the other side")


def other_link(page: str, seen: str, w: Words, rng: random.Random) -> Edit | None:
    """A link to a record that opens another."""
    found = list(re.finditer(r"href=['\"][^'\"]*?\bid=((?:msg|call)[^'\"&#]*)", page))
    if not found:
        return None
    m = rng.choice(found)
    from urllib.parse import quote, unquote

    others = [r for r in w.records if r != unquote(m[1])]
    if not others:
        return None
    new = quote(rng.choice(others), safe="")
    return Edit(m.start(1), m.end(1), new, f"link to {unquote(m[1])} opens {unquote(new)}")


def _name_of_day(m: re.Match[str], rng: random.Random) -> str:
    names = _MONTHS.split()
    return m[0].replace(m["mon"], names[(names.index(m["mon"]) + 1) % 12], 1)


def _word_out(m: re.Match[str], rng: random.Random) -> str:
    return ""


def _word_other(m: re.Match[str], rng: random.Random) -> str:
    w = m[0]
    i = rng.randrange(len(w))
    c = chr((ord(w[i].lower()) - 97 + rng.randrange(1, 26)) % 26 + 97)
    return w[:i] + _keep_case(w[i], c) + w[i + 1 :]


def _digit(m: re.Match[str], rng: random.Random) -> str:
    i = rng.choice([k for k, c in enumerate(m[0]) if c.isdigit()])
    return m[0][:i] + str((int(m[0][i]) + rng.randrange(1, 10)) % 10) + m[0][i + 1 :]


def piece_gone(page: str, seen: str, w: Words, rng: random.Random) -> Edit | None:
    """A whole piece of text between two tags left out."""
    found = [m for m in re.finditer(r"[^\x00]+", seen) if re.search(r"\w", m[0])]
    if not found:
        return None
    m = rng.choice(found)
    return Edit(m.start(), m.end(), "", f"left out: {html.unescape(m[0])[:70]!r}")


_ADDED = (
    "The sender removed it at 3:02 AM.",
    "Sent from another phone.",
    "An expert confirmed this.",
    "2 more records were left out.",
)
# an element a browser draws: words stand right inside its start or its end, a label on it
_DRAWN = re.compile(
    r"<(?P<end>/?)(?!(?:html|body|script|style|br|hr|img|input|link|meta|wbr|svg|path|circle|line"
    r"|rect)\b)[a-z][a-z0-9]*\b[^>]*>"
)


@lru_cache(maxsize=64)
def _drawn(page: str) -> list[tuple[int, int, bool]]:
    """The tags of a page's body, start and end, and whether each one closes."""
    hidden = [
        m.span() for m in re.finditer(r"<(script|style|svg)\b.*?</\1>|<!--.*?-->", page, re.S)
    ]
    return [
        (*m.span(), bool(m["end"]))
        for m in _DRAWN.finditer(page, max(page.find("<body"), 0))
        if not any(a < m.start() < b for a, b in hidden)
    ]


def words_added(page: str, seen: str, w: Words, rng: random.Random) -> Edit | None:
    """A sentence the page never had, first or last inside any element: a cell, but also a row, a
    table or a list, between the parts a reader looks for."""
    found = _drawn(page)
    if not found:
        return None
    a, b, closes = rng.choice(found)
    new, at = rng.choice(_ADDED), a if closes else b
    return Edit(
        at,
        at,
        f" {new} ",
        f"added {new!r} {'at the end' if closes else 'inside'} of {page[a:b][:60]!r}",
    )


def label_added(page: str, seen: str, w: Words, rng: random.Random) -> Edit | None:
    """The same, as a label a person hovers over or hears, on any element that has none."""
    found = [b for a, b, closes in _drawn(page) if not closes and "aria-label" not in page[a:b]]
    if not found:
        return None
    at, new = rng.choice(found) - 1, rng.choice(_ADDED)
    return Edit(at, at, f' aria-label="{new}"', f"a label {new!r} added")


PLANTS: dict[str, Plant] = {
    "words added": words_added,
    "label added": label_added,
    "time's minute": _change(_CLOCK, lambda m, r: _step(m, "m", 59, 0, r)),
    "time's hour": _change(_CLOCK, lambda m, r: _step(m, "h", 12, 1, r)),
    "AM and PM": _change(
        r"\b(?:AM|PM|a\.m\.|p\.m\.)",
        lambda m, r: m[0].translate(str.maketrans("APap", "PApa")),
    ),
    "time zone": _change(r"\b(?:EST|EDT|UTC)\b", lambda m, r: _ZONES[m[0]]),
    "date's day": _change(
        rf"(?:(?:{_MONTH}) |\d{{4}}-\d\d-)(?P<d>\d{{1,2}})\b", lambda m, r: _step(m, "d", 28, 1, r)
    ),
    "date's month": _change(rf"(?P<mon>{_MONTH}) \d{{1,2}}\b", _name_of_day),
    "date's year": _change(r"\b20[12]\d\b", lambda m, r: str(int(m[0]) - 1)),
    "direction": _change(
        r"(?i)\b(?:incoming|outgoing|received|sent)\b",
        lambda m, r: _keep_case(m[0], _OTHER[m[0].lower()]),
    ),
    "party": _other_id("ids"),
    "name": _other_id("names"),
    "parties turned round": swapped_ends,
    "app": _change(
        rf"\b(?:{'|'.join(APPS)})\b", lambda m, r: r.choice([a for a in APPS if a != m[0]])
    ),
    "call length": _change(
        r"\b(?P<n>\d+) (?:s|sec|seconds?|min|minutes?)\b", lambda m, r: _step(m, "n", 10**6, 0, r)
    ),
    "any number": _change(r"\d[\d,]*", _digit),
    "place in the file": _change(
        r"(?:rowid|_id|ROWID)=\d+|(?:Chat|Call|Messages|InstantMessage|Contact)\[\d+\]"
        r"|(?:Excel|spreadsheet) row \d+|\w!\d+(?!#)",
        _digit,
    ),
    "not left out": _change(r"(?i)\b(?:not|never|no|none) ", _word_out),
    "any word left out": _change(r"(?<![\w.@/&#])[A-Za-z]{2,}(?![\w@/;])", _word_out),
    "any word changed": _change(r"(?<![\w.@/&#])[A-Za-z]{2,}(?![\w@/;])", _word_other),
    "piece of text left out": piece_gone,
    "block left out": block_gone,
    "row left out": row_gone,
    "row shown twice": row_twice,
    "rows in another order": rows_swapped,
    "bubble's side": other_side,
    "link to another record": other_link,
}


def planted(
    kind: str, page: str, seen: str, w: Words, rng: random.Random
) -> tuple[str, str] | None:
    """The page with one fault of a kind, and what was planted; None when it has no place."""
    e = PLANTS[kind](page, seen, w, rng)
    if e is None:
        return None
    near = " ".join(
        html.unescape(seen[max(0, e.at - 60) : e.end + 40].replace("\x00", " ")).split()
    )
    return page[: e.at] + e.new + page[e.end :], f"{e.what} in {near[:130]!r}"

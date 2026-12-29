"""The plain sentences that count calls by who placed them or by kind ("the TARGET PHONE logged
three calls with (919) 555-0142: two outgoing and one incoming"), or say one side placed none
("the TARGET PHONE logged no calls from (919) 555-0142").

A closed list: a sentence is read only when the whole of it is one of these forms, so a word no
form holds ("only", "missed", "about", "connected", a second clause) leaves it unread and the
claim untested. This module reads words alone. Who the sides are, which app and which dates are
the filler's to settle (`LocalAssumptionFiller._call_tally`)."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

# a party the filler replaced by a token of the same length (`_party_tokens`)
TOKEN = "\x01\x03*\x02"
Span = tuple[int, int]

_N = r"(?:\d{1,4}|[a-z]+(?:-[a-z]+)?)"
_KIND = r"(?:video|voice)"
_APP = rf"(?!{_KIND}\b)[A-Za-z][\w.]*(?:\s+(?!{_KIND}\b)[A-Za-z][\w.]*)?"


def _party(name: str) -> str:
    """A side: '(919) 555-0142', 'the Session user "Kay R"', 'the Instagram user "Kay R"
    (username kay_r)'."""
    return (
        rf"(?:the\s+(?:(?P<{name}_app>{_APP})\s+(?:user|account)\s+)?)?(?P<{name}>{TOKEN})"
        rf"(?:\s*\((?:user\s*name|user\s+ID|ID)\s+(?P<{name}_id>{TOKEN})\))?"
    )


_LEAD = r"^(?P<lead>[^\x01]*?)(?:the\s+)?(?P<a>" + TOKEN + ")"
# "the TARGET PHONE logged", "the TARGET PHONE's call log shows", "... Skype records show"
_LOG = (
    r"(?:\s+(?:had|logged|recorded)"
    r"|'s\s+(?:call\s+(?:log|logs|history|records)|(?P<log_app>" + _APP + r")\s+records)"
    r"\s+(?:shows?|holds?|records?|recorded))"
)
_NOUN = rf"(?:(?P<app>{_APP})\s+)??(?:(?P<kind>{_KIND})\s+)?calls"
_SPLIT = (
    rf"(?P<n1>{_N})\s+(?P<d1>incoming|outgoing)\s+and\s+(?P<n2>{_N})\s+(?P<d2>incoming|outgoing)"
    rf"|(?P<k>{_N})\s+of\s+(?:them|which)\s+(?:was\s+|were\s+)?placed\s+by\s+"
    rf"(?:the\s+)?(?P<by>{TOKEN})"
    rf"|(?P<m>{_N})\s+of\s+them\s+(?:an?\s+)?(?:(?P<part_app>{_APP})\s+)??(?P<part_kind>{_KIND})"
    r"\s+calls?"
)
_TAIL = r"(?P<tail>[^\x01]*?)"
_COUNT_RES = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        rf"{_LEAD}{_LOG}\s+(?P<n>{_N})\s+{_NOUN}\s+(?P<prep>with|from)\s+{_party('b')}"
        rf"{_TAIL}(?:\s*[,:]\s*(?:{_SPLIT}))?\s*\.?\s*$",
        rf"{_LEAD}{_LOG}\s+(?P<n>{_N})\s+{_NOUN}\s+between\s+(?:the\s+)?(?P<a2>{TOKEN})\s+and\s+"
        rf"{_party('b')}{_TAIL}(?:\s*[,:]\s*(?:{_SPLIT}))?\s*\.?\s*$",
        rf"{_LEAD}\s+and\s+(?P<b>{TOKEN})\s+had\s+(?P<n>{_N})\s+{_NOUN}"
        rf"{_TAIL}(?:\s*[,:]\s*(?:{_SPLIT}))?\s*\.?\s*$",
    )
)
# "the TARGET PHONE logged no calls from X", "PETROV never called X from the TARGET PHONE",
# "the TARGET PHONE never called X", "the TARGET PHONE placed no calls to X"
_NONE_RES = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        rf"{_LEAD}\s+(?:logged|recorded|had)\s+no\s+calls?\s+from\s+{_party('b')}{_TAIL}\s*\.?\s*$",
        rf"{_LEAD}\s+(?P<out>never\s+called|(?:placed|made)\s+no\s+calls?\s+to)\s+{_party('b')}"
        rf"(?:\s+from\s+(?:the\s+)?(?P<via>{TOKEN}))?{_TAIL}\s*\.?\s*$",
    )
)


@dataclass(frozen=True)
class Part:
    """Some of the calls: how many, and the one thing said of them. `placed_by` is "a", "b" or
    the start of the party token that placed them; None when the words say nothing of it."""

    n: int
    placed_by: str | int | None = None
    kind: str | None = None
    app: str | None = None


@dataclass(frozen=True)
class CallTally:
    """A sentence read whole. `n` is None for "no calls". Sides are the starts of their party
    tokens; `plain` holds the spans that must be nothing but a date and time."""

    n: int | None
    a: int
    b: int
    via: int | None = None
    same_as_a: int | None = None  # "the X's call log shows N calls between the X and ..."
    b_id: int | None = None  # '"Kay R" (username kay_r)': must be the same account
    b_span: Span = (0, 0)
    apps: tuple[str, ...] = ()  # every word written as the calls' app; each must be the one app
    kind: str | None = None
    placed_by: str | None = None  # "a" or "b": all of the calls
    parts: tuple[Part, ...] = field(default=())
    plain: tuple[Span, ...] = ()


def read(skeleton: str, number: Callable[[str], int | None]) -> CallTally | None:
    """The sentence as a tally, or None when it is not wholly one of the forms, or when its
    parts do not add up as the words say ("four calls ..., two incoming and one outgoing")."""
    for rx in _NONE_RES:
        m = rx.match(skeleton)
        if m is not None:
            return _none(m)
    for rx in _COUNT_RES:
        m = rx.match(skeleton)
        if m is not None:
            return _count(m, number)
    return None


def _count(m: re.Match[str], number: Callable[[str], int | None]) -> CallTally | None:
    g = m.groupdict()
    n = number(m.group("n"))
    if n is None or n < 2:
        return None
    parts: list[Part] = []
    if g.get("n1"):
        n1, n2 = number(m.group("n1")), number(m.group("n2"))
        d1, d2 = m.group("d1").lower(), m.group("d2").lower()
        if g.get("prep") == "from" or not n1 or not n2 or n1 + n2 != n or d1 == d2:
            return None
        side = {"outgoing": "a", "incoming": "b"}
        parts = [Part(n1, side[d1]), Part(n2, side[d2])]
    elif g.get("k"):
        k = number(m.group("k"))
        if g.get("prep") == "from" or not k or k > n:
            return None
        parts = [Part(k, m.start("by"))]
    elif g.get("m"):
        k = number(m.group("m"))
        if not k or k > n or g.get("kind"):
            return None
        parts = [Part(k, kind=m.group("part_kind").lower(), app=g.get("part_app"))]
    return CallTally(
        n=n,
        a=m.start("a"),
        b=m.start("b"),
        same_as_a=m.start("a2") if g.get("a2") else None,
        b_id=m.start("b_id") if g.get("b_id") else None,
        b_span=m.span("b"),
        apps=tuple(x for x in (g.get("app"), g.get("log_app"), g.get("b_app")) if x),
        kind=m.group("kind").lower() if g.get("kind") else None,
        placed_by="b" if g.get("prep") == "from" else None,
        parts=tuple(parts),
        plain=(m.span("lead"), m.span("tail")),
    )


def _none(m: re.Match[str]) -> CallTally:
    g = m.groupdict()
    return CallTally(
        n=None,
        a=m.start("a"),
        b=m.start("b"),
        via=m.start("via") if g.get("via") else None,
        b_id=m.start("b_id") if g.get("b_id") else None,
        b_span=m.span("b"),
        apps=(m.group("b_app"),) if g.get("b_app") else (),
        placed_by="a" if g.get("out") else "b",
        plain=(m.span("lead"), m.span("tail")),
    )

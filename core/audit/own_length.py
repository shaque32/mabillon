"""Whether a length a claim writes is the length of the call its checks test.

"Item 1 called X, which rang for two minutes", "PETROV called REYES and spoke for two minutes
with ORLOV": each writes two minutes, and neither says that the call lasted two minutes. Read as
the call's length, they contradict a call that was not that long. So, as for a date
(`own_date.py`), a length is read only when:

- the whole claim is one of the plain sentences `plain_sentence.py` writes out, with the length
  in one of the places it has for the length of its call: "called Y for", "a call of", "that
  lasted", "and they spoke for", "The call lasted";
- everybody the claim names, before the length or after it, by name, number or handle, is one of
  the call's two parties (the overseer's rule, 2026-12-25). A third one, or one the code can't
  match to the two, may be whom the length was with.

Any other claim leaves the length unread: no check tests it and the claim stays Unproven.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace

from core.audit import plain_sentence
from core.audit.plain_sentence import Token


@dataclass
class _Party:
    """One party as the claim names it: by the words of a name, by numbers and by handles."""

    names: set[str]
    addresses: set[str]
    said: str
    device: bool

    def same(self, other: _Party) -> bool:
        if any(_same_address(a, b) for a in self.addresses for b in other.addresses):
            return True
        a, b = self.names, other.names
        return bool(a) and a == b


def _same_address(a: str, b: str) -> bool:
    one, two = (re.sub(r"\D", "", x) for x in (a, b))
    if re.search(r"[^\W\d]", a + b) or min(len(one), len(two)) < 7:
        return a.casefold().lstrip("@") == b.casefold().lstrip("@")
    return one[-10:] == two[-10:]


# the words a party is named with, and those that may join a party to its own number
_NAMING = frozenset({"name", "item", "address", "quote", "poss", "phone", "holder", "app", "party"})
_BESIDE = frozenset({"the", "a", "her", "saved", "as", "colon", "lp", "rp", "kind"})


def _parties(text: str, parts: Sequence[Token]) -> list[_Party]:
    """Everybody the claim names, in order, each as often as it names them."""
    out: list[_Party] = []
    i, last = 0, -1
    while i < len(parts):
        if parts[i].kind not in ("name", "item", "address", "quote"):
            i += 1
            continue
        run = i
        while run and parts[run - 1].kind in _NAMING | _BESIDE:
            run -= 1
        end = i
        while end < len(parts) and parts[end].kind in _NAMING | _BESIDE:
            end += 1
        kinds = [t.kind for t in parts[run:end]]
        names, addresses = set[str](), set[str]()
        for t in parts[run:end]:
            words = text[t.start : t.end]
            if t.kind == "address":
                addresses.add(words)
            elif t.kind in ("name", "item", "quote"):
                names |= {w.casefold() for w in re.findall(r"[\w-]+", words)}
        said = " ".join(text[parts[i].start : parts[end - 1].end].split())
        lead = parts[run - 1].kind if run else ""
        device = not {"phone", "holder", "item"}.isdisjoint(kinds)
        if device and lead in ("on", "via") and not addresses:
            i = last = end  # "answered a call on the SECOND PHONE": where, not whom
            continue
        party = _Party(
            names,
            addresses,
            said,
            device and lead == "from",
        )
        # "SUBJECT-2 at (919) 888-7386", "SUBJECT-2's number, (919) 888-7386"
        after = parts[end].kind if end < len(parts) else ""
        its_own = run - 1 == last and not names and len(addresses) == 1
        its_own = its_own and (lead == "at" or (lead == "comma" and after != "and"))
        # "+1 (212) 555-0122, the number saved as (quote)"
        its_own = its_own or (run - 1 == last and lead == "comma" and "saved" in kinds)
        # "..., a number the call log names (quote)"
        its_own = its_own or [t.kind for t in parts[last:run] if last >= 0 and t.kind != "a"] in (
            ["comma", "holder", "the", "call", "log", "names"],
            ["comma", "the", "holder", "the", "call", "log", "names"],
        )
        if its_own and out:
            out[-1].addresses |= addresses
            out[-1].names |= names
        else:
            out.append(party)
        i = last = end
    return out


def _a_third(text: str, parts: Sequence[Token]) -> str | None:
    """Whoever the claim names beside the call's two parties."""
    two: list[_Party] = []
    for party in _parties(text, parts):
        if any(party.same(known) for known in two):
            continue
        if len(two) == 2:
            if party.device:
                continue  # "SUBJECT-1 called SUBJECT-2 from the TARGET PHONE"
            return party.said
        two.append(party)
    return None


def another_length(text: str, start: int, end: int, written: str) -> str | None:
    """The words that keep the length at [start, end), its own bound ("about", "more than")
    included, from being read as the call's, or None. `text` is the claim with its quoted words
    blanked, `written` the same text with them."""
    parts = plain_sentence.tokens(text, (start, end, "own"))
    dates = [i for i, t in enumerate(parts) if t.kind == "date2"]
    if len(dates) == 1:
        parts[dates[0]] = replace(parts[dates[0]], kind="date")
    for i, t in enumerate(parts[:-1]):
        # "about three minutes later" times the call; any other length is not this one
        if t.kind == "length" and parts[i + 1].kind != "later":
            parts[i] = replace(t, kind="other")
    for t in parts:
        # "called REYES three times for two minutes", "had two calls that lasted two minutes"
        # "and left a voicemail. It lasted two minutes", "an unanswered call that lasted": the
        # voicemail's length, or how long it rang
        if t.kind in ("times", "calls", "missed", "voicemail") or (
            text[t.start : t.end].casefold() == "unanswered"
        ):
            return text[t.start : t.end]
    return plain_sentence.unread(text, parts) or _a_third(written, parts)


__all__ = ("another_length",)

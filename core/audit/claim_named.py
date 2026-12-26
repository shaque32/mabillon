"""The phone a part names, the contact it tells of, and whom a message was written to.

"On the TARGET PHONE" is so of a record in that phone's file, or of one that another phone holds a
copy of; the same words in some other phone's file are not on it. "The phone saved (646) 555-0104 as
"Dez"" is so of one saved contact with both. And a detail does not differ when another entry or
another phone's copy of the very record it cites has it as claimed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from datetime import timedelta
from itertools import pairwise
from typing import TYPE_CHECKING, Any, NamedTuple
from zoneinfo import ZoneInfo

from core.audit import claim_answer as ca
from core.audit import claim_terms, claim_times
from core.audit.claim_content import _A_NAME, _letters
from core.audit.claim_who import GOT, SENT
from core.audit.record_search import SearchError

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck, Part
    from core.audit.claim_reach import Reach

_KIND = r"(?:(?:cell(?:ular)?|mobile|smart)[ -]?)?(?:telephone|phone|device|handset|iphone)"
_TERM = re.compile(  # "the TARGET PHONE", "the "SUBJECT TELEPHONE-2""
    r"\b[Tt]he [\"“]?(?P<t>(?:[A-Z][A-Z\d.'’-]* ){1,3}(?:TELEPHONE|PHONE|DEVICE|HANDSET|IPHONE)"
    r"(?:[ -]\d+)?)\b"
)
_WHOSE = re.compile(rf"(?P<t>\b[A-Z][\w-]+)['’]s? {_KIND}\b(?! (?:number|line|account)\b)")
_KEPT = (
    r"(?:found|present|appear(?:s|ed)?|located|stands?|stood|stored|held|saved|recorded|logged"
    r"|listed|contained|kept|registered|captured|preserved)"
)
_IN_ITS_FILE = re.compile(  # "stored on", "according to", "the call log of"
    rf"(?:\b{_KEPT} (?:\w+ ){{0,2}}?(?:on|in|by|from)|\baccording to|\bper|\bas shown (?:on|in|by)"
    r"|\b(?:extraction|records?|logs?|report|history|contacts|download) (?:of|on|from|for|in)) $",
    re.I,
)
_ITS_FILE = re.compile(  # "... shows that", "...'s call log"
    r"[\"”]?(?:['’]s?)? (?:(?:also|then|itself|had) )?(?:(?:call |contact )?(?:logs?|records?"
    r"|extraction|report|history|contacts)\b|logged|recorded|shows?|showed|holds?|held|contain(?:s"
    r"|ed)|lists?|listed|stor(?:es|ed)|sav(?:es|ed)|reflect(?:s|ed)|captured)",
    re.I,
)
_ON_IT = re.compile(r"\b(?:on|in|from) $", re.I)
_COMMUNICATED = re.compile(
    r"\b(?:call|text|messag|wrote|writ|sen[dt]|phon(?:ed|ing)|told|ask)", re.I
)


class Named(NamedTuple):
    """A phone that some words name, the phones of the case it may be, and whether the words speak
    of what its file holds ("the TARGET PHONE logged") or may speak of its number."""

    start: int
    end: int
    phones: frozenset[str]
    filed: bool


def phones(check: AnswerCheck, text: str) -> list[Named]:
    """The phones that a text names as the place of a record. A name that points to no phone of
    the case is left out."""
    out: list[Named] = []
    found = [*_TERM.finditer(text), *_WHOSE.finditer(text)]
    spans = [(m.start(), m.end(), m["t"]) for m in found]
    spans += [
        (a, b, n) for a, b, n in check.search.named_in(text)
        if n in check.search.phones and not any(x < b and a < y for x, y, _ in spans)
    ]  # fmt: skip
    for a, b, name in spans:
        head = re.sub(r"\bthe [\"“]?$", "", text[:a], flags=re.I)
        filed = bool(_IN_ITS_FILE.search(head) or _ITS_FILE.match(text, b))
        if (filed or _ON_IT.search(head)) and (on := _phones_of(check, name)):
            out.append(Named(a, b, on, filed))
    return sorted(out)


def _phones_of(check: AnswerCheck, name: str) -> frozenset[str]:
    """The phones a name stands for: one that has it as a label, whose number or user the document
    gives it, or whose user it names."""
    search = check.search
    called, plain = search._phone_called, name.casefold()
    if on := [d for d, names in called.items() if plain in names & search.phones]:
        return frozenset(on)
    given = claim_terms.given(check.who.document or "", name, search.known)
    on = [
        d for d, names in called.items() for v in given
        if v.casefold() in names
        or len(claim_terms.digits(v)) > 6
        and any(claim_terms.same(v, n) for n in search.own_numbers({d}))
    ]  # fmt: skip
    if on:
        return frozenset(on)
    whose = re.sub(r" (?:\w*PHONE|DEVICE|HANDSET)(?:[ -]\d+)?$", "", name).casefold()
    return frozenset(
        d for d, names in called.items()
        if whose in names and not (given and search.own_numbers({d}))  # its number is another
    )  # fmt: skip


def problems(check: AnswerCheck, claim: str, p: Part) -> list[str]:
    """What the cited records say otherwise of the phone, the contact and the one person that a
    part names."""
    why = (
        _another_phone(check, claim, p)
        or _another_title(check, p)
        or _contact(check, claim, p)
        or _to_one(check, claim, p)
    )
    return [why] if why else []


_CHAT_NAMED = re.compile(
    r"\bthe (?P<t>[A-Z][\w'’&-]*(?: (?:[A-Z][\w'’&-]*|of|the|and|\d+))*) (?:group|chat|thread)\b"
)


def _another_title(check: AnswerCheck, p: Part) -> str:
    """Why "the Saturday Crew group" is not where its messages stand: each is in a group that the
    source calls something else altogether."""
    rows = [r for c in p.records if (r := check.search.row(c.id)) and r.group]
    titles = {check.search.title(r) for r in rows if check.search.is_group(r)}
    for m in _CHAT_NAMED.finditer(ca._blank(p.words)):
        said = check.search.without_names(ca._APP_NAMED.sub(" ", m["t"]))
        words = set(ca._words(said).split()) if re.search(r"[A-Z]", said) else set()
        if (
            words
            and rows
            and len(titles) == 1
            and all(titles)
            and not any(words & set(ca._words(t).split()) for t in titles)
        ):
            return f"the group it cites is called {min(titles)!r}, not {m['t']!r}"
    return ""


def _another_phone(check: AnswerCheck, claim: str, p: Part) -> str:
    named = phones(check, ca._QUOTED.sub(lambda m: " " * len(m[0]), p.words))
    if not named:
        return ""
    on = frozenset().union(*(n.phones for n in named))
    filed = any(n.filed for n in named)
    rows = [r for c in p.records if (r := check.search.row(c.id))]
    clocks = len(ca._CLOCK.findall(ca._blank(p.words)))
    others = [n for *_, n in check.search.named_in(p.words) if n in check.search.phones]
    if len(set(others) | {p.words[n.start : n.end].casefold() for n in named}) > 1:
        clocks = 0  # two phones are spoken of
    if clocks and any(r.device_id not in on for r in rows) and (filed or len(named) == 1):
        own = [c for c in p.records if (r := check.search.row(c.id)) and r.device_id in on]
        if filed and not own:
            return "its time is that of another phone's file: cite that phone's own copy"
        if own and clocks == 1 and len(named) == 1:  # its hour is that of its own copy
            alone = p.model_copy(update={"records": own, "searches": []})
            if why := check._details(claim, alone, {c.id for c in own}):
                return why[0]
    for c in p.records:
        if any(d in on for d in _files_of(check, c.id)):
            continue
        r = check.search.row(c.id)
        if r and not filed:  # "called her on the TARGET PHONE": its number is on a side
            own = check.search.own_numbers(on)
            sides = [a for a in (r.sides[0], *r.sides[1]) if a]
            if any(check.search.holds_number(a, n[-10:]) for a in sides for n in own if len(n) > 6):
                continue
            theirs = set().union(*(check.search._phone_called[d] for d in on))
            if any(check.search.called(a) & theirs for a in sides):
                continue
        said = " ".join(p.words[named[0].start : named[0].end].split())
        return f"{c.id} stands in another phone's file than that of {said!r}"
    return ""


_FRAME = re.compile(  # "as the call logs of ... reflect": whose file it is, and nothing else
    r"\b(?:as|and|by|per|according|to|of|on|in|from|the|a|both|each|all|two|also|is|was|are|were"
    r"|phones?|telephones?|devices?|handsets?|call|contact|message|logs?|records?|data|history"
    r"|histories|extractions?|reports?|files?|shown?|shows|reflect(?:s|ed)?|recorded|logged|lists?|listed|holds?"
    r"|held|well|for|so|do|does|did|has|have|too|same|entry|contain(?:s|ed)?|captured|confirm(?:s|ed)?|indicate[sd]?|stored?|stores|appears?|found"
    r"|item|number|respective|their|its|it|that|which|this|these|likewise)\b|\d{1,2}\b|['’]s?\b",
    re.I,
)


def file_lacks(check: AnswerCheck, p: Part) -> str:
    """Why a part does not differ that says no more than whose files hold a record, "as the logs of
    both Item 2 and Item 3 reflect", when a phone it names holds none of what it cites: what is
    missing from a file contradicts nothing."""
    said = ca._blank(p.words)
    here = [(a, b, on) for a, b, n in check.search.named_in(said) if (on := _phones_of(check, n))]
    here += [(n.start, n.end, n.phones) for n in phones(check, said)]
    rest = said
    for a, b, _ in here:
        rest = rest[:a] + " " * (b - a) + rest[b:]
    if re.search(r"\w", _FRAME.sub(" ", rest)) or not re.search(
        r"\b(?:logs?|records?|extractions?|reports?|files?|phones|devices|show|histor|appear|so do"
        r"|as well)",
        said,
        re.I,
    ):
        return ""
    held = [_files_of(check, c.id) for c in p.records]
    lacks = next((said[a:b] for a, b, on in here if not any(h & on for h in held)), "")
    if not lacks and not here and re.search(r"\bboth\b", said, re.I):
        lacks = said.strip(" ,.") if len(set().union(*held)) < 2 else ""
    if not lacks:
        return ""
    return (
        f"{lacks!r}: what it cites stands in another phone's file, and a record that is missing"
        " from a file is not a wrong one, so this part is open"
    )


def _files_of(check: AnswerCheck, record_id: str) -> set[str]:
    """The phones whose files hold a record or a copy of it."""
    r = check.search.row(record_id)
    if r is None:
        rows = check.conn.execute("SELECT device_id FROM contacts WHERE id = ?", (record_id,))
        return {d for (d,) in rows if d}
    return {o.device_id for o in (r, *copies(check, r)) if o.device_id}


def copies(check: AnswerCheck, r: Any) -> list[Any]:
    """The other entries of one message or call: a copy on another phone, or a second entry on the
    same one, such as an app's call that the phone's own log has too."""
    if r.ts is None:
        return []
    near = check.search.over(r.ts - timedelta(seconds=5), r.ts + timedelta(seconds=5))
    return [o for o in near if o.id != r.id and (
        o.device_id != r.device_id and check.search.same_event(o, r) or _second_entry(check, o, r)
    )]  # fmt: skip


def _second_entry(check: AnswerCheck, a: Any, b: Any) -> bool:
    """Two calls of one phone that started, ran and went alike, with one number."""
    if a.group or b.group or (a.device_id, a.direction) != (b.device_id, b.direction):
        return False
    if not a.duration_s or a.duration_s != b.duration_s or a.app == b.app:
        return False
    x, y = ({n for i in (r.sides[0], *r.sides[1]) if i for n in check.search.called(i)
             if n.isdigit() and len(n) > 6} - check.search.own_numbers({r.device_id})
            for r in (a, b))  # fmt: skip
    return any(claim_terms.same(m, n) for m in x for n in y)


_OF_AN_APP = re.compile(
    r"\W*(?:(?:on|via|over|through|using|by|in|sent|as|an?|the) )*(?:the )?@(?: (?:app|account))?"
    r"(?: (?:audio |video |voice |text )?(?:calls?|messages?|texts?|chats?))?\W*",
    re.I,
)


def phone_named(check: AnswerCheck, p: Part, rows: Sequence[Any]) -> list[str]:
    """That a part names a phone in whose file none of its records stands: that may be what it
    says differs."""
    for _, _, n in check.search.named_in(ca._blank(p.words)):
        on = _phones_of(check, n) if n in check.search.phones else ()
        if on and not any(r.device_id in on for r in rows):
            return [f"no record it cites stands in the file of {n!r}"]
    return []


def only_an_app(words: str) -> bool:
    """Whether a part says nothing but of which app or kind a record is: "an iMessage"."""
    return bool(_OF_AN_APP.fullmatch(ca._APP_NAMED.sub("@", words)))


def both_named(check: AnswerCheck, claim: str, p: Part, rows: Sequence[Any]) -> bool:
    """Whether a part names who sent and who got a call, one of them by a word of the document."""
    people = check.who.placed(claim, check._span(claim, p), rows, check._opened, p)
    return all(any(x.side == side and x.named for x in people) for side in (SENT, GOT)) and not any(
        r.group for r in rows
    )


def _quoted_nearby(check: AnswerCheck, claim: str, p: Part, rows: Sequence[Any]) -> str:
    """Why a quote does not differ: another message of the same chat, the same way and within a day
    of the cited one, holds it, and the part is shown by that one in all it says."""
    quotes = ca._QUOTED.findall(p.words)
    if len(quotes) != 1 or len(ca._words(quotes[0]).split()) < 3 or not rows[0].group:
        return ""
    words, r = f" {ca._words(quotes[0])} ", rows[0]
    if any(words in f" {ca._words(x.text)} " for x in rows):
        return ""
    for o in check.search.chat(r):
        if o.direction != r.direction or words not in f" {ca._words(o.text)} ":
            continue
        if not (o.ts and r.ts) or abs(o.ts - r.ts) > timedelta(days=1):
            continue
        cited = [ca.CitedRecord(id=o.id, quote=o.text)]
        there = p.model_copy(update={"finding": "shown", "records": cited, "searches": []})
        parts = [there if q.words == p.words else q for q in check.parts]
        if not (
            ca.claim_days.Days(check, claim, parts).problems(there)
            or check._grounds(claim, there)
            or check._details(claim, there, {o.id})
        ):
            return f"{o.id} holds the very words the claim quotes: judge this part by it"
    return ""


def copy_fits(check: AnswerCheck, claim: str, p: Part, beside: set[str], reach: Reach) -> list[str]:
    """Why a part does not differ: the records it cites have another entry each, or a copy on the
    phone the claim names, that has the detail just as claimed."""
    rows = [r for c in p.records if (r := check.search.row(c.id))]
    if not rows or len(rows) != len(p.records):
        return []
    if not all(check.search.same_event(rows[0], r) for r in rows[1:]):
        return []  # one of them is there to compare with
    if other := _quoted_nearby(check, claim, p, rows):
        return [other]
    a, b = check._span(claim, p)
    text = ca._blank(claim)
    a = max((s.end() for s in claim_times.SENTENCE.finditer(text, 0, a)), default=0)
    end = claim_times.SENTENCE.search(text, b)
    filed = [n.phones for n in phones(check, text[a : end.start() if end else None]) if n.filed]
    for some in ([o] for r in rows for o in copies(check, r)):
        if any(o.id in {r.id for r in rows} for o in some):
            continue
        if filed and not any(o.device_id in on for o in some for on in filed):
            continue
        dated = ca._DAY.search(p.words) or ca._CLOCK.search(p.words) or ca._WEEKDAY.search(p.words)
        if dated and not all(check.search.zone(o.device_id) for o in some):
            continue  # its times print in UTC, which is no day of that phone's
        cited = [ca.CitedRecord(id=o.id, quote=o.text if o.group else "") for o in some]
        there = p.model_copy(update={"records": cited, "searches": []})
        if check._same(claim, there) or check._as_claimed(
            claim, there, beside | {o.id for o in some}, reach
        ):
            return [
                f"{some[0].id} is another entry of the same message or call and has this part as"
                " claimed, so it does not differ"
            ]
    return []


# ---------------------------------------------------------------- a saved contact


_SAVED = re.compile(  # "saved (646) 555-0104, QUILL's number, as "Dez"" too
    r"\b(?:saved|stored|listed|labell?ed|entered|registered)\b"
    r"(?:(?!\b(?:as|under)\b)[^.;\"“]){0,60}?"
    r" (?:as|under(?: the)?(?: contact| saved)?(?: name)?(?: of)?|by the name(?: of)?)"
    rf" (?:[\"“](?P<q>[^\"”]+)[\"”]|(?P<n>(?-i:{_A_NAME})))",
    re.I,
)


def _contact(check: AnswerCheck, claim: str, p: Part) -> str:
    """Why no one contact a part cites has the saved name, the number and the phone together."""
    ids = [c.id for c in p.records if c.id.startswith("contact:")]
    if not ids:
        return ""
    at, end = check._span(claim, p)
    for m in _SAVED.finditer(claim):
        group = "q" if m["q"] else "n"
        if not (at <= m.start(group) and m.end(group) <= end):
            continue
        name = _letters(m[group])
        rows = [
            row for i in ids
            for row in check.conn.execute(
                "SELECT id, device_id, name, identifier FROM contacts WHERE id = ?", (i,)
            ) if row[2] and _letters(row[2]) == name
        ]  # fmt: skip
        if not rows:
            continue  # core/audit/claim_content.py names that
        a = max((s.end() for s in claim_times.SENTENCE.finditer(claim, 0, m.start())), default=0)
        filed = [n.phones for n in phones(check, claim[a : m.end()]) if n.filed]
        if filed and (rows := [r for r in rows if r[1] in filed[-1]]) == []:
            return f"the contact it cites as {m[group]!r} stands in another phone's file"
        # what is saved stands between "saved" and "as", or right before "was saved"
        head = claim[a : m.start()]
        near = claim[m.start() : m.start(group)]
        head, near = (_blanked(x) for x in (head, near))
        if not ca._PHONE.search(near):
            said = [*ca._PHONE.finditer(head)]
            if not said or _COMMUNICATED.search(head, said[-1].end()):
                near = near if _COMMUNICATED.search(head) else near + " " + head
            else:
                near = said[-1][0]
        numbers = [claim_terms.digits(n) for n in ca._PHONE.findall(near)]
        for n in numbers[-1:]:
            if not any(claim_terms.same(n, r[3]) for r in rows):
                return f"no one contact it cites has both the number {n} and the name {m[group]!r}"
        if numbers:
            continue
        for who in _people_in(check, claim[m.start() : m.start(group)]):
            if all(_somebody_else(check, who, r[3]) for r in rows):
                return f"the contact it cites as {m[group]!r} is not that of {who.upper()!r}"
    return ""


def _blanked(text: str) -> str:
    """A text without its days and hours, whose digits are no number of anybody."""
    for rx in (ca._DAY, ca._CLOCK):
        text = rx.sub(lambda m: "," * len(m[0]), text)
    return text


def _people_in(check: AnswerCheck, text: str) -> Iterable[str]:
    phones_ = check.search.phones
    whose = [m.span() for m in (*_TERM.finditer(text), *_WHOSE.finditer(text))]
    return [n for a, _, n in check.search.named_in(text)
            if text[a].isupper() and n not in phones_ and not n.isdigit()
            and not any(x <= a < y for x, y in whose)]  # fmt: skip


def _somebody_else(check: AnswerCheck, who: str, ident: str) -> bool:
    """Whether an expert tied a contact's number to people, and none of them has this name."""
    search = check.search
    held = [
        a for a, x in search.names.account_names.items() if claim_terms.same(x.identifier, ident)
    ]
    tied = {n.casefold() for a in held for n in search.names_of(a)}
    return bool(tied) and who.casefold() not in tied


# ---------------------------------------------------------------- one of a group

_SAYS_GROUP = re.compile(
    r"\b(?:group|chat|thread|conversation|members?|participants?|others|everyone|room|channel)\b",
    re.I,
)


def _to_one(check: AnswerCheck, claim: str, p: Part) -> str:
    """A message to a group is not one written to a single person of it."""
    rows = [r for c in p.records if (r := check.search.row(c.id)) and r.group]
    big = [r for r in rows if len(check.search.members_of(r)) > 3 and check.search.is_group(r)]
    if not big or big != rows or _SAYS_GROUP.search(ca._blank(claim)):
        return ""
    if any((t := check.search.title(r)) and t.casefold() in claim.casefold() for r in big):
        return ""
    placed = check.who.placed(claim, check._span(claim, p), rows, check._opened, p)
    got = {x.pieces[-1].text for x in placed if x.side == GOT and x.named}
    if len(got) != 1 or not any(x.side == SENT for x in placed):
        return ""
    return (
        f"{big[0].id} went to a group of {len(check.search.members_of(big[0]))} accounts, so that"
        " it was written to one of them is open, a part of its own"
    )


# ---------------------------------------------------------------- "each ... within ten minutes"

_OF_EVERY = re.compile(r"\b(?:each|every|all|always|both)\b", re.I)
_REPLYING = re.compile(
    r"\b(?:answer|repl[iy]|respond|respon[ds]|wrote back|call(?:ed|ing) back|return)", re.I
)


_ONE_BEFORE = re.compile(r"\b(?:after|from|of) the (?:one before|last|previous)\b", re.I)


def slow_answer(
    check: AnswerCheck,
    blank: str,
    x: claim_times.Amount,
    cited: Sequence[Any],
    others: Sequence[Any],
) -> str | None:
    """Why "answered each of them within ten minutes" is not so of every answer cited: the time
    from the other side's record right before it. None when the words say no such thing."""
    if x.use != "gap" and x.side != "most" or not _OF_EVERY.search(blank) or x.none:
        return None
    rows = sorted((r for r in cited if r.ts), key=lambda r: (r.ts, r.id))
    if len(rows) < 2:
        return None
    if _ONE_BEFORE.search(blank):
        gaps = [(b.ts - a.ts).total_seconds() for a, b in pairwise(rows)]
        if not all(claim_times.fits_gap(x, [g]) for g in gaps):
            return f"not every two of the records it cites stand {x.said!r} apart"
        return ""
    if not _REPLYING.search(blank) or not re.search(r"\bwithin (?:\w+ )?$", blank[: x.at]):
        return None

    def writer(r: Any) -> Any:
        return "own" if r.direction == "outgoing" else r.sides[0]

    every = {r.id: r for r in (*rows, *others) if r.ts}
    for r in rows:
        if writer(r) != writer(rows[-1]) or writer(r) is None:
            continue
        chat = check.search.chat(r) if r.group else []
        before = [
            o for o in (*every.values(), *chat)
            if o.ts and o.ts < r.ts and o.device_id == r.device_id
            and writer(o) not in (None, writer(r)) and bool(o.group) == bool(r.group)
        ]  # fmt: skip
        if not before:
            return None
        gap = (r.ts - max(o.ts for o in before)).total_seconds()
        if gap > x.seconds + 59:
            return f"{r.id} came {gap / 60:.0f} minutes after what it answers, not {x.said!r}"
    return ""


# ---------------------------------------------------------------- what a zone rests on

_NOW_IT_IS = re.compile(
    r"\b(?:it'?s|its|it is|now)(?: (?:about|almost|like|only|already|past|just))? "
    r"(?:(?P<h>1[0-2]|[1-9])(?::(?P<m>[0-5]\d))? ?(?P<ap>[ap])\.?m?|(?P<w>noon|midnight)"
    # "its 5:30 here" may be of either half of the day; "its 1120" is an hour only where one fits
    r"|(?P<h2>1[0-2]|[1-9]):(?P<m2>[0-5]\d)|(?P<h3>1[0-2]|[1-9])(?P<m3>[0-5]\d))(?![\d:])\b",
    re.I,
)


def _said_hour(m: re.Match[str]) -> tuple[int, int]:
    """The minute of the day that a message says it is, and the round it is told on."""
    if m["w"]:
        return 720 * (m["w"].casefold() == "noon"), 1440
    if m["ap"]:
        half = 720 * (m["ap"].casefold() == "p")
        return int(m["h"]) % 12 * 60 + int(m["m"] or 0) + half, 1440
    return int(m["h2"] or m["h3"]) % 12 * 60 + int(m["m2"] or m["m3"]), 720


def points_to_zone(check: AnswerCheck, because: str, ids: Iterable[str], zone: str) -> bool:
    """Whether a record a reason names says something of where or when it was written: the hour it
    says it is fits the zone, or a word of it that the reason repeats as a place or a quote."""
    fits = False
    for i in ids:
        r = check.search.row(i)
        if r is None:
            try:
                fits = fits or bool(check.search.record(i))  # a contact: a place or a number
            except SearchError:
                continue
            continue
        if r.ts and (m := _NOW_IT_IS.search(r.text)):
            local = r.ts.astimezone(ZoneInfo(zone))
            said, round_ = _said_hour(m)
            off = abs(local.hour * 60 + local.minute - said) % round_
            near = min(off, round_ - off) <= 35
            if not near and not m["h3"]:
                return False
            fits = fits or near
        words = set(ca._words(r.text).split())
        named = re.findall(r"\b[A-Z][a-z]{2,}\b", ca._blank(because))
        quoted = [ca._words(q) for q in ca._QUOTED.findall(because)]
        held = f" {ca._words(r.text)} "
        fits = fits or any(w.casefold() in words for w in named)
        fits = fits or any(len(q) > 3 and f" {q} " in held for q in quoted)
    return fits

"""One message or call told of in several parts: the record that bears it out must be one.

"QUILL called LIND at 9:33 a.m. and stayed on for two minutes" is of one call. A part that rests on
a call to LIND at 9:28 and another that rests on a call from LIND at 9:33 are each borne out, and
the claim is not. This is read only where the words tell of one act for certain, and a part is
refused only when every message or call it cites is plainly another one: at another time or day,
between other sides, of another length or with other words than the parts called shown give. A
record that leaves something out speaks against nothing.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING, Any, NamedTuple

from core.audit import claim_answer as ca
from core.audit import claim_times
from core.audit.claim_who import _ACTS, _VERB, GOT, SENT, Sides, Someone, Verb, _turned, fits

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck, Part

# another message or call than the one told of, or a set of them; or what is said of a whole file
_ANOTHER = re.compile(
    r"\b(?:after\w*|before|later|earlier|then|again|another|follow\w*|preced\w*|previous\w*|prior"
    r"|next|subsequent\w*|repl(?:y|ies|ied|ying)|respon[ds]\w*|answer\w*|return\w*|react\w*"
    r"|acknowledg\w*|exchang\w*|conversations?|correspond\w*|back(?! pain)|within|since|until|till"
    r"|while|when|whenever|once|upon|having|meanwhile|asked by|being|during|prompt\w*|because"
    r"|same day|first|last|latest|earliest"
    r"|\w*(?:long|short)est|no|not|none|never|nobody|only|any|every|neither|without|except"
    r"|in turn|also|still|ahead of|heels|apart"
    r"|began|start\w*|ended|stopp\w*|continu\w*|kept|go(?:es|ing)? on to|went on to)\b|n't\b",
    re.I,
)
_SET = re.compile(  # more than one, which may share their sides and nothing else
    r"\b(?:twice|thrice|times|both|each|all|others?|second|third|fourth|fifth|former"
    r"|latter|one(?! (?:word|line|sentence)\b)|two|three|four|five|six|seven|eight|nine|ten"
    r"|eleven|twelve|several|many|few"
    r"|series|string|calls|messages|imessages|texts|voicemails|e-?mails|attempts|replies|pair"
    r"|couple|dozen|multiple|various|repeated\w*|daily|links|photos|pictures|images|\d{1,3}"
    r"(?= (?:\w+ ){0,2}(?:calls|messages|texts|times)))\b"
)
_FOR = re.compile(r"\b(?:for|of|lasting|lasted|ran|running)(?: [\w-]+){0,3} $")
_ITEM = r"(?:calls?|messages?|imessages?|texts?|voicemails?|e-?mails?|sms)"
_AN_ITEM = re.compile(rf"\b(?:an?|[\w.]+'s?) (?:(?!to |of |by |in |on )[\w-]+ ){{0,3}}?{_ITEM}\b")
_CALLED = re.compile(r"(?:(?:tele)?phoned|called|dial(?:l)?ed|rang|facetimed)")
_WROTE = re.compile(r"(?:wrote|written|texted|messaged|e-?mailed|typed)")
_A_CALL = re.compile(r"\bcall(?:s|ed)?\b")
_A_TEXT = re.compile(r"\b(?:messages?|imessages?|texts?|sms|e-?mails?)\b")

# an app's own note of a call, "Missed voice call", "Video chat started", and no "I will call you"
_OF_A_CALL = re.compile(
    r"^(?!.*\b(?:i|you|u|me|we|us|he|she|they|him|her)\b).*\b(?:call|(?:video|voice) chat)\b|<\w",
    re.I | re.S,
)
_NEW_ITEM = re.compile(  # another call or message told of after the act
    rf"(?:[,;]|\b(?:and|but|while|when|as|after|before|then|with)\b) (?:\w+ )?"
    rf"(?:an?|another|his|her|their|its|one) (?:[\w-]+ ){{0,3}}?{_ITEM}\b"
    r"|\b(?:callback|back|again|once more|which|(?:repl|respon|answer|react|acknowledg)\w*)\b"
)
_THE_TWO = re.compile(r"\b(?:the|these|those|both) two(?: \w+)?\b|\bboth (?:numbers|phones)\b")
_CAME = re.compile(
    rf"\b(?:{_ITEM}|one|it)\b[^,;.]{{0,20}} (?:came|went(?! on\b)|arrived|took place)\b"
)
_OF_SOMEBODY = re.compile(  # "LIND's text", never "LIND's phone placed a call"
    r"(?<=\w)(?:'s|(?<=s)') (?:(?!\w*phone\b|device|number|account|\w+ed\b|a\b|an\b)[\w-]+ ){0,3}?"
    rf"{_ITEM}\b(?! (?:logs?|records?|history)\b)"
)
_ON_A_DAY = re.compile(  # what stands before the day of a message or call, never "the March 9 list"
    rf"(?:^\s*|[,(] ?|\bon |\w+day,? |\b(?:morning|afternoon|evening|night|day|{_ITEM}) (?:of |on )"
    r"|\b(?:morning|afternoon|evening|night),? )$",
    re.I,
)
_IN_THAT = re.compile(  # "asked him about it, in a message sent at 9:15 a.m."
    rf"[\s,]*(?:in|via|by) an? (?:[\w-]+ ){{0,3}}?{_ITEM} (?:that was |which was )?"
    r"(?:sent|placed|made|received)\b(?! by\b)"
)
_AT = re.compile(
    r"\b(?:at|around|about|approximately|roughly|exactly|precisely|circa|the|an?) $", re.I
)


class Detail(NamedTuple):
    """Something a clause says of the one record it tells of, where that stands, and whether a
    record plainly holds another."""

    at: int
    said: str
    against: Callable[[Any], bool]


class Clause(NamedTuple):
    start: int
    end: int
    many: bool  # it tells of several, by the same hand and to the same one
    details: list[Detail]
    people: list[Someone]
    act: Verb | None


def problems(check: AnswerCheck, claim: str, parts: Sequence[Part]) -> list[str]:
    """Why the parts that tell of one message or call do not rest on one, or nothing."""
    spans = [(p, *check._span(claim, p)) for p in parts]
    rows = [r for p in parts for c in p.records if (r := check.search.row(c.id))]
    read = check.who.reading(claim)
    events: list[tuple[int, int]] = []
    for a, b in read.events:
        same = events and _IN_THAT.match(read.text, a)
        events[-1:] = [(events[-1][0], b)] if same else [*events[-1:], (a, b)]
    for a, b in events:
        here = [x for x in spans if x[1] < b and a < x[2]]
        clause = _clause(check, claim, a, b, here, rows) if rows else None
        if clause and (why := _apart(check, claim, clause, here, rows)):
            return [why]
        if why := _of_neighbour(check, claim, a, b, here):
            return [why]
    return []


def _of_neighbour(
    check: AnswerCheck, claim: str, start: int, end: int, here: list[tuple[Part, int, int]]
) -> str:
    """Why the one length or the one quote of the one act that a stretch of a claim tells of is not
    shown, or "": the part with the act cites one call or message, which does not hold it, and the
    part with the length or the quote cites another. How the act stands to others ("two minutes
    afterward he called") does not matter: it is one, and so is its record."""
    read = check.who.reading(claim)
    text = read.text
    for a, b in (*read.told_at, *read.titled):
        text = text[:a] + " " * (b - a) + text[b:]
    plain = ca._flat(text)[:end]
    acts = [v for v in read.verbs if v.kind in _ACTS and start <= v.start < end
            and text[v.start] != " "]  # fmt: skip
    acts = [v for v in acts if not (v.kind in ("tell", "write") and v.word.endswith("ing"))]
    if len(acts) != 1 or len(ca._CLOCK.findall(ca._undated(text), start, end)) > 1:
        return ""
    at = acts[0].start
    long = [x for x in claim_times.amounts(plain) if x.at >= start and x.use != "gap"]
    quotes = [q for q in ca._QUOTED.finditer(claim, start, end) if not check._a_name(claim, q)]
    bare = plain
    for x in claim_times.amounts(plain):
        bare = bare[: x.at] + " " * (x.end - x.at) + bare[x.end :]
    for y in (y for y in read.people if y.named and y.end <= end):
        bare = bare[: y.start] + " " * (y.end - y.start) + bare[y.end :]
    if _SET.search(bare, start) or _OF_SOMEBODY.search(plain, at) or _NEW_ITEM.search(plain, at):
        return ""
    act = next((_records(check, p) for p, a, b in here if a <= at < b and p.finding == "shown"), 0)
    for d, x in [(_length(x), x) for x in long] if len(long) == 1 else []:
        if x.none or x.longest or claim_times.is_sum(plain, x) or (
            x.use != "length" and not _FOR.search(plain[: x.at])
        ):  # fmt: skip
            continue
        cited = _shown_at(check, here, d.at)
        calls = [r for r in act or () if not r.group]
        if calls and cited and not any(r.group for r in cited):
            if not any(r.duration_s is not None and not d.against(r) for r in calls):
                if why := _not_one(check, calls, cited, d):
                    return why
    for q in quotes if len(quotes) == 1 else ():
        d, cited = _quote(check, q), _shown_at(check, here, q.start(1))
        if act and cited and all(r.group for r in (*act, *cited)) and all(map(d.against, act)):
            if why := _not_one(check, act, cited, d):
                return why
    return ""


def _shown_at(check: AnswerCheck, here: list[tuple[Part, int, int]], at: int) -> list[Any] | None:
    """What the part cites that stands at a place and is called shown."""
    return next((_records(check, p) for p, a, b in here if a <= at < b and p.finding == "shown"),
                None)  # fmt: skip


def _not_one(check: AnswerCheck, act: list[Any], cited: list[Any], d: Detail) -> str:
    if any(r.id == o.id or check.search.same_event(o, r) for r in act for o in cited):
        return ""
    if sum(any(c.id == cited[0].id for c in p.records) for p in check.parts) > 1:
        return ""  # another part tells of that one too
    return (
        f"{act[0].id}, cited for the message or call itself, does not hold {d.said!r}, and"
        f" {cited[0].id} is another one: what the claim says of one rests on that one's record. It"
        " differs if that record holds another, else it is open"
    )


def _apart(
    check: AnswerCheck,
    claim: str,
    clause: Clause,
    here: list[tuple[Part, int, int]],
    rows: list[Any],
) -> str:
    whole = [x for x in here if _within(claim, x[1:], clause)]
    shown = [(x[1], x[2]) for x in here if x[0].finding == "shown"]
    known = [d for d in clause.details if any(a <= d.at < b for a, b in shown)]

    def other(r: Any) -> Detail | None:
        """What a record, and every copy of it that is cited, holds otherwise."""
        found = None
        for o in copies([r]):
            if (found := next((d for d in known if d.against(o)), None)) is None:
                return None
        return found

    def copies(some: list[Any]) -> list[Any]:
        return [*some, *(o for o in rows for r in some if o.id != r.id
                         and check.search.same_event(o, r))]  # fmt: skip

    def bears(r: Any) -> bool:
        """Whether a record itself holds everybody the clause puts on a side."""
        on = check.who.on(copies([r]))
        return all(any(fits(replace(x, verb=""), o) for o in on) for x in clause.people)

    fit = [r for p, *_ in whole if p.finding == "shown" for r in _records(check, p) or ()
           if not other(r)]  # fmt: skip
    for p, a, b in whole:
        cited = _records(check, p) if p.finding in ("shown", "differs") else None
        if not cited:
            continue
        against = [(r, d) for r in cited if (d := other(r))]
        if len(against) == len(cited):
            r, d = against[0]
            told = any(x < b and a < y for x, y in check.who.reading(claim).told_at)
            if p.finding == "shown" and not told and any(map(bears, fit)):
                continue  # the claim is so, by a record that another part cites
            if p.finding == "shown":
                return (
                    f"part {p.words[:60]!r}: the claim tells of one message or call here, and"
                    f" {r.id} is not of {d.said!r}, which another part calls shown: find the one"
                    " record that the claim means and judge every part by it; what it holds"
                    " otherwise differs"
                )
            if fit:
                return (
                    f"part {p.words[:60]!r}: {r.id} is not of {d.said!r}, so it is not the record"
                    f" the claim means; {fit[0].id} fits what the other parts show: judge this part"
                    " by it"
                )
        if p.finding != "shown" or clause.many:
            continue
        bare = [r for r in cited if not other(r)]
        for x in clause.people:  # a side one record leaves blank is not filled in from another
            if not a <= x.start < b or not a <= x.at < b or not x.named:
                continue
            on = check.who.on(copies(bare))
            if on and against and not any(fits(x, o) for o in on) and not any(
                o.of(x.side) for o in on
            ):  # fmt: skip
                name = claim[x.start : x.end]
                return (
                    f"part {p.words[:60]!r}: {bare[0].id} does not say who that side was, and"
                    f" {against[0][0].id}, another message or call, does not show it: that it was"
                    f" {name!r} is open, a part of its own"
                )
        if why := _very_minute(check, claim, clause, (a, b), cited):
            return f"part {p.words[:60]!r}: {why}"
    return ""


def _records(check: AnswerCheck, p: Part) -> list[Any] | None:
    """The messages and calls a part cites; None when it also rests on something else."""
    found = [check.search.row(c.id) for c in p.records]
    return found if found and all(found) else None


def _within(claim: str, span: tuple[int, int], clause: Clause) -> bool:
    """Whether all the words of a part stand in a clause."""
    out = claim[span[0] : clause.start] if span[0] < clause.start else ""
    out += claim[clause.end : span[1]] if span[1] > clause.end else ""
    return not re.search(r"\w", re.sub(r"\b(?:and|to|but)\b", "", out))


def _clause(
    check: AnswerCheck,
    claim: str,
    start: int,
    end: int,
    here: list[tuple[Part, int, int]],
    rows: list[Any],
) -> Clause | None:
    """A stretch of a claim that tells of one act by one to one, or None."""
    read = check.who.reading(claim)
    text = read.text[:end]
    for a, b in (*read.told_at, *read.titled):
        text = text[:a] + " " * (min(b, end) - a) + text[b:] if a < end else text
    text = " " * start + text[start:]
    plain = ca._flat(text)
    if _ANOTHER.search(plain):
        return None
    acts = [v for v in read.verbs if v.kind in _ACTS and start <= v.start < end
            and text[v.start] != " " and v.subject != "message"]  # fmt: skip
    if len(acts) > 1 and any(v.kind not in ("tell", "write") or not v.word.endswith("ing")
                             for v in acts[1:]):  # fmt: skip
        return None
    act = acts[0] if acts else None
    items = _AN_ITEM.findall(plain)
    if not act and not items or len(items) > 1:
        return None
    read_at = {v.start for v in read.verbs}
    if any(m.lastgroup in ("send", "call", "take") and m.start() not in read_at
           and not m[0].startswith("miss") for m in _VERB.finditer(plain)):  # fmt: skip
        return None  # an act whose side is not read
    if act and (_CAME.search(plain) or _OF_SOMEBODY.search(plain)):
        return None  # "told him to wait, and the call came at 1:40 p.m."
    every = claim_times.amounts(ca._flat(claim))
    long = [x for x in claim_times.amounts(plain) if x.use != "gap"]
    if any((x.at, x.end) not in {(y.at, y.end) for y in every} for x in long):
        return None
    bare = plain
    for x in long:
        bare = bare[: x.at] + " " * (x.end - x.at) + bare[x.end :]
    for m in (*(x for x in read.people if x.named), *_THE_TWO.finditer(plain)):
        a, b = (m.start, m.end) if isinstance(m, Someone) else m.span()
        bare = bare[:a] + " " * (b - a) + bare[b:]  # "DFIR Four", "the two numbers"
    many = bool(_SET.search(bare[:end]))
    opened = [(a, b) for p, a, b in here if p.finding != "shown"]
    people: list[Someone] = []
    for p, a, b in here:
        on = check._rows(p) if p.finding == "shown" else []
        people += check.who.placed(claim, (max(a, start), min(b, end)), on, opened, p)
    people = [
        x for x in people
        if x.named and x.side in (SENT, GOT) and start <= x.start < end and text[x.start] != " "
    ]  # fmt: skip
    people = [x for x in people if not any(a < x.end and x.start < b for a, b in opened)]
    for side in (SENT, GOT):
        if len({x.start for x in people if x.side == side}) > 1:
            return None
    names = [{p.text for p in x.named} for x in people]
    if len(names) == 2 and names[0] & names[1]:
        return None
    if act and any(a <= act.start < b for a, b in opened):
        people = []  # which way it went is not one of the things shown
    people = [*{x.start: x for x in people}.values()]
    details = [_side(check, claim, x) for x in people]
    if not many:
        more = _of_the_record(check, claim, text, plain, start, end, act, long, opened, rows)
        if more is None:
            return None
        details += more
    return Clause(start, end, many, details, people, act)


def _side(check: AnswerCheck, claim: str, x: Someone) -> Detail:
    who = replace(x, verb="")

    def against(r: Any) -> bool:
        on = check.who.on([r])[0]
        return not on.service and not fits(who, on) and _another(who, on)

    return Detail(x.start, claim[x.start : x.end].strip(' ,"“”'), against)


def _another(x: Someone, on: Sides) -> bool:
    """Whether a record that does not have somebody on a side has them on the other, or has there
    only accounts that are known to be another's, or another number than the claim's."""
    if fits(_turned(x), on):
        return True
    there = on.of(x.side)
    if not there:
        return False
    if any(p.kind == "number" for p in x.named):
        return all(any(len(d) > 9 for d in a.digits) for a in there)
    return all(p.kind == "name" for p in x.named) and all(a.tied for a in there)


def _of_the_record(
    check: AnswerCheck,
    claim: str,
    text: str,
    plain: str,
    start: int,
    end: int,
    act: Verb | None,
    long: list[claim_times.Amount],
    opened: list[tuple[int, int]],
    rows: list[Any],
) -> list[Detail] | None:
    """The kind, the time, the day, the length and the quoted words of the one record a clause
    tells of; None when it names two of one kind, and so perhaps two records."""
    out: list[Detail] = []
    clocks = list(ca._CLOCK.finditer(ca._undated(text), start, end))
    days = list(ca._DAY.finditer(text, start, end))
    quotes = [q for q in ca._QUOTED.finditer(claim, start, end) if not check._a_name(claim, q)]
    if len(clocks) > 1 or len(days) > 1 or len(quotes) > 1 or len(long) > 1:
        return None
    if any(claim_times.bound(text[: m.start()]) for m in (*clocks, *days)):
        return None
    if any(not _AT.search(text[: m.start()]) for m in clocks):
        return None
    if any(not _ON_A_DAY.search(text[start : m.start()]) for m in days):
        return None
    also = [v.start for v in check.who.reading(claim).verbs
            if v.word.endswith("ing") and v.kind in _ACTS and v != act]  # fmt: skip
    if any(start <= v < m.start() for v in also for m in (*clocks, *days)):
        return None  # "warned him of a patrol car, telling him at 11:14 p.m. to go"
    blank, times = ca._blank(claim), [m.start() for m in (*clocks, *days)]
    if any(claim_times.is_told(blank, *m.span(), times) for m in (*clocks, *days)):
        return None
    word = act.word if act else ""
    call, wrote = _A_CALL.search(plain, start), _A_TEXT.search(plain, start)
    if act and _CALLED.fullmatch(word) and not check.who.reading(claim)._object(act):
        return None  # "called the roast beef fantastic"
    if act and act.kind in ("tell", "write") and call:
        return None
    if call and not wrote:
        at = act.start if act else call.start()
        out.append(Detail(at, "a call", lambda r: bool(r.group) and not _OF_A_CALL.search(r.text)))
    elif wrote and not call or _WROTE.fullmatch(word) and not call:
        at = act.start if act else wrote.start() if wrote else start
        out.append(Detail(at, "a message", lambda r: not r.group))
    for m in clocks:
        if (d := _clock(check, claim, m)) is not None:
            out.append(d)
    for m in days:
        if ca._EXAMINED.search(text[max(0, m.start() - 60) : m.start()]) or ca._EXAMINED.match(
            text[m.end() :]
        ):
            return None
        if (d := _day(check, claim, m)) is not None:
            out.append(d)
    for x in long:
        if not (x.none or x.longest or claim_times.is_sum(plain, x)) and (
            x.use == "length" or x.use == "" and _FOR.search(plain[: x.at])
        ):
            out.append(_length(x))
    for q in quotes:
        cut = any(a < q.end() and q.start() < b for a, b in opened)  # part of it differs
        held = any(f" {ca._words(q[1])} " in f" {ca._words(r.text)} " for r in rows if r.group)
        if held and len(ca._words(q[1]).split()) > 1 and not cut:
            out.append(_quote(check, q))
    return out


def _clock(check: AnswerCheck, claim: str, m: re.Match[str]) -> Detail | None:
    wanted = ca._minutes(m)
    near = claim[max(0, m.start() - 30) : m.end() + 6]
    rough = ":" not in m[0] and not m[6] or ca._HEDGED.search(near) or ca._LOOSELY.search(near)
    slack = 15 if rough else 2

    def against(r: Any) -> bool:
        moments = check._moments([r.id], None, claim)
        return bool(moments and wanted) and all(
            known and min(abs(ca._minute_of(t) - w) % 1440 for w in wanted) > slack
            and min(1440 - abs(ca._minute_of(t) - w) for w in wanted) > slack
            for t, known in moments
        )  # fmt: skip

    return Detail(m.start(), m[0], against)


def _day(check: AnswerCheck, claim: str, m: re.Match[str]) -> Detail | None:
    named = ca._date(m, ca._year_near(list(ca._DAY.finditer(ca._blank(claim))), m))
    if named is None:
        return None
    year, *day = named

    def against(r: Any) -> bool:
        moments = check._moments([r.id], None, claim)
        return bool(moments) and not any(
            [u.month, u.day] == day and year in (0, u.year)
            for t, _ in moments
            for u in (t, t - timedelta(hours=6))
        )

    return Detail(m.start(), m[0], against)


def _length(x: claim_times.Amount) -> Detail:
    return Detail(
        x.at, x.said,
        lambda r: not r.group and r.duration_s is not None
        and not claim_times.fits_length(x, [r.duration_s]),
    )  # fmt: skip


def _quote(check: AnswerCheck, q: re.Match[str]) -> Detail:
    words = f" {ca._words(q[1])} "

    def against(r: Any) -> bool:
        return bool(
            r.group
            and r.text.strip()
            and words not in check._line_forms(r.id)[1]
            and not ca._marked_in(q[1], [check.search.line(r.id)])
        )

    return Detail(q.start(1), q[0], against)


def _very_minute(
    check: AnswerCheck, claim: str, clause: Clause, span: tuple[int, int], cited: list[Any]
) -> str:
    """Why a part with the claim's clock time does not show it: none of its records began at that
    minute, and another between the same two sides did."""
    clocks = list(ca._CLOCK.finditer(ca._undated(ca._blank(claim)), clause.start, clause.end))
    clocks = [m for m in clocks if any(d.at == m.start() for d in clause.details)]
    if len(clocks) != 1 or not span[0] <= clocks[0].start() < span[1]:
        return ""
    m = clocks[0]
    near = claim[max(0, m.start() - 30) : m.end() + 6]
    if ":" not in m[0] or ca._HEDGED.search(near) or ca._LOOSELY.search(near):
        return ""
    wanted = ca._minutes(m)

    def began(r: Any) -> float:
        """How many minutes after the claimed time a record began, the nearest in any zone."""
        gaps = [ca._minute_of(t) - w for t, known in check._moments([r.id], None, claim)
                if known and t == r.ts for w in wanted]  # fmt: skip
        return min(gaps, key=abs, default=0.0)

    if any(-1.5 <= began(r) < 2 for r in cited):
        return ""
    for r in cited:
        for o in check.search.between_same(r):
            if (
                o.ts and r.ts and abs(o.ts - r.ts) < timedelta(hours=1)
                and 0 <= began(o) < 1
                and not check.search.same_event(o, r)
            ):  # fmt: skip
                return (
                    f"{o.id}, between the same two sides, began at {m[0]}, and {r.id} did not: the"
                    " claim means that one, so judge its details by it"
                )
    return ""

"""Which one record each statement of a claim rests on.

"X wrote 'a' and Y wrote 'b'" makes two statements, each of one message. Checked word by word, any
cited record may give the name, another the time and a third the quote, so that the claim passes
with the two swapped. Here the claim is cut into what it says of single messages and calls, and
each such statement needs one cited record that fits all its details together: who sent it, who got
it, its words, its hour, its day, its length and its app. Where the claim sets one statement after
another, or makes it the answer to another, the two records must stand so.

What cannot be read with certainty is left to the checks on each part. A detail that no cited
record holds is one of those: the checks before this one have let it through, so it is no detail of
the record itself, such as an hour that a message speaks of.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING, Any, NamedTuple
from zoneinfo import ZoneInfo

from core.audit import claim_answer as ca
from core.audit import claim_days, claim_times
from core.audit.claim_reach import _COUNTS, _SENTENCE_END, _level
from core.audit.claim_who import _JOINT, _SAME_ONE, EITHER, GOT, SENT, Someone, fits

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck, Part
    from core.audit.claim_who import Reading

# ---------------------------------------------------------------- acts

_CALLED = re.compile(r"(?:tele)?phon(?:ed|ing)|dial\w+|call(?:ed|ing)|rang|ringing|facetim\w+")
_CALLING = re.compile(rf"\b(?:calls?|voicemails?|{_CALLED.pattern})\b(?! (?:logs?|records?)\b)")
_TO_CALL = re.compile(r" to (?:call|phone|ring|dial|facetime|reach)\b")
_NO_ACT = frozenset("tried trying agreed".split())
_BY_TURNS = re.compile(  # "after texting her": an act of its own, "a text telling her" is none
    r"\b(?:after|before|then|and|while|when|since|following) (?:\w+ )?$"
)
_ITEM = (
    r"(?:calls?|messages?|imessages?|texts?|questions?|repl(?:y|ies)|responses?|voicemails?"
    r"|notes?|posts?|requests?|remarks?|comments?|e-?mails?|pictures?|photos?|images?)"
)
# "after her call at 7:45", "in response to X's text": another message or call than the act's own
_BESIDE = re.compile(
    r"\b(?P<prep>(?:after|before|following|prior to)(?= an? )|after|before|following|prior to|to"
    r"|about|(?:(?<=second )|(?<=minute )|(?<=hour )|(?<=day )"
    r"|(?<=seconds )|(?<=minutes )|(?<=hours )|(?<=days ))of) (?:the|his|her|their|that|this"
    r"|(?<!to )(?<!about )an?"
    r"|(?:(?:the )?[\w.-]+ )?[\w.-]+'s?)"
    rf"(?: (?!(?:and|but|that|who|which|in|on|at|by|to)\b)[\w-]+){{0,3}}?"
    rf" (?:{_ITEM}\b|,? ?(?=\0))"
)
_THEIRS = re.compile(  # "X answered Y's question 'q' at 7:45": the hour is that of the answer
    r"\b(?:repl(?:ied|ying) to|respond(?:ed|ing) to|answer(?:ed|ing)|react(?:ed|ing)[^.;]{0,40}? to"
    r"|acknowledg(?:ed|ing))(?P<whose> (?:(?:the )?[\w.-]+ )?[\w.-]+'s?)"
    rf"(?: [\w-]+){{0,3}}? ?(?:\0+(?: {_ITEM}\b)?|{_ITEM}\b(?:,? ?\0+)?)"
)
_IN_ORDER = re.compile(  # "a call that was followed by a text", "that call preceded the text"
    r"\b(?:(?P<back>(?:was|were|been|being) preceded by"
    r"|followed(?= (?:the|that|this|his|her|their|an?|[\w.-]+'s?) (?![^.;,]*\bby\b))"
    # "it followed by three minutes a call that he had placed"
    r"|followed(?= by (?:[\w-]+ ){1,4}?(?:seconds?|minutes?|hours?|days?)"
    r" (?:the|that|his|her|their|an?|another) ))"
    r"|followed(?= [^.;]{0,50}?\bby\b)"
    r"|preceded(?= (?:the|that|this|his|her|their|an?|[\w.-]+'s?) ))"
)
_A_RECORD = re.compile(  # "the records show an outgoing call"
    r"\b(?:show|list|reflect|record|hold|contain|log)(?:s|ed)? (?:an?|another|one) "
    r"(?:[\w-]+ ){0,4}?(?:call|message|text)\b"
)
_THE_CALL = re.compile(  # "he wrote that he would call, and the call came in at 1:40"
    r"\b(?:the|a|an|another|his|her) (?:[\w-]+ ){0,3}?(?P<what>call|message|text) "
    r"(?:then |also )?(?:came|arrived|was|lasted|ran|began|started|connected|went)\b"
)
_EACH_WAY = re.compile(  # "exchanged four texts", "called each other"
    r"\b(?:exchang|trad|swapp)(?:ed|ing) (?:[\w-]+ ){0,4}?(?P<what>"
    r"(?:calls|voicemails|messages|imessages|texts|e-?mails|notes)\b)"
    r"|\b(?:wrote|written|writing|text(?:ed|ing)|messag(?:ed|ing)|call(?:ed|ing)|phoned) (?:to )?"
    r"(?:each other|one another)\b"
)
_THE_REPLY = re.compile(
    r"\b(?:reply|response|answer)(?= (?:was|came|read|reads|is|said|stated|from)\b|:|,? ?\0)"
)

# ---------------------------------------------------------------- how two statements stand

_HOW_SOON = (
    r"\W*(?:(?:and|but|only|then|shortly|just|soon|right|moments|(?:[\w-]+ ){0,4}?"
    r"(?:seconds?|minutes?|hours?|days?)) )*"
)
_AFTER = re.compile(_HOW_SOON + r"(?:after|following|once)\b")
_BEFORE = re.compile(_HOW_SOON + r"(?:before|prior to)\b")
_NO_CLAUSE = re.compile(  # "after March 6", "before 9:20 a.m.", "shortly after,", "after that"
    r"\W*(?:the )?(?:about |around |approximately )?"
    r"(?:\d|\W*$|(?:which|(?:that|this)\b(?! (?:text|message|call|voicemail|reply)\b)"
    r"|it|them|noon|midnight)\b)|,"
)
_LATER = re.compile(
    r"\b(?:then|(?<!the )later|afterwards?|subsequently|thereafter"
    r"|after(?: which| that| this| it|(?=,))"
    r"|in turn|followed(?: up)?(?: by| with)?)\b"
)
_EARLIER = re.compile(r"\bbefore(?: that| this| it| which|(?=,))\b")
_THAT_ONE = re.compile(r"(?:after|before|following|prior to) (?:that|this) ")
_ANEW = re.compile(r"\b(?:again|another|once more|a second|a third)\b")
_ANSWERS = re.compile(r"repl(?:ied|ies|ying|y)|respond(?:ed|s|ing)|response|answer(?:ed|s|ing)?")
_BACK = re.compile(r" (?:(?!and\b|to\b)[\w-]+ ){0,2}?back\b")

_NTH = {"first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4, "former": 0, "latter": -1,
        "last": -1, "final": -1}  # fmt: skip
_ORDINAL = re.compile(
    rf"(?<!\bas )(?<!\bthan )(?<!\bafter )(?<!\bbefore )(?<!\bto )\bthe ({'|'.join(_NTH)})\b"
    r"(?! (?:time|names?|week|month|day|night|half|part|line|words?|phone"
    r"|number|account|person|man|woman|two|three|few|to)\b)(?: (?:of \w+(?: \w+)? )?"
    rf"(?:\w+ )?(?P<what>{_ITEM})\b)?"
)

# ---------------------------------------------------------------- details

_BY_APP = re.compile(r"\b(?:on|via|over|through|using|by|in|with)(?: the| an?)? $")
_APP_S = re.compile(r" (?:\w+ )?(?:messages?|calls?|chats?|texts?|dms?)\b")
_OF_EACH = re.compile(r"\b(?:each|both)\b(?! of the other)[^.;,]{0,40}$")
_TOTAL = re.compile(r"\btotal\w*|\bcombined\b|\baggregate\b")
_WITH = frozenset("with between among contact".split())


# a set of records or none: which of them a record breaks is no matter of one day
_OF_MANY = re.compile(
    r"\b(?:no|not|never|none|nobody|nothing|neither|without|only|first|last|latest|earliest|next"
    r"|every|each|all|any|until|since|stopped|ceased|began|again|other)\b|n't\b",
    re.I,
)


_TIME_FIRST = re.compile(  # "and at 9:20 a.m. QUILL called": no sentence ends at that "a.m."
    r"\b(?:and|but|then|when|while|that),? (?:at|by|around|about)"
    r" (?:about |around |approximately )?\d{1,2}(?::\d\d)? [ap]\.?m[ .]*$",
    re.I,
)
_MORE_THAN_ONE = re.compile(  # "missed, and a voicemail followed one minute later"
    r"\b(?:(?:two|three|four|five)(?![ -](?:minute|second|hour))|several|both|each|calls|second"
    r"|another|again|twice|followed|later|earlier|after|before|then)\b",
    re.I,
)


class Act(NamedTuple):
    """A word that tells of a message or a call, and where its own stretch begins, when it has
    somebody of its own or is a noun."""

    start: int
    end: int
    word: str
    own: int | None
    placed: bool = False  # it is told of beside another: "after her call", "followed by a text"


@dataclass(frozen=True)
class Detail:
    """One thing a statement says of its record."""

    kind: str
    start: int
    end: int
    fits: Callable[[Any], bool]


@dataclass
class Statement:
    """What a claim says of one message or call, and the cited records that may be it."""

    start: int
    end: int
    details: list[Detail]
    rows: list[Any]
    act: Act | None = None
    sub: bool = False  # it shares its verb with the statement before it

    def carried(self) -> list[Any]:
        return [r for r in self.rows if all(d.fits(r) for d in self.details)]


Pair = Callable[[Any, Any], bool]


class Events:
    """The statements of one claim against the records that an answer cites for them."""

    def __init__(self, check: AnswerCheck, claim: str, parts: Sequence[Part]) -> None:
        self.check, self.claim = check, claim
        self.search = check.search
        self.read: Reading = check.who.reading(claim)
        self.blank = ca._blank(claim)
        self.cited = [
            (check._span(claim, p), p, rows)
            for p in parts
            if p.finding != "open" and (rows := check._rows(p))
        ]
        self.parts = [x for x in self.cited if x[1].finding in ("shown", "confirm")]

    def problem(self) -> str:
        """Why no one record carries a statement, or ""."""
        if why := self._each_way():
            return why
        told: list[tuple[Statement, list[Any]]] = []
        for s in self.statements():
            here = s.carried()
            if not here:
                return self._refusal(s, "")
            if why := self._at_the_minute(s, here):
                return why
            for word, holds, before in self._beside(told, s):
                here = [r for r in here if any(holds(o, r) for o in before)]
                if not here:
                    return self._refusal(s, word)
            told.append((s, here))
        return ""

    def _at_the_minute(self, s: Statement, here: Sequence[Any]) -> str:
        """Why the call that fits a statement is not the one it means: another one between the same
        two sides stands at the very minute the claim gives, and this one a minute or two away."""
        clocks = [d for d in s.details if d.kind == "clock"]
        quoted = any(d.kind == "quote" for d in s.details)
        if len(clocks) != 1 or quoted or any(r.group for r in here):
            return ""
        d, said = clocks[0], self.blank[s.start : s.end]
        if s.sub or len(ca._CLOCK.findall(said)) > 1 or _MORE_THAN_ONE.search(said):
            return ""
        near = self.blank[max(0, d.start - 30) : d.end + 6]
        clock = self.claim[d.start : d.end]
        wanted = [w for m in ca._CLOCK.finditer(clock) for w in ca._minutes(m)]
        if ca._HEDGED.search(near) or ca._LOOSELY.search(near) or ":" not in clock:
            return ""

        def there(r: Any) -> bool:
            own = self.search.zone(r.device_id)
            return bool(own) and any(
                int(ca._minute_of(t)) in wanted
                for t, known in self.check._moments([r.id], None, self.claim) if known
            )  # fmt: skip

        if not all(r.ts and self.search.zone(r.device_id) for r in here) or any(map(there, here)):
            return ""
        for r in here:
            for o in self.search.between_same(r):
                if o.ts and abs((o.ts - r.ts).total_seconds()) < 180 and there(o) and (
                    o.app == r.app and not self.search.same_event(o, r)
                ):  # fmt: skip
                    return (
                        f"{o.id} stands between the same two sides at the very minute the claim"
                        f" gives, and {r.id} does not: the claim means {o.id}, so judge the length"
                        " and every other detail by it; what it holds otherwise differs, in a part"
                        " of its own"
                    )
        return ""

    def _each_way(self) -> str:
        """Why a part that has two people write to or call each other shows it of one of them."""
        for m in _EACH_WAY.finditer(self.read.text):
            at = self._part_at(m.start())
            if at is None or at[1].finding != "shown" or self.read._inside(m.start()):
                continue
            (a, b), p, rows = at
            ids = [i for s in p.searches if s.search in ("messages", "calls")
                   for i in self.search.run(s.search, s.filters).ids]  # fmt: skip
            both = {r.id: r for r in (*rows, *map(self.search.row, ids)) if r}.values()
            if m["what"]:
                of_calls = re.match(r"calls|voicemails", m["what"]) is not None
                both = [r for r in both if bool(r.group) != of_calls]
            ways = {self._writer(r) for r in both}
            if len(ways - {None}) < 2 and not (m["what"] and None in ways):
                return (
                    f"part {p.words[:60]!r}: {m[0]!r} says that both did, and what it rests on goes"
                    " one way only: cite a record each way, or say open what they do not show"
                )
        return ""

    def _refusal(self, s: Statement, word: str) -> str:
        said = " ".join(self.claim[s.start : s.end].split()).strip(" ,;")
        if word:
            return (
                f"the records it cites do not stand as {word!r} says in {said[:90]!r}: look at the"
                " order of the messages and calls around them; what they do not show is open, a"
                " part of its own"
            )
        kinds = {"quote": "the words", "clock": "the time", "day": "the day", "app": "the app",
                 "length": "the length", "call": "that it was a call"}  # fmt: skip
        has = list(dict.fromkeys(kinds.get(d.kind, "who it was") for d in s.details))
        return (
            f"no one record it cites has together what the claim says in {said[:90]!r}"
            f" ({', '.join(has)}): each message or call is judged by one record of its own, not"
            " by a name from one and the words, time or length of another; what that record holds"
            " otherwise differs or is open, in a part of its own"
        )

    # ------------------------------------------------------------------ the details

    def _part_at(self, i: int) -> tuple[tuple[int, int], Part, list[Any]] | None:
        return next((x for x in self.parts if x[0][0] <= i < x[0][1]), None)

    @cached_property
    def details(self) -> list[Detail]:
        out = [*self._who(), *self._quotes(), *self._times(), *self._others()]
        return sorted(out, key=lambda d: d.start)

    def _who(self) -> Iterable[Detail]:
        """Whom each part puts on a side, a name of the document's as the number it stands for."""
        sided: dict[tuple[str, int], list[Someone]] = {}
        for span, p, rows in self.parts:
            for x in self.check.who.placed(self.claim, span, rows, self.check._opened, p):
                if x.named and x.side in (SENT, GOT, EITHER) and x.verb != "than":
                    sided.setdefault((x.side, x.at or x.start), []).append(x)
        for (side, at), them in sided.items():
            # two that one word puts on a side, "X and Y wrote": either will do

            def there(r: Any, them: list[Someone] = them) -> bool:
                (on,) = self.check.who.on([r])
                return any(fits(x, on) for x in them)

            start = min(x.start for x in them)
            same = any(a <= start < b and a <= at < b for a, b in self._spans)
            place = start if side == GOT and same else at
            kind = "between" if side == EITHER and them[0].verb in _WITH else side
            yield Detail(kind, place, max(max(x.end for x in them), at), there)

    def _quotes(self) -> Iterable[Detail]:
        for m in ca._QUOTED.finditer(self.claim):
            if self.read.text[m.start()] == "\x02" or self.check._a_name(self.claim, m):
                continue
            said = [
                self.claim[max(a, m.start(1)) : min(b, m.end(1))]
                for (a, b), _, _ in self.parts
                if a < m.end(1) and m.start(1) < b
            ]
            said = [q for q in said if re.search(r"[^\W_]", q)]
            if said:

                def holds(r: Any, said: list[str] = said) -> bool:
                    return all(self._holds(r, q) for q in said)

                yield Detail("quote", m.start(), m.end(), holds)

    def _holds(self, r: Any, q: str) -> bool:
        held, word = self.check._line_forms(r.id)[1], re.sub(r"^the (?=.)", "", ca._words(q))
        label = " " not in word and word.isalpha() and len(word) > 2 and f" {word}" in held
        return (
            f" {word} " in held or label or ca._marked_in(q, (self.search.line(i) for i in (r.id,)))
        )

    def _times(self) -> Iterable[Detail]:
        """The clock times and the days that date a record, each read alone."""
        blank, times = self.blank, ca._times_in(self.blank)
        ranges = ca._clock_ranges(blank), ca._day_ranges(blank)
        for kind, rx, text in (("clock", ca._CLOCK, ca._undated(blank)), ("day", ca._DAY, blank)):
            found = list(rx.finditer(text))
            same = [x.start() for x in found]
            for m in found:
                a, at = m.start(), self._part_at(m.start())
                if (
                    not at
                    or self.read._inside(a)
                    or claim_times.is_told(blank, a, m.end(), same, times)
                    or any(x[0] <= a < x[1] for x in ranges[kind == "day"])
                    or claim_times.bound(blank[:a])
                ):
                    continue
                zone = at[1].confirm.zone if at[1].confirm else None
                alone = self._alone(blank, found, m)

                def dated(
                    r: Any, kind: str = kind, alone: str = alone, zone: str | None = zone
                ) -> bool:
                    here = ZoneInfo(zone) if zone else None
                    moments = self.check._moments([r.id], here, self.claim)
                    if not moments:
                        return False
                    if kind == "day":
                        none = claim_days.Told(set(), set(), set())  # a told day is no detail here
                        why = self.check._days(alone, moments, "", 0, [], none, blank, [])
                    else:
                        long = [r.duration_s] if r.duration_s is not None else []
                        why = self.check._clocks(
                            self.claim, alone, moments, "", 0, [], set(), long, {}
                        )
                    return not any(w.startswith("no ") for w in why)

                yield Detail(kind, a, m.end(), dated)

    @staticmethod
    def _alone(text: str, found: Iterable[re.Match[str]], m: re.Match[str]) -> str:
        """The text with every other time of its kind, and every weekday, blanked."""
        for x in found:
            if x.start() != m.start():
                text = text[: x.start()] + " " * len(x[0]) + text[x.end() :]
        return ca._WEEKDAY.sub(lambda w: " " * len(w[0]), text)

    def _others(self) -> Iterable[Detail]:
        """A call's length, an app, and that it was a call at all."""
        text = self.read.text
        for x in claim_times.amounts(ca._flat(self.claim)):
            if x.use != "length" or x.none or x.longest or x.beyond or not self._part_at(x.at):
                continue
            if claim_times.in_turn(self.blank, x):
                continue
            if self.read._inside(x.at) or _TOTAL.search(self.blank[max(0, x.at - 60) : x.end + 30]):
                continue

            def ran(r: Any, x: claim_times.Amount = x) -> bool:
                return r.duration_s is not None and claim_times.fits_length(x, [r.duration_s])

            yield Detail("length", x.at, x.end, ran)
        for m in ca._APP_NAMED.finditer(self.blank):
            by = _BY_APP.search(self.blank[: m.start()]) or _APP_S.match(self.blank, m.end())
            if by and self._part_at(m.start()) and not self.read._inside(m.start()):

                def of_app(r: Any, app: str = m[1].casefold()) -> bool:
                    line = ca._NOT_SAID.sub("", self.search.line(r.id).split(" | ", 1)[1])
                    return app in line.casefold()

                yield Detail("app", m.start(), m.end(), of_app)
        for v in self.read.verbs:
            if v.kind == "call" and _CALLED.fullmatch(v.word) and self._part_at(v.start):
                if not self.read._inside(v.start):
                    yield Detail("call", v.start, v.end, lambda r: not r.group)
        for act in self._acts:  # "after a call between the two"; "after that call" is one told of
            if _THAT_ONE.match(text, act.start):
                continue
            if act.placed and self._part_at(act.start) and (m := _BESIDE.match(text, act.start)):
                what = re.search(r"(voicemail|call)|(text|message|note|post|picture|photo)", m[0])
                if what:

                    def of_kind(r: Any, a_call: bool = bool(what[1])) -> bool:
                        return bool(r.group) != a_call

                    yield Detail("call", m.start(), m.end(), of_kind)

    # ------------------------------------------------------------------ the statements

    @cached_property
    def _text(self) -> str:
        """The claim with its quotes blanked, a full stop only where a sentence ends."""
        read = self.read
        same = zip(self.claim, read.even, read.text, strict=True)
        text = _level("".join(c if e == t else t for c, e, t in same))
        return ca._DAY.sub(lambda m: m[0].replace(",", " "), text)

    @cached_property
    def _ends(self) -> list[int]:
        """Where each sentence, or half of one, ends."""
        return sorted(
            m
            for m in {
                m.end() for rx in (_SENTENCE_END, re.compile(";")) for m in rx.finditer(self._text)
            }
            if not _TIME_FIRST.search(self._text[max(0, m - 60) : m])
        )

    @cached_property
    def _theirs(self) -> list[tuple[int, int]]:
        """Where a claim names, inside what it says of an answer, the message that was answered."""
        found = _THEIRS.finditer(self.read.text)
        return [m.span("whose")[:1] + (m.end(),) for m in found if not self.read._inside(m.start())]

    def _answered_words(self, d: Detail) -> bool:
        return any(a <= d.start < b for a, b in self._theirs)

    @cached_property
    def _acts(self) -> list[Act]:
        """The words that tell of a message or a call each: a verb with somebody of its own, "the
        reply was", or another message or call that stands beside one ("after her text")."""
        text, inside = self.read.text, self.read._inside
        nouns = [
            Act(m.start(), m.end(), word or m["prep"], m.start(), not word)
            for rx, word in ((_THE_REPLY, "reply"), (_BESIDE, ""))
            for m in rx.finditer(text)
            if not inside(m.start()) and not any(x <= m.start() < y for x, y in self._theirs)
        ]
        nouns += [Act(m.start(), m.end(), m[0], m.start(), True) for m in _IN_ORDER.finditer(text)]
        nouns += [Act(m.start(), m.end(), "record", None) for m in _A_RECORD.finditer(text)]
        out: list[Act] = []
        for v in self.read.verbs:
            if v.kind not in ("tell", "write", "send", "call", "take", "both"):
                continue
            if v.word in _NO_ACT and not _TO_CALL.match(text, v.end):
                continue
            if inside(v.start) or any(n.start < v.end and v.start < n.end for n in nouns):
                continue
            last = out[-1].end if out else 0
            who = v.subject if isinstance(v.subject, Someone) and not v.elided else None
            own = who.start if who and last <= who.start < v.start else None
            if v.word.endswith("ing") and own is None and not _BY_TURNS.search(text[: v.start]):
                continue  # "sent a text asking": of the same message
            out.append(Act(v.start, v.end, v.word, own))
        out = sorted([*out, *nouns], key=lambda x: (x.start, x.end))
        for m in _THE_CALL.finditer(text):  # none is told of before it, but in what somebody said
            before = [x for x in _CALLING.finditer(text, 0, m.start()) if not inside(x.start())]
            if m["what"] == "call" and not before and any(x.start < m.start() for x in out):
                out.append(Act(m.start(), m.end(), "call", m.start()))
        return sorted(out, key=lambda x: (x.start, x.end))

    @cached_property
    def _spans(self) -> list[tuple[int, int]]:
        """The stretches of the claim that tell of one message or call each."""
        text, cuts = self._text, {0, *(x.start for x in self._acts if x.placed)}
        named = [p.start for p in self.read.people if p.named]
        for x, y in zip(self._acts, self._acts[1:], strict=False):
            low = max([x.end, *(e for e in self._ends if x.end <= e <= y.start)])
            if low > x.end and not _SAME_ONE.match(self.read.text, low):
                continue  # a sentence of its own begins between them
            end = y.own if y.own is not None and y.own >= low else y.start
            if y.placed:
                continue
            joints = self._joints(x.end if low == x.end else low, end) or self._joints(low, y.start)
            clear = [
                m.start() for m in joints
                if re.search(r"\b(?:and|but|while|when|whereas|which|who)\b", m[0])
                and not any(m.end() <= p < end for p in named)
            ]  # fmt: skip
            opens = max([0, *(c for c in cuts if c <= x.start)])
            if joints and any(
                rx.match(self.read.text, i)
                for rx in (_AFTER, _BEFORE)
                for i in (opens, self._dated(opens))
            ):
                cuts.add(joints[0].start())  # "after the call, at 9:12 a.m., she texted"
            elif joints:
                cuts.add(clear[-1] if clear else joints[-1].start())
            elif end == y.own:
                cuts.add(end)
        cuts |= {e for e in self._ends if not _SAME_ONE.match(self.read.text, e)}
        nth = [*_ORDINAL.finditer(self.read.text)]
        for m, n in zip(nth, nth[1:], strict=False):  # "the first from X and the second from Y"
            joints = self._joints(m.end(), n.start())
            if joints and not any(m.end() <= c <= n.start() for c in cuts):
                cuts.add(joints[-1].start())
            if text[: m.start()].endswith("for "):  # "1:40 for the first and 1:15 for the second"
                cuts.add(text.rfind("\0", 0, m.start()) + 1)
        cuts = {c for c in cuts if c < len(text)}
        return [*zip(sorted(cuts), [*sorted(cuts)[1:], len(text)], strict=True)]

    def _joints(self, a: int, b: int) -> list[re.Match[str]]:
        """The words and marks between two places that may begin another statement, not the comma
        that opens a quote."""
        found = _JOINT.finditer(self._text, a, b)
        return [m for m in found if not re.match(r"[,: ]*\0", self._text[m.start() : b])]

    def statements(self) -> list[Statement]:
        out: list[Statement] = []
        for a, b in self._spans:
            here = [(x, y) for x, y in self._theirs if a <= x < b]
            for x, y in (*here, (a, b)):
                own = [
                    d for d in self.details if x <= d.start < y
                    and ((x, y) == (a, b)) != (d.kind == "quote" and self._answered_words(d))
                ]  # fmt: skip
                rows = {r.id: r for d in own if (at := self._part_at(d.start)) for r in at[2]}
                ordered = list(rows.values())
                # what no cited record has is no detail of a record: another check has read it
                own = [d for d in own if any(d.fits(r) for r in ordered)]
                act = next((v for v in self._acts if x <= v.start < y), None)
                if own:
                    out += self._cut(x, y, own, self._nth(x, y, own) or ordered, act)
        return out

    def _nth(self, a: int, b: int, details: Sequence[Detail]) -> list[Any]:
        """The one record that "the first" or "the second" names among those the claim has just
        told of, with the copies of it; nothing when they are not plainly those cited."""
        every = [*_ORDINAL.finditer(self.read.text)]
        here = [m for m in every if a <= m.start() < b]
        if len(here) != 1:
            return []
        at = here[0].start()
        if self.read.text[:at].endswith("for "):
            at = b
        before = [d for d in details if d.kind in ("clock", "day", "quote", "length")
                  and d.start < at]  # fmt: skip
        what = here[0]["what"] or ""
        rows = {
            r.id: r for (x, _), _, rs in self.cited if x < b for r in rs
            if not what or ("call" in what or "voicemail" in what) == (not r.group)
        }  # fmt: skip
        if len({bool(r.group) for r in rows.values()}) != 1 or not all(r.ts for r in rows.values()):
            return []
        if not all(d.fits(r) for d in before for r in rows.values()):
            return []  # "on June 1 and June 5, the last at 8:32"
        told = self.search.joined(sorted(rows.values(), key=lambda r: (r.ts, r.id)))
        said = {ca._number(m[1]) for m in _COUNTS.finditer(ca._countable(self.blank))}
        said |= {2 for _ in re.finditer(r"\b(?:twice|both|two)\b", self.read.text)}
        places = [_NTH[m[1]] for m in every]
        exact = len(told) == max(places) + 1 > 1 and -1 not in places
        if len(told) not in said and not exact or len(told) <= max(places):
            return []
        return told[_NTH[here[0][1]]]

    def _cut(
        self, a: int, b: int, details: list[Detail], rows: list[Any], act: Act | None
    ) -> list[Statement]:
        """One statement, or one for each of the times, words or people that one verb is given:
        "called Y at 7:40 and Z at 7:45"."""
        by_kind: dict[str, list[Detail]] = {}
        for d in details:
            by_kind.setdefault(d.kind, []).append(d)
        if len({self.claim[d.start : d.end].casefold() for d in by_kind.get("app", ())}) > 1:
            details = [d for d in details if d.kind != "app"]  # "on Signal, Viber and WhatsApp"
        if sum(d.kind in ("between", EITHER) for d in details) > 2:  # "in contact with X, Y and Z"
            details = [d for d in details if d.kind not in ("between", EITHER)]
            by_kind.pop(EITHER, None)
        many = {k: ds for k, ds in by_kind.items() if len(ds) > 1 and self._apart(ds)}
        if not many:
            return [Statement(a, b, details, rows, act)]
        n = max(map(len, many.values()))
        lead = max(many.values(), key=lambda ds: (len(ds), -ds[0].start))
        cuts = [a]
        for x, y in zip(lead, lead[1:], strict=False):
            joints = [*_JOINT.finditer(self._text, self._past(x), y.start)]
            worded = [m for m in joints if re.search(r"\w|;", m[0])]
            cuts.append(worded[0].start() if worded else joints[-1].start())
        spans = [*zip(cuts, [*cuts[1:], b], strict=True)]
        own = [[d for ds in many.values() for d in ds if x <= d.start < y] for x, y in spans]
        one = [d for d in details if d.kind not in many]
        even = all(len(ds) == n for ds in many.values())
        if even and "respectively" in self.read.text[a:b]:
            own = [list(ds) for ds in zip(*many.values(), strict=True)]
        elif not even or any(len({d.kind for d in ds}) != len(many) for ds in own):
            # they do not go together one by one: each with nothing but who it was
            whose = [d for d in one if d.kind in (SENT, GOT, "call")]
            loose = [d for k, ds in many.items() if k not in (SENT, GOT, EITHER) for d in ds]
            return [Statement(d.start, d.end, [d, *whose], rows, act, sub=True) for d in loose]
        first = min(ds[0].start for ds in many.values())
        last = max(ds[-1].end for ds in many.values())
        # who it was, the day and the app are said of each when they stand before or behind them
        # all, a length when it is that of "each"; any other detail is its neighbour's
        lone = ("length", "quote", "clock")
        shared = [
            d for d in one if not first < d.start < last and d.kind not in lone
            or d.kind == "length" and _OF_EACH.search(self.read.text[a : d.start])
        ]  # fmt: skip
        near = [d for d in one if d not in shared]
        out = []
        for (x, y), ds in zip(spans, own, strict=True):
            ds = [*ds, *shared, *(d for d in near if x <= d.start < y)]
            out.append(Statement(x, y, ds, rows, act, sub=x > a))
        return out

    def _apart(self, ds: list[Detail]) -> bool:
        """Whether details of one kind may be of several records: a word joins each to the next."""
        return ds[0].kind not in ("call", "app", "between") and all(
            _JOINT.search(self._text, self._past(x), y.start)
            for x, y in zip(ds, ds[1:], strict=False)
        )

    def _past(self, d: Detail) -> int:
        """Where a detail ends, before the comma that stands inside a quote's own marks."""
        return d.end - (d.kind == "quote" and self._text[d.end - 1] == ",")

    # ------------------------------------------------------------------ one beside another

    def _beside(
        self, told: Sequence[tuple[Statement, list[Any]]], y: Statement
    ) -> Iterable[tuple[str, Pair, list[Any]]]:
        """The words that say how a statement stands to those before it: each with what must hold
        between two records, and the records of the statement it looks back to."""
        text = self.read.text
        act = y.act
        if y.sub or act is None:
            if y.sub and told and (m := _ANEW.search(text, y.start, y.end)):
                yield m[0], self._another, told[-1][1]
            return
        said = self._part_at(act.start)
        answers = bool(_ANSWERS.fullmatch(act.word)) and said is not None
        if answers:
            yield from self._reply(told, y, act.word)
        if not told:
            return
        x, left = told[-1]
        # what stands right before it, which may say nothing else: "minutes after that text, he ..."
        just = next((a for a, b in self._spans if b == y.start), x.start)
        same = not any(just < e <= y.start for e in self._ends)

        def turned(o: Any, r: Any) -> bool:
            return self._then(r, o)

        if act.placed and self._opens_another(x, act):
            return  # "He called. A minute before the call, she had written": of what comes next
        if act.placed and (m := _IN_ORDER.match(text, act.start)):
            yield act.word, turned if m["back"] else self._then, left
        elif m := self._opens(_AFTER, y.start):
            yield m, turned, left
        elif m := self._opens(_BEFORE, y.start):
            yield m, self._then, left
        elif same and (m := self._opens(_AFTER, just)):
            yield m, self._then, left
        elif same and (m := self._opens(_BEFORE, just)):
            yield m, turned, left
        elif x.act and x.act.word == "to" and re.search(r"\b(?:response|reply|answer) $",
                                                        text[: x.start]):  # fmt: skip
            yield "in response to", self._then, left
        elif (w := _EARLIER.search(text, y.start, act.start)) and self._part_at(w.start()):
            yield w[0], turned, left
        elif (w := _LATER.search(text, y.start, act.start)) and self._part_at(w.start()):
            yield w[0], self._then, left
        elif not answers and said and (w := _BACK.match(text, act.end)):
            yield act.word + w[0], self._then, left

    def _opens_another(self, x: Statement, act: Act) -> bool:
        """Whether "before the call" stands in a sentence of its own ahead of another act, whose
        place beside that call it gives, and not the place of what was told of before it."""
        later = next((v for v in self._acts if v.start >= act.end and not v.placed), None)
        return (
            later is not None
            and _BESIDE.match(self.read.text, act.start) is not None
            and any(x.start < e <= act.start for e in self._ends)
            and not any(act.end <= e <= later.start for e in self._ends)
        )

    def _opens(self, rx: re.Pattern[str], at: int) -> str:
        """The "after" or "before" that a statement opens with, when an act follows it."""
        m = rx.match(self.read.text, at) or rx.match(self.read.text, self._dated(at))
        if m and self.check.days._event_name(self.claim[m.end() :]):
            return ""  # "the day before the MEETING, ...": an event of the document, no record
        if not m or not self._part_at(m.end() - 1) or _NO_CLAUSE.match(self.read.text, m.end()):
            return ""
        return m[0].strip(" ,.")

    def _dated(self, at: int) -> int:
        """Where a statement goes on behind the day or the hour it opens with."""
        m = re.compile(r"\W*(?:on|at|in|by)\b[^,]{3,40}(?:, 20\d\d)?,", re.I).match(self._text, at)
        return m.end() if m and re.search(r"\d", m[0]) else at

    @staticmethod
    def _another(a: Any, b: Any) -> bool:
        return bool(a.id != b.id)

    def _then(self, a: Any, b: Any) -> bool:
        """Whether one record stands before another."""
        return bool(
            a.id != b.id and a.ts and b.ts and a.ts <= b.ts and not self.search.same_event(a, b)
        )

    # ------------------------------------------------------------------ answers

    def _reply(
        self, told: Sequence[tuple[Statement, list[Any]]], y: Statement, word: str
    ) -> Iterable[tuple[str, Pair, list[Any]]]:
        """A reply is the next message the other way in the same chat: it stands after the message
        it answers, with nothing between the two but more of the same two writers' own."""
        mine = [r for r in y.carried() if r.group]
        if len(mine) < len(y.carried()):
            return  # a call answered
        asked = [o for _, rows in told for o in rows if o.group]
        if asked and any(self._writer(o) != self._writer(r) for o in asked for r in mine):
            yield word, self._answers, asked
        elif not told or asked:
            yield word, lambda _, r: bool(self._answered(r)), [None]

    @staticmethod
    def _writer(r: Any) -> Any:
        return "own" if r.direction == "outgoing" else r.sides[0]

    def _answered(self, r: Any) -> list[Any]:
        """The other side's messages that stand right before a message, in its chat, when only the
        writer's own stand between; and the message itself when the file does not say who wrote."""
        if self._writer(r) is None or r.ts is None:
            return [r]
        out: list[Any] = []
        for o in reversed([o for o in self.search.chat(r) if o.ts and (o.ts, o.id) < (r.ts, r.id)]):
            if self._writer(o) is None:
                return [r]
            if self._writer(o) == self._writer(r):
                if out:
                    break
            elif out and self._writer(o) != self._writer(out[0]):
                break
            else:
                out.append(o)
        return out

    def _answers(self, a: Any, b: Any) -> bool:
        before = self._answered(b)
        return before == [b] or any(o.id == a.id or self.search.same_event(o, a) for o in before)


def another_day(check: AnswerCheck, claim: str, p: Part) -> str:
    """Why a record of another day does not differ from a claimed one: nothing marks it as the very
    message or call that the claim means, so that one may be missing from the files."""
    rows = [r for c in p.records if (r := check.search.row(c.id)) and r.ts]
    if not rows:
        return ""
    read, blank = check.who.reading(claim), ca._blank(claim)
    text = _level(blank)
    a, b = check._span(claim, p)
    ends = [0, *(m.end() for m in _SENTENCE_END.finditer(text)), len(text)]
    low = max(e for e in ends[:-1] if e <= a)
    high = min(e for e in ends[1:] if e >= b)
    said = text[low:high]
    if _OF_MANY.search(said) or _COUNTS.search(ca._countable(said)) or ca._day_ranges(said):
        return ""  # what is said of a whole period is weighed by claim_reach.py
    days = [m for m in ca._DAY.finditer(blank, a, b)] or [*ca._DAY.finditer(blank)]
    dated = [d for m in days if not claim_times.bound(blank[: m.start()])
             and (d := ca._date(m, None))]  # fmt: skip
    if len(dated) != 1 or any(low <= x < high for x, *_ in read.told):
        return ""
    if any(x in read.text[low:high] for x in "\0") or claim_times.bound(blank[: days[0].start()]):
        return ""
    clocks = [ca._minutes(m) for m in ca._CLOCK.finditer(text, low, high)]
    lengths = [x for x in claim_times.amounts(ca._flat(said)) if x.use == "length"]
    for r in rows:
        moments = [t for t, _ in check._moments([r.id], None, claim)]
        if any((t.month, t.day) == dated[0][1:] for t in moments):
            return ""
        at = [ca._minute_of(t) for t in moments]
        held = check._line_forms(r.id)[1]
        if any(f" {ca._words(q)} " in held for q in ca._QUOTED.findall(claim)):
            return ""
        if any(abs(t - w) <= 2 for ws in clocks for w in ws for t in at):
            return ""
        if r.duration_s and any(claim_times.fits_length(x, [r.duration_s]) for x in lengths):
            return ""
    what = "message" if rows[0].group else "call"
    return (
        f"{rows[0].id} stands on another day than {days[0][0]!r}, and neither its words, its time"
        f" of day nor its length marks it as the very {what} the claim means: that one may not be"
        " in these files, so the day is open"
    )

"""What a call record can carry of a claim, and what it never holds.

A call record holds two sides, a way, a start, a length, a kind and perhaps a mark that nobody took
the call. A claim says more than that in more ways than anyone can list: who hung up, what was
said, where somebody stood, why he rang. So the words are not listed but the other way about: the
words a call log is told in are, and a part that rests on calls alone may use no other. The few of
them that say how a call went, whether it was taken, returned or made again, each need what holds
it.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Any

from core.audit.claim_counts import Counter

Near = Callable[[int], list[Any]]  # the cited records that the words at a place speak of

# Words in which a call log is told, and which say nothing beyond what such a record holds.
_GRAMMAR = """
a an the this that these those it its itself he she they him her his hers their theirs them who
whom whose which what when where while and or but nor not no none neither either both each every
all any some other others another one ones only also as at by for from in into of off on onto over
out to toward towards through throughout under up upon via with within inside without is was were
are be been being am has had have having did does do done would could can may might there here so
such then than if because since during between among about around against per own same different
remaining separate distinct respective respectively certain following follows followed preceding
preceded however further furthermore again back just even already still yet instead rather there's
more most
less least fewer few several many much very too quite well total altogether together equal combined
overall single sole entire whole first last next final initial mr mrs ms dr us i you we s never
ever always my our your multiple numerous various occasion occasions excess upwards maximum minimum
man men woman women
"""
_FRAMING = """
touch above below aforementioned said foregoing activity affiant co confirm confirmed confirms
confirming corroborated corroborates learned obtained retrieved determined established establishes
"""
_TIME = """
second seconds minute minutes hour hours day days week weeks month months year years moment moments
time times morning mornings afternoon evening evenings night nights nightly midnight noon midday
dawn daybreak overnight tonight today yesterday tomorrow date dated dates early earlier earliest
late later latest shortly soon immediately promptly before after afterward afterwards beforehand
subsequently subsequent previous previously prior until till by past ago eve holiday daily
consecutive successive continuous sequence row span spanning spanned gap interval pause apart
elapsed passed period window range spread course half quarter approximately approx roughly nearly
almost exactly precisely circa some little bit somewhat slightly close near just barely merely
simply alone
short shorter shortest long longer longest brief briefly length lengths duration durations lengthy
quick lasted lasting last lasts ran run running runs took take takes taking continued continuing
continue began begin begins beginning started start starts starting commenced commencing opened
open ended end ends ending finished finish concluded concluding stopped amounted amount measured
total totaled totalled totaling totalling local zone standard daylight eastern central mountain
pacific est edt et cst cdt ct mst mdt mt pst pdt pt utc gmt am pm o'clock hrs hr min mins sec secs
spent happened occurred occur occurring place fell fall falls stood stand stands stayed remained
remain day's night's hour's minute's minutes' hours' days'
"""
_CALLS = """
call calls called calling caller callers callee phone phones phoned phoning telephone telephones
telephoned telephonic telephonically cellphone cellular cell mobile handset device devices iphone
smartphone line lines landline dial dialed dialled dialing dials rang ring rings ringing rung
place placed places placing make made makes making initiate initiated initiating originate
originated originating attempt attempted attempts attempting try tried trying tries contact
contacted contacting contacts reach reached reaching receive received receiving receives recipient
got get gets getting came come comes coming went go goes going gone outgoing incoming inbound
outbound direction directions way ways side sides exchange exchanged exchanges exchanging
communicate communicated communication communications connection use used uses using user user's
party parties person people individual individuals someone somebody anyone anybody nobody number
numbers number's digits digit identifier identifiers id ids account accounts account's username
usernames handle profile app apps application applications platform service address name names
named unnamed unknown unidentified anonymous withheld blocked private restricted hidden unlisted
saved saves stored alternate alternated alternately turn returned return returning answer answered
answering unanswered miss missed missing connected connect connecting picked pick took accepted
accept completed complete voicemail voicemails mailbox message messages messaging chat chats leave
left leaving video voice audio recall redial redialed redialled followed series string flurry
succession group's associated
"""
_RECORD = """
log logs logged logging log's record records recorded recording recordings list lists listed
listing entry entries report reports reported reporting reportedly show shows showed shown showing
display displayed displays displaying hold holds held holding contain contains contained
containing carry carries carried bear bears bearing note notes noted reflect reflects reflected
reflecting indicate indicates indicated indicating register registered registers registering mark
marks marked marking label labeled labelled give gives gave given giving state states stated store
stores storing history extraction extract extracted extracts forensic forensically download
downloaded examination examined examiner review reviewed reviewing reveal reveals revealed appear
appears appeared appearing seized search searched according affiant agent agents analysis data
file files database table source type types kind kinds item items exhibit exhibits subject target
defendant government identified identifies identify identifying identical corresponding matching
matched match match's assigned belonging belongs belong linked under refer refers referred
described describes seen see found find finds detail details information available account count
counts counted number numbered comprising comprised consisted consisting consist consists include
includes included including originally respect regard regards regarding related relating relate
toll billing carrier network system
"""
_WORDS = frozenset(" ".join((_GRAMMAR, _FRAMING, _TIME, _CALLS, _RECORD)).split())
_TEXTING = frozenset(
    "text texts texted texting sms mms message messages messaged messaging wrote write writes"
    " writing written send sends sent sending sender group".split()
)
_WRITING = _TEXTING | frozenset(
    "forward forwarded photo photos picture pictures image images video videos voice note notes"
    " file files document documents attachment attached pdf audio".split()
)
_DAYS = frozenset(
    "monday tuesday wednesday thursday friday saturday sunday january february march april"
    " may june july august september october november december jan feb mar apr jun jul"
    " aug sep sept oct nov dec"
    " weekday weekdays weekend spring summer fall autumn winter".split()
)
_COUNTING = re.compile(
    r"(?:(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|(?:thir|four|fif|six"
    r"|seven|eigh|nine)teen|twent[yi]|thirt[yi]|fort[yi]|fift[yi]|sixt[yi]|sevent[yi]|eight[yi]"
    r"|ninet[yi]|hundred|thousand|dozen|once|twice|thrice|pair|couple|number|first|second|third"
    r"|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|(?:\w+)teenth|(?:\w+)tieth"
    r"|\d\w*|half|quarter)-?)+"
)
_IN_SUM = re.compile(  # a sum, and no answer
    r"\b(?:when )?taken (?=together\b|as a whole\b)|\badd(?:s|ed|ing)? up (?=to\b)", re.I
)
_ONE_WORD = re.compile(r"(?<![\w@.])[^\W\d_]+(?:['’][^\W\d_]+)?(?![\w@]|\.\w|-\d)")  # no id
# "her office line", "New York time"
_WHOSE_LINE = re.compile(r"\b(?:home|office|work|business|desk|house|store|shop)$", re.I)
_LINE = re.compile(r"\W+(?:tele)?(?:phone|number|line|cell|landline|account)s?\b", re.I)
_HOUR_THERE = re.compile(  # "a little after four in the morning in Chicago"
    r"\b(?:morning|afternoon|evening|night|noon|midnight|time)\b[^.;,]{0,40} in(?: New)?$"
)
_CITY_TIME = re.compile(r"(?:\W+[A-Z]\w+)?\W+(?:local )?[Tt]ime\b")

# ---------------------------------------------------------------- how a call went

_NOT = r"(?:not|never|n['’]t|nobody|no one|no-one|none|neither|nor|un)"
# nobody took it
_UNTAKEN = re.compile(
    r"\b(?:missed|miss|missing|unanswered)\b"
    rf"|(?:\b|(?=n['’]t)){_NOT}\b[^.;,]{{0,30}}?\b(?:answer(?:ed|s|ing)?"
    r"|pick(?:ed|s)? up|picking up|took|takes?|taken"
    r"|accept(?:ed|s)?|connect(?:ed)?|complete[d]?)\b"
    r"|\bno (?:\w+ )?answer\b|\bwithout (?:\w+ ){0,3}?(?:answer(?:ed|ing)?|picking up)\b",
    re.I,
)
# somebody or something took it
_TAKEN = re.compile(
    r"\b(?:answer(?:ed|s|ing)?|accept(?:ed|s|ing)?|pick(?:ed|s|ing)?(?: \w+){0,3}? up"
    r"|t(?:ook|akes?|aking|aken) (?:(?:a|an|the|that|this|his|her|their|one|two) )?"
    r"(?:(?!to |minutes? |hours? |seconds? )[^\W\d_][\w'’-]* ){0,4}?calls?)\b",
    re.I,
)
_CONNECTED = re.compile(
    r"\b(?:connected|connects?|connection|completed|(?:got|get|went|put) through"
    r"|(?<!to )(?<!attempt to )reach(?:ed|es)?)\b(?! out\b)",
    re.I,
)
_TRYING = re.compile(r"\b(?:tr(?:y|ied|ying)|attempt\w*)(?: \w+)? to $", re.I)
_LEFT = re.compile(
    r"\bvoice ?mails?\b|\b(?:left|leav(?:e|es|ing))\b[^.;]{0,40}?\bmessages?\b", re.I
)
_KIND = re.compile(r"\b(?:(video)|(voice(?! ?mail)|audio))\b", re.I)
_AGAIN = re.compile(
    r"\b(?P<back>(?:call|phon|telephon|dial|rang|ring|contact)\w*\b(?: [^\W\d_][\w'’-]*){0,3}? back"
    r"|return(?:ed|s|ing)?\b(?! to\b))"
    r"|\b(?P<more>again|redial(?:l?ed|s)?|recalled|(?:another|further|additional) "
    r"(?:(?!number|phone|account|line|person|app)[^\W\d_][\w-]* ){0,3}?calls?)\b",
    re.I,
)
_NEITHER = re.compile(r"\b(?:neither|none|not one)\b[^.;,]*$", re.I)
_WITHOUT = re.compile(r"\b(?:without|no) (?:an? |any |ever )?$", re.I)
_CLAUSE_OF = re.compile(r"[,.;:]\s|\band\b")
_SOMEBODYS = re.compile(  # whose the call was: "another call from her", "he placed another call"
    r"\b(?:from|to|with|between|by|placed?|made|makes?|got|gave|received?|took|tried|had)\b", re.I
)
_ITSELF = frozenset("call calls it they that this which line entry log each both one last".split())
_WHO_ENDED = re.compile(
    r"\b(?P<who>[^\W\d_][\w'’.-]*) (?:then |abruptly |quickly |promptly )?"
    r"(?:end(?:ed|s)|finish(?:ed|es)|conclud(?:ed|es)|stop(?:ped|s))\b"
    r"(?= (?:the|that|this|his|her|their|it)\b)",
    re.I,
)
_IN_A_ROW = re.compile(
    r"\b(?:consecutive|successive|back[- ]to[- ]back|in a row)\b"
    r"(?! (?:\w+ )?(?:days?|nights?|mornings?|evenings?|afternoons?|weeks?)\b)",
    re.I,
)
_PLACE = re.compile(r"\b(?:from|in|at|near|outside|inside)$", re.I)
_ORDER = re.compile(r"\b(?:before|after|earlier|later|first|last|preced\w+|follow\w+)\b", re.I)
_AFTER = re.compile(r"\b(?:before|after|following|of|since|during|until)\b[^.;,]{0,40}$", re.I)


# which way it went
_WENT = re.compile(
    r"\b(?:called|phoned|telephoned|dial(?:l?ed|s)|rang|made|placed|received|initiated|incoming"
    r"|outgoing|inbound|outbound|(?:came|coming|went) (?:in|out|from|to))\b",
    re.I,
)


_CAME = re.compile(r"received|incoming|inbound|(?:came|coming) (?:in|from|to)", re.I)
# what is said of each of several calls: "missed both calls", "each lasted", "the calls connected"
_OF_EACH = re.compile(
    r"(?<!\bin )(?<!\bat )(?<!\bafter )\b(?:each|both|all|every|neither|none)\b"
    r"(?! (?:of the )?(?:\w+ )?(?:(?:tele|cell)?phones?|(?:call )?logs?|devices?|handsets?|sides"
    r"|men|women|parties|numbers?|other|way|direction|reports?|extractions?|accounts?|days?)\b)"
    r"|\b(?:the|these|those|his|her|their|both|\w+'s?) (?:[\w-]+ ){0,3}?"
    r"(?:calls|attempts|voicemails)"
    r"(?= (?:\w+ ){0,2}?(?:were|connected|lasted|ran|went|rang|had)\b)",
    re.I,
)
_OF_ONE = re.compile(
    r"\b(?:one|two|three|some|most|many|the (?:first|second|third|last|latter|former|other|longest"
    r"|shortest)) of\b|\b(?:first|second|third|last|latter|former|other|longest|shortest)\b"
    r"|\b(?:except|but one|not (?:both|all|each|every))\b",
    re.I,
)
_BREAK = re.compile(r"[.;:]\s|,\s(?!and (?:each|both|all|neither|none)\b)")


def of_each(said: str, at: int) -> bool:
    """Whether the words at a place speak of each of the calls just named, and not of one."""
    lo = max((m.end() for m in _BREAK.finditer(said, 0, at)), default=0)
    hi = next((m.start() for m in _BREAK.finditer(said, at)), len(said))
    return bool(_OF_EACH.search(said, lo, hi)) and not _OF_ONE.search(said, lo, hi)


_CALL_WORD = re.compile(
    r"\b(?:call(?!ed (?:himself|herself))\w*|(?:tele)?phoned|dial\w*|rang|voicemails?|hung|spoke\w*"
    r"|speak\w*|talk\w*|on the phone|by (?:tele)?phone|connected|lasted)\b", re.I)  # fmt: skip
_TEXT_WORD = re.compile(
    r"\b(?:text\w*|(?:i|voice )?messag\w*|wrote|writ\w+|sent|sends?|sending|repl[iy]\w*|respon\w+"
    r"|post\w*|photo\w*|pictures?|images?|links?|told|tell\w*|ask\w*|says?|said|saying|read|chat\w*"
    r"|sms|mms|quot\w+|offer\w*|agree\w*|suggest\w*)\b|\x00", re.I)  # fmt: skip
_JOINT = re.compile(
    r"(?:[,;:]|(?<!\b[ap]\.m)\.)\s|\b(?:and|but|then|while|when|after|before|followed)\b", re.I
)


def of_calls_alone(said: str) -> str:
    """The clauses of a part that tell of a call, every other one blanked. One with no word for a
    call or a message ("and they argued") goes with the one before it, or, when it opens the part,
    with the next."""
    cuts = [0, *(m.start() for m in _JOINT.finditer(said)), len(said)]
    pieces = [(a, b) for a, b in zip(cuts, cuts[1:], strict=False) if a < b]
    kinds: list[bool | None] = []
    for a, b in pieces:
        text, call = _TEXT_WORD.search(said, a, b), _CALL_WORD.search(said, a, b)
        kinds.append(False if text else True if call else None)
    last = next((k for k in kinds if k is not None), False)
    out = ""
    for (a, b), k in zip(pieces, kinds, strict=True):
        last = last if k is None else k
        out += said[a:b] if last else " " * (b - a)
    return _KIND.sub(lambda m: " " * len(m[0]), out)  # the app's note beside it may say the kind


def without_untaken(said: str) -> str:
    """The words without those that say a call was not taken, each other one in its place: "no one
    answered" rests on the record's own mark, and on no search that finds nothing."""
    return _UNTAKEN.sub(lambda m: " " * len(m[0]), said)


_NO_LOG_HOLDS = re.compile(
    r"\b(?:declin(?:ed|ing)|reject(?:ed|ing)|ignored|hung up|hang(?:ing)? up|argued|discussed"
    r"|whispered|shouted|yelled|laughed|cried)\b",
    re.I,
)


class CallWords:
    """The words of a part that rests on call records alone, against those records."""

    def __init__(self, counter: Counter) -> None:
        self.counter = counter
        self.search = counter.search

    def not_held(self, said: str, rows: Sequence[Any]) -> str:
        """The first word that tells what no call record holds, or "". `said` is the part with its
        quotes, days and times blanked. A word that stands in a cited record's own line, such as
        the name a number is saved under, is held."""
        lines = [self.search.line(r.id).split(" | ", 2)[-1] for r in rows]
        return self._unread(said, lines, frozenset())

    @staticmethod
    def no_log_holds(said: str) -> str:
        """A word for what somebody did on the call and no log records, or ""."""
        m = _NO_LOG_HOLDS.search(said)
        return m[0] if m else ""

    def unread(self, said: str, rows: Sequence[Any]) -> str:
        """The same for a part on messages: the first word that tells more than who wrote to whom,
        when, how and by which app. What a message says is held by no word of this list."""
        lines = [self.search.line(r.id).split(" | text: ")[0].split(" | ", 2)[-1] for r in rows]
        return self._unread(said, lines, _WRITING)

    def _unread(self, said: str, lines: Sequence[str], more: frozenset[str]) -> str:
        held: set[str] = set()
        for name in (*lines, *self.search.apps):
            held |= {w.casefold() for w in re.findall(r"[^\W\d_]+", name)}
        plain = self.search.without_names(said).replace("’", "'")
        plain = _IN_SUM.sub(lambda m: " " * len(m[0]), plain)
        for m in _ONE_WORD.finditer(plain):
            w = m[0].casefold().removesuffix("'s")
            if w.removesuffix("d") in held:  # "FaceTimed"
                continue
            if w in _WORDS or w in more or w in _DAYS or w in held or _COUNTING.fullmatch(w):
                continue
            before, after = plain[: m.start()].rstrip(), plain[m.end() :]
            if _WHOSE_LINE.search(m[0]) and _LINE.match(after):
                continue
            if m[0][0].isupper() and (_CITY_TIME.match(after) or _HOUR_THERE.search(before)):
                continue
            starts = (not before or before[-1] in ".!?") and not m[0].isupper()
            # a name nobody in the case has: who it is, is asked elsewhere, but no log holds a place
            if m[0][0].isupper() and not starts and not _PLACE.search(before):
                continue
            # "after the KEDZIE YARD theft": an event the claim names, not a word on the call
            if re.search(r"[A-Z]{2,}\W+$", plain[: m.start()]) and _AFTER.search(before):
                continue
            return m[0]
        return ""

    def plain(self, said: str) -> bool:
        """Whether a log is told in no other words than these, every name in them one the case
        has: a count in such words is of all the records that fit them."""
        said = self.search.without_names(said)
        if "@" in said or self._unread(said, [], _TEXTING):
            return False
        for m in _ONE_WORD.finditer(said):
            w, before = m[0].casefold().removesuffix("'s"), said[: m.start()].rstrip()
            if m[0][0].isupper() and w not in _WORDS | _TEXTING | _DAYS:
                app = any(w in a.casefold() for a in self.search.apps)
                if not (app or _COUNTING.fullmatch(w) or not before or before[-1] in ".!?"):
                    return False
        return True

    def _connected(self, r: Any) -> bool:
        long = r.direction != "missed" and bool(r.duration_s) and r.duration_s > 0
        # where a length may be ringing, an incoming call that nobody took is marked missed
        ringing = r.direction != "incoming" and self.search.missed_with_length(r.device_id, r.app)
        return long and not self._voicemail(r) and not ringing

    def _taken(self, r: Any) -> bool:
        return r.direction == "incoming" and self._connected(r)

    def _voicemail(self, r: Any) -> bool:
        return self.search.kind_of(r) == "voicemail"

    def _earlier(self, r: Any, others: Sequence[Any], back: bool) -> bool:
        """Whether another cited record between the same two sides came before this one, and the
        other way when this one is said to return it."""
        s, g = self._ends(r)
        for o in others:
            if o.id == r.id or not o.ts or not r.ts or o.ts >= r.ts:
                continue
            a, b = self._ends(o)
            if a & g and b & s or not back and a & s and b & g:
                return True
        return False

    def _one_more(self, rows: Sequence[Any], beside: Sequence[Any]) -> bool:
        """Whether the answer cites an earlier call on the same phone beside one of these: "another
        missed call was logged" names nobody that both are with."""
        return any(
            not o.group and o.device_id == r.device_id and o.ts and r.ts and o.ts < r.ts
            for r in rows
            for o in beside
        )

    def _ends(self, r: Any) -> tuple[set[str], set[str]]:
        sent, got, own, _ = self.counter.sides(r)
        return (sent or own, got) if r.direction == "outgoing" else (sent, got or own)

    def unlike(self, said: str, near: Near, beside: Sequence[Any], cited: Sequence[Any]) -> str:
        """Why the words on how a call went are not shown by the calls a part cites, or "". `near`
        gives the calls that the words at a place speak of, `beside` every record the answer
        cites, `cited` those of the part: what is said of each of them must be so of each."""

        def so(at: int, fits: Callable[[Any], bool]) -> bool:
            if len(cited) > 1 and of_each(said, at):
                return all(map(fits, cited))
            return any(map(fits, near(at)))

        for m in _WENT.finditer(said):
            if _CAME.match(m[0]) and any(map(self._voicemail, near(m.start()))):
                continue  # a voicemail came in: it stands on the phone it was left on
            if all(r.direction == "unknown" and not all(r.sides) for r in near(m.start())):
                return f"{m[0]!r}: the call it cites does not say which way it went"
        rest = said
        for m in _UNTAKEN.finditer(said):
            rest = rest[: m.start()] + " " * len(m[0]) + rest[m.end() :]
            if not so(m.start(), lambda r: r.direction == "missed"):
                return (
                    f"{m[0]!r}: no call it cites is marked as missed, or not each of them,"
                    " and a length of zero or none does not say that nobody took it"
                )
        for m in _TAKEN.finditer(rest):
            if _NEITHER.search(rest[: m.start()]):  # "neither of the two was picked up"
                if any(self._connected(r) for r in near(m.start())):
                    return f"{m[0]!r}: a call it cites has a length that says it was taken"
                continue
            if not so(  # or the other phone's own entry of that call, which the answer cites
                m.start(),
                lambda r: any(
                    self._taken(o) and (o is r or self.search.same_event(o, r))
                    for o in (r, *beside)
                ),
            ):
                return (
                    f"{m[0]!r}: only an incoming call with a length, not marked missed and no"
                    " voicemail, was taken; an outgoing one does not say who or what took it"
                )
        for m in _CONNECTED.finditer(rest):
            if _TRYING.search(rest[: m.start()]):
                continue
            if _WITHOUT.search(rest[: m.start()]) or _NEITHER.search(rest[: m.start()]):
                if any(self._connected(r) for r in near(m.start())):
                    return f"{m[0]!r}: a call it cites has a length that says it did connect"
                continue
            if not so(m.start(), self._connected):
                return f"{m[0]!r}: no call it cites has a length that says so, or not each"
        for m in _LEFT.finditer(said):
            if not so(m.start(), self._voicemail):
                return f"{m[0]!r}: no call it cites is said to be a voicemail, or not each"
        for m in _KIND.finditer(said):
            kind = "video" if m[1] else "voice"
            if not so(m.start(), lambda r, kind=kind: self.search.kind_of(r) == kind):  # type: ignore[misc]
                return f"no call it cites is said to be a {kind} one, or not each"
        for m in _AGAIN.finditer(said):
            if not any(
                self._earlier(r, beside, bool(m["back"])) for r in (*near(m.start()), *cited)
            ):
                clause = _CLAUSE_OF.split(said[: m.start()])[-1] + " " + m[0]
                clause += _CLAUSE_OF.split(said[m.end() :])[0]
                if _SOMEBODYS.search(clause) or not self._one_more(near(m.start()), beside):
                    why = "speaks of an earlier call between the same two: cite that one too"
                    return f"{m[0]!r} {why}"
        if (m := _IN_A_ROW.search(said)) and (o := self._between(cited)):
            return f"{m[0]!r}: {o.id} stands between the calls it cites"
        for m in _WHO_ENDED.finditer(said):
            if m["who"].casefold() not in _ITSELF:
                return f"{m[0]!r}: a call record does not say who ended the call"
        return ""

    def _between(self, cited: Sequence[Any]) -> Any:
        """A call of the same phone that stands between those cited and is none of them."""
        times, ids = [r.ts for r in cited if r.ts], {r.id for r in cited}
        if len(times) < 2:
            return None
        first, last = min(times), max(times)
        there = self.search.during(False, first.date(), last.date(), {})
        phones = {r.device_id for r in cited}
        return next(
            (
                o
                for o in there
                if o.ts and first < o.ts < last and o.id not in ids and o.device_id in phones
                if not any(self.search.same_event(o, r) for r in cited)
            ),
            None,
        )

    def tells(self, said: str) -> bool:
        """Whether some words tell how a call went or of what kind it was."""
        return any(x.search(said) for x in (_UNTAKEN, _TAKEN, _LEFT, _KIND))

    def open_either_way(self, said: str, near: Near) -> str:
        """The word a part cannot differ on, because the calls it cites say neither that it is so
        nor that it is not: "" when there is none."""
        for m in _WENT.finditer(said):
            if all(r.direction == "unknown" and not all(r.sides) for r in near(m.start())):
                return m[0]
        rest = said
        for m in _UNTAKEN.finditer(said):
            rest = rest[: m.start()] + " " * len(m[0]) + rest[m.end() :]
            rows = near(m.start())
            if not any(r.direction == "missed" or self._taken(r) for r in rows):
                return m[0]
        for m in _TAKEN.finditer(rest):
            rows = near(m.start())
            if not any(r.direction == "missed" or self._taken(r) for r in rows):
                return m[0]
        for m in _KIND.finditer("" if _ORDER.search(said) else said):
            if not any(self.search.kind_of(r) for r in near(m.start())):
                return m[0]
        return ""

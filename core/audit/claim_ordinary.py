"""Ordinary words of a claim that say when, who or how much, and that the other checks read past: a
feast, a season or a weekend, a part of a month, a clock of another country, a month's name where a
person's stands, and a count of all that somebody did whose own phone is not in the case.

Each is either read against the records the part cites or leaves the part open. What somebody is
said to have written is not read here: claim_told.py compares that with the message.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from core.audit import claim_answer as ca
from core.audit import claim_periods, claim_sentences, claim_told
from core.audit.claim_counts import NUMBER

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck, Part

Fits = Callable[[datetime], bool]

_MONTH = (
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
)
_ONES_TO = "one two three four five six seven eight nine ten eleven twelve".split()
_HOURS = "|".join(_ONES_TO)
_MONTH_NAMES = re.sub(r"\W+|^\(\?:", " ", _MONTH).casefold().split()
_NTHS = (
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth"
    " fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth"
).split()
_NTH = (
    r"(?:(?:twenty|thirty)[- ])?(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth"
    r"|eleventh|twelfth|\w+teenth)|twentieth|thirtieth|\d{1,2}(?:st|nd|rd|th)"
)
_YEAR = r"(?:,? (?:of )?(?P<y>(?:19|20)\d\d))?"
_FIXED = {  # the day of the year of a feast that has one
    "christmas eve": (12, 24), "christmas": (12, 25), "new year's eve": (12, 31),
    "new year's": (1, 1), "valentine's": (2, 14), "st. patrick's": (3, 17), "halloween": (10, 31),
    "independence": (7, 4), "fourth of july": (7, 4), "veterans": (11, 11), "juneteenth": (6, 19),
}  # fmt: skip
_NTH_DAY = {  # month, weekday, which one of the month
    "thanksgiving": (11, 3, 4), "memorial": (5, 0, -1), "labor": (9, 0, 1), "mother's": (5, 6, 2),
    "father's": (6, 6, 3), "martin luther king": (1, 0, 3), "mlk": (1, 0, 3),
}  # fmt: skip
_FEAST = re.compile(
    r"\b(?P<how>[a-z]+ (?:the )?)?(?P<f>Christmas Eve|Christmas|New Year['’]?s Eve|New Year['’]?s"
    r"|Valentine['’]?s|St\.? Patrick['’]?s|Halloween|Independence|Fourth of July|Veterans['’]?"
    r"|Easter|Thanksgiving|Hanukkah|Ramadan|Eid|Passover|Memorial|Labor|Good Friday|Black Friday"
    r"|Mother['’]?s|Father['’]?s|Presidents?['’]?|Columbus|Martin Luther King|MLK|Super Bowl"
    rf"|Mardi Gras|Diwali|Boxing|Juneteenth|Groundhog)(?: (?:Day|Sunday|Monday))?\b{_YEAR}",
    re.I,
)
_FEAST_IS_A_DAY = re.compile(r"(?:Memorial|Labor|Independence|Veterans|Presidents?|Columbus|Boxing"
                             r"|Mother|Father|Martin|MLK|Groundhog)\S*", re.I)  # fmt: skip
_WHEN = r"\b(?:on|over|at|during|in|that|this|last) "
_WEEKEND = re.compile(rf"{_WHEN}(?:the |a |an? \w+ )?(?P<w>weekend|weekday|weeknight)s?\b", re.I)
_SEASON = re.compile(
    r"\b(?:in|during|over|of|since|by|early|late|mid)[ -](?:the )?(?:early |late |mid-?)?"
    rf"(?P<s>spring|summer|fall|autumn|winter)\b(?! (?:street|st|ave|avenue|road|rd)\b){_YEAR}",
    re.I,
)
# A weekday written short, a month in small letters, and an hour or a day of the month in words.
_SHORT_DAY = re.compile(
    r"\b(?:(?:on|that|this|last|next|come|a) (?P<d>mon|tues?|weds?|thu(?:rs?)?|fri|sat|sun)\b"
    r"(?! \w+ed\b)|(?-i:(?P<e>Mon|Tues?|Weds?|Thu(?:rs?)?|Fri)\b(?! \w+ed\b)))",
    re.I,
)
# A bare hour in figures, "at 3", "at 03", "at 3p", "at 3 o'clock", and not "at 3 numbers".
_AT_FIGURE = re.compile(
    r"\bat (?:about |around |exactly )?(?P<h>\d{1,2})(?: ?o['’]? ?clock| ?(?P<ap>[ap])\b"
    r"(?!\.? ?m))?"
    r"(?=[.,;](?!\d)|$| (?:on|in|that|and|to|asking|saying)\b)",
    re.I,
)
_SMALL_HOURS = re.compile(r"\bin the (?:wee|small) hours\b", re.I)
_MID_MONTH = re.compile(r"\bmid-?month\b", re.I)
_SMALL = frozenset("on in at the a an by of and to around about after before over during".split())
# Times that no clock settles here: the hour of dusk, of supper, of closing, of pay.
_NO_CLOCK = re.compile(
    r"\b(?:(?:after|before|at|around|by|near|until|past|till|since) (?:the )?(?:dark|dusk|dawn"
    r"|nightfall|daybreak|sunrise|sunset|sundown|sunup|daylight|first light|last light)"
    r"|(?:at|around|over|after|before|during) (?:lunch|dinner|supper|breakfast|tea)"
    r"|(?:at|around|by|near|after|before|past) (?:the )?(?:tea|dinner|lunch|supper|bed|breakfast"
    r"|closing|opening|quitting)[- ]?time|(?:late|early) in the day|pay-?day"
    r"|arvo|(?:on|by|around) the ides|first thing)\b",
    re.I,
)
_IN_MONTH = re.compile(
    rf"\b(?:in|during|IN|DURING) (?P<m>{_MONTH.lower()}|{_MONTH.upper()})\b"
    r"(?! ?\d| (?:and|or|to)\b)"
)
_AT_HOUR = re.compile(
    rf"\bat (?:about |around |exactly )?(?P<h>{_HOURS})(?P<m>[ -](?:fifteen|thirty|forty-five))?"
    r"(?: o['’]?clock)?(?P<ap>,? (?:[ap]\.? ?m\b\.?|in the (?:morning|afternoon|evening)"
    r"|at night))?"
    r"(?=[.,;]|$| (?:on|in|that|and|to|asking|saying)\b)",
    re.I,
)
_ISH = re.compile(rf"\b(?P<h>\d{{1,2}}|{_HOURS})(?::(?P<m>\d\d))?[ -]?ish\b", re.I)
_HALF = re.compile(r"\bin the (?P<h>[ap])\.? ?m\b\.?", re.I)
_ON_NTH = re.compile(
    rf"\bon the (?P<n>{_NTH})(?=[.,;]|$| (?:at|of(?! {_MONTH})|in|around|asking"
    r"|saying|and)\b)",
    re.I,
)
_MONTHS_OF = {"spring": (3, 4, 5, 6), "summer": (6, 7, 8, 9), "fall": (9, 10, 11, 12),
              "autumn": (9, 10, 11, 12), "winter": (12, 1, 2, 3)}  # fmt: skip
_PART_OF = re.compile(
    r"\b(?P<head>\w+ )?(?P<said>(?:the )?(?:first|second|third|fourth|last|final|latter|other"
    r"|opening|closing|middle) (?:(?:full|whole|\d+|two|three|ten) )?"
    r"(?:week|half|third|quarter|part|days?|weekend|stretch)s? of (?:the month of )?"
    rf"{_MONTH}(?:,? (?:19|20)\d\d)?)\b(?! ?\d)",
    re.I,
)
_AN_END = re.compile(
    r"\b(?:between|from|since|until|till|through|to|by|and|after|before|or) ?$", re.I
)
_CLOSE = re.compile(
    r"\b(?:shortly|just|right|soon|immediately|directly) (?P<side>before|after|following|prior to)"
    r" (?=(?:\w+day, )?[A-Z][a-z]{2,8}\.? \d|\d{1,2}/)"
)
# A clock of another country: only the zones that claim_answer.py reads are turned into the phone's.
_OTHER_ZONE = re.compile(
    r"\d ?(?:[apAP]\.?[mM]\.?)?,? ?\(?(?P<z>CES?T|BST|IST|JST|KST|AK[SD]T|HS?T|A[SD]T|N[SD]T|MSK"
    r"|EES?T|WES?T|AE[SD]T|AC[SD]T|AW[SD]T|NZ[SD]T|SGT|HKT|PHT|PKT|SAST|TRT|BRT|WIB|GST|Zulu|Z)"
    r"(?=\)|,|\.|;| on\b| in\b|$)"
)
_TIME_THERE = re.compile(r"\d ?(?:[apAP]\.?[mM]\.?)?,? ?\(?(?:in )?"
                         r"(?P<z>[A-Z][a-z]+(?: [A-Z][a-z]+)?)"
                         r" (?:[Ss]tandard |[Dd]aylight |[Ss]ummer )?[Tt]ime\b")  # fmt: skip
_HERE = re.compile(
    r"(?:US |U\.S\. )?(?:Eastern|Central|Mountain|Pacific)|Greenwich|(?:Coordinated )?Universal",
    re.I,
)
_CITY = {"Alaska": "Anchorage", "Hawaii": "Honolulu", "Arizona": "Phoenix"}
_DATE_NAMES = (
    rf"(?:{_MONTH}|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec|Christmas|Easter|Thanksgiving"
    r"|Halloween|(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day)"
)
_DID = (
    r"(?:text(?:s|ed)|call(?:s|ed)|sent|sends|wrote|writes|messaged|replied|answered|phoned|dialed"
    r"|asked|told|received|got|responded|rang|contacted)"
)
_AS_A_NAME = re.compile(
    rf"(?P<b>\b[\w.]+,? )?(?<![\w-])(?P<n>{_DATE_NAMES}) (?:then |also |had |later )?{_DID}\b"
    r"|\b(?:from|to|with|texted|called|told|messaged|phoned|asked|paid) "
    r"(?P<f>Christmas|Easter|Thanksgiving|Halloween)(?=[.,;]|$| (?:on|at|asking|saying)\b)"
)
_DATES_IT = re.compile(
    r"\b(?:in|on|during|of|since|by|until|before|after|early|late|mid|last|this|that|next|each"
    r"|every|through|to|and|the),? $",
    re.I,
)
_SUFFIX = re.compile(r"\b(?P<n>[A-Z][\w'’-]+),? (?P<x>Jr|Sr|II|III|IV|Junior|Senior)\b(?!['’])")
_ALL_THEY_DID = re.compile(
    rf"\b(?:(?:made|placed|received|got|sent|had|took|answered|missed|initiated)"
    rf" (?:a total of |only |just |exactly |at least |at most |about |approximately |some )?"
    rf"(?:\d+|{NUMBER}) (?:\w+ ){{0,3}}?(?:calls?|texts?|messages?)"
    rf"|(?:called|texted|phoned) (?:only |just |exactly |at least )?(?:once|twice|(?:\d+|{NUMBER})"
    r" times))\b",
    re.I,
)
_IN_THE_FILES = re.compile(  # or the other side is named: a word for it, or what the files show
    r"\b(?:to|from|with|between|among|by) (?!March|April|May|June|July|August|January|February"
    r"|September|October|November|December|\d)(?:[A-Z(+\d]|the|a|an|(?:his|her|their)"
    r"(?! (?:own )?(?:phone|cell|device|line|number|iphone)\b)|him|them|each|one|another|that|this"
    r"|it)\b"
    r"|\b(?:extraction|records?|logs?|files?|report|review|data|exhibit|thread|chat|conversation"
    r"|(?<!['’]s )(?<!\bhis )(?<!\bher )(?<!\btheir )(?:phone(?! calls?\b)|device|iphone)"
    r"|exchanged|exchange|each other)\b",
    re.I,
)
# what a number after "to" or "about" counts when it is no hour: "about three calls"
_NO_HOUR = (
    r"calls?|texts?|messages?|photos?|pictures?|images?|links?|voicemails?|people|persons?|others?"
    r"|seconds?|minutes?|dollars?|times|numbers?|contacts?|accounts?"
)
# Any word that says when, in capitals or not: a record with no usable time shows none of them, so
# every doubt ("may", "second") keeps the part open.
_SAYS_WHEN = re.compile(
    rf"(?<!\w)(?:{_MONTH}|(?:jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)|(?:19|20)\d\d|{_NTH}"
    r"|(?:mon|tues?|wednes|thurs?|fri|satur|sun|to|yester|mid|birth|holi|week|work|new year['’]s )"
    r"days?|(?:mon|tues?|weds?|thu(?:rs?)?|fri|sat|sun)"
    r"|(?:week|month|year|day|night|evening|morning|afternoon|weekend|weeknight|moment"
    r"|spring|summer|autumn|winter|fortnight|decade|centur(?:y|ie)|quarter|semester|season|hour"
    r"|daybreak|nightfall|nighttime|daytime|bedtime|date|eve|anniversary)s?|hrs|dated"
    r"|christmas\w*|xmas|easter|thanksgiving|halloween|hanukkah|chanukah|passover|ramadan|eid"
    r"|diwali|kwanzaa|juneteenth|valentine\w*|new year\w*"
    rf"|(?:\d{{1,2}}(?::\d\d)?|{NUMBER})-?ish"
    r"|noon|midnight|dawn|dusk|sunrise|sunset|sundown|sunup|tonight|tomorrow|before|after(?:wards?)?"
    r"|until|till|since|during|later|latest|earlier|earliest|then|next|when|while|ago|recent(?:ly)?"
    r"|previous(?:ly)?|subsequent(?:ly)?|prior|following|last|early|late|daily|weekly|nightly"
    r"|overnight|again|time|at once|at the same|o['’ ]?clock|lunch\w*|dinner\w*|breakfast"
    r"|supper\w*|soon|shortly|immediately|promptly|already|meanwhile|simultaneously|now|within"
    r"|half past|a\.m|p\.m|(?:\d|(?<=\d )|(?<=[a-z] ))[ap]m"
    r"|(?:at|by|around|about|near|past|toward|towards|from|to)"
    r" (?:about |around |exactly |nearly )?"
    rf"(?:\d{{1,2}}|{NUMBER})(?! (?:\w+ )?(?:{_NO_HOUR}))"
    r"|[0-2]?\d[0-5]\d ?(?:h|hours?)|\d{1,2}(?::\d\d| ?[ap]\.?m)"
    r"|\d{1,4} ?\(?(?:UTC|GMT|BST|CES?T|Z|Zulu|[ECMP][SD]?T)"
    r"|\d{1,4}[/-]\d{1,2}(?:[/-]\d{2,4})?|\d{1,2}\.\d{1,2}\.\d{2,4})(?!\w)"
    r"|\b(?:in|the|this|last|early|late) fall\b",
    re.I,
)


def problems(check: AnswerCheck, claim: str, parts: Sequence[Part]) -> list[str]:
    """Why an answer is refused for such a word, at most once for each part called shown."""
    blanked = _blanked(claim)
    out = []
    for p in parts:
        if p.finding == "open":
            continue
        a, b = check._span(claim, p)
        plain = _when_back(check, claim, blanked, p, a, b)
        if why := _no_time(check, plain, p, a, b):
            out.append(f"part {p.words[:60]!r}: {why}")
        if p.finding != "shown":
            continue
        if why := next(_problems(check, plain, p, a, b), ""):
            out.append(f"part {p.words[:60]!r}: {why}")
    return out


def _blanked(claim: str) -> str:
    """The claim with its quotes and with what somebody is said to have written blanked."""
    plain = ca._blank(claim)
    for a, b in claim_told.regions(plain):
        plain = plain[:a] + re.sub(r"[^\s.;]", "~", plain[a:b]) + plain[b:]
    return plain


def _when_back(check: AnswerCheck, claim: str, blanked: str, p: Part, a: int, b: int) -> str:
    """The blanked claim with each word for a time put back that no cited message has: in "asking
    for 300 on Thu." the day is the claim's own, and not what the message asked for."""
    said = " ".join(r.text or "" for r in check._rows(p)[:200]).casefold()
    said = said.replace("xmas", "xmas christmas")
    whole = ca._blank(claim)
    spans = [m.span() for m in _SAYS_WHEN.finditer(whole, a, b)]
    spans += [(lo, hi) for lo, hi, _ in _named(check, whole, a, b)]
    for lo, hi in spans:
        words = [w for w in re.findall(r"[a-z]+|\d+", whole[lo:hi].casefold()) if w not in _SMALL]
        known = any(re.search(rf"\b{w}\b" if w.isdigit() else rf"\b{w[:3]}", said) for w in words)
        if blanked[lo:hi] != whole[lo:hi] and not known:
            blanked = blanked[:lo] + whole[lo:hi] + blanked[hi:]
    return blanked


def _no_time(check: AnswerCheck, plain: str, p: Part, a: int, b: int) -> str:
    """A part that says when rests on no record that cannot say it: one with no stored time, or
    one whose date no phone can have written (core/usable_time.py). It shows no such part, and it
    does not show that the time was another."""
    cited = [r for c in p.records if (r := check.search.row(c.id))]
    rows = cited or check._rows(p)
    undated = [r.id for r in rows if r.ts is None]
    one_does = cited and p.finding != "differs"
    if not undated or not one_does and len(undated) < len(rows):
        return ""
    when = [m[0] for m in _SAYS_WHEN.finditer(plain, a, b)]
    when += [plain[lo:hi] for lo, hi, _ in _named(check, plain, a, b)]
    if not when:
        return ""
    return (
        f"{undated[0]} holds no usable time, so it says nothing of {when[0]!r}: what the part says"
        " of the day, the hour or the order is open, a part of its own"
    )


def _problems(check: AnswerCheck, plain: str, p: Part, a: int, b: int) -> Iterator[str]:
    ids = [c.id for c in p.records]
    if not ids:
        ids = [r.id for r in check._rows(p)]
    at = [x for i in ids if (x := [t for t, _ in check._moments([i], None, plain)])]
    for lo, hi, fits in _named(check, plain, a, b):
        said = " ".join(plain[lo:hi].split())
        if fits is None:
            yield f"which day {said!r} is, is not read here, so that is open"
        elif not all(any(map(fits, x)) for x in at):
            yield f"no record it rests on is of {said!r}, or not every one of them is"
    for rx in (_OTHER_ZONE, _TIME_THERE):
        for m in rx.finditer(plain, a, b):
            own = {str(n).split("/")[-1].replace("_", " ") for x in at for t in x
                   for n in (t.tzinfo, t.tzname())}  # fmt: skip
            if not _HERE.match(m["z"]) and _CITY.get(m["z"], m["z"]) not in own | {"The"}:
                yield f"the clock of {m['z']!r} is not read here, so the time is open"
    yield from _names(check, plain, p, a, b)
    if why := _one_sided(check, plain, p, a, b):
        yield why


def _named(
    check: AnswerCheck, plain: str, a: int, b: int
) -> Iterator[tuple[int, int, Fits | None]]:
    """Each time that the words from a to b name, and what it asks of a record's local time, or
    None where code does not read it."""
    for m in _FEAST.finditer(plain, a, b):
        name, how = m["f"].casefold().replace("’", "'"), (m["how"] or "").casefold().split(" ")[0]
        a_day = bool(re.search(r" (?:day|eve)\b", m[0], re.I))
        if _FEAST_IS_A_DAY.match(m["f"]) and not a_day:
            continue  # "Labor", "Columbus, Ohio"
        if how not in ("on", "at", "around", "about", "near", "by", "before", "after", "over",
                       "during", "since", "until") and not a_day:  # fmt: skip
            continue  # "a Christmas party"
        day = _FIXED.get(name.replace("st p", "st. p").replace("veterans'", "veterans"))
        if (day is None and name not in _NTH_DAY) or how in (
            "by",
            "before",
            "after",
            "since",
            "until",
            "over",
            "during",
        ):
            yield *m.span(), None
            continue
        near = 7 if how in ("around", "about", "near") else 0
        on = day or _NTH_DAY[name]
        yield *m.span(), _of_the_year(on, int(m["y"] or 0), near)
    for m in _WEEKEND.finditer(plain, a, b):
        off = m["w"].casefold() == "weekend"
        yield *m.span(), (_on_a_weekend if off else lambda t: t.weekday() < 5)
    for m in _SHORT_DAY.finditer(plain, a, b):
        yield (
            *m.span(),
            _on_weekday("mo tu we th fr sa su".split().index((m["d"] or m["e"])[:2].casefold())),
        )
    for m in _IN_MONTH.finditer(plain, a, b):
        yield *m.span(), _in_season((_MONTH_NAMES.index(m["m"].casefold()) + 1,), 0)
    for m in _AT_HOUR.finditer(plain, a, b):
        past = {"": 0, "fi": 15, "th": 30, "fo": 45}[(m["m"] or "")[1:3].casefold()]
        half = (m["ap"] or "").casefold().strip(" ,")
        late = None if not half else not (half[0] == "a" and half != "at night" or "morn" in half)
        yield *m.span(), _at_hour(_ONES_TO.index(m["h"].casefold()) + 1, past, late)
    for m in _AT_FIGURE.finditer(plain, a, b):
        h, half = int(m["h"]), (m["ap"] or "").casefold()
        late = half == "p" if half else True if h > 12 else False if m["h"][0] == "0" else None
        yield *m.span(), _at_hour(h % 12, 0, late) if h < 25 else None
    for m in _SMALL_HOURS.finditer(plain, a, b):
        yield *m.span(), lambda t: t.hour < 6
    for m in _MID_MONTH.finditer(plain, a, b):
        yield *m.span(), lambda t: 10 <= t.day <= 20
    for m in _NO_CLOCK.finditer(plain, a, b):
        yield *m.span(), None
    for m in _ISH.finditer(plain, a, b):
        h = int(m["h"]) if m["h"].isdigit() else _ONES_TO.index(m["h"].casefold()) + 1
        yield *m.span(), _at_hour(h % 12, int(m["m"] or 0), h > 12 or None) if h < 25 else None
    for m in _HALF.finditer(plain, a, b):
        yield *m.span(), _in_half(m["h"].casefold() == "p")
    for m in _ON_NTH.finditer(plain, a, b):
        yield *m.span(), _on_day(_day_of(m["n"].casefold()))
    for m in _SEASON.finditer(plain, a, b):
        yield *m.span(), _in_season(_MONTHS_OF[m["s"].casefold()], int(m["y"] or 0))
    for m in _PART_OF.finditer(plain, a, b):
        if _AN_END.search(m["head"] or ""):
            continue
        spans = claim_periods.months("in " + m["said"])
        yield *m.span(), _in_spans(spans) if spans else None
    days = list(ca._DAY.finditer(plain))
    for m in _CLOSE.finditer(plain, a, b):
        d = next((d for d in days if d.start() >= m.end() - 1), None)
        date = d and ca._date(d, ca._year_near(days, d))
        if d is None or not date or d.start() - m.end() > 12:
            continue
        yield m.start(), d.end(), _close_to(date, m["side"] in ("before", "prior to"))


def _is_it(day: tuple[int, ...], x: datetime) -> bool:
    if len(day) == 2:
        return (x.month, x.day) == day
    month, weekday, nth = day
    last = (x + timedelta(days=7)).month != month
    return (x.month, x.weekday()) == (month, weekday) and (
        last if nth < 0 else (x.day - 1) // 7 + 1 == nth
    )


def _of_the_year(day: tuple[int, ...], year: int, near: int) -> Fits:
    def fits(t: datetime) -> bool:
        return any(
            _is_it(day, x) and year in (0, x.year)
            for k in range(-near, near + 1)
            for x in [t + timedelta(days=k)]
        )

    return fits


def _on_a_weekend(t: datetime) -> bool:
    return t.weekday() > 4 or t.weekday() == 4 and t.hour >= 17


def _on_weekday(day: int) -> Fits:
    return lambda t: t.weekday() == day


def _on_day(day: int) -> Fits:
    return lambda t: t.day == day


def _day_of(nth: str) -> int:
    """ "fifth", "5th" and "twenty-first" as the day of a month."""
    if nth[0].isdigit():
        return int(nth[:-2])
    tens = 20 if nth.startswith("twenty") else 30 if nth.startswith("thirt") else 0
    if nth in ("thirtieth", "thirteenth"):
        return 30 if nth == "thirtieth" else 13
    return tens + _NTHS.index(re.split(r"[- ]", nth)[-1]) + 1


def _at_hour(hour: int, past: int, late: bool | None) -> Fits:
    """Within a quarter of an hour of a time of day said in words, on either half of the day when
    the claim does not say which."""

    def fits(t: datetime) -> bool:
        off = (t.hour % 12 * 60 + t.minute - hour % 12 * 60 - past + 30) % 720 - 30
        return -15 <= off <= 15 and late in (None, t.hour >= 12)

    return fits


def _in_half(late: bool) -> Fits:
    return lambda t: (t.hour >= 12) is late


def _in_season(months: tuple[int, ...], year: int) -> Fits:
    late = 12 in months and 1 in months  # "the winter of 2025" may run into 2026

    def fits(t: datetime) -> bool:
        return t.month in months and year in (0, t.year, t.year - (late and t.month < 12))

    return fits


def _in_spans(spans: Sequence[claim_periods.Span]) -> Fits:
    def fits(t: datetime) -> bool:
        return any(
            x <= (t.date().replace(year=x.year) if x.year == claim_periods.NO_YEAR else t.date())
            <= y for x, y in spans
        )  # fmt: skip

    return fits


def _close_to(date: tuple[int, int, int], before: bool) -> Fits:
    def fits(t: datetime) -> bool:
        there = datetime(date[0] or t.year, date[1], date[2]).date()
        gap = (there - t.date()).days if before else (t.date() - there).days
        return 0 <= gap <= 4

    return fits


def _names(check: AnswerCheck, plain: str, p: Part, a: int, b: int) -> Iterator[str]:
    """A month, a feast or a weekday where a person's name stands, and a "Jr." that no
    name on a side of the records has."""
    held: set[str] = set()
    for r in check._rows(p):
        sent, got, own, _ = check.counter.sides(r)
        for name in (*sent, *got, *own):
            held |= set(re.findall(r"[^\W_]+", name.casefold()))
    for m in _AS_A_NAME.finditer(plain, a, b):
        name = m["n"] or m["f"]
        if m["n"] and (m["b"] and _DATES_IT.search(m["b"]) or plain[m.start("n") :][:1].islower()):
            continue
        if name.casefold() not in held:
            yield f"no side of a record it cites is called {name!r}"
    known = {w for n in check.search.known for w in re.findall(r"[^\W_]+", n.casefold())}
    for m in _SUFFIX.finditer(plain, a, b):
        name, more = m["n"].casefold(), m["x"].casefold()
        if name in held | known and more not in held:
            yield f"whether {m[0]!r} is the one on a side of the records is open"


def _one_sided(check: AnswerCheck, plain: str, p: Part, a: int, b: int) -> str:
    """ "ADEYEMI made two calls": a phone in the case shows only those with its own user, so what
    somebody did in all, whose own phone is not here, is open."""
    for m in _ALL_THEY_DID.finditer(plain, a, b):
        ends = [x.end() for x in claim_sentences._END.finditer(plain)]
        lo = max((x for x in ends if x <= m.start()), default=0)
        hi = min((x for x in ends if x >= m.end()), default=len(plain))
        sentence = plain[lo:hi]
        named = {n for *_, n in check.search.named_in(sentence)}
        rows: list[Any] = check._rows(p)
        if not named or not rows or _IN_THE_FILES.search(sentence):
            continue
        own = set().union(*(check.counter.sides(r)[2] for r in rows))
        far = set().union(*(set().union(*check.counter.sides(r)[:2]) - own for r in rows))
        if named & far and not named & own:
            return (
                f"{m[0]!r}: these files hold only the ones with their own phones, not all that this"
                " person did, so that is open"
            )
    return ""

"""One rule for a figure: it is its number, its scale, its unit or currency and its whole written
form. A figure that a claim says a message holds must stand in a message a part cites as all of
that. "3 days" is "three days" and "72 hours", never "30 days"; "$1.2 million" never "$1.2 billion";
"300 euros" never "$300"; "room 214" never "room 241".

`whole` writes the forms of several words or marks ("hundred and fifty", "$1 000", "1 1/2", "two and
a half") as one number, so that no check reads a piece of one as a number of its own.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from core.audit.claim_counts import NUMBER, number, reported
from core.restore import match

SCALE = {
    "hundred": 100, "hunned": 100, "hunnid": 100, "thousand": 1000, "grand": 1000, "k": 1000,
    "million": 10**6, "mil": 10**6, "billion": 10**9, "trillion": 10**12, "dozen": 12,
}  # fmt: skip

# ---------------------------------------------------------------- units

# Each unit's family and how many of the family's smallest it is. Nothing is turned from one
# system into another: ounces are never grams, a month is no number of days.
_UNITS: dict[str, tuple[tuple[str, float], ...]] = {
    r"\$|us\$|(?:us |u\.s\. )?dollars?|bucks?|usd|доллар[а-я]*|бакс[а-я]*": (("dollars", 1),),
    r"ca?\$|cad|canadian dollars?": (("canadian dollars", 1),),
    r"au?\$|aud|australian dollars?": (("australian dollars", 1),),
    r"cents?": (("dollars", 0.01),),
    r"€|euros?|eur|евро": (("euros", 1),),
    r"£|quid|gbp": (("pounds sterling", 1),),
    r"¥|yen|jpy": (("yen", 1),),
    r"yuan|rmb|cny": (("yuan", 1),),
    r"₱|pesos?|mxn": (("pesos", 1),),
    r"₹|rupees?|inr": (("rupees", 1),),
    r"₽|rubles?|roubles?|рубл[а-я]*|руб\b": (("rubles", 1),),
    r"₪|shekels?": (("shekels", 1),),
    r"₺|liras?": (("lira", 1),),
    r"francs?|chf": (("francs", 1),),
    r"baht": (("baht", 1),),
    r"dirhams?|aed": (("dirhams", 1),),
    r"krone[rn]?|kronor|krona": (("kroner", 1),),
    r"won|krw": (("won", 1),),
    r"zlot(?:y|ys|ych)|pln": (("zloty", 1),),
    r"rands?|zar": (("rand", 1),),
    r"reais|brl": (("reais", 1),),
    r"btc|bitcoins?": (("bitcoin", 1),),
    r"eth|ether(?:eum)?": (("ether", 1),),
    r"usdt|tether": (("tether", 1),),
    r"pounds?": (("pounds sterling", 1), ("ounces", 16)),
    r"грамм[а-я]*|гр\b": (("grams", 1),),
    r"кг\b|кило(?:грамм)?[а-я]*": (("grams", 1000),),
    r"минут[а-я]*": (("time", 60),),
    r"час(?:а|ов)?\b": (("time", 3600),),
    r"день|дня|дней": (("time", 86400),),
    r"недел[а-я]*": (("time", 604800),),
    r"lbs?": (("ounces", 16),),
    r"ounces?|oz|ozs": (("ounces", 1),),
    r"milligrams?|mgs?": (("grams", 0.001),),
    r"grams?|gs?": (("grams", 1),),
    r"kilograms?|kilos?|kgs?": (("grams", 1000),),
    r"seconds?|secs?": (("time", 1),),
    r"minutes?|mins?": (("time", 60),),
    r"hours?|hrs?": (("time", 3600),),
    r"days?|nights?": (("time", 86400),),
    r"weeks?|wks?": (("time", 604800),),
    r"months?|mos?": (("months", 1),),
    r"years?|yrs?": (("months", 12),),
    r"inch(?:es)?": (("inches", 1),),
    r"feet|foot|ft": (("inches", 12),),
    r"yards?|yds?": (("inches", 36),),
    r"miles?|mi": (("inches", 63360),),
    r"millimet(?:er|re)s?|mm": (("metres", 0.001),),
    r"centimet(?:er|re)s?|cm": (("metres", 0.01),),
    r"met(?:er|re)s?": (("metres", 1),),
    r"kilomet(?:er|re)s?|kms?": (("metres", 1000),),
    r"millilit(?:er|re)s?|mls?": (("litres", 0.001),),
    r"lit(?:er|re)s?": (("litres", 1),),
    r"pints?": (("pints", 1),),
    r"quarts?": (("pints", 2),),
    r"gallons?|gals?": (("pints", 8),),
    r"%|per ?cent": (("percent", 1),),
}
# what a unit measures: another unit of the same is another figure, "a kilo" and "a pound"
_MONEY = "money"
_MEASURES = {
    "ounces": "weight", "grams": "weight", "inches": "length", "metres": "length",
    "time": "time", "months": "time", "litres": "volume", "pints": "volume", "percent": "share",
}  # fmt: skip
_SIGN = "$€£¥₱₹₽₪₺"
# "EUR 300", "US$ 40", "C$300"
_BEFORE = (
    rf"(?:(?<![A-Za-z])(?:us|ca?|au?)\$|[{_SIGN}]|\b(?:usd|eur|gbp|cad|aud|jpy|cny|mxn|inr|chf)\b)"
)
_WORDS = "|".join(
    re.sub(rf"(?:[a-z?]+\\\$|\\\$|[{_SIGN}])\|", "", x) for x in _UNITS if x[0] != "%"
)
_UNIT = rf"(?:{'|'.join(_UNITS)})(?![a-z])"
_IS = [(re.compile(rf"(?:{k})", re.I), v) for k, v in _UNITS.items()]
_ONE = "(?:a|an|one)"
_PART = rf"(?:(?:{_WORDS})|{'|'.join(SCALE)})(?![a-z])"

_SPACED = re.compile(  # "$1 000", "1 000 euros"
    rf"(?:(?<=[{_SIGN}])|(?<=[{_SIGN}] )|(?<![\d.,:/{_SIGN}-]))\d{{1,3}}(?: \d{{3}})+(?!\d|[%:/-]|"
    rf"[.,]\d)(?P<after>(?= ?{_UNIT})|)", re.I
)  # fmt: skip
_SHORT = re.compile(r"(?P<n>[$€£¥₱₹₽₪₺] ?\d[\d,]*(?:\.\d+)?) ?(?P<s>mm|m|bn|b|tn)\b", re.I)
_SHORT_IS = {"m": "million", "mm": "million", "b": "billion", "bn": "billion", "tn": "trillion"}
_FRACTION = re.compile(
    r"(?<![\w.,/$-])(?:(?P<n>\d+)[ -])?(?P<a>\d)/(?P<b>[2-9]|1[06])(?![\d/])"
    rf"(?=(?:ths?)?(?: of)?(?: {_ONE})?[ -]?{_UNIT})", re.I
)  # fmt: skip
# "hundred and fifty": "one" is meant, unless a number says how many hundreds
_BARE_HUNDRED = re.compile(
    rf"(?<![\w{_SIGN}.,-])(?P<many>(?:{NUMBER}|an?|\d[\d,.]*)[ -])?"
    rf"(?P<s>hundred|hunned|hunnid|thousand) "
    rf"(?:and )?(?=(?:{NUMBER})\b)", re.I
)  # fmt: skip
_AND_A_HALF = re.compile(
    rf"(?<![\w.,/-])(?P<n>\d[\d,]*|{NUMBER}|{_ONE})(?: (?P<u>{_WORDS}))? and (?:a|one)[ -]half\b"
    rf"(?: (?P<v>{_WORDS})(?![a-z]))?", re.I
)  # fmt: skip
_A_PART = re.compile(  # "half a pound", "a quarter of an ounce", "three quarters of a mile"
    rf"(?<![\w-])(?:(?P<h>(?:{_ONE} )?half)|(?P<t>three[ -]quarters?)|(?P<q>(?:{_ONE} )?quarter))"
    rf"(?: of)?(?: an?)?[ -](?=(?P<u>{_PART}))", re.I
)  # fmt: skip


# "an hour and 30 minutes", "5 feet 10 inches": one length of two units
_TWO_UNITS = re.compile(
    rf"(?<![\w.,/-])(?P<n>\d+|{NUMBER}|{_ONE})[ -]?(?P<u>hours?|hrs?|feet|foot|ft|pounds?|lbs?)"
    rf"(?:,? and|,)? ?(?P<m>\d+|{NUMBER})[ -]?"
    r"(?P<v>minutes?|mins?|inch(?:es)?|ounces?|oz)(?![a-z])",
    re.I,
)


def _together(m: re.Match[str]) -> str:
    big, small = _units(m["u"])[-1], _units(m["v"])[-1]
    if big[0] != small[0]:
        return m[0]
    many = 1.0 if re.fullmatch(_ONE, m["n"], re.I) else _n(m["n"])
    return f"{_text((many * big[1] + _n(m['m']) * small[1]) / small[1])} {m['v']}"


def _n(word: str) -> float:
    return float(word.replace(",", "")) if re.search(r"\d", word) else float(number(word))


def _text(x: float) -> str:
    return f"{x:.6f}".rstrip("0").rstrip(".")


def _halved(m: re.Match[str]) -> str:
    n = 1.0 if re.fullmatch(_ONE, m["n"], re.I) else _n(m["n"])
    return f"{_text(n + 0.5)} {m['u'] or m['v'] or ''}".strip()


def _parted(m: re.Match[str]) -> str:
    share = 0.5 if m["h"] else 0.75 if m["t"] else 0.25
    # "half a dozen" is read below, as itself
    return "" if m["h"] and m["u"].casefold() == "dozen" else f"{_text(share)} "


def whole(text: str) -> str:
    """A text whose numbers of several words or marks are written as one: "1 1/2 pounds" as "1.5
    pounds", "$1 000" as "$1000", "a hundred and fifty" as "150"."""
    for c in {c for c in text if "\u2044" in unicodedata.normalize("NFKC", c)}:
        text = text.replace(c, " " + unicodedata.normalize("NFKC", c).replace("\u2044", "/"))
    text = unicodedata.normalize("NFKC", text).replace("\u2044", "/")
    text = re.sub(r"(?<![\w.])([A-Z][A-Za-z]{1,2}\.)(?=\d\d)", r"\1 ", text)  # "Rs.300"
    text = _SPACED.sub(
        lambda m: (
            m[0].replace(" ", "")
            if _money(text, m) and not _A_PLACE.search(text[: m.start()])  # "room 4 200 dollars"
            else m[0]
        ),
        text,
    )
    text = _SHORT.sub(lambda m: f"{m['n']} {_SHORT_IS[m['s'].casefold()]}", text)
    text = _FRACTION.sub(lambda m: _text(int(m["n"] or 0) + int(m["a"]) / int(m["b"])), text)
    text = _BARE_HUNDRED.sub(_hundreds, text)
    text = _AND_A_HALF.sub(_halved, text)
    text = _TWO_UNITS.sub(_together, text)
    return _A_PART.sub(lambda m: _parted(m) or m[0], text)


def _money(text: str, m: re.Match[str]) -> bool:
    return text[: m.start()].rstrip(" ")[-1:] in tuple(_SIGN) or bool(
        re.match(rf" ?{_UNIT}", text[m.end() :], re.I)
    )


def _hundreds(m: re.Match[str]) -> str:
    if m["many"] and m["many"].strip().casefold() not in ("a", "an"):
        return m[0]
    return "one hundred and " if m["s"][0] in "hH" else m[0]


# ---------------------------------------------------------------- what a figure is

_FIGURE = re.compile(
    rf"(?:(?P<cur>{_BEFORE}) ?)?(?:(?P<d>\d+(?:,\d{{3}})+(?:\.\d+)?|\d+(?:\.\d+)?|(?<!\d)\.\d+)"
    rf"|(?<![\w-])(?P<w>{NUMBER}|(?P<a>an?)(?= (?:{'|'.join(SCALE)}|{_WORDS})(?![a-z])))(?![a-z]))"
    rf"(?:(?:[ -]?(?P<k>k)|[ -](?P<s>{'|'.join(x for x in SCALE if x != 'k')}))\b)?"
    # the other end of a range has the same unit: "2-3 days", "two or three weeks"
    rf"(?P<to>(?: ?- ?| to | or )(?:\d+(?:\.\d+)?|{NUMBER})(?=[ -]?{_UNIT}))?"
    rf"(?:[ -]?(?P<u>{_UNIT}))?",
    re.I,
)


@dataclass(frozen=True)
class Figure:
    value: float
    units: tuple[tuple[str, float], ...]  # none when the text names no unit
    start: int
    end: int
    said: str

    def of(self, *families: str) -> bool:
        return any(f in families for f, _ in self.units)

    def is_that(self, other: Figure, near: float = 0) -> bool:
        """Whether two figures are one: a unit that only one of them names is no difference."""

        def close(a: float, b: float) -> bool:
            return abs(a - b) <= near * abs(a) + 1e-6 * max(1, abs(a))

        if not self.units or not other.units:
            return close(self.value, other.value)
        return any(
            f == g and close(self.value * a, other.value * b)
            for f, a in self.units
            for g, b in other.units
        )


def _units(word: str | None) -> tuple[tuple[str, float], ...]:
    return next((v for rx, v in _IS if word and rx.fullmatch(word)), ())


def read(text: str) -> list[Figure]:
    """The figures of a text that `whole` has written."""
    out: list[Figure] = []
    at = 0
    while m := _FIGURE.search(text, at):
        at = max(m.end(), m.start() + 1)
        unit = m["u"] or ""
        if m["to"]:
            at, unit = m.end("s") if m["s"] else m.end("d") if m["d"] else m.end("w"), ""
            if m["k"]:
                at = m.end("k")
            unit = (re.match(rf"[ -]?({_UNIT})", text[m.end("to") :], re.I) or ["", ""])[1]
        n = _n(m["d"] or m["w"]) * SCALE.get((m["k"] or m["s"] or "").casefold(), 1)
        if (m["s"] or "").casefold() == "dozen" and re.search(r"\bhalf $", text[: m.start()], re.I):
            n /= 2
        units = _units(m["cur"]) or _units(unit)
        out.append(Figure(n, units, m.start(), m.end(), " ".join(m[0].split())))
    return out


# ---------------------------------------------------------------- against the messages

_PLACES = (
    r"(?:room|unit|apt|apartment|suite|ste|gate|door|bay|locker|building|bldg|floor|table|exit|slot"
    r"|spot|space|aisle|pier|dock|lot|house|route|highway|lane)"
)
_A_PLACE = re.compile(rf"\b{_PLACES}\.? ?(?:number |no\.? ?)?#?$", re.I)
# "room 214", "apt 5B", "gate B-12", "#5B": all of its letters and digits
_PLACE = re.compile(
    rf"(?:\b{_PLACES}\.? ?(?:number |no\.? ?)?#?|(?<![\w#])#(?=[a-z]?-?\d+-?[a-z]\b|[a-z]-?\d))"
    rf"(?P<n>[a-z]{{0,2}}-?\d+(?:-?[a-z])?|{NUMBER})\b(?! ?[:/]\d|[.,]\d)",
    re.I,
)
_TOKEN = re.compile(r"(?<![\w])[a-z]{0,2}[ -]?\d+(?:-?[a-z])?(?!\w)", re.I)
# a plate or a like mark: "ABC 1234", "7XKL204"
_MARK = re.compile(
    r"(?<![\w-])(?!(?:UTC|GMT|USD|EUR|GBP|CAD|AUD|JPY|CNY|MXN|INR|CHF)[ +\d-])"
    r"(?:[A-Z]{2,4}[ -]?\d{2,6}[A-Z]{0,3}|\d{1,3}[A-Z]{2,4}\d{1,5})(?![\w-])"
)
_OF_THEM = re.compile(r" (?:out )?of (?:them|those|these|'?em)\b", re.I)
A_DATE = re.compile(r"(?<![\w/.#$-])(1[0-2]|0?[1-9])/(3[01]|[12]\d|0?[1-9])(?![\d/-])")
# the things a number counts: "20 pills", "20 of the blue pills"
_THINGS = re.compile(
    r"[ -](?:(?:more|of|the|those|these|my|your|ur|his|her|their|full|small|large|big|new|old|extra"
    r"|other)[ -])*(?:(?!(?:this|that|plus|for|on|in|at|to|and|or|but|if|so|as|by|is|u|i|it|you|we"
    r"|he|she|they)\b)[a-z]+[ -])?(?P<w>people|ppl|men|women|children|(?!(?:thanks|plus|this"
    r"|thus|yes|always|guys|its|hers|ours|yours|theirs|perhaps|besides|across|others|things|ones|times|does|needs|gets|is|was|has|lets|comes"
    r"|goes|makes|takes|starts|says|sounds|works|looks|seems|costs|means|wants|gas|cans)\b)"
    r"[a-z]{2,}[a-rtv-z]s)\b",
    re.I,
)
# words that may stand right after a number and are no unit, currency or thing it counts
_SMALL = frozenset(
    "a about after again ah all already also an and any apiece are around as asap at atm away b4"
    " babe bae bail bank bc be because been before bet between bill boss bro bruh brother bruv btw"
    " but by can cant card cash cashapp cause change check cheque could crypto cuz deal deposit"
    " did do does done dont down dude due each ea even evening every exactly extra fam fee fees"
    " fine first flat for free fri friday from front fyi gave get give good got great gross had"
    " haha half has have he her here him his hon how hun i id if ill im in instead into is it its"
    " ive just k keep kk last later left less like lmao loan lol made make man mate max maximum"
    " maybe me min minimum minus mon monday money more morning my nah net next night no nope noon"
    " not now o of off ok okay on once one only or our out over owe owed owes owing paid pay paying"
    " payment pays per plus please pls plz pp price probably rent rest right rn sat saturday say"
    " send sent she sir sis since so soon sounds still straight sun sunday sure take tax taxes than"
    " thank thanks that thats the their them then there these they this tho though those through"
    " thu thursday till tip tips to today tonight tonite tomorrow tmr tmrw tmw too tops total tue"
    " tuesday twice ty tysm u under until up upfront ur us venmo via w was we wed wednesday"
    " were western what whats when where which while who why will wire with within without would y"
    " ya yea yeah yep yes yet yo you your youre yup zelle paypal bring need needs want wants cool"
    " perfect cost costs bucks agreed says said again afternoon midnight transfer now back both"
    " whatever honestly actually literally frfr fr ight aight kinda".split()
)
_NO_NOUN = re.compile(  # "ticket 3304 came to", "another", "the code 610632 arrived"
    r"(?!(?:shill|sterl|str|r)ing)\w+(?:ed|ly|ing)|other|came|comes|went|goes|brought|told|tells|reads?|left|became|began|got"
    r"|gave|made|meant|sent|said|stood|took|wrote|ran|kept|held|separate|different|such"
)
_IN_FULL = {"ppl": "people", "tix": "tickets", "pics": "pictures", "bdrms": "bedrooms",
            "bdrm": "bedroom", "msgs": "messages", "pkgs": "packages", "pkg": "package",
            "btls": "bottles", "bxs": "boxes"}  # fmt: skip
_LETTERS = r"[^\W\d_]"
_BESIDE = re.compile(rf" ?(?P<w>{_LETTERS}+)")
# "HK$300", "KES 300", "Rs 300", "₦300"
_ODD_DOLLAR = re.compile(rf"(?<!{_LETTERS})(?P<w>{_LETTERS}{{1,3}})$")
# "R300", "S/ 300", "Bs 300", "$U300", "zł300": up to three letters right before the number
_ODD_BEFORE = re.compile(r"(?<![\w'’-])(?P<w>\$?[A-Za-zÀ-ž]{1,3}[/$]?)(?P<gap>\.? ?)$")
# and those that say no more than that a number follows, beside the small words
_BEFORE_ONE = frozenset(
    "add all any ask bet big bit box buy buys car cut day few gas get got guy hit job kid lay let"
    " lot low man men new old own put ran red run saw see set sit six ten the top try two use used"
    " via way win won yr hrs min dm re pm am dad mom sis cop dog cat van nr num hey yo oh uh um"
    " wow lil big hot raw wet dry far led met yer da de fwd ps".split()
)


def _odd(f: Figure, text: str) -> str:
    """The word or sign beside a number that is no unit, currency or small word known here, such
    as "naira", "HK$" and "tabs", or ""."""
    before, after = text[: f.start], text[f.end :]
    if f.said.startswith("$") and (m := _ODD_DOLLAR.search(before)):
        return "" if m["w"].casefold() in _SMALL else m["w"].casefold() + "$"
    for c in (before.rstrip(" ")[-1:], after.lstrip(" ")[:1]):
        if c and c not in _SIGN and unicodedata.category(c) == "Sc":
            return c
    if f.units and not f.said[:1] == "$":
        return ""
    if not f.units and (m := _ODD_BEFORE.search(before)):
        word, plain = m["w"].casefold(), len(m["w"]) > 1 or m["w"] in "aAIi" or m["w"].islower()
        if not m["gap"] or "." in m["gap"] and m["w"][0].isupper():  # "R300", "Rs. 300"
            return word
        if text.isupper():
            plain = True
        if not plain or word not in _SMALL | _BEFORE_ONE and not _A_PLACE.search(before):
            return word
    if m := _BESIDE.match(after):
        word = m["w"].casefold()
        if word in ("st", "nd", "rd", "th"):
            return ""
        if f.units:  # "$300 MXN"
            return word if re.fullmatch(r"[A-Z]{3}", m["w"]) and word not in _SMALL else ""
        return "" if word in _SMALL else word
    return ""


_NTH = re.compile(r"(?<![\w-])(?P<n>\d{1,2})(?:st|nd|rd|th)\b", re.I)
_NTHS = (
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth"
    " fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth"
).split()
_THE_NTH = re.compile(  # and no "third party" or "third time"
    rf"\bthe (?P<n>{'|'.join(_NTHS[2:])})(?=[^\w ]|$| (?:at|for|in|by|to|with|from|or|and|if)\b)",
    re.I,
)
_ANY_NTH = re.compile(rf"\b(?P<n>\d{{1,3}}(?:st|nd|rd|th)|{'|'.join(_NTHS)})\b", re.I)
_NTH_PLACE = re.compile(  # "the 3rd floor", "the third blue door"
    rf"\b(?P<n>\d{{1,3}}(?:st|nd|rd|th)|{'|'.join(_NTHS)}) (?:[a-z]+ )?"
    r"(?:room|unit|apartment|suite|gate|door|bay|locker|building|floor|table|exit|slot|spot|space"
    r"|aisle|pier|dock|lot|house|route|lane|row|seat|street|st|avenue|ave|block|level|car|garage"
    r"|window|corner|light|stop)\b",
    re.I,
)
_NTH_THING = re.compile(  # "behind the third dumpster"
    rf"\bthe (?P<n>\d{{1,3}}(?:st|nd|rd|th)|{'|'.join(_NTHS)}) (?:[a-z]+ )?(?P<w>[a-z]{{3,}})\b",
    re.I,
)
_NO_PLACE = frozenset(
    "time party parties person message text call day night week month year part and that"
    " with".split()
)
_WORD = re.compile(r"[\w-]+")
# a VIN, a serial number, a long code: letters and digits together, held whole
_LONG_CODE = re.compile(
    r"(?<![\w@.$#/-])(?=[\w-]*\d)(?=[\w-]*[A-Za-z])(?!\d+(?:st|nd|rd|th)\b|\d+-[A-Za-z]{3,}\b)[A-Za-z\d][A-Za-z\d-]{5,}"
    r"(?![\w@]|[.-]\w)"
)
_SHORT_CODE = re.compile(  # "X-300", "XJ-8", "9X7Y5", "3A"; no "5pm", "20mg", "3rd" or "2k"
    r"(?<![\w@.$#/-])(?!\d+(?:[a-z]{2,}|[g-zKM]|(?:-[a-z]{2,})+)(?![\w-]))(?=[\w-]*\d)(?=[\w-]*[A-Za-z])"
    r"[A-Za-z\d]+(?:-[A-Za-z\d]+)*(?![\w@'’]|[.-]\w)"
)
# the document's own name for a phone or a file, where no message speaks of such a thing
EXHIBIT = re.compile(r"\b(Item|Exhibit|Device|Phone) $")


def own_label(before: str, texts: Sequence[str]) -> bool:
    """Whether what follows is numbered by the document itself: "Item 3", "Exhibit 3A"."""
    m = EXHIBIT.search(before)
    return bool(m) and not any(m[1].casefold() in t.casefold() for t in texts)


_NOUGHT = re.compile(r"(?<![\w.,:/$-])0\d+(?![\w:/-]|[.,]\d)")
_SHARE = re.compile(  # "half" and "a third" of a thing, and no "half past"
    r"\b(?:(?P<half>half)(?! past)|(?:an?|one|two) (?P<other>third|quarter)s?"
    r"|three (?P<three>quarter)s)\b",
    re.I,
)
_ENDS_IN = re.compile(r"\b(?:ending|ends|ended|last)(?: in| with)? $", re.I)
_HEDGE = re.compile(
    r"\b(?:about|around|approximately|approx\.?|roughly|nearly|almost|some|over|under|more than"
    r"|less than|at least|up to|as much as|close to|just)(?: \w+)? $",
    re.I,
)
_ASKED = re.compile(  # "asking about 300 dollars" is of 300, and no round number
    r"\b(?:ask|talk|speak|spoke|writ|wrote|text|messag|inquir|enquir|jok|complain|tell|told|question"
    r"|chat|convers|remind)\w*(?: (?!to\b)[\w'’-]+){0,2} about (?:(?:an?|the) )?(?:\w+ )?$",
    re.I,
)
# "30 days later": counted from something
_LATER = re.compile(
    r"^ ?(?:later|after|before|earlier|apart|prior|afterwards?|beforehand|thereafter"
    # and no "30 days of credit"
    r"|of (?:the|that|this|these|those|its|it|his|her|their|each|one|receiving|sending)\b)",
    re.I,
)


def hedged(before: str, rx: re.Pattern[str] = _HEDGE) -> bool:
    """Whether the words before a number make it a round one: "about 300", "more than 300"."""
    return bool(rx.search(before)) and not _ASKED.search(before)


_WITHIN = re.compile(r"\b(?:with|w/)in $", re.I)


def _of_the_claim(f: Figure, before: str, after: str, mine: Sequence[str], call: bool) -> bool:
    """Whether a length may be the claim's own, of a call or between two records ("within 5
    minutes", "ten days later"), which claim_times.py and claim_events.py check: it is not what
    somebody is said to have written, and no message gives another that it could be a wrong copy
    of."""
    later = bool(_LATER.match(after))
    soon = _WITHIN.search(before) and max(x for _, x in f.units) <= 60
    in_it = reported(_HEDGE.sub(" ", before))  # "wrote that it arrives 30 days later"
    told = not (later or soon or call) and in_it
    if not f.of("time", "months") or told:
        return False
    return not any(
        h.of("time", "months") and (not later or in_it or _LATER.match(t[h.end :]))
        for t in mine
        for h in _held(t)
    )


def _held(text: str) -> list[Figure]:
    """The figures that stand in a message as themselves, and not as a piece of a time, a date, a
    longer number or a telephone number. What one number is, core/restore/match.py says."""
    spans = match.whole_numbers(text)
    out = []
    for f in read(text):
        d = re.search(r"\d[\d,]*(?:\.\d+)?", text[f.start : f.end])
        if d:
            a, b = f.start + d.start(), f.start + d.end()
            x, y = next(((x, y) for x, y in spans if x <= a < y), (a, b))
            if re.search(r"\d[^\d]*$", text[x:a]) and not re.search(r"-$", text[x:a]):
                continue
            if re.match(r"[.,:/'’]\d", text[b:y]):
                continue
        out.append(f)
    return out


def _group(family: str) -> str:
    return _MEASURES.get(family, _MONEY)


def _nth_of(word: str) -> int:
    digits = re.match(r"\d+", word)
    return int(digits[0]) if digits else _NTHS.index(word.casefold()) + 1


def _things(f: Figure, text: str) -> str:
    """What a number with no unit counts in a text, as its first letters: "pill", or ""."""
    m = _THINGS.match(text, f.end) if not f.units else None
    return m["w"].casefold().replace("ppl", "people")[:4] if m else ""


def _squeezed(text: str) -> str:
    return re.sub(r"[^a-z\d]", "", text.casefold())


def _a_share(m: re.Match[str]) -> str:
    return " ".join(re.sub(r"^(?:an|a|one) ", "1 ", m[0].casefold()).split())


def unlike(
    said: str,
    texts: Sequence[str],
    dates: Collection[tuple[int, int]] = (),
    call: bool = False,
    lines: Sequence[str] = (),
    terms: Collection[str] = (),
) -> str:
    """The first amount, length, place or "23rd" of a part that no message it cites holds in full,
    or "". `said` is the part with its own times, days and counts blanked, `dates` the months and
    days that the messages were sent on or tell of, `call` whether it cites a call as well, `lines`
    the records it cites as the page writes them, with the accounts of each side, `terms` the names
    that the document gives people, such as "cs-1"."""
    said = whole(" ".join(said.split()))
    mine = [whole(t) for t in texts]
    held = [f for t in mine for f in _held(t)]
    odd = [(f, _odd(f, t)) for t in mine for f in _held(t)]
    counted = [(f, _things(f, t)) for t in mine for f in _held(t)]
    words = " ".join(mine).casefold()
    words += "".join(f" {_IN_FULL[w]}" for w in re.findall(r"[a-z]+", words) if w in _IN_FULL)
    for f in read(said):
        before, after = said[: f.start], said[f.end :]
        if not f.units:
            if re.match(r"[A-Za-z]+\d", after):  # the "8" of "8caa64"
                continue
            unit = _odd(f, said)  # "300 naira", of "300 dollars" or of a bare "300"
            if re.search(r"\w$", before) and not unit:  # the end of "49b4c1"
                continue
            thing = _things(f, said)
            same = [(h, x) for h, x in counted if h.is_that(f)]
            of_them = _OF_THEM.match(after) and f.said.casefold() != "one"  # "one of them reads"
            if of_them and not re.search(r"\b(?:the|all) $", before) and not same:
                return f.said
            # "20 pills", where the only 20 is of grams or of bags
            if (
                thing
                and same
                and thing not in words
                and all(h.units or x and x not in said.casefold() for h, x in same)
            ):
                return f.said
            named = f.said.casefold() != "one" and not _NO_NOUN.fullmatch(unit)
            held_so = any(h.value == f.value for h in held)
            told = re.search(
                rf"(?<![^\W\d_]){re.escape(unit[:4])}{'' if len(unit) > 3 else r'(?!\w)'}", words
            )
            if unit and named and held_so and not told and all(o != unit for _, o in odd):
                return f"{f.said} {unit}"
            if not same and re.search(r"\d ?(?:-|–|to) ?$", before):  # "$20-300"
                return f.said
            continue
        if f.value == 1 and after.startswith("/"):  # "a BTC/USDT order"
            continue
        near = (0.25 if f.of("time") else 0.1) if hedged(before) else 0
        # "20 grams", where the only 20 is of pills, is no figure of the message's
        unit = _odd(f, said)
        bare = f.of("dollars", "time")  # "send 300" may be dollars, never euros
        same = any(f.is_that(h, near) and o == unit and (h.units or bare) for h, o in odd)
        if same or _of_the_claim(f, before, after, mine, call):
            continue
        if (
            f.value == 1
            and f.of("time", "months")
            and not re.match(r"\W*\d", f.said)
            and not {_group(x) for x, _ in f.units} & {_group(x) for h in held for x, _ in h.units}
        ):
            continue  # "a day", "a pound", where no message gives another figure of such a thing
        return f.said
    numbers = {
        f.value
        for t in mine
        for f in _held(t)
        if not f.units and not _things(f, t) and not re.match(r"-?[a-z]\b", t[f.end :], re.I)
    }
    tokens = {_squeezed(m[0]) for t in mine for m in _TOKEN.finditer(t)}
    for m in _PLACE.finditer(said):
        if re.fullmatch(rf"\d+|{NUMBER}", m["n"], re.I):
            if _n(m["n"]) not in numbers:
                return m[0]
        elif _squeezed(m["n"]) not in tokens:
            return m[0]
    run = [_squeezed(t) for t in mine]
    for m in _MARK.finditer(said):
        if not any(_squeezed(m[0]) in t for t in run):
            return m[0]
    told_dates = {(int(a), int(b)) for t in mine for a, b in A_DATE.findall(t)} | set(dates)
    for m in A_DATE.finditer(said):
        if (int(m[1]), int(m[2])) not in told_dates:
            return m[0]
    nth_there = {_nth_of(m["n"]) for t in mine for m in _ANY_NTH.finditer(t)}
    for m in _NTH_PLACE.finditer(said):
        if _nth_of(m["n"]) not in numbers | nth_there:
            return m[0]
    for m in _NTH_THING.finditer(said):  # of a thing the message tells of, or beside its own "4th"
        told = nth_there and m["w"].casefold() not in _NO_PLACE
        nth = _nth_of(m["n"])  # "the first code" is the claim's own order
        named = nth > 2 and re.search(rf"\b{m['w'][:5].casefold()}", words)
        if (told or named) and nth not in numbers | nth_there:
            return m[0]
    codes = {
        _squeezed(x) for t in (*mine, *lines) for x in (*_WORD.findall(t), *_LONG_CODE.findall(t))
    }
    for t in mine:  # "ABC 1234" is the plate ABC1234
        words = _WORD.findall(t)
        codes |= {_squeezed(x + y) for x, y in zip(words, words[1:], strict=False)}
    zeros = {n for t in mine for n in _NOUGHT.findall(t)}
    runs = {n for t in (*mine, *lines) for n in re.findall(r"\d+", t)}
    for m in re.finditer(r"(?<![\w.,:/$-])\d+(?![\w:/-]|[.,]\d)", said):  # "0042" is no "42"
        if _ENDS_IN.search(said[: m.start()]):
            continue
        if m[0][0] == "0" and len(m[0]) > 1 and not any(n.endswith(m[0]) for n in runs):
            return m[0]
        longer = any(z.lstrip("0") == m[0] for z in zeros) or any(  # nor is "2A" 2
            re.search(rf"(?<![\w.,:/$-]){m[0]}-?(?:[A-JLN-WYZ]|[a-f])(?!\w)", t) for t in mine
        )
        if longer and not any(
            re.search(rf"(?<![\w.,:/]){m[0]}(?!\d|-?[A-Za-z](?!\w))", t) for t in mine
        ):
            return m[0]
    if (one := _SHARE.search(said)) and (
        own := {_a_share(m) for t in mine for m in _SHARE.finditer(t)}
    ):
        if _a_share(one) not in own:
            return one[0]
    for m in _LONG_CODE.finditer(said):
        label = re.search(r"\b(?:ending|ends|last)(?: in| with)? $", said[: m.start()], re.I)
        if m[0].casefold() in terms:
            continue
        if not label and _squeezed(m[0]) not in codes:  # "the account ending in 49b4c1"
            return m[0]
    for m in _SHORT_CODE.finditer(said):
        code = _squeezed(m[0])
        if m[0].casefold() in terms or own_label(said[: m.start()], mine):
            continue
        ends = _ENDS_IN.search(said[: m.start()])
        if not (any(x.endswith(code) for x in codes) if ends else code in codes):
            return m[0]
    nths = [(m[0], int(m["n"])) for m in _NTH.finditer(said)]
    if any(_NTH.search(t) for t in mine):
        nths += [(m[0], _NTHS.index(m["n"].casefold()) + 1) for m in _THE_NTH.finditer(said)]
    if nths:
        told = {int(n) for t in mine for n in re.findall(r"\d{1,2}(?!\d)", t)} | {
            d for _, d in dates
        }
        told |= {
            i + 1 for i, w in enumerate(_NTHS) for t in mine if re.search(rf"\b{w}\b", t, re.I)
        }
        return next((words for words, n in nths if n not in told), "")
    return ""

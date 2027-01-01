"""The time zones a government document writes, read again from its words: beside a clock time, or
once for all its times ("All times in this affidavit are in Eastern Time (ET)").

Part of the citation tracer (doc_times.py uses it); imports nothing from core/ or ui/. Only a few
plain sentences are read. Any other sentence that names a zone away from a clock time, or is about
the document's times, is not read (`gives_a_zone`), and a form
the page reads and this does not comes out as a difference, which fails the run.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

_FIXED = {
    "UTC": "UTC", "GMT": "UTC", "EST": "Etc/GMT+5", "EDT": "Etc/GMT+4", "CST": "Etc/GMT+6",
    "CDT": "Etc/GMT+5", "MST": "Etc/GMT+7", "MDT": "Etc/GMT+6", "PST": "Etc/GMT+8",
    "PDT": "Etc/GMT+7", "AKST": "Etc/GMT+9", "AKDT": "Etc/GMT+8", "HST": "Pacific/Honolulu",
    "COORDINATED UNIVERSAL": "UTC", "GREENWICH MEAN": "UTC",
}  # fmt: skip
_REGIONS = {
    "EASTERN": "America/New_York", "CENTRAL": "America/Chicago", "MOUNTAIN": "America/Denver",
    "PACIFIC": "America/Los_Angeles",
}  # fmt: skip
_CITIES = {
    "NEW YORK": "America/New_York", "CHICAGO": "America/Chicago", "DENVER": "America/Denver",
    "LOS ANGELES": "America/Los_Angeles", "PHOENIX": "America/Phoenix",
    "DETROIT": "America/Detroit", "ANCHORAGE": "America/Anchorage", "HONOLULU": "Pacific/Honolulu",
}  # fmt: skip
_ZONES = {
    **_FIXED,
    **_REGIONS,
    **{f"{x[0]}T": z for x, z in _REGIONS.items()},
    # the clock these words name, in summer and winter alike
    **{f"{x} STANDARD": _FIXED[f"{x[0]}ST"] for x in _REGIONS},
    **{f"{x} DAYLIGHT": _FIXED[f"{x[0]}DT"] for x in _REGIONS},
    **_CITIES,
    **{z.upper(): z for z in _REGIONS.values()},  # "America/New_York"
}
_R = "(?:Eastern|Central|Mountain|Pacific)"
_CITY = "|".join(c.title().replace(" ", r"\s+") for c in _CITIES)
# a zone beside a clock time; a city's only with "time" after it ("9:07 p.m. Chicago time")
ZONE = (
    r"(?:UTC|GMT|AK[SD]T|HST|[ECMP][SD]T|[ECMP]T|(?:Eastern|Central|Mountain|Pacific)"
    rf"(?:\s+(?:Standard|Daylight))?|(?-i:{_CITY})(?=\s+time\b))"
)
# after a clock time and the zone read there, if any: a zone in a form that is not read
ODD = re.compile(
    r"\s*[(\[]?\s*(?:[-+\u2212]\s*\d|(?:UTC|GMT)\s*[-+\u2212]\s*\d|Zulu\b"
    rf"|U\.?S\.?\s+{_R}\b|(?!(?:Local|Phone|Device|The|This|That)\b)[A-Z][a-z]+"
    r"(?:\s+[A-Z][a-z]+)?\s+time\b)"
)
_AREA = "|".join(_REGIONS.values())  # "America/New_York"
# "CST/CDT", "EST or EDT": the clock of one region, in summer and winter
_BOTH = "|".join(rf"{x}ST\s*(?:/|or|and)\s*{x}DT" for x in "ECMP")
_NAME = (
    rf"(?:(?:Coordinated\s+Universal|Greenwich\s+Mean)(?=\s+time\b)|{_AREA}|{_BOTH}|{ZONE})\b"
    r"(?:\s+time\b)?"
)
_TIMES = r"(?:dates?\s*(?:and|/|&)\s*times|times|time\s?stamps)"
_STATED = r"(?:\s+(?:stated|listed|given|referenced|set\s+forth))?"
_HERE = r"(?:\s+(?:in|throughout)\s+this\s+\w+|\s+herein)"
# all of the times, or those of this document
_THEM = (
    rf"(?:all\s+(?:{_TIMES}|(?:of\s+the\s+)?dates){_STATED}{_HERE}?"
    rf"|(?:the\s+)?{_TIMES}{_STATED}{_HERE})"
)
_ALL = re.compile(
    r"[\s(]*(?:unless\s+[^,]+,\s+)?"
    r"(?P<who>(?:I|your\s+affiant)\s+(?:have\s+)?converted\s+)?"
    rf"{_THEM}(?:\s+(?:are|were))?"
    r"(?:\s+(?:given|stated|listed|shown|expressed|converted))?"
    rf"(?:(?<=ted)\s+from\s+{_NAME}(?=\s+to\s)|(?(who)\s+from\s+{_NAME}(?=\s+to\s)|(?!)))?"
    rf"(?:\s+(?:in|to)|\s*:)?\s+(?P<a>{_NAME})(?:\s*\(\s*(?P<b>{_NAME})\s*\))?"
    r"(?:,?\s+unless\s+[^,.]+)?"
    r"(?:,\s+the\s+time\s+the\s+phones?(?:\s+themselves|\s+itself)?\s+(?:kept|used))?[\s.)]*",
    re.I,
)
# What is no plain sentence (the overseer's rule of 2026-12-31): a zone, an offset or a time zone
# named away from a clock time, or a sentence about the document's times, leaves them unread. Only
# a phone set to a zone, a place that lies in one and a name that holds a zone's word do not.
OTHER_WORDS = "the document writes about its times or a time zone in words Mabillon does not read"
TWO = "the document states two time zones for its times"
SET_TO = "the document says a phone was set to another time zone than the one Mabillon reads it in"
APPROXIMATE = "the document says that its times are approximate"
_W = re.compile(r"[+\-\u2212\u00b1]?\d+(?::\d+)*|(?:[A-Za-z]\.\s?){2,3}|[A-Za-z_]+|[^\w\s]")
_CAPS = set(
    """UCT ACDT ACST ADDT ADT AEDT AEST AHDT AHST AKDT AKST AST AWDT AWST BDT BRT BST CDT CEST CET
    CST CHST EDT EEST EET EST GDT GST HDT HKST HKT HST ICT IDT IST JST KDT KST MDT MEST MMT MSD MSK
    MST NDDT NDT NST NZDT NZST PDT PHT PKST PKT PST SAST SST WAST WAT WIB WITA YDT YST TZ""".split()
)
_MAYBE = set("Z UT ET CT MT PT EAT CAT CAST MET SGT WET WEST WIT".split())  # also names, words
_FOUR = set("eastern central mountain pacific".split())
_LANDS = _FOUR | set(
    """european british india indian china japan korea atlantic newfoundland alaska alaskan hawaii
    hawaiian aleutian arizona arabian gulf moscow israel mexico philippine samoa australian
    greenwich""".split()
)
_KINDS = set("standard daylight summer winter".split())
_AREAS = set(
    """Africa America Antarctica Arctic Asia Atlantic Australia Brazil Canada Chile Etc Europe
    Indian Mexico Pacific US""".split()
)
# capitals before "time" that are no place: a sentence's first word, a column, an app, a day
_NO_PLACE = set(
    """my our your his her its their from at in on for to by with of if as since until during while
    after before some one another much many long such clock local phone device the this that real
    over christmas lunch dinner first last same each every any all no what
    when a an and or but so then more most start end sent
    received created modified read delivered call message event date meeting entry record total
    elapsed talk response arrival departure travel network connect server face screen prime show
    spare full part run air game approximate extraction report seizure text activity monday tuesday
    wednesday thursday friday saturday sunday january february march april may june july august
    september october november december""".split()
)
_NUM = set(
    """an one two three four five six seven eight nine ten eleven twelve several some""".split()
)
# words a zone's name can stand before; after any other, "Time" is part of a longer name
_GOES_ON = set(
    """zone unless except and or but so if than then not rather instead as because since which that
    when where while throughout herein here only always also too for in on at by to from with
    between during over until before
    after is was are were will has have applies applied governs the a an this each every any all no
    we it they clock clocks offset offsets""".split()
)
_STOPS = set(
    """zone unless except and or but if than then not rather instead as because since when where
    while throughout herein here only always for in on at by""".split()
)
_LEADS = set(
    """in into as are is was were be on using use used uses mean means meant follow follows assume
    assumes always only all time times stamp stamps zone zones clock clocks show shows keep keeps
    showed display displays displayed ran kept by than not behind local us u.s.
    label suffix labeled labelled stamped marked tagged denote
    denotes say says read reads : = ( [""".split()
)
_ABOUT_TIME = re.compile(
    r"times?|(?:time)?stamps?|dates|hours?|clocks?|(?:time)?zones?|offsets?"
    r"|(?:convert|convers|adjust|chang|translat|shift|normali[sz]|standardi[sz]|switch|refer)\w*|set|configured"
)
_USED = set("the used applied given meant shown assumed kept selected chosen".split())
_THEN = set(
    """applies governs controls time times timestamp timestamps clock clocks zone zones hours
    throughout suffix stamp label""".split()
)
_GIVEN = set(
    """stated listed given referenced referred described shown set reported used mentioned noted
    cited contained provided included expressed appearing presented""".split()
)
_IS = set(
    """is are was were be been has have had should must may can will would do does reflect reflects
    follow follows use uses come comes came correspond corresponds match matches refer refers remain
    remains stay stays keep keeps appear appears mean means represent represents run runs show shows
    depend depends assume assumes derive derives""".split()
)
_KEPT_IN = set(
    """stamp stamps entries references values fields columns data notations readings""".split()
)
_OF = set("in on of for from under within throughout with beside next by".split())
_SEEN = set(
    """displayed recorded printed logged captured extracted recovered saved stored kept seen found
    visible""".split()
)
_ALONE = set("herein here below above throughout alike".split())
_I_GIVE = set(
    """give gave given state stated list listed mention mentioned cite cited use used quote quoted
    note noted report reported""".split()
)
_ONLY_WHEN = set("at during between until by of".split())  # "at all times", "between the times"
_WHICH = set("the these those such my our any other its their all both no every each".split())
_CONVERT = re.compile(
    r"(?:convert|adjust|chang|translat|shift|mov|offset|correct|normali[sz]|standardi[sz])\w*"
)
_GIVE = re.compile(
    r"(?:express|giv|gave|stat|list|report|present|show|display|record|cit)\w*|governs?|controls?"
    r"|(?:apply|applies|applied)"
)
_DOCUMENTS = set(
    """affidavit document report complaint application declaration statement warrant memorandum
    narrative indictment filing motion summary""".split()
)
_JOINS = set("that and but so because since as where note , ; : ( \u2013 \u2014".split())
# "The dates and times of the calls are listed below.": where they stand, no more
_LISTED = re.compile(
    r" ?the (?:[\w'\u2019/-]+ ){0,2}?times"
    r"(?: of the(?: (?!(?:is|are|was|were)\b)[\w'\u2019/-]+){1,4})?"
    r" (?:are|were) (?:(?:listed|shown|set (?:out|forth)|given|summarized|described) )?"
    r"(?:below|above"
    r"|here|herein|in (?:the )?(?:table|chart|list|paragraphs?|exhibit|attachment|appendix)"
    r"(?: (?:below|above|[A-Z\d]{1,3}(?: (?:to|through|and) \d{1,3})?))?)[ .]*",
    re.I,
)
_DEVICE = r"(?:(?:(?:cell(?:ular)?|mobile|smart|tele) ?)?phone|device|handset|tablet)"
_NOT_WHOSE = set(
    """my our your examiner examiners analyst analysts agent agents affiant affiants officer
    officers detective detectives forensic forensics extraction review lab laboratory software
    report each every all any no""".split()
)
_PHONE_SET = re.compile(
    rf"[ (\[]*(?P<whose>(?:[\w'\u2019-]+ ){{0,3}}?){_DEVICE}(?:['\u2019]s)?"
    r"(?: (?:internal )?(?:clock|time"
    r"(?: zone)?|zone|region|location)(?: setting)?)? (?:is|was|were|had been) "
    r"(?:set (?:to|in|on) |kept (?:in|on) |in )?"
    r"(?:the )?@(?: time)?(?: zone)?[ .;)\]]*",
    re.I,
)
_CITY_SET = re.compile(
    rf"[ (\[]*(?P<whose>(?:[\w'\u2019-]+ ){{0,3}}?){_DEVICE}(?:(?P<of>['\u2019]s (?:internal )?"
    r"(?:clock|time(?: zone)?|zone|region|location(?= setting))(?: setting)?))?"
    r" (?:is|was|were|had been)(?P<set> set (?:to|on))?"
    rf" (?P<city>(?-i:{_CITY}))[ .;)\]]*",
    re.I,
)
# What a phone, or its clock, was set to, whatever the word: only what is plainly no zone passes.
_THINGS = set(
    """phone phones cellphone cellphones smartphone smartphones telephone telephones iphone iphones
    cell cells mobile mobiles device devices handset handsets tablet tablets ipad ipads galaxy
    samsung pixel motorola moto lg oneplus nokia android laptop laptops computer computers burner
    burners unit units""".split()
)
_ON_IT = set(
    """call calls conversation conversations number numbers record records bill bills company
    companies carrier carriers log logs message messages contact contacts extraction extractions
    report reports plan plans account accounts home homes interview interviews seizure seizures
    search searches examination examinations sale sales purchase purchases""".split()
)
_KIND_OF = set("own internal system local displayed default home current actual".split())
_SHOWS = set(
    """is was were be been read reads show shows showed shown ran runs run keeps kept set matched
    matches reflected reflects corresponded corresponds followed follows used uses stayed remained
    said says gave gives indicated indicates displayed displays appeared became""".split()
)
_PUT = set(
    """set setting configure configured programmed synchronized synchronised synced default defaults
    defaulted defaulting""".split()
)
_MOVED = set(
    """change changed changing switch switched adjust adjusted reset
    update updated locked""".split()
)
_DETERMINES = set(
    """the a this that his her their my our its both each every all seized target subject""".split()
)
_KEPT = set("kept keeps showed shows displayed displays used uses followed on in".split())
_TELLS = re.compile(r"(?:display|record|show|stor|report|list|gave|give|kept|keep|tell|told)\w*")
_WHO_ELSE = set("and but or he she they when while because so who if".split())
_NOT_CLOCK = set(
    """silent silence vibrate vibration mute muted ring loud sleep airplane flight focus private
    delete erase wipe lock unlock record forward save send receive accept block hide expire
    disappear upload download answer reject meet travel arrive leave depart fly go pick deliver
    testify begin start end take make pay buy sell appear call text
    connect allow require prevent store english spanish french
    portuguese italian german russian arabic chinese mandarin korean japanese vietnamese hindi urdu
    polish turkish creole""".split()
)
_MODES = set(
    """silent silence vibrate vibration mute muted ring loud sleep airplane flight focus private
    english spanish french portuguese italian german russian arabic chinese mandarin korean japanese
    vietnamese hindi urdu polish turkish creole""".split()
)
_ROADS = set(
    """street streets st avenue avenues ave road roads rd drive dr lane ln court ct boulevard blvd
    way highway hwy route parkway place square network plan service account and or""".split()
)
_NO_TOWN = set(
    """January February March April May June July August September October November December Monday
    Tuesday Wednesday Thursday Friday Saturday Sunday Faraday Verizon AT T-Mobile Sprint Cricket
    Boost Metro Signal WhatsApp Telegram WiFi Wifi Wi-Fi Wi-fi Bluetooth Android iOS
    Windows""".split()
)
_NAMED = re.compile(
    r"\b(?:names?|nicknames?|passwords?|passcodes?|pins?|ringtones?|wallpapers?|backgrounds?"
    r"|pictures?|photos?|status|bios?|titles?|contacts?|languages?|accounts?|profiles?|groups?"
    r"|chats?|channels?|prices?|bail|bond|privacy|alarms?|timers?)"
    r"(?: (?:for|of|on)(?: the)? [\w'\u2019-]+)? (?:is|was|were|(?:had|has|have) been)"
    r"(?: \w+ly)?$",
    re.I,
)
_STATES = (
    "(?:Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia"
    "|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts"
    "|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New (?:Hampshire|Jersey"
    "|Mexico|York)|(?:North|South) (?:Carolina|Dakota)|Ohio|Oklahoma|Oregon|Pennsylvania"
    "|Rhode Island|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia"
    "|Wisconsin|Wyoming)"
)
_TOWNS = "|".join(c.title() for c in _CITIES)
_LIES_IN = re.compile(
    r" ?(?:[A-Z]+ (?:is|was|lives|lived|resides|resided|flew|drove|travell?ed|moved|went)"
    r" (?:in|to) )?"
    rf"(?:(?:[A-Z][a-z]+ ){{0,2}}[A-Z][a-z]+, {_STATES}|{_STATES}|{_TOWNS}),?"
    r"(?: which)? (?:is|lies)"
    r" (?:located )?(?:with)?in the @(?: zone)?[ .]*"
)
_DAY = (
    r"(?:(?:on )?(?:(?:[A-Z][a-z]+day,? )?[A-Z][a-z]{2,8}\.? \d{1,2}(?:,? \d{4})?"
    r"|\d{1,2}/\d{1,2}/\d{2,4}))?"
)
_KEEPS_TIME = re.compile("report|observ|follow|track|match|record|reflect")
_CLOCK = re.compile(
    r"(?<![a-z])(?:[ap]\.? ?m\.?|noon|midnight|\d{1,2}:\d\d(?::\d\d(?:\.\d+)?)?"
    r"|\d ?(?:hours|hrs\.?))"
    rf"[ ,()\[\]/]*{_DAY}[ ,()\[\]/]*(?:in (?:the )?)?[ (\[]*$",
    re.I,
)


@dataclass(frozen=True)
class _Zone:
    a: int
    b: int
    region: bool = False  # Eastern, Central, Mountain or Pacific and no more


def _candidates(s: str) -> list[tuple[int, int, str]]:
    """Where the words name a zone, an offset or a time zone: from, to, and "sure", "maybe" (also
    a name or a plain word), "place" (any capital word before "time") or "phone" (what a phone has
    too: "time zone", "local time")."""
    t = [(m[0], m.start(), m.end()) for m in _W.finditer(s)]
    low = [w.lower().replace(" ", "") for w, _, _ in t]

    def at(k: int) -> str:
        return low[k] if 0 <= k < len(low) else ""

    def touch(k: int) -> bool:  # no space before the word
        return 0 < k < len(t) and t[k - 1][2] == t[k][1]

    def raw(k: int) -> str:
        return t[k][0] if 0 <= k < len(t) else ""

    out: list[tuple[int, int, str]] = []
    i = 0
    while i < len(t):
        w, a, _ = t[i]
        x, n, kind = low[i], 0, "sure"
        before = s[a - 1 : a]
        whole = not re.match(r"[\w'\u2019/]", before)
        if whole and x in {"utc", "gmt", "utc.", "u.t.c.", "g.m.t."}:
            n = 1
            if re.fullmatch(r"[+\-\u2212\u00b1]?\d{1,4}(?::\d\d)?", at(i + 1)):
                n = 2
            elif at(i + 1) in {"+", "-", "\u2212", "\u00b1"} and at(i + 2)[:1].isdigit():
                n = 3
        elif whole and raw(i) in _AREAS and at(i + 1) == "/" and raw(i + 2)[:1].isupper():
            n = 3
            while touch(i + n) and re.fullmatch(r"[\w/+-]+", raw(i + n)):
                n += 1
        elif whole and re.fullmatch(r"[A-Z]\.\s?[SD]\.\s?T\.\s?", w):
            n = 1
        elif whole and re.fullmatch(r"[ECMP]\.\s?T\.\s?", w):
            n, kind = 1, "maybe"
        elif whole and (w.upper() in _CAPS and (w.isupper() or w == "ChST")):
            n = 1
            if raw(i + 1).isdigit() and touch(i + 1) and touch(i + 2):  # EST5EDT
                n = 3
        elif whole and x == "coordinated" and at(i + 1) == "universal":
            n = 3 if at(i + 2) == "time" else 2
        elif whole and x == "universal" and at(i + 1) == "time":
            n = 2
            if at(i + 2) == "coordinated":
                n = 3
            elif at(i + 2) == "," and at(i + 3) == "coordinated":
                n = 4
        elif whole and x == "zulu":
            n = 1
        elif whole and x == "greenwich" and at(i + 1) == "mean":
            n = 3 if at(i + 2) == "time" else 2
        elif whole and x in _LANDS and (k := _land(low, i)):
            n = k
        elif whole and x in {"standard", "daylight"} and at(i + 1) == "time":
            n = 2
        elif whole and x == "daylight" and at(i + 1) in {"saving", "savings"}:
            n = 3 if at(i + 2) == "time" else 2
        elif whole and x == "daylight" and at(i + 1) == "-" and at(i + 2) in {"saving", "savings"}:
            n = 4 if at(i + 3) == "time" else 3
        elif whole and x in {"timezone", "timezones"}:
            n, kind = 1, "phone"
        elif whole and x == "time" and at(i + 1) in {"zone", "zones"}:
            n, kind = 2, "phone"
        elif whole and x == "time" and at(i + 1) == "-" and at(i + 2) in {"zone", "zones"}:
            n, kind = 3, "phone"
        elif whole and x in {"the", "this", "that", "same"} and at(i + 1) == "zone":
            n = 0 if at(i + 2) in {"where", "around", "near"} else 2
        elif x == "the" and at(i - 1) in {"is", "as", "to", "means"} and at(i + 1) == "time":
            n = 3 if at(i + 2) == "in" and re.match(r"[A-Z][a-z]", raw(i + 3)) else 0
        elif whole and x == "zone" and at(i + 1) in {":", "="}:
            n = 1
        elif whole and x == "local" and at(i + 1) == "time":
            if at(i + 2) in {"of", "in", "at", "for", "to"}:
                n, kind = 3, "sure"
            elif re.search(r"['\u2019]s\s$", s[:a]):
                n, kind = 2, "phone"
        elif whole and w == "D." or re.fullmatch(r"D\.C\.\s?", w):
            n = 2 if at(i + 1) == "time" else 0
        elif not re.match(r"[\w+\-\u2212:./]", before) and (k := _offset(s, a)):
            out.append((a, k, "sure"))
            while i < len(t) and t[i][1] < k:
                i += 1
            continue
        if not n and whole:
            if w in _MAYBE or x in _FOUR or x == "greenwich":
                n, kind = 1, "maybe"
            elif x == "summer" and at(i + 1) == "time":
                n, kind = 2, "maybe"
            elif re.fullmatch(r"(?!AM$|PM$)[A-Z]{2,5}", w) and raw(i + 1) == "time":
                n, kind = 2, "maybe"  # "The phone was on COT time."
        # "Dallas time", "Mexico City time", "DALLAS TIME", "on Dallas's clock"
        if (not n or kind == "maybe") and whole and x not in _NO_PLACE:
            k = 2 if at(i + 2) == "time" and at(i + 1) not in _NO_PLACE else 1
            names = [raw(j) for j in range(i, i + k)]
            if at(i + k) == "time":
                if raw(i + k) in {"time", "Time"}:
                    if all(re.fullmatch(r"[A-Z][a-z]+", y) for y in names):
                        n, kind = k + 1, "place"
                elif all(re.fullmatch(r"[A-Z]{4,}", y) for y in names):
                    n, kind = k + 1, "place"
            own = re.match(r"(?:[A-Z][a-z]+ )?[A-Z][a-z]+['\u2019]s (?:time|clock)\b", s[a:])
            if own and at(i - 1) in {"in", "on"}:
                n, kind = len(_W.findall(own[0])), "sure"
        if not n:
            i += 1
            continue
        end = t[min(i + n, len(t)) - 1][2]
        if s[a:end].endswith(" "):
            end = a + len(s[a:end].rstrip())
        out.append((a, end, kind))
        i += n
    return out


def _land(low: list[str], i: int) -> int:
    """How many words "Eastern [European] [Summer] Time" takes; 0 when no zone starts here."""
    k = i + 1
    if low[i] in _FOUR and low[k : k + 1] and low[k] in {
        "european", "africa", "indonesia", "australia", "australian"
    }:  # fmt: skip
        k += 1
    if low[i] == "hawaii" and low[k : k + 2] == ["-", "aleutian"]:
        k += 2
    kind = low[k : k + 1] and low[k] in _KINDS
    k += bool(kind)
    if low[k : k + 1] == ["time"]:
        return k + 1 - i
    return k - i if kind else 0


def _offset(s: str, a: int) -> int:
    """Where an offset that starts at `a` ends: "-0400", "offset", "minus five hours", "4 hours
    behind"; 0 when none does."""
    some = rf"(?:\d{{1,2}}|{'|'.join(_NUM)})(?:\s+and\s+a\s+half)?[\s-]+(?:hours?|hrs?\.?)"
    m = re.compile(
        r"[+\-\u2212\u00b1]\d\d:?\d\d(?![\w/-]|\s?-?\d)|[+\-\u2212\u00b1]\d{1,2}\s+time\b"
        r"|offsets?(?!\s+(?:the|his|her|their|its|any|some)\b)\b"
        rf"|(?:add|added|adding|subtract|subtracted|subtracting|plus|minus|less)\s+{some}\b"
        rf"|(?:take|took|taken|taking)\s+{some}(?=\s+(?:off|from|away)\b)"
        rf"|{some}\s+(?:ahead|behind|fast|slow|off|difference|(?:later|earlier)\s+than"
        r"|(?:was|were)\s+(?:added|subtracted|deducted|taken))\b",
        re.I,
    ).match(s, a)
    if not m and re.search(r"\bby\s$", s[:a], re.I):  # "fast by an hour"
        m = re.compile(rf"{some}(?!\w)", re.I).match(s, a)
    return m.end() if m else 0


def _zones_away(s: str, lead: str = "") -> list[_Zone]:
    """Every zone the sentence names away from a clock time. `lead` is the sentence before."""
    out, beside = [], lead + s
    for a, b, kind in _candidates(s):
        at = len(lead) + a
        if _CLOCK.search(re.sub(r"\s", " ", beside[:at])):
            beside = beside[:at] + " " * (b - a) + beside[len(lead) + b :]
            continue
        words, after = s[a:b], s[b:]
        next_word = (re.findall(r"^\s+([A-Za-z]+)", after) or [""])[0]
        if re.search(r"(?:Time|TIME)$", words):
            if kind == "place" and (
                re.match(r"['\u2019]s", after)
                or next_word
                and next_word.lower() not in _GOES_ON
                and not next_word.isupper()
            ):
                continue  # "the Relay Time calls"
            named = re.match(r"[A-Z][a-z]", next_word) and next_word != "Zone"
            if words.endswith("Time") and named and re.search(r"\b(?:the|at)\s+$", s[:a], re.I):
                continue  # "the Eastern Time Lounge"
        if kind == "phone" and re.search(rf"\b{_DEVICE}['\u2019]s (?:own )?$", s[:a], re.I):
            continue
        if kind == "maybe" and not _can_be_a_zone(s, a, b, next_word):
            continue
        out.append(_Zone(a, b, re.fullmatch(rf"{_R}(?:\s+time)?", words, re.I) is not None))
    return out


def _can_be_a_zone(s: str, a: int, b: int, after: str) -> bool:
    """Whether "ET", "WEST" or "Eastern" stands where a zone can."""
    z = s[a:b]
    if re.match(r"[A-Z][a-z]", after) and after not in {"Time", "Standard", "Daylight"}:
        return False  # "Mountain View"
    if after.lower() in {"district", "part", "side", "region", "coast"}:
        return False
    ends = re.match(r"\s*(?:$|[.,;:)\]\-\u2013\u2014])", s[b:]) or after.lower() in _STOPS
    if z.islower() and not ends:
        return False  # "central booking"
    named = re.search(r"\b([A-Z])[\w.'\u2019-]*\s+([A-Z])[\w.'\u2019-]*\s*[(\[]\s*$", s[:a])
    if named and named[1] + named[2] == z:
        return False  # "Marcus Tate (MT)"
    alone = r"|\btime,\s$" if not s[b:].strip(" .)") else ""
    if re.search(r"\btimes?\s*[/\u2013\u2014-]\s*$" + alone, s[:a], re.I):  # "Call Time / PT"
        return True
    before = [w.lower().replace(" ", "") for w in _W.findall(s[:a])]
    if re.fullmatch(r"[A-Z]{2,5}\s+time", z) and before and _KEEPS_TIME.match(before[-1]):
        return True  # "The phone reported COT time."
    while before[-2:-1] and before[-1] in {"(", "["} and before[-2] in _LEADS:
        before.pop()
    if before[-1:] == [","] and before[-2:-1] and before[-2] in _LEADS and before[-2] in ":=([":
        return True
    follow = [w.lower() for w in _W.findall(s[b:])][:3]
    if before and (before[-1] in _LEADS or before[-2:] == ["ahead", "of"]):
        return True
    if follow and (
        follow[0] in _THEN
        or follow[0] in {"is", "was", "are", "were"}
        and follow[1:2]
        and follow[1] in _USED
        or follow[:2] in (["will", "be"], ["has", "been"])
        and follow[2:]
        and follow[2] in _USED
        or follow[:1]
        and follow[0] in {"should", "must", "may", "can"}
        and follow[1:2] == ["be"]
        and follow[2:]
        and follow[2].endswith("ed")
    ):
        return True
    if before[-1:] == ["the"]:
        return len(z) > 2 and bool(ends)
    while before and before[-1] in {"(", "["}:
        before.pop()
    rest = re.findall(r"\w+", (s[:a] + s[b:]).lower())
    to = before[-1:] and before[-1] in {"to", "from", "for", "with", "of"}
    return bool(to) and any(_ABOUT_TIME.fullmatch(w) for w in rest)


def _time_nouns(w: list[str]) -> Iterable[tuple[int, int, bool]]:
    """Each word for times: where it starts and ends, and whether it is one time ("the time")."""
    for k, x in enumerate(w):
        two = w[k + 1] if k + 1 < len(w) else ""
        if x == "times" and w[k - 1 : k] not in (["york"], ["angeles"], ["financial"], ["clock"]):
            also = two in {"and", "/", "&", "or"} and w[k + 2 : k + 3] in (["date"], ["dates"])
            yield k, k + (3 if also else 1), False
        elif x == "timings":
            yield k, k + 1, False
        elif x in {"timestamp", "timestamps"}:
            yield k, k + 1, x == "timestamp"
        elif x == "time" and two == "-" and w[k + 2 : k + 3] and w[k + 2] in _KEPT_IN:
            yield k, k + 3, w[k + 2] == "stamp"
        elif x == "time" and two in _KEPT_IN:
            yield k, k + 2, two == "stamp"
        elif x in {"clock", "clocks"} and two in {"times", "readings", "used"}:
            yield k, k + 2, False
        elif x == "hours" and two in _GIVEN:
            yield k, k + 1, False
        elif x in {"time", "hour"}:
            yield k, k + (3 if w[k + 1 : k + 3] in (["and", "date"], ["/", "date"]) else 1), True


def _past_what_they_are(w: list[str], k: int) -> Iterable[int]:
    """Every place the words after "times" can end their own description: "stated", "in this
    affidavit", "of the calls", "I give below"."""
    seen, todo = set(), [(k, 0)]
    while todo:
        k, n = todo.pop()
        if k in seen:
            continue
        seen.add(k)
        yield k
        if n == 3 or k >= len(w):
            continue
        if w[k] == "," and "," in w[k + 1 : k + 16]:  # "the times, which I took from it, are"
            todo.append((w.index(",", k + 1) + 1, n + 1))
        if w[k] in _GIVEN | _ALONE | _SEEN:
            todo.append((k + 1 + (w[k : k + 2] in (["referred", "to"], ["set", "forth"])), n + 1))
            if w[k : k + 2] == ["set", "out"]:
                todo.append((k + 2, n + 1))
        j = k + (w[k] in {"that", "which"})
        if w[j : j + 1] and w[j] in {"i", "we"}:
            j += 1 + (w[j + 1 : j + 2] == ["have"])
            if w[j : j + 1] and w[j] in _I_GIVE:
                todo.append((j + 1, n + 1))
        if w[k] in {"that", "which"}:  # "that appear in the tables"
            todo += [(i, n + 1) for i in range(k + 2, min(k + 10, len(w)))]
        if w[k] in _OF:
            for j in range(k + 1, min(k + 7, len(w))):
                if w[j] in _IS or not re.match(r"[\w/]", w[j]):
                    break
                todo.append((j + 1, n + 1))


def _is_verb(w: list[str], k: int, colon: bool = True) -> bool:
    """A verb here, or a colon or bracket that no clock time follows."""
    if w[k : k + 1] and w[k] in _IS:
        return True
    return colon and w[k : k + 1] and w[k] in {":", "=", "("} and not re.match(
        r"[\d(]", "".join(w[k + 1 : k + 2])
    )  # fmt: skip


def _of_its_times(s: str) -> bool:
    """Whether the sentence is about the document's times: they are what it speaks of ("all times
    are ...", "times: ...", "each time stated is ..."), or what was converted or listed."""
    w = re.findall(r"[\w'\u2019]+|[^\w\s]", s.lower())
    while w and w[0] in {"(", "["}:
        w = w[1:]
    for k, end, one in _time_nouns(w):
        first = k
        if (
            w[k - 2 : k - 1]
            and w[k - 2] in {"date", "dates", "day", "days"}
            and w[k - 1] in {"and", "/", "&", "or"}
        ):
            first = k - 2
        after = list(_past_what_they_are(w, end))
        listed = any(
            j < len(w) and w[j] in {":", "=", "("} and re.match(r"[\d(]", "".join(w[j + 1 : j + 2]))
            for j in after
        )
        # the words before it, back to "all", "the" or the start of a clause
        back = first
        while back > 0 and first - back < 3 and w[back - 1] not in _WHICH | _JOINS | _IS | {"a"}:
            if not re.match(r"\w", w[back - 1]):
                break
            back -= 1
        lead = w[back - 1] if back else ""
        at = back - 1
        while at > 0 and w[at] in _WHICH | {"of"} and (w[at - 1] in _WHICH or w[at - 1] == "of"):
            at -= 1
        when = at > 0 and w[at - 1] in _ONLY_WHEN
        if not one:
            opens = back == 0 or lead in _JOINS
            if (opens or lead in _WHICH and not when) and any(_is_verb(w, j) for j in after):
                return True
            if lead == "all" and not when and first - back < 2 and not listed:
                if not (w[back] in _NUM or w[back].isdigit()):
                    return True
            if first == 0 and not listed and w[end : end + 1] != ["square"]:
                return True
        elif not when and (lead in {"every", "each", "any", "no"} and first - back < 3):
            if any(_is_verb(w, j, colon=False) for j in after):
                return True
        elif first and w[first - 1] in {"the", "a", "any"} and not when:
            j = end + (w[end : end + 1] != [] and w[end] in _GIVEN)
            if j > end and any(_is_verb(w, i, colon=False) for i in after if i >= j):
                return True
            for_all = w[j : j + 1] and w[j] in {"of", "for", "on", "beside"}
            for_all = (
                for_all and w[j + 1 : j + 2] and w[j + 1] in {"a", "an", "each", "every", "any"}
            )
            here = w[j + 1 : j + 2] == ["this"] and w[j + 2 : j + 3] and w[j + 2] in _DOCUMENTS
            if (for_all or here or w[j : j + 1] == ["herein"]) and any(
                x in _IS for x in w[j : j + 14]
            ):
                return True
        if one and w[end : end + 1] and w[end] in {"is", "was"} and w[end + 1 : end + 2]:
            if w[end + 1] in _GIVEN and not (first and w[first - 1] in _ONLY_WHEN):
                return True
        # what was done to them
        every = (
            lead in {"every", "each", "any"} or first and w[first - 1] in {"every", "each", "any"}
        )
        for x in range(max(0, first - 5), first):
            between = w[x + 1 : first]
            if any(not re.match(r"\w", y) for y in between):
                continue
            if _CONVERT.fullmatch(w[x]) and len(between) < 4 and (not one or every):
                return True
            if not _GIVE.fullmatch(w[x]) or not between:
                continue
            if between[0] in {"all", "every", "each", "any"}:
                return True
            governs = re.match(r"govern|control|appl", w[x])
            if between == ["the"] and not one:
                if governs or w[end : end + 1] and w[end] in {"as", "in", "exactly", "just"}:
                    return True
            if (
                governs
                and not one
                and between in (["to", "the"], ["all", "the"], ["to", "all", "the"])
            ):
                return True
    return False


# Dates alone: "All dates are the server's." Of all of them, or this document's, anything said
# counts; of others only what speaks of a clock.
_RECORDS = set(
    """call calls message messages text texts chat chats record records entry entries event events
    email emails post posts log logs communication communications contact contacts voicemail
    voicemails""".split()
)
_HELD_IN = set(
    """report reports extraction extractions log logs record records table tables chart charts
    exhibit exhibits list lists spreadsheet spreadsheets phone phones device devices""".split()
)
_KEEPERS = set(
    """server phone telephone cellphone device handset carrier provider company network software
    tool system computer tower extraction sender recipient app platform smartphone iphone
    ipad tablet laptop machine database cloud backup site service operator messenger website
    recorder
    examiner""".split()
)
_NOT_ABOUT = _ONLY_WHEN | {"on", "for"}
_ROUGHLY = re.compile(r"approximat(?:e|ed|ions?)|estimat(?:es?|ed|ions?)|rough")
_MONTHS = "january february march april may june july august september october november december"
_YEARS = rf"(?:(?:{_MONTHS.replace(' ', '|')}) (?:of )?)?(?:19|20)\d\d"
_PART = r"(?:months?|days?|years?|mm?|dd?|yy(?:yy)?)"
_GIVEN_AS = "|".join(sorted(_GIVEN - {"set", "referred"})) + "|set (?:forth|out)|referred to"
_NO_CLOCK = re.compile(
    r"(?:(?:please )?note (?:that )?|(?:unless|for) [\w ]+ , )*"
    r"(?:(?:all (?:of )?(?:(?:the|these|those|such) )?|every |each |the )"
    r"(?:(?:other|such|relevant|listed|stated"
    rf"|{'|'.join(sorted(_RECORDS))}) )?)?dates?"
    rf"(?: (?:{_GIVEN_AS}))?(?: (?:herein|(?:in|throughout|within|of) this \w+|here|below|above"
    r"|throughout))?"
    r" (?:refer|[a-z]+)(?: (?:written|to|in|within|from|between|during|of|for|the|a|calendar|years?"
    rf"|{_GIVEN_AS})){{0,5}} (?:{_YEARS}(?: (?:,|and|or|to|through|-|\u2013) {_YEARS})*"
    rf"|{_PART}(?: (?:[/,.-] )?{_PART}){{1,2}}(?: (?:format|order|form))?|inclusive"
    r"|(?:us|u \. s \.|american|european|iso) (?:date )?(?:format|order))"
    r"(?: ,)?(?: unless(?: otherwise)? \w+(?: otherwise)?)?[ .;)\]]*"
)
_DATES_LISTED = re.compile(
    r"(?:(?:all (?:of )?(?:the )?|the ))?(?:[\w'\u2019]+ ){0,2}?dates"
    r"(?: of the(?: (?!(?:is|are|was|were)\b)[\w'\u2019]+){1,4})? (?:are|were)"
    r" (?:(?:listed|shown|set (?:out|forth)|given|summarized|described) )?(?:below|above|here"
    r"|herein|in (?:the )?(?:table|chart|list|paragraphs?|exhibit|attachment|appendix)"
    r"(?: (?:below|above|[a-z\d]{1,3}))?)[ .]*"
)


def _past_records(w: list[str], k: int) -> Iterable[int]:
    """Where "of the calls", "stated" or "in the report" can end after "dates", or after "dates
    and amounts"."""
    seen, todo = set(), [(k, 0)]
    for _ in range(2):
        j = k + (w[k : k + 1] == [","])
        j += w[j : j + 1] in (["and"], ["or"], ["&"])
        if j == k:
            break
        k = j + (w[j : j + 1] == ["the"]) + 1
        todo.append((k, 0))
    while todo:
        k, n = todo.pop()
        if k in seen:
            continue
        seen.add(k)
        yield k
        if n == 3 or k >= len(w):
            continue
        if w[k] in _GIVEN | _SEEN | _ALONE - {"alike"}:
            todo.append((k + 1 + (w[k : k + 2] in (["referred", "to"], ["set", "forth"])), n + 1))
        if w[k] in {"in", "of", "within", "throughout"} and w[k + 1 : k + 2] == ["this"]:
            if w[k + 2 : k + 3] and w[k + 2] in _DOCUMENTS:
                todo.append((k + 3, n + 1))
        kinds = _RECORDS if w[k] in {"of", "for"} else _HELD_IN if w[k] in _OF else set()
        todo += [(j + 1, n + 1) for j in range(k + 1, min(k + 7, len(w))) if w[j] in kinds]


def _kept_by(led: list[str]) -> bool:
    """ "as", "per", "those of", "given as displayed by": what is before a keeper's own word."""
    if led[-2:] in (["those", "of"], ["that", "of"]):
        return True
    seen = [x for x in led[-1:] if x in {"by", "on", "in"}]
    led = led[: len(led) - len(seen)]
    if led and led[-1] in _GIVEN | _SEEN:
        return led[-2:-1] == ["as"]
    if led[-2:] == ["according", "to"] and not seen:
        return True
    return led[-1:] == ["as"] or led[-1:] == ["per"] and not seen


def _heads(rest: list[str], own: bool) -> bool:
    """Whether a keeper followed by these words is what the phrase is about ("the server's own
    clock", "the server in Dallas"), not a word that describes another ("the service agreement",
    "the examiner's report")."""
    if own and rest[:1] == ["own"] and (not rest[1:] or rest[1] in _PHRASE_ENDS):
        return True
    return not rest or rest[0] in _PHRASE_ENDS or _a_clock_of(rest)


def _a_clock_of(rest: list[str]) -> bool:
    """ "clock", "own local time", never "time sheets"."""
    k = 0
    while k < 2 and rest[k : k + 1] and rest[k] in {"own", "internal", "system", "local"}:
        k += 1
    if rest[k : k + 1] and rest[k] in {"clock", "time", "zone", "setting", "one", "ones"}:
        return not (rest[k + 1 : k + 2] and re.fullmatch(_TIME_THINGS, rest[k + 1]))
    return False


_TIME_THINGS = r"(?:sheet|card|table|log|line|record|report)s?|off|entries"
_PHRASE_ENDS = set(
    """. , ; : ) and or not unless rather itself in on at for when while which""".split()
)
_DID = _GIVEN | _SEEN | set("wrote written gave showed has had received sent".split())
_DOES = set("keeps shows gives writes".split())
_DOES_IT = set("records displays reports lists logs stores prints stamps states".split())


def _did(rest: list[str]) -> bool:
    """ "recorded", "wrote them", "records them": what a keeper does, never "records show"."""
    if not rest:
        return False
    if rest[0] in {"set", "referred"}:
        return rest[1:2] in (["forth"], ["out"], ["to"])
    if rest[0] in _DOES_IT:
        return rest[1:2] in (["it"], ["them"], ["each"])
    return rest[0] in _DID | _DOES


def _speaks_of_a_clock(w: list[str], k: int) -> bool:
    """ "approximate", "local to Chicago", "the server's", "those of the carrier" from here on."""
    for _ in range(2):
        if k < len(w) and (
            w[k] in {"all", "each", "both", "also", "only", "just", "merely"} or w[k].endswith("ly")
        ):
            k += 1
    here = w[k:]
    if not here:
        return False
    if _ROUGHLY.fullmatch(here[here[0] in {"a", "an"} and len(here) > 1]):
        return True
    if here[0] == "local":
        return not here[1:] or here[1] in {"to", "and", ".", ",", ";", ")"}
    if here[0] in {"converted", "adjusted", "shifted", "translated"}:
        return True
    led = _GIVEN | _SEEN | set("written taken in on to as from using those that of".split())
    for i, x in enumerate(here[:10]):
        bare = re.sub(r"['\u2019]s$", "", x)
        if bare not in _KEEPERS:
            continue
        own, rest = bare != x, here[i + 1 :]
        if not own and rest[:1] == ["time"] and (not rest[1:] or rest[1] in _PHRASE_ENDS):
            if i - (here[max(i - 1, 0)] == "the") < 4 and all(y != "the" for y in here[: i - 1]):
                return True  # "in server time", "reflect carrier time"
        whose = [j for j in range(i) if here[j] in {"the", "its", "their", "each"}]
        if not whose or i - whose[-1] > 3:
            continue
        j = whose[-1]
        before = here[:j]
        if own and j < 4 and all(y in led for y in before) and _heads(rest, own):
            return True
        if here[j] != "the":
            continue
        if (
            j < 6
            and _kept_by(before)
            and all(y in led | {"per", "by", "according"} for y in before)
        ):
            if _heads(rest, own):
                return True
        if _a_clock_of(rest) and j < 4 and all(re.match(r"(?!the$)\w", y) for y in before):
            return True
        told = before[: len(before) - (before[-1:] == ["that"])]
        if told[-2:] == ["the", "ones"]:
            told = [*told[:-2], "ones"]
        if told and told[-1] in {"as", "what", "whatever", "how", "when", "those", "ones"}:
            if not own and _did(rest) and len(told) < 4:
                if all(y in _GIVEN | _SEEN | {"written", "to", "from", "in"} for y in told[:-1]):
                    return True
    return False


def _of_its_dates(s: str) -> bool:
    """Whether the sentence is about the document's dates, with no word of its times."""
    w = re.findall(r"[\w'\u2019]+|[^\w\s]", s.lower())
    while w and w[0] in {"(", "["}:
        w = w[1:]
    whole = " ".join(w)
    if _NO_CLOCK.fullmatch(whole) or _DATES_LISTED.fullmatch(whole):
        return False
    for k, x in enumerate(w):
        if x not in {"date", "dates"}:
            continue
        i = k - (k > 0 and w[k - 1] in _RECORDS | {"other", "such", "relevant", "listed", "stated"})
        i -= i > 0 and w[i - 1] in {"the", "these", "those"}
        i -= i > 1 and w[i - 1] == "of"
        every = i > 0 and w[i - 1] in {"all", "every", "each"}
        first = i - 1 if every else k - (k > 0 and w[k - 1] in _RECORDS)
        if not every and first and w[first - 1] in _WHICH - {"no"}:
            first -= 1
        about = not (first and w[first - 1] in _NOT_ABOUT)
        if w[k - 1 : k + 2] == ["a", "date", "is"] and w[k + 2 : k + 3] and w[k + 2] in _GIVEN:
            return True
        ends = list(_past_what_they_are(w, k + 1))
        if every and about and any(j < len(w) and w[j] in _IS for j in ends):
            return True
        if x == "dates":
            own = k > 0 and w[k - 1] == "the" or w[k - 2 : k] == ["the", "other"]
            j = k + 1
            if w[j : j + 1] == ["that"]:
                j += 1
            if w[j : j + 1] and w[j] in _GIVEN:
                j += 1 + (w[j : j + 2] in (["referred", "to"], ["set", "forth"], ["set", "out"]))
            elif w[j : j + 1] and w[j] in {"i", "we"} and w[j + 1 : j + 2]:
                j += 2 * (w[j + 1] in {"give", "state", "list", "use", "cite"})
            if w[j : j + 1] and w[j] in _ALONE - {"alike"}:
                j += 1
            elif w[j + 1 : j + 2] == ["this"] and w[j] in _OF and w[j + 2 : j + 3]:
                j += 3 * (w[j + 2] in _DOCUMENTS)
            plainly = j > k + 1 and w[k + 1] not in {"here", "below", "above", "throughout"}
            if (k == 0 or own and about and plainly) and w[j : j + 1] and w[j] in _IS:
                return True
        if about:
            for j in _past_records(w, k + 1):
                j += j < len(w) and w[j] in _IS | {":", "="}
                if _speaks_of_a_clock(w, j):
                    return True
        # what was done to them
        done = w[max(0, (i - 1 if every else first) - 1) : i - 1 if every else first]
        if done and (every or x == "dates" and first < k and w[first] == "the"):
            who = [y for y in w[max(0, k - 9) : k] if y in {"i", "we", "affiant"}]
            if re.match(r"convert|adjust|translat|shift|normali[sz]|standardi[sz]", done[0]):
                if every or who:
                    return True
            if who and re.match(r"chang|correct", done[0]):
                return True
            if _GIVE.fullmatch(done[0]) and not re.match(r"govern|control|appl", done[0]):
                if w[k + 1 : k + 2] and w[k + 1] in {"as", "exactly", "just"}:
                    return True
    return False


class _Set:
    """One sentence, word by word: does it set a phone, or its clock, to anything?"""

    def __init__(self, s: str) -> None:
        self.raw = re.findall(
            r"[+\-\u2212\u00b1]\s?\d+|\w[\w-]*(?:['\u2019](?!s\b)\w[\w-]*)*|['\u2019]s\b|\S", s
        )
        self.w = [x.lower() for x in self.raw]

    def at(self, k: int) -> str:
        return self.w[k] if 0 <= k < len(self.w) else ""

    def word(self, k: int) -> bool:
        return re.match(r"\w", self.at(k)) is not None

    def past(self, k: int, *words: str) -> int:
        """Past any of these words, if one stands here."""
        return k + (self.at(k) in words)

    def own(self, k: int) -> int:
        """Past an 's."""
        return self.past(k, "'s", "\u2019s", "'", "\u2019")

    def device(self, k: int) -> list[int]:
        """Where a phone's words that start here can end: after the word, or after its model
        ("iPhone 12 Pro")."""
        e = k + 1
        if self.at(k) in {"item", "exhibit"} and re.match(r"[\dA-Z]", "".join(self.raw[e : e + 1])):
            e += 1
        elif self.at(k) not in _THINGS and not re.fullmatch(
            r"(?:cell(?:ular)?|mobile|smart|tele|i)-phones?", self.at(k)
        ):
            return []
        ends = [e]
        while len(ends) < 5 and e < len(self.raw) and re.match(r"[A-Z\d]", self.raw[e]):
            e += 1
            ends.append(e)
        return [x for x in ends if self.at(x) not in _ON_IT]

    def clock(self, k: int) -> tuple[int, bool]:
        """Where the words for a clock, its zone or its region end, 0 when none start here; and
        whether they can also be other words: "the phone time"."""
        for _ in range(2):
            if self.w[k : k + 2] != ["home", "city"]:
                k = self.past(k, *_KIND_OF)
        x, y = self.at(k), self.at(k + 1)
        joined = y in {"and", "&", "/"}
        if x in {"date", "dates"} and joined and self.at(k + 2) in {"time", "times"}:
            zone = self.at(k + 3) in {"zone", "zones"}
            return self.past(k + 3 + zone, "setting", "settings", "display"), False
        e, maybe = k + 1, False
        if x in {"home", "selected", "chosen"} and y == "city":
            e = k + 2
        elif x in {"time", "times"} and joined and self.at(k + 2) in {"date", "dates"}:
            e = k + 3
        elif x in {"time", "times"} and y in {"zone", "zones"}:
            e = k + 2
        elif x in {"time", "times", "location", "country", "city"}:
            if y not in {"setting", "settings"}:
                return (e, True) if x in {"time", "times", "city"} else (0, False)
        elif x in {"zone", "zones"}:
            maybe = True
        elif not re.fullmatch(r"clocks?|times?-zones?|timezones?|tz|regions?|locale", x):
            return 0, False
        return (e, True) if maybe else (self.past(e, "setting", "settings", "display"), False)

    def on_a_phone(self, k: int) -> list[int]:
        """Past "on DIAZ's phone", nothing when that does not stand here."""
        if self.at(k) not in {"on", "of", "in", "for"}:
            return []
        k += 1
        for _ in range(4):
            if ends := [d for d in self.device(k) if self.own(d) == d]:
                return ends
            if self.own(k + 1) > k + 1 and self.word(k):
                k = self.own(k + 1)
            elif self.at(k) in _DETERMINES:
                k += 1
            else:
                break
        return []

    def phones_clock(self, k: int) -> list[tuple[int, bool]]:
        """Where "the phone's clock" or "the clock on DIAZ's phone" ends, and whether the words can
        also mean something else."""
        out = []
        for e in self.device(k):
            c, maybe = self.clock(self.own(e))
            if c:
                out.append((c, maybe and self.own(e) == e))
        if self.at(k) in {"its", "their"}:  # "The phone was powered on, and its clock ..."
            c, maybe = self.clock(k + 1)
            regions = self.at(k) == "their" and self.at(c - 1) in {"region", "regions"}
            return [(c, False)] if c and not maybe and not regions else []
        e, maybe = self.clock(k)
        return out + [(d, maybe) for d in (self.on_a_phone(e) if e else [])]

    def harmless(self, k: int) -> bool:
        """What a phone is set to is plainly no zone, nor does a place follow it: "silent", but not
        "Spanish and to Chicago"."""
        if not self.no_zone(k):
            return False
        j = self.past(k, "its", "the")
        if self.at(j) in {"factory", "default"}:
            e = j + 2
        elif self.at(k) == "do":
            e = k + 3
        elif self.at(k) in _MODES:
            e = k + 1
        else:
            return True
        e = self.past(e, "mode")
        if self.at(e) not in {",", "/", "&", "and", "or", "then"}:
            return True
        while self.at(e) in {",", "/", "&", "and", "or", "then", "also", "later"}:
            e += 1
        return not self.capital(self.past(e, "to", "on", "for", "in"))

    def no_zone(self, k: int) -> bool:
        """ "silent", "delete messages", "English", "factory settings"."""
        x = self.at(k)
        if x == "do":
            return self.w[k : k + 3] == ["do", "not", "disturb"]
        j = self.past(k, "its", "the")
        if self.at(j) in {"factory", "default"}:
            return self.at(j + 1) in {"setting", "settings", "state", "condition"}
        k = self.past(self.past(k, "not"), "automatically", "auto")
        x = self.at(k)
        return x.removeprefix("auto").strip("-") in _NOT_CLOCK or (
            x == "back" and self.at(k + 1) == "up"
        )

    def capital(self, k: int) -> int:
        """Past a capital word or a signed number that can be a place or a zone, or 0."""
        for j in {self.past(k, "the", "a", "an"), k}:
            x = self.raw[j] if j < len(self.raw) else ""
            if re.match(r"[+\-\u2212\u00b1]", x) and len(x) > 1:
                return j + 1
            if re.match(r"[A-Z]", x) and x.split("-")[0] not in _NO_TOWN and x not in _NO_TOWN:
                if not self.no_zone(j):
                    return j + 1
        return 0

    def places_clock(self, k: int) -> bool:
        """ "Bogota's time", "the time in Bogota"."""
        if self.at(k) == "the" and self.at(k + 1) in {"time", "clock"}:
            e = self.at(k + 2) in {"of", "in"} and self.capital(k + 3)
            return bool(e) and self.own(e) == e
        e = self.capital(k)
        return (
            bool(e)
            and self.own(e) > e
            and self.at(self.own(e))
            in {
                "time",
                "clock",
                "zone",
            }
        )

    def within(self, k: int, most: int, stop: Iterable[str] = ()) -> Iterable[int]:
        """Here, and after each of the next words, up to `most`."""
        yield k
        for _ in range(most):
            if not self.word(k) or self.at(k) in stop:
                return
            k = self.own(k + 1)
            yield k

    def by(self, k: int) -> int:
        """Past "by DIAZ", between commas or not."""
        j = self.past(k, ",")
        return self.past(self.own(j + 2), ",") if self.at(j) == "by" and self.word(j + 1) else k

    def named(self, k: int) -> bool:
        said = re.sub(r" (?=['\u2019])", "", " ".join(self.raw[:k]))
        return _NAMED.search(said) is not None

    def after_a_phone(self, k: int) -> bool:
        """What is said of a phone whose words end at `k`."""
        here = [k]
        if self.at(k) == "," and "," in self.w[k + 1 : k + 12]:
            here.append(self.w.index(",", k + 1) + 1)
        for first in here:
            for i in self.within(first, 8, _WHO_ELSE):
                x, to = self.at(i), i + 1
                if x in {"set", "setting"}:
                    to = self.past(to, "up")
                if x in _PUT and not self.named(i):
                    for t in {to, self.by(to)}:
                        t = self.past(t, "back", "over")
                        if self.at(t) in {"to", "as"} and not self.harmless(t + 1):
                            return True
                if x in _PUT | {"ran", "kept"} and not self.named(i):
                    if self.at(to) in {"on", "for", "at", "with"} and self.capital(to + 1):
                        return True
                if x in _PUT and self.at(to) == "in" and self.capital(to + 1) and not self.named(i):
                    return True
                if self.rests(i):
                    return True
                if x in _MOVED and not self.named(i):
                    ends = {self.past(t, "back", "over") for t in (to, self.by(to))}
                    if any(self.at(t) == "to" and self.capital(t + 1) for t in ends):
                        return True
                if x in _PUT and (self.at(to) in _NUM or re.fullmatch(r"\d{1,2}", self.at(to))):
                    if re.fullmatch(
                        r"(?: and a half)?[ -]+(?:hours?|hrs?)(?: .*)?",
                        " " + " ".join(self.w[to + 1 :]),
                    ):
                        return True
                if _TELLS.fullmatch(x):
                    j = self.past(self.past(to, "its", "the", "all", "every"), "its", "the", "all")
                    if self.at(j) in {"time", "times"} and self.capital(j + 2):
                        if self.at(j + 1) in {"in", "on", "for", "as", "from"}:
                            return True
                if x in _KEPT and self.places_clock(to):
                    return True
        k = self.own(k)
        return self.at(k) in {"setting", "settings"} and self.place_soon(k + 1)

    def place_soon(self, k: int) -> bool:
        return any(self.capital(i) for i in self.within(k, 6))

    def rests(self, i: int) -> bool:
        """ "was on Bogota", never "on Oak Street" or "on Reyes's person"."""
        if self.at(i) not in set("is was were been left running operating ran runs".split()):
            return False
        i = self.past(i + 1, "still")
        e = self.capital(i + 1) if self.at(i) == "on" else 0
        if not e or not re.search(r"[A-Za-z\d]$", self.raw[e - 1]) or self.own(e) > e:
            return False
        road = self.at(e) in _ROADS
        after = "".join(self.raw[e : e + 1])
        return not road and not (re.match(r"[A-Z]", after) and self.at(e + 1) in _ROADS)

    def says_a_place(self, k: int, to: str) -> bool:
        """ "was set to Bogota", "showed Bogota"."""
        if self.at(k) not in _SHOWS:
            return False
        return any(
            self.capital(self.past(j, *to.split())) for j in {k + 1, self.past(k + 1, "set")}
        )

    def put(self, k: int) -> bool:
        """What is said after "set" or "changed" at `k`."""
        sets = self.at(k) in _PUT
        if self.at(k) in _PUT | _MOVED | {"kept", "left", "put"}:
            for i in self.within(k + 1, 3):
                for e, _ in self.phones_clock(i):
                    if self.at(self.past(e, "back", "over")) in set(
                        "to on in at for from as".split()
                    ):
                        return True
        if not (sets or self.at(k) in _MOVED):
            return False
        for i in self.within(k + 1, 4):
            for e in self.device(i):
                t = self.past(e, "back", "over")
                if sets and self.at(t) in {"to", "as"} and not self.harmless(t + 1):
                    return True
                if sets and self.at(t) == "for" and self.capital(t + 1):
                    return True
                if not sets and self.at(t) in {"to", "from"} and self.capital(t + 1):
                    return True
        named = self.named(k)
        if self.at(k) in {"set", "setting"}:
            k = self.past(k + 1, "up") - 1
        e = k + 1
        if self.at(e) in {"the", "its", "his", "her", "their"}:
            e = e + 2 if self.at(e + 1) in {"clock", "time", "region"} else 0
        else:
            e = e + 1 if self.at(e) in {"it", "them"} else 0
        e = self.past(e, "back", "over") if e else 0
        if e and self.at(e) in {"to", "on"} and self.capital(e + 1):
            return True
        if not sets or named:
            return False
        if self.w[k : k + 2] == ["configured", "for"] and self.capital(k + 2):
            return True
        ends = {self.past(j, "back", "over") for j in {k + 1, self.by(k + 1)}}
        return any(self.at(j) == "to" and self.capital(j + 1) for j in ends)

    def a_clock(self) -> bool:
        for k, x in enumerate(self.w):
            for e, maybe in self.phones_clock(k):
                if not maybe and not self.right(e):
                    return True
                if maybe and self.at(e) in _SHOWS | {":", "="}:
                    return True
            if x in {"it", "they"} and self.at(k + 1) in _KEPT and self.places_clock(k + 2):
                return True
            if x in {"setting", "settings"}:
                if any(self.place_soon(e) for e in self.on_a_phone(k + 1)):
                    return True
            if x in {"region", "regions", "time", "times", "clock", "clocks"}:
                if self.at(k + 1) in {"setting", "settings"}:
                    return True
            if any(self.after_a_phone(e) for e in self.device(k)) or self.put(k):
                return True
            if x in {"clock", "clocks", "region", "regions", "tz", "locale"} and self.at(
                k + 1
            ) not in {"tower", "towers"}:
                if self.at(k + 1) in {":", "="} and self.capital(k + 2):
                    return True
                if any(self.says_a_place(i, "to on in at as") for i in self.within(k + 1, 2)):
                    return True
        return False

    def right(self, k: int) -> bool:
        """ "was correct when it was seized", and no more."""
        if self.at(k) not in {"is", "was", "were"} or self.at(k + 1) not in {"accurate", "correct"}:
            return False
        k += 1
        rest = " ".join(self.raw[k + 1 :]).strip(" .;)]")
        return not rest or bool(re.fullmatch(r"when (?:it|they|agents|I)\b[^A-Z\d]*", rest))


def gives_a_zone(s: str, lead: str = "") -> bool:
    """Whether a sentence that is not one of the plain ones leaves the document's times unread."""
    zones = _zones_away(s, lead)
    if not zones:
        one = " ".join(s.split())
        if _LISTED.fullmatch(one) or phone_set_to(s, lead):
            return False
        return _Set(one).a_clock() or _of_its_times(one) or _of_its_dates(one)
    rest, last = "", 0
    for z in zones:
        rest, last = f"{rest}{s[last : z.a]}@", z.b
    rest = " ".join((rest + s[last:]).split())
    return not phone_set_to(s, lead) and not (
        len(zones) == 1 and zones[0].region and _LIES_IN.fullmatch(rest)
    )


def phone_set_to(s: str, lead: str = "") -> str | None:
    """The zone the sentence says a phone was set to, when it says no more and the zone is one
    that is read ("The phone was set to UTC.")."""
    zones = _zones_away(s, lead)
    if not zones and (c := _CITY_SET.fullmatch(" ".join(s.split()))) and (c["of"] or c["set"]):
        return None if _not_a_seized(c["whose"]) else zone_called(c["city"])
    if len(zones) != 1 or not re.fullmatch(_NAME, s[zones[0].a : zones[0].b], re.I):
        return None
    m = _PHONE_SET.fullmatch(" ".join(f"{s[: zones[0].a]}@{s[zones[0].b :]}".split()))
    if not m or _not_a_seized(m["whose"]):
        return None
    return zone_called(s[zones[0].a : zones[0].b])


def _not_a_seized(whose: str) -> bool:
    """The examiner's phone, "each phone"."""
    return bool({re.sub(r"['\u2019]s$", "", w) for w in whose.lower().split()} & _NOT_WHOSE)


def _ascii(text: str) -> str:
    """Each accented letter as its plain one, one for one: "Bogot\u00e1" is "Bogota"."""

    def letter(m: re.Match[str]) -> str:
        c = m[0]
        if len(c) > 1:  # a letter and accents of their own
            return _ascii(c[0]) + _ascii(c[0]).lower() * (len(c) - 1)
        one = unicodedata.normalize("NFKD", c)[0]
        return one if re.match("[A-Za-z]", one) else _OWN_LETTERS.get(c, c)

    return re.sub("\\w[\u0300-\u036f]+|[\u00c0-\u024f\u1e00-\u1eff]", letter, text)


_OWN_LETTERS = dict(zip("\u00f8\u00d8\u0142\u0141\u0111\u0110\u0131", "oOlLdDi", strict=True))


def plain(text: str) -> str:
    """The text with quoted words blank: a message's, not the document's. A zone alone in quotation
    marks ('Coordinated Universal Time ("UTC")') is the document's."""

    def own(m: re.Match[str]) -> str:
        said = m[0][1:-1]
        found = [z for z in _candidates(said) if z[2] != "place" or " " in said]
        alone = len(found) == 1 and not said[: found[0][0]].strip(" .,")
        return f" {said} " if alone and not said[found[0][1] :].strip(" .,") else " " * len(m[0])

    text = re.sub(
        r"(?<=[(\[])(\s*(?:hereinafter|hereafter|or)\s*)(?=[\"\u201c])",
        lambda m: " " * len(m[0]),
        _ascii(text),
        flags=re.I,
    )
    return re.sub(r"\"[^\"]*\"|\u201c[^\u201d]*\u201d", own, text)


def odd_beside(text: str, zone_at: int, end: int) -> bool:
    """Whether the words after a clock time give it a zone in a form that is not read. The zone
    read there, if any, ends at `end`, where the clock time does without one."""
    named = re.search(rf"\b({_NAME})[)\]]?$", text[zone_at:end], re.I)
    read = named[1] if named else ""
    if re.fullmatch(r"[ecmp][sd]t", read):  # only in capitals
        return True
    if m := _OFFSET_TOO.match(_ascii(text), end):  # "EST (UTC-5)": the same clock, said twice
        return not _keeps(read, m[1])
    if ODD.match(_ascii(text), end) or not read and _elsewhere(text[end:]):
        return True
    # "9:07 p.m. Central Park", "9:07 p.m. Eastern (EST)"
    lone = re.search(rf"{_R}(?:\s+(?:Standard|Daylight))?$", text[zone_at:end])
    return lone is not None and re.match(r"\s+[A-Z][a-z]|\s*[(\[]", text[end:]) is not None


_OFFSET_TOO = re.compile(r"(?<!UTC)(?<!GMT)\s*[(\[]\s*(?:UTC|GMT)\s*(-\s*\d{1,2})(?::?00)?\s*[)\]]")


def _keeps(read: str, offset: str) -> bool:
    """Whether a zone just read is ever this many hours from UTC."""
    if not read:
        return False
    zone, hours = ZoneInfo(zone_called(read)), int(offset.replace(" ", ""))
    year = (datetime(2026, month, 15, tzinfo=zone).utcoffset() for month in (1, 7))
    return timedelta(hours=hours) in year


def _elsewhere(after: str) -> bool:
    """Whether what follows a clock time is the short name of a zone nobody reads: "CET", "(BST)",
    "E.S.T.", "EST5EDT", "cet". In small letters some are words ("ist", "art") or a name."""
    m = re.match(r"\s*,?\s*[(\[]?\s*((?:[A-Z]\.\s?){3}|[A-Z]{3}\d[A-Z]{3}|[A-Za-z]+)(?!\w)", after)
    word = m[1] if m else ""
    if re.search(r"[.\d]", word):
        return True
    codes = (_CAPS | _MAYBE) - {"UT", "MET", "TZ", "UCT"}  # these are left to the phone's clock
    return word in codes or (word.islower() and word.upper() in _FAR)


_FAR = set("CET CEST BST JST MSK AEST AEDT EET EEST NZST NZDT HKT PKT KST".split())


def zone_called(words: str) -> str:
    """The zone these words name."""
    said = re.sub(r"\s+TIME$", "", " ".join(words.upper().split()))
    if both := re.fullmatch(r"([ECMP])ST ?(?:/|OR|AND) ?\1DT", said):
        said = f"{both[1]}T"
    return _ZONES[said]


def phones_in(sentences: Iterable[str]) -> set[str]:
    """Every zone these sentences say a phone was set to."""
    lead, out = "", set()
    for s in sentences:
        lead, before = s if s.endswith(" ") else f"{s} ", lead
        if not _ALL.fullmatch(s) and (z := phone_set_to(s, before)):
            out.add(z)
    return out


def of_sentences(sentences: Iterable[str]) -> tuple[str | None, str]:
    """The one zone these sentences give every time, and why it is not read, if it is not: they
    call the times approximate, say it in other words, or give two that differ. Quoted words are
    blank."""
    found: set[str] = set()
    lead = why = ""
    for s in sentences:
        # "9:07 p.m. EDT." can be broken into two sentences after "p.m."
        lead, before = s if s.endswith(" ") else f"{s} ", lead
        if m := _ALL.fullmatch(s):
            said = {zone_called(x) for x in (m["a"], m["b"]) if x}
            found |= said
            # "Eastern Time (EST)" is one clock in winter and another in summer: neither is read
            why = why or (OTHER_WORDS if len(said) > 1 else TWO if len(found) > 1 else "")
        elif gives_a_zone(s, before):
            if re.search(r"\b(?:approximat|estimate)", s, re.I) and (
                _of_its_times(s) or _of_its_dates(s)
            ):
                return None, APPROXIMATE
            why = why or OTHER_WORDS
    return (None, why) if why or not found else (next(iter(found)), "")

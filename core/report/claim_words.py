"""What Mabillon picks out of an untested claim: the parts of its words it knows, and the rest.

For the claim page only. It reads the claim's text and the names the case already holds (people,
phones, accounts, saved contacts). It searches no message or call, joins no two names, says nothing
about whether a name or a date is right, and stores nothing.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from core.audit.assumption_filler import APP_ALIASES, NATIVE_CALL_APP
from core.contracts import Claim
from core.identity.aliases import either_spans, person_names
from core.review import account_names, device_names
from core.timeline import stated

VERSION = "0.1.0"
LEAD = 60  # characters before a date in which the words that limit it stand
LEAST_NAME = 4  # a shorter account or contact name, not in quotation marks, may be a word
_QUOTE_MARKS = frozenset('"“”')
# a day with no year is only recognized here, never looked up, so any year it can fall on will do:
# these hold each weekday for every date
_ANY_YEAR = range(2016, 2028)
_MONTH = (
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
)
_MONTH_YEAR = re.compile(rf"\b{_MONTH}\s+20\d\d\b")
_MONTH_DAY = re.compile(rf"\b{_MONTH}\s+[0-3]?\d(?=\s*[:;)](?!\d))")  # "October 17: a call"
_NUMERIC_DATE = re.compile(r"(?<![\w/.\-])\d{1,2}/\d{1,2}/(?:20)?\d\d(?![\w/])")
_DAY_FIRST = re.compile(  # "27 July 2024", "the 1st of May"
    r"(?<![\w:/.\-])[0-3]?\d(?:st|nd|rd|th)?\s+(?:of\s+)?(?:"
    + "|".join(sorted((x.title() for x in stated.MONTHS), key=len, reverse=True))
    + r")\b(?:,?\s+20\d\d)?"
)
_HOURS = re.compile(r"(?<![\w:/.\-])[0-2]\d:?[0-5]\d\s*(?:hrs?|hours)\b", re.IGNORECASE)
_HOUR = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|1[0-2]|[1-9])"
_COUNT = (
    r"(?:(?:a\s+)?(?:few|couple(?:\s+of)?)|some|several|an?|[1-5]?\d|"
    r"(?:(?:twenty|thirty|forty|fifty)[\s\-])?(?:one|two|three|four|five|six|seven|eight|nine)|"
    r"ten|eleven|twelve|(?:thir|four|fif|six|seven|eigh|nine)teen|twenty|thirty|forty|fifty)"
)
_PART = (  # "a quarter to", "half past", "ten minutes to", "five past"; not "ten to twelve calls"
    r"(?:(?:an?\s+)?quarter\s+(?:to|past|before|after|till|of)|half\s+past|(?:five|ten|twenty)\s+past|"
    rf"(?:half\s+an\s+hour|(?:an?\s+)?half[\s\-]hour|(?:(?:an?|three)\s+)?quarters?\s+of\s+an\s+hour|"
    rf"{_COUNT}\s+(?:min(?:ute)?s?|hours?))\s+(?:to|past|before|after|till|until))"
)
_SPOKEN = re.compile(  # "a quarter to midnight", "half past nine", "ten o'clock"
    rf"(?<!\w)(?:{_PART}\s+(?:midnight|noon|{_HOUR}(?:\s+o['’]clock)?(?![\w:/]))|"
    rf"(?:{_HOUR}\s+(?:and|to|or)\s+)?{_HOUR}\s+o['’]clock)"
    r"(?:\s+[ap]\.?m\b\.?)?",
    re.IGNORECASE,
)
_LIMIT = (  # words that limit the date or time right after them
    rf"(?:{_PART}\s+|"
    r"(?:\w+\s+)?(?:minutes?|hours?|days?|weeks?|months?|evening|night|morning|afternoon)\s+"
    r"(?=before|after|prior|following|until|from)|shortly\s+|just\s+|right\s+|soon\s+|"
    r"immediately\s+|(?:no|not)\s+(?:later|earlier)\s+than\s+|on\s+or\s+|"
    r"(?:before|after|by|between|from|until|till|since|through|prior\s+to|around|about|following|"
    r"than|during|approximately|roughly)\s+|"
    r"(?:the\s+)?(?:(?:early|late)\s+)?(?:evening|night|morning|afternoon|start|end|beginning|middle|"
    r"week|(?:early\s+)?(?:morning\s+)?hours)\s+of\s+)"
)
_TIME_LEAD = re.compile(
    rf"(?<!\w){_LIMIT}(?:(?:the\s+)?{_LIMIT}){{0,3}}(?:the\s+)?$", re.IGNORECASE
)
_TIME_TAIL = re.compile(  # "May 18 and 19, 2023", "March 7-8"
    r"(?:\s+(?:and|to|through|or)\s+|\s*[-–]\s*)\d{1,2}(?:st|nd|rd|th)?(?:,?\s+20\d\d)?(?![\w:/.]\d|\w)"
)
_FROM = re.compile(r"from\s+", re.IGNORECASE)
_RUNS_ON = re.compile(  # "from May 8 to", "from 9 p.m. on,": a span, not "records from May 8"
    r"\s*(?:[-–]|(?:to|until|till|through|onwards?|forward|on(?=\s*(?:[,.;]|$)))\b)", re.IGNORECASE
)
_DAY_PART = re.compile(  # "about 9:15 in the morning", "11 o'clock at night"
    r"\s+(?:in\s+the\s+(?:early\s+|late\s+)?(?:morning|afternoon|evening)|at\s+night|that\s+"
    r"(?:morning|afternoon|evening|night))\b",
    re.IGNORECASE,
)
_NUMBER = re.compile(
    r"(?<![\w+])(?:\+?1[\s.\-]?)?(?:\(\d{3}\)|\d{3})[\s.\-]?\d{3}[\s.\-]?\d{4}(?:@s\.whatsapp\.net)?(?!\w)"
)
_LAST_FOUR = re.compile(  # "the 0186 number", "a number ending in 0186"
    r"(?<![\w:/.\-])\d{4}(?=\s+(?:number|line|phone)\b)|(?<=ending\sin\s)\d{4}(?![\w:/])"
)
_NAME_LEAD = re.compile(  # 'the contact "ma"', "saved as Lu": a short name is still a name here
    r"\b(?:contacts?|users?|accounts?|usernames?|handles?|names?|named|"
    r"(?:known|listed|stored|saved|labell?ed|identified|entered|displayed)\s+as)\s*[\"“]?$",
    re.IGNORECASE,
)
_APP_WORD = re.compile(
    r"\b(?:WhatsApp|Telegram|Viber|FaceTime|Skype|Zoom|Snapchat|Instagram|Facebook(?:\s+Messenger)?|"
    r"Kik|Wickr|Threema|Discord|WeChat|TextNow|Hangouts|Google\s+(?:Voice|Chat|Duo|Meet)|TikTok|"
    r"GroupMe|Gmail|Twitter|Reddit|Tinder|Grindr|LinkedIn|KakaoTalk|ProtonMail|Voxer|Zello|"
    r"Venmo|Cash\s?App|PayPal|Signal|SIGNAL|Line|LINE|Wire|WIRE|(?:Microsoft\s+)?Teams|Session|"
    r"Element|Messenger|Duo|Slack|Outlook|Hinge|Bumble|Imo|imo|Briar|Twitch|Steam)\b"
)
_NOT_AN_APP = frozenset({"text", "texts", "texted", "texting"})
_PHONE_ITSELF = frozenset({NATIVE_CALL_APP, "phone", "calls", "call log", "accounts"})
# words that carry no limit of their own: never listed alone
_PLAIN = frozenset(
    "a an the of to from by with on in at and that this these those was were is are be been being"
    " or it its his her hers their theirs he she they him them as for did does do had has"
    " have which who whom whose".split()
)
_TOKEN = re.compile(r"[$€£]?\d+(?:[.,]\d+)*%?(?![\w:/])|\w+(?:['’.:/\-]\w+)*")


@dataclass(frozen=True)
class Words:
    picked: tuple[str, ...]  # each as the claim writes it, in its order
    rest: tuple[str, ...]  # every other word that is not a plain one, neighbours together


def _spans_of(name: str, text: str) -> Iterator[tuple[int, int]]:
    if name in text:
        for m in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text):
            yield m.span()


def _saved_names(conn: sqlite3.Connection, apps: Iterable[str]) -> set[str]:
    """Every account and contact name or id the case holds, but no app's name."""
    not_names = {a.lower() for a in apps} | {
        w for a in apps for w in APP_ALIASES.get(a.lower(), ())
    }
    rows = conn.execute(
        "SELECT identifier, display_name FROM accounts UNION SELECT identifier, name FROM contacts"
    )
    names = {x.strip() for row in rows for x in row if x and len(x.strip()) > 1}
    return {n for n in names if n.lower() not in not_names and not _APP_WORD.fullmatch(n)}


def _names(conn: sqlite3.Connection, text: str, apps: list[str]) -> Iterator[tuple[int, int]]:
    for full, aliases in person_names(conn).values():
        theirs: set[tuple[int, int]] = set()
        for form in dict.fromkeys(x for x in (full, *aliases) if x and x.strip()):
            theirs |= set(either_spans(form, text))
        last = (full or "").split()[-1:]
        if last and len(last[0]) >= LEAST_NAME:
            theirs |= {*_spans_of(last[0], text), *_spans_of(last[0].upper(), text)}
        yield from theirs
        # "CAL ODUM": two names of one person, written as one
        yield from ((a, d) for a, b in theirs for c, d in theirs if b < c and text[b:c].isspace())
    named = device_names.logged_names(conn)
    for did, label, model in conn.execute("SELECT id, label, model FROM devices ORDER BY id"):
        whole = re.sub(r"\s*\([^)]*\)", "", model or "").strip()  # "Apple iPhone 12 mini (A2176)"
        models = [m for m in (whole, whole.partition(" ")[2]) if re.search(r"[A-Za-z].*\d", m)]
        item = re.fullmatch(r"dev:item(\d+)", did)  # "Item 1", as the import numbers the reports
        items = [f"Item {item.group(1)}"] if item else []
        for form in [*named.get(did, []), *([label] if label else []), *models, *items]:
            bare = re.sub(r"^the\s+", "", form, flags=re.IGNORECASE)
            if len(bare) > 2:
                yield from _spans_of(bare, text)
                yield from _spans_of(bare.upper(), text)
    for _, s, e in account_names.written(conn, text):
        if not re.fullmatch(r"[a-z]+", text[s:e]):  # an id that is an ordinary word: "accounts"
            yield s, e
    for n in _saved_names(conn, apps):
        for s, e in _spans_of(n, text):
            quoted = text[:s][-1:] in _QUOTE_MARKS and text[e:].lstrip(".,")[:1] in _QUOTE_MARKS
            # one ordinary word in lower case, or first in the claim, is likely that word
            sure = any(c in n for c in " @_") or (s > 0 and not n.islower() and not n.isdigit())
            sure = sure or any(map(str.isdigit, n)) and len(n) > LEAST_NAME
            led = _NAME_LEAD.search(text[:s]) and not (n.isalpha() and n.islower())
            if quoted or led or (sure and len(n) >= LEAST_NAME):
                yield s, e


def _apps(text: str, apps: list[str]) -> Iterator[tuple[int, int]]:
    for app in apps:
        if app.lower() in _PHONE_ITSELF:
            continue
        for w in (app, *(w for w in APP_ALIASES.get(app.lower(), ()) if w not in _NOT_AN_APP)):
            # one plain word needs its capital: "Signal", "Line" and "Teams" are words too
            forms = "|".join(re.escape(x) for x in dict.fromkeys((w, w.upper(), w.title())))
            flag = 0 if w.isalpha() and w[1:].islower() else re.IGNORECASE
            for m in re.finditer(rf"(?<![\w.\-@])(?:{forms})(?![\w\-@]|\.\w)", text, flag):
                yield m.span()
    for m in _APP_WORD.finditer(text):
        if not re.match(r"-\w", text[m.end() :]):  # "Snapchat-style" names no app
            yield m.span()


def _times(claim: Claim) -> Iterator[tuple[int, int]]:
    """Each date and time with the words that limit it: "between", "by", "the evening before"."""
    text = claim.text
    years = {int(y) for y in re.findall(r"\b(20\d\d)\b", text)}
    found: set[tuple[int, int]] = set()
    for some in [years] if years else [{y} for y in _ANY_YEAR]:
        for st in stated.read_paragraph(claim.paragraph_id, 0, 0, None, text, some):
            if st.compared or st.days:  # one day, or several that do not follow each other
                found.add((st.start_i, st.end_i))
    found |= {(s, e) for s, e, *_ in stated.clock_times(text)}
    for rx in (_MONTH_YEAR, _MONTH_DAY, _NUMERIC_DATE, _DAY_FIRST, _HOURS, _SPOKEN):
        found |= {m.span() for m in rx.finditer(text)}
    whole: list[tuple[int, int]] = []
    for s, e in sorted(found):
        tail = _TIME_TAIL.match(text[e:]) or _DAY_PART.match(text[e:])
        lead = _TIME_LEAD.search(text, max(0, s - LEAD), s)
        s, e = lead.start() if lead else s, e + (tail.end() if tail else 0)
        start = _FROM.match(text, s, e)
        if (
            start
            and not _RUNS_ON.match(text[e:])
            and not re.search(r"[-–]|\b(?:to|until|till|through)\b", text[s:e])
        ):
            s = start.end()
        gap = text[whole[-1][1] : s] if whole else ""
        # "ten minutes after midnight on March 9", "ten o'clock on the night of March 28"
        if whole and (s < whole[-1][1] or gap.split() == ["on"]):
            s, e = min(s, whole[-1][0]), max(e, whole.pop()[1])
        whole.append((s, e))
    yield from whole


def _longest(spans: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    """In reading order, a part inside or across a longer one left out."""
    out: list[tuple[int, int]] = []
    for s, e in sorted(set(spans), key=lambda x: (x[0] - x[1], x[0])):
        if all(e <= a or b <= s for a, b in out):
            out.append((s, e))
    return sorted(out)


def _rest(text: str, spans: list[tuple[int, int]]) -> tuple[str, ...]:
    bare = text
    for s, e in spans:
        bare = bare[:s] + " " * (e - s) + bare[e:]
    runs: list[list[re.Match[str]]] = []
    for m in _TOKEN.finditer(bare):
        if m.group().lower() == "s" and text[: m.start()][-1:] in ("'", "’"):
            continue  # "PETROV's"
        if runs and not text[runs[-1][-1].end() : m.start()].strip():
            runs[-1].append(m)
        else:
            runs.append([m])
    out = []
    for run in runs:
        while run and run[0].group().lower() in _PLAIN:
            run.pop(0)
        while run and run[-1].group().lower() in _PLAIN:
            run.pop()
        if run:
            out.append(" ".join(text[run[0].start() : run[-1].end()].split()))
    return tuple(dict.fromkeys(out))


def read(conn: sqlite3.Connection, claim: Claim) -> Words:
    """The claim's own words, in two lists. Read-only."""
    text = claim.text
    apps = [r[0] for r in conn.execute("SELECT DISTINCT app FROM accounts ORDER BY app") if r[0]]
    quotes = [(x.start, x.end) for x in stated.quotes(text)]
    names = list(_names(conn, text, apps))
    other = [
        *names,
        *(m.span() for rx in (_NUMBER, _LAST_FOUR) for m in rx.finditer(text)),
        *_times(claim),
        *_apps(text, apps),
    ]
    # quoted words are one part, whatever they hold
    other = [x for x in other if all(x[1] <= a or b <= x[0] for a, b in quotes)]
    spans = _longest([*quotes, *other])
    known = {" ".join(text[s:e].split()) for s, e in names}
    parts = []
    for s, e in spans:
        part = " ".join(text[s:e].split())
        if (s, e) in quotes:
            part = part.rstrip(",.") or part
            part = part if part in known else f'"{part}"'
        parts.append(part)
    return Words(tuple(dict.fromkeys(x for x in parts if x)), _rest(text, spans))

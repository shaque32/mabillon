from __future__ import annotations

import re
from functools import lru_cache

from core.claims import extract as ex
from core.claims import written
from core.claims.whole.claim import _COMMON, _WORD, Cite, Claim, _places, overlap, unquoted
from core.claims.whole.dates import _MONTH, _MONTHS, Day, days_in
from core.claims.whole.document import _VERB, Doc
from core.claims.whole.who import _ZONE, Who, same
from core.claims.whole.words import _quoted_spans, _whole, fold, locate

CHECKED_BY_CODE = {"communication", "timing", "count"}


_PICTURE = re.compile(
    r"\b(?:photo|photograph|picture|image|video|screenshot|snapchat|selfie|clip|sticker|gif)s?\s+"
    r"(?:of(?!\s+\d)|show(?:s|ed|ing)|depict\w*|that\s+show\w*)\b",
    re.I,
)


# "555-0151 (Kayla Morrow's number)", "Morrow's number, 555-0151", "whose number is": whose a
# number is, no record settles
_ITS_THING = (
    r"(?:(?:cell|tele|smart|mobile|own|second|other|new|old|phone|WhatsApp|Telegram|Signal"
    r"|Instagram|Facebook|Snapchat)[\s-]*)*(?:numbers?|phones?|accounts?|lines?)"
)


_WHOSE = re.compile(
    rf"\([^()]*(?:\b[A-Z][\w.-]*(?:['’]s|s['’])\s+{_ITS_THING}|\b(?:number|phone|account|line)\s+of\s+(?:the\s+)?[A-Z])[^()]*\)"
    rf"|\bwhose\s+{_ITS_THING}\b|\b(?:used\s+by|belong(?:s|ing)\s+to|(?:listed|registered|subscribed)\s+to)\s+[A-Z]"
)


_EMERGENCY = re.compile(r"\b9-?1-?1\b|\bemergency\s+call|\bpolice\s+(?:call|report|dispatch)", re.I)


def safer(text: str, kind: str) -> str:
    """The product's own rule for types comes with checked.kept. Two more: what a picture shows,
    and a tie to an emergency call, are never settled from the phone's records alone."""
    if kind in CHECKED_BY_CODE:
        bare = unquoted(text)
        if _PICTURE.search(bare):
            return "content_meaning"
        if _EMERGENCY.search(bare) or _WHOSE.search(bare):
            return "event"
    return kind


# Money sent through an app is the app's record of a payment, not a message, a call or a count of
# them.
_PAYMENT = re.compile(
    r"\b(?:Cash\s?App|Venmo|Zelle|PayPal|Western\s+Union|MoneyGram|Remitly|(?:Apple|Google|Samsung)\s+(?:Pay|Cash)"
    r"|Bitcoin|BTC|Coinbase|payments?|deposits?|withdrawals?|wired?|transfer(?:s|red)?|purchase[sd]?|paid)\b|\$\s?\d",
    re.I,
)


# "GIORGADZE, saved as “Levan G”": who a saved contact is, no record says
_NAMED_AS_SAVED = re.compile(
    r"\b[A-Z][\w.'’-]*,?\s+(?:\([^)]*\)\s*)?(?:who\s+(?:is|was)\s+)?saved\s+(?:as|under|in|by)\b"
)


_SOMEBODY = re.compile(r"\b(?:he|she|they|him|her|them|his|their)\b", re.I)


def rests_elsewhere(claim: dict) -> str | None:
    """The words for which a kept claim cannot keep a type that code alone may settle (a
    communication, a time, a count): a payment, who a saved contact is, or a person whom the
    claim's own sentence only calls "she". That this is the person named elsewhere is the
    document's word, not the phone's. None when nothing stands against its type."""
    if claim["type"] not in CHECKED_BY_CODE:
        return None
    bare, own = unquoted(claim["text"]), unquoted(claim["span"])
    if m := _PAYMENT.search(bare) or _NAMED_AS_SAVED.search(bare):
        return m[0]
    called = [
        x["fact"]
        for x in claim["borrowed"]
        if x["gives"] == "person"
        and not any(w.lower() in own.lower() for w in re.findall(r"[A-Z][\w'’-]{2,}", x["fact"]))
    ]
    return called[0] if called and _SOMEBODY.search(own) else None


def borrowed(doc: Doc, c: Claim) -> list[Day]:
    """The days the claim gives that the pieces it comes from do not write."""
    e = doc.entries[c.p]
    own = {d for n in c.pieces for m in days_in(e.piece(n), quoted=True) for d in m.days}
    return [d for d in days_in(c.text) if not d.days <= own]


def readers(c: Claim, f: Day | Who, alone: bool = False) -> set[str]:
    """Who has read this day or name of the claim as the claim gives it; `alone`: each for
    himself."""
    return {
        r.call
        for r in c.reads
        if r.got is not None and same(r.of, f) and same(r.got, f) and (r.alone or not alone)
    }


def otherwise(c: Claim, f: Day | Who) -> list[Day | Who | None]:
    """What readers, each for himself, made of this day or name of the claim when they did not read
    it so: it cannot stay then. Neither can what one of them read in the place of another, when the
    claim has come to say that."""
    out = [
        r.got
        for r in c.reads
        if r.alone and same(r.of, f) and (r.got is None or not same(r.got, f))
    ]
    if len(readers(c, f, True)) < 2:
        out += [
            r.of
            for r in c.reads
            if r.alone
            and r.got is not None
            and same(r.got, f)
            and not same(r.of, f)
            and not wider(r.got, r.of)
        ]
    return [
        x
        for k, x in enumerate(out)
        if not any(x == y or None not in (x, y) and same(x, y) for y in out[:k])
    ]


def wider(a: Day | Who | None, b: Day | Who) -> bool:
    """The first is open or leaves it between two days, one of them the second: "the night of 30/31
    August"."""
    return a is None or isinstance(a, Day) and isinstance(b, Day) and a.days > b.days


def confirmed(c: Claim, f: Day | Who) -> bool:
    return len(readers(c, f)) >= 2 and not otherwise(c, f)


def told_as(f: Day | Who | None) -> str:
    """A reading in words."""
    if f is None:
        return "open"
    if isinstance(f, Who):
        return f"“{f.name}”"
    days = [f"{_MONTHS[m - 1]} {d}" for m, d in sorted(f.days)]
    return "“" + " and ".join(days) + (f", {f.year}" if f.year else "") + "”"


def _whole_token(token: str, text: str) -> bool:
    token, text = fold(token), fold(text)
    return (
        token.lower() in text.lower()
        and re.search(rf"(?<!\w){re.escape(token)}(?!\w)", text, re.I) is not None
    )


def _near_first(doc: Doc, p: int) -> list[int]:
    """The entries from the claim's own backwards, then those after it."""
    at = doc.order.index(p)
    return [*reversed(doc.order[:at]), *doc.order[at + 1 :]]


def _piece_with(doc: Doc, p: int, has, around: str = "") -> Cite | None:
    """The nearest sentence that has it, those before the claim's entry first; of a long one, the
    part around the word."""
    for i in _near_first(doc, p):
        e = doc.entries[i]
        for n in range(1, len(e.pieces) + 1):
            if has(e.piece(n)):
                return Cite(i, n, _part(e.piece(n), around), "other", "code")
    return None


def _part(words: str, around: str, most: int = 400) -> str:
    if len(words) <= most:
        return words
    at = locate(around, words) if around else None
    s, e = at or (0, 0)
    s = max(0, min(s - most // 2, len(words) - most))
    s, e = _whole(words, s, min(len(words), max(e, s + most)))
    return words[s:e].strip()


def _written_so(token: str, text: str) -> bool:
    """The whole word, in the same letters."""
    token, text = fold(token), fold(text)
    return token in text and re.search(rf"(?<!\w){re.escape(token)}(?!\w)", text) is not None


@lru_cache(maxsize=50_000)
def _letters(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).casefold()


def _quotes(words: str, text: str) -> bool:
    """The text holds these words, as the product's check sees it."""
    return _letters(words) in _letters(text) and ex.quotes_in(f'"{words}"', text)


def _requoted(text: str, was: str, words: str) -> str:
    """The claim with the words it quotes put right; a stop or comma that is not theirs goes behind
    the quote."""

    def right(m):
        tail = (
            re.sub(r".*?([.,;:]?)$", r"\1", was.strip())
            if not words.endswith((".", ",", ";", ":"))
            else ""
        )
        after = text[m.end() :]
        ends = (
            tail in {",", ";", ":"}
            and after[:1] == " "
            or tail == "."
            and (not after.strip() or re.match(r"\s+[A-Z]", after))
        )
        return f"{m[1]}{words}{m[2]}{tail if ends else ''}"

    return text if was == words else re.sub(rf"([\"“”]){re.escape(was)}([\"“”])", right, text)


def _defines(token: str, text: str) -> bool:
    token, text = fold(token), fold(text)
    return (
        f"{token}".lower() in text.lower()
        and re.search(rf'"(?:the )?{re.escape(token)}[.,]?"', text, re.I) is not None
    )


_NUMBERED = (
    r"(?:(?:[A-Z][\w’'-]*|item|exhibit|tower|sector|unit|apt\.?|apartment|session|room|line|file|log|table|warrant|case|report|street|road|route|device|sim|phone)"
    r"\s+#?)?"
)


def _expression(token: str, text: str) -> str:
    """The whole number, date or address in the claim that the digits belong to, with the noun it
    numbers: "Item 3B"."""
    for d in days_in(text):
        if _has(token, text[d.s : d.e]):
            return text[d.s : d.e]
    for m in re.finditer(
        rf"{_NUMBERED}[$€£#(+]?(?=[\w.,:/)(@-]*\d)\w[\w.,:/)(@-]*(?:[\s-]\d[\d-]*)*", text
    ):
        if re.search(rf"(?<!\d){re.escape(token)}(?!\d)", m[0]):
            whole = m[0].strip(".,;:()")
            first = whole.split()[0].lower()
            return (
                whole.split(maxsplit=1)[1].strip("()")
                if first in ex._OPENERS | _COMMON | _LITTLE and " " in whole
                else whole
            )
    return token


_UNITS = {
    "hours": "hrs",
    "hour": "hrs",
    "hr": "hrs",
    "h": "hrs",
    "mins": "min",
    "minutes": "min",
    "minute": "min",
    "secs": "sec",
    "seconds": "sec",
    "second": "sec",
}


def _counted(number: str, text: str) -> set[str]:
    """What a bare number in the text counts: the words after it."""
    out = set()
    for m in re.finditer(
        rf"(?<![\w.,:/$-]){re.escape(number)}(?![\w/-]|[.,:]\d)((?:\W+[^\W\d_]+){{0,4}})",
        fold(text),
    ):
        out |= {
            _stem(_UNITS.get(w, w))
            for w in re.findall(r"[^\W\d_]+", m[1].lower())
            if w not in _LITTLE and w not in _COMMON
        }
    return out


def _writes_number(token: str, text: str):
    """How to see that a passage writes these digits of the claim: the whole expression, or the
    number in it without the word before; a bare number only where it counts the same, since a lone
    5 or 212 can stand anywhere."""
    whole = _expression(token, text)
    alone = next((w for w in whole.split() if _has(token, w)), whole)
    if whole == alone and alone.isdigit() and len(alone) < 7:
        mine = _counted(alone, text)
        ways = [
            (alone, lambda s: bool(_counted(alone, s) & mine) if mine else _written_so(alone, s))
        ]
        return (
            [*ways, (alone, lambda s: _written_so(alone, s))] if len(alone) > 3 else ways
        )  # "ending in 8830" is no count
    return [
        (w, lambda s, w=w, has=has: has(w, s))
        for w in dict.fromkeys((whole, alone))
        for has in (_written_so, _has)
    ]


_YEAR_FIRST = re.compile(r"(?:19|20)\d\d[-/.]\d")


def _year_of(date: str) -> str:
    """The year of a written day that has one, in its two or four digits."""
    return date[:4] if _YEAR_FIRST.match(date) else re.search(r"(?:\d\d)?\d\d$", date)[0]


def _no_year(date: str) -> str:
    return (
        date[5:]
        if _YEAR_FIRST.match(date)
        else re.sub(r"(?:\s*,\s*|\s+|[/.-])?(?:\d\d)?\d\d$", "", date)
    )


def _own_dates(doc: Doc, c: Claim) -> None:
    """A day in the document's way of writing it, when the claim writes it in one the document
    never uses: "March 9, 2026" where a report of 03/11/26 has 03/09. The product's check looks for
    the digits. A year that the document writes nowhere in such a form is left out."""
    there_all = [
        (" ".join(e.text[x.s : x.e].split()), x)
        for i in [c.p, *_near_first(doc, c.p)]
        for e in [doc.entries[i]]
        for x in days_in(e.text)
    ]
    years = {(x.year, len(_year_of(w))) for w, x in there_all if x.year}

    def dated(day: str, year: int) -> str:
        """The day with its year, in digits the document has for that year."""
        k = re.fullmatch(r"\d{1,2}([/.-])\d{1,2}", day)
        if (year, 4) in years:
            return day + (k[1] if k else " " if day[0].isdigit() else ", ") + str(year)
        return day + k[1] + f"{year % 100:02d}" if k and (year, 2) in years else day

    for d in reversed(days_in(c.text)):
        there = [
            (w, x)
            for w, x in there_all
            if x.days == d.days
            and None in (d.year, x.year)
            or x.days == d.days
            and d.year == x.year
        ]
        if len(d.days) != 1 or not there:
            continue
        now = " ".join(c.text[d.s : d.e].split())
        year = _year_of(now) if d.year else ""
        day_fits = any(ex.digit_runs(now) - {year} <= ex.digit_runs(w) for w, _ in there)
        if day_fits and (not d.year or (d.year, len(year)) in years):
            continue
        full = [w for w, x in there if x.year]
        if d.year and full:
            new = full[0]
        elif d.year:
            mine = (
                [_no_year(now)]
                if day_fits and not re.match(r"(?:19|20)\d\d[-/.]|\d{1,2}-?[A-Za-z]", now)
                else []
            )
            ways = [dated(w, d.year) for w in (*mine, there[0][0])]
            ways = [w for w in ways if days_in(w)] or [there[0][0]]
            new = next((w for w in ways if days_in(w)[0].year), ways[0])
        else:  # no year is added where the document writes that day in two
            w, x = there[0]
            new = _no_year(w) if x.year and len({x.year for _, x in there} - {None}) > 1 else w
        c.text = c.text[: d.s] + new + c.text[d.e :]


_FIGURE = re.compile(
    r"(?<![\w.:/-])(?:(?:\+?1[-.\s]?)?(?:\(\d{3}\)\s?"
    r"|\d{3}[-.\s]?)\d{3}[-.\s]?\d{4}"  # a telephone number
    r"|\d{1,2}:\d\d(?!\s*[ap]\.?\s?m\b)|\d{4}(?=\s*(?:hrs?|hours"
    r"|h)\b)"  # a time by the 24-hour clock
    r"|\d{1,3}(?:,\d{3})+|\d[\d -]{12,20}\d|\d{4,})(?![\w-]|[.:,]\d)",
    re.I,
)


def _digits(figure: str) -> str:
    d = re.sub(r"\D", "", figure)
    return d[1:] if len(d) == 11 and d[0] == "1" else d


def _own_numbers(doc: Doc, c: Claim) -> None:
    """A telephone number, a time or a large number as the document writes it, when the claim has
    the same digits with other marks between them: 555-010-2093 for +15550102093, 21:15 for 2115
    hrs, 1904 for 1,904."""
    held = _quoted_spans(c.text)
    for m in reversed(list(_FIGURE.finditer(c.text))):
        if any(a <= m.start() < b for a, b in held) or re.fullmatch(r"19[5-9]\d|20[0-4]\d", m[0]):
            continue
        near = [
            doc.entries[c.p].text,
            *(x.words for x in c.cites),
            *(doc.entries[i].text for i in _near_first(doc, c.p)),
        ]
        if any(re.search(rf"(?<!\d){re.escape(m[0])}(?!\d)", t) for t in near):
            continue
        if there := next(
            (x[0] for t in near for x in _FIGURE.finditer(t) if _digits(x[0]) == _digits(m[0])),
            None,
        ):
            c.text = c.text[: m.start()] + " ".join(there.split()) + c.text[m.end() :]


def _letter_of(name: str) -> str | None:
    """The letter of what the product's check takes for a label ("told V", "number R"), if it is
    one."""
    m = re.fullmatch(r"[^\W\d_][\w'’-]*\s([A-Z])", name)
    return m[1] if m else None


def _name_first(text: str, names: list[str]) -> str:
    """ "told V (Dana Hill)" as "told Dana Hill (V)": the same words, in an order in which the
    letter of a police report for a person is not taken for the letter of a label."""
    for t in names:
        if k := _letter_of(t):
            text = re.sub(
                rf"\b({re.escape(t[:-2])}\s)({k}(?:/[A-Z]\w*)?)\s\(([^()“”\"]{{2,60}})\)",
                r"\1\3 (\2)",
                text,
            )
    return text


def _in_marks(text: str, part: str, src: str) -> str:
    """The claim with “$ANN-PAY7” in quote marks, where the product's check takes "$ANN" for a name
    of its own: the whole stands so in the source."""
    for m in re.finditer(rf"[^\s“”\"(),;]*{re.escape(part)}[^\s“”\"(),;]*", text):
        whole = re.sub(r"(?:['’]s)?[.:!?]*$", "", m[0])
        if (
            len(whole) > len(part)
            and not part.isdigit()
            and not any(a <= m.start() < b for a, b in _quoted_spans(text))
            and _written_so(whole, src)
        ):
            return text[: m.start()] + f"“{whole}”" + text[m.start() + len(whole) :]
    return text


_DEFINES = re.compile(
    r"(?:\(\s*|\b(?:hereinafter|hereafter|as|called|call\s+(?:it|this|that|them))\s+)"
    r"(?:(?:the|hereinafter|hereafter|herein|or|collectively|called|referred\s+to\s+as)\s+)*$",
    re.I,
)


_DEFINES_PLAIN = re.compile(
    r"\b(?:hereinafter|hereafter)\s+(?:(?:referred\s+to\s+as|called|the)\s+)*([A-Z][\w-]*(?:\s+[A-Z][\w-]*){0,3})"
)


def _definitions(doc: Doc) -> list[tuple[str, Cite]]:
    """The labels the document gives to persons, phones and accounts, and the sentence that gives
    each."""
    if doc.defs is None:
        doc.defs = []
        for i, e in doc.entries.items():
            for n in range(1, len(e.pieces) + 1):
                t = e.piece(n)
                labels = [
                    fold(t[a + 1 : b - 1]).strip(" .,")
                    for a, b in _quoted_spans(t)
                    if _DEFINES.search(t[max(0, a - 50) : a])
                ]
                labels += [fold(m[1]) for m in _DEFINES_PLAIN.finditer(t)]
                doc.defs += [
                    (x, Cite(i, n, _part(t, x, 220), "other", "code"))
                    for x in labels
                    if 1 < len(x) <= 60
                ]
    return doc.defs


_DEVICE = re.compile(
    r"\d|phone|account|number|item|device|\bsims?\b|\b(?:ipad|macbook|samsung|galaxy|motorola|moto|pixel|google|nokia|oneplus|huawei|xiaomi"
    r"|android|apple|lg|zte|tcl|exhibit|tower|sector|table|bluetooth|gps|wi-?fi)\b",
    re.I,
)


def _kind(name: str, words: str) -> str:
    """What the place of a name gives: a person, unless the name is an app's, a time zone's, a
    device's or a plain word."""
    if _ZONE.fullmatch(name):
        return "date"
    if written.apps_not_in(name, ""):
        return "app"
    plain = re.search(rf"(?<!\w){re.escape(fold(name).lower())}(?!\w)", fold(words))
    return "other" if _DEVICE.search(name) or plain else "person"


def _place_for(doc: Doc, c: Claim, t: str, lent: list[Cite]) -> Cite | None:
    """The place for a name, a number or a digit of a date that the claim takes from elsewhere: for
    a date where that very day is written, for a label where it is given; else the nearest place
    that writes it, the readers' own places first."""

    def of(x: Cite | None, gives: str = "") -> Cite | None:
        return x and Cite(x.paragraph, x.piece, x.words, gives or x.gives, "code")

    day = next((d for d in days_in(c.text) if _has(t, c.text[d.s : d.e])), None)
    if day:

        def same(words: str) -> bool:
            return _has(t, words) and any(
                d.days >= day.days
                and None in (day.year, d.year)
                or d.days >= day.days
                and d.year == day.year
                for d in days_in(words)
            )

        if x := next((x for x in lent if same(x.words)), None) or _piece_with(doc, c.p, same, t):
            return of(x, "date")
        if day.year and str(day.year).endswith(t):  # the year alone

            def dated(words: str) -> bool:
                return _has(t, words) and any(d.year == day.year for d in days_in(words))

            return of(
                next((x for x in lent if dated(x.words)), None) or _piece_with(doc, c.p, dated, t),
                "date",
            )
    for label, x in _definitions(doc):
        if x.paragraph != c.p and _whole_token(t, label) and _whole_token(label, c.text):
            return of(
                next(
                    (
                        y
                        for y in lent
                        if (y.paragraph, y.piece) == (x.paragraph, x.piece)
                        and _whole_token(label, y.words)
                    ),
                    x,
                )
            )
    ways = (
        _writes_number(t, c.text)
        if t.isdigit()
        else [(t, lambda s, has=has: has(t, s)) for has in (_defines, _written_so, _has)]
    )
    for _, has in ways:
        if x := next(
            (
                x
                for x in sorted(lent, key=lambda x: x.gives != "person" and not t.isdigit())
                if has(x.words)
            ),
            None,
        ):
            return of(x)
    for words, has in ways:
        if x := _piece_with(doc, c.p, has, words):
            return of(x, "number" if t.isdigit() else "")
    for i, n, words in _seams(
        doc, c.p
    ):  # a number that ends one entry, and what it counts at the beginning of the next
        if _has(t, doc.entries[i].piece(n)) and any(has(words) for _, has in ways):
            return Cite(
                i,
                n,
                _part(doc.entries[i].piece(n), t),
                "number" if t.isdigit() else "other",
                "code",
            )
    if t.isdigit() and int(t) in doc.years:
        return of(
            _piece_with(doc, c.p, lambda s: any(d.year == int(t) for d in days_in(s)), t), "date"
        )
    return None


def _foot(text: str) -> bool:
    """What may be a page's head or foot, which can stand between two halves of a sentence."""
    return len(text) <= 120 and not _VERB.search(text) and '"' not in fold(text)


def _seams(doc: Doc, i: int) -> list[tuple[int, int, str]]:
    """Where a sentence may run from another entry into this one or from it into the next: the
    other entry, its piece there, and the words on both sides, "... on March" "3, 2025, at ...".
    Heads and feet of pages between them are passed over."""

    def joined(a: int, b: int) -> str:
        end = doc.entries[a].text.rstrip()
        return (
            ""
            if re.search(r"[!?:;]$|\d\.$", end)
            else end[-24:] + " " * (end[-1] != "-") + doc.entries[b].text.lstrip()[:24]
        )

    out, at = [], doc.order.index(i)
    for step in (-1, 1):
        for n in range(1, 5):
            if not 0 <= at + step * n < len(doc.order):
                break
            j = doc.order[at + step * n]
            if words := joined(j, i) if step < 0 else joined(i, j):
                out.append((j, len(doc.entries[j].pieces) if step < 0 else 1, words))
            if not _foot(doc.entries[j].text):
                break
    return out


def _passage(doc: Doc, p: int, words: str) -> Cite | None:
    """Quoted words that run over several sentences of another entry."""
    for i in _near_first(doc, p):
        e = doc.entries[i]
        if _quotes(words, e.text) and (at := locate(words, e.text)):
            return Cite(
                i,
                next(n for n, (_, t) in enumerate(e.pieces, 1) if at[0] < t),
                e.text[at[0] : at[1]],
                "record",
                "code",
            )
    return None


def _joined(doc: Doc, feet: bool) -> tuple[str, list[tuple[int, int, int]]]:
    """The entries in one line, and where each stands in it; without what may be a page's head or
    foot, unless `feet`."""
    if feet not in doc.joined:
        texts, at, n = [], [], 0
        for i in doc.order:
            t = doc.entries[i].text.strip()
            if feet or not _foot(t):
                texts.append(t)
                at.append((n, n + len(t), i))
                n += len(t) + 1
        doc.joined[feet] = " ".join(texts), at
    return doc.joined[feet]


def _across(doc: Doc, quote: str) -> list[tuple[str, Cite]]:
    """The parts of a quotation that the end of an entry, such as a page's end, cuts in two or
    more, each with its place."""
    for feet in (True, False) if not re.search(r"\.\.\.|…", quote) else ():
        whole, at = _joined(doc, feet)
        if not (hit := locate(quote, whole)):
            continue
        parts = [
            (i, w)
            for s, e, i in at
            if s < hit[1]
            and e > hit[0]
            and re.search(r"\w", w := whole[max(s, hit[0]) : min(e, hit[1])].strip())
        ]
        if 1 < len(parts) < 7 and all(_quotes(w, doc.entries[i].text) for i, w in parts):

            def piece(i: int, w: str) -> int:
                return next(
                    (
                        n
                        for n in range(1, len(doc.entries[i].pieces) + 1)
                        if locate(w, doc.entries[i].piece(n))
                    ),
                    1,
                )

            return [
                (" ".join(w.split()), Cite(i, piece(i, w), w, "record", "code")) for i, w in parts
            ]
    return []


def _gives(words: str, d: Day) -> bool:
    """The words write this day, a year aside that only one of the two has."""
    return any(
        x.days >= d.days and (None in (d.year, x.year) or d.year == x.year)
        for x in days_in(words, quoted=True)
    )


def _place_days(doc: Doc, c: Claim, lent: list[Cite]) -> None:
    """The place of a day that neither the entry nor a place writes though they have its digits, as
    when the month ends one entry and the day begins the next. A day that is written nowhere has
    been worked out, and cannot stay."""
    for d in borrowed(doc, c):
        held = [doc.entries[c.p].text, *(x.words for x in c.cites)]
        there = [x for w in held for x in days_in(w, quoted=True)]
        if d.days <= {
            k for x in there if d.year == x.year or None in (d.year, x.year) for k in x.days
        }:
            continue
        hit = (
            next((x for x in lent if _gives(x.words, d)), None)
            or _piece_with(doc, c.p, lambda t, d=d: _gives(t, d), c.text[d.s : d.e])
            or next(
                (
                    Cite(i, n, doc.entries[i].piece(n))
                    for i, n, words in _seams(doc, c.p)
                    if _gives(words, d)
                ),
                None,
            )
        )
        if hit and not any(x.paragraph == hit.paragraph and x.words == hit.words for x in c.cites):
            c.cites.append(Cite(hit.paragraph, hit.piece, hit.words, "date", "code"))
        if not hit and not _in_parts(d, " ".join(held), doc.entries[c.p].rows):
            c.fails.append(
                f"“{c.text[d.s : d.e]}” is written neither in P{c.p} nor in a place given. Do "
                f"not work a day out: keep the document's words with "
                "the day they count from (“the night before May 2, 2025”), or leave the day out "
                "and say so under open"
            )


def _in_parts(d: Day, words: str, rows: bool) -> bool:
    """The words give the day in parts: "the 12th" under "March 2025", or a column of days under a
    month."""
    return all(
        re.search(rf"\b{_MONTHS[m - 1][:3]}[a-z]*\b|(?<!\d)0?{m}(?=[-/.]\d)", words, re.I)
        and re.search(
            rf"(?<![\d:.,])0?{n}(?:(?:st|nd|rd|th)\b{'|(?![:.]?[0-9])' if rows else ''})",
            words,
            re.I,
        )
        for m, n in d.days
    )


# words every claim uses for what it tells, whatever words the document has for it
_TELLING = frozenset(
    "sent send sends received receives wrote writes written asked asks answered answers answer "
    "replied replies reply told tells said says "
    "stated states called calls placed made make makes used using uses showed shows shown show "
    "reads read listed lists saved named "
    "message messages text texts call phone phones number numbers account accounts record "
    "records report reports document conversation "
    "exchange thread contact person people another other others those these because until among "
    "itself himself herself being given gives "
    "began begin begins starts started ended ends holds held keeps kept found finds according "
    "writer affiant officer detective investigator "
    "translation translated translates means meaning meant refers referring believes thinks "
    "suspects describes described concerning about "
    "during while within without after before between first second third last next several "
    "different whether which where whose when "
    "statement statements asking saying telling adding later earlier taken takes having there "
    "their would could cannot never approximately "
    "around voicemail received reached picture photograph photo photos video attached including "
    "includes included shared belongs belonging "
    "evidence words sentence question incoming outgoing dated minutes seconds hours lasting "
    "lasted length duration recorded period "
    "item items exhibit laboratory unknown morning evening night afternoon telephone telephones "
    "cellphone cellular mobile device devices handset "
    "affidavit memorandum complaint supplement attachment digit digits".split()
)


def _stem(w: str) -> str:
    w = re.sub(r"['’]s?$", "", w)
    w = re.sub(r"ies$", "y", w) if len(w) > 4 else w
    w = re.sub(r"(?<=[^s])s$", "", w)
    return re.sub(r"(?:ing|ed|ly|er|ion|al|e)$", "", w) if len(w) > 5 else w


_TELLING_STEMS = frozenset(map(_stem, _TELLING))


_LITTLE = frozenset(
    "about above across after again against ahead all almost alone along already also although "
    "always among another any anybody anyone anything "
    "apart around aside away back because been before behind being below beneath beside besides "
    "between beyond both cannot could despite down during "
    "each either else enough even ever every everybody everyone everything except few fewer "
    "first from further had has have having here himself herself "
    "however instead inside into itself just least less like little made many more most much "
    "must near nearly neither never next nobody none nothing "
    "often once only onto other others otherwise outside over past perhaps quite rather same "
    "several shall should since some somebody someone something "
    "sometimes somewhere soon still such than that their them themselves then there therefore "
    "these they this those though three through throughout "
    "till together too toward towards twice under underneath unless until upon very were what "
    "whatever when whenever where whereas wherever whether "
    "which while whoever whom whose with within without would yet your four five seven eight "
    "nine eleven twelve times".split()
)


@lru_cache(maxsize=50_000)
def _short_forms(text: str) -> frozenset[str]:
    """What may be a writer's short form of a longer word: adv, blk, intvwd, v/m."""
    out = {(x, re.sub(r"[^a-z]", "", x.lower())) for x in re.findall(r"[\w/'.]+", fold(text))}
    return frozenset(a for x, a in out if 3 <= len(a) <= 7 or len(a) == 2 and "/" in x)


def _short_for(a: str, w: str) -> bool:
    if a[0] != w[0] or len(a) >= len(w):
        return False
    letters = iter(w)
    return (
        w.startswith(a)
        and len(a) > 2
        or not set(a[1:]) & set("aeiou")
        and all(x in letters for x in a)
    )


@lru_cache(maxsize=50_000)
def _stems(text: str) -> frozenset[str]:
    return frozenset(_stem(w.lower()) for w in _WORD.findall(fold(text)))


def _strange(c: Claim, src: str) -> list[str]:
    """The plain words of a claim that its sources do not write in any form."""
    have = _stems(src)
    words = dict.fromkeys(
        w
        for w in _WORD.findall(fold(unquoted(c.text)))
        if len(w) > 4 and w.isalpha() and w.islower()
    )
    return [
        w
        for w in words
        if w not in _TELLING
        and w not in _LITTLE
        and _stem(w) not in _TELLING_STEMS
        and _stem(w) not in have
        and not any(_short_for(a, w) for a in _short_forms(src))
    ]


def _borrowed_words(doc: Doc, c: Claim) -> None:
    """A place for what the claim says in words that stand elsewhere in the document, when the
    reader gave none."""
    for _ in range(2):
        words = _strange(c, ex.source(doc.entries[c.p].text, _places(c)))
        there = (
            {
                (i, n): {w for w in words if _stem(w) in _stems(doc.entries[i].piece(n))}
                for i in _near_first(doc, c.p)
                for n in range(1, len(doc.entries[i].pieces) + 1)
            }
            if words
            else {}
        )
        some = [k for k, v in there.items() if v]
        if not some or len(some) > 12:  # a word that stands everywhere points nowhere
            return
        i, n = max(
            some,
            key=lambda k: (len(there[k]), round(overlap(c.text, doc.entries[k[0]].piece(k[1])), 2)),
        )
        c.cites.append(
            Cite(
                i,
                n,
                _part(doc.entries[i].piece(n), max(sorted(there[(i, n)]), key=len)),
                "other",
                "code",
            )
        )


_CAPITAL = r"[A-Z][\w-]*(?:[’'](?!s\b)\w+)*"


_NAME_RUN = re.compile(rf"(?<!\w){_CAPITAL}(?:\s+(?:{_CAPITAL}|\d{{1,3}}(?![\w:.,/-]*\d)))*")


def _names_missing(text: str, src: str) -> list[str]:
    """The names of a claim that its sources do not write, each in full ("FERN PHONE", not
    "PHONE")."""
    odd = [w for w in ex.names_not_in(text, src) if not re.search(rf"\d|^{_MONTH}$", w)]
    have = {key for *_, key in written.labels(ex._plain(src))}
    out = [
        f"{noun} {k}"
        for noun, k, key in written.labels(ex._unquoted(text))
        if key not in have and not (noun.islower() and k.islower())
    ]
    for m in _NAME_RUN.finditer(unquoted(text)):
        words = m[0].split()
        while words and words[0].lower() in ex._OPENERS and words[0] not in odd:
            words.pop(0)
        if any(w in odd for w in words):
            out.append(" ".join(words))
    return list(dict.fromkeys(out))


def _has(token: str, text: str) -> bool:
    if token.isdigit():
        return re.search(rf"(?<!\d){token}(?!\d)", text) is not None
    return _whole_token(token, text)

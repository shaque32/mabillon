from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import NamedTuple

from core.claims import extract as ex
from core.claims import limits, written
from core.claims.whole.claim import (
    _COMMON,
    _WORD,
    TYPES,
    Cite,
    Claim,
    _places,
    lacking,
    overlap,
    unquoted,
)
from core.claims.whole.dates import Day, days_in
from core.claims.whole.document import _SPEAKER, Doc, shown
from core.claims.whole.names import (
    _BELIEF,
    _BELIEF_KEPT,
    _CAP,
    _labels,
    _prune,
    before,
    said_when,
    source_of,
    vague,
)
from core.claims.whole.sources import (
    _LITTLE,
    _TELLING,
    _across,
    _borrowed_words,
    _expression,
    _has,
    _in_marks,
    _joined,
    _kind,
    _letter_of,
    _letters,
    _name_first,
    _names_missing,
    _near_first,
    _own_dates,
    _own_numbers,
    _passage,
    _piece_with,
    _place_days,
    _place_for,
    _quotes,
    _requoted,
    _seams,
    _stem,
    _stems,
    _strange,
    _whole_token,
    _written_so,
    safer,
    told_as,
)
from core.claims.whole.who import _ACCOUNT, _ZONE
from core.claims.whole.words import _pairs, _quoted_spans, fold, folded
from core.contracts import ClaimType


def settle(doc: Doc, c: Claim, places: list[Cite]) -> None:
    """Complete the claim's places from those the readers listed and from the document, put the
    document's own letters in its quotes, and write down what the product's check would refuse
    (`fails`) and what looks odd (`notes`)."""
    own = doc.entries[c.p].text
    c.fails, c.notes = [], []
    c.cites = [
        x
        for k, x in enumerate(c.cites)
        if x.paragraph != c.p
        and not any(x.paragraph == y.paragraph and x.words == y.words for y in c.cites[:k])
    ]
    c.type = safer(c.text, c.type if c.type in TYPES else "event")
    _own_dates(doc, c)
    _own_numbers(doc, c)

    quotes, names = lacking(c.text, own, _places(c))
    for q in quotes:
        if q == "?":
            c.fails.append("a quote mark has no partner")
            continue
        whole, hit = q.strip(), None
        ways = [whole, whole.rstrip(" .,;:"), whole.rstrip(" .,;:?!")]
        if " " not in whole:
            ways += [f"@{ways[1]}", ways[1].lstrip("@")]
        for words in dict.fromkeys(ways):
            if len(words) > 1 and (
                _quotes(words, own)
                or (
                    hit := _piece_with(doc, c.p, lambda t, w=words: _quotes(w, t), words)
                    or _passage(doc, c.p, words)
                )
            ):
                break
        else:
            words = ""
        if words:
            c.text = _requoted(c.text, q, words)
            if hit:
                hit.gives = "record"
                c.cites.append(hit)
            continue
        if parts := _across(doc, whole):
            c.text = _requoted(
                c.text,
                q,
                ('" "' if f'"{q}"' in c.text else "” “").join(words for words, _ in parts),
            )
            c.cites += [
                x
                for _, x in parts
                if x.paragraph != c.p
                and not any(x.paragraph == y.paragraph and x.words == y.words for y in c.cites)
            ]
            continue
        best, ratio, where = "", 0.0, 0
        want = fold(q).lower().strip(" .,")
        for i in [c.p, *_near_first(doc, c.p)]:
            text = fold(doc.entries[i].text)
            for a, b in _pairs(text):
                said = text[a:b].strip('"')
                there = said.lower().strip(" .,")
                if 2 * min(len(want), len(there)) < 0.86 * (len(want) + len(there)):
                    continue  # too long or too short to be the same words
                r = SequenceMatcher(None, want, there).ratio()
                if r > ratio:
                    best, ratio, where = said, r, i
        if ratio >= 0.86:
            c.text = c.text.replace(q, best.strip(" .,") if not re.search(r"[.,]$", q) else best)
            c.notes.append(f"code put the document's own letters in the quote “{best}”")
            if where != c.p and (
                hit := _piece_with(doc, c.p, lambda t, b=best: _quotes(b, t), best)
            ):
                hit.gives = "record"
                c.cites.append(hit)
        else:
            c.fails.append(
                f"“{q}” does not stand so in the document: quote its exact words, or do not quote"
            )

    near = {i: k for k, i in enumerate(_near_first(doc, c.p))}
    lent = sorted(
        (x for x in places if x.paragraph != c.p), key=lambda x: near[x.paragraph]
    )  # places readers gave for other claims
    names = lacking(c.text, own, _places(c))[1]
    if any(_letter_of(t) for t in names):
        c.text = _name_first(c.text, names)
        names = lacking(c.text, own, _places(c))[1]
    for t in names:
        if not any(_has(t, x.words) for x in c.cites) and (hit := _place_for(doc, c, t, lent)):
            c.cites.append(hit)
    names = _names_missing(
        c.text, ex.source(own, _places(c))
    )  # a plain name or label: its place too
    for name in [
        x
        for n in names
        for x in ([n] if any(_whole_token(n, e.text) for e in doc.entries.values()) else n.split())
    ]:
        if (
            name.lower() not in _TELLING
            and not any(_whole_token(name, y.words) for y in c.cites)
            and (hit := _place_for(doc, c, name, lent))
        ):
            if hit.gives == "other":
                hit.gives = _kind(name, hit.words)
            c.cites.append(hit)
    for t in lacking(c.text, own, _places(c))[1]:
        c.text = _in_marks(c.text, t, ex.source(own, _places(c)))
    for t in lacking(c.text, own, _places(c))[1]:
        if (k := _letter_of(t)) and _whole_token(k, own):
            c.fails.append(
                f"“{t}” reads like a label that is not in the document: write who {k} is, by "
                f"name, with the letter after it in brackets, as in “Dana Hill ({k})”"
            )
            continue
        c.fails.append(
            f"“{_expression(t, c.text) if t.isdigit() else t}” stands neither in P{c.p} nor in a "
            f"place given: give the place, or leave it out"
        )
    c.fails = list(dict.fromkeys(c.fails))
    _place_days(doc, c, lent)
    _borrowed_words(doc, c)
    _prune(doc, c)
    _look(doc, c)


_CLOCK = re.compile(
    r"(?<![\d:.,/$-])(?:(?P<h>\d{1,2}):(?P<m>[0-5]\d)(?::[0-5]\d)?(?!\d|[:.]\d)|(?P<h1>\d{1,2})(?:\.(?P<m1>[0-5]\d))?(?=\s*[ap]\.?\s?m\b)"
    r"|(?P<h2>[01]\d|2[0-4])(?P<m2>[0-5]\d)(?=\s*(?:hrs?|hours|h)\b))(?:\s*(?P<half>[ap])\.?\s?m\b\.?|\s*(?:hrs?|hours|h)\b\.?)?",
    re.I,
)


_ZONES = (
    rf"(?:(?<!\w)(?:{_ZONE.pattern}|[ECMPA]T"
    rf"|UTC\s?[+−–-]\s?\d{{1,2}}(?::?\d\d)?)(?!\s+(?:District|Division|Avenue|Ave|Street|St|Road"
    rf"|Rd|Europe))(?!\w)|local\s+time)"
)


_ZONE_NEXT = re.compile(rf"\s*,?\s*\(?\s*(?:{_ZONES}|Z\b)")


_ZONE_SAID = re.compile(rf"\b[Tt]imes?\b[^.;\n]{{0,60}}?{_ZONES}")


class Clock(NamedTuple):
    s: int
    e: int
    at: tuple[int, int]  # hour of twelve, minute
    half: str  # a, p, or "" where the text does not say


def clocks_in(text: str) -> list[Clock]:
    """The clock times outside quoted words."""
    held, out = _quoted_spans(text), []
    for m in _CLOCK.finditer(text):
        h, mi = int(m["h"] or m["h1"] or m["h2"]), int(m["m"] or m["m1"] or m["m2"] or 0)
        if h < 25 and not any(a <= m.start() < b for a, b in held):
            half = (
                m["half"] or ("p" if 12 <= h < 24 else "a")
                if m["h2"]
                else m["half"] or ("p" if 12 < h < 24 else "a" if h in (0, 24) else "")
            ).lower()
            out.append(Clock(m.start(), m.end(), (h % 12, mi), half))
    return out


def same_time(a: Clock, b: Clock) -> bool:
    return a.at == b.at and (a.half == b.half or "" in (a.half, b.half))


def zone_left_out(doc: Doc, c: Claim) -> str | None:
    """The time zone that the claim's paragraph, or the head of its table, gives for a clock time
    of the claim, when the claim names none."""
    text, e = unquoted(c.text), doc.entries[c.p]
    mine = clocks_in(c.text)
    if not mine or re.search(_ZONES, text):
        return None
    for u in clocks_in(e.text):
        if (m := _ZONE_NEXT.match(e.text, u.e)) and any(same_time(t, u) for t in mine):
            return f"“{shown(e.text[u.s : m.end()])}” ({c.p})"
    there = [t for t in mine if any(same_time(t, u) for u in clocks_in(e.text))]
    if there and (m := _ZONE_SAID.search(e.text)):
        return f"“{shown(m[0])}” ({c.p})"
    for i, n in before(doc, c, 10) if there and e.rows else ():
        t = doc.entries[i].piece(n)
        if (m := re.search(_ZONES, t)) and not clocks_in(t):
            return f"“{shown(t)[:80]}” ({i}.{n})"
        if i != c.p and not doc.entries[i].rows:
            break
    return None


_ONE_QUOTE = re.compile(r"(?<!\w)'(?=\S)([^'\"]{2,400}?)'(?!\w)")


def _printed(doc: Doc) -> list[tuple[str, int, int, int]]:
    """What the document prints as words by themselves: in quotation marks or brackets, in the cell
    of a table, or after a speaker's name; its letters, and where it stands."""
    if doc.quotes is None:
        doc.quotes = []
        for i in doc.order:
            e = doc.entries[i]
            spans = [*_quoted_spans(e.text)]
            f, at = folded(e.text)
            spans += [(at[m.start()], at[m.end() - 1] + 1) for m in _ONE_QUOTE.finditer(f)]
            spans += [
                m.span() for m in re.finditer(r"\[[^\[\]]{2,400}\]", e.text)
            ]  # a translation, or words put in
            for s, t in e.pieces if e.rows else ():
                words = e.text[s:t]
                if m := _SPEAKER.match(words):
                    spans.append((s + m.end(), t))
                cells = [
                    0,
                    *(x for m in re.finditer(r"[ \t]{2,}|\t|\|", words) for x in m.span()),
                    len(words),
                ]
                spans += [(s + a, s + b) for a, b in zip(cells[::2], cells[1::2], strict=False)]
            doc.quotes += [
                (_letters(e.text[a:b]), i, a, b) for a, b in spans if _letters(e.text[a:b])
            ]
        for feet in (True, False):  # one that the end of a page cuts in two
            whole, at = _joined(doc, feet)
            for a, b in _quoted_spans(whole):
                if (
                    n := next((k for k, (s, t, _) in enumerate(at) if s <= a < t), None)
                ) is not None and b > at[n][1]:
                    doc.quotes.append((_letters(whole[a:b]), at[n][2], 0, 0))
    return doc.quotes


def _set_off(doc: Doc, key: str) -> bool:
    """The document sets the words off after a colon."""
    return any(
        key in _letters(e.text)
        and any(
            _letters(e.text[m.end() : m.end() + 3 * len(key) + 40]).startswith(key)
            for m in re.finditer(r":\s*", e.text)
        )
        or doc.entries[doc.order[k - 1]].text.rstrip().endswith(":")
        and _letters(e.text).startswith(key)
        for k, e in enumerate(doc.entries.values())
    )


def not_quoted(doc: Doc, c: Claim) -> list[str]:
    """Words that the claim puts in quotation marks and the document prints without them."""
    out, left_open = [], _SAYS_OPEN.search(unquoted(c.text)) is not None
    for a, b in _quoted_spans(c.text):
        key = _letters(c.text[a:b])
        if left_open and len(c.text[a:b].split()) < 4:
            continue  # “he”, “the phone”: the word whose meaning the claim says is open
        if (
            key
            and not _ACCOUNT.fullmatch(c.text[a + 1 : b - 1])
            and not any(key in q for q, *_ in _printed(doc))
            and not _set_off(doc, key)
        ):
            out.append(c.text[a + 1 : b - 1].strip(" .,;"))
    return out


_NAMED_SO = re.compile(
    r"\b(?:as|named|called|titled|entitled|labell?ed|contact|channel|group|album|folder|nick-?named?|marked|user(?:name)?|handle|name|under|for|file)\W*$",
    re.I,
)


def _a_name(doc: Doc, text: str, a: int, b: int) -> bool:
    """What stands in these quotation marks is a name or a label, not somebody's words."""
    inner = fold(text[a + 1 : b - 1]).strip(" .,;:")
    words = inner.split()
    if (
        not words
        or inner.lower() in {x.lower() for x in _labels(doc)}
        or _NAMED_SO.search(text[max(0, a - 24) : a])
    ):
        return True
    big = (
        len(words) < 6
        and all(re.match(rf"{_CAP}|\d|(?:of|the|and|my|de|la)$", w) for w in words)
        and not re.search(r"[?!]", inner)
    )
    return big and (
        len(words) > 1 or any(_written_so(inner, unquoted(e.text)) for e in doc.entries.values())
    )


def _moment(
    doc: Doc, text: str, a: int, b: int, near: bool = False
) -> tuple[list[Day], list[Clock]]:
    """The days and the times that a text gives quoted words: before them, back to the quotation
    before; else after them; else, unless only what is `near` counts, anywhere in it if it has no
    other quotation."""
    around = [
        x
        for x in _quoted_spans(text)
        if x != (a, b)
        and not _a_name(doc, text, *x)
        and re.search(r"\w", text[min(x[1], b) : max(x[0], a)])
    ]
    s, t = (
        max((y for _, y in around if y <= a), default=0),
        min([x for x, _ in around if x >= b] + [len(text), b + 90]),
    )
    return tuple(
        [x for x in found if s <= x.s < a]
        or [x for x in found if b <= x.s < t]
        or ([] if near or around else list(found))
        for found in (days_in(text), clocks_in(text))
    )


_THAT_DAY = re.compile(
    r"\b(?:the|that|this|same|next|following|previous|later|two|three|few|several)\s+(?:date|day|night|morning|evening|afternoon|week|weekend|month)s?\b",
    re.I,
)


def _said_at(doc: Doc, key: str) -> list[tuple[int, str, list[Day], list[Clock], bool]]:
    """Where the document prints these words, with the days and times it gives them there; False
    with a day that only an earlier sentence of the entry has."""
    out = []
    for q, i, s, t in _printed(doc):
        if key in q:
            e = doc.entries[i]
            x, y = (
                next(((x, y) for x, y in e.pieces if x <= s < y), (0, len(e.text))) if t else (0, 0)
            )
            days, clocks = _moment(doc, e.text[x:y], s - x, t - x) if t else ([], [])
            before_it = [d for d in days_in(e.text) if d.e <= x][-1:] if t and not days else []
            if before_it and not _THAT_DAY.search(unquoted(e.text[before_it[0].e : s])):
                out.append((i, e.text[x:y], before_it, clocks, False))
            else:
                out.append((i, e.text[x:y], days, clocks, True))
    return out


def of_another(doc: Doc, c: Claim) -> list[str]:
    """Quotations to which the claim gives a day or a time that is not theirs in the document."""
    out, days, clocks = [], days_in(c.text), clocks_in(c.text)
    for a, b in _quoted_spans(c.text) if days or clocks else ():
        key, near, words = (
            _letters(c.text[a:b]),
            _moment(doc, c.text, a, b, True),
            c.text[a + 1 : b - 1],
        )
        if len(key) < 3 or not any(near) or _a_name(doc, c.text, a, b):
            continue
        there = _said_at(doc, key)
        given, at = [d for x in there for d in x[2]], [t for x in there for t in x[3]]
        sure = all(x[4] for x in there) or any(
            d.days & near[0][0].days
            for q, i, s, t in _printed(doc)
            if near[0] and t and key not in q
            for x, y in doc.entries[i].pieces
            if x <= s < y
            for d in _moment(doc, doc.entries[i].text[x:y], s - x, t - x)[0]
        )
        if (
            near[0]
            and there
            and all(x[2] for x in there)
            and sure
            and not any(d.days & x.days for d in days for x in given)
        ):
            out.append(
                f"“{words}” is given the day “{c.text[near[0][0].s : near[0][0].e]}”; the "
                f"document has it at {told_as(given[0])}"
            )
        elif (
            near[1]
            and there
            and all(x[3] for x in there)
            and not any(same_time(t, x) for t in clocks for x in at)
        ):
            out.append(
                f"“{words}” is given the time “{c.text[near[1][0].s : near[1][0].e]}”; the "
                f"document has it at {at[0].at[0] or 12}:{at[0].at[1]:02d}"
            )
    return out


_BELIEVES = re.compile(
    r"\b(?:I|we|he|she|they|(?:the\s+|this\s+|your\s+)?(?:affiant|undersigned|writer|officer|detective|agent|examiner|investigator|analyst)|R/O"
    r"|(?-i:[A-Z][\w-]+))\s+(?:\w+\s+){0,2}?"
    r"(?:believes?|believed|suspects?|suspected|thinks?|thought|assumes?|infers?|concludes?|(?:takes?|reads?)(?=\s+[\"“]))\b"
    r"|\b(?:in|it\s+is|on)\s+(?:my|(?:the\s+)?affiant[’']s)\s+(?:\w+\s+)?(?:belief|opinion|view|judge?ment|estimation|reading|understanding)\b"
    r"|\b(?:believed|thought|suspected|appears?|appeared|seems?|seemed)\s+to\b|\bit\s+(?:appears|appeared|seems|seemed)\b"
    r"|\b(?:apparently|presumably|likely|probably|possibly|perhaps)\b|\b(?-i:may|might|could)\s+(?:well\s+)?(?:be|have|refer|mean)\b",
    re.I,
)


_BELIEVED = re.compile(
    r"\b(?:believ|belief|suspect|think|thought|assum|infer|conclu|opinion|view|judg|interpret|understand|understood|appear|appar|seem|likel|probab|possib"
    r"|perhaps|presum|suggest|consider|estimat|indicat)|\b(?-i:may|might|could)\b|\b(?:reads?|takes?|took)\b(?=.*\b(?:as|for|to\s+(?:mean|refer|be))\b)"
    r"|\b(?:reading|not\s+(?:sure|certain|proved|proven|shown|known))\b",
    re.I,
)


def belief_left_out(doc: Doc, c: Claim) -> str | None:
    """The words by which the claim's sentence holds back ("I believe", "appears to"), when the
    claim says what stands behind them and nowhere else in its paragraph, and holds nothing
    back."""
    if _BELIEVED.search(unquoted(c.text)):
        return None
    e = doc.entries[c.p]
    mine = _stems(unquoted(c.text))
    for n in c.pieces:
        words = unquoted(fold(e.piece(n)))
        for m in _BELIEVES.finditer(words):
            rest = words[m.end() :]
            whole = re.search(
                r"\b(?:believ|suspect|think|thought|infer|conclu|assum|opinion|view)", m[0], re.I
            ) and not re.search(r"\b(?:which|who|that)\s+$", words[: m.start()])
            stop = re.search(
                r";|,\s+(?:but|although|though)\b|\.\s" if whole else r"[;,]|\s(?:and|but)\s|\.\s",
                rest,
            )
            behind = rest[: stop.start()] if stop else rest
            plain = " ".join(
                [
                    *(e.piece(k) for k in range(1, len(e.pieces) + 1) if k != n),
                    words[: m.start()],
                    rest[len(behind) :],
                ]
            )
            only = [
                x
                for x in dict.fromkeys(
                    _stem(w.lower())
                    for w in _WORD.findall(behind)
                    if len(w) > 2 and w.lower() not in _COMMON | _LITTLE | _TELLING
                )
                if x not in _stems(plain)
            ]
            if set(only[:2]) & mine and 2 * len(set(only) & mine) >= min(len(only), 4):
                return " ".join(m[0].split())
    return None


_MANY = (
    r"(?:messages|texts|calls|records|communications|conversations|chats|exchanges|threads|posts|photos|photographs|pictures|images|videos|voicemails"
    r"|contacts|logs|data|evidence|e-?mails|searches|files)"
)


_ALL_OF = re.compile(
    rf"\b(?:(?:the|these|those|such|all)\s+(?:(?:of\s+)?(?:the|these|those)\s+)?(?:(?!{_MANY})[a-z-]+\s+){{0,2}}?"
    rf"|(?:the|a|this)\s+(?:pattern|volume|frequency|content|timing|series|number|sum|totality)\s+of\s+(?:(?:the|these|those|all)\s+)?){_MANY}\b"
    r"(?=\s*(?:,|[.;:]|$|(?:and|or|also|together|then|alone|themselves|as\s+a\s+whole|taken|collectively|overall|in\s+total|viewed|considered"
    r"|between\s+(?:them|the\s+two)|(?:described|listed|mentioned|quoted|discussed|set\s+out)\s+(?:above|below|here|in\s+this)|(?:(?:that|which)\s+)?(?:indicate|show|suggest|support|mean)s?"
    r"|make|made|do|does|did|are|were|is|was|have|had|has|lead|led|point|tell|demonstrate|reflect|establish|reveal|prove|confirm)\b))",
    re.I,
)


_SAYS_OPEN = re.compile(
    r"\b(?:does\s+not|doesn['’]t|without)\s+(?:say(?:ing)?|single\s+out|singling\s+out|tell(?:ing)?|name|naming|specify(?:ing)?|identify(?:ing)?|state|stating|settle)\b"
    r"|\bnot\s+(?:said|named|specified|stated|identified)\b|\bleaves?\s+(?:it\s+)?open\b",
    re.I,
)


def loose(text: str) -> list[str]:
    """A group of messages, calls or records on which the claim rests without a word of which they
    are."""
    bare = unquoted(text)
    if _SAYS_OPEN.search(bare):
        return []
    return list(
        dict.fromkeys(m[0] for m in _ALL_OF.finditer(bare) if not _WHICH.search(bare[: m.start()]))
    )


_WHICH = re.compile(
    rf"\"|\d|\b(?:between|among|with|from|to)\s+(?:[\w.]+\s+){{0,3}}?{_CAP}|\b{written.APP_NAMES}\b"
)


def named_again(doc: Doc, c: Claim) -> str | None:
    """The time or the day that the document gives a message the claim names by its words, when the
    claim does not."""
    for a, b in _quoted_spans(c.text):
        key, words = _letters(c.text[a:b]), c.text[a + 1 : b - 1]
        if len(key) < 6 or _a_name(doc, c.text, a, b):
            continue
        for i, there, days, clocks, own in _said_at(doc, key):
            if len(clocks) == 1 and not clocks_in(c.text):
                at = shown(there[clocks[0].s : clocks[0].e])
                return f"it names “{words}” without its time: “{at}” (P{i})"
            if own and len(days) == 1 and not days_in(c.text):
                at = shown(there[days[0].s : days[0].e])
                return f"it names “{words}” without its day: “{at}” (P{i})"
    return None


def marks(doc: Doc, c: Claim) -> list[str]:
    """What the examiner should look at in a claim that is kept."""
    out = (
        [f"time zone: its paragraph has {z}, the claim names no zone"]
        if (z := zone_left_out(doc, c))
        else []
    )
    out += [f"quotation marks: the document prints “{q}” without them" for q in not_quoted(doc, c)]
    out += [f"another message's day or time: {x}" for x in of_another(doc, c)]
    out += (
        [f"belief: its sentence says “{b}”, the claim does not"]
        if (b := belief_left_out(doc, c))
        else []
    )
    out += [f"which ones: it rests on “{g}” and does not say which" for g in loose(c.text)[:1]]
    return out


def _look(doc: Doc, c: Claim) -> None:
    """What code finds odd in a claim, in words for the next reader. None of it decides
    anything."""
    src = ex.source(doc.entries[c.p].text, _places(c))
    seams = list(
        dict.fromkeys(
            words
            for i in dict.fromkeys((c.p, *(x.paragraph for x in c.cites)))
            for *_, words in _seams(doc, i)
        )
    )
    given = {d for t in (src, *seams) for d in days_in(t, quoted=True)}
    odd = [
        w
        for w in ex.names_not_in(c.text, "\n".join([src, *seams]))
        if w.lower() not in _COMMON
        and not written._NUMBER_WORD.fullmatch(w)
        and not ((k := _letter_of(w)) and _whole_token(k, src))
        if not (dd := days_in(w))
        or not any(
            d.days >= dd[0].days
            and None in (dd[0].year, d.year)
            or d.days >= dd[0].days
            and d.year == dd[0].year
            for d in given
        )
        and not (dd[0].year in {d.year for d in given} and any(d.days >= dd[0].days for d in given))
        and not all(re.search(rf"(?<!\d){n}(?:st|nd|rd|th)\b", src, re.I) for _, n in dd[0].days)
    ]
    if new := [
        w
        for w in _strange(c, src)
        if not any(_stem(w) in _stems(e.text) for e in doc.entries.values())
    ]:
        c.notes.append(
            "the document nowhere writes "
            + ", ".join(f"“{w}”" for w in new[:4])
            + ": does it say so in other words?"
        )
    if odd:
        c.notes.append(
            "the document has no "
            + ", ".join(f"“{w}”" for w in odd[:4])
            + f" in P{c.p} or the places given"
        )
    if leans := [w for w in vague(c.text) if w not in loose(c.text)]:
        c.notes.append(
            "may lean on something the claim does not name: "
            + ", ".join(f"“{w}”" for w in leans[:3])
        )
    main = doc.entries[c.p].piece(
        max(c.pieces, key=lambda n: overlap(c.text, doc.entries[c.p].piece(n)))
    )
    c.lost = (
        [shown(_BELIEF.search(main)[0])]
        if _BELIEF.search(main) and not _BELIEF_KEPT.search(unquoted(c.text))
        else []
    )
    for x in limits.lost_limits(c.text, main, ClaimType(c.type), main):
        words = shown(x.words).rstrip(".,;:")
        if x.kind == "lost" and not _has(words, c.text) and not re.search(r"\bsaid$", words, re.I):
            c.lost.append(words[:90])
        elif x.kind == "quote" and re.sub(r"\W+", " ", words.lower()).strip() not in re.sub(
            r"\W+", " ", c.text.lower()
        ):
            c.notes.append(f"the claim quotes a part only of “{words[:120]}”")
    c.lost = list(dict.fromkeys(c.lost))
    if len(doc.years) > 1:
        mine = {(d.days, d.year) for d in days_in(src, quoted=True)}
        for d in days_in(c.text):
            if d.year and not any(d.days <= k and y == d.year for k, y in mine):
                c.notes.append(
                    f"the document writes the year of “{c.text[d.s : d.e]}” at another day only: "
                    f"is it this one's?"
                )
    if src := source_of(doc, c):
        c.notes.append(f"the entry names a source, {src}: does this claim rest on it?")
    if talk := said_when(doc, c):
        c.notes.append(f"it gives no day for what was said; the document has {talk}")
    if again := named_again(doc, c):
        c.notes.append(again)
    c.marks = marks(doc, c)
    c.notes = list(
        dict.fromkeys(
            [
                *(
                    m
                    for m in c.marks
                    if not m.startswith(("which ones", "belief") if c.lost else "which ones")
                ),
                *c.notes,
            ]
        )
    )[:6]


PHONE = re.compile(
    r"\b(?:(?:cell\s?|tele|smart|i)?phones?|cellular|handsets?|devices?|ipads?|laptops?|sims?|imei|imsi|android|galaxy"
    r"|(?:text|messag|dial|call|unlock|extract|download|upload|e-?mail)(?:s|e|es|ed|ing|ion|ions)?|sms|mms|imessages?|voice\s?mails?"
    r"|whatsapp|signal|telegram|instagram|snap(?:chat|ped)?|facebook|messenger|discord|kik|wickr|wechat|viber|facetime|skype|tiktok"
    r"|cash\s?app|venmo|zelle|paypal|apps?|accounts?|user\s?names?|(?:account|user|screen)\s+handles?|profiles?|contacts?|subscribers?"
    r"|carriers?|towers?|sectors?|cell\s?sites?|gps|geo\w+|wi-?fi|coordinates|locations?|ip\s+address(?:es)?|log-?ins?|logged|logs?"
    r"|threads?|chats?|conversations?|photos?|photographs?|pictures?|images?|videos?|screenshots?|posts?|posted|metadata|icloud"
    r"|cloud|google|apple|records|numbers?|spoke\s+by|voice\s+notes?|emojis?)\b|\d{3}[-.\s]\d{4}\b|@\w",
    re.I,
)


_SURELY_PHONE = re.compile(
    r"\b(?:(?:cell\s?|tele|smart|i)?phones?|cellular|sim\s+cards?|imei|android|texted|text\s+messages?|sms|imessages?|voice\s?mails?|whatsapp|signal"
    r"|telegram|instagram|snapchat|facebook|messenger|discord|wickr|wechat|viber|facetime|cash\s?app|venmo|zelle|extract(?:ed|ion)"
    r"|cell\s?sites?|cell\s+towers?|gps|geofence|screenshots?|called|dialed|messaged|emoji)\b|\d{3}[-.\s]\d{4}\b|(?<!\w)@\w",
    re.I,
)

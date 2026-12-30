"""Who the claim itself says wrote its quoted words, from a closed list of forms.

A sender row is the model's, and the model may name the wrong side; the claim's own words say who
wrote. `writers` gives every name that stands in one of these places. The filler keeps a model's
sender row only when its party stands in one and nobody else does (Claude duet on #399: "Marcus
Reyes, DIAZ asked, (quote)" was supported by Reyes's own message). Every form is read whole: a word
it does not know between the name and the quote leaves the name out.

act      right before the act that leads to the quote: "DIAZ (then) wrote ORLOV on Signal, (quote)",
         "DIAZ used the TARGET PHONE to send ORLOV (quote)", "DIAZ, after a call, wrote (quote)",
         "DIAZ texted ORLOV and asked, (quote)"
owner    whose message it is: "DIAZ's Signal message (quote)", "(quote) was DIAZ's answer"
from     whom it came from: "a text from DIAZ reading (quote)", "(quote) was sent to ORLOV by DIAZ"
account  the account the writer named by an act used: "DIAZ wrote (quote) from @north"
after    right after the quote: "(quote), wrote DIAZ", "(quote), DIAZ wrote",
         "(quote), which DIAZ sent", "By asking (quote), DIAZ meant ..."
colon    "DIAZ: (quote)"
         and "DIAZ at (212) 555-0199 wrote", "(quote) was sent by DIAZ from @north"
joined   joined by "and" to a name in one of these: "DIAZ and REYES wrote (quote)"
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from core.audit import plain_sentence

Span = tuple[int, int]

_MARKS = ('"', "“", "‘", "'")
_MARK_RE = re.compile(r"[,.]?[\"”’']")
_ACT = "|".join(
    re.escape(w)
    for w in sorted(
        {*plain_sentence.DONE_TO, "typed", "posted", "stated", "warned"}, key=len, reverse=True
    )
)
_ACT_RE = re.compile(rf"(?<![\w@-])(?:{_ACT})(?![\w-])", re.IGNORECASE)
# acts that say two people were in contact, not that one of them wrote the words
_CONTACT_RE = re.compile(
    r"exchanged|spoke|talked|called|dialed|phoned|telephoned|corresponded|communicated",
    re.IGNORECASE,
)
_NOUN = (
    r"\b(?:(?:text|i|e-?|voice|direct|private|group)[ -]?)?(?:messages?|texts?|repl(?:y|ies)|"
    r"answers?|e-?mails?|questions?|posts?|responses?|remarks?|words?|warnings?|notes?|dms?)\b"
)
_ADV = (
    r"(?:(?:had|has|have|then|also|later|again|first|last|next|once|soon|both|all|each|further|"
    r"subsequently|immediately|promptly|quickly|briefly|repeatedly|directly|personally|himself|"
    r"herself|themselves|reportedly|allegedly)\s+)*"
)
_OPEN = r"[\"“‘']?"
_CLOSE = r"(?:[,.]?[\"”’'])?"
_WORD = r"(?!(?:to|from|by|and|or|with|for|of|than|as|not)\b)[\w.-]+\s+"
_WORDS = rf"(?:{_WORD}){{0,4}}"
# "the Viber user DIAZ", never "the man who called DIAZ", "the friend visiting DIAZ"
_TITLE = rf"(?:(?!(?:who|that|which|{_ACT}|\w+(?:ed|ing))\b){_WORD}){{0,4}}"
_LEAD = (
    rf"(?:(?:the|an?|his|her|their|co-?defendant|defendant|contact|user)\s+{_TITLE}"
    rf"(?:(?:displayed|shown|saved|listed|registered)\s+as\s+)?)?{_OPEN}"
)
# never "sent by the man DIAZ called"
_FROM_LEAD = (
    r"(?!(?:the|an?|his|her|their)\s+(?:[\w-]+\s+){0,2}?(?:man|woman|men|people|person|guy|friend|"
    r"associate|relative|brother|sister|contact\s+of|someone|supplier)\b)"
    rf"(?:(?:the|an?|his|her|their)\s+)?{_WORDS}{_OPEN}"
)

# -- the name before the act
# what may stand right before the writer's name (another party is X): the start, a mark, a date or a
# time, a word that opens a clause, "X's friend". Never a preposition or an act: "an associate of
# DIAZ wrote", "the man who called DIAZ wrote"; nor "VEGA and", a stranger who wrote too
_AND = r"(?:and|but)\s+(?:then\s+)?"
_OPENS_RE = re.compile(
    rf"(?:^|(?:^|[,.]\s*)as\s+|(?:^|[,;]\s*)(?:on|via)\s+(?-i:[A-Z][\w.]*)\s+|"
    rf"[,;:(.]\s*|[\d)]\s+|\b[ap]\.?m\.?,?\s+|\b(?-i:[A-Z]{{2,4}})\s+|"
    rf"(?:[,\"”’']|\bX|\b(?:conversations?|calls?|talked|spoke)|{_NOUN})\s+{_AND}|{_NOUN}\s+|"
    r"\bX['’]s\s+(?:(?!(?:to|from|by|and|or|with|for|of|than|as|not)\b)[\w-]+\s+){1,2}|"
    r"\b(?:when|that|said|stated|later|also|after|before|once|while|until|because|morning|"
    r"afternoon|evening|night|day|noon|midnight|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\s+)"
    r"(?:(?:(?:special\s+)?(?:agent|officer|detective|mr|mrs|ms|dr|sgt)\.?|(?:target\s+)?subject)\s+)?"
    + _LEAD
    + "$",
    re.IGNORECASE,
)
_ASIDE = (
    r"(?:,\s*(?:using|from|on|via|to|an?|the|who|in|at|after|before|while|when|during|replying|"
    r"speaking|writing|answering|responding)\s+[^,;:\"“”]{1,60},\s*)?"
)
_JR = r"(?:\s*,?\s+(?:jr|sr|ii|iii|iv)\b\.?)?"
_BRACKETS = r"\((?:[^()]|\([^()]*\))*\)"
_ALIAS = (
    r"\s*,?\s+(?:a/?k/?a|(?:also\s+)?known\s+as|saved\s+as)\s+"
    r"[\"“‘']?(?!X\b)\w[\w .-]{0,30}[,.]?[\"”’']?"
)
_ID = rf"{_JR}(?:\s*{_BRACKETS}|{_ALIAS})?(?:\s*,?\s*user\s+id\s+\d+)?\s*,?\s*"
_BEFORE_ACT_RE = re.compile(rf"{_CLOSE}{_ASIDE}{_ID}(?:who\s+)?{_ADV}$", re.IGNORECASE)
_USED_TO_RE = re.compile(
    rf"{_CLOSE}\s+{_ADV}used\s+[^,;:\"“”]{{1,60}}?\s+to\s+"
    r"(?:send|write|text|message|ask|tell|reply|answer|e-?mail|post|type)\b",
    re.IGNORECASE,
)
_AND_THEN_RE = re.compile(rf"\s*,?\s+(?:and|then)\s+{_ADV}$", re.IGNORECASE)
# "a message that said (quote)": the message's own verb, not the writer's act
_THAT_SAID_RE = re.compile(
    rf"({_NOUN}[^\"“”.;]{{0,60}}?)\s+(?:that\s+|which\s+)?"
    r"(?:reads?|said|says|states?|stated|asked|asks)\s*[,:]?\s*$",
    re.IGNORECASE,
)
# what may not stand between the act and the quote: a clause about somebody else's words
_OTHERS_WORDS_RE = re.compile(
    rf"\b(?:that|who|whom|what|which|if|whether|how|why|"
    rf"screenshots?|cop(?:y|ies)|printouts?|down)\b|['’]s?\s+(?:[\w-]+\s+)"
    rf"{{0,3}}?{_NOUN}|\bto\s+(?:[\w-]+\s+)?(?:say|ask|tell|text|write|send|reply|answer|call|type|"
    rf"post|message|respond)\b|\b(?:about|regarding|concerning)\s+(?:[\w-]+\s+){{0,3}}?{_NOUN}|"
    rf"\b(?:when|after|before|while|because|once)\b[^,]*X|[.!?]\s+(?:he|she|they|it|the|an?|then)\b|;|"
    # "sent a text and the reply read (quote)", "wrote ORLOV and received (quote)"
    rf"\b(?:received|receiving|got|getting|heard|hearing|saw|seeing)\b|"
    rf"(?:\band|\bbut|,)\s+(?:[\w-]+\s+){{0,3}}?(?:repl(?:y|ies)|answers?|responses?)\b|"
    # "replied to (quote)", "asked about (quote)", "replied to ORLOV's (quote)": the words answered.
    # Not "asked ORLOV to (quote)", what DIAZ asked for
    rf"(?:\b(?:about|regarding|concerning|after|before|of)|X['’]s?|^\s*(?:back\s+)?to|"
    rf"\b(?:reply|response|answer|reference|reacting)\s+to)\s*,?\s*$",
    re.IGNORECASE,
)
_AND_NOUN_RE = re.compile(rf"\b(?:and|but)\s+(?:[\w-]+\s+){{0,3}}?{_NOUN}", re.IGNORECASE)
_THAT_RE = re.compile(r"\s+that\s*(?:it['’]?s\s*|it\s+(?:is|was)\s*|an?\s*)?$", re.IGNORECASE)
_IS_RE = re.compile(r"[\s,]*(?:was|were|is|came|meant|means|had)\b", re.IGNORECASE)
# "replied to the message (quote)", "answered the question (quote)": the words answered
_ANSWERS_RE = re.compile(
    rf"(?:replied|responded|answered|asked|said|warned)(?:\s+back)?\s+(?:to\s+|on\s+|of\s+)?"
    rf"(?:the|an?|this|that|his|her|their)\s+(?:(?!on\b|in\b|via\b){_WORD}){{0,3}}?{_NOUN}",
    re.IGNORECASE,
)

# -- whose message it is
_OWNED = r"(?:['’]s\b|(?<=s)['’](?!\w))"
_OWNED_RE = re.compile(rf"{_CLOSE}{_OWNED}", re.IGNORECASE)
_KIND = (
    r"(?:(?:(?-i:[A-Z\d][\w.:-]*)|i[A-Z]\w+|first|last|next|only|own|later|earlier|second|short|"
    r"final|e-?mail|text|group|direct|private|chat|[ap]\.m\.),?\s+){0,8}?"
)
_OWNS_RE = re.compile(rf"{_CLOSE}{_OWNED}\s+{_KIND}{_NOUN}", re.IGNORECASE)
_OWNS_QUOTE_RE = re.compile(rf"{_CLOSE}{_OWNED}\s*$", re.IGNORECASE)
# "DIAZ's message from ORLOV" is ORLOV's; "from the TARGET PHONE" and "from ORLOV's phone" are not
_FROM_ELSE_RE = re.compile(
    r"\s+from\s+(?!(?:the|an?|his|her|their)\s+(?:[\w-]+\s+){0,3}(?:phone|device|cell|number|"
    r"account)\b|X['’])",
    re.IGNORECASE,
)
_DEVICE = r"(?:[\w.-]+\s+){0,3}?(?:phone|iphone|cell|device|account|number|handset|tablet|laptop)\b"
_THEIR_DEVICE_RE = re.compile(rf"{_CLOSE}{_OWNED}\s+{_DEVICE}", re.IGNORECASE)
_DEVICE_SENT_RE = re.compile(
    rf"{_CLOSE}{_OWNED}\s+{_DEVICE}(?:\s*,?\s*X\s*,?)?\s+{_ADV}$", re.IGNORECASE
)
_ON_DEVICE_RE = re.compile(rf"\b(?:from|via|using|through|on)\s+{_OPEN}$", re.IGNORECASE)
# "DIAZ's reply to (quote)", "DIAZ's question about the message (quote)", "DIAZ's incoming message"
_OWN_ANSWER_RE = re.compile(
    rf"\bto\s+(?:{_WORDS}{_NOUN}\s*)?$|\b(?:about|regarding)\s+{_WORDS}{_NOUN}\s*$", re.IGNORECASE
)
_WAS_RE = re.compile(rf"[\s,]*(?:was|were|is)\s+{_LEAD}$", re.IGNORECASE)
_THEIRS_RE = re.compile(rf"{_CLOSE}{_OWNED}(?:\s+{_KIND}{_NOUN}|\s*[.,;]|\s*$)", re.IGNORECASE)

# -- whom it came from
_NOT_FROM = re.compile(
    r"calls?|seized|recovered|taken|extracted|downloaded|obtained|used|read|opened|seen|found|"
    r"deleted|phone|device|hours?|minutes?|days?|after|before|following|reply|response|answer"
).pattern
_NO = rf"(?:(?!\b(?:{_NOT_FROM})\b)[^.;\"“”])"
_SENT = r"\b(?:sent|written|typed|posted|texted|emailed|messaged|composed|authored)\b"
_MESSAGE_FROM_RE = re.compile(
    rf"(?:{_NOUN}|\b(?:received|got|came|sent|receiving))"
    rf"(?:(?!\breceived\s+by\b){_NO}){{0,60}}?\bfrom\s+{_FROM_LEAD}$"
    rf"|\b(?:was|were|been)\s+(?:{_ACT})\s+by\s+{_FROM_LEAD}$"
    rf"|(?:{_SENT}|{_NOUN})(?:(?!\breceived\b){_NO}){{0,60}}?\bby\s+{_FROM_LEAD}$",
    re.IGNORECASE,
)
_QUOTE_FROM_RE = re.compile(
    rf"{_NO}{{0,80}}?\bfrom\s+{_FROM_LEAD}"
    rf"|(?:[\s,]*|{_NO}{{0,40}}?{_SENT}(?:(?!\breceived\b){_NO}){{0,60}}?)\bby\s+{_FROM_LEAD}",
    re.IGNORECASE,
)
_USING_RE = re.compile(rf"\b(?:using|used)\s+{_FROM_LEAD}$", re.IGNORECASE)
VIA_RE = re.compile(rf"\b(?:via|on|through|over|at)\s+{_FROM_LEAD}$", re.IGNORECASE)
_BY_RE = re.compile(rf"\bby\s+{_FROM_LEAD}$", re.IGNORECASE)
_NUMBER_GAP_RE = re.compile(
    rf"{_CLOSE}(?:\s+(?:at|on|of)|,(?:\s+at)?)\s+(?:(?:the|his|her)\s+)?"
    r"(?:(?:(?:cell|mobile|tele)\s*)?(?:phone|number|telephone)(?:\s+number)?\s+)?"
    rf"|{_CLOSE}{_OWNED}\s+{_DEVICE}\s*,?\s+",
    re.IGNORECASE,
)
_WROTE_FROM_RE = re.compile(rf"\bfrom\s+{_FROM_LEAD}$", re.IGNORECASE)
_ANSWERED_RE = re.compile(r"answered|replied|responded|asked\s+about|\w+\s+back", re.IGNORECASE)

# -- after the quote
_NOUN_LAST_RE = re.compile(
    rf"{_NOUN}\s*,?\s*(?:(?:that\s+)?(?:reads?|reading|saying|said|was|were)\s*,?\s*)?$",
    re.IGNORECASE,
)
_ACT_NAME_RE = re.compile(rf"[\s,]*{_ADV}(?:{_ACT})\s+{_LEAD}", re.IGNORECASE)
_WROTE_NAME_RE = re.compile(rf"\s*(?:wrote|said|replied|typed)\s+{_LEAD}", re.IGNORECASE)
_THEN_NAME_RE = re.compile(rf"(?:[^\"“”.;]{{0,40}},\s+|[\s,]*){_LEAD}", re.IGNORECASE)
_AT_ONCE_RE = re.compile(rf"[\s,]*{_LEAD}", re.IGNORECASE)
_WHICH_RE = re.compile(r"[\s,]*(?:which|that)\s+", re.IGNORECASE)
_WHICH_ACT_RE = re.compile(
    r"sent|wrote|written|typed|posted|texted|messaged|e-?mailed", re.IGNORECASE
)
# what may stand before a quote that opens its sentence: nothing, a comma, a date or a time.
# "After (quote), DIAZ replied" and "In reply to (quote), DIAZ wrote" are answers to the words
_FREE_LEAD_RE = re.compile(r"(?:^|[,:]|\d|\b[ap]\.?m\.?|\b(?:then|later))\s*$", re.IGNORECASE)
_BY_ASKING_RE = re.compile(
    r"\bby\s+(?:asking|writing|texting|telling|sending|saying|stating|typing|posting|messaging|"
    r"replying|answering|responding|warning)\b[^\"“”.;]*$",
    re.IGNORECASE,
)
_ASIDE_END_RE = re.compile(r"[^\"“”.]*,\s*(?:was|were|is|came|had)\b", re.IGNORECASE)

_JOIN_RE = re.compile(
    rf"{_CLOSE}(?:\s*{_BRACKETS})?{_JR}\s*,?\s*(?:and|or|&)\s+(?:then\s+|also\s+)?"
    rf"(?:(?:the|an?|his|her|their|co-?defendant|contact|user)\s+{_WORDS})?[\"“(]?",
    re.IGNORECASE,
)
_ACTED_ON_RE = re.compile(rf"(?<![\w@-])(?:{_ACT}|to)\s+{_LEAD}$", re.IGNORECASE)
_COMMA_RE = re.compile(rf"{_CLOSE}(?:\s*{_BRACKETS})?\s*,\s+[\"“]?")


# "was not sent by DIAZ", "no message from DIAZ": what the claim denies names no writer
_DENIED_RE = re.compile(
    rf"(?:\b(?:not|never|neither|nor|cannot|without)|n['’]t)\s+(?:[\w-]+\s+){{0,2}}?"
    rf"(?:{_ACT}|writ\w+|send\w*|text\w*|say\w*|tell\w*|messag\w+|typ\w+|post\w*|author\w*|"
    rf"compos\w+|ask\w*|from|by|{_NOUN})\b|\bno\s+(?:[\w-]+\s+){{0,3}}?{_NOUN}|\bden(?:y|ied|ies|ying)\b",
    re.IGNORECASE,
)
# "(quote), which he had received", "(quote), which DIAZ sent to agents, came from his supplier"
_RECEIVED_RE = re.compile(
    r"[\s,]*(?:which|that)\s+(?:he|she|they|X)\s+(?:had\s+|has\s+)?(?:received|got|gotten)\b|"
    r"[\s,]*(?:which|that)\b[^.;]*?,\s*(?:came|(?:was|were)\s+(?:from|sent|written|received))\b|"
    r"[\s,]*(?:which|that)\s+X\s+(?:\w+\s+)?(?:sent|wrote|texted|messaged)\s+(?:back|about|on\s*[.,]|"
    r"on\s+to|to\s+(?:the\s+)?(?:agents?|police|officers?|detectives?|investigators?))",
    re.IGNORECASE,
)


def writers(text: str, quote: Span, parties: Sequence[Span]) -> dict[Span, str]:
    """The names that stand as the writer of the words quoted at `quote`, each with its form."""
    names = sorted(set(parties))
    start = max((m.end() for m in _SENTENCE_RE.finditer(text, 0, quote[0])), default=0)
    end = _SENTENCE_RE.search(text, quote[1])
    after = _bare(text, names, quote[1], end.start() if end else len(text))
    # of what follows, the quote's own clause: "(quote), and ORLOV never replied" denies nothing
    own = re.split(r",?\s+(?:and|but|while|although|though|so)\s", _unquoted(after))[0]
    if _DENIED_RE.search(_unquoted(text[start : quote[0]])) or _DENIED_RE.search(own):
        return {}
    if _RECEIVED_RE.match(after):
        return {}
    joined = _joins(text, names)
    forms: dict[Span, str] = {}
    for at in names:
        if form := _stands(text, quote, at, names, joined):
            forms[at] = form
    more = True
    while more:  # "sent by DIAZ and REYES", "DIAZ and REYES's message": they stand together
        more = False
        for a, b in joined:
            for x, y in ((a, b), (b, a)):
                if x in forms and y not in forms:
                    forms[y], more = "joined", True
    acted = "act" in forms.values()
    for a, b in joined:
        if a in forms and b in forms:
            forms[a] = forms[b] = "joined"
    # "DIAZ wrote (quote) from X", "(quote) was sent by DIAZ from X": X is the account DIAZ used
    by = {
        p
        for p, form in forms.items()
        if form == "from"
        and _BY_RE.search(text[: p[0]])
        and not any(x.search(text[: p[0]]) for x in (_USING_RE, _WROTE_FROM_RE, VIA_RE))
    }
    if acted or by:
        for p, form in forms.items():
            forms[p] = "account" if form == "from" and p not in by else form
    numbers = _numbers(text, names)
    for p, a in numbers.items():  # "a message from DIAZ at (212) 555-0199"
        if forms.get(a, "account") != "account":
            forms[p] = "account"
    for p in names:  # "DIAZ sent ORLOV (quote) from REYES's phone"
        if _THEIR_DEVICE_RE.match(text, p[1]) and (m := _ON_DEVICE_RE.search(text[: p[0]])):
            act = any((f == "act" and w[1] <= p[0]) or w in by for w, f in forms.items())
            if act and (p[0] > quote[1]) <= (not m.group(0).lower().startswith("on")):
                forms[p] = "account"
    if any(form not in ("account", "from") or p in by for p, form in forms.items()):
        for p in names:  # "DIAZ at (212) 555-0199 wrote", "(quote) was sent by DIAZ using X"
            if (p not in forms and _USING_RE.search(text[: p[0]])) or numbers.get(p) in forms:
                forms[p] = "account"
    return forms


# a full stop that ends a sentence: a capital or a mark follows, and no title or initial is before
_SENTENCE_RE = re.compile(
    r"(?<![A-Z])(?<!\b(?:Mr|Dr|Ms|Jr|Sr|No))(?<!\bMrs)[.?!][\"”]?\s+(?=[A-Z\"“])"
)


def _unquoted(words: str) -> str:
    return re.sub(r"[\"“][^\"“”]*[\"”]", " ", words)


def _numbers(text: str, names: Sequence[Span]) -> dict[Span, Span]:
    """Each phone number that stands right after a name as that person's: "DIAZ at (212) 555-0199",
    "DIAZ, phone number (212) 555-0199,". Not "after DIAZ called ORLOV, (212) 555-0199 wrote"."""
    out = {}
    for a, b in zip(names, names[1:], strict=False):
        gap = text[a[1] : b[0]]
        if re.match(r"[+(\d]", text[b[0] : b[1]]) and _NUMBER_GAP_RE.fullmatch(gap):
            if "," not in gap or text[b[1] : b[1] + 1] == ",":
                out[b] = a
    return out


def _joins(text: str, names: list[Span]) -> set[tuple[Span, Span]]:
    """The names next to each other that "and" joins, and the ones a list's commas join to them.
    Not in "DIAZ texted ORLOV and REYES wrote": ORLOV is written to, and REYES's clause is new."""
    joined: set[tuple[Span, Span]] = set()
    for i in range(len(names) - 1, 0, -1):
        b = names[i]
        act = _ACT_RE.search(text, b[1])
        acts = act and _BEFORE_ACT_RE.fullmatch(text[b[1] : act.start()])
        for a in names[max(0, i - 3) : i]:
            if a[1] > b[0] or (acts and _ACTED_ON_RE.search(text[: a[0]])):
                continue
            gap = text[a[1] : b[0]]
            listed = any(p == b for p, _ in joined)
            if _JOIN_RE.fullmatch(gap) or (listed and _COMMA_RE.fullmatch(gap)):
                joined.add((a, b))
    return joined


def _bare(text: str, names: Sequence[Span], start: int, end: int) -> str:
    """The words between two places, each party's name, and the marks around it, as X."""
    out, at = [], start
    for s, e in names:
        if s >= at and e <= end:
            before = text[at:s]
            out.append((before[:-1] if before[-1:] in _MARKS else before) + "X")
            m = _MARK_RE.match(text, e, end)
            at = m.end() if m and before[-1:] in _MARKS else e
    return "".join([*out, text[at:end]])


def _stands(
    text: str, quote: Span, at: Span, names: list[Span], joined: set[tuple[Span, Span]]
) -> str | None:
    if at[1] <= quote[0]:
        return _before(text, quote, at, names, joined)
    if at[0] >= quote[1]:
        return _after(text, quote, at, names)
    return None


def _before(
    text: str, quote: Span, at: Span, names: list[Span], joined: set[tuple[Span, Span]]
) -> str | None:
    s, e = at
    q0 = quote[0]
    if m := _THAT_SAID_RE.search(text[:q0]):
        of = re.search(rf"\b(?:from|by)\s+{_FROM_LEAD}$", text[:s], re.IGNORECASE)
        q0 = m.end(1) if m.end(1) > e or (of and m.end(1) == e) else q0  # "a text from DIAZ said"
    acts = [m.span() for m in _ACT_RE.finditer(text[:q0])]
    first = at
    for a, b in sorted(joined, reverse=True):
        first = a if b == first else first
    before = _bare(text, names, 0, s)
    opens = _OPENS_RE.search(_bare(text, names, 0, first[0]))
    if opens:
        lead = _lead(text, q0, acts)
        if acts and _CONTACT_RE.fullmatch(text[slice(*acts[-1])]):
            lead = None  # "DIAZ exchanged messages with ORLOV, (quote)" says nobody wrote it
        e = next((b[1] for b, a in _numbers(text, names).items() if a == at), e)
        if lead and lead[0] >= e and _BEFORE_ACT_RE.fullmatch(_bare(text, names, e, lead[0])):
            both = re.search(r"\([^()]*X", _bare(text, names, e, lead[0]))  # "DIAZ (REYES) wrote"
            if not (both and re.search(r"\(\s*[^\W\d]", text[e : lead[0]])) and _leads_to(
                text, quote, lead, q0, names
            ):
                return "act"
        elif (m := _USED_TO_RE.match(text, e)) and m.end() <= q0:
            if _leads_to(text, quote, (m.start(), m.end()), q0, names):
                return "act"
        if not acts and re.fullmatch(rf"{_CLOSE}{_ID}:\s*", text[e:q0]):
            return "colon"
        e = at[1]
    closed = _MARK_RE.match(text, e, q0)
    rest = _bare(text, names, closed.end() if closed else e, q0)
    acted = [m.group(0).lower() for m in _ACT_RE.finditer(rest)]
    if _OWNED_RE.match(text, e):
        lead = _lead(text, q0, acts)
        if opens and lead and lead[0] >= e and _WHICH_ACT_RE.fullmatch(text[slice(*lead)]):
            if _DEVICE_SENT_RE.fullmatch(_bare(text, names, e, lead[0])):  # "DIAZ's phone sent"
                return "act" if _leads_to(text, quote, lead, q0, names) else None
        if _OWNS_QUOTE_RE.fullmatch(text[e:q0]):
            return "owner"
        m = _OWNS_RE.match(text, e, q0)
        others = m and _FROM_ELSE_RE.match(_bare(text, names, m.end(), q0))
        # "DIAZ answered ORLOV's message, (quote)": may be either's words
        between = _bare(text, names, m.end(), q0) if m else ""
        others = others or _OWN_ANSWER_RE.search(between)
        others = others or re.search(r"\b(?:incoming|received)\b", rest, re.IGNORECASE)
        others = others or (between.strip() and any(_ANSWERED_RE.match(text, a) for a, _ in acts))
        if m and not others and not {*acted} - {"sent"} and not re.search(r"[\"“”;]", rest):
            return "owner"
        return None
    if re.search(r"[\"“”;]", rest):
        return None
    if _USING_RE.search(text[:s]):
        return "account"
    if acted or any(_ANSWERED_RE.match(text, a) for a, _ in acts):
        return None  # "DIAZ answered a message from ORLOV, (quote)": may be either's words
    if _MESSAGE_FROM_RE.search(before) or (acts and _WROTE_FROM_RE.search(before)):
        return "from"
    return None


def _lead(text: str, q0: int, acts: list[Span]) -> Span | None:
    """The act whose subject the quote is. "DIAZ texted ORLOV and asked (quote)": the first."""
    at = len(acts) - 1
    while at > 0 and _AND_THEN_RE.search(text[: acts[at][0]]):
        at -= 1
    return acts[at] if acts else None


def _leads_to(text: str, quote: Span, act: Span, q0: int, names: list[Span]) -> bool:
    """True when the words between the act and the quote make the quote the act's own words."""
    between = _bare(text, names, act[1], q0)
    if q0 != quote[0] and _AND_NOUN_RE.search(between):
        return False  # "DIAZ sent a photo and the message read (quote)"
    if m := _THAT_RE.search(between):
        if _IS_RE.match(text, quote[1]):
            return False  # "told agents that (quote) was REYES's message"
        between = between[: m.start()]
    if re.search(r"[\"“”]", between) or _OTHERS_WORDS_RE.search(between):
        return False
    return not _ANSWERS_RE.fullmatch(text[act[0] : act[1]] + between.rstrip(" ,:"))


def _after(text: str, quote: Span, at: Span, names: list[Span]) -> str | None:
    s, e = at
    q0, q1 = quote
    gap, lead = text[q1:s], text[:q0]
    said = _bare(text, names, q1, s)
    if re.search(r"[.;?!]\s|[\"“”]", said[:-1] if said[-1:] in _MARKS else said):
        return None
    if _OWNED_RE.match(text, e):
        device = _THEIR_DEVICE_RE.match(text, e)
        if (
            device
            and not re.match(r"[^.;]*\bby\b", text[device.end() :])
            and re.fullmatch(
                rf"[\s,]*(?:was|were)\s+{_SENT}\s+(?:to\s+X\s+)?from\s+", said, re.IGNORECASE
            )
        ):
            return "from"  # "(quote) was sent from DIAZ's phone"
        return "owner" if _WAS_RE.fullmatch(gap) and _THEIRS_RE.match(text, e) else None
    if _QUOTE_FROM_RE.fullmatch(_bare(text, names, q1, s)):
        return "from"
    last = text[q0 + 1 : q1 - 1][-1:]
    if _BY_ASKING_RE.search(lead) and _THEN_NAME_RE.fullmatch(_bare(text, names, q1, s)):
        return "after"
    which = _WHICH_RE.match(gap)
    lead = re.split(r"[.;?!]\s+(?=[A-Z\"“])", lead)[-1]
    if which and _ACT_RE.search(lead):
        return None  # "a friend sent (quote), which DIAZ sent on"
    if not which:
        if not _FREE_LEAD_RE.search(lead):
            return None
        if last == "." or _NOUN_LAST_RE.search(lead):
            return None  # "(quote)." ends the sentence; "the message (quote) asked DIAZ"
        if _WROTE_NAME_RE.fullmatch(gap):
            return "after"
        if last not in tuple(",?!") and not gap.startswith(","):
            return None
        if _ACT_NAME_RE.fullmatch(gap):
            return "after"
        if _ACT_RE.search(lead):
            return None
    if not _AT_ONCE_RE.fullmatch(gap[which.end() :] if which else gap):
        return None
    act = next((m for m in _ACT_RE.finditer(text, e)), None)
    if act is None or not _BEFORE_ACT_RE.fullmatch(text[e : act.start()]):
        return None
    if _CONTACT_RE.fullmatch(act.group(0)):
        return None
    if which and not _WHICH_ACT_RE.fullmatch(act.group(0)):
        return None  # "(quote), which DIAZ answered"
    rest = _bare(text, names, act.end(), len(text))
    rest = re.split(r"[.?!](?=\s)", rest)[0]  # "(quote)," DIAZ wrote. "OK," ORLOV replied.
    if not which and (re.search(r"[\"“]", rest) or _ASIDE_END_RE.match(rest)):
        return None  # "(quote)," DIAZ answered, "ok": and "(quote), DIAZ told agents, was from ..."
    return "after"

"""Whether a date a claim writes is the date of the act its checks test.

A date can belong to something else in the sentence: "after the date of June 2, 2026", "on the
phone seized on June 2, 2026", "in reply to the message of June 2, 2026", "wrote on Viber about a
delivery on June 2, 2026". Read as the act's own day, such a date passes a message of June 2 or
contradicts one of June 5, and neither is what the claim says. A list of words that move a date
always misses some, so the date is read from the allowed side (the overseer's rule, 2026-12-25):

- the words before it are only a time ("on", "at 9 p.m. on", "on the evening of", "between"), or
- they are a clause made of the words a claim says a message or a call with, names, numbers and
  quotes, which holds no word that sets the act before, after or beside the date.

Any other word leaves the date unread: no check tests it and the claim stays Unproven. The text is
the claim with its quoted words blanked, same length, so a message's own words never count.
"""

from __future__ import annotations

import re

from core.audit.touching_words import WEEKDAY, WHEN, WHEN_TAIL_RE

# a sentence ends at a stop that is not part of "9 a.m.", an initial or a short title
_SENTENCE_RE = re.compile(
    r"(?<!\b[a-z])(?<!\b(?:no|mr|ms|dr|st|jr|sr|vs))(?<!\bmrs)(?<!\bapprox)[.!?](?=\s)|[;:](?=\s)|\n",
    re.IGNORECASE,
)
_DAY_PART = (
    r"(?:(?:early|late|same|very)\s+)*\b(?:day|date|night|evening|morning|afternoon|"
    r"hours?|start|end|beginning|close|middle|course|month)\b"
)
_DAY_PART_RE = re.compile(rf"\b{_DAY_PART}\s*$", re.IGNORECASE)
# Words that set the act before, after or beside what follows them.
_ORDER = (
    r"(?:before|after|since|until|till|following|preceding|upon|(?:prior|subsequent|next|due|close)"
    r"\s+to|(?:up|leading)\s+to|as\s+of|by|once|because\s+of|despite|pending|ahead\s+of|"
    r"starting|beginning|commencing|dating|within|or)"
)
# such a word, and nothing but the date's own time words up to the date
_ORDER_END_RE = re.compile(
    rf"\b{_ORDER}\s+(?P<when>(?:(?:{WHEN}|{_DAY_PART})\s*)*)$", re.IGNORECASE
)
# "around the evening of", "about the date of": near the date, not on it
_NEAR_THE_DATE_RE = re.compile(
    rf"\b(?:about|around|approximately)\s+(?:the|of|on|that)\b"
    rf"(?P<when>(?:\s*(?:{WHEN}|{_DAY_PART}))*)\s*$",
    re.IGNORECASE,
)
_CLOCK_RE = re.compile(r"\d|noon|midnight", re.IGNORECASE)
# "before about 9 p.m.", never "ahead of the morning at 9 p.m."
_CLOCK_FIRST_RE = re.compile(r"(?:(?:about|approximately|around|at)\s+)*(?:\d|noon|midnight)")
# "After the raid, on June 2, 2026, REYES wrote": the date opens its own clause
_OWN_CLAUSE_RE = re.compile(r"\s*,\s*(?:on|at|in|between|from|during)\b", re.IGNORECASE)
_ORDER_RE = re.compile(
    r"\b(?:before|after|since|until|till|following|preceding|upon|(?:prior|subsequent|due)\s+to|"
    r"leading\s+up\s+to|as\s+of|by\s+the\s+time|once|because\s+of|despite|pending|"
    r"ahead\s+of|starting|beginning|commencing|dating)\b",
    re.IGNORECASE,
)
_NOUN = (
    r"(?:i?messages?|texts?|calls?|sms|mms|e-?mails?|voicemails?|chats?|conversations?|posts?|"
    r"photos?|pictures?|images?|videos?|links?|notes?|questions?|requests?|exchanges?|contacts?|"
    r"communications?|entry|entries|records?|attachments?|files?|pins?|locations?|recordings?)"
)
# "in reply to the message of June 2", "replied to REYES's text of June 2", "contrary to the June 2
# call": the date is the other message's
_REPLY_RE = re.compile(
    r"\b(?:in|with|as)\s+(?:an?\s+)?(?:reply|response|answer|reaction|regards?|reference|respect|"
    r"relation|connection)\s+(?:to|with)\b|\b(?:contrary|according|pursuant|thanks|similar|owing)\s+to\b|"
    r"\b(?:repl(?:y|ies|ied|ying)|respon(?:se|ses|d|ds|ded|ding)|answer(?:ed|ing|s)?|"
    r"react(?:ion|ed|ing)|referr(?:ed|ing)|refer(?:ence|s)|reference)\s+(?:to|with)\s+"
    rf"(?:[\w@.'\u2019-]+\s+){{0,5}}{_NOUN}\b",
    re.IGNORECASE,
)
_ACT = (
    r"(?:sent|send|sends|sending|wrote|writes?|writing|written|texted|texts|texting|called|calls|"
    r"calling|messaged|messages|messaging|e-?mailed|phoned|dialed|rang|received|receives?|"
    r"receiving|placed|placing|made|making|makes?|answered|exchanged?|exchanging|contacted|spoke|"
    r"spoken|talked|told|tells?|telling|asked|asks|asking|said|says|replied|responded|posted|"
    r"shared|forwarded|recorded|records|logged|logs|shows?|showed|holds?|contains?|had|has|have|"
    r"took\s+place|occurred|happened|arrived|came|communicated|corresponded|chatted|"
    r"initiated|completed|connected|left)"
)
_AUX = (
    r"(?:(?:was|were|is|are|been|be|being|had|has|have|did|do|does)\s+"
    r"(?:not\s+|never\s+)?(?:\w+ly\s+)?)"
)
_ACT_RE = re.compile(rf"\b(?P<aux>{_AUX})?(?P<act>{_ACT})\b", re.IGNORECASE)
# "forwarded the photo sent on June 2", "on the tablet received on June 2, REYES wrote": the date is
# the photo's and the tablet's. "The records hold a message received on June 2" has one act, and
# in "the message REYES sent on June 2" the one who acts stands right before the word.
_PART_RE = re.compile(
    r"(?:sent|written|received|placed|made|posted|shared|forwarded|recorded|logged|exchanged|left|"
    r"called|contacted|texted|messaged|answered|phoned|dialed|told|asked)$",
    re.IGNORECASE,
)
_NO_OBJECT_RE = re.compile(r"\s*(?:$|(?:by|from|to|with|on|via|over|at|in)\b)", re.IGNORECASE)
_ACTOR_BEFORE_RE = re.compile(
    r"(?:\b(?:he|she|they|it|who|which|that|and|then|also|first|last)|\b(?-i:[A-Z])[\w.'\u2019-]*|\d|"
    r"@[\w.]+|\s{3}|\b\w+ly)\s*$",
    re.IGNORECASE,
)
_THE_RECORD_RE = re.compile(rf"\s*,\s*(?:the|this|that|his|her|their)\s+(?:\w+\s+)?{_NOUN}\b", re.I)
_NO_ACT_RE = re.compile(
    r"(?:calls|texts|messages|exchange|exchanges|records?|recorded|logs?|logged|shows?|showed|"
    r"holds?|contains?|had|has|have)$",
    re.IGNORECASE,
)
_SAME_RECORD_RE = re.compile(
    rf"\b(?:in|by|via|with|through|using|is|was|of|no|any)\s+(?:[\w'\u2019-]+\s+){{0,4}}?{_NOUN}\s*$",
    re.IGNORECASE,
)
_WHO_RE = re.compile(rf"\bwho(?:m)?\s+(?:\w+ly\s+)?{_AUX}?{_ACT}\b", re.IGNORECASE)
_MAIN_ACT_RE = re.compile(
    rf"\s*,?\s*(?:\w+ly\s+)?(?:(?:had|has|then|also|later)\s+)*{_ACT}\b", re.IGNORECASE
)
# The words a claim says a message or a call with. Every other word in lower case between the act
# and the date is one code does not read.
_PLAIN = frozenset(
    """
    a an the this that these those his her their its he she they it him them who whom whose which
    himself herself one's
    and or but nor both each all any no none not never neither either only also again then when
    while where
    to from with via over by on in at of for as into onto unto toward through using between among
    within
    was were is are be been being did do does had has have
    about approximately around roughly nearly almost exactly just
    first second third last next final earliest latest sole single
    one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen
    sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty dozen several multiple many
    few some other another additional further more total least most than
    once twice time times repeatedly briefly personally directly separately together jointly
    successfully immediately shortly promptly quickly
    message messages text texts texting sms mms imessage imessages email emails e-mail e-mails
    call calls caller callee phone phones telephone cellphone cell mobile device devices number
    numbers contact contacts communication communications conversation conversations chat chats
    thread threads exchange exchanges session sessions voicemail voicemails recording recordings
    video videos voice audio photo photos picture pictures image images attachment attachments
    file files link links note notes post posts sticker stickers gif gifs emoji emojis reaction
    pin location address question questions answer answers reply replies response responses request
    requests word words phrase line lines greeting welcome verification registration code codes
    group groups channel server service account accounts user users username handle name
    names display id ids identifier profile app application apps record records log logs entry
    entries report reports extraction data history kind sort type
    incoming outgoing inbound outbound missed unanswered answered received sent placed made written
    recorded logged declined rejected direct private encrypted cellular short whole full same
    brief long lasting lasted length duration
    sending wrote write writes writing send sends called calling texted messaged messaging emailed
    phoned dialed rang rung receive receives receiving place placing make making answer answering
    exchanged exchanging spoke spoken talked talking told tell tells telling asked ask asks asking
    said say says saying stated states stating read reads reading replied replying responded
    responding posted posting shared sharing forwarded forwarding contacted contacting
    communicate communicated communicating corresponded chatted chatting reached
    tried attempted attempt attempts
    show shows showed shown hold holds held contain contains containing list lists listed reflect
    reflects took take take takes place occurred occur happened happen arrived came
    ended completed initiated connected left leave
    displayed back map dropped identified known saved stored labeled labelled titled named
    registered associated belonging assigned under
    minute minutes second seconds hour hours half
    morning evening afternoon night day date noon midnight early late
    sender recipient recipients party parties participant participants someone somebody anyone
    person people user's
    whatsapp signal telegram viber skype facetime instagram snapchat messenger facebook line wickr
    discord groupme threema teams wechat kik
    there whatsoever ever
    """.split()
)
_WORD_RE = re.compile(r"[^\s,()\[\]\"\u201c\u201d]+")
# a capital that starts the sentence is a name only when it is not an act: "Arrested on June 2,"
_PARTICIPLE_RE = re.compile(
    r"(?:\w{2,}(?:ed|ing)|born|held|seen|caught|found|taken|shot|out|stolen|broken|driven|given|shown|"
    r"written|hidden|beaten)$",
    re.IGNORECASE,
)
# "On June 2, 2026, REYES was arrested and days later wrote ...": the act came on another day
_OTHER_DAY_RE = re.compile(
    r"\b(?:(?:\w+\s+)?(?:days?|nights?|weeks?|weekends?|months?|years?)\s+(?:later|after(?:wards?)?|"
    r"thereafter|earlier|prior)|subsequently|eventually|"
    r"(?:the\s+)?(?:next|following|previous|prior|preceding)\s+"
    r"(?:day|night|morning|evening|afternoon|week|weekend|month|year)|"
    r"(?:in|over|during|for)\s+the\s+(?:days?|weeks?|months?)\s+(?:after|before|that|following))\b|"
    # "later" alone: right before the act ("and later wrote"), or closing the sentence
    rf"(?<!moments )(?<!minutes )(?<!minute )(?<!hours )(?<!hour )(?<!seconds )\blater"
    rf"(?:\s+(?:\w+ly\s+)?{_ACT}\b|\s*$)",
    re.IGNORECASE,
)
_ONLY_WHEN_RE = re.compile(rf"(?:\s*{WHEN})*\s*", re.IGNORECASE)
# "About three minutes later, at 2:49 p.m. on ..."
_MINUTES_LATER_RE = re.compile(
    r"(?:(?:about|approximately|around|roughly|some|just|only|less\s+than)\s+)*(?:[\w-]+\s+){0,3}"
    r"(?:seconds?|minutes?|hours?|moments?)\s+(?:later|after(?:wards?)?|thereafter)\s*,?\s*$|"
    r"(?:shortly|soon)\s+(?:after(?:wards?)?|thereafter)\s*,?\s*$",
    re.IGNORECASE,
)


# a clause that opens by setting its act beside another: "near the date of", "about their contact"
_OPENS_BESIDE_RE = re.compile(
    r"\s*(?:near|amid(?:st)?|around|about|besides?|beyond|past|towards?|against|like|unlike|"
    r"instead\s+of|outside|over|by(?!\s+\w+ing\b))\b",
    re.IGNORECASE,
)


# "Close to a call on June 2", "Weeks from the raid": a capital that opens the sentence and leads
# into other words is no name, and unless it is a plain word it sets the act beside the date
_LEADS_ON_RE = re.compile(
    r"\s*([A-Z][a-z]+)\s+(?:to|from|of|for|the|an?|on|in|at|by|with|when|where|as|that|than|about|into|"
    r"over|between|against|his|her|their|its)\b"
)
_MAY_OPEN_RE = re.compile(
    rf"(?:on|in|at|by|with|during|between|when|while|this|that|all|both|each|any|no|none|one|some|several|"
    rf"many|most|contact|two|three|sent|received|written|placed|made|posted|{_NOUN}|whatsapp|signal|"
    rf"telegram|viber|skype|facetime|instagram|messenger|snapchat)$",
    re.IGNORECASE,
)
# "From 9 p.m. to 11 p.m. on May 2"
_FROM_TO_RE = re.compile(
    rf"\s*From\s+(?:{WHEN}\s*)+(?:to|until|till|through|and)\s+(?:{WHEN}\s*)+$"
)
# "From the June 2, 2026 call"; "For the day of June 2, 2026, the log shows no calls" is the date
_FROM_IT_RE = re.compile(r"\s*(?:From|For|As|Through|Within|Among|Under|Up|To)\b")


def _unread_word(words: str, *, starts: bool) -> str | None:
    """The first word that is neither plain, nor a name, a number or a handle."""
    for i, m in enumerate(_WORD_RE.finditer(words)):
        w = m.group(0).strip(".;:!?'\u2019-\u2013\u2014/&*").replace("\u2019", "'")
        if not w or not any(c.isalpha() for c in w):
            continue
        low = w.casefold()
        stem = low.removesuffix("'s")
        if stem in _PLAIN or low in _PLAIN:
            continue
        if w[0].isupper() or any(c.isupper() for c in w):
            if not (starts and i == 0 and w[1:].islower() and _PARTICIPLE_RE.fullmatch(w)):
                continue
        elif re.search(r"[\d@_+./]", w):
            continue  # a handle, an address, "7:58"
        elif re.fullmatch(r"[a-z]+-[a-z]+", low) and all(p in _PLAIN for p in low.split("-")):
            continue
        return w
    return None


_FOR_THE_DAY_RE = re.compile(rf"\s*For\s+(?:the\s+)?(?:(?:whole|entire)\s+)?{_DAY_PART}\s+of\s+$")


def _opens_beside(lead: str, *, a_range: bool) -> bool:
    if _FROM_IT_RE.match(lead) or re.match(r"\s*(?:Starting|Beginning|Commencing)\b", lead):
        return not (a_range or _FOR_THE_DAY_RE.match(lead) or _FROM_TO_RE.match(lead))
    m = _LEADS_ON_RE.match(lead)
    return m is not None and _MAY_OPEN_RE.match(m[1]) is None


# "Although Owner called DIAZ on June 2, REYES wrote": the date is in one clause with its own
# act and the next clause has another. "In a message REYES sent on June 2, he wrote" and "When
# Owner called on June 2, REYES answered" say one time for both.
_NEW_CLAUSE_RE = re.compile(
    r"\s*,\s*(?:(?-i:[A-Z@(])|\d|\s{3}|(?:he|she|they|it|the|an?|his|her|their|this|that|another|"
    r"someone|no|one|two)\b)",
    re.IGNORECASE,
)
_ONE_TIME_RE = re.compile(
    r"\s*(?:in|by|via|during|on|with|through|using|when|while)\b", re.IGNORECASE
)


# what may stand before the "before" of a time: "shortly before 9 p.m. on", "on or before"
_BEFORE_AN_ORDER_RE = re.compile(
    r"\b(?:shortly|just|right|or|and|on|until|sometime|soon|any\s*time)\s*$", re.IGNORECASE
)


def _short(words: str) -> str:
    return " ".join(words.split()[-6:])


def another_acts_date(
    text: str, start: int, end: int, *, open_end: bool = False, ranged: bool = False
) -> str | None:
    """The words that make the date at [start, end) another act's, or one beside which the claim's
    act falls, or None when it is the date of the clause it stands in. `open_end` is a range the
    claim leaves open ("before March 3"), whose own "before" is read elsewhere;
    `ranged` one it writes with both ends ("beginning on March 18 and ending on March 22")."""
    begin = 0
    for m in _SENTENCE_RE.finditer(text, 0, start):
        begin = m.end()
    lead = text[begin:start]
    core = lead
    near = _NEAR_THE_DATE_RE.search(lead)
    if near is not None and not _CLOCK_FIRST_RE.match(near["when"].strip().casefold()):
        return _short(lead)
    # "after 9 a.m. and before 5 p.m. on March 7": each such word and its own clock time
    while (order := _ORDER_END_RE.search(core)) is not None:
        when = re.sub(rf"{WEEKDAY}|,", " ", order["when"].casefold())
        when = " ".join(when.split())
        clock = _CLOCK_FIRST_RE.match(when)
        begins = ranged and re.match(r"(?:starting|beginning|commencing)\b", order.group(0), re.I)
        if re.match(r"(?:close|next|within|or)\b", order.group(0), re.I):
            return _short(lead)  # "close to 9 p.m.", "within an hour of 9 p.m."
        if not (clock or ((open_end or begins) and when in ("", "on"))):
            return _short(lead)
        core = _BEFORE_AN_ORDER_RE.sub("", core[: order.start()].rstrip()) + " "
    while True:
        cut = core
        if (tail := WHEN_TAIL_RE.search(cut)) is not None:
            cut = cut[: tail.start()]
        if (part := _DAY_PART_RE.search(cut)) is not None and cut != core:
            cut = cut[: part.start()]
        if cut == core:
            break
        core = cut
    core = _MINUTES_LATER_RE.sub("", core.rstrip())
    # the clause the date stands in: after the last comma, and before it too while what follows
    # the comma is a name alone ("after his arrest in Miami, Florida on June 2")
    after_comma = bool(re.search(r",\s*(?:and|but|then|\s)*$", core)) or not core.strip()
    parts = core.split(",")
    clause = parts.pop()
    while parts and clause.strip() and not after_comma and not re.search(r"\b[a-z]{2,}\b", clause):
        clause = f"{parts.pop()},{clause}"
    rest_end = next((m.start() for m in _SENTENCE_RE.finditer(text, end)), len(text))
    rest = text[end:rest_end]
    # "On June 1, 2026, at 9 p.m., two days after the raid,": only where the date falls
    if (m := _OTHER_DAY_RE.search(rest)) is not None and not (
        rest[: m.start()].rstrip().endswith(",") and _ONLY_WHEN_RE.fullmatch(rest[: m.start()])
    ):
        return " ".join(m.group(0).split())
    # with the words before the date itself: "from the June 2, 2026 call"
    opens = begin == start - len(lead) and not parts
    own_clause = _OWN_CLAUSE_RE.match(lead[len(core) :]) is not None
    if opens and not own_clause and _opens_beside(lead, a_range=ranged or open_end):
        return _short(lead)
    acts_after = [a for a in _ACT_RE.finditer(rest) if not _NO_ACT_RE.match(a["act"])]
    if not clause.strip() or (acts_after and own_clause):
        return None
    if (m := _ORDER_RE.search(clause)) is not None and not re.match(
        r"\s*(?:(?:about|approximately|around)\s+)?(?:\d|noon|midnight)", clause[m.end() :], re.I
    ):
        return _short(clause)
    # with the words before the date itself: "in reply to the June 2, 2026 message"
    if _REPLY_RE.search(clause + lead[len(core) :]) or _OPENS_BESIDE_RE.match(clause):
        return _short(clause)
    if _WHO_RE.search(clause) and _MAIN_ACT_RE.match(rest):
        return _short(clause)
    acts = list(_ACT_RE.finditer(clause))
    if (
        any(not _NO_ACT_RE.match(a["act"]) for a in acts)
        and acts_after
        and _NEW_CLAUSE_RE.match(rest)
        and not _ONE_TIME_RE.match(clause)
        and not _THE_RECORD_RE.match(rest)
    ):
        return _short(clause)
    if acts:
        last = acts[-1]
        before = clause[: last.start()]
        others = [a for a in acts[:-1] if not _NO_ACT_RE.match(a["act"])]
        if (
            last["aux"] is None
            and _PART_RE.match(last["act"])
            and _NO_OBJECT_RE.match(clause[last.end() :])
            and (others or (acts_after and not _THE_RECORD_RE.match(rest)))
            and not _ACTOR_BEFORE_RE.search(before)
            and not _SAME_RECORD_RE.search(before)
        ):
            return _short(clause)
        clause = clause[last.end() :]
        return _unread_word(clause, starts=False)
    return _unread_word(clause, starts=opens)

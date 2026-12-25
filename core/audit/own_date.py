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

from core.audit import one_act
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
# "during January 22-23", "in the period from January 22 to January 23": the date's own words only
# where nothing else stands between them and the date ("during the trip of June 2")
_DURING_RE = re.compile(
    r"\b(?:(?:during|throughout)|(?:during|throughout|in|over|for|within)\s+the\s+"
    r"(?:(?:whole|entire|same)\s+)?period(?:\s+(?:from|of|between))?)\s*$",
    re.IGNORECASE,
)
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
    there whatsoever means ever inclusive local zone pt et ct mt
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


_WHOSE_RE = re.compile(r"\b(?:that|which|who|whom|whose|where)\b", re.IGNORECASE)
# "used the TARGET PHONE to send", "used WhatsApp to send"
_USED_TO_RE = re.compile(
    r"\bused\s+(?:(?:the|an?|his|her|their|its)\s+(?:[\w-]+\s+){1,4}|(?-i:[A-Z])[\w-]*\s+(?:[\w-]+\s+){0,2})"
    r"(?:$|(?=to\s+(?:send|text|call|message|phone|write|contact)\b))",
    re.IGNORECASE,
)
_DATED_BY_RE = re.compile(
    rf"\b(?!dated\b)\w+(?:ed|own|ught|und|aken)\s+(?:{WHEN}\s*)*$", re.IGNORECASE
)
_TOPIC_RE = re.compile(
    r"\b(?:about|regarding|concerning|over)\s+(?:(?:the|an?|his|her|their|its|what|how|why|when|"
    r"that|this|these|those|it|them|him)\b|\w+ing\b)|"
    # "wrote (quote) for a call on June 2", never "called for a minute on June 2"
    r"\bfor\s+(?:the|an?|his|her|their|its|that|this|another)\s+(?!(?:\w+\s+)?(?:seconds?|minutes?|"
    r"hours?|half|total|duration)\b)\w+",
    re.IGNORECASE,
)

# "about Court", "regarding Trial", "for Trial": the topic, whatever its first letter. Never "about
# 9 p.m." or "about two minutes", nor "for REYES", whom a voicemail was left for.
_NUMBER = (
    r"(?:\d|noon|midnight|an?\s+(?:hour|minute|second)|half|one|two|three|four|five|six|seven|eight|"
    r"nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty)\b"
)
_ABOUT_A_NAME_RE = re.compile(
    rf"\b(?:(?i:about)\s+(?!\s*(?i:{_NUMBER}|\d))|(?i:regarding|concerning|re)\s+)[A-Z(]|"
    r"\b(?i:over|for|on|with|of|at)\s+(?!(?:Item|Phone|WhatsApp|Signal|Telegram|Viber|Skype|FaceTime|"
    r"Instagram|Snapchat|Messenger|Facebook|Wickr|Discord|Threema|Monday|Tuesday|Wednesday|"
    r"Thursday|Friday|Saturday|Sunday)\b)"
    r"(?i:court|trial|hearing|sentencing|arraignment|bail|bond|probation|parole|jury|christmas|"
    r"thanksgiving|easter|halloween|graduation|school|church|work|bible|surgery|deposition)\b"
)
# "sent DIAZ the photo of June 2", "sent DIAZ ORLOV's June 2 message": the date is the sent
# thing's. In "wrote (quote) in a message of June 2" and "made the June 2 call" it is the act's.
_THING = (
    rf"(?:{_NOUN}|screenshots?|screen\s+shots?|clips?|documents?|receipts?|invoices?|letters?|lists?|"
    r"memes?|gifs?|stickers?|articles?|statements?|reports?|addresses|address|codes?|threads?)"
)
_THING_OF_RE = re.compile(
    rf"\b(?:{_THING}\s+(?:(?:on|via|over|by|to|from)\s+[\w-]+\s+)?from|"
    rf"(?:[\w'\u2019-]+\s+){{1,2}}?(?<!day\s)(?<!date\s)(?<!morning\s)(?<!afternoon\s)(?<!evening\s)"
    rf"(?<!night\s)(?<!hours\s)(?<!month\s)(?:of|dated))\s+(?>{WHEN}\s*)*+$",
    re.IGNORECASE,
)
_ITS_THING_RE = re.compile(
    r"\s+(?!(?:to|from|on|at|by|with|via|in|and|or|but|over|using|between|through|for|during|"
    rf"while|when|as|local|time|{WHEN})\b)(?:[\w-]+(?:\s+|\b)){{1,4}}",
    re.IGNORECASE,
)
_ITS_LEAD_RE = re.compile(r"(?:\b(?:the|an?|his|her|their|its|this|that)|['\u2019]s?)\s+$", re.I)
_THE_ACTS_THING_RE = re.compile(
    rf"\b(?:in|by|via|through|during)\s+(?:the|an?|one|his|her|their|this|that)\s+(?:[\w-]+\s+){{0,3}}?"
    rf"(?:{_NOUN}\s+(?:of|from|dated)\s+(?>{WHEN}\s*)*+)?$",
    re.IGNORECASE,
)
# "sent DIAZ a WhatsApp message dated June 2", "by text message of June 2": never "forwarded a
# message dated June 2", whose date is the older message's
_A_NEW_ONE_RE = re.compile(
    rf"\b(?:an?|by|via)\s+(?:[\w-]+\s+){{0,2}}?(?:messages?|texts?|sms|i?messages?)\s+"
    rf"(?:(?:to|from)\s+[\w-]+\s*,?\s*)?,?\s*(?:of|dated)\s+(?>{WHEN}\s*)*+$",
    re.IGNORECASE,
)
_SENT_NEW_RE = re.compile(
    r"\b(?:sent|sending|wrote|writing|texted|messaged|received|receiving|got|said|told|asked|"
    r"replied|responded)\s*$",
    re.IGNORECASE,
)
_A_CALL_RE = re.compile(r"\b(?:calls?|conversations?|voicemails?)\b", re.IGNORECASE)
_PLACES_A_CALL_RE = re.compile(
    r"\b(?:placed|placing|made|makes|making|initiated|answered|received|had|missed|declined|"
    r"rejected|ignored|completed|left)\s*$",
    re.IGNORECASE,
)


def _of_a_thing(sentence: str, last: int, start: int, end: int, ranged: bool) -> str | None:
    """The thing sent, received or answered whose date stands at [start, end), after the act that
    ends at `last`."""
    between, rest = sentence[last:start], sentence[end:]
    of = _THING_OF_RE.search(between)
    if of is not None and ranged and re.search(r"\bfrom\s", of.group(0), re.IGNORECASE):
        of = None  # "exchanged messages from June 2 to June 9"
    its = _ITS_THING_RE.match(rest) if of is None and _is_its_lead(between) else None
    if of is None and its is None:
        return None
    if _THE_ACTS_THING_RE.search(between) is not None:
        return None
    new = _A_NEW_ONE_RE.search(between)
    if new is not None and _SENT_NEW_RE.search(sentence[:last]):
        # never "sent DIAZ a photo of a text dated June 2"
        before = between[: new.start()]
        if re.search(rf"\b(?:{_THING}|with|of|about)\b", before, re.IGNORECASE) is None:
            return None
    thing = of.group(0) if of is not None else its.group(0)  # type: ignore[union-attr]
    if _A_CALL_RE.search(thing) and _PLACES_A_CALL_RE.search(sentence[:last]):
        return None
    return " ".join(thing.split())


def _is_its_lead(between: str) -> bool:
    """Whether the words before the date make it a word for the noun after it: "the June 2 photo",
    "sent DIAZ June 2 photos", never "on June 2"."""
    return _ITS_LEAD_RE.search(between) is not None or _LED_TO_RE.search(between) is None


# a word that starts something new between the act and the date
_JOINS_RE = re.compile(
    r"\b(?:and|then|but|as|so|yet|while|when|where|because|though|although|whereas|until)\b|;",
    re.IGNORECASE,
)
# "between REYES and DIAZ", "at 9:05 and 9:10 p.m.", "after 9 a.m. and before 5 p.m."
_BOTH_ENDS_RE = re.compile(
    r"\b(?:between|both)\b[^;]*?\band\b|"
    r"\b(?:and|or)\s+(?:(?:at|before|after|about|approximately|around|by|until)\s+)*"
    r"\d{1,2}(?::\d{2}){0,2}\s*[ap]\.?m\b",
    re.IGNORECASE,
)
# "on March 12, 2026, two days after the seizure.", "On March 21, 2026, the day after the raid,
# REYES wrote": where the date falls, closed by a comma or the end of the sentence
_FALLS_RE = re.compile(
    r"^\s*,\s*(?:(?:about\s+)?[\w-]+\s+(?:hours?|days?|weeks?|months?)|the\s+(?:very\s+)?"
    r"(?:day|night|morning|evening|afternoon))\s+(?:after|before|of)\s+"
    r"(?:[Tt]he|his|her|their|[A-Z][\w-]*['\u2019]s)\s+[\w-]+\s*(?:,|\.?\s*$)"
)
# "On March 18, 2026, later that evening, PETROV called": never "that night" or "minutes later",
# which may be past midnight
_LATER_THAT_DAY_RE = re.compile(
    r"^\s*,\s*later\s+that\s+(?:same\s+)?(?:day|morning|afternoon|evening)\s*,", re.IGNORECASE
)
_ONLY_THE_TIME_RE = re.compile(rf"\s*(?>(?:dated\b|{WHEN}|\.)\s*)*+", re.IGNORECASE)
# "That day, June 2, 2026,", "On Thanksgiving morning, November 26, 2026,"
_THAT_DAY_RE = re.compile(
    rf"\s*(?:(?:on\s+)?that\s+(?:same\s+)?(?:{_DAY_PART})|on\s+(?:(?:christmas|thanksgiving|easter|"
    rf"halloween|independence|labor|memorial|valentine['\u2019]s|new\s+year['\u2019]s|the)\s*)+"
    rf"(?:eve\s*)?(?:{_DAY_PART})?)\s*,\s*",
    re.IGNORECASE,
)
_HEADS_RE = re.compile(
    rf"\s*(?:,?\s*{WHEN})*\s*\)?\s*(?::(?!\d)|[\u2013\u2014]|-(?=\s))", re.IGNORECASE
)


def _of_a_cite(sentence: str, start: int, end: int, act_before: bool) -> str | None:
    """The words of a cite that holds the date: "(Exhibit 4, June 2, 2026)". A date in brackets
    is the act's only right after it and with nothing but the time beside it."""
    opened, depth = -1, 0
    for i in range(start - 1, -1, -1):
        if sentence[i] in ")]":
            depth += 1
        elif sentence[i] in "([":
            if not depth:
                opened = i
                break
            depth -= 1
    if opened < 0:
        return None
    closed = re.search(r"[)\]]", sentence[end:])
    inside = sentence[opened + 1 : start]
    after = sentence[end : end + closed.start()] if closed else sentence[end:]
    if not act_before:
        return "(" + " ".join(inside.split())
    for words in (inside, after):
        if not _ONLY_THE_TIME_RE.fullmatch(words):
            return _short(words) or "("
    return None


_NOTES_OF_RE = re.compile(
    rf"(?<!\bday)(?<!\bdate)(?<!\bmorning)(?<!\bafternoon)(?<!\bevening)(?<!\bnight)(?<!\bhours)"
    rf"\s+(?:of|dated|from)\s+(?>{WHEN}\s*)*+$",
    re.IGNORECASE,
)
# "Notes for the day of June 2, 2026, REYES called"
_NOTES_FOR_RE = re.compile(
    rf"\w\s+(?:for|on|about)\s+the\s+(?:{_DAY_PART})\s+of\s+(?>{WHEN}\s*)*+$", re.IGNORECASE
)
_IN_ONE_RE = re.compile(
    rf"\s*in\s+(?:an?|the|one)\s+(?:[\w-]+\s+){{0,3}}?{_NOUN}\s+(?:of|dated|from)\b", re.IGNORECASE
)
# "During the period from June 2 to June 9, 2026, REYES called": nothing but the time
_THE_PERIOD_RE = re.compile(
    r"\s*(?:during|in|within|throughout|for)\s+the\s+(?:(?:entire|whole|same|time)\s+)*"
    r"(?:period\s+(?:of|from|between)|month\s+of)\s+$",
    re.IGNORECASE,
)
_A_LEAD_RE = re.compile(r"\b(?:on|at|in|of|from|between|during)\b", re.IGNORECASE)
# "on June 2", "at 9 p.m. on Tuesday, June 2", "the June 2 call", "REYES's June 2 message"
_LED_TO_RE = re.compile(
    rf"(?:\b(?:on|at|in|of|from|to|between|and|during|within|throughout|through|over|since|until|till|"
    rf"before|after|by|for|around|about|dated|the|an?|his|her|their|its|this|that)|['\u2019]s?)\s+"
    rf"(?>{WHEN}\s*)*+$",
    re.IGNORECASE,
)


def _of_a_heading(text: str, begin: int, start: int, end: int) -> str | None:
    """The words before the date in a heading the act follows: "Report, June 2, 2026: REYES
    wrote". Such a date is the act's when it is all the heading holds; any other must be led to
    by a word of its own sentence, which then tells the act too."""
    lead = text[begin:start]
    if _ONLY_THE_TIME_RE.fullmatch(lead) or _THAT_DAY_RE.fullmatch(lead):
        # "Report; June 2, 2026, REYES wrote"
        before = text[:begin].rstrip()
        led = not before or before.endswith(".") or _A_LEAD_RE.search(lead)
        return None if led else _short(before)
    # "Lab notes of June 2, 2026, REYES wrote", never "On the evening of June 2, 2026, REYES wrote"
    notes = re.match(r"\s*,", text[end:]) is not None and _NOTES_OF_RE.search(lead) is not None
    notes = notes and _IN_ONE_RE.match(lead) is None and _THE_PERIOD_RE.fullmatch(lead) is None
    notes = notes or _NOTES_FOR_RE.search(lead) is not None
    if notes or _HEADS_RE.match(text, end) or _LED_TO_RE.search(lead) is None:
        return _short(lead) or "the date"
    return None


# "REYES's June 2, 2026 iMessage, (quote), told DIAZ that he was busy": the date is the quoted
# message's, and what stands after "that" is what it told
_ITS_TOLD_RE = re.compile(
    rf"\s+(?:[\w-]+\s+)?{_NOUN}\b(?:(?!\s{{3}})[^.;])*\s{{3,}}\s*,?\s*told\s+[\w-]+\s+that\b"
    r"(?=(?:(?!\s{3})[^.;])*\.?\s*$)",
    re.IGNORECASE,
)


# "sent DIAZ a picture he took on June 2", "forwarded a text he received on June 2": when the
# thing was made or got, not when it was sent
_GOT_BEFORE_RE = re.compile(
    r"\b(?:sen[dt]|sends|sending|forward\w*|shar(?:e|es|ed|ing)|post(?:s|ed|ing)?|text(?:s|ed|ing)?|"
    rf"messag(?:es|ed|ing)|wrote|told)\b[^.;]*?\b(?:an?|the|his|her|their|its|this|that|two|some)\s+"
    rf"(?:[\w-]+\s+){{0,3}}?{_NOUN}\s+(?:(?:that|which)\s+)?(?:he|she|they|it|(?-i:[A-Z])[\w.-]*)\s+"
    r"(?:(?:had|has|have|once|first|also)\s+)*(?:took|taken|got|gotten|received|saw|seen)\b",
    re.IGNORECASE,
)


def another_acts_date(
    text: str, start: int, end: int, *, open_end: bool = False, ranged: bool = False
) -> str | None:
    """The words that make the date at [start, end) another act's, or one beside which the claim's
    act falls, or None when it is the date of the one act the claim tells. `open_end` is a range
    the claim leaves open ("before March 3"), whose own "before" is read elsewhere;
    `ranged` one it writes with both ends ("beginning on March 18 and ending on March 22")."""
    if (told := _ITS_TOLD_RE.match(text, end)) is not None:
        text = text[: told.end()]
    if (other := _before_the_date(text, start, end, open_end=open_end, ranged=ranged)) is not None:
        return other
    begin = max((m.end() for m in _SENTENCE_RE.finditer(text, 0, start)), default=0)
    stop = next((m.start() for m in _SENTENCE_RE.finditer(text, end)), len(text))
    if (other := one_act.second_act(text, begin, stop)) is not None:
        return other
    sentence = text[begin:stop]
    act, act_before = one_act.first_act_after(sentence, end - begin)
    if (cite := _of_a_cite(sentence, start - begin, end - begin, act_before)) is not None:
        return cite
    if act_before:
        # "wrote (quote) about the call on June 2"
        last = one_act.last_act_before(sentence, start - begin)
        # "wrote (quote) to the number saved on June 2"
        if (part := _DATED_BY_RE.search(sentence, last, start - begin)) is not None:
            return part.group(0).split()[0]
        if _GOT_BEFORE_RE.search(sentence, 0, start - begin) is not None:
            return _short(sentence[: start - begin])
        between = sentence[last : start - begin]
        if (topic := _TOPIC_RE.search(between) or _ABOUT_A_NAME_RE.search(between)) is not None:
            return " ".join(topic.group(0).split())
        # "called DIAZ for June 2"
        if (meant := re.search(rf"\bfor\s+(?>{WHEN}\s*)*+$", between, re.IGNORECASE)) is not None:
            return meant.group(0).strip()
        thing = _of_a_thing(sentence, last, start - begin, end - begin, ranged)
        if thing is not None:
            return thing
        # "wrote (quote), and on June 2 was in Miami", "wrote (quote), then on June 2 went silent"
        if (joined := _JOINS_RE.search(_BOTH_ENDS_RE.sub(" ", between))) is not None:
            return joined.group(0)
        after = _FALLS_RE.sub(" ", sentence[end - begin :])
        return _unread_word(after, starts=False)
    if (heading := _of_a_heading(text, begin, start, end)) is not None:
        return heading
    # "Lab notes of June 2, 2026. REYES wrote": no act in the date's own sentence, unless it is a
    # heading of the date alone ("June 2, 2026: REYES wrote")
    alone = text[stop : stop + 1] == ":" and not _ONLY_THE_TIME_RE.sub("", text[:start], count=1)
    elsewhere = text[:begin] + " " * (stop - begin) + text[stop:]
    if act == len(sentence) and not alone and one_act.first_act_after(elsewhere, 0)[0] < len(text):
        return _short(sentence)
    # "On June 2, 2026, the lab found that REYES wrote": the words up to the act, as those before
    between = sentence[end - begin : act]
    between = _FALLS_RE.sub(" ", _USED_TO_RE.sub(" ", between))
    between = _LATER_THAT_DAY_RE.sub(" ", between)
    if (whose := _WHOSE_RE.search(between)) is not None:
        return whose.group(0)
    return _unread_word(between, starts=False)


def _before_the_date(
    text: str, start: int, end: int, *, open_end: bool, ranged: bool
) -> str | None:
    """What stands before the date, or beside it, that makes it no date of the claim's act."""
    begin = 0
    for m in _SENTENCE_RE.finditer(text, 0, start):
        begin = m.end()
    lead = text[begin:start]
    core = _DURING_RE.sub("", lead)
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
        # "sent DIAZ a message dated June 2": whose date it is, `_of_a_thing` reads
        clause = re.sub(r"\bdated\s*$", "", clause[last.end() :])
        return _unread_word(clause, starts=False)
    return _unread_word(_USED_TO_RE.sub(" ", clause), starts=opens)

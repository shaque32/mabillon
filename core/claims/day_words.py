"""Do the words of a sentence let its day be taken from elsewhere? Asked by core/claims/days.py.

A list of the wordings that move a day ("on the eve of that call") or loosen it ("possibly on May
4", "usually at 11:02 a.m.") always lacks the next one. So this turns it round. Words of time and
of doubt stand in a few places of a sentence, and there only the words listed here are let through:
- before the clock time or the date, up to the start of the sentence, unless a subject and its verb
  stand there ("ROSS called VANN at 9:15 p.m.");
- in every other part between commas, times and dates that has no verb, or opens with a word that
  can speak of time ("on", "by", "as", "without");
- at the start of every such part.
A word not listed there refuses the day, harmless ones among them. Elsewhere, where a sentence
names people, places and things, any word may stand but the ones that speak of a day, a habit or a
doubt wherever they are found, and an adverb not listed.
"""

from __future__ import annotations

import re

from core.claims import places, pointers
from core.timeline import stated


def _words(s: str) -> frozenset[str]:
    return frozenset(s.split())


_DETERMINERS = _words(
    "the a an this that these those his her their its my our your both all no one two three four "
    "five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen twenty thirty forty fifty sixty ninety"
)
_PRONOUNS = _words("he she they it i we you who whom whose which him them me us there someone")
# Words that open a phrase of place, person or thing, never one of time
_PLAIN_OPENERS = _words(
    "to from with about into onto of behind beside near across for and but what"
)
# Everything that may stand where words of time stand
_LISTED = (
    _DETERMINERS
    | _PRONOUNS
    | _words(
        "to from with about into of and in on at around approximately roughly after before between "
        "until within through by during while when then just soon shortly immediately right "
        "directly almost nearly exactly precisely only also again still too "
        "however meanwhile meantime afterwards though but not "
        "same second third fourth first final brief short quick single half quarter few "
        "couple "
        "minute minutes moment moments second seconds hour point time local start end middle "
        "beginning sharp than less more no later "
        "message messages text texts imessage call calls voicemail voicemails voice e-mail e-mails "
        "email emails photo photos photograph photographs picture pictures image images video "
        "videos recording reply replies answer answers response responses turn exchange "
        "conversation chat thread post posts note notes search login transfer payment link file "
        "attachment screenshot sms mms record records log logs entry entries report extraction "
        "timestamp clock data screen phone phones handset cellphone cell mobile telephone device "
        "tablet laptop computer site sites tower location line number "
        "account app application contact item items case "
        "incoming outgoing missed unanswered last-named above-named "
        "man woman driver caller sender recipient user owner officer officers agent agents "
        "detective witness informant other group way work home shop office car house chance "
        "according per without word day occasion "
    )
)
# Events of an hour or so, of which "after the ..." is told on the day itself
_EVENTS = _words(
    "crash collision shooting robbery burglary theft break-in stop arrest search raid chase "
    "pursuit fight assault stabbing fire explosion meeting drop delivery handover pickup sale "
    "purchase buy "
    "deposit withdrawal"
)
# What may open a sentence right before a name in capitals: "Agent ROSS called"
_TITLES = _words(
    "agent officer detective sergeant deputy trooper investigator inspector lieutenant captain "
    "special corporal constable sheriff warden marshal ranger mr mrs ms dr judge analyst nurse "
    "driver dealer owner clerk witness informant suspect defendant both only neither"
)
# "at 3:40 p.m. in a gray van", "on Dillard Street"
_PLACE = re.compile(
    r"^(?:in|on|inside|outside|by)\s+(?:(?:the|a|an|his|her|their)\s+)?(?:(?!trip\b|way\b|to\b|of\b)"
    r"[\w.'’-]+\s+){0,2}(?:street|st|avenue|ave|road|rd|lane|parkway|highway|boulevard|route|lot|yard"
    r"|van|car|truck|trailer|boat|house|home|apartment|room|kitchen|garage|building|shop|store"
    r"|station|warehouse|office|hotel|motel|bar|restaurant|park|marina|driveway|porch|sidewalk"
    r"|corner|lobby|hallway|barn|field|floor|county|city)\b",
    re.IGNORECASE,
)
# ... and after "on" or "in", where any other name can be a holiday's or a month's
_APPS = _words(
    "signal whatsapp telegram instagram facebook messenger snapchat imessage facetime wickr kik "
    "viber discord wechat skype threema tiktok"
)
_ADVERBS = _words(
    "immediately shortly directly quickly briefly only nearly exactly precisely approximately "
    "roughly reply family ally supply july assembly jewelry simply fully partly badly safely "
    "loudly quietly slowly suddenly promptly instantly separately jointly together early "
    "personally verbally really hardly barely likewise firmly gently heavily clearly plainly "
    "finely newly completely entirely closely tightly angrily anomaly friendly lonely elderly "
    "ugly belly bully rally tally fly italy electronically automatically wirelessly remotely "
    "manually physically"
)
# Verbs that do not end in "ed", and words that do and are none
_IRREGULAR = _words(
    "is are was were am had has have did does do been wrote written sent called left went gone "
    "got gotten took taken made came began begun said says told rang rung spoke spoken gave given "
    "ran saw seen found held kept knew known thought met read put set shot sat stood heard hung "
    "bought sold paid drove driven drew brought caught broke broken threw thrown fell felt flew "
    "chose hid led lost lay lit rode rose shook shut slid spent stole stolen struck swore tore "
    "understood wore won blew grew swept bent bound cast crept dealt dug fed fought froze lent "
    "sank sang sought shone sprang stuck swam swung taught wept beat became burst cost hurt split "
    "spread overheard withdrew undertook underwent forgot cut hit let quit shows show showed "
    "holds contains gives reads lists states reflects indicates places starts begins ends runs "
    "belongs mean means refers stands"
)
_BARE = _words("is are was were am been has have had did does do")  # say nothing done
_NO_VERB = _words(
    "red bed shed seed speed need weed hundred sacred indeed feed breed naked wicked rugged "
    "crooked "
    "aged supposed alleged estimated scheduled expected appointed agreed planned fixed unanswered "
    "missed blessed hallowed repeated continued extended limited advanced mixed noted stated given"
)

# Words of a day, a habit or a doubt, wherever they stand
_NEVER = re.compile(
    r"\b(?:eve|morrow|sabbath|shabbat|ramadan|eid|easter|lent|advent|passover|pesach|hanukkah"
    r"|chanukah|diwali|purim|kwanzaa|juneteenth|thanksgiving|halloween|yuletide|noel|epiphany"
    r"|pentecost|whitsun|michaelmas|midsummer|midwinter|solstice|equinox|fortnights?|decades?"
    r"|semesters?|midweek|mid-?month|vacations?|holidays?|(?:day|spring|summer|winter)times?"
    r"|(?:christmas|xmas)(?!\s+(?:party|card|tree|lights?|gifts?|presents?)\b)"
    r"|new\s+year\S*|mardi\s+gras|(?:full|new|next)\s+moon"
    r"|habit\w*|custom(?:s|ary|arily)?|routine\w*|ritual\w*|tradition\w*|practice|pattern"
    r"|(?:un)?usual(?:ly)?|normal(?:ly)?|typical(?:ly)?|ordinar(?:y|ily)|regular(?:ly)?|general(?:ly)?"
    r"|common(?:ly)?|as\s+a\s+rule|clockwork|without\s+fail|rain\s+or\s+shine|always|often(?:times)?"
    r"|frequent(?:ly)?|seldom|rare(?:ly)?|sometimes?|occasional(?:ly)?|periodic\w*|recurr\w+"
    r"|continual(?:ly)?|constant(?:ly)?|intermittent(?:ly)?|repeated(?:ly)?|successive(?:ly)?"
    r"|consecutive(?:ly)?|time\s+to\s+time|time\s+and\s+(?:time\s+)?again|now\s+and\s+(?:then|again)"
    r"|on\s+and\s+off|off\s+and\s+on|time\s+after\s+time|times\s+out\s+of|the\s+time\s+(?:before|after|prior)"
    r"|(?:after|for)\s+(?:a|some|much)\s+time|(?:long|well|while)\s+(?:after|before|since)|of\s+(?:late|old)"
    r"|the\s+sun|not\s+(?:on\s+)?(?:that|the\s+same)\s+(?:\w+\s+)?(?:day|date|morning|afternoon|evening|night)"
    r"|(?:before|after|since|until|till|by|than|like|or)\s+(?:that|the)\s+(?:same\s+)?(?:day|date|morning|afternoon|evening|night)"
    r"|(?:day|date|morning|afternoon|evening|night)\s+(?:of\s+)?(?:the|his|her|their)\s+(?:\w+\s+)?(?:trial|hearing|inquest"
    r"|arraignment|sentencing|funeral|wedding|release|game|election)|summers|winters|mid-?(?:term|year|season|winter|summer)|perhaps|maybe|anon"
    r"|norm|standing\s+(?:call|appointment|order|date|arrangement)|regularity|apt\s+to|given\s+to\s+\w+ing"
    r"|(?:was|is)\s+(?:his|her|their|the)\s+way|never\s+(?:failed|missed)|had\s+long|then\s+on"
    r"|half\s+the\s+time|knew\s+that|from\s+that\s+(?:day|date|morning|afternoon|evening|night)|whenever|every\s+(?:so|now|other|time|once|few)\b|ever"
    r"|used\s+to|wont|accustomed|prone|known\s+to|inclined|tend(?:s|ed)?\s+to|like[sd]?\s+to"
    r"|would\s+(?!not\b)(?=\w+\s*[^.;]*§)"
    r"|(?:each|another|other|some|any|most|various|different|differing|separate|next|last|one"
    r"|certain|many|several|numerous|of)\s+times?(?!\s+(?:the|he|she|it|they)\b)"
    r"|anymore|nowadays|someday|one\s+fine|interim|aftermath|due\s+course|in\s+time|at\s+length"
    r"|at\s+last|in\s+the\s+end|sooner|down\s+the\s+(?:road|line)|by\s+and\s+by|awhile|a\s+while"
    r"|anniversar\w+|jubilee|slept|asleep|sleep(?:ing|s)?|woke|awoke|awake\w*|waking|woken)\b",
    re.IGNORECASE,
)
# "was to call VANN at 3:40 p.m.", "hoped to text ROSS on May 4": not told as done
_PLAN = (
    r"(?:(?:was|were|is|are|been)\s+(?:due|supposed|meant|scheduled|set|expected|going|about)?"
    r"|due|hop(?:ed|es|ing)|want(?:ed|s|ing)|intend(?:ed|s|ing)|plan(?:ned|s|ning)|promised"
    r"|mean(?:t|s)|prefer(?:red|s)|expect(?:ed|s|ing)|agreed|offered|threatened|will)"
    r"\s*(?:\bto\b|(?<=will))\s+(?=[a-z]+[^¤§]*[¤§])(?!the\b|a\b|an\b|his\b|her\b|me\b|him\b)"
)
_DOUBT = re.compile(
    r"\b(?:possib\w+|probab\w+|perhaps|maybe|mebbe|likely|unlikely|likelihood|presum\w+|suppos\w+"
    r"|purported\w*|conceivabl\w+|arguabl\w+|allegedly|reportedly|supposedly|seemingly"
    r"|may\s+(?:have|be|well|not)|might|(?:could|must|should|would|cannot|can't)\s+(?:not\s+)?have"
    r"|believ\w+|beliefs?|think\w*|thought|guess\w*|estimat(?:ed|es|ion)|(?:his|her|their|by|best|rough)\s+(?:\w+\s+)?estimates?|assum\w+|suspects\s+that|reckon\w*"
    r"|imagin\w+|figure[sd]|recall\w*|recollect\w*|remember\w*|memory|mistaken|unsure|uncertain\w*"
    r"|not\s+(?:sure|certain|clear|known)|unclear|unknown|doubt\w*|approximat\w+|(?:in)?accura\w+"
    r"|seem\w*|appear(?:s|ed)\s+to\s+(?:have|be)|sort\s+of|kind\s+of|somewhere|sometime|some\s+time|thereabouts?"
    r"|give\s+or\s+take|plus\s+or\s+minus|more\s+or\s+less|ballpark|or\s+so|if|unless|whether"
    r"|either|at\s+(?:the\s+)?(?:very\s+)?\w+est|(?:near|close)\s+enough|never(?=[^¤]*¤)|den(?:y|ie[sd])"
    r"|then\s+on|ever\s+since|kept\s+(?:at|on|doing)|at\s+worst|tentativ\w+|provisional\w*|nominal\w*"
    r"|error|wrong(?:ly)?|incorrect\w*|misdated|backdated|circa|ca|approx|est|by\s+(?:his|her|one|their|some)\s+(?:own\s+)?(?:account|version|telling|diary)|plausibl\w+)\b"
    rf"|\b{_PLAN}|\b(?:notion|idea\s+that|knowledge|as\s+best|as\s+near|at\s+the\s+outside|among\s+others?|for\s+(?:example|instance)|inter\s+alia"
    r"|rough|(?:most|some|all|both)\s+accounts|the\s+story|so\s+far\s+as|unverified|at\s+some\s+\w+|off\s+and\s+on|last\s+on"
    r"|on\s+or\s+before|such\s+as|including|(?:some|others)\s+(?:were|was)|period|on\s+or\s+about|disput\w+"
    r"|(?:alleged|said|reported|claimed)\s+to\s+have|(?:was|were)\s+to\s+[a-z]+|(?:began|started)\s+(?:to|\w+ing)(?=[^¤]*¤)|as\s+(?:he|she|they|it)\s+(?:saw|sees|tells?"
    r"|told|puts?|has)\s+it)\b|±|¤\s*(?:&|and)\s+after\b|\+/-|~|\?",
    re.IGNORECASE,
)
_RECORD = (
    r"(?:messages?|texts?|imessages?|calls?|voicemails?|e-?mails?|photographs?|photos?|pictures?"
    r"|videos?|posts?|repl(?:y|ies)|entry|recording)"
)

# Words that only count in the sentence that gives the time: "next", "once", "most calls", a plan
_ORDER = re.compile(
    # "the next message" keeps its place in a row of messages; "next visit" or "next called" may not
    r"\bnext\b(?!\s*,)(?!\s+(?:(?:\w+\s+)?(?:messages?|texts?|calls?|reply|e-?mails?|photos?"
    r"|photographs?|minutes?)\b|(?:to|door)\b))"
    r"|\bonce\b(?!\s+(?:more|again|the|that|he|she|it|they|his|her|their|#)\b)(?<!only once)"
    r"(?<!at once)(?<!than once)"
    r"|\bfor\s+(?:now|good|once|the\s+most\s+part)\b"
    r"|\b(?:summer|winter|autumn|spring|season|weather)\b|\bagain\s+and\b|\bbetween\s+times\b"
    r"|\bin\s+between\b|\bout\s+of\s+(?:jail|prison|custody)\b|\b(?:freed|released?|bailed|paroled)\b"
    # "most calls came at 3:40 p.m.", "the calls came at 3:40 p.m."
    rf"|\b(?:each|every|most|many|half)\s+(?:[\w']+\s+){{0,3}}?{_RECORD}\b"
    r"|\b(?:calls|texts|messages|e-?mails)\b(?:\s+\w+){0,3}\s+(?:came|went\s+out|were|arrived|are)\s+(?:in\s+)?at\s+§(?!\s*(?:and|,\s*§))"
    # "one of his calls", "had taken to calling", "set an alarm for 3:40 p.m."
    r"|\bone\s+of\s+(?:his|her|their)\b|\b(?:came|taken|opted|stuck)\s+to\s+(?:[a-z]+ing\b|call|text|write|send)"
    r"|\bway\s+of\b|\bliked\b|\bexcept\b|\bnow\b|\bfor\s+§|\bno\s+time\b|\bhis\s+time\b"
    r"|\b(?:trip|journey|return)\b"
    r"|\bkept\s+\w+ing\b|\bsuch\b|\btime\s+was\b|\btimes\s+without\b"
    rf"|\b{_PLAN}"
    r"|(?<!one after )\banother\b(?=\s*(?:$|[^\w\s]|or\b|time|one\b))",
    re.IGNORECASE,
)

_LENGTH = (
    r"(?:(?:(?:less|fewer|more|no\s+more)\s+than|about|around|approximately|roughly|nearly|almost"
    r"|some|barely|exactly|just|under|over)\s+)*(?:the\s+|a\s+|an\s+)?(?:few\s+|couple\s+(?:of\s+)?"
    r"|half\s+(?:an\s+)?|quarter\s+(?:of\s+)?(?:an\s+)?|several\s+)?[\w-]*\s*"
    r"(?:seconds?|minutes?|moments?|hours?)"
)
# "shortly after the crash", "nine minutes after ...", "at the time ...", "about the time ...": what
# follows names the event itself, in any words
_NEAR = re.compile(
    rf"^(?:only\s+|and\s+)?(?:(?:just|right|shortly|immediately|directly|soon|{_LENGTH})\s+"
    r"(?:after|before)|(?:at|about|around)\s+(?:about\s+)?the\s+(?:same\s+)?(?:time|moment)(?:\s+of)?"
    rf"|(?:with)?in(?:side(?:\s+of)?)?\s+{_LENGTH}(?:\s+(?:of|after))?|as\s+soon\s+as|during|in\s+the\s+(?:course|middle|midst)\s+of"
    r"|over\s+(?:the\s+)?(?:lunch|dinner|dessert|coffee|drinks|meal|phone|radio))\b",
    re.IGNORECASE,
)
# Things that go on for days: "during the trial" says no day
_LONG = re.compile(
    r"\b(?:trials?|seasons?|festivals?|trips?|visits?|stays?|tours?|strikes?|investigations?"
    r"|surveillance|periods?|terms?|campaigns?|voyages?|leave|holidays?|harvest|wars?"
    r"|sieges?|pandemic|lockdown|tenancy|marriage|employment|deployment|sentence|custody|detention"
    r"|imprisonment|hospitali[sz]ation|relationship|friendship|partnership|conspiracy|school|college"
    r"|tenure|probation|parole)\b",
    re.IGNORECASE,
)
_KEPT_DAY = re.compile(
    r"\b(?:(?:later|earlier)\s+)?(?:(?:on|in|during)\s+)?(?:the\s+same|that(?:\s+same)?|the\s+very"
    r"\s+same)\s+(?:day|date|morning|afternoon|evening|night|occasion)\b"
    r"|\b(?:in|during)\s+the\s+(?:early\s+|late\s+)?(?:morning|afternoon|evening)\b(?!\s+hours)"
    r"|\b(?:on\s+)?the\s+(?:early\s+|late\s+)?(?:day|morning|afternoon|evening|night)\s+(?:of\s+)?"
    r"(?:the|that|his|her)\s+[\w-]+(?:\s+(?:went|left|came|happened|ended|began))?",
    re.IGNORECASE,
)
ZONES = "BST|CES?T|EES?T|WES?T|IST|JST|KST|HST|AK[SD]T|AE[SD]T|AW?ST|NZ[SD]T|MSK|Z"  # abroad
_ZONE = re.compile(
    rf"(?:\s*(?:hours|hrs)\b\.?)?(?:\s*\(?\s*(?:{stated._ZONE_WORDS}|{ZONES}|Zulu|local)\b(?:\s+time\b)?\)?)?",
    re.IGNORECASE,
)
_TOKEN = re.compile(r"[^\W\d_][\w'’-]*|\d[\w.,/-]*|#|§|¤")


def _is_verb(word: str) -> bool:
    low = word.lower()
    return low in _IRREGULAR or (low.endswith("ed") and len(low) > 3 and low not in _NO_VERB)


def _name(word: str) -> bool:
    return word == "#" or (word[0].isupper() and word.lower() not in _LISTED)


_BEFORE_A_DAY = ("on", "in", "by", "during", "until", "at", "through")


def _listed(words: list[str], known: frozenset[str], *, first: bool = False) -> bool:
    """True when every word may stand where words of time stand. After "on", "in" and the like, a
    name must be an app's, and a bare number may be a day. `known`: the words of the dated
    paragraph, so that "at the picnic" keeps to the day of the picnic told of there. The first
    word of a sentence has its capital from there, so it is no name."""
    last, after = "", False
    for i, w in enumerate(words):
        low = re.sub(r"['’]s?$", "", w.lower())
        after = after or low in ("after", "before", "during")
        if w[0].isdigit():
            ok = last not in (*_BEFORE_A_DAY, "of")
        elif low in _LISTED or low in _APPS or low in known or (after and low in _EVENTS):
            ok = True
        elif re.fullmatch(r"(?:twenty|thirty|forty|fifty)-\w+|\w+-(?:minute|second)", low):
            ok = True
        else:
            ok = _name(w) and not (first and i == 0 and w != "#")
            ok = ok and last not in (*_BEFORE_A_DAY, "the")
        if not ok:
            return False
        if low not in _DETERMINERS or last not in _BEFORE_A_DAY:
            last = low  # "on all Saints'" is still "on"
    return True


def _opens_plainly(words: list[str], first: bool) -> bool:
    """True when the first word opens a person, thing, place or act, and not a phrase of time."""
    word, low = words[0], words[0].lower()
    if low in _DETERMINERS or low in _PRONOUNS or low in _PLAIN_OPENERS or _is_verb(word):
        return True
    if word[0].isdigit() or re.search(r"['’]s?$", low):
        return True
    if low in ("using", "calling", "texting", "writing", "speaking", "replying", "answering"):
        return True
    if low.endswith("s") and any(_is_verb(w) for w in words[1:]):  # "officers arrested him"
        return True
    if first:  # a capital says nothing here: a name has its verb, or stands alone
        if len(words) == 1:
            return _name(word)
        if low in _TITLES and _name(words[1]):  # "Mr. Hoang's niece, who ..."
            return True
        # "Midterm ROSS called": where names are in capitals, that first word is none
        odd = words[1].isupper() and len(words[1]) > 1 and not word.isupper()
        if odd and low not in _TITLES and not _is_verb(words[1]):
            return False
        return _name(word) and any(_is_verb(w) for w in words)
    return (
        word[0].isupper()
        or word == "#"
        or (low.endswith("ing") and low not in ("following", "during"))
    )


def _part_ok(words: list[str], known: frozenset[str], *, first: bool) -> bool:
    """One part of a sentence between commas, times and dates."""
    if not words or _opens_plainly(words, first):
        return True
    said = " ".join(words)
    if _NEAR.match(said):
        return not _LONG.search(said)
    verb = next((i for i, w in enumerate(words) if _is_verb(w)), None)
    opener = words[0].lower()
    if opener == "as":  # "as she was bagging it", "as the crowd went in"; not "as was his way"
        return verb is not None and verb > 1 and "did" not in said.lower().split()
    if words[1:2] and words[1].lower() in ("which", "whom", "whose"):
        return True
    if opener == "since" and not first:  # ", since the man had the phone with him"
        return verb is not None
    if opener in ("while", "when", "where", "because", "although", "though"):
        return verb is not None
    return _PLACE.match(said) is not None or _listed(words[:verb], known, first=first)


def _marked(text: str) -> tuple[str, list[tuple[int, int]]]:
    """The text, same length, with quoted words, times and dates each turned into one sign: #, §
    and ¤; and where its sentences lie."""
    parts = places._parts(text)
    out = list(re.sub(r"[#§¤]", " ", pointers._unquoted(text)))  # "18 U.S.C. § 2703" is no time
    for q in stated.quotes(text):
        out[q.start - 1 : q.end + 1] = "#" + " " * (q.end - q.start + 1)
    for d in places._days(text):
        out[d.s : d.e] = "¤" + " " * (d.e - d.s - 1)
    plain = "".join(out)
    for c in places._clocks(text) or []:
        zone = _ZONE.match(plain, c.e)
        end = zone.end() if zone else c.e
        plain = plain[: c.s] + "§" + " " * (end - c.s - 1) + plain[end:]
    return plain, parts


# What may open the part right after a date that is certain: any word that joins a phrase or clause
_JOINS = _words(
    "on in by as at under after before where when while because although though during over "
    "despite "
    "since until so if than within without outside inside between among along against upon around "
    "through following according pursuant via per or nor not then again only just shortly soon"
)


_NAMED_RECORD = re.compile(  # "the 9:15 p.m. message"
    rf"\bthe\s+§\s+(?:[\w-]+\s+){{0,2}}?(?={_RECORD}\b)", re.IGNORECASE
)
_PART = r"(?:day|date|morning|afternoon|evening|night)(?:\s+hours)?"
_ITS_DAY = re.compile(  # "the night of May 4", "Monday evening, May 4"
    rf"(?:\bthe\s+)?\b(?:early\s+|late\s+)?{_PART}\s+of\s*(?=¤)"
    rf"|\b(?:{stated._WD})\b\.?(?:\s+{_PART})?\s*,?\s*(?=¤)",
    re.IGNORECASE,
)


def _split(said: str) -> list[str]:
    """Its parts, with the commas, times and dates between them at the odd places."""
    said = re.sub(r"^\W*\d+(?:\.\d+)*[.)]\s+", "", " ".join(said.split()))
    said = re.sub(r"\b(?:about|around|approximately|roughly)\s+(?=§)", "", said, flags=re.I)
    said = _NAMED_RECORD.sub("the ", said)
    said = _ITS_DAY.sub(" ", said)
    if sum(c.isupper() for c in said) > 2 * sum(c.islower() for c in said):
        said = said.lower()  # all in capitals: no name can be told from another word
    return re.split(r"([,;:()§¤—–]|\s-+\s)", _KEPT_DAY.sub(" , that day , ", said))


def _opening_ok(pieces: list[str], sign: int, known: frozenset[str] = frozenset()) -> bool:
    """The words up to the first time or date: a subject with its verb, or listed words only."""
    words = [w for p in pieces[:sign:2] for w in _TOKEN.findall(p)]
    after = _TOKEN.findall(pieces[sign + 1]) or (
        _TOKEN.findall(pieces[sign + 3]) if pieces[sign + 2 : sign + 3] == [","] else []
    )
    if any(_is_verb(w) for w in words):
        return True
    if re.match(r"(?:while|when)\s+(?!evening|morning)[a-z]+ing\b", " ".join(words), re.IGNORECASE):
        return True
    if words and after and _is_verb(after[0]):  # "A search of the yard on ¤ found ..."
        return words[0].lower() in _DETERMINERS or _name(words[0])
    return _listed(words, known, first=True) or _NEAR.match(" ".join(words)) is not None


_REPORTED = re.compile(r"\b(?:said|says|told|asked|wrote|promised|that|whether|if|but)\b", re.I)


def _adverbs_ok(said: str) -> bool:
    return all(
        m.group(0).lower() in _ADVERBS or (m.start() > 0 and m.group(0)[0].isupper())
        for m in re.finditer(r"\b\w+ly\b", said)
    )


def _sentence_ok(said: str, known: frozenset[str] = frozenset()) -> bool:
    """A sentence of the undated paragraph."""
    pieces = _split(said)
    whole = "".join(pieces)
    if _ORDER.search(whole) or not _adverbs_ok(whole):
        return False
    would = re.search(r"\bwould\b", whole, re.IGNORECASE)
    if would and not _REPORTED.search(whole, 0, would.start()):
        return False  # "at 3:40 p.m. he would call"; not "he told her he would"
    sign = next((i for i, p in enumerate(pieces) if p == "§"), None)
    if sign is not None and not _opening_ok(pieces, sign, known):
        return False
    first = True
    for i in range(0, len(pieces), 2):
        words = _TOKEN.findall(pieces[i])
        if not _part_ok(words, known, first=first):
            return False
        first = first and not words
    return True


def _date_ok(said: str) -> bool:
    """A sentence that writes a date: what leads up to it, and what stands right after it."""
    if _DOUBT.search(re.sub(r"\b(?:about|approximately|around|roughly)\s+(?=§)", "", said)):
        return False
    pieces = _split(said)
    for i in range(1, len(pieces), 2):
        if pieces[i] != "¤":
            continue
        if i == next(k for k, p in enumerate(pieces) if p == "¤") and not _opening_ok(pieces, i):
            return False
        after = next((w for p in pieces[i + 1 :: 2] if (w := _TOKEN.findall(p))), [])
        if not _adverbs_ok("".join(pieces[: i + 2])):
            return False
        if after and not (after[0].lower() in _JOINS or _opens_plainly(after, False)):
            return False
    return True


def keeps_to_the_day(text: str, tie: int | None = None, dated: str = "") -> bool:
    """True when no word of the undated paragraph may put it on another day or make it a habit.
    The sentences that give a time are read whole, and the one that ties it to its day (`tie`:
    where those words start). When that is not known, every sentence is. `dated` is the paragraph
    that writes the day."""
    known = frozenset(re.findall(r"\b[a-z]{3,}\b", pointers._unquoted(dated)))
    plain, parts = _marked(text)
    if _NEVER.search(plain):
        return False
    read = [(s, e) for s, e in parts if tie is None or "§" in plain[s:e] or s <= tie < e]
    return all(_sentence_ok(plain[s:e], known) for s, e in read)


_POINTS_BACK = re.compile(
    r"\b(?:that|this|those|these|the|same|while|when|during|as|after|before|later|then)\b",
    re.IGNORECASE,
)
_OF_THE_DATE = re.compile(
    r"\b(?:ca|c|est|approx|circ|abt)\.\s*¤"
    r"|\b(?:that|the|this|his|her|their)\s+(?:date|day)\s+(?:is|was|may|might|could|seems|has|had)\b",
    re.IGNORECASE,
)


def says_one_date(text: str) -> bool:
    """True when every sentence that writes a date gives it as that date, with no doubt."""
    plain, parts = _marked(text)
    if _OF_THE_DATE.search(plain):
        return False
    return all(_date_ok(plain[s:e]) for s, e in parts if "¤" in plain[s:e])


def names_a_thing(word: str) -> bool:
    """True for a word that names what is told of: an event, an act or a thing, no plain word."""
    return word in _EVENTS or (word not in _LISTED and word not in _APPS and word not in _BARE)


def points_at_something(words: str) -> bool:
    """True when the words name more than people, a time and a record: "seen my boots", "after that
    call", but not "At 3:40 p.m. ROSS called VANN"."""
    if _POINTS_BACK.search(words):
        return True
    return any(
        w[0].islower() and w not in _LISTED and w not in _APPS and not _is_verb(w)
        for w in _TOKEN.findall(_marked(words)[0])
        if w[0].isalpha()
    )

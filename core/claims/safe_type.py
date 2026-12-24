"""A proposed claim that rests on something outside the phone's records never keeps a type that
code checks alone may settle.

Communication, timing and count claims are the ones deterministic checks can mark SUPPORTED with
no reviewer (core/audit/rules.py, rule 3c'). The model types its own proposals, and the re-test of
2026-12-24 found 5-6% of them typed so although they also said something no phone record holds:
"sent half an hour before the assault", a cell tower or a place, who saved a contact as whom, what
a message agreed to. Here code moves such a claim to a type only a person can settle: event,
content meaning, identity, role or absence.

A claim keeps its type only when every word it writes in lower case outside quotes is on the
closed list of what may be said (`_PLAIN`): record words, time words and plain grammar. Any other
word moves it, so a word nobody thought of is held. Before that, patterns catch listed words used
for something off the phone ("before the search", "at the end of the bar") and choose the type.
Not caught: a name in capitals that is a place or a person's role ("called from Cleveland", "the
DEALER"), and who really held the phone.

A time counted from an event the document itself names and defines (`(the "SEARCH")`, "on the
night before the SEARCH") does not move a claim. The audit dates it only by the day the examiner
entered for that event (core/audit/case_events.py), and either way keeps the event as a core
assumption for a person to settle, so code alone never makes the claim SUPPORTED
(core/audit/assumption_filler.py, _add_unread_event; tests/test_claim_type_events.py). Two cases
still move: "before the assault", a phrase the document never defines, and a timing claim that is
nothing but a count of days from the event ("was sent two days before the SEARCH").

It moves claims one way only. A claim of any other type is returned as it is, and nothing here can
give a claim one of the three types. The claim's words are never changed, the model's raw answer
stays in model_calls, and core/claims/propose.py writes every move in its audit-log entry with the
words that caused it.

The cost is real: a claim moved here can no longer be SUPPORTED by checks alone, and an event
claim cannot carry a message count check. When in doubt it moves the claim. Only words outside
quote marks are read: what a message says is the message's, not the claim's. A label the document
gives a phone ("the PURCHASE PHONE") is a name, so its words are not read either.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Set

from core.audit.invariants import CODE_SUPPORT_TYPES
from core.claims import guard
from core.contracts import ClaimType

# 1.2.0: a claim keeps its type only when every lower-case word outside quotes is on a list of
# record, time and grammar words; a list of bad words never held on wording it had not seen.
# 1.1.0: a time counted from an event the document defines, a phone's label, single quote marks and
# the extraction itself no longer move a claim; an end of contact is an absence.
# 1.3.0: a number given with whose it is ("ROSS's number, (555) 555-0118") says who a person is.
TYPE_RULES_VERSION = "1.3.0"
# the audit-log entry of an expert who set a changed type back to the model's
# (core/review/actions.set_type_back)
TYPE_BACK_ACTION = "claim.type"


def _w(words: str) -> frozenset[str]:
    return frozenset(words.split())


_RECORDS = guard.RECORD_WORDS
_SPOKEN = re.compile(
    r"\b(?:spoke|spoken|talked|speaking|talking)\s+(?:by|on|over)\s+(?:the\s+)?(?:tele)?phone\b",
    re.I,
)
# The same words can name something off the phone ("before the search", "after the exchange"), so
# beside "before", "after" and the like they do not count.
_NOT_BESIDE_A_TIME = _w(
    "search searches event events response responses exchange exchanges contact contacts times "
    "history note notes"
)
# Words that date a thing by the calendar or the clock alone.
_CALENDAR = _w(
    "january february march april may june july august september october november december jan feb "
    "mar apr jun jul aug sep sept oct nov dec monday tuesday wednesday thursday friday saturday "
    "sunday noon midnight today clocks utc a.m p.m am pm "
    "second seconds minute minutes hour hours day days night nights morning mornings evening "
    "evenings afternoon afternoons week weeks weekend weekends month months year years "
    "period window interval range time date then it now"
)
# Words that may stand before the thing named: they never name it.
_BEFORE_NOUN = _w(
    "a an the this that these those its his her their each every all any some no such same other "
    "another last first second third fourth fifth next previous prior earlier later final initial "
    "early late whole entire full about approximately around roughly nearly almost exactly only at "
    "least more less fewer than one two three four five six seven eight nine ten eleven twelve "
    "dozen several few unanswered missed outgoing incoming quoted work own"
)
_DETERMINERS = _w("a an the this that these those his her their its")
# Where the thing named after "before", "after" or "the night of" ends.
_ENDS = _w(
    "at on in to from of by with for and or but that which who was were is are be been had has "
    "have did does when while where"
)
_WHEN = re.compile(
    r"\b(?:before|after|during|since|until|till|while|when|once(?=\s+(?:the|an?|he|she|they|his|her|their|(?-i:[A-Z]))\b)|upon|prior\s+to|leading\s+up\s+to"
    r"|as(?=\s+(?:(?:an?|the|he|she|they)\b|(?!(?-i:[A-Z])[\w.]*\s+\d)(?-i:[A-Z])))|(?<!\bthe\s)following(?=\s+(?:the|his|her|their|an?|[A-Z]))"
    r"|(?:seconds?|minutes?|hours?|days?|nights?|mornings?|evenings?|afternoons?|weeks?|weekends?"
    r"|months?|eve|time|date)\s+(?:of|as|into)"
    r"|(?<=\bthe\s)(?:same\s+)?(?:day|night|morning|afternoon|evening|week|weekend|month|moment|minute"
    r"|hour)(?=\s+(?:that\b|the\b|(?-i:[A-Z]))))\b",
    re.I,
)
# How a document defines a label: (the "SEARCH"), "referred to below as the "SHOP BURGLARY"".
_LABEL_WORDS = r"[A-Z][^\"\u201c\u201d()]{1,60}?"
_DEFINED = re.compile(
    rf"(?:\((?:[^()\"\u201c\u201d]*\s)?|\b(?:as|is)\s+)"
    rf"(?:the\s+[\"\u201c]({_LABEL_WORDS})|[\"\u201c]the\s+({_LABEL_WORDS}))[.,]?[\"\u201d]"
)
# What may follow a label that dates the claim: the end of the phrase, or the next part of the
# claim. "the DRIVER left", "the DRIVER's release" and "the SEARCH and the assault" say more.
_AFTER_LABEL = re.compile(
    r"\s*(?:$|[,;.)\u2013\u2014])"
    r"|\s+(?:at|on|in|to|from|by|with|for|but|began|ended|started)\b"
    r"|\s+and\b(?!\s+(?:the|an?|his|her|their|its)\s+[a-z])"
    r"|\s+(?=[A-Z\d\"\u201c])"
)
# "the BELMONT SITE theft": one plain noun may stand between, never what someone did
_LABEL_NOUN = re.compile(
    r"\s+(?!(?:at|on|in|to|from|by|with|for|but|and|began|ended|started|was|were|is|are|had|has|have"
    r"|did|does|do|who|which|that|of|as|left|went|came|got|took|met|fled|ran|drove|died|fell|made"
    r"|gave|told|said|saw|found|bought|sold|paid|shot|stole|broke|lost|kept|held|hit|cut|set|put"
    r"|let|led|spoke|woke|knew|\w+ed|\w+ly)\b)[a-z]+\b"
)
# "two days before", "the day after", "the day of": the only ties to a named event code reads by
# itself (core/audit/assumption_filler.event_windows), never "in the five days before".
_WHOLE_DAY = re.compile(
    r"(?<!\bthe )(?<!\bin )(?<!\bwithin )"
    r"\b(?:the\s+(?:same\s+)?day\s+(?:before|after|of|as)"
    r"|(?:\d{1,2}|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
    r"\s+days?\s+(?:before|after))$",
    re.I,
)
_PHONE_LABEL = re.compile(
    r"(?<=\b[Tt]he\s)(?:[A-Z][\w-]*\s+){1,3}(?=(?:(?i:phone|cellphone|number|line|account|device"
    r"|handset))\b)"
)
_SINGLE_QUOTED = re.compile(
    r"(?<!\w)['\u2018](?=\w)((?:[^'\u2018\u2019\"]|(?<=\w)['\u2019](?=\w))+)['\u2019](?!\w)"
)
_EXTRACTION = _w("extraction extractions")
_PHONES = _w("phone phones device devices")  # counted with the extractions of them
_TOKEN = re.compile(r"[,;:()\u2013\u2014]|[^\s,;:()\u2013\u2014]+")

_PLACE = re.compile(
    r"\b(?:cell(?:ular)?[- ]?(?:site|tower)s?|towers?|csli|gps|geolocation|coverage\s+area"
    r"|sectors?(?=\s+(?:\w+\s+)?(?:of|serv\w+)\b)"
    r"|location\s+(?:data|records?|history|information|services)"
    r"|(?:meters?|metres?|feet|foot|yards?|miles?|kilomet(?:er|re)s?|km|blocks?)\s+(?:of|from|away))\b",
    re.I,
)
# Where something was, in any words: "at the bar", "from the parking lot", "near Dollar Saver".
_AT = re.compile(
    r"\b(?:(?P<near>near|inside|outside|behind|beside|across\s+from)|(?P<at>at)|from|in)\s+(?!(?:the\s+)?address\s+book\b)"
    r"(?P<the>(?:the|an?|his|her|their)\s+)?(?P<what>[A-Za-z][\w'\u2019-]*(?:\s+(?!(?:in|at|from|near)\b)[\w'\u2019-]+){0,2})",
)
# A claim that already says who reached whom ("REYES called DIAZ", "REYES's call to DIAZ", "the
# message from REYES to DIAZ"): a name in capitals after "from" or "in" is then no party.
_NAME_START = r"(?:[A-Z@+(\d]|,|the\s+[A-Z])"
_BOTH_SIDES = re.compile(
    rf"(?:^|\s){_NAME_START}[^\s]*\s+(?:(?:then|also|later|next|first|again)\s+)?"
    r"(?:called|phoned|telephoned|dialed|rang|texted|messaged|emailed|contacted|reached|answered"
    rf"|told|asked|wrote\s+to|spoke\s+(?:to|with)|replied\s+to|sent)\s+{_NAME_START}"
    rf"|(?:['\u2019]s?|\bfrom\s+{_NAME_START}\S*|\s{_NAME_START}\S*\s+(?:sent|placed|made|left|wrote))"
    rf"\s(?:[\w:.-]+\s+){{0,8}}?(?:to|with|for)\s+{_NAME_START}"
)
# apps, makes of phone, languages and parts of a report: capitals that are no place
_NO_PLACE = _w(
    "whatsapp signal telegram discord instagram facebook messenger kik wickr viber skype snapchat "
    "imessage threema wechat line facetime sms mms textnow tiktok twitter reddit slack teams zoom "
    "gmail outlook google duo meet meta bumble tinder hinge cash venmo safari chrome notes photos "
    "contacts messages mail recents iphone ipad pixel galaxy samsung android motorola apple lg "
    "english spanish russian french german portuguese italian arabic chinese mandarin cantonese "
    "japanese korean vietnamese hindi urdu polish ukrainian tagalog creole hebrew greek turkish "
    "cellebrite axiom graykey ufed exhibit item table paragraph appendix figure section row"
)
_TO = re.compile(r"\bto\s+(?:his|her|their|an?|the)\s+([a-z]+(?:\s+[a-z]+){0,2})")
_NOT_A_PLACE = _w(
    "group channel inbox outbox folder album "
    "gallery library log direction order extraction extractions "
    "report reports evidence affidavit document sentence paragraph table "
    "row data database backup roll list phone phones device devices number numbers account "
    "accounts app application case bail paperwork custody contacts total least most once first "
    "last end start same middle question response rate all each other"
)
# What a claim about the phone's records says a person, a phone or a record did.
_RECORD_ACTS = _w(
    "reading saying stating asking telling containing showing listing lasting using detailing "
    "reflecting indicating including messaging texting calling replying responding answering "
    "sending receiving writing posting recording logging covering spanning totaling totalling "
    "beginning ending starting remaining involving bearing consisting describing naming "
    "during morning evening following according outgoing incoming disappearing setting missing "
    "existing matching corresponding exchanging nothing anything something everything "
    "lasted ended started began remained contained covered listed showed indicated included "
    "called texted messaged emailed phoned dialed replied responded answered wrote sent received "
    "read said posted forwarded uploaded recorded logged stored saved used exchanged contacted "
    "placed made spoke created sent edited reacted opened unlocked displayed "
    "named dated timed totaled had was were did went connected"
)
_DOING = re.compile(
    r"\b(?P<ing>[a-z]+ing)\b"
    r"|\band\s+(?:then\s+|later\s+|also\s+)?(?P<past>[a-z]+ed|drove|took|left|came|got|ran|fled"
    r"|bought|sold|gave|brought|stole|kept|hid|met|held|paid|threw|told|went|broke|saw|shot|fought)\b"
)
# What a message agreed to, asked for or was about is a reading of its words.
_READING = re.compile(
    r"\b(?:agree[ds]?|agreement|arrang(?:e|ed|es|ing|ement)|refus(?:ed|al)|meeting|meant|means"
    r"|meaning|refer(?:s|red|ring)\s+to|coded|in\s+code\b|discuss(?:ed|ing)?(?!\s+(?:in|above|below)\b)"
    r"|about\s+(?:the|his|her|their)\s+(?!(?:same|time|date|day|hour|end|start|beginning|middle)\b)"
    r"|(?:messages?|texts?|calls?|conversations?|spoke|communicated)\s+(?:about|regarding|concerning))\b",
    re.I,
)
# Told in the document's words, not the message's. Beside a quote these only introduce it
# ('warned the DRIVER to "stay off the phone"').
_RETOLD = re.compile(
    r"\b(?:offer(?:s|ed)?|promis(?:e|ed)|threat(?:s|en|ened)?|warnings?|requests?|instructions?)\b"
    r"|\b(?:asked|asks|told|tells|warned|warns|reported|said|says|let|instructed|informed|confirmed"
    r"|claimed|admitted|urged|reminded|invited|texted|wrote|messaged|replied|answered)\b"
    r"(?:\W+[\w'\u2019.@+-]+){0,8}?\W+that\b"
    r"(?!\s+(?:same|night|evening|morning|afternoon|day|week|month|year|period|time|window|date)\b)"
    r"|\b(?:asked|asks|told|tells|warned|warns|instructed|urged|reminded|invited)\b"
    r"(?:\W+[\w'\u2019.@+-]+){0,8}?\W+to\s+(?-i:[a-z]+)\b",
    re.I,
)
# ... unless the retelling runs on before the quoted words ('asked DIAZ to hold "the 6 pieces"')
_RETOLD_THEN_QUOTE = re.compile(
    r"\b(?:asked|asks|told|tells|warned|warns|instructed|urged|reminded|invited)\b"
    r"[^\"\u201c\u201d]*?\bto\s+(?!the\b|an?\b|his\b|her\b)[a-z]+\b[^\"\u201c\u201d]*[\"\u201c]"
)
_WHO = re.compile(
    r"\b(?:who\s+(?:is|was|are|were)(?!\s+(?:also\s+)?[\w-]+(?:ed|ing)\b)|(?<!\bcontacts\s)(?:is|was|are|were)\s+(?:also\s+)?saved\s+(?:[\w'\u2019]+\s+){0,5}?(?:as|under|with\s+the\s+name)|(?:is|was|are|were)\s+(?:the\s+)?(?:\w+\s+)?users?\s+of|used\s+by|belong(?:s|ed)?\s+to(?!\s+(?:the|an?)\s+(?:\w+\s+)?(?:group|chat|channel|thread)\b)"
    r"|owned\s+by|the\s+owners?\s+of|registered\s+to|subscribed|subscriber|same\s+person|(?:voice|name)\s+of|known\s+as"
    r"|the\s+(?:two\s+)?(?:man|men|woman|women)"
    r"|brothers?|sisters?|mother|father|sons?|daughters?|wife|husband|girlfriend|boyfriend|fianc[eé]e?"
    r"|cousins?|uncle|aunt|nephew|niece|roommate)\b"
    r"|['’]s?\s+(?:[A-Za-z]+\s+){0,2}accounts?\b"
    # "ROSS's number, (555) 555-0118" and "Cody, under the name": whose it is
    r"|['’]s?\s+(?:[A-Za-z]+\s+){0,2}numbers?,?\s+\(?\+?\d|,\s+under\s+the\s+name\b",
    re.I,
)
_SENT_SOMEONE = re.compile(r"\bsent\s+(?:the\s+)?[A-Z][\w-]+\s+to\b")
_ROLE = re.compile(
    r"\b(?:direct(?:s|ed)|suppl(?:y|ies|ied)|supplier|order(?:s|ed)|recruited|worked\s+for"
    r"|on\s+behalf\s+of|in\s+charge)\b",
    re.I,
)
# Acts off the phone, what someone knew or saw, and what an officer did.
_ACT = re.compile(
    r"\bkept\s+watch\b|\bwatch(?:ed|ing)?\s+on\b|\b(?:knew|knows|believe[sd]?|aware|intend(?:s|ed)|wanted|read\s+(?:the|his|her|their|it)|saw"
    r"|heard(?!\s+back\b))\b|"
    r"\b(?:paid|payments?|purchas(?:e|es|ed)|bought|sale|sold|delivery|(?<!\bwas\s)(?<!\bwere\s)delivered(?!\s*(?:$|[,.;]|(?:at|on|but|and|or)\b))|stolen|stole|seized"
    r"|seizure|arrest(?:ed)?|met|deleted\s+(?:the|his|her|their|all|any|every)\b)\b"
    r"|\b(?:officers?|affiant|agents?|detectives?|deput(?:y|ies)|examiners?|investigators?|police)"
    r"\s+(?:(?!that\b)\w+\s+)?(?:reviewed|viewed|watched|examined|opened|stopped|searched|extracted"
    r"|interviewed|observed|compared|verified)\b",
    re.I,
)
# That someone deleted, or took back, a message is an act. A count of the messages, or the time of
# one, never proves it. Only the album named "Recently Deleted" is a place in the records.
_DELETED = re.compile(
    r"(?<!-)\b(?!(?<=\bRecently\s)Deleted\b)(?:\w+-)?(?:un)?"
    r"(?:delet(?:e[sd]?|ing|ions?)|eras(?:e[sd]?|ing|ures?)|remov(?:e[sd]?|ing|als?)"
    r"|wip(?:e[sd]?|ing)|unsen(?:ds?|t|ding))\b",
    re.I,
)
# An end of contact: that nothing more was sent is an absence. Lower case only: "the STOP" is a
# label.
_ENDED = re.compile(
    r"\b(?:stop(?:s|ped|ping)?|ceas(?:e[sd]?|ing)|quit)\s+(?:in\s+|all\s+|any\s+)?(?:\w+\s+)?"
    r"(?:messag|text|call|writ|contact|communicat|respond|reply|answer)\w*"
)
# What a person said, unless it is a record or a part of the document that says it.
_SAYS = re.compile(
    r"\b(?:according\s+to|per|by\s+(?:his|her|their)\s+own\s+(?:account|words)|as\s+(?:told|stated|said|described|reported)\s+(?:by|to))\b",
    re.I,
)
_PAPERS = _CALENDAR | _w(
    "report reports footnote table data extraction database list bill bills exhibit"
)
_NUMBER_WORD = (
    r"(?:\d[\d,]*|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen"
    r"|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|dozen)"
)
_COUNTED = re.compile(
    rf"(?<![\w.:/+()-]){_NUMBER_WORD}(?![\w:/-]|\.\d)((?:\s+[\w'’-]+){{1,5}})", re.I
)


# The words a communication, timing or count claim may be written in, quotes aside: plain grammar,
# time, number and order, and what a phone's records hold and say. Any other word in lower case
# may tell of something off the phone, so it moves the claim. This is a list of what is allowed,
# not of what is wrong: a word nobody thought of is held, never let through.
_GRAMMAR = _w(
    "a an the this that these those it its he "
    "him his she her hers they them their theirs who whom "
    "whose which what there here and or but nor yet if then than as while when where also too "
    "either neither both all any each every no none not only just even still again already ever "
    "never such same other others another own itself one's "
    "at on in to from of by with without within for into onto upon off out up down over under "
    "between among across through throughout during before after since until till about around "
    "near past via per plus except including excluding along "
    "is are was were be been being am has have had having do does did done can "
    "however respectively overall although though whereas thereafter afterward afterwards "
    "beforehand nobody else ones"
)
_AMOUNT = _w(
    "zero one two three four five six seven "
    "eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety "
    "hundred thousand half quarter third fourth fifth sixth seventh eighth ninth tenth eleventh "
    "twelfth dozen pair several few little many much more most less least fewer fewest some once "
    "twice thrice times number numbers numbered total totals totaled totaling totalled totalling "
    "count counts counted single double part portion majority rest remainder remaining set "
    "series string sequence batch list average combined separate individual distinct different "
    "various multiple additional further about approximately roughly nearly almost exactly "
    "precisely around under over apart altogether together"
)
_ORDER_AND_TIME = _w(
    "first second last next previous prior earlier earliest later latest following subsequent "
    "subsequently preceding preceded precedes followed follows succeeding initial initially final "
    "consecutive successive simultaneous simultaneously back early late long longer "
    "longest short shorter shortest brief briefly ago daily nightly weekly hourly local standard "
    "daylight eastern central mountain pacific zone zones offset clock o'clock hrs hr min mins "
    "sec secs span spans spanned spanning spread lasting lasted lasts last duration durations "
    "length lengths gap gaps apart elapsed elapse immediately soon shortly "
    "midway midday date dated dates dating time times timed timing starts start started starting "
    "begin begins began begun beginning end ends ended ending runs stretch "
    "stretches stretched continue continued continues continuing continuous continuously pause "
    "overnight inclusive paused interval intervals calendar "
    "year's day's night's evening's same middle"
)
_RECORD_TALK = _w(
    # what is in the records
    "phone phones telephone telephones cellphone cellphones handset handsets device devices line "
    "account accounts user users username usernames handle handles name names named display "
    "number's app apps application applications platform service services sim data database "
    "databases table row rows report extraction extractions extract extracted backup "
    "inbox outbox folder album gallery draft drafts content "
    "contents text's word words worded wording character characters emoji emojis "
    "line lines mark subject caption captions captioned title titled "
    "label labeled labelled media audio voice memo memos "
    "gif gifs sticker stickers document documents pdf jpeg jpg png copy copies version "
    "receipt receipts indicator status state states id identifier "
    "registered print printed printout page pages screen "
    # who took part
    "sender senders recipient recipients participant participants party parties "
    "caller callers callee side sides end ends "
    # kinds
    "outgoing incoming inbound outbound missed answered unanswered unreturned returned rejected "
    "declined accepted completed connected disconnected blocked unread read delivered "
    "undelivered pending direct one-to-one individual plain native "
    "blank empty identical unsaved saved unknown unlisted international toll video cellular "
    "original attached unedited edited forwarded quoted full complete entire whole partial active "
    "automatic automatically two-way one-way one-sided "
    # what a record, a phone or a party does in the records
    "send sends sent sending receive receives received receiving call calls called calling text "
    "texts texted texting message messages messaged messaging write writes wrote written writing "
    "say says said saying state states stated stating reply replies replied replying respond "
    "responds responded responding answer answers answered answering exchange exchanges exchanged "
    "exchanging contact contacts contacted contacting place places placed placing make makes made "
    "making dial dials dialed dialled dialing dialling redial redialed phone phoned phoning ring "
    "rings rang ringing forward forwards forwarding post posts posted posting upload "
    "uploads uploaded uploading download downloads downloaded share shares shared sharing attach "
    "attaches attaching record records recorded recording log logs logged logging list lists "
    "listed listing stores stored storing save saves saving show shows showed shown showing "
    "reflect reflects reflected reflecting indicate indicates indicated indicating contain "
    "contains contained containing hold holds holding include includes included appear "
    "appears appeared appearing exist exists existed existing document documents documented "
    "documenting bear bears "
    "bore bearing occur occurs occurred occurring happen happened create creates "
    "created creating modify modified edit open opens opened opening react reacts reacted "
    "unlock unlocks unlocked unlocking receive "
    "remain remains remained remaining make up consist "
    "consists consisted consisting comprise comprises comprised comprising amount amounted "
    "covers covering reach reaches reached reaching use uses used using speak speaks "
    "spoke spoken speaking talk talks talked talking communicate communicates communicated "
    "communicating connect connects connecting attempt attempts "
    "attempted attempting correspond corresponds "
    "corresponding match matches matched matching reference according "
    "account accounts accounted involving between add adds added adding "
    "join joined joining receive join unlock "
    "view viewed views viewing mark marked marks marking "
    "recovered recover separated separate separates separating"
)
# a report about the phone's records, and what an extraction tool did with them
_MORE_RECORD_TALK = _w(
    "alarm alarms reminder reminders appointment appointments keyword keywords term terms query "
    "queries bookmark bookmarks tab tabs web page thumbs-up thumbs-down lowercase uppercase "
    "capitals percent percentage minimum maximum highest lowest greatest largest smallest busiest "
    "difference sum outnumber outnumbers outnumbered yield yields yielded reveals revealed "
    "identifies denotes denoted assigned queued sit sits front rear type types kind kinds format "
    "instance instances occasion occasions successful successfully unsuccessful correspondent "
    "counterpart weekday weekdays moment moments instant exact precise rounded stamped epoch unix "
    "onward onwards mid halfway respective members profile avatar powered restarted rebooted "
    "locked modification modifications "
    "read reads reading gives arrive arrives arrived "
    "arriving arrival display displays displayed displaying tally tallies "
    "tallied registers registered note notes coincide coincides coincided overlap overlaps "
    "overlapped overlapping repeat repeats repeated repeating resend resent transmit transmits "
    "transmitted transmitting transmission transmissions initiate initiates initiated initiating "
    "originate originates originated originating terminate terminates terminated terminating "
    "conclude concludes concluded commence commences commenced commencing disconnect disconnects "
    "archive archived archives pinned starred muted routed diverted synced played plays change "
    "changes changed changing enabled disabled activated expired expires reset update updated "
    "updates typed typing composed exceed exceeds exceeded equal equals equaled averages averaged "
    "averaging sequential chronological reverse default visible available unavailable unopened "
    "precede follow falls creation direction directions traffic activity filename filenames "
    "thumbnail thumbnails size sizes bytes kilobytes megabytes kb mb gb serial imei imsi digits "
    "digit prefix mailbox channel channels server servers session sessions feature mode wi-fi "
    "wifi bluetooth mobile wireless landline landlines url urls ids"
)
# the things a phone, an app or an extraction report has in it
_THINGS = _w(
    "recents favorites metadata header headers body bodies bubble bubbles field fields column "
    "columns value values flag flags tag tags entry entries item items element elements artifact "
    "artifacts file files directory path category categories code codes passcode link links "
    "address addresses book camera lens image images clip clips roll battery storage memory card "
    "sim network carrier keyboard notification notifications alert alerts banner badge ringtone "
    "invitation invitations invite invites follower followers story stories reel reels comment "
    "comments like likes feed hashtag hashtags cache cookie cookies calendar transcript "
    "transcripts transcription trash junk spam archive hit hits result results match matches "
    "chat chats channel channels window windows app's log's phone's device's "
    "group's thread's message's chat's text's call's contact's account's user's sender's "
    "accompanied accompanies accompanying timestamped cancelled "
    "canceled snap snaps subscriber's subscriber nowhere "
    "subscribers statistics downloading chatted chatting volume oldest newest "
    "smartphone smartphones tablet multimedia attachment attachments connection connections log "
    "logs portion slot menu button tone beep greeting"
)
# everyday words for what records do, how many there are and how they stand to each other
_ORDINARY = _w(
    "author authors authored authoring capture captures captured capturing retain retains "
    "retained invites tagged greeted transferred relayed dispatched paired restored renamed "
    "launched launches launching close closes closed closing resume resumes resumed resuming "
    "trail trails trailed lag lags lagged predate predates predated postdate postdates postdated "
    "precedes straddle straddles straddled bracket brackets constitute constitutes constituted "
    "represent represents represented rank ranks ranked schedule scheduled schedules apply applied "
    "pulled present inactive idle dormant silent addressed depict depicts depicted "
    "disclose discloses disclosed document's expressed measured measures extracting extracted "
    "archiving unlocking installing uninstalling finish finished finishes finishing completes "
    "complete completing return returns returned returning failed fail fails failing succeeded "
    "wrapped scrolled monthly yearly annual annually weekly combined collectively jointly "
    "separately individually apiece versus against amongst beyond ahead behind mutual unique "
    "encrypted standard regular animated scanned sized numeric alphanumeric anonymous restricted "
    "private withheld frequent whole nonzero zero-second ephemeral temporary permanent "
    "secondary primary main alternate alternating alternated alternately interspersed "
    "interrupted uninterrupted attempt's sender's reached reaching greatest whether how "
    "namely specifically accordingly likewise similarly conversely instead "
    "rather next-to-last penultimate opposite back-and-forth screenshot screenshots swipe "
    "swiped tapped tap toggled toggle pressed press playback recipient's caller's reflects "
    "ascending descending sorted sort filtered filter"
)
_REPORT_TALK = _w(
    "report reports reported affidavit paragraph paragraphs footnote footnotes section sections "
    "exhibit exhibits appendix finding findings above below described quoted noted stated "
    "forensic forensically software logical physical filesystem raw hash "
    "historical toll billing carrier's detail details detailed browser website internet produced "
    "performed preserved converted generated parsed exported dated setting settings timer "
    "disappearing auto automatic installed uninstalled install communication recent "
    "recently otherwise unless marked based "
    "provider provider's"
)
# words that are plain only in a record's own phrase: "left a voicemail", never "left at noon"
_RECORD_NOUN = (
    r"(?:messages?|texts?|i?messages?|calls?|voicemails?|repl(?:y|ies)|responses?|photos?"
    r"|photographs?|pictures?|images?|videos?|screenshots?|recordings?|chats?|threads?"
    r"|conversations?|exchanges?|e-?mails?|posts?|sms|mms)\b"
)
_PHRASES = re.compile(
    rf"\b(?:left(?=\s+(?:[\w@.'\u2019+-]+\s+){{0,5}}?(?:voicemails?|messages?)\b)"
    r"|(?:went|go|goes|gone|going)\s+(?:unanswered|unread|unreturned|(?:straight\s+|directly\s+)?to\s+"
    r"voicemail)"
    rf"|{_RECORD_NOUN}\s+(?:that\s+|which\s+)?(?:came|comes|went|ran|runs?|got)"
    r"|(?:ran|runs?|running)\s+(?:for\s+|from\s+|to\s+)?(?=(?:about\s+|over\s+|nearly\s+|just\s+)*(?:\d|one\b|two\b|three\b|four\b|five\b|six\b|seven\b"
    r"|eight\b|nine\b|ten\b|an?\s+(?:second|minute|hour)))"
    r"|(?:took|takes?|taken|taking)\s+place"
    rf"|{_RECORD_NOUN}\s+(?:(?:was|were|is|are)\s+)?taken"
    r"|(?:got|gets?)\s+no\s+(?:reply|response|answer)"
    rf"|group\s+(?={_RECORD_NOUN})|(?:in|to)\s+(?:the|a)\s+group(?=\s*(?:[,.;\"\u201c]|$|named|called))"
    r"|turned\s+(?:on|off)(?=\s+(?:at|on|by)\b|\s*[,.]|$)"
    rf"|(?:came|comes)\s+(?:the|a|an|another)\s+(?:\w+\s+)?{_RECORD_NOUN}"
    r"|comes?\s+(?=(?:about\s+|just\s+)?(?:\d|one|two|three|four|five|six|seven|eight|nine|ten)\b)"
    rf"|took\s+(?:part\s+)?in\s+(?:the|a|an|this|that)\s+(?:[\w-]+\s+){{0,2}}?{_RECORD_NOUN}"
    r"|(?:carries|carried|bears|bore)\s+(?=(?:the|a|an)\s+(?:[\w'\u2019]+\s+){0,2}(?:,\s+)?(?:status|time|date|timestamp"
    r"|caption|label|mark|tag)\b)|(?<=,\s)tag\b"
    r"|(?:dropped|rose|fell|grew|increased|decreased)\s+(?:to\s+|from\s+)(?=\d)|tried\s+(?=[\d(+@])"
    rf"|(?<!\bhis\s)(?<!\bher\s)new\s+(?=(?:[\w-]+\s+)?{_RECORD_NOUN}|contacts?\b|group\s+chat)"
    r"|location\s+pins?|the\s+letter\s+(?=[A-Z]\b)|capture\s+(?:date|time)s?"
    r"|lies\s+between|in\s+a\s+row|hung\s+up|picked\s+up(?=\s*(?:[,.]|at\b|after\b|on\b|$))"
    r"|airplane\s+mode|area\s+codes?|contact\s+cards?|voicemail\s+box"
    r"|(?:heart|like|laugh|haha|thumbs?[- ](?:up|down))\s+(?=reactions?|emojis?)"
    r"|thumbs?\s+(?:up|down)|[\w-]+\s+emojis?"
    r"|(?:whatsapp|signal|telegram|imessage|facebook|instagram|mms|sms)\s+group|group(?=\s+,)"
    r"|(?:court\s+orders?|(?:search\s+)?warrants?|subpoenas?)(?!\s+for\b)"
    r"|(?:extraction|forensic)\s+tools?|raw\s+values?|camera\s+roll|(?:photo|media)\s+library"
    r"|(?:e-?mail|ip)\s+address(?:es)?|a\s+couple\s+of|work\s+week|(?:private|failed)\s+(?="
    rf"{_RECORD_NOUN}|group\b)|(?:group|chat)\s+members?|members?\s+of\s+the\s+(?=group|chat)"
    r"|(?:accounts?|numbers?|usernames?|handles?)\s+associated\s+with"
    r"|(?:was|were|is|are)\s+found\s+(?=(?:on|in)\b)"
    r"|groups?(?!\s+(?:called|dialed|phoned|used|contacted|spoke|texted|messaged|exchanged|placed))"
    r"|in\s+(?:chronological|sequential|date|time|reverse|ascending|descending|that)\s+order"
    rf"|traded(?=\s+(?:[\w-]+\s+){{0,3}}?{_RECORD_NOUN})|missing(?=\s+(?:an?|the|his|her)\s+call)"
    r"|tried\s+to(?=\s+(?:call|reach|text|message|phone|dial|contact|ring)\b)|stood\s+at(?=\s+\d)"
    r"|took(?=\s+(?:\d+|\w+)\s+(?:seconds|minutes|hours|days)\s+to\s+(?:answer|reply|respond))"
    r"|invited(?=[^,;.]*\b(?:group|chat|channel)\b)"
    rf"|(?:carrying|carries)\s+(?=(?:an?|the|no|one|two|three)\s+(?:\w+\s+){{0,2}}?"
    rf"(?:attachments?\b|files?\b|captions?\b|{_RECORD_NOUN}))"
    r"|belong(?:s|ed)\s+to(?=\s+(?:the|an?)\s+(?:\w+\s+)?(?:group|chat|channel|thread)\b)"
    r"|back(?:ed|s)?\s+up(?=\s+(?:to|on|at)\b)|(?:log|book|list|folder|inbox|thread)\s+held"
    rf"|{_RECORD_NOUN}\s+(?:from|to)\s+(?:[^\s,;]+\s+){{1,3}}?came(?=\s+(?:at|on|in)\b)"
    r"|voicemails?\b[^.;]{0,40}?\bleft(?=\s+(?:at|on|\d))|(?:hours?|minutes?|days?)\s+lie"
    rf"|found(?=\s+(?:that\b|(?:an?|no|one|two|three|\d+)\s+(?:[\w-]+\s+){{0,3}}?{_RECORD_NOUN}))"
    r"|(?:photo|photograph|picture|image|video|screenshot)s?\b[^.;,]{0,60}?\b(?:was|were)\s+taken"
    r"(?=\s+(?:at|on|between|with|from)\b)|(?:are|is|were|was)\s+given\s+(?=(?:in|as)\b)"
    r"|moved\s+to(?=\s+(?:the\s+)?(?:\w+\s+)?(?:folder|album|trash|archive|recently\s+deleted)\b)"
    r"|(?:seconds?|minutes?|hours?|days?|weeks?|months?)\s+passed\b"
    r"|(?:phones?|devices?|handsets?|extractions?)\s+(?:identified|designated)(?=\s+(?:as\b|[A-Z\d]))"
    r"|fall\s+(?=(?:within|between|inside|on)\b)|drew(?=\s+(?:an?|no)\s+(?:reply|response|answer)\b)|live\s+photos?|short\s+codes?|heard\s+back(?=\s+from\b)|picks?\s+up\s+again|goes\s+back\s+to|cut\s+off"
    r"|on\s+the\s+line(?=\s+with\b)|went\s+out(?=\s+to\b)|changed\s+hands"
    rf"|(?:got|gets?)\s+(?=(?:an?|the|one|two|three|four|five|\d+)\s+(?:[\w-]+\s+){{0,3}}?"
    rf"{_RECORD_NOUN})|(?:came|come|comes)\s+(?:in|through|back)"
    r"|(?:run|runs|ran|come|comes|came)\s+to(?=\s+[\d,]+\b)|stops?\s+at(?=\s+(?:message|\d))"
    r"|(?:keypad|lock|home|splash)\s+screen|do\s+not\s+disturb|most\s+frequently"
    r"|(?:[\w-]+\s+){1,2}emojis?"
    r"|pen[- ]registers?|(?:sim|memory|sd)\s+card"
    r"|toll[- ]free|question\s+mark|could\s+not\s+be|returned\s+the)\b",
    re.I,
)
# The examiner's or the writer's own finding adds nothing to the record it introduces: "Agents
# identified a WhatsApp call", "A review of the phone showed that", "the seized phone".
_FINDER = (
    r"(?:(?:your|the|this|an?)\s+(?:affiant|examiner|analyst|undersigned)|affiant|examiners|I|we"
    r"|investigators|agents|detectives|analysts)"
)
_FINDING = re.compile(
    rf"\b{_FINDER}\s+(?:also\s+|then\s+|later\s+)?(?:found|locat(?:ed|es)|identif(?:ied|ies)"
    r"|not(?:ed|es)|count(?:ed|s)|tall(?:ied|ies)|recovered|(?<=\b[Ii]\s)(?:saw|observed|reviewed)"
    r"|(?<=\b[Ww]e\s)(?:saw|observed|reviewed)|scrolled\s+through|documented|recorded)\s+"
    rf"(?=that\b|(?:[\w.'\u2019-]+\s+){{0,5}}?(?:{_RECORD_NOUN}|contacts\b))"
    r"|\b(?:(?:an?|the|my|our|your|this)\s+)?(?:(?:affiant's|examiner's|agent's|detective's"
    r"|detective|forensic|further|later|subsequent|manual|full|closer|physical)\s+){0,3}"
    r"(?:review|analysis|examination|inspection|processing)\s+of\b"
    r"|(?<=\bthe\s)seized\s+(?=(?:phone|cellphone|handset|device|smartphone|telephone)s?\b)",
    re.I,
)
_PLAIN = (
    _GRAMMAR
    | _AMOUNT
    | _ORDER_AND_TIME
    | _RECORD_TALK
    | _MORE_RECORD_TALK
    | _THINGS
    | _ORDINARY
    | _REPORT_TALK
    | _RECORDS
    | _CALENDAR
    | _BEFORE_NOUN
    | _ENDS
    | _RECORD_ACTS
) - _w("may march work missing")  # the months have a capital; "at work", "went missing"
# what a time or a role may be told by without naming anything off the phone
_RECORDS_OWN = _CALENDAR | _w(
    "calendar caller callee sender recipient recipients participant participants creation receipt "
    "transmission start end beginning middle midpoint close first second third last final log's "
    "app's alarm reminder timestamp timestamps backup reboot installation archiving "
    "sending dialing missing of the a its they it"
)
# beside a quote these only introduce it ('warned REYES, "stay off the phone"')
_INTRODUCES = _w(
    "ask asks asked asking tell tells told telling warn warns warned warning add adds added "
    "remark remarked comment commented note noted explain explained announce announced continue "
    "advise advises advised inform informs informed greet greets greeted joke joked question "
    "questions exclaim exclaimed inquire inquired offer offered"
)
# "sent the text, but she had not": what follows a contrast is about the world unless it names a
# record, an act on the phone, a number or a time.
_CONTRAST = re.compile(r"\b(?:but|though|although|yet|whereas|while)\s+([^,;:\"\u201c]+)", re.I)
_ON_THE_PHONE = (
    (_RECORDS | _THINGS | _RECORD_ACTS | _CALENDAR | _AMOUNT)
    - _w(
        "it then now had was were did went nothing anything something everything set about over "
        "under around"
    )
) | _w("connect connected unread unopened unanswered completed later earlier until before after")


def _aside(bare: str) -> str | None:
    """What a claim adds after "but" or "though" in words that name nothing on the phone ("but
    she was late", "though nothing had been delivered")."""
    for m in _CONTRAST.finditer(bare):
        said = _words(m.group(1))
        if not any(w.casefold() in _ON_THE_PHONE or re.search(r"\d", w) for w in said):
            return " ".join(m.group(0).split()[:7]).rstrip(".")
    return None


# listed words that are also places or people off the phone: "at the store", "to his party"
_ALSO_A_PLACE = _w(
    "store stores front back side sides post posts station address addresses service services "
    "party parties window windows line lines button book channel court screen body bodies store's "
    "store"
)
_LOWER_WORD = re.compile(r"(?<![\w@.+/#$_'\u2019-])[a-z][a-z'\u2019-]*(?![\w@_/]|\.\w)")
_FIRST_CLAUSE = re.compile(  # "Desperate to reach her, REYES ..."
    r"^\W*([A-Z][a-z]+)(?=\s+(?:to|with|by|about|of|over|and|from|for)\s[^,]*,)"
)
_FIRST_WORD = re.compile(r"^\W*([A-Z][a-z]+(?:ly|ing|ed))\b(?!\s+[a-z])")


def _unlisted(bare: str, quoted: bool, labels: Set[str]) -> str | None:
    """The first word of the claim that is on none of the lists above, with the word before it. A
    label's own noun is the document's ("the BELMONT SITE theft")."""
    for label in labels:
        bare = re.sub(rf"\b{re.escape(label)}(?=\W)(?:{_LABEL_NOUN.pattern})?", " , ", bare)
    plain = guard._CLOCK.sub(" ", guard._DATE.sub(" ", bare))
    plain = _PHRASES.sub(" , ", plain)
    for first in (_FIRST_WORD, _FIRST_CLAUSE):
        if (m := first.match(plain)) and m.group(1).casefold() not in _PLAIN:
            return m.group(1)
    for m in _LOWER_WORD.finditer(plain):
        word = m.group(0).strip("'\u2019-")
        if _is_plain(word) or quoted and word in _INTRODUCES:
            continue
        before = plain[: m.start()].split()[-1:]
        joined = before if before and before[0].isalpha() else []
        return " ".join([*joined, word])
    return None


def _is_plain(word: str) -> bool:
    """On a list, whole or, for a hyphened word ("41-second", "back-to-back"), in every part;
    a possessive is read without its ending and "didn't" as "did"."""
    word = re.sub(r"(?:['\u2019]s|n['\u2019]t)$", "", word)
    return word in _PLAIN or "-" in word and all(p in _PLAIN for p in word.split("-") if p)


def _bare(text: str) -> str:
    """The claim with its quoted words and the words of a phone's label ("the SALE PHONE") taken
    out; a label in quote marks ("TARGET PHONE") stays."""

    def label_or_gap(m: re.Match[str]) -> str:
        return m.group(1) if guard._labels_only(m.group(1)) else " , "

    out = guard._QUOTE.sub(label_or_gap, text)
    return _PHONE_LABEL.sub("", _SINGLE_QUOTED.sub(label_or_gap, out))


def defined_labels(paragraphs: Iterable[str]) -> frozenset[str]:
    """The labels a document defines in its own words (`(the "SEARCH")`), line breaks folded."""
    return frozenset(
        " ".join((m.group(1) or m.group(2)).split()).rstrip(".,")
        for text in paragraphs
        for m in _DEFINED.finditer(text)
    )


def _dated_by_label(rest: str, labels: Set[str]) -> str | None:
    """The words after "before", "the night of" and the like when they are a label of the
    document, on its own or with one plain noun ("the BELMONT SITE theft")."""
    for label in labels:
        m = re.match(rf"\s+(?:the\s+)?{re.escape(label)}(?![\w'\u2019-])", rest)
        if m is None:
            continue
        noun = _LABEL_NOUN.match(rest, m.end())
        for x in filter(None, (m, noun)):
            if _AFTER_LABEL.match(rest, x.end()):
                return rest[: x.end()]
    return None


def _words(s: str) -> list[str]:
    return [t.strip(".'’\"“”") for t in _TOKEN.findall(s)]


def _names_a_record(words: list[str], among: frozenset[str] = _RECORDS) -> bool:
    return any(w.casefold() in among for w in words)


def _plain_noun(word: str) -> bool:
    return word.isalpha() and word.islower() and word not in _CALENDAR | _RECORDS | _DETERMINERS


def _outside_event(bare: str, labels: Set[str] | None = None, timing: bool = False) -> str | None:
    """The words that date the claim by something other than a date, a time or a record ("before
    the assault", "the night of the LOCKER BURGLARY"); None when every such phrase names one.
    With `labels`, the ones the document defines date it too, and so does the extraction; for a
    `timing` claim, never by a count of days."""
    records = _RECORDS - _NOT_BESIDE_A_TIME | (_EXTRACTION if labels is not None else frozenset())
    whole_days = timing and not guard._CLOCK.search(bare)  # beside a clock time it reads neither
    for m in _WHEN.finditer(bare):
        if labels and not m.group(0).isupper():  # never in a claim written all in capitals
            if label := _dated_by_label(bare[m.end() :], labels):
                if whole_days and (days := _WHOLE_DAY.search(bare[: m.end()])):
                    return " ".join([*days.group(0).split(), *label.split()])
                continue
        named: list[str] = []
        for t in _words(bare[m.end() :]):
            low = t.casefold()
            if not t or t in ",;:()\u2013\u2014" or low in _ENDS and named:
                break
            if low in _DETERMINERS and any(n.casefold() not in _BEFORE_NOUN for n in named):
                break  # the claim's next part ("After the SEARCH the phone ...")
            named.append(t)
            if len(named) == 7:
                break
        content = [n for n in named if n.casefold() not in _BEFORE_NOUN]
        if content and content[0] in _PLAIN and re.search(r"(?:ing|ed)$", content[0]):
            continue  # "after receiving", "when converted from UTC": a record's own verb
        if content and all(n.casefold() in _RECORDS_OWN for n in content):
            continue  # "as the caller", "after its creation", "during calendar year 2020"
        if not content or re.search(r"\d", content[0]):
            continue
        if content[0].casefold() in _CALENDAR and not (  # "the November burglary"
            content[0][0].isupper() and len(content) > 1 and _plain_noun(content[1])
        ):
            continue
        if _names_a_record(content, records) or content[0].startswith("@"):
            continue
        return " ".join([*m.group(0).split(), *named])
    return None


def is_paper(source: str) -> bool:
    """The source named is a record or a part of the document, not a person."""
    return _names_a_record(_words(source), _RECORDS | _PAPERS | _w("receipt log logs system"))


def _person_says(bare: str) -> str | None:
    for m in _SAYS.finditer(bare):
        source = re.split(r"[,;:(]", bare[m.end() :], maxsplit=1)[0].split()[:8]
        if not is_paper(" ".join(source)):
            return " ".join([*m.group(0).split(), *source[:4]])
    return None


def _somewhere(bare: str) -> str | None:
    """The words that say where something was, in the world and not in the records."""
    for m in _AT.finditer(bare):
        what = m.group("what").split()
        first = what[0]
        if first.islower() and _is_plain(first) and first not in _ALSO_A_PLACE:
            continue  # any word off the lists moves the claim by itself
        if any(
            w.casefold() in among for w in what for among in (_RECORDS, _NOT_A_PLACE, _CALENDAR)
        ):
            continue
        if any(ch.isupper() for ch in first) and not (m.group("near") or m.group("at")):
            # "from REYES", "in Signal": who, or which app; "in Cleveland" is a place, and so is
            # "from Newark" once the claim says who called whom
            into = m.group(0).lower().startswith("in ")
            if not into and (m.group("the") or not _BOTH_SIDES.search(bare[: m.start()])):
                continue
            capital = [w for w in what if w[0].isupper()]
            if guard._labels_only(first) or any(
                w.casefold() in _NO_PLACE
                or _is_plain(w.casefold())
                or re.search(r"\d", w)
                or w.endswith(("'s", "\u2019s"))
                for w in capital
            ):
                continue
        if first.islower() and not (m.group("the") or m.group("near")):
            continue
        if m.group("at") and not m.group("the") and guard._labels_only(first):
            continue
        return " ".join(m.group(0).split())
    return None


def _to_someone(bare: str) -> str | None:
    """A party named only by who they are ("to his parole officer"): no record says that."""
    for m in _TO.finditer(bare):
        who = m.group(1).split()
        if who[0] in _PLAIN - _ALSO_A_PLACE:  # "to her that says", "to the start of"
            continue
        if not any(w in among for w in who for among in (_RECORDS, _NOT_A_PLACE)):
            return " ".join(m.group(0).split())
    return None


def _done(bare: str) -> str | None:
    """An act no phone records, beside the record the claim is about ("and picked up the bag",
    "confirming the deal")."""
    for m in _DOING.finditer(bare):
        if (m.group("ing") or m.group("past")) not in _RECORD_ACTS | _PLAIN:
            return " ".join([*m.group(0).split(), *bare[m.end() :].split()[:2]]).strip(" ,.;:")
    return None


def _counts_something_else(bare: str) -> str | None:
    """What a count claim counts when none of its numbers counts records ("nine wristwatches")."""
    plain = guard._CLOCK.sub(" , ", guard._DATE.sub(" , ", bare))
    plain = re.sub(
        r"\b(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:,?\s+\d{4})?",
        " , ",
        plain,
        flags=re.I,
    )
    among = _RECORDS | _PHONES if _names_a_record(_words(bare), _EXTRACTION) else _RECORDS
    seen = None
    for m in _COUNTED.finditer(plain):
        counted = m.group(1).split()
        if _names_a_record(counted, among) or _is_plain(counted[0]):
            return None  # any other word that is not plain moves the claim by itself
        seen = seen or " ".join(m.group(0).split()[:3])
    return seen


def rests_outside(
    text: str, claim_type: ClaimType | str, labels: Set[str] = frozenset()
) -> tuple[ClaimType, str] | None:
    """The type a proposed claim gets instead of the model's, and the claim's own words that say
    something the phone's records do not hold; None when the model's type stays. Only ever for a
    communication, timing or count claim, and only ever to another type. `labels` are the ones the
    whole document defines (`defined_labels`)."""
    kind = ClaimType(claim_type)
    if kind not in CODE_SUPPORT_TYPES:
        return None
    bare = _FINDING.sub(" ", _bare(text))
    quoted = guard._quote(text) or any(
        not guard._labels_only(m.group(1)) for m in _SINGLE_QUOTED.finditer(text)
    )

    def said(m: re.Match[str]) -> str:
        return " ".join(re.sub(r"^['\u2019]s?\s", "", m.group(0)).split())

    if m := _ROLE.search(bare):
        return ClaimType.ROLE, said(m)
    if (m := _SENT_SOMEONE.search(text)) and not _names_a_record(m.group(0).split()[1:]):
        return ClaimType.ROLE, said(m)
    if m := _READING.search(bare) or (None if quoted else _RETOLD.search(bare)):
        return ClaimType.CONTENT_MEANING, said(m)
    if m := _RETOLD_THEN_QUOTE.search(text):
        return ClaimType.CONTENT_MEANING, " ".join(m.group(0)[:-1].split())
    if m := _WHO.search(bare):
        return ClaimType.IDENTITY, said(m)
    if words := _to_someone(bare):
        return ClaimType.IDENTITY, words
    if m := _DELETED.search(bare) or _PLACE.search(bare) or _ACT.search(bare):
        return ClaimType.EVENT, said(m)
    if m := _ENDED.search(bare):
        return ClaimType.ABSENCE, said(m)
    if words := (
        _outside_event(bare, labels, kind is ClaimType.TIMING)
        or _person_says(bare)
        or _somewhere(bare)
        or _done(bare)
        or _aside(bare)
    ):
        return ClaimType.EVENT, words
    if kind is ClaimType.COUNT and (words := _counts_something_else(bare)):
        return ClaimType.EVENT, words
    phone_things = _RECORDS | _EXTRACTION | _PHONES | _THINGS
    known = guard._FILE.sub(" file ", bare)
    for label in labels:  # "the SEARCH" is the document's event, never a search on the phone
        known = re.sub(rf"\b{re.escape(label)}\b", " , ", known)
    if not (quoted or _names_a_record(_words(known), phone_things) or _SPOKEN.search(known)):
        return ClaimType.EVENT, " ".join(text.split()[:6])
    if words := _unlisted(bare, quoted, labels):
        return ClaimType.EVENT, words
    return None

"""The time zone a government document states for all its times ("All dates and times in this
affidavit are in Coordinated Universal Time (UTC)."), read by code. No model is involved.

A claim that writes no zone beside its time was read in the phone's zone whatever the document
said, so a true claim from a document that keeps UTC came out Contradicted (find I5 of
2026-12-30). Overseer's ruling: read the zone the document writes, by a closed list of names and
forms; anything else that gives the document's times a zone means a dated claim is not tested,
never that it is read in the phone's zone.

`statements` finds every sentence that gives times a zone and says which it reads:
- read: the whole sentence is one of a few plain forms about this document's own times ("all
  times ... are in ZONE", "I converted all times to ZONE") and ZONE is on the closed list;
- not read: any other sentence that names a zone, an offset or a time zone away from a clock time,
  whatever else it says ("UTC applies", "The software was set to UTC"), and any other sentence
  whose subject is the document's times, whether or not it names a zone ("All times are the
  server's"). Let through is a closed list: a phone set to its own zone, a place that lies in one, a
  zone's word inside a name, and "The times of the calls are listed below".
A zone right beside a clock time ("at 9:07 p.m. EST") says nothing of other times. Words in
quotation marks are a message's, not the document's, unless they are a zone and no more.

`document_zone` settles a document: its one zone, None when it states none, or Unread when any
sentence is not read or two disagree. A zone the claim writes beside its own time always comes
first (core/audit/assumption_filler.py `written_zone`)."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, replace
from functools import lru_cache

# How a document writes each zone on the closed list -> the name the filler's WRITTEN_ZONES and
# the timeline know it by. An abbreviation counts in capitals only.
_ABBR = r"(?-i:UTC|GMT|AKST|AKDT|HST|[ECMP][SD]T|[ECMP]T)"
_REGION = r"(?:eastern|central|mountain|pacific)"
_NAMED = (
    r"(?:coordinated\s+universal\s+time|universal\s+time,?\s+coordinated|greenwich\s+mean\s+time"
    rf"|{_REGION}(?:\s+(?:standard|daylight))?(?:\s+time)?)"
)
# "UTC+0", "UTC+00:00" are UTC; any other offset is no name on the list
_ZERO = r"(?-i:UTC|GMT)\s*[+\-\u2212\u00b1]\s*0{1,2}(?::?00)?(?!\d)"
_BOTH = r"(?-i:([ECMP])ST)\s*(?:/|or|and)\s*(?-i:([ECMP])DT)"
# a city's clock, as people write it: "Chicago time". The overseer chose these eight from the
# public time zone database (2026-12-30); any other place before "time" is not read. A capital
# "Time" that a name goes on from ("Chicago Time Deli") is no zone.
CITY_TIMES = {
    "new york time": "America/New_York",
    "chicago time": "America/Chicago",
    "denver time": "America/Denver",
    "los angeles time": "America/Los_Angeles",
    "phoenix time": "America/Phoenix",
    "detroit time": "America/Detroit",
    "anchorage time": "America/Anchorage",
    "honolulu time": "Pacific/Honolulu",
}
_CITY = r"(?:New\s+York|Chicago|Denver|Los\s+Angeles|Phoenix|Detroit|Anchorage|Honolulu)"
CITY_TIME = (
    rf"(?-i:{_CITY}"
    r"\s+(?:time\b|Time\b(?!\s+[A-Z][a-z])))"
)
_IANA = r"(?-i:America/(?:New_York|Chicago|Denver|Los_Angeles))"
_ONE_ZONE = rf"(?:{_ZERO}|{_BOTH}|{_IANA}|{CITY_TIME}|{_NAMED}|{_ABBR}\b)"
_ALSO = rf"(?:\s*[(\[]\s*(?:{_ZERO}|{_BOTH}|{_IANA}|{CITY_TIME}|{_NAMED}|{_ABBR})\s*[)\]])?"
_ZONE = rf"(?P<zone>{_ONE_ZONE}{_ALSO})(?:\s+(?:time\s+)?zone)?"

_DOC = (
    r"(?:affidavit|document|report|complaint|application|declaration|statement|warrant|"
    r"memorandum|narrative|indictment|filing|motion|summary)"
)
_TIMES = (
    r"(?:(?:dates?\s*(?:and|/|&)\s*)?times(?:\s*(?:and|/|&)\s*dates)?|dates?\s*(?:/|&|and)\s*time"
    r"|time[\s-]?stamps?|clock\s+times|times\s+of\s+day)"
)
_SAID = (
    r"(?:stated|listed|given|referenced|referred\s+to|described|shown|set\s+(?:forth|out)|reported"
    r"|used|mentioned|noted|cited|contained|provided|included|expressed|appearing|presented)"
)
# never "below" or "above": those are one table's or list's times, not the document's
_HERE = rf"(?:(?:in|throughout|within|of)\s+this\s+{_DOC}|herein)"
_UNLESS = r"unless\s+(?:otherwise\s+)?(?:noted|stated|indicated|specified|marked)(?:\s+otherwise)?"
# "Unless a time is marked UTC, ...": a zone the claim writes beside its time comes first anyway
_LEAD = (
    rf"(?:(?:please\s+)?note(?:\s+that)?\s*[:,]?\s+|{_UNLESS}\s*,\s+"
    rf"|unless\s+a\s+time\s+is\s+marked\s+{_ONE_ZONE}\s*,\s+"
    r"|for\s+(?:clarity|consistency|ease\s+of\s+reference|convenience)\s*,\s+)*"
)
# "all times", "the times in this affidavit", "times herein": all of them, or this document's
_SUBJECT = (
    rf"(?:all\s+(?:of\s+the\s+)?(?:{_TIMES}|dates)(?:\s+{_SAID})?(?:\s+{_HERE})?"
    rf"|(?:(?:the|any)\s+)?{_TIMES}(?:\s+{_SAID})?\s+{_HERE})"
)
_FROM = rf"(?:\s+from\s+{_ONE_ZONE}{_ALSO})?"  # "converted from UTC to Eastern Time"
_VERB = (
    r"(?:\s+(?:are|is|were|have\s+been|will\s+be)"
    r"(?:\s+(?:all|also))?"
    rf"(?:\s+(?:converted{_FROM}|{_SAID}|recorded|displayed|written))?"
    r"(?:\s+(?:are\s+)?(?:in|to|as|on|using))?(?:\s+the)?)?"
)
# "Pacific time, the time the phones themselves kept": why, not an exception
_WHY = (
    r"(?:\s*,\s*the\s+(?:local\s+)?time\s+(?:zone\s+)?(?:that\s+)?the\s+(?:tele)?phones?"
    r"(?:\s+themselves|\s+itself)?\s+(?:kept|used|recorded|(?:was|were)\s+set\s+to))?"
)
_PLAIN = re.compile(
    rf"[\s(\[]*{_LEAD}{_SUBJECT}{_VERB}\s*:?\s+{_ZONE}{_WHY}(?:\s*,?\s+{_UNLESS})?[\s.;)\]]*",
    re.IGNORECASE,
)
_CONVERTED = re.compile(
    rf"[\s(\[]*{_LEAD}(?:I|your\s+affiant|the\s+affiant|affiant)\s+(?:have\s+|has\s+)?"
    rf"(?:converted|adjusted|changed)\s+{_SUBJECT}{_FROM}\s+(?:in)?to\s+{_ZONE}[\s.;)\]]*",
    re.IGNORECASE,
)
# "The time zone used in this affidavit is Central Time."
_ZONE_IS = re.compile(
    rf"[\s(\[]*{_LEAD}the\s+time\s+zone\s+(?:{_SAID}\s+)?(?:{_HERE}|for\s+this\s+{_DOC})\s+is"
    rf"\s+{_ZONE}{_WHY}[\s.;)\]]*",
    re.IGNORECASE,
)

# ---------------------------------------------------------------- what is no read form
#
# The rule (overseer, 2026-12-31, after three rounds of sentences passed over): a sentence that is
# none of the read forms means the document's times are not read, when
# 1. it names a zone, an offset or a time zone away from a clock time, whatever else it says; or
# 2. its subject is the document's times, or its dates, whether or not a zone is recognised in it.
# Let through is a closed list only: a phone or device set to a zone, a place that lies in one, and
# a zone's word inside a name. So new wording can only leave a claim untested, never contradicted.
# Rule 3, what a phone was set to, is further down.

# Every abbreviation the time zone database has used since 1970, and a few it has dropped. They
# count anywhere in a sentence, in capitals.
_SURE_ABBR = (
    r"(?-i:[A-Z]\.\s?[SD]\.\s?T\.?|U\.T\.C\.?|G\.M\.T\.?|UCT|ACDT|ACST|ADDT|ADT|AEDT|AEST|AHDT|AHST|AKDT|AKST|AST|AWDT|AWST|BDT|BRT|BST|CDT|CEST"
    r"|CET|CST|ChST|EDT|EEST|EET|EST|GDT|GST|HDT|HKST|HKT|HST|ICT|IDT|IST|JST|KDT|KST|MDT|MEST|MMT"
    r"|MSD|MSK|MST|NDDT|NDT|NST|NZDT|NZST|PDT|PHT|PKST|PKT|PST|SAST|SST|WAST|WAT|WIB|WITA|YDT|YST"
    r"|[A-Z]{3,4}\d{1,2}[A-Z]{3,4})"
)
# Those that are also initials, a rank, a state or a word: only where a zone can stand
_UNSURE_ABBR = r"(?-i:Z|UT|[ECMP]\.?T|EAT|CAT|CAST|MET|SGT|WET|WEST|WIT)"
_HOURS = (
    r"(?:\d{1,2}|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|several|some)"
    r"(?:\s+and\s+a\s+half)?[\s-]+(?:hours?|hrs?\.?)"
)
_OFFSET = (
    r"[+\-\u2212\u00b1]\d{2}:?\d{2}(?![\d/-]|\s?-?\d)|[+\-\u2212\u00b1]\d{1,2}\s+time"
    r"|offsets?(?!\s+(?:the|his|her|their|its|any|some)\b)"
    rf"|(?:add(?:ed|ing)?|subtract(?:ed|ing)?|plus|minus|less)\s+{_HOURS}"
    rf"|(?:take|took|taken|taking)\s+{_HOURS}(?=\s+(?:off|from|away)\b)"
    rf"|{_HOURS}\s+(?:ahead|behind|fast|slow|off|difference"
    r"|(?:later|earlier)\s+than|(?:was|were)\s+(?:added|subtracted|deducted|taken))"
    rf"|(?<=\bby\s){_HOURS}"
)
_ANY_KIND = r"(?:\s+(?:standard|daylight|summer|winter))"
_A_REGION = (
    r"(?:european|british|india|indian|china|japan|korea|atlantic|newfoundland|alaska|alaskan"
    r"|hawaii|hawaiian|hawaii-aleutian|arizona|arabian|gulf|moscow|israel|mexico|philippine|samoa"
    rf"|australian|greenwich|{_REGION}(?:\s+(?:european|africa|indonesia|australian?))?)"
)
# "Start Time", "Local time", "Face Time", "By Monday time": a column, the phone's own time, an app
# or a day, never a place
_NOT_PLACES = (
    r"(?:My|Our|Your|His|Her|Its|Their|From|At|In|On|For|To|By|With|Of|If|As|Since|Until|During"
    r"|While|After|Before|Some|One|Another|Much|Many|Long|Such|Clock|Local|Phone|Device|The|This"
    r"|Over|Christmas|Lunch|Dinner|That|Real|First|Last|Same|Each|Every|Any|All|No|What|When|A|An|And|Or|But|So|Then|More|Most"
    r"|Start|End|Sent|Received|Created|Modified|Read|Delivered|Call|Message|Event|Date|Meeting|Entry"
    r"|Record|Total|Elapsed|Talk|Response|Arrival|Departure|Travel|Network|Connect|Server|Face|Screen"
    r"|Prime|Show|Spare|Full|Part|Run|Air|Game|Approximate|Extraction|Report|Seizure|Text|Activity"
    r"|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|January|February|March|April|May"
    r"|June|July|August|September|October|November|December)\b"
)
_NO_PLACE = rf"(?!{_NOT_PLACES})"
_AREAS = (
    r"(?:Africa|America|Antarctica|Arctic|Asia|Atlantic|Australia|Brazil|Canada|Chile|Etc|Europe"
    r"|Indian|Mexico|Pacific|US)"
)
_NAMES_ZONE = re.compile(
    r"(?<![\w'\u2019/])(?P<z>"
    r"(?:utc|gmt)\s*[+\-\u2212\u00b1]?\s*\d{1,2}(?::?\d\d)?(?!\d)|utc|gmt"
    rf"|(?-i:{_AREAS}/[A-Z][\w+/-]+)"
    r"|(?:coordinated\s+)?universal\s+time(?:,?\s+coordinated)?|coordinated\s+universal|greenwich\s+mean(?:\s+time)?|zulu"
    rf"|{_A_REGION}(?:{_ANY_KIND}(?:\s+time)?|\s+time)"
    r"|(?:standard|daylight)\s+time|daylight[\s-]+savings?(?:\s+time)?"
    r"|time[\s-]?zones?|(?-i:TZ)|(?:the|this|that|same)\s+zone(?!\s+(?:where|around|near)\b)|zone(?=\s*[:=])"
    r"|(?:(?<=\bis\s)|(?<=\bas\s)|(?<=\bto\s)|(?<=means\s))the\s+time\s+in(?=\s+(?-i:[A-Z][a-z]))|local\s+time\s+(?:of|in|at|for|to)|(?<=['\u2019]s\s)local\s+time|(?-i:D\.C\.\s+[Tt]ime)"
    rf"|(?<=in\s)(?-i:{_NO_PLACE}[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)(?:'|\u2019)s\s+(?:time|clock)"
    rf"|(?<=on\s)(?-i:{_NO_PLACE}[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)(?:'|\u2019)s\s+(?:time|clock)"
    rf"|(?P<named>(?-i:{_NO_PLACE}[A-Z][a-z]+(?:\s+{_NO_PLACE}[A-Z][a-z]+)?\s+(?:time|(?P<cap>Time))))"
    rf"|(?P<capitals>(?-i:(?!(?i:{_NOT_PLACES}))[A-Z]{{4,}}(?:\s+[A-Z]{{4,}})?\s+TIME))"
    rf"|{_SURE_ABBR}|(?P<unsure>{_UNSURE_ABBR}|{_REGION}|greenwich|summer\s+time"
    # "The phone was on COT time.": letters no longer in use, or a caller's initials
    r"|(?-i:(?!(?:AM|PM)\b)[A-Z]{2,5}\s+time))"
    rf")(?!\w)|(?<![\w+\-\u2212:./])(?P<offset>{_OFFSET})(?!\w)",
    re.IGNORECASE,
)
_CLOCK = (
    r"(?:[ap]\.?\s?m\.?|noon|midnight|\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?|\d\s*(?:hours|hrs\.?))"
)
# beside a clock time: "9:07 p.m. EST", "9:07 p.m. on June 2, 2026 (EST)"
_AFTER_CLOCK = re.compile(
    rf"(?<![a-z]){_CLOCK}[\s,()\[\]/]*(?:(?:on\s+)?(?:(?:[a-z]+day,?\s+)?[a-z]{{3,9}}\.?\s+\d{{1,2}}"
    r"(?:,?\s+\d{4})?|\d{1,2}/\d{1,2}/\d{2,4}))?[\s,()\[\]/]*(?:in\s+(?:the\s+)?)?[\s(\[]*$",
    re.IGNORECASE,
)
# where a zone can stand: "in ET", "Times: Mountain", "(CT)", "ahead of Eastern"
_BEFORE_ZONE = re.compile(
    r"(?:\b(?:in|into|as|are|is|was|were|be|on|using|used?|uses|means?|meant|follows?|assumes?"
    r"|always|only|all|times?|stamps?|zones?|clocks?|shows?|showed|displays?|displayed|ran|keeps?|kept|by|than|not|ahead\s+of|behind"
    r"|local|U\.?S\.?|label|suffix|labell?ed|stamped|marked|tagged|denotes?|says?|reads?)|[:=(\[]"
    r"|\btimes?\s*[/\u2013\u2014-])\s*[:(\[]*\s*$",
    re.IGNORECASE,
)
# "The phone reported COT time."
_LETTERS_TIME = re.compile(r"[A-Z]{2,5}\s+time")
_KEEPS = re.compile(r"\b(?:report|observ|follow|track|match|record|reflect)\w*\s+$", re.IGNORECASE)
_TO_ZONE = re.compile(r"\b(?:to|from|for|with|of)\s+[(\[]?\s*$", re.IGNORECASE)
_THE = re.compile(r"\bthe\s+$", re.IGNORECASE)
# "to PT" may be a person: a zone only where the sentence speaks of time or of converting
_ABOUT_TIME = re.compile(
    r"\b(?:times?|time[\s-]?stamps?|dates|hours?|clocks?|zones?|offsets?|conver[ts]\w*|adjust\w*|chang\w*|refer\w*"
    r"|translat\w*|shift\w*|normali[sz]\w*|standardi[sz]\w*|switch\w*|set|configured)\b",
    re.IGNORECASE,
)
_AFTER_ZONE = re.compile(
    r"\s+(?:(?:is|was|are|were|will\s+be|has\s+been)\s+(?:the|used|applied|given|meant|shown|assumed"
    r"|kept|selected|chosen)|(?:should|must|may|can)\s+be\s+\w+ed|suffix|stamp|label|applies|governs|controls|times?|time[\s-]?stamps?|clocks?|zones?|hours"
    r"|throughout)\b",
    re.IGNORECASE,
)
_NAME_GOES_ON = re.compile(
    r"\s+(?!(?:Time|Standard|Daylight|I)\b)(?-i:[A-Z][a-z])"
    r"|\s+(?:district|part|side|region|coast)\b",
    re.IGNORECASE,
)
# "central booking", "central to the scheme": a region's word in small letters is one only at the
# end of the words it stands in
_WORDS_END = re.compile(
    r"\s*(?:$|[.,;:)\]\-\u2013\u2014]|(?:zone|unless|except|and|or|but|if|than|then|not|rather|instead"
    r"|as|because|since|when|where|while|throughout|herein|here|only|always|for|in|on|at|by)\b)",
    re.IGNORECASE,
)
# "the Relay Time calls": a capital "Time" that a noun goes on from is a name's
_NOUN_GOES_ON = re.compile(
    r"(?:'s|\u2019s|\s+(?!(?:zone|unless|except|and|or|but|so|if|than|then|not|rather|instead|as"
    r"|because|since|which|that|when|where|while|throughout|herein|here|only|always|also|too|for|in|on"
    r"|at|by|to|from|with|before|after|between|during|over|until|is|was|are|were|will|has|have|applies|applied|governs|the|a|an"
    r"|this|each|every|any|all|no|we|it|they|clocks?|offsets?)\b)(?:[a-z]|[A-Z][a-z]))"
)
# "the Eastern Time Lounge"
_IN_A_NAME = re.compile(r"\b(?:the|at)\s+$", re.IGNORECASE)
_NAME_AFTER = re.compile(r"\s+(?!Zone\b)[A-Z][a-z]")
_INITIALS = re.compile(r"\b([A-Z])[\w.'\u2019-]*\s+([A-Z])[\w.'\u2019-]*\s*[(\[]\s*$")

# The closed list. A phone set to a zone, the whole sentence; never software, a report, a setting or
# the examiner's own device.
_A_PHONE = r"(?:(?:cell(?:ular)?|mobile|smart|tele)?\s?phone|device|handset|tablet)"
_WHOSE = (
    r"(?:(?!(?i:my|our|your|examiners?|analysts?|agents?|affiants?|officers?|detectives?|forensics?"
    r"|extraction|review|lab|laboratory|software|report|each|every|all|any|no)\b)[\w-]+(?:'s|\u2019s)?\s+)"
)
_PHONE_SET = re.compile(
    rf"[\s(\[]*{_WHOSE}{{0,3}}?{_A_PHONE}(?:'s|\u2019s)?(?:\s+(?:internal\s+)?"
    r"(?:clock|time(?:\s+zone)?|zone|region|location)(?:\s+setting)?)?\s+(?:is|was|were|had\s+been)\s+(?:set\s+(?:to|in|on)\s+"
    r"|kept\s+(?:in|on)\s+|in\s+)?(?:the\s+)?@(?:\s+time)?(?:\s+zone)?[\s.;)\]]*",
    re.IGNORECASE,
)
# "The phone was set to Chicago.", "The phone's time zone was New York.": the eight cities,
# here with no "time" after them; "The phone was in Chicago." says nothing of its clock
_PHONE_SET_CITY = re.compile(
    rf"[\s(\[]*{_WHOSE}{{0,3}}?{_A_PHONE}(?:(?:'s|\u2019s)\s+(?:internal\s+)?(?:clock|time(?:\s+zone)?"
    r"|zone|region|location(?=\s+setting))(?:\s+setting)?\s+(?:is|was|were|had\s+been)"
    r"(?:\s+set\s+(?:to|on))?|\s+(?:is|was|were|had\s+been)\s+set\s+(?:to|on))\s+"
    rf"(?P<city>(?-i:{_CITY}))[\s.;)\]]*",
    re.IGNORECASE,
)
# Rule 3. What a phone was set to, by the sentence's shape (overseer, 2026-12-31): a sentence that
# is none of the forms above and sets a phone, or its clock, to anything leaves the times unread.
# No zone word has to be known. Let through is a closed list: what is plainly no zone.
_DEVICE = (
    r"(?:(?:cell(?:ular)?|mobile|smart|tele|i)?[\s-]?phones?|cells?|mobiles?|devices?|handsets?|tablets?|ipads?"
    r"|burners?|units?|galaxy|samsung|pixel|motorola|moto|lg|oneplus|nokia|android|laptops?|computers?|(?:item|exhibit)\s+(?-i:[\dA-Z])[\w-]*)"
    r"(?:\s+(?-i:[A-Z][\w-]*|\d[\w-]*)){0,4}?"  # its model: "iPhone 12 Pro", "Galaxy S21"
    r"(?![\w-]|\s+(?:calls?|conversations?|numbers?|records?|bills?|compan(?:y|ies)|carriers?|logs?"
    r"|messages?|contacts?|extractions?|reports?|plans?|accounts?|homes?|interviews?|seizures?"
    r"|search(?:es)?|examinations?|sales?|purchases?)\b)"
)
_KIND_OF = r"(?:(?:own|internal|system|local|displayed|default|home|current|actual)\s+){0,2}"
_CLOCK_NOUN = (
    rf"(?:{_KIND_OF}(?:clocks?|(?:dates?\s*(?:and|&|/)\s*)?times?[\s-]zones?|timezones?|tz|regions?|locale"
    r"|dates?\s*(?:and|&|/)\s*times?|times?\s*(?:and|&|/)\s*dates?|(?:home|selected|chosen)\s+city"
    r"|(?:times?|location|country|city)(?=\s+settings?\b))(?:\s+(?:settings?|display))?)"
)
_TIME_WORD = rf"(?:{_KIND_OF}(?:times?|zones?|city))"  # also other things: "the phone time"
_ITS = r"(?:'s|\u2019s|'|\u2019)"
_ON_PHONE = (
    r"\s+(?:on|of|in|for)\s+(?:(?:the|a|this|that|his|her|their|my|our|its|both|each|every|all"
    rf"|seized|target|subject|[\w-]+{_ITS})\s+){{0,3}}?{_DEVICE}(?!{_ITS})"
)
_DOES = (
    r"(?:is|was|were|be|been|read|reads|show|shows|showed|shown|ran|runs|run|keeps|kept|set|matched"
    r"|matches|reflected|reflects|corresponded|corresponds|followed|follows|used|uses|stayed"
    r"|remained|said|says|gave|gives|indicated|indicates|displayed|displays|appeared|became)"
)
_SET = (
    r"(?:(?:set|setting)(?:\s+up)?|configured?|programmed|synchroni[sz]ed|synced"
    r"|default(?:s|ed|ing)?)"
)
_CHANGED = r"(?:changed?|changing|switch(?:ed)?|adjust(?:ed)?|reset|updated?|locked)"
_BY = r"(?:\s*,?\s+by\s+[\w'\u2019-]+,?)?"  # "set by DIAZ to"
_MODE = (
    r"(?:(?:silent|silence|vibrate|vibration|mute|muted|ring|loud|sleep|airplane|flight|focus|private"
    r"|do\s+not\s+disturb|(?:its\s+|the\s+)?(?:factory|default)\s+(?:settings?|state|condition)"
    r"|English|Spanish|French|Portuguese|Italian|German|Russian|Arabic|Chinese|Mandarin|Korean"
    r"|Japanese|Vietnamese|Hindi|Urdu|Polish|Turkish|Creole)\b)"
)
_TO_DO = (
    r"(?:(?:not\s+)?(?:automatically\s+|auto[\s-]?)?(?:delete|erase|wipe|lock|unlock|record|forward"
    r"|back\s+up|save|send|receive|accept|block|hide|expire|disappear|upload|download|answer|reject"
    r"|meet|travel|arrive|leave|depart|fly|go|pick|deliver|testify|begin|start|end|take|make|pay"
    r"|buy|sell|appear|call|text|connect|allow|require|prevent|store)\b)"
)
# a capital word or a signed number: a place, a zone's letters, "-05"
_CAPITAL = (
    rf"(?:(?:the|a|an)\s+)?(?!{_MODE}|{_TO_DO})(?-i:(?!(?:January|February|March|April|May|June|July|August"
    r"|September|October|November|December|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday"
    r"|Faraday|Verizon|AT|T-Mobile|Sprint|Cricket|Boost|Metro|Signal|WhatsApp|Telegram|Wi-?Fi"
    r"|Bluetooth|Android|iOS|Windows)\b)[A-Z][\w-]*|[+\-\u2212\u00b1]\s?\d+)"
)
# "silent", but not "Spanish and to Chicago"
_NO_ZONE = (
    rf"(?:{_TO_DO}|{_MODE}(?!(?:\s+mode)?\s*(?:[,/&]|\b(?:and|or|then)\b)[\s,]*(?:(?:and|then|also|later)\s+)*"
    rf"(?:(?:to|on|for|in)\s+)?{_CAPITAL}))"
)
# what is set beside a phone's clock: "The contact name was set to Big Mike."
_OTHER_THING = re.compile(
    r"\b(?:names?|nicknames?|passwords?|passcodes?|pins?|ringtones?|wallpapers?|backgrounds?|pictures?"
    r"|photos?|status|bios?|titles?|contacts?|languages?|accounts?|profiles?|groups?|chats?|channels?"
    r"|prices?|bail|bond|privacy|alarms?|timers?)(?:\s+(?:for|of|on)(?:\s+the)?\s+[\w'\u2019-]+)?"
    r"\s+(?:is|was|were|(?:had|has|have)\s+been)(?:\s+\w+ly)?\s+$",
    re.IGNORECASE,
)
_ROAD = (
    r"streets?|st|avenues?|ave|roads?|rd|drive|dr|lane|ln|court|ct|boulevard|blvd|way|highway|hwy"
    r"|route|parkway|place|square|network|plan|service|account|and|or"
)
_SO_FAR = (  # "The phone, a Samsung, was", "The phone that DIAZ carried was still"
    r"(?:\s*,[^,]{1,40},)?(?:\s+(?!(?:and|but|or|he|she|they|when|while|because|so|who|if)\b)"
    r"[\w'\u2019-]+){0,8}?"
)
_SETS_A_CLOCK = re.compile(
    # any word of the phone's clock, its time zone or its region
    rf"(?P<clock>\b{_DEVICE}(?:{_ITS}?\s+{_CLOCK_NOUN}|{_ITS}\s+{_TIME_WORD})\b"
    rf"|\b{_CLOCK_NOUN}{_ON_PHONE}|\bits\s+{_CLOCK_NOUN}\b|\btheir\s+{_CLOCK_NOUN}(?<!regions)(?<!region))"
    rf"|\b(?:{_DEVICE}\s+{_TIME_WORD}|{_TIME_WORD}{_ON_PHONE})(?:\s+{_DOES}\b|\s*[:=])"
    rf"|\b(?:regions?|times?|clocks?)\s+settings?\b"
    rf"|\b(?:{_SET}|{_CHANGED}|kept|left|put)\s+(?:[\w'\u2019-]+\s+){{0,3}}?{_TIME_WORD}{_ON_PHONE}\s+(?:(?:back|over)\s+)?"
    r"(?:to|on|in|at|for|from|as)\b"
    rf"|\b{_DEVICE}{_SO_FAR}\s+(?P<a>{_SET}){_BY}\s+(?:(?:back|over)\s+)?(?:to|as)\b(?!\s+{_NO_ZONE})"
    rf"|\b{_DEVICE}{_SO_FAR}\s+(?P<b>(?:{_SET}|ran|kept)\s+(?:on|for|at|with)|{_SET}\s+in|{_CHANGED}{_BY}\s+(?:(?:back|over)\s+)?to)\s+{_CAPITAL}"
    rf"|\b{_DEVICE}{_SO_FAR}\s+{_SET}\s+{_HOURS}"
    # "The phone was left on Chicago.", never "on Oak Street" or "on Reyes's person"
    rf"|\b{_DEVICE}{_SO_FAR}\s+(?:is|was|were|been|left|running|operating|ran|runs)\s+(?:still\s+)?on\s+{_CAPITAL}"
    rf"(?<=[a-z\d])(?!\w|{_ITS}|\s+(?-i:[A-Z][\w-]*\s+)?(?:{_ROAD})\b)"
    rf"|\b{_DEVICE}{_SO_FAR}\s+(?:display|record|show|stor|report|list|gave|give|kept|keep|tell|told)\w*\s+"
    rf"(?:(?:its|the|all|every)\s+){{0,2}}times?\s+(?:in|on|for|as|from)\s+{_CAPITAL}"
    rf"|\b(?:{_DEVICE}{_ITS}?\s+settings?|settings?{_ON_PHONE})(?:\s+[\w'\u2019-]+){{0,6}}?\s+{_CAPITAL}"
    rf"|\b(?:{_DEVICE}{_SO_FAR}|it|they)\s+(?:kept|keeps|showed|shows|displayed|displays|used|uses|followed|on|in)\s+"
    rf"(?:the\s+(?:time|clock)\s+(?:of|in)\s+{_CAPITAL}(?!'|\u2019)|{_CAPITAL}(?:'s|\u2019s)\s+(?:time|clock|zone)\b)"
    rf"|\b{_SET}\s+(?:[\w'\u2019-]+\s+){{0,4}}?{_DEVICE}\s+(?:(?:back|over)\s+)?(?:to|as)\b(?!\s+{_NO_ZONE})"
    rf"|\b{_SET}\s+(?:[\w'\u2019-]+\s+){{0,4}}?{_DEVICE}\s+for\s+{_CAPITAL}"
    rf"|\b{_CHANGED}\s+(?:[\w'\u2019-]+\s+){{0,4}}?{_DEVICE}\s+(?:(?:back|over)\s+)?(?:to|from)\s+{_CAPITAL}"
    rf"|\b(?:{_SET}|{_CHANGED})\s+(?:(?:the|its|his|her|their)\s+(?:clock|time|region)|it|them)\s+"
    rf"(?:(?:back|over)\s+)?(?:to|on)\s+{_CAPITAL}"
    rf"|\b(?P<c>{_SET}{_BY}\s+(?:(?:back|over)\s+)?to|configured\s+for)\s+{_CAPITAL}"
    rf"|\b(?:clocks?|regions?|tz|locale)\s*[:=]\s*{_CAPITAL}|\b(?:clocks?|regions?|tz|locale)\s+(?!towers?\b)(?:[\w'\u2019-]+\s+){{0,2}}?{_DOES}(?:\s+set)?(?:\s+(?:to|on|in|at|as))?\s+{_CAPITAL}",
    re.IGNORECASE,
)
# "The phone's clock was correct when it was seized."
_CLOCK_RIGHT = re.compile(
    r"\s+(?:is|was|were)\s+(?:accurate|correct)(?:\s+(?-i:when\s+(?:it|they|agents|I)\b[^A-Z\d]*))?[\s.;)\]]*",
    re.IGNORECASE,
)
_PHONES_ZONE = re.compile(rf"\b{_A_PHONE}(?:'s|\u2019s)\s+(?:own\s+)?$", re.IGNORECASE)
_STATE = (
    r"(?:Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia"
    r"|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts"
    r"|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New\s+(?:Hampshire|Jersey"
    r"|Mexico|York)|(?:North|South)\s+(?:Carolina|Dakota)|Ohio|Oklahoma|Oregon|Pennsylvania"
    r"|Rhode\s+Island|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West\s+Virginia|Wisconsin"
    r"|Wyoming)"
)
_PLACE = (
    rf"(?:(?:[A-Z][a-z]+\s+){{0,2}}[A-Z][a-z]+,\s+{_STATE}|{_STATE}"
    r"|New\s+York|Chicago|Denver|Los\s+Angeles|Phoenix|Detroit|Anchorage|Honolulu)"
)
# "Denver, Colorado, is in the Mountain time zone."; "REYES flew to Los Angeles, which is in ..."
_PLACE_IN = re.compile(
    r"\s*(?:[A-Z]+\s+(?:is|was|lives|lived|resides|resided|flew|drove|travell?ed|moved|went)\s+(?:in"
    rf"|to)\s+)?{_PLACE},?(?:\s+which)?\s+(?:is|lies)\s+(?:located\s+)?(?:with)?in\s+the\s+@(?:\s+zone)?"
    r"[\s.]*"
)
_REGION_ZONE = re.compile(rf"{_REGION}(?:\s+time)?", re.IGNORECASE)

# Rule 2. The document's times, as the subject of a clause or what was converted or listed.
_TIME_NOUN = (
    r"time[\s-]?(?:stamps?|entries|references|values|fields|columns|data|notations|readings)"
    r"|timings|clocks?\s+(?:times|readings|used)"
)
_DATE_AND = r"(?:(?:date|day)s?\s*(?:and|/|&|or)\s*)?"
_MANY = rf"(?:hours\s+{_SAID}|{_DATE_AND}(?:times(?:\s*(?:and|/|&|or)\s*dates?)?|{_TIME_NOUN}))"
_ONE = rf"(?:{_DATE_AND}(?:hour|time(?:\s*(?:and|/|&|or)\s*date)?|{_TIME_NOUN}))"
_BE = (
    r"(?:is|are|was|were|be|been|has|have|had|should|must|may|can|will|would|do|does|reflects?|follows?"
    r"|uses?|comes?|came|corresponds?|matche?s?|refers?|remains?|stays?|keeps?|appears?|means?"
    r"|represents?|run|runs|shows?|depends?|assumes?|derives?)"
)
# "stated", "in this affidavit", "of the calls", "I give below": what may stand before the verb
# "The chat times displayed on the phone are local to Raleigh."
_SEEN = (
    r"(?:displayed|recorded|printed|logged|captured|extracted|recovered|saved|stored|kept|seen|found"
    r"|visible)"
)
_OF_WHAT = (
    rf"(?:\s*,[^,]{{1,60}},|\s+(?:{_SAID}|{_SEEN}|herein|here|below|above|throughout|alike"
    r"|(?:(?:that|which)\s+)?(?:I|we)\s+(?:have\s+)?(?:give|gave|given|stated?|list(?:ed)?|mention(?:ed)?"
    r"|cited?|used?|quoted?|noted?|report(?:ed)?)|(?:that|which)(?:\s+[\w'\u2019/-]+){1,8}?"
    rf"|(?:in|on|of|for|from|under|within|throughout|with|beside|next\s+to|by)(?:\s+(?!{_BE}\b)"
    r"[\w'\u2019/-]+){1,6}?)){0,3}?"
)
_BUT_AT = r"\b(?<!\bat\s)(?<!during\s)(?<!between\s)(?<!until\s)(?<!\bby\s)(?<!\bof\s)"
_CLAUSE = (
    r"(?:^|[,;:(\u2013\u2014]\s*|\b(?:that|and|but|so|because|since|as|where|note)\s+)[\s(\[]*"
)
_ITS_TIMES = re.compile(
    rf"(?:{_CLAUSE}|{_BUT_AT}(?:(?:all|both|any|no|none)(?:\s+of)?\s+)?(?:the|these|those|such|my|our"
    rf"|any|other|its|their|all|both|no|every|each)\s+)(?P<s>(?:(?!{_BE}\b)[\w'\u2019/&-]+\s+){{0,3}}?"
    rf"(?<!york\s)(?<!angeles\s)(?<!financial\s){_MANY}{_OF_WHAT}\s*(?:\s{_BE}\b|[=:(]\s*(?![\d(])))"
    # with no verb: "All times local to Honolulu.", "Times as the carrier wrote them."
    rf"|{_BUT_AT}(?P<n>all\s+(?!(?:two|three|four|five|six|\d+)\b)(?:[\w'\u2019-]+\s+)?{_MANY}\b"
    rf"(?!{_OF_WHAT}\s*[=:(]\s*[\d(]))"
    rf"|^[\s(\[]*(?P<b>{_MANY}\b(?!\s+square|{_OF_WHAT}\s*[=:(]\s*[\d(]))"
    # one time stands for all: "each time", "the time of every call", "the time shown"
    rf"|{_BUT_AT}(?P<o>(?:every|each|any|no)\s+(?:(?!{_BE}\b)[\w'\u2019/&-]+\s+){{0,2}}?{_ONE}{_OF_WHAT}"
    rf"\s+{_BE}\b|(?:the|a)\s+{_ONE}\s+(?:{_SAID}\s+)?(?:(?:of|for|on|beside)\s+(?:an?|each|every|any)\b"
    rf"|{_HERE})(?:\s+(?!{_BE}\b)[\w'\u2019/-]+){{0,10}}\s+{_BE}\b"
    rf"|(?:the|a|any)\s+{_ONE}\s+{_SAID}{_OF_WHAT}\s+{_BE}\b|time\s+(?:is|was)\s+{_SAID}\b)",
    re.IGNORECASE,
)
# "I converted all times to local", "The report lists every time as the phone shows it"
_ACTS_ON_TIMES = re.compile(
    r"\b(?:convert|adjust|chang|translat|shift|mov|offset|correct|normali[sz]|standardi[sz])\w*\s+(?:\w+\s+){0,3}?"
    rf"(?:{_MANY}|(?:every|each|any)\s+{_ONE})\b"
    r"|\b(?:express|giv|gave|stat|list|report|present|show|display|record|cit)\w*\s+(?:all|every|each"
    rf"|any)\s+(?:of\s+)?(?:\w+\s+){{0,2}}?(?:{_MANY}|{_ONE})\b"
    rf"|\b(?:governs?|controls?|(?:apply|applies|applied)\s+to)\s+(?:all\s+)?the\s+{_MANY}\b"
    rf"|\b(?:express|giv|gave|stat|list|report|present|show|display|record|cit)\w*\s+the\s+{_MANY}"
    r"\s+(?:as|in|exactly|just)\b",
    re.IGNORECASE,
)
# The same of its dates alone: "All dates are the server's." Words for a date are common where no
# clock is meant, so what is said of all of them, or of this document's, counts whatever it is, and
# of others ("the dates of the calls") only what speaks of a clock.
_RECORD = (
    r"(?:calls?|messages?|texts?|chats?|records?|entry|entries|events?|e-?mails?|posts?|logs?"
    r"|communications?|contacts?|voicemails?)"
)
_NOT_ON = (
    r"\b(?<!\bat\s)(?<!\bon\s)(?<!\bfor\s)(?<!\bof\s)(?<!\bby\s)"
    r"(?<!during\s)(?<!between\s)(?<!until\s)"
)
_ALL_DATES = (
    rf"(?:all(?:\s+of)?(?:\s+(?:the|these|those|such))?|every|each)\s+(?:(?:other|such|relevant|listed|stated|{_RECORD})\s+)?"
    r"dates?"
)
_HERE_TOO = rf"(?:{_HERE}|herein|here|below|above|throughout)"
_ITS_DATES = (
    rf"the\s+(?:other\s+)?dates\s+(?:{_HERE}|(?:{_SAID}|(?:that\s+)?(?:I|we)\s+(?:give|state|list|use"
    rf"|cite))(?:\s+{_HERE_TOO})?)"
)
_SOME_DATES = (
    rf"(?:{_ALL_DATES}|(?:(?:the|these|those|such|any|its|their|my|our)\s+)?(?:{_RECORD}\s+)?dates?)"
    # "All dates and amounts are approximate."
    r"(?:\s*(?:,\s*(?:and\s+|or\s+)?|\s(?:and|or|&)\s+)(?:the\s+)?[\w-]+){0,2}?"
    rf"(?:\s+(?:{_SAID}|{_SEEN}|{_HERE_TOO}|(?:of|for)\s+(?:(?:all|each|every|any|of|the|these|those|this)"
    rf"\s+){{0,3}}(?:[\w-]+\s+){{0,2}}?{_RECORD}|(?:in|on|from|by)\s+(?:the|this|these|each|every)\s+"
    r"(?:[\w-]+\s+){0,2}?(?:reports?|extractions?|logs?|records?|tables?|charts?|exhibits?|lists?"
    r"|spreadsheets?|phones?|devices?))){0,3}"
)
_KEEPER = (
    r"(?:server|phone|telephone|cellphone|device|handset|carrier|provider|company|network|software"
    r"|tool|system|computer|tower|extraction|sender|recipient|app|platform|smartphone|iphone|ipad"
    r"|tablet|laptop|machine|database|cloud|backup|(?:cell\s+)?site|service|operator|messenger|website"
    r"|recorder|examiner)"
)
_THE_KEEPER = rf"the\s+(?:(?!the\b)[\w-]+\s+){{0,2}}?{_KEEPER}"
# A keeper counts only as the head of its phrase: "per the server", "the server's own clock", never
# "per the service agreement", "the examiner's report" or "the company's time sheets".
_ITS_CLOCK = (
    r"(?:(?:own|internal|system|local)\s+){0,2}(?:clock|time|zone|setting|ones?)\b"
    r"(?!\s+(?:sheets?|cards?|tables?|logs?|lines?|off|records?|reports?|entries))"
)
_ENDS = (
    r"(?=\s*(?:[.,;:)]|$)|\s+(?:and|or|not|unless|rather|itself|in|on|at|for|when|while|which)\b)"
)
_HEAD = rf"(?:['\u2019]s)?(?:\s+{_ITS_CLOCK}|(?:\s+own)?{_ENDS})"
_WROTE = (
    rf"(?:{_SAID}|{_SEEN}|wrote|written|gave|showed|has|had|received|sent|keeps|shows|gives|writes"
    r"|(?:records|displays|reports|lists|logs|stores|prints|stamps|states)\s+(?:it|them|each))\b"
)
_LED_BY = rf"(?:{_SAID}|{_SEEN}|written|taken|in|on|to|as|from|using|those|that|of)"
_OF_A_CLOCK = (
    r"(?:(?:all|each|both|also|only|just|merely|rough|\w+ly)\s+){0,2}"
    r"(?:(?:an?\s+)?(?:approximat(?:e|ed|ions?)|estimat(?:es?|ed|ions?))\b|rough\b"
    r"|local(?=\s+(?:to|and)\b|\s*(?:[.,;)]|$))|(?:converted|adjusted|shifted|translated)\b"
    rf"|(?:{_LED_BY}\s+){{0,3}}(?:the|its|their|each)\s+(?:(?!the\b)[\w-]+\s+){{0,2}}?"
    rf"{_KEEPER}(?=['\u2019]s){_HEAD}"
    rf"|(?:(?:{_SAID}|{_SEEN}|written|to|from|in)\s+){{0,2}}(?:(?:those|that)\s+of|per|according\s+to"
    rf"|as(?:\s+(?:{_SAID}|{_SEEN}))?(?:\s+(?:by|on|in))?)\s+{_THE_KEEPER}{_HEAD}"
    # "as the server recorded them", "what the server recorded"
    rf"|(?:(?:{_SAID}|{_SEEN}|written|to|from|in)\s+){{0,2}}(?:as|what(?:ever)?|how|when|those"
    rf"|the\s+ones)\s+(?:that\s+)?{_THE_KEEPER}\s+{_WROTE}"
    # "based on the server's clock", "track the phone clock"
    rf"|(?:(?!the\b)[\w-]+\s+){{0,3}}?{_THE_KEEPER}(?:['\u2019]s)?\s+{_ITS_CLOCK}"
    # "in server time", "reflect carrier time"
    rf"|(?:(?!the\b)[\w-]+\s+){{0,3}}?(?:the\s+)?{_KEEPER}\s+time{_ENDS})"
)
_CHANGES = r"(?:convert|adjust|translat|shift|normali[sz]|standardi[sz])\w*"
_DATES_ALONE = re.compile(
    rf"{_NOT_ON}{_ALL_DATES}{_OF_WHAT}\s+{_BE}\b"
    rf"|{_NOT_ON}{_ITS_DATES}\s+{_BE}\b"
    rf"|^[\s(\[]*dates(?:\s+(?:{_SAID}|(?:I|we)\s+(?:give|state|list|use|cite)))?(?:\s+{_HERE_TOO})?\s+{_BE}\b"
    rf"|{_NOT_ON}{_SOME_DATES}\s*(?:\s{_BE}|[:=])?\s+{_OF_A_CLOCK}"
    rf"|\b(?:I|we|affiant)\s+(?:(?:have|has|then|also)\s+){{0,2}}(?:{_CHANGES}|chang\w+|correct\w*)\s+"
    rf"(?:{_ALL_DATES}|the\s+(?:{_RECORD}\s+)?dates)\b"
    rf"|\b{_CHANGES}\s+{_ALL_DATES}\b|\ba\s+date\s+is\s+{_SAID}\b"
    r"|\b(?:express|giv|gave|stat|list|report|present|show|display|record|cit)\w*\s+"
    rf"(?:{_ALL_DATES}|the\s+(?:{_RECORD}\s+)?dates)\s+(?:as|exactly|just)\b",
    re.IGNORECASE,
)
# "All dates are in 2026.", "written month/day/year", "listed below": no clock is meant
_YEAR = (
    r"(?:(?:January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+(?:of\s+)?)?(?:19|20)\d\d"
)
_YMD = r"(?:months?|days?|years?|mm?|dd?|yy(?:yy)?)"
_DATES_OF_NO_CLOCK = re.compile(
    rf"[\s(\[]*{_LEAD}(?:{_ALL_DATES}|(?:the\s+(?:other\s+)?)?dates)(?:\s+{_SAID})?(?:\s+{_HERE_TOO})?"
    rf"\s+(?:{_BE}|refer)\s+(?:(?:{_SAID}|written|to|in|within|from|between|during|of|for|the|a|calendar"
    rf"|years?)\s+){{0,5}}(?:{_YEAR}(?:\s*(?:,|and|or|to|through|-|\u2013)\s*{_YEAR})*"
    rf"|{_YMD}(?:\s*[/,.\s-]\s*{_YMD}){{1,2}}(?:\s+(?:format|order|form))?|inclusive"
    r"|(?:US|U\.S\.|American|European|ISO)\s+(?:date\s+)?(?:format|order))"
    rf"(?:\s*,?\s+{_UNLESS})?[\s.;)\]]*"
    r"|\s*(?:(?:all(?:\s+of)?(?:\s+the)?|the)\s+)?(?:[\w'\u2019/-]+\s+){0,2}?dates(?:\s+of\s+the"
    r"(?:\s+(?!(?:is|are|was|were)\b)[\w'\u2019/-]+){1,4})?\s+(?:are|were)\s+(?:(?:listed|shown"
    r"|set\s+(?:out|forth)|given|summarized|described)\s+)?(?:below|above|here|herein|in\s+(?:the\s+)?"
    r"(?:table|chart|list|paragraphs?|exhibit|attachment|appendix)(?:\s+(?:below|above|[A-Z\d]{1,3}))?)"
    r"[\s.]*",
    re.IGNORECASE,
)
_APPROXIMATELY = re.compile(r"\b(?:approximat|estimate)", re.IGNORECASE)
# "The dates and times of the calls are listed below.": where some records' times stand, no more
_WHERE_LISTED = re.compile(
    r"\s*the\s+(?:[\w'\u2019/-]+\s+){0,2}?times(?:\s+of\s+the(?:\s+(?!(?:is|are|was|were)\b)"
    r"[\w'\u2019/-]+){1,4})?\s+(?:are|were)\s+"
    r"(?:(?:listed|shown|set\s+(?:out|forth)|given|summarized|described)\s+)?(?:below|above|here|herein"
    r"|in\s+(?:the\s+)?(?:table|chart|list|paragraphs?|exhibit|attachment|appendix)"
    r"(?:\s+(?:below|above|[A-Z\d]{1,3}(?:\s+(?:to|through|and)\s+\d{1,3})?))?)[\s.]*",
    re.IGNORECASE,
)
_QUOTED = re.compile(r"\"[^\"]*\"|\u201c[^\u201d]*\u201d")
# 'Coordinated Universal Time ("UTC")', '(hereinafter "UTC")': a short name, not quoted words
_SHORT_NAME = re.compile(
    rf"(?P<a>[(\[]\s*)(?P<b>(?:hereinafter|hereafter|or)?\s*[\"\u201c])(?P<n>{_ABBR})"
    r"(?P<c>[\"\u201d])(?P<d>\s*[)\]])"
)


@dataclass(frozen=True)
class Statement:
    """One sentence that gives times a zone."""

    sentence: str  # as the document writes it
    start: int  # where it stands in the paragraph's whole text
    end: int
    zone: str | None  # the zone, by its WRITTEN_ZONES name; None when code does not read it
    words: str  # the zone as the document writes it
    paragraph_id: str = ""
    approximate: bool = False  # it says that the document's times are approximate
    phone_set: bool = False  # it says what zone a phone was set to, not the document's times


# why a document's times are not read, as the Timeline says it
NOT_READ = "the document writes about its times or a time zone in words Mabillon does not read"
TWO_ZONES = "the document states two time zones for its times"
# "9:07 p.m." is then "about 9:07 p.m.", which no check reads yet (overseer, 2026-12-31)
APPROXIMATE = "the document says that its times are approximate"
# a time with no zone is read in the phone's zone, so a document that says the phone kept another
# ("The phone was set to UTC.") leaves it unread (duet's review of PR #419)
PHONE_SET = (
    "the document says a phone was set to another time zone than the one Mabillon reads it in"
)


class Unread(ValueError):
    """The document writes about its times, or a time zone, in words code does not read; it gives
    two zones; or it says its times are approximate. `note` is why, with no quote."""

    def __init__(self, why: str, note: str, statement: Statement) -> None:
        super().__init__(why)
        self.note = note
        self.statement = statement


def _name(words: str) -> str | None:
    """The WRITTEN_ZONES name for the zone words of a read form; None when they name two zones
    ("EST/PDT") or a short name in brackets says another ("Eastern Time (CST)", "Eastern Standard
    Time (EDT)")."""
    parts = [p for p in re.split(r"\s*[(\[]\s*|\s*[)\]]\s*", words) if p]
    names = [_one(p) for p in parts]
    first = names[0]
    if "/" in first:
        return None
    for other in names[1:]:
        if other == first or {first, other} == {"utc", "gmt"}:
            continue
        # "Eastern Time (EST)" and "EST (Eastern Time)" may mean the clock of the day or the
        # fixed offset, so neither is picked
        return None
    return first


def _one(words: str) -> str:
    w = " ".join(words.split())
    if re.fullmatch(_ZERO, w):
        return "utc"
    if w in _PLACES:
        return _PLACES[w]
    if (city := w.casefold()) in CITY_TIMES:
        return _PLACES.get(CITY_TIMES[city], city)  # one name for one clock
    both = re.fullmatch(_BOTH, w, re.IGNORECASE)
    if both is not None:
        a, b = both.group(1).upper(), both.group(2).upper()
        return _REGIONS[a] if a == b else f"{a}/{b}"
    low = w.casefold()
    if low.startswith(("coordinated", "universal")):
        return "utc"
    if low.startswith("greenwich"):
        return "gmt"
    if low[:2] in _LETTERS and len(low) == 2:
        return _REGIONS[low[0].upper()]
    if len(low) == 3 and low[1:] in ("st", "dt") and low[0].upper() in _REGIONS:
        return low
    if _LONE_REGION.match(low):
        kind = re.search(r"\b(standard|daylight)\b", low)
        if kind is not None:
            return low[0] + kind.group(1)[0] + "t"
        return f"{low.split()[0]} time"
    return low


_LONE_REGION = re.compile(rf"{_REGION}(?:\s+(?:standard|daylight))?", re.IGNORECASE)
_REGIONS = {"E": "eastern time", "C": "central time", "M": "mountain time", "P": "pacific time"}
_PLACES = {
    "America/New_York": "eastern time",
    "America/Chicago": "central time",
    "America/Denver": "mountain time",
    "America/Los_Angeles": "pacific time",
}
_LETTERS = frozenset(f"{x.lower()}t" for x in _REGIONS)


_LETTERS_OF_THEIR_OWN = {"\u00f8": "o", "\u00d8": "O", "\u0142": "l", "\u0141": "L", "\u0111": "d",
                         "\u0110": "D", "\u0131": "i"}  # fmt: skip


def _plain_letters(text: str) -> str:
    """The text with each accented letter as its plain one ("Bogot\u00e1" as "Bogota"), so that a
    place is a capital word whatever its language. No offset moves."""
    if text.isascii():
        return text
    out: list[str] = []
    for c in text:
        if unicodedata.combining(c):  # an accent of its own, after its letter
            out.append(out[-1].lower() if out and out[-1].isalpha() else " ")
            continue
        base = _LETTERS_OF_THEIR_OWN.get(c) or unicodedata.normalize("NFD", c)[0]
        out.append(base if base.isascii() and base.isalpha() else c)
    return "".join(out)


def unquoted(text: str) -> str:
    """The text with quoted words blanked, a quoted short name kept, an accented letter as its plain
    one, offsets unchanged."""

    def keep(m: re.Match[str]) -> str:
        return (
            m.group("a") + " " * len(m.group("b")) + m.group("n")
            + " " * len(m.group("c")) + m.group("d")
        )  # fmt: skip

    def blank(m: re.Match[str]) -> str:
        said = m.group(0)
        # 'The log is in "UTC".': a zone and nothing else is the document's own word
        alone = _NAMES_ZONE.fullmatch(said[1:-1].strip(" .,"))
        return f" {said[1:-1]} " if alone else " " * len(said)

    return _QUOTED.sub(blank, _SHORT_NAME.sub(keep, _plain_letters(text)))


def _away(sentence: str, lead: str = "") -> list[re.Match[str]]:
    """Every zone, offset or time zone the sentence names away from a clock time. `lead` is the
    text right before it: a sentence, or a paragraph, can break after "9:07 p.m." and leave "EDT."
    to the next."""
    out = []
    beside = lead + sentence  # with each zone beside a clock time blanked: "9:07 p.m. UTC (EST)"
    k = len(lead)
    for m in _NAMES_ZONE.finditer(sentence):
        a, b = m.span()
        if _AFTER_CLOCK.search(beside[: k + a]):
            beside = beside[: k + a] + " " * (b - a) + beside[k + b :]
            continue
        before, z = sentence[:a], m.group()
        if (m["named"] and m["cap"] or m["capitals"]) and _NOUN_GOES_ON.match(sentence, b):
            continue  # "the Relay Time calls"
        if z.endswith("Time") and _IN_A_NAME.search(before) and _NAME_AFTER.match(sentence, b):
            continue
        if z.casefold() in (
            "time zone",
            "timezone",
            "time-zone",
            "local time",
        ) and _PHONES_ZONE.search(before):
            continue  # "the phone's time zone"
        if m["unsure"] and not _stands_as_a_zone(sentence, m):
            continue
        out.append(m)
    return out


def _stands_as_a_zone(sentence: str, m: re.Match[str]) -> bool:
    """Whether "ET", "WEST" or "Eastern" stands where a zone can: these are also initials, a name's
    or a plain word."""
    a, b = m.span()
    before, z = sentence[:a], m.group()
    if _NAME_GOES_ON.match(sentence, b):  # "the Eastern District", "in Mountain View"
        return False
    if z.islower() and not _WORDS_END.match(sentence, b):  # "central booking"
        return False
    of = _INITIALS.search(before)
    if of is not None and "".join(of.groups()) == z:  # "Marcus Tate (MT)"
        return False
    heading = before.casefold().endswith("time, ") and not sentence[b:].strip(" .)")
    if _LETTERS_TIME.fullmatch(z) and _KEEPS.search(before):
        return True
    if heading or _BEFORE_ZONE.search(before) or _AFTER_ZONE.match(sentence, b):
        return True
    if _THE.search(before):  # "the Eastern clock", "converted to the Eastern."
        return len(z) > 2 and _WORDS_END.match(sentence, b) is not None
    rest = before + sentence[b:]
    return _TO_ZONE.search(before) is not None and _ABOUT_TIME.search(rest) is not None


def _gives_a_zone(sentence: str, lead: str = "") -> str | None:
    """The words of a sentence that is none of the read forms which leave the document's times
    unread: the zone it names, or its subject where that is the document's times. None when it
    says nothing of either, or is on the closed list."""
    zones = _away(sentence, lead)
    if zones:
        rest, last = "", 0
        for m in zones:
            rest, last = f"{rest}{sentence[last : m.start()]}@", m.end()
        rest = " ".join((rest + sentence[last:]).split())
        region = len(zones) == 1 and _REGION_ZONE.fullmatch(zones[0].group())
        if region and _PLACE_IN.fullmatch(rest):
            return None
        return zones[0].group()
    if _WHERE_LISTED.fullmatch(sentence):
        return None
    return _sets_a_clock(sentence) or _of_its_times(sentence)


def _sets_a_clock(sentence: str) -> str | None:
    """The words that set a phone, or its clock, to something that is not plainly no zone."""
    for m in _SETS_A_CLOCK.finditer(sentence):
        if m["clock"] and _CLOCK_RIGHT.fullmatch(sentence, m.end()):
            continue
        said = next((g for g in "abc" if m[g]), None)
        if said and _OTHER_THING.search(sentence[: m.start(said)]):
            continue
        return m.group().strip()
    return None


def _phone_set_to(sentence: str, lead: str) -> str | None:
    """The zone on the closed list a sentence says a phone was set to, and says no more."""
    zones = _away(sentence, lead)
    if not zones and (city := _PHONE_SET_CITY.fullmatch(sentence)) is not None:
        return f"{city['city']} time"
    if len(zones) != 1 or not re.fullmatch(_ONE_ZONE, zones[0].group(), re.IGNORECASE):
        return None
    a, b = zones[0].span()
    rest = " ".join(f"{sentence[:a]}@{sentence[b:]}".split())
    words = " ".join(zones[0].group().split())
    return words if _PHONE_SET.fullmatch(rest) and _name(words) is not None else None


def _of_its_times(sentence: str) -> str | None:
    """The words that speak of the document's times, or of its dates alone, None when the
    sentence does not."""
    times = _ITS_TIMES.search(sentence) or _ACTS_ON_TIMES.search(sentence)
    if times is None and not _DATES_OF_NO_CLOCK.fullmatch(sentence):
        times = _DATES_ALONE.search(sentence)
    return times.group().strip(" ,;:(") if times is not None else None


def statements(text: str, lead: str = "") -> list[Statement]:
    """Every sentence of this text that gives times a zone, in order. `lead` is the end of the
    paragraph before."""
    from core.timeline.stated import sentences

    out = []
    plain = unquoted(text)
    before = f"{unquoted(lead)[-60:]} "
    for a, b in sentences(text):
        said = plain[a:b]
        for form in (_PLAIN, _CONVERTED, _ZONE_IS):
            m = form.fullmatch(said)
            if m is not None:
                words = " ".join(m.group("zone").split())
                out.append(Statement(text[a:b].strip(), a, b, _name(words), words))
                break
        else:
            led = (before + plain[:a])[-60:]
            if (z := _phone_set_to(said, led)) is not None:
                out.append(Statement(text[a:b].strip(), a, b, _name(z), z, phone_set=True))
            elif (z := _gives_a_zone(said, led)) is not None:
                about = _APPROXIMATELY.search(said) is not None and _of_its_times(said) is not None
                words = " ".join(z.split())
                out.append(Statement(text[a:b].strip(), a, b, None, words, approximate=about))
    return out


def settle(found: Iterable[Statement]) -> Statement | None:
    """The one statement that gives the times their zone, None when there is none. Raises Unread
    when they are approximate, when one is not read, or when two name different zones."""
    said = [s for s in found if not s.phone_set]
    for s in said:
        if s.approximate:
            raise Unread(f"{APPROXIMATE}: \u201c{short(s.sentence)}\u201d", APPROXIMATE, s)
    first: Statement | None = None
    for s in said:
        if s.zone is None:
            raise Unread(
                f"the document says \u201c{short(s.sentence)}\u201d about its times or a time zone,"
                " which code does not read",
                NOT_READ,
                s,
            )
        if first is not None and s.zone != first.zone and {s.zone, first.zone} != {"utc", "gmt"}:
            raise Unread(f"{TWO_ZONES}: {first.words} and {s.words}", TWO_ZONES, s)
        first = first or s
    return first


def short(sentence: str, most: int = 160) -> str:
    said = " ".join(sentence.split())
    return said if len(said) <= most else said[: most - 1].rsplit(" ", 1)[0] + "\u2026"


def by_document(conn: sqlite3.Connection) -> dict[str, list[Statement]]:
    """Government document id -> its statements, each with its paragraph's id."""
    from core.ingest.govdoc import whole_paragraphs

    out: dict[str, list[Statement]] = {}
    last: dict[str, str] = {}  # the paragraph before
    for p in whole_paragraphs(conn):
        doc = p.first.govdoc_id
        for s in statements(p.text, last.get(doc, "")):
            out.setdefault(doc, []).append(replace(s, paragraph_id=p.first.id))
        last[doc] = p.text
    return out


def of_paragraph(conn: sqlite3.Connection, paragraph_id: str) -> Statement | None:
    """The one statement that gives the times of this paragraph's document their zone, or None.
    Raises Unread (see `settle`)."""
    return _settled(_texts(conn, paragraph_id))


def phones_set(conn: sqlite3.Connection, paragraph_id: str) -> list[Statement]:
    """What this paragraph's document says its phones were set to ("The phone was set to UTC.")."""
    return [s for s in _found(_texts(conn, paragraph_id)) if s.phone_set]


def _texts(conn: sqlite3.Connection, paragraph_id: str) -> tuple[str, ...]:
    """The paragraphs of this paragraph's document, each whole."""
    row = conn.execute(
        "SELECT govdoc_id FROM govdoc_paragraphs WHERE id = ?", (paragraph_id,)
    ).fetchone()
    if row is None:
        return ()
    texts = conn.execute(
        "SELECT group_concat(text, char(10)) FROM (SELECT para_no, text FROM govdoc_paragraphs"
        " WHERE govdoc_id = ? ORDER BY para_no, page, char_start, id) GROUP BY para_no",
        (row[0],),
    ).fetchall()
    return tuple(t for (t,) in texts)


@lru_cache(maxsize=16)
def _found(texts: tuple[str, ...]) -> tuple[Statement, ...]:
    return tuple(
        s for lead, t in zip(("", *texts), texts, strict=False) for s in statements(t, lead)
    )


def _settled(texts: tuple[str, ...]) -> Statement | None:
    return settle(_found(texts))

"""What a claim says a message, a file or a contact holds, against what the record holds.

A figure that the claim gives in its own words, a price, a weight or a house number, must stand in
the messages a part cites. A file is of the kind its stored type or its name says, and what a photo
shows no record says. A name that a number is "saved as" is the one that phone saves for it.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from typing import Any

from core.audit.claim_counts import LOOSE, NUMBER, number
from core.audit.record_search import RecordSearch

# ---------------------------------------------------------------- figures

_SCALE = {
    "hundred": 100, "hunned": 100, "hunnid": 100, "thousand": 1000, "grand": 1000, "k": 1000,
    "million": 10**6, "dozen": 12,
}  # fmt: skip
_FIGURE = re.compile(
    rf"(?:(?P<cur>[$€£]) ?)?(?:(?P<d>\d+(?:,\d{{3}})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)"
    rf"|(?<![\w-])(?P<w>{NUMBER})(?![a-z]))"
    rf"(?:(?:[ -]?(?P<k>k)|[ -](?P<s>{'|'.join(x for x in _SCALE if x != 'k')}))\b)?"
    r"(?P<half> and a half\b)?",
    re.I,
)
_NAMES_IT = re.compile(  # "Item 3", "ending in 0177", "page 4": a number that names something
    r"(?:\b(?:item|exhibit|phone|device|line|report|case|pages?|paragraphs?|para|counts?|section"
    r"|nos?|numbers?|unit|subject|target|account|agent|officer|room|route|end(?:ing|s|ed)?(?: (?:in"
    r"|with|on))?|digits|version|id|utc|gmt)\.? ?|#|\w[-_.@]|\w)$",
    re.I,
)
_AT_AN_HOUR = re.compile(  # "at 8", "a little after eleven": an hour, which the times check
    r"\b(?:at|by|around|about|until|till?|before|after|past|from|to|between|and|through|near)"
    r"(?: (?:about|around|exactly|roughly))? $",
    re.I,
)
_OF_TIME = re.compile(  # and a number of days or of the people and records that others check
    r"^(?:st|nd|rd|th)?[ -](?:\w+ )?(?:seconds?|minutes?|hours?|days?|nights?|weeks?|months?|years?"
    r"|o'clock|hrs?|mins?|secs?|a\.?m|p\.?m|half of|men|women|people|persons?|individuals?|parties"
    r"|sides|(?:tele)?phones?|devices?|handsets?|numbers?|accounts?|users?|subjects?|defendants?"
    r"|contacts?|participants?|members?|apps?|platforms?|chats?|groups?|occasions?|parts|records?"
    r"|others?|messages?|texts?|calls?|photos?|pictures?|images?|videos?|files?|attachments?|words?"
    r"|more|separate|different|distinct|further|additional)\b|^ of (?:them|these|those|which)\b"
    r"|^ of the (?:\w+ )?(?:men|women|people|messages?|texts?|calls?|entries|records?)\b"
    rf"|^ of the {NUMBER}\b",
    re.I,
)
_HEDGE = re.compile(
    r"\b(?:about|around|approximately|roughly|nearly|almost|some|over|under|more than|less than"
    r"|at least|up to|as much as|close to|just)(?: \w+)? $",
    re.I,
)
_THE_NUMBER = re.compile(
    r"\b(?:the|these|those|his|her|their|both|all|first|last|next|other|another|or|on) $", re.I
)
_YEAR = re.compile(r"(?:19|20)\d\d")


def _value(m: re.Match[str]) -> float:
    n = float(m["d"].replace(",", "")) if m["d"] else float(number(m["w"]))
    n *= _SCALE[(m["k"] or m["s"] or "").casefold()] if m["k"] or m["s"] else 1
    return n + (0.5 if m["half"] else 0)


def figures_in(text: str) -> set[float]:
    """Every number a text holds, in figures or in words, "1.2k" and "12 hundred" read as such."""
    out: set[float] = set()
    for m in _FIGURE.finditer(unicodedata.normalize("NFKC", text)):
        n = _value(m)
        out |= {n, float(int(n))}
        if m["d"]:
            out.add(float(m["d"].replace(",", "")))
    if re.search(r"\bcouple\b|\bpair\b", text, re.I):
        out.add(2.0)
    if re.search(r"\ba (?:hundred|dozen|grand|k)\b", text, re.I):
        out |= {100.0, 12.0, 1000.0}
    return out


def figure_not_held(said: str, texts: Sequence[str], lines: Sequence[str], calls: bool) -> str:
    """The first figure of a part that no message it cites holds, or "". `said` is the part with
    its quotes, days, times, names, telephone numbers and counts blanked."""
    said = " ".join(said.split())
    held = set().union(*map(figures_in, texts), set())
    ends = {n[a:b] for x in lines for n in re.findall(r"\d{10,}", x)
            for a, b in ((-10, -7), (-4, None), (-3, None))}  # fmt: skip
    for m in _FIGURE.finditer(said):
        n, before, after = _value(m), said[: m.start()], said[m.end() :]
        if re.match(r"\w", after) and not re.match(
            r"(?:st|nd|rd|th|x|lbs?|g|oz|kg|mm|mg)\b", after
        ):
            continue  # a name with a number in it
        if not m["cur"]:
            if calls or n == 1 or _NAMES_IT.search(before) or _OF_TIME.match(after):
                continue
            if m["w"] and _THE_NUMBER.search(before):
                continue
            if n <= 24 and _AT_AN_HOUR.search(before) or m["d"] and _YEAR.fullmatch(m["d"]):
                continue
            if re.match(r"(?:st|nd|rd|th)\b(?! (?:st(?:reet)?|ave(?:nue)?)\b)", after, re.I):
                continue
            if m["d"] and (m["d"] in ends or re.match(r"[:/]\d", after) or before[-1:] in ":/"):
                continue
        near = max(1.0, n / 10) if _HEDGE.search(before) else 0
        if not any(abs(n - h) <= near for h in held):
            return " ".join(m[0].split())
    return ""


# ---------------------------------------------------------------- what no message shows

_WHAT_FOR = re.compile(
    r"\b(?:in order (?:not )?to|so as (?:not )?to|in an? (?:effort|attempt|bid) to|so that"
    r"|for the purpose of|with the (?:aim|goal|intent(?:ion)?) (?:of|to)"
    r"|to (?:avoid|evade|conceal|hide|prevent|keep))\b(?P<rest>[^.;,]*)",
    re.I,
)
_ACT = (
    r"(?:met|went|drove|travel\w*|arrived|walked|paid|bought|sold|delivered|handed|collected"
    r"|dropped off|stole|opened|viewed|saw|(?:switched|turned) (?:on|off))"
)
_DID = re.compile(  # a side did it, or it was done to what was sent
    rf"(?:\x03|\b(?:he|she|who|and))(?: \w+ly| then| also| later)? (?P<a>{_ACT}|read"
    r"(?= \x02| (?:the|that|this|his|her|their|it)\b))\b"
    rf"|\b(?:was|were|been) (?:\w+ly )?(?P<b>{_ACT}|read)\b(?! as\b)",
    re.I,
)


def no_message_shows(own: str, said: str, texts: Sequence[str]) -> str:
    """The words of a part that tell what somebody did away from the chat, or what for, when the
    messages it cites do not say so, or "". `said` has its names marked and its quotes blanked,
    `own` also what a side is reported to have written."""
    held = _stems(" ".join(texts))
    for m in _WHAT_FOR.finditer(said):
        if not _stems(" ".join(w for w in re.findall(r"[^\W\d_]{4,}", m["rest"])
                               if w.casefold() not in _PLAIN)) <= held:  # fmt: skip
            return " ".join(m[0].split()[:4])
    for m in _DID.finditer(own):
        act = m["a"] or m["b"]
        if not _stems(act) & held:
            return act
    return ""


# ---------------------------------------------------------------- files

_KIND_OF = {
    "photo": r"image/|\.(?:jpe?g|png|heic|heif|gif|webp|bmp|tiff?)\b",
    "video": r"video/|\.(?:mp4|mov|3gpp?|avi|m4v|mkv|webm)\b",
    "voice note": r"audio/|\.(?:amr|opus|ogg|m4a|mp3|caf|wav|aac)\b",
    "PDF": r"/pdf|\.pdf\b",
    "document": r"/pdf|/msword|officedocument|text/plain|/rtf|opendocument"
    r"|\.(?:pdf|docx?|xlsx?|txt|rtf|odt|pptx?|pages|csv)\b",
    "contact card": r"vcard|\.vcf\b",
}
_A_FILE = {
    "photo": r"photo(?:graph)?s?(?! app)|pictures?(?: messages?)?|images?|screenshots?|selfies?",
    "video": r"videos?(?! ?(?:calls?|chat|conference))|video (?:clips?|files?|messages?"
    r"|recordings?)",
    "voice note": r"(?:voice|audio) (?:notes?|memos?|messages?|recordings?|clips?|files?)"
    r"|audio(?= (?:note|file|clip))",
    "PDF": r"PDFs?(?: files?| documents?)?",
    "document": r"documents?(?= (?:file|attached|named|titled|to|with)|\W|$)",
    "contact card": r"(?:contact|business) cards?|vcards?",
}
_FILES = {k: re.compile(rf"\b(?:{v})\b", re.I) for k, v in _A_FILE.items()}
_GIVEN = re.compile(  # it is sent or held, and not only spoken of
    r"\b(?:sent|sends|received|got|shared|forwarded|attach\w*|held|holds?|contain\w*|included"
    r"|transmitted|posted|with|exchanged)\b",
    re.I,
)
_SHOWS = re.compile(
    r"^(?: (?:file|message|attachment)s?)?(?: that| which)?,? (?:of|show(?:s|ed|ing)?"
    r"|depict(?:s|ed|ing)?|portray\w*|captur\w+)\b(?! (?:his|her|their|its|the) own\b)"
    r"(?P<what>[^,.;]*?)(?=$|[,.;]| (?:at|on|in|to|from|with|by|over|via|and|which|that)\b)",
    re.I,
)
_PLAIN = frozenset(
    "a an the his her their its some several two three four this that these those of to from in on"
    " at by with and or same it him them himself herself what appears appeared be as following"
    " which was were is are attached one more than".split()
)


def _stems(text: str) -> set[str]:
    return {w.casefold()[:4] for w in re.findall(r"[^\W\d_]+", text)}


class Content:
    """What the cited messages, files and contacts hold, for the words of a part."""

    def __init__(self, search: RecordSearch) -> None:
        self.search = search

    def file_unlike(self, said: str, texts: Sequence[Any]) -> str:
        """Why the files a part speaks of are not those its messages hold, or "". `said` is the
        part without its quotes and without what somebody is said to have written."""
        if not texts or not _GIVEN.search(said):
            return ""
        files = [f for r in texts for f in self.search.files_of(r)]
        words = " ".join(r.text for r in texts)
        for kind, rx in _FILES.items():
            m = rx.search(said)
            if not m or kind == "document" and _FILES["PDF"].search(said):
                continue
            if not files:
                if not _stems(m[0]) & _stems(words):
                    return f"no message it cites holds a file, so {m[0]!r} is open"
                continue
            if not any(re.search(_KIND_OF[kind], f, re.I) for f in files):
                return (
                    f"no file it cites is said to be a {kind}: they are {', '.join(files[:2])};"
                    f" {m[0]!r} differs when the type or the name says another kind, else it is"
                    " open"
                )
            if shown := _SHOWS.match(said[m.end() :]):
                told = _stems(" ".join(w for w in re.findall(r"[^\W\d_]+", shown["what"])
                                       if w.casefold() not in _PLAIN))  # fmt: skip
                if told - _stems(words + " " + " ".join(files)):
                    return (
                        f"what {m[0]!r} shows stands in no record: {shown[0].strip()!r} is open, a"
                        " part of its own"
                    )
        return ""

    # ---------------------------------------------------------------- the names a phone saves

    def names_said(self, words: str) -> list[str]:
        """The names that some words say a phone saves for a number."""
        return [next(filter(None, m.group("q", "n"))).strip(" .,") for m in _SAVED.finditer(words)]

    def saved_unlike(self, words: str, contacts: Sequence[str], rows: Sequence[Any]) -> str:
        """Why a name is not the one that phone saves, or "": it is compared with the cited
        contacts, else with what the phone calls the sides of the cited records."""
        held: list[str] = []
        for i in contacts:
            row = self.search.conn.execute("SELECT name FROM contacts WHERE id = ?", (i,))
            held += [n for (n,) in row if n]
        if not held:
            for r in rows:
                sides = {x for x in (r.sides[0], *r.sides[1], self.search.chat_account(r)) if x}
                held += [n for x in sides for n in self.search.printed(x, r.device_id)]
        if not held:
            return ""
        have = {_letters(n) for n in held}
        for n in self.names_said(words):
            if _letters(n) and _letters(n) not in have:
                return (
                    f"{n!r} is not the name the records it cites give"
                    f" ({', '.join(dict.fromkeys(held[:3]))})"
                )
        return ""

    # ---------------------------------------------------------------- how many in a list

    def number_unlike(self, said: str, texts: Sequence[Any], shown: bool) -> str:
        """Why the members of a group or the saved contacts are not as many as a part says."""
        if texts and (m := _MEMBERS.search(said)):
            sizes = {len(self.search.members_of(r)) for r in texts}
            loose = LOOSE.search(said[: m.start()])
            n = number(m["n"]) + bool(loose and re.match(r"more than|over", loose[0], re.I))
            if shown and not (n <= max(sizes) if loose and loose["min"] else n in sizes):
                return f"{m[0]!r}: its chat shows {max(sizes)} accounts, and others may be in it"
            if not shown and n >= max(sizes):
                return f"{m[0]!r}: its chat shows {max(sizes)}, and others may be in it: open"
        if m := _CONTACTS.search(said):
            on = [self.search.contacts_on(d) for d in self.search.phones_of(said)]
            sizes = {x for c in on for x in (len(c), len({i.partition("#")[0] for i in c}))}
            if shown == (number(m["n"] or m["n2"]) not in sizes):
                return f"{m[0]!r}: that phone's file holds {' or '.join(map(str, sorted(sizes)))}"
        return ""


def _letters(name: str) -> str:
    return "".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", name).casefold()))


_MEMBERS = re.compile(
    rf"(?<![\w,-])(?P<n>{NUMBER}) (?:[a-z-]+ ){{0,2}}?(?:participants|members)\b", re.I
)
_CONTACTS = re.compile(
    rf"(?<![\w,-])(?P<n>{NUMBER}) (?:saved |stored )(?:contacts|names|numbers|entries)\b"
    rf"|(?<![\w,-])(?P<n2>{NUMBER}) (?:\w+ )?(?:contact|phone ?book|address book) entries\b",
    re.I,
)
_A_NAME = r"[A-Z][\w'&-]*(?: (?:[A-Z\d][\w'&-]*|[A-Z]\.|\d+))*"
_SAVED = re.compile(
    r"\b(?:saved|stored|listed|labell?ed|entered|registered)\b"
    r"(?:(?!\b(?:as|under)\b)[^.;,\"“]){0,60}?"
    r" (?:as|under(?: the)?(?: contact| saved)?(?: name)?(?: of)?|by the name(?: of)?)"
    rf" (?:[\"“](?P<q>[^\"”]+)[\"”]|(?P<n>(?-i:{_A_NAME})))",
    re.I,
)

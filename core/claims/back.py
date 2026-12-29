"""Words of a proposed claim that stand for something said earlier in the document.

"A call from VOSS's number" and "on the day VOSS reported the key lost" are right for their
paragraph, and nobody can look them up in the phone's records: the number and the day stand in an
earlier paragraph. Claim proposal reads one paragraph at a time, so such a claim keeps the gap.
"Not covered" on the Set up page (core/claims/left_out.py) lists these words, and the examiner adds
what they stand for.

Code reads the claim's words and nothing else. It does not say what they mean, changes no claim and
no verdict, and leaves a claim open to "Accept all". The words that make a claim wait there are
core/claims/guard.points_elsewhere, which this list does not repeat.

What it does not find: a person, phone or app the claim leaves out without a word for it, and an
account named only by whose it is ("VOSS's account").
"""

from __future__ import annotations

import re

from core.claims import guard

_NO_NUMBER = r"(?!\W{0,3}(?:(?:is|was|of|ending(?:\s+in)?)\W+)?\(?\+?\d)"
# "VOSS's number", "the same number", "the number of Exhibit 3A", "the number shown as Marge"
_NUMBER = re.compile(
    r"(?<!\bis )(?<!\bwas )(?<!\bas )(?<!\bis the )(?<!\bas the )"
    r"\b(?:(?!It['’])(?:the\s+(?:[\w-]+\s+)?)?(?-i:[A-Z])[\w.]*(?:\s+(?-i:[A-Z])[\w.]*)*['’]s?"
    r"|the\s+[\w-]+['’]s|his|her|their|the\s+same)\s+"
    rf"(?:(?:cell|cellular|mobile|phone|telephone)\s+){{0,2}}numbers?\b{_NO_NUMBER}"
    r"|(?<!\bis )(?<!\bwas )(?<!\bas )\bthe\s+(?:phone\s+|telephone\s+)?number\s+"
    rf"(?:of\s+(?:the\s+)?(?-i:[A-Z])[\w-]*(?:\s+(?-i:[A-Z0-9])[\w-]*)*(?![\w-]){_NO_NUMBER}"
    r"|(?:shown|saved)\b(?!.*\d{3}\D{0,2}\d{4}))",
    re.IGNORECASE,
)
_EITHER = re.compile(
    r"\b(?:either|neither)\s+(?:of\s+the\s+(?:two\s+)?)?(?:cell\s*|tele)?"
    r"(?:phones?|devices?|handsets?|numbers?|accounts?)\b",
    re.IGNORECASE,
)
_PART_OF_TIME = r"(?:day|night|morning|evening|afternoon|weekend|week|month)"
_MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"  # after "on", "(", ","
_A_DATE = rf"(?:\d{{1,2}}\s+)?{_MONTH}\s+\d|\d{{1,4}}[-/]\d"
# "on the day VOSS reported the key lost", "the morning after the affiant watched the net"
_EVENT = re.compile(
    rf"\bthe\s+{_PART_OF_TIME}\s+(?:(?:before|after|when|that)\s+)?"
    r"(?:(?-i:I|[A-Z][\w.]+)|he|she|they|we|the\s+[\w-]+)\s+(?:had\s+)?"
    rf"(?:[a-z]+(?:ed|ld|nt|ft|pt)|was|were|saw|met|took|came|got|gave|made|began|found)\b"
    rf"(?!\W+(?:on\s+)?(?:{_A_DATE}))",
    re.IGNORECASE,
)
_JUST_DATED = re.compile(rf"(?:{_MONTH}\s+\d{{1,2}},?\s+\d{{4}}|\d[-/]\d{{2,4}}),?\s*$", re.I)
_RECORD = (
    r"(?:i?messages?|texts?|calls?|repl(?:y|ies)|answers?|e-?mails?|voicemails?|posts?|payments?"
    r"|transfers?|pictures?|photographs?|photos?|videos?|purchases?|sales?|buys?|meetings?|visits?"
    r"|deliver(?:y|ies)|trips?)"
)
# "the second controlled purchase", "the 6:38 p.m. message", in a claim with no date
_WHICH = re.compile(
    r"\b(?:the|that|this|his|her|their)\s+"
    r"(?:(?:first|second|third|fourth|last|earlier|later|final|next|previous)\s+"
    r"(?:of\s+the\s+)?(?:[\w-]+\s+)?"
    r"|(?:\d{4}|\d{1,2}:\d\d(?:\s*[ap]\.?m\b\.?)?)\s+(?:(?:hrs|hours)\s+)?)"
    rf"{_RECORD}\b",
    re.IGNORECASE,
)
_RECORDS = re.compile(r"^\s*(?:The|These|Those)\s+records\b(?=\s+(?:show|list|contain|do\b|have))")
# "“tote” in the messages of that night means a tub": whose message is not said
_MEANS = re.compile(
    r"\b(?:means?|meant|refers?\s+to|describes?|stands?\s+for|(?:is|are|was|were)\s+"
    r"(?:[\w-]+\s+)?(?:asking|telling|wondering|saying))\b",
    re.IGNORECASE,
)
_THE_RECORD = re.compile(
    rf"\b(?:the|those|these)\s+(?:(?!that\b|the\b)[^\s,;]+,?\s+){{0,6}}?{_RECORD}\b", re.IGNORECASE
)
_SIDE = re.compile(
    rf"\b(?:from|with)\s+(?!the\s+{_PART_OF_TIME}\b|\d|{_MONTH})|\bto\s+(?-i:[A-Z(@+])"
    r"|\b(?:between|sent|sends|wrote|replied|texted|called|messaged|exchanged|placed|received)\b"
    rf"|['’]s?\s+(?:[^\s]+\s+){{0,5}}{_RECORD}\b",
    re.IGNORECASE,
)


def points_back(text: str) -> tuple[str, ...]:
    """The claim's words that stand for a number, a day or a record it does not give."""
    plain = guard._ASIDE.sub(" ", guard._unquoted(text))
    out = [m.group(0) for m in _NUMBER.finditer(plain)]
    out += [m.group(0) for m in _EITHER.finditer(plain)]
    out += [
        m.group(0) for m in _EVENT.finditer(plain) if not _JUST_DATED.search(plain[: m.start()])
    ]
    out += [m.group(0) for m in _RECORDS.finditer(plain)]
    if not guard._dated(text):
        out += [m.group(0) for m in _WHICH.finditer(plain)]
    if means := _MEANS.search(plain):
        head = plain[: means.start()]
        if (its := _THE_RECORD.search(head)) and not _SIDE.search(head):
            out.append(its.group(0))
    marked = {w.casefold() for w in guard.points_elsewhere(text)}
    said = dict.fromkeys(" ".join(w.split()) for w in out)
    return tuple(w for w in said if w.casefold() not in marked)

from __future__ import annotations

import re

from core.claims import extract as ex
from core.claims import written
from core.claims.whole.claim import Claim
from core.claims.whole.dates import days_in
from core.claims.whole.document import shown
from core.claims.whole.words import _HEIGHT, _pairs, fold

# the number of a row, a section or a footnote, and the mark of a footnote, which nobody needs to
# find in a claim
_LEADING = re.compile(
    r"^\s*(?:\(?\d{1,3}(?:\.\d{1,3}){0,3}[.)]?(?=\s+(?:\||[A-Z@“\"(]))(?!\s+(?:[AP]\.?M\b|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec))|#\d{1,4}(?=\s|$)|[*†‡§]+)"
)


_NOTE_MARK = re.compile(
    r"(?<=[a-z][.,;:!?)\"])\d{1,2}(?=\s|$)|(?<=[a-zA-Z]{3})\d(?=[\s,.;]|$)|(?<=\bPhone "
    r"[A-Z])\d(?=\s|$)|\*+"
)


_TITLES = frozenset(
    "Mr Mrs Ms Dr Det Sgt Lt Capt Ofc Off Insp Inv Agent Special Officer Detective Sergeant "
    "Investigator Agents Officers "
    "Detectives Investigators Deputy Deputies Inspector Examiner Analyst Technician Trooper "
    "Defendant Defendants Accused Complainant "
    "Victim Suspect Suspects Government State Court".split()
)


_FIELD = re.compile(
    r"(?:from|to|cc|time|date|timestamp|body|subject|status|source|app|application|source app"
    r"|type|direction|duration|length|number|name"
    r"|message|text|content|attachments?|participants?|party|parties|service|folder|file|size|model|make|serial|details?|notes?|remarks?|re"
    r"|sent|received|read|contact|caption|location|follow-?up|summary|item|device|account|owner|user|via)$",
    re.I,
)


_EXHIBIT = re.compile(
    r"\b(?:\w+['’]?s?['’]?\s+)?(?:Exh?s?\.|GX|DX|Att\.|App\.|Tab|Tr\.)\s*[\w-]*\d[\w:.-]*(?:\s+at\s+\d+(?:-\d+)?)?"
)


def anchors(piece: str) -> list[tuple[str, str]]:
    """What a sentence states that can be looked for in a claim: quoted words, times, days,
    numbers, names."""
    out: list[tuple[str, str]] = []
    rest = _HEIGHT.sub("_", fold(_LEADING.sub("", shown(piece), count=1)))
    rest = re.sub(
        r"\b(?:tables?|paragraphs?|paras?\.?|rows?|pages?|lines?|footnotes?|sections?|§+)\s*\d+(?:\s*(?:and|to|through|-)\s*\d+)?",
        "_",
        rest,
        flags=re.I,
    )
    rest = _EXHIBIT.sub(" _ ", _NOTE_MARK.sub(" ", rest))
    for a, b in reversed(_pairs(rest)):
        if rest[a] == '"' == rest[b - 1] and b - a > 2:
            out.insert(0, ("quote", rest[a + 1 : b - 1].strip(" .,")))
        rest = rest[:a] + " _ " + rest[b:]
    for d in days_in(rest):
        out.append(("day", rest[d.s : d.e]))
        rest = rest[: d.s] + "_" * (d.e - d.s) + rest[d.e :]
    for m in re.finditer(
        r"[\w.+-]+@[\w.-]+\w|(?<!\w)@[\w.]+|(?:\(\d{3}\)\s*|\d{3}[-.\s])?\d{3}[-.]\d{4}|\$?\d[\d,.:]*\d%?|\$?\d",
        rest,
    ):
        out.append(("number", m[0].rstrip(".,:")))
    for m in written._NUMBER_WORD.finditer(rest):
        if not re.search(
            r"\b(?:the|these|those|both|its|their|his|her)\s+$", rest[: m.start()], re.I
        ) and any(v > 1 for _, v, _ in written._word_values(m[0])):
            out.append(("word number", m[0]))
    for m in re.finditer(r"(?<![.!?] )(?<!^)\b[A-Z][\w'-]*(?:\s+[A-Z][\w'-]*)*", rest):
        w = " ".join(x for x in re.sub(r"'s?$", "", m[0]).split() if x not in _TITLES)
        if (
            len(w) > 1
            and not (rest[m.end() : m.end() + 1] == ":" and _FIELD.match(w))
            and w.split()[0].lower() not in ex._OPENERS
            and w not in ("Affiant", "AFFIANT")
            and not re.fullmatch(r"[A-Z]{2,3}", w)
        ):
            out.append(("name", w))
    return list(dict.fromkeys(out))


def says(anchor: tuple[str, str], claims: list[Claim]) -> bool:
    """True if one of the claims holds it, in whatever form."""
    kind, w = anchor
    texts = [fold(c.text) for c in claims]
    if kind == "quote":
        a = re.sub(r"\W+", " ", w.lower()).strip()
        for t in texts:
            if a in re.sub(r"\W+", " ", t.lower()):
                return True
            for m in re.finditer(r'"([^"]+)"', t):
                b = re.sub(r"\W+", " ", m[1].lower()).strip()
                if b and b in a and len(b.split()) * 2 >= len(a.split()):
                    return True
        return False
    if kind == "day":
        d = days_in(w)[0]
        return any(d.days & x.days for t in texts for x in days_in(t, quoted=True))
    if kind == "number":
        k = re.sub(r"[^\w@.]", "", w).strip(".").lower()
        for t in texts:
            if k in re.sub(r"[^\w@.\s]", "", t).lower().split() or k in {
                re.sub(r"[^\w@.]", "", x).strip(".").lower() for x in t.split()
            }:
                return True
            if k.isdigit() and len(k) >= 7 and k in re.sub(r"\D", "", t):
                return True
            if k.isdigit() and int(k) in {v for _, v, _ in written._word_values(t)}:
                return True
        return any(re.search(rf"(?<![\d]){re.escape(w)}(?![\d])", t) for t in texts)
    if kind == "word number":
        v = {v for _, v, _ in written._word_values(w)}
        return any(
            v & {x for _, x, _ in written._word_values(t)}
            or v & {int(x) for x in re.findall(r"\d{1,9}", t)}
            for t in texts
        )
    parts = [x for x in w.lower().split() if len(x) > 1]
    return any(sum(x in t.lower() for x in parts) * 2 >= len(parts) for t in texts)

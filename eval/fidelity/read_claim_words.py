"""The fold "What Mabillon picked out of this claim" on an untested claim's page (#377).

Nothing of it is stored: it is worked out from the claim's text when the page is opened. So it is
read against that text, by rules written apart from the product's own:

- every part is the claim's words, letter for letter, in the claim's order and none twice;
- quotation marks stand around a part only where the claim quotes it;
- each part of the first list is what its label says: a name or an id the case holds or a phone the
  claim calls by name, a phone number, a date or time, an app, or quoted words;
- a phone number, a full date or quoted words of the claim are in the first list, never the second;
- every word of the claim is in one of the lists, or is one that says nothing by itself.

Which names of a claim it finds is the product's own choice. One it did not find must be in the
second list, which says so.
"""

from __future__ import annotations

import re

from eval.fidelity.claim_state import ClaimStates
from eval.fidelity.page_tree import Node
from eval.fidelity.read_words import GO, PageReader, bare, rule

TITLE = "What Mabillon picked out of this claim"
NONE_SEARCHED = "No record settles this claim, so none is shown here."
PICKED = "Names, phone numbers, dates, times, apps and quoted words:"
NOT_CHECKED = (
    "All of these words are the claim's own, not findings. Mabillon did not check whether any of"
    " them is right or is in the files."
)
# where the claim search looked through the records after all
SEARCHED = "The AI then searched the records for it: see What the AI found for this claim."
NOT_SAID = (
    "All of these words are the claim's own, not findings. This list does not say whether any of"
    " them is right."
)
NOTHING = (
    "Mabillon could not pick out any name, phone number, date, time, app or quoted words in this"
    " claim. It may still name some."
)
REST = "Other words in the claim, which it did not pick out:"

# words that say nothing by themselves: only these may be in neither list
_PLAIN = frozenset(
    "a an the of to from by with on in at and that this these those was were is are be been being"
    " or it its his her hers their theirs he she they him them as for did does do had has have"
    " which who whom whose s".split()
)
_WORD = re.compile(r"\w+")
_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
    r"Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\b\.?"
)
_DAY = rf"{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?\b(?:,?\s+20\d\d)?"
_HOUR = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|1[0-2]|[1-9])"
_MANY = (
    r"(?:an?|some|several|few|couple(?:\s+of)?|\d{1,2}|one|two|three|four|five|six|seven|eight|nine"
    r"|ten|eleven|twelve|(?:thir|four|fif|six|seven|eigh|nine)teen|twenty|thirty|forty|fifty)"
)
_SPOKEN = (  # "half past nine", "a quarter to midnight", "ten minutes before noon", "ten o'clock"
    r"(?:(?:quarter\s+(?:to|past|before|after|till|of)|half\s+past|(?:five|ten|twenty)\s+past"
    rf"|(?:{_MANY}\s+(?:min(?:ute)?s?|hours?)|half[\s-](?:an\s+)?hour|quarters?\s+of\s+an\s+hour)"
    rf"\s+(?:to|past|before|after|till|until))\s+(?:midnight|noon|{_HOUR}(?![\w:/]))"
    rf"|(?<!\w){_HOUR}\s+o['’]clock)"
)
_DAY_FIRST = (  # "27 July", "the 1st of May"; "may" with no capital is the verb
    rf"(?<![\w:/.\-])[0-3]?\d(?:st|nd|rd|th)?\s+(?:of\s+)?(?-i:{_MONTH})"
)
_WHEN = re.compile(  # what is always picked: a date with its day, a time of day
    rf"\b{_DAY}|{_DAY_FIRST}|\b{_MONTH}\s+20\d\d|\b\d{{1,2}}:\d\d|\b\d{{1,2}} ?[ap]\.?m\b"
    rf"|\b{_SPOKEN}"
    r"|(?<![\w/.\-])\d{1,2}/\d{1,2}/(?:20)?\d\d(?![\w/])"
    r"|(?<![\w:/.\-])[0-2]\d:?[0-5]\d\s*(?:hrs?|hours)\b|\b(?:midnight|noon)\b",
    re.I,
)
_TIME = re.compile(
    rf"\b{_MONTH}|\b\d{{1,2}}:\d\d|\b\d{{1,2}}\s*[ap]\.?m\b|\b\d{{1,2}}/\d{{1,2}}/\d\d"
    r"|\b(?:20)\d\d\b|\b(?:mid)?night\b|\bnoon\b|\b(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)days?\b"
    rf"|\b\d{{4}}\s*(?:hrs?|hours)\b|\b{_SPOKEN}",
    re.I,
)
_NUMBER = re.compile(
    r"(?<![\w+])(?:\+?1[\s.\-]?)?(?:\(\d{3}\)|\d{3})[\s.\-]?\d{3}[\s.\-]?\d{4}(?!\w)"
)
_LAST_FOUR = r"(?:\bending (?:in|with) {0}(?!\w)|(?<!\w){0} (?:number|line|phone)\b)"  # of a number
_QUOTED = re.compile(r"[\"“]([^\"“”]+)[\"”]")
_APPS = (
    "whatsapp telegram viber facetime skype zoom snapchat instagram facebook messenger kik wickr"
    " threema discord wechat textnow hangouts voice chat duo meet tiktok groupme gmail twitter"
    " reddit tinder grindr linkedin kakaotalk protonmail voxer zello venmo cashapp paypal signal"
    " line wire teams session element slack outlook hinge bumble imo briar twitch steam messages"
    " imessage sms mms rcs text"
).split()
_APP = re.compile(  # "Google Voice", "Facebook Messenger", "text messages"
    rf"(?:(?:apple|google|facebook|microsoft|samsung|android) )?(?:{'|'.join(_APPS)}|cash app)"
    r"s?(?: me| messages?| messenger)?",
    re.I,
)


def _digits(text: str) -> str | None:
    d = re.sub(r"\D", "", text.removesuffix("@s.whatsapp.net"))
    d = d[1:] if len(d) == 11 and d[0] == "1" else d
    return d if len(d) == 10 else None


class _Names:
    """Every name and id the case holds, however a claim may write one."""

    def __init__(self, r: PageReader) -> None:
        f = r.facts
        self.people: dict[str, set[str]] = {
            p: set(_WORD.findall(bare(n).casefold())) for p, n in f.people.items()
        }
        if "person_aliases" in f.held:
            for p, alias in f.db.execute("SELECT person_id, alias FROM person_aliases"):
                self.people.setdefault(p, set()).update(_WORD.findall(bare(alias).casefold()))
        # the case's people and phones, as it names them: a claim's use of one is always found
        self.sure = {bare(n).casefold() for n in f.people.values() if n}
        last = {n.split()[-1] for n in self.sure if n.split()}
        self.sure |= {n for n in last if len(n) > 3}
        whole = {x for a in f.accounts.values() for x in (a[1], a[2])}
        whole |= {x for c in f.recs.values() if c.kind == "contact" for x in (c.name, c.ident)}
        for p in f.phones.values():
            model = re.sub(r"\s*\([^)]*\)", "", p.model or "").strip()
            whole |= {*p.names, p.label, model, model.partition(" ")[2]}
            if m := re.fullmatch(r"dev:item(\d+)", p.id):
                whole.add(f"Item {m[1]}")
        for p in f.phones.values():
            self.sure |= {
                re.sub(r"^the ", "", bare(x).casefold()) for x in (*p.names, p.label) if x
            }
        self.whole = {bare(x).casefold() for x in whole if x}
        self.whole |= {re.sub(r"^the |@talk\.kik\.com$", "", x) for x in self.whole}
        self.numbers = {d for x in self.whole if (d := _digits(x))}
        self.apps = {bare(a[0]).casefold() for a in f.accounts.values() if a[0]}

    def has(self, part: str) -> bool:
        low = part.casefold()
        words = set(_WORD.findall(low))
        return low in self.whole or any(words and words <= p for p in self.people.values())

    def app(self, part: str) -> bool:
        return part.casefold() in self.apps or _APP.fullmatch(part) is not None


class Block:
    def __init__(self, r: PageReader, n: Node) -> None:
        self.r, self.n = r, n
        self.text = bare(r.claim.text) if r.claim else ""
        self.kids = [k for k in n.kids if isinstance(k, Node)]
        self.quoted = [(m.start(), m.end()) for m in _QUOTED.finditer(self.text)]

    def wrong(self, shown: str, should: str) -> None:
        self.r.fault("wrong text", self.n, shown, should)

    # ---- the parts of a list

    def listed(self, label: str) -> list[tuple[str, bool]] | None:
        """The parts under a label, and whether each stands in quotation marks."""
        p = next((k for k in self.kids if self.r.said(k).startswith(label)), None)
        if p is None:
            return None
        text, parts = "", []
        for k in p.kids:
            if isinstance(k, str):
                text += k
            elif k.is_a("span", "q"):
                text += "\x00"
                parts.append(self.r.said(k))
            else:
                text += self.r.said(k)
        text = bare(text)
        if not re.fullmatch(rf'{re.escape(label)} (?:\x00|"\x00")(?:; (?:\x00|"\x00"))*', text):
            self.wrong(self.r.said(p), f"{label} the parts, one ; between two")
        return list(
            zip(parts, (m == '"\x00"' for m in re.findall(r'"\x00"|\x00', text)), strict=True)
        )

    def places(self, part: str) -> list[tuple[int, int]]:
        """Where the claim holds a part, whole words only."""
        edge = [r"(?<!\w)" if part[:1].isalnum() else "", r"(?!\w)" if part[-1:].isalnum() else ""]
        return [m.span() for m in re.finditer(f"{edge[0]}{re.escape(part)}{edge[1]}", self.text)]

    def in_quotes(self, at: tuple[int, int]) -> bool:
        """The part is all that a pair of quotation marks holds, but for a last comma or stop."""
        return any(
            a + 1 == at[0] and not self.text[at[1] : b - 1].strip(",.") for a, b in self.quoted
        )

    def stands(self, parts: list[tuple[str, bool]], every: list[str]) -> None:
        """Each part is the claim's, in quotation marks only where the claim has them, in the
        claim's order and once. A part's place is the first that is not inside a longer part."""
        taken = [(x, self.places(x)) for x in set(every)]
        last, told = -1, set()
        for part, marked in parts:
            at = [x for x in self.places(part) if not marked or self.in_quotes(x)]
            if not part or not at:
                self.wrong(part, "words the claim quotes" if marked else "words of the claim")
                continue
            if part in told:
                self.wrong(part, "a part once")
            told.add(part)
            inside = [y for x, ys in taken if len(x) > len(part) for y in ys]
            free = [x for x in at if not any(a <= x[0] and x[1] <= b for a, b in inside)]
            if not free or free[0][0] <= last:
                self.wrong(part, "the parts in the claim's order")
                continue
            last = free[0][0]

    # ---- what each list may hold

    def picked(self, parts: list[tuple[str, bool]], names: _Names) -> None:
        for part, marked in parts:
            if marked or names.has(part) or names.app(part) or _digits(part) or _TIME.search(part):
                continue
            if re.fullmatch(r"\d{4}", part) and re.search(_LAST_FOUR.format(part), self.text, re.I):
                continue
            self.wrong(part, "a name, number, date, time, app or quoted words")

    def not_picked(self, parts: list[tuple[str, bool]], names: _Names) -> None:
        for part, marked in parts:
            sure = part.casefold() in names.sure or part[:1].isupper() and names.app(part)
            if marked or sure or _NUMBER.search(part) or _WHEN.search(part):
                self.wrong(
                    part, "in the first list: a person, phone, number, date or app, or quoted"
                )
            if any(a < s and e < b for s, e in self.places(part) for a, b in self.quoted) and all(
                any(a < s and e < b for a, b in self.quoted) for s, e in self.places(part)
            ):
                self.wrong(part, "in the first list: the claim quotes it")

    def left(self, parts: list[str]) -> list[str]:
        """The words of the claim in neither list."""
        text = self.text
        for x in sorted(set(parts), key=len, reverse=True):
            for s, e in self.places(x):
                text = text[:s] + " " * (e - s) + text[e:]
        return [w for w in _WORD.findall(text) if w.lower() not in _PLAIN]

    def read(self) -> None:
        r = self.r
        picked, rest = self.listed(PICKED), self.listed(REST)
        last = NOT_SAID if searched(r) else NOT_CHECKED
        want = [TITLE, PICKED if picked is not None else NOTHING]
        want += [REST, last] if rest is not None else [last]
        tags = ["summary", *["p"] * (len(want) - 1)]
        for k, tag, w in zip(self.kids, tags, want, strict=False):
            if not k.is_a(tag):
                r.fault("wrong text", k, k.tag, tag)
            if w in (PICKED, REST):
                if not r.said(k).startswith(w):
                    r.same(k, w)
                r.whole(k)
            else:
                r.same(k, w)
        for k in self.kids[len(want) :]:
            r.same(k, "")
        for w in want[len(self.kids) :]:
            r.fault("missing text", self.n, "", w)
        first, second = picked or [], rest or []
        every, names = [x for x, _ in (*first, *second)], _Names(r)
        self.stands(first, every)
        self.stands(second, every)
        self.picked(first, names)
        self.not_picked(second, names)
        if lost := self.left(every):
            r.fault("missing text", self.n, "", f"words in neither list: {', '.join(lost)}")
        r.rest(self.n)


def searched(r: PageReader) -> bool:
    """Whether the claim search ran a search for the claim of this page."""
    s = r.words.search.claims.get(r.claim.id) if r.claim is not None else None
    return s is not None and any(a.get("ok") for a in s.asked)


def _next(n: Node, step: int) -> Node | None:
    """The element right before or after this one."""
    kids = [k for k in n.parent.kids if isinstance(k, Node)] if n.parent else [n]
    at = kids.index(n) + step
    return kids[at] if 0 <= at < len(kids) else None


@rule("claim", "div.v-blocks>p")
def _none_searched(r: PageReader, n: Node) -> object:
    """The line above the lists, only there: whether the records were searched for the claim."""
    if r.said(n) not in (NONE_SEARCHED, SEARCHED):
        return GO
    below = _next(n, 1)
    if below is None or not below.is_a("details", "claim-words"):
        r.fault("wrong text", n, r.said(n), "this only above the lists of the claim's words")
    r.whole(n)
    return None


@rule("claim", "details.claim-words")
def _own_words(r: PageReader, n: Node) -> object:
    if r.claim is None or not ClaimStates.untested(r.claim):
        r.fault("wrong text", n, TITLE, "nothing: only an untested claim has this block")
        return None
    r.claim_words += 1
    above, said = _next(n, -1), SEARCHED if searched(r) else NONE_SEARCHED
    if above is None or r.said(above) != said:
        r.fault("missing text", n, "", said)
    if "open" in n.attrs:
        r.fault("wrong text", n, "open", "a closed fold")
    if r.claim_words > 1:
        r.fault("wrong text", n, TITLE, "one such block")
    Block(r, n).read()
    return None

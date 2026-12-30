from __future__ import annotations

import re
from dataclasses import dataclass

from core.claims.whole.anchors import anchors, says
from core.claims.whole.answer import _PIECE, cite, entry_numbers, many, objects, pieces_of, text_of
from core.claims.whole.claim import TYPES, Cite, Claim, Read, as_dict, overlap
from core.claims.whole.dates import Day, days_in
from core.claims.whole.document import _VERB, Doc, shown
from core.claims.whole.marks import PHONE, loose, settle
from core.claims.whole.names import taken, understood
from core.claims.whole.sources import CHECKED_BY_CODE, confirmed, otherwise, readers, told_as, wider
from core.claims.whole.who import Who, same, same_name
from core.claims.whole.words import fold

_HARD = re.compile(
    r"\b(?:not said|adds?|added|who|whom|day|date|wrong|limit|belief|report|source|basis|person"
    r"|phone|number|direction)\b",
    re.I,
)


_NOT_PHONE = re.compile(
    r"not\s+(?:about\s+)?(?:a\s+)?phone|off[- ]phone|not\s+evidence|background|boilerplate|label"
    r"|law\b|training",
    re.I,
)


_HEADING = re.compile(
    r"head|title|caption|court|form|signature|oath|sworn|boiler|label|column|seal|page|number|cover",
    re.I,
)


@dataclass
class Mask:
    """A day or a name hidden in the claims shown to a reader."""

    claims: list[int]
    of: Day | Who
    words: str  # as the claim has it

    def hides(self, f: Day | Who) -> bool:
        a = self.of
        return (
            (a.days, a.year) == (f.days, f.year)
            if isinstance(a, Day) and isinstance(f, Day)
            else a.kind == f.kind != "day" and same_name(a.name, f.name)
        )


_MARK = re.compile(r"[⟦\[]{1,2}(\d+(?:[a-z]+|-[a-z]+(?:-\d+)?))[⟧\]]{1,2}", re.I)


class State:
    def __init__(self, doc: Doc):
        self.doc = doc
        self.claims: dict[int, Claim] = {}
        self.places: list[Cite] = []
        self.apart: dict[tuple[int, int], str] = {}
        self.open: list[tuple[int, tuple[int, ...], str]] = []
        self.dropped: list[dict] = []
        self.unread: list[tuple[list[int], str]] = []
        self.good: dict[int, Claim] = {}  # the last wording of a claim that held
        self.second: set[int] = set()  # entries whose claims a second reader has judged
        self.missed: dict[
            tuple[int, int], str
        ] = {}  # facts a reader found in no claim, and did not write
        self.turn = 1

    def live(self, p: int | None = None) -> list[Claim]:
        return [c for c in self.claims.values() if c.gone is None and p in (None, c.p)]

    # -- one claim

    def make(
        self,
        o: dict,
        p: int | None,
        call: str,
        places: dict[str, Cite],
        n: int | None = None,
        had: tuple[Cite, ...] = (),
    ) -> Claim | None:
        text = text_of(o.get("text") or o.get("claim"))
        if len(text) < 8:
            return None
        named = o.get("s", o.get("pieces", o.get("at")))
        if p is None:
            hit = [int(m[1]) for m in _PIECE.finditer(str(named)) if int(m[1]) in self.doc.entries]
            p = hit[0] if hit else None
            if p is None:
                return None
        own, other = pieces_of(named, p, self.doc)
        if not own and other:
            p = other[0][0]
            own = [k for i, k in other if i == p]
            other = [x for x in other if x[0] != p]
        e = self.doc.entries[p]
        if not own or max(overlap(text, e.piece(k)) for k in own) < 0.2:
            best = max(range(1, len(e.pieces) + 1), key=lambda k: overlap(text, e.piece(k)))
            own = [best] if not own or overlap(text, e.piece(best)) > 0.4 else own
        cites = []
        for x in many(o.get("from", o.get("places", o.get("refs")))):
            if isinstance(x, dict):
                got = cite(x, self.doc)
                if got:
                    cites.append(got)
                    self.places.append(got)
            elif isinstance(x, (str, int)):
                key = str(x).strip().strip("[]()").lower()
                if key in places:
                    cites.append(places[key])
                elif m := _PIECE.fullmatch(str(x).strip()):
                    other.append((int(m[1]), int(m[2])))
        for i, k in other:
            if i != p and i in self.doc.entries and 1 <= k <= len(self.doc.entries[i].pieces):
                cites.append(Cite(i, k, self.doc.entries[i].piece(k)))
        kind = (
            str(o.get("type") or o.get("claim_type") or "event").strip().lower().replace(" ", "_")
        )
        c = Claim(
            n or max(self.claims, default=0) + 1,
            p,
            tuple(sorted(own)),
            text,
            kind if kind in TYPES else "event",
            [*cites, *had],
            call,
            turn=self.turn,
        )
        settle(self.doc, c, self.places)
        facts = taken(self.doc, c)
        c.reads += [
            Read(call, f, f) for f in facts if not any(same(f, x) for x in many(o.get("blind")))
        ]
        near = [x for x in self.claims.values() if x.p == p]
        for r in [
            r for x in near for r in x.reads if r.alone and (r.got is None or not same(r.of, r.got))
        ]:
            if r not in c.reads and any(
                same(r.of, f)
                or r.got is not None
                and same(r.got, f)
                and not any(confirmed(x, f) for x in near)
                for f in facts
            ):
                c.reads.append(
                    r
                )  # what readers of its entry could not agree on stays out of a new claim too
        return c

    def twin(self, c: Claim) -> Claim | None:
        """A claim of the same entry in the same words."""
        same = re.sub(r"\W+", " ", fold(c.text)).strip().lower()
        return next(
            (
                x
                for x in self.live(c.p)
                if x.n != c.n and re.sub(r"\W+", " ", fold(x.text)).strip().lower() == same
            ),
            None,
        )

    # -- what the first reader wrote

    def written(self, ans: dict, call: str, part: set[int]) -> None:
        places: dict[str, Cite] = {}
        for k, o in enumerate(objects(ans.get("places", ans.get("refs")))):
            if got := cite(o, self.doc):
                places[str(o.get("id", o.get("r", k))).strip().lower()] = got
                self.places.append(got)
        for o in self._entries(ans):
            ps = [i for i in entry_numbers(o.get("p", o.get("entry")), self.doc) if i in part]
            for x in objects(o.get("claims")):
                c = self.make(x, ps[0] if ps else None, call, places)
                if c and c.p in part and not self.twin(c):
                    self.claims[c.n] = c
            self._aside(o, ps)

    @staticmethod
    def _entries(ans) -> list[dict]:
        """The answer's entries; one that breaks off gives the whole objects it holds."""
        if isinstance(ans, list):
            ans = {"entries": ans}
        got = ans.get("entries", ans.get("paragraphs"))
        if isinstance(got, dict):
            got = [{"p": k, **v} for k, v in got.items() if isinstance(v, dict)]
        out = [o for o in many(got) if isinstance(o, dict)]
        rest = {
            k: v
            for k, v in ans.items()
            if k
            in (
                "claims",
                "apart",
                "open",
                "ok",
                "fix",
                "out",
                "add",
                "marks",
                "days",
                "hidden",
                "who",
            )
        }
        return [*out, rest] if rest else out

    def _aside(self, o: dict, ps: list[int]) -> None:
        a = o.get("apart")
        if isinstance(a, str) and a.strip():
            for i in ps:
                for k in range(1, len(self.doc.entries[i].pieces) + 1):
                    self.apart.setdefault((i, k), text_of(a))
        for x in many(a) if not isinstance(a, str) else ():
            if isinstance(x, dict):
                named = x.get("s", x.get("at", x.get("p", "all")))
                why = text_of(x.get("why")) or "not about phone evidence"
                for i in ps[:1] or entry_numbers(named, self.doc):
                    own, other = pieces_of(named, i, self.doc)
                    for k in own or (
                        [] if other else range(1, len(self.doc.entries[i].pieces) + 1)
                    ):
                        self.apart[(i, k)] = why
                    for j, k in other:
                        self.apart[(j, k)] = why
            elif isinstance(x, (int, str)) and ps:
                for k in pieces_of(x, ps[0], self.doc)[0]:
                    self.apart[(ps[0], k)] = "not about phone evidence"
        read = o.get("read")
        if isinstance(read, str):
            read = (
                {str(k): read for i in ps for k in range(1, len(self.doc.entries[i].pieces) + 1)}
                if len(ps) == 1
                else {
                    f"P{i}.{k}": read
                    for i in ps
                    for k in range(1, len(self.doc.entries[i].pieces) + 1)
                }
            )
        elif isinstance(read, list):
            by: dict[str, list[str]] = {}
            for x in objects(read):
                by.setdefault(str(x.get("s")), []).append(text_of(x.get("facts")))
            read = {k: "; ".join(v) for k, v in by.items()}
        for named, what in read.items() if isinstance(read, dict) else ():
            i, what = ps[0] if ps else 0, text_of(what)
            own, other = pieces_of(str(named), i, self.doc) if i else ([], [])
            for j, k in [*((i, k) for k in own), *other]:
                if what.lower().startswith("apart"):
                    self.apart.setdefault(
                        (j, k), what[5:].strip(" :.-") or "not about phone evidence"
                    )
                elif "MISSING" in what and not (o.get("add") or o.get("fix") or o.get("open")):
                    self.missed[(j, k)] = what
        for x in many(o.get("open")):
            what = text_of(x.get("what") or x.get("why")) if isinstance(x, dict) else text_of(x)
            if not what:
                continue
            named = x.get("s", x.get("at")) if isinstance(x, dict) else None
            i = (
                ps[0]
                if ps
                else next(
                    (
                        int(m[1])
                        for m in _PIECE.finditer(str(named))
                        if int(m[1]) in self.doc.entries
                    ),
                    None,
                )
            )
            if i is not None:
                own, _ = pieces_of(named, i, self.doc)
                if not any(
                    i == j and fold(what).lower() == fold(w).lower() for j, _, w in self.open
                ):
                    self.open.append((i, tuple(own), what))

    # -- what a later reader found

    def checked(self, ans: dict, call: str, part: set[int], masks: dict[str, Mask]) -> None:
        said: set[int] = set()
        for o in self._entries(ans):
            ps = [i for i in entry_numbers(o.get("p", o.get("entry")), self.doc) if i in part]
            given: dict[str, str] = {}
            for key in ("marks", "days", "hidden", "who"):
                given |= self._read(o.get(key), call, masks)
            o = {
                k: self._unmasked(v, given, masks) if k in ("fix", "add", "missing") else v
                for k, v in o.items()
            }
            for x in objects(o.get("out")):
                for n in self._numbers(x.get("n")):
                    said.add(n)
                    self._out(n, text_of(x.get("why")) or "taken out by a reader", call)
            for x in objects(o.get("fix")):
                for n in self._numbers(x.get("n"))[:1]:
                    if n not in said:
                        said.add(n)
                        self._fix(n, x, call)
            for x in objects(o.get("add", o.get("missing"))):
                c = self.make(x, ps[0] if ps else None, call, {})
                if c and c.p in part and not self.twin(c):
                    self.claims[c.n] = c
                    for k in c.pieces:
                        self.apart.pop((c.p, k), None)
            self._aside(o, ps)
            for n in (
                self._numbers(o.get("ok")) if "-gaps-" not in call else ()
            ):  # he sees every fact openly, and is not asked to judge
                c = self.claims[n]
                if n not in said and c.author != call:
                    c.ok_by.add(call)
                    c.others, c.unclear = [], []
                    hid = [m.of for m in masks.values() if n in m.claims]
                    c.reads += [
                        Read(call, f, f, False)
                        for f in taken(self.doc, c)  # it stood there to be read, and passed
                        if not confirmed(c, f) and not any(same(f, x) for x in hid)
                    ]
        for c in self.live():
            if not self.needs(c, soft=False):
                self.good[c.n] = Claim(
                    **{
                        **c.__dict__,
                        "cites": list(c.cites),
                        "reads": list(c.reads),
                        "ok_by": set(c.ok_by),
                    }
                )

    def _numbers(self, x) -> list[int]:
        out: list[int] = []
        for v in many(x):
            if isinstance(v, int):
                out.append(v)
            elif isinstance(v, str):
                for m in re.finditer(r"(\d+)(?:\s*(?:-|–|to)\s*(\d+))?", v):
                    out += range(int(m[1]), min(int(m[2] or m[1]), int(m[1]) + 500) + 1)
        return [n for n in dict.fromkeys(out) if n in self.claims and self.claims[n].gone is None]

    @staticmethod
    def _unmasked(x, given: dict[str, str], masks: dict[str, Mask]):
        """A wording in which the reader copied a mark, with what he read there, or else with what
        was hidden."""
        if isinstance(x, list):
            return [State._unmasked(v, given, masks) for v in x]
        if isinstance(x, dict) and isinstance(x.get("text"), str):
            blind = []  # what he took over without having read it

            def there(m):
                key = m[1].lower()
                if key in masks and key not in given:
                    blind.append(masks[key].of)
                return given.get(key) or (masks[key].words if key in masks else "")

            return type(x)({**x, "text": _MARK.sub(there, x["text"]), "blind": blind})
        return x

    def _read(self, x, call: str, masks: dict[str, Mask]) -> dict[str, str]:
        """What the reader found for each mark, set down with the claims it hides in; what he could
        name, in words that can stand in a claim."""
        said = {}
        pairs = (
            list(x.items())
            if isinstance(x, dict)
            else [
                (
                    next((o[k] for k in ("mark", "d", "id") if k in o), None),
                    next(
                        (o[k] for k in ("is", "day", "date", "who", "name", "what") if k in o), None
                    ),
                )
                for o in objects(x)
            ]
        )
        for k, v in pairs:
            m = re.fullmatch(r"p?(\d+)[\s.-]*([a-z]+)[\s-]*(\d*)", str(k).strip(" ⟦⟧[]").lower())
            key = (
                ""
                if not m
                else f"{m[1]}{m[2]}"
                if f"{m[1]}{m[2]}" in masks
                else f"{m[1]}-{m[2]}" + (f"-{m[3]}" if m[3] not in ("", "1") else "")
            )
            if key not in masks:
                continue
            words = text_of(
                next((v[k] for k in ("is", "day", "date", "who", "name", "what") if k in v), None)
                if isinstance(v, dict)
                else v
            )
            if isinstance(masks[key].of, Day):
                got = days_in(words, quoted=True)
                read = (
                    Day(
                        0,
                        0,
                        frozenset(d for g in got for d in g.days),
                        next((g.year for g in got if g.year), None),
                    )
                    if got
                    else None
                )
                told = words
            else:
                tells, read = understood(self.doc, words, masks[key].of)
                if not tells:
                    continue
                told = read.name if read else ""
            if read:
                said[key] = told
            for n in masks[key].claims:
                if n in self.claims:
                    self.claims[n].reads.append(Read(call, masks[key].of, read))
        return said

    def _out(self, n: int, why: str, call: str) -> None:
        c = self.claims[n]
        c.gone = why
        if _NOT_PHONE.search(why):
            for k in c.pieces:
                if not any(k in x.pieces for x in self.live(c.p)):
                    self.apart.setdefault((c.p, k), why)
        self.dropped.append(
            {**as_dict(c, self.doc), "dropped": [f"a second reader took it out: {why}"], "by": call}
        )

    def _fix(self, n: int, o: dict, call: str) -> None:
        old = self.claims[n]
        why = text_of(o.get("why")) or "reworded"
        o = {
            **o,
            "s": o.get("s", o.get("pieces", list(old.pieces))),
            "type": o.get("type", old.type),
            "text": o.get("text", old.text),
        }
        new = self.make(o, old.p, call, {}, n, tuple(x for x in old.cites if x.by == "reader"))
        if new is None:
            return
        if (
            old.turn == self.turn and old.author != call
        ):  # two readers of one round want it changed: the next one sees both
            if fold(new.text) != fold(old.text):
                old.others.append((why, new.text))
            return
        if fold(new.text) == fold(old.text):  # a new type or place only
            if new.type not in CHECKED_BY_CODE or old.type in CHECKED_BY_CODE:
                old.type = new.type
            old.cites = [*old.cites, *new.cites]
            old.pieces = new.pieces
            settle(self.doc, old, self.places)
            if old.author != call:
                old.ok_by.add(call)
            return
        there = taken(
            self.doc, old
        )  # it stood there for him to copy; what he read behind a mark is with the old wording
        new.reads = [*old.reads, *(r for r in new.reads if not any(same(r.of, f) for f in there))]
        new.before = (old.text, why)
        new.others = (
            [(why, t) for why, t in old.others if fold(t) != fold(new.text)]
            if old.turn == self.turn
            else []
        )
        lost = [a[1] for a in anchors(old.text) if a[0] != "day" and not says(a, [new])]
        if lost:
            new.notes.append("the wording before also had " + ", ".join(f"“{w}”" for w in lost[:4]))
        self.claims[n] = new

    # -- where a claim stands

    def alone(self, ans: dict, asked: dict[int, str]) -> None:
        """What a reader who held each claim by itself could not tell."""
        for n, text in asked.items():
            if n in self.claims and self.claims[n].text == text:
                self.claims[n].read_alone = True
        for o in objects(ans.get("unclear", ans.get("entries"))):
            for n in self._numbers(o.get("n"))[:1]:
                if n in asked and self.claims[n].text == asked[n]:
                    self.claims[n].unclear = self.claims[n].told = [
                        text_of(o.get("what") or o.get("why")) or "what it speaks of"
                    ]

    def needs(self, c: Claim, soft: bool = True) -> list[str]:
        """What a claim lacks before it can be kept; with `soft`, also what a reader should look at
        first."""
        out = (
            [f"a reader who held only this claim could not tell: {x}" for x in c.unclear]
            if soft
            else []
        )
        if soft and c.others:
            out.append("another reader wanted other words")
        if soft and self.turn < 4 and (which := loose(c.text)):
            out.append(f"it rests on “{which[0]}” and does not say which")
        if not c.ok_by - {c.author}:
            out.append("no second reader has passed it")
        if c.fails:
            out += c.fails
        for f in taken(self.doc, c):
            what = c.text[f.s : f.e]
            if others := otherwise(c, f):
                out.append(
                    f"“{what}” cannot stay: another reader read "
                    f"{', '.join(map(told_as, others))} there. Write the claim "
                    f"{'without it' if all(wider(x, f) for x in others) else 'with neither'}, in "
                    f"the words its own sentence has "
                    "(“he”, “the phone”, “that night”), and put the question under open"
                )
            elif len(readers(c, f)) < 2:
                out.append(f"only one reader has read “{what}”")
        return list(dict.fromkeys(out))

    # -- what no claim holds

    def blank(self, i: int) -> bool:
        """Nothing at all was said of an entry that has something to say."""
        return (
            bool(self.silent(i))
            and not self.live(i)
            and not any((i, k) in self.apart for k in range(1, len(self.doc.entries[i].pieces) + 1))
            and not any(j == i for j, _, _ in self.open)
        )

    def told(self, i: int, k: int) -> list[Claim]:
        return [c for c in self.live(i) if k in c.pieces]

    def silent(self, i: int) -> list[int]:
        """The pieces of an entry that are in no claim, not apart and not open; a bare heading
        aside."""
        e = self.doc.entries[i]
        return [k for k in self.unplaced(i) if not self.bare(shown(e.piece(k)))]

    @staticmethod
    def bare(t: str) -> bool:
        """A heading or a mark: a few words without a phone word and without a verb, or a page
        number."""
        if not re.search(
            r"[^\W\d_]{2}", t
        ):  # a row of a table can be all numbers: date, time, tower, sector
            return len(re.findall(r"\d+", t)) < 3 and len(re.findall(r"\d", t)) < 7
        return not PHONE.search(t) and not _VERB.search(t) and len(t.split()) < 14

    def unplaced(self, i: int) -> list[int]:
        """The pieces of an entry that are in no claim, not apart and not open."""
        return [
            k
            for k in range(1, len(self.doc.entries[i].pieces) + 1)
            if not self.told(i, k)
            and (i, k) not in self.apart
            and not any(i == j and k in ks for j, ks, _ in self.open)
        ]

    def unsaid(self, i: int) -> list[tuple[int, str]]:
        """Quoted words, times, days, numbers and names of a sentence with claims that no claim of
        the entry holds."""
        e = self.doc.entries[i]
        mine = self.live(i)
        return [
            (k, a[1])
            for k in range(1, len(e.pieces) + 1)
            if self.told(i, k)
            for a in anchors(shown(e.piece(k), e.rows))
            if not says(a, mine) and not (a[0] == "name" and (i, k) in self.apart)
        ]
